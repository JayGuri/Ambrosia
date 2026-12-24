"""OpenStreetMap via Overpass: mirror fallback, caching, admin boundaries and point features."""

from __future__ import annotations

import contextlib
import hashlib
import json
import logging
import time
import uuid
from collections import Counter
from collections.abc import Callable
from concurrent.futures import FIRST_COMPLETED, Future, ThreadPoolExecutor, wait
from pathlib import Path
from typing import Any

import httpx
from shapely.geometry import LineString, MultiPolygon, Polygon, box, shape
from shapely.ops import linemerge, polygonize, unary_union

from app.config import get_settings
from app.errors import AnalysisError
from app.services.http import UpstreamError, _client, download, iter_items, request_json

log = logging.getLogger(__name__)

# overpass-api.de hands requests to one of two machines (lz4, z) and is often busy while one of them is free.
MIRRORS = ("https://overpass-api.de/api/interpreter",
           "https://lz4.overpass-api.de/api/interpreter",
           "https://overpass.kumi.systems/api/interpreter",
           "https://overpass.private.coffee/api/interpreter",
           "https://z.overpass-api.de/api/interpreter")


HEDGE_S = 12.0  # how long one mirror may stay silent before a second is asked alongside it
VISITOR_TTL_S = 3600
VISITOR_FILES_EACH, VISITOR_BYTES_EACH = 6, 200 << 20  # per user, so nobody can push out everyone else's files
VISITOR_BYTES = 500 << 20  # for everyone together; losing a file only costs time
VISITOR_MAX_JSON = 3 << 20  # visitors' files read whole; road networks are read piece by piece and may be bigger
BROWSER_MAP = ("The roads and places for this run were downloaded from OpenStreetMap by the browser of the person who ran "
               "it. The server checked that they are well formed, not that they are true.")


def query_key(query: str) -> str:
    return hashlib.sha1(query.encode(), usedforsecurity=False).hexdigest()


def cached_file(key: str) -> Path:
    return get_settings().http_cache / "overpass" / f"{key}.json"


def visitor_file(user_id: str, key: str) -> Path:
    """Where a reply fetched by this user's own browser waits. Never read for anyone else, so it can only mislead them."""
    return get_settings().http_cache / "visitor" / f"{user_id}-{key}.json"


def prune_visitor_files() -> None:
    with contextlib.suppress(OSError):  # another request may be tidying up too
        files = sorted((get_settings().http_cache / "visitor").glob("*.json"), key=lambda f: f.stat().st_mtime, reverse=True)
        total, count, size = 0, Counter(), Counter()  # of the files that stay
        for f in files:
            stat, owner = f.stat(), f.name.rsplit("-", 1)[0]
            if (count[owner] >= VISITOR_FILES_EACH or size[owner] + stat.st_size > VISITOR_BYTES_EACH
                    or total + stat.st_size > VISITOR_BYTES or time.time() - stat.st_mtime > VISITOR_TTL_S):
                f.unlink(missing_ok=True)
                continue
            total += stat.st_size
            size[owner] += stat.st_size
            count[owner] += 1


def _ask(url: str, query: str, timeout: float) -> Path:
    """One mirror's reply, streamed to a temporary file: a big city's roads are 40 MB or more. Raises UpstreamError for
    anything that is not a complete answer: mirrors also report overload as an HTML page, and timeouts as a 200 whose
    closing `remark` says the data is partial."""
    folder = cached_file("").parent
    folder.mkdir(parents=True, exist_ok=True)
    part = folder / f"{uuid.uuid4().hex}.part"
    try:
        try:
            with _client.stream("POST", url, data={"data": query}, timeout=timeout) as resp, part.open("wb") as out:
                if resp.status_code != 200:
                    raise UpstreamError("OpenStreetMap", f"HTTP {resp.status_code}")
                for block in resp.iter_bytes(1 << 16):
                    out.write(block)
        except httpx.HTTPError as exc:
            raise UpstreamError("OpenStreetMap", type(exc).__name__) from exc
        with part.open("rb") as fh:
            head = fh.read(200).lstrip()
            fh.seek(max(0, part.stat().st_size - 2000))
            tail = fh.read().rstrip()
        if head[:1] != b"{" or tail[-1:] != b"}":
            raise UpstreamError("OpenStreetMap", "not a JSON reply")
        if b'"remark"' in tail and b"runtime error" in tail:
            raise UpstreamError("OpenStreetMap", "the query timed out")
    except BaseException:
        part.unlink(missing_ok=True)
        raise
    return part


def _whole(path: Path) -> dict[str, Any]:
    out = json.loads(path.read_bytes())
    if not isinstance(out, dict) or not isinstance(out.get("elements"), list) or "runtime error" in str(out.get("remark")):
        raise ValueError("an incomplete reply")
    return out


def _discard(f: Future) -> None:
    """The slower mirror's reply, once it arrives, is not needed."""
    if not f.cancelled() and f.exception() is None:
        f.result().unlink(missing_ok=True)


def overpass(query: str, timeout: float = 60, budget: float = 150, parse: Callable[[Path], Any] = _whole,
             visitor: str | None = None, caveats: list[str] | None = None, streams: bool = False) -> Any:
    """Run an Overpass QL query and return `parse(reply file)`; parse raises ValueError for a reply that is no good, and
    `streams` says that it never holds the whole file in memory.

    Looks in the server's cache, then for a reply that `visitor`'s own browser fetched (which is noted in `caveats`),
    then cycles through the public mirrors until one answers or `budget` seconds pass. A mirror that fails is replaced
    at once; one that is merely silent gets company after HEDGE_S, and the first complete reply wins. At most two
    requests are open, and only the winner is decoded, which keeps memory flat. Mirrors fail in bursts, so after a full
    pass we wait a little longer before the next."""
    key = query_key(query)
    path = cached_file(key)
    sent = visitor_file(visitor, key) if visitor else None
    for known in (path, sent):
        if known is None or not known.exists():
            continue
        if known is sent and not streams and known.stat().st_size > VISITOR_MAX_JSON:
            continue
        try:
            out = parse(known)
        except ValueError:
            known.unlink(missing_ok=True)
            continue
        if known is sent and caveats is not None and BROWSER_MAP not in caveats:
            caveats.append(BROWSER_MAP)
        return out
    deadline = time.monotonic() + budget
    last = UpstreamError("OpenStreetMap", "all Overpass mirrors failed")
    asked: dict[Future, str] = {}

    def reply(wait_s: float) -> tuple[Any] | None:
        """The first good reply within wait_s, boxed. None once a request has failed or the time is up."""
        nonlocal last
        done, _ = wait(asked, timeout=max(0.0, wait_s), return_when=FIRST_COMPLETED)
        for f in done:
            url = asked.pop(f)
            try:
                part = f.result()
                try:
                    out = parse(part)
                except ValueError as exc:
                    part.unlink(missing_ok=True)
                    raise UpstreamError("OpenStreetMap", "a garbled reply") from exc
                except AnalysisError:  # a good reply that can't be used, such as too many roads: asking again won't help
                    part.unlink(missing_ok=True)
                    raise
            except UpstreamError as exc:
                log.info("overpass mirror %s failed: %s", url, exc)
                last = exc
                continue
            part.replace(path)  # atomic, so another job never reads half a file
            return (out,)
        return None

    pool = ThreadPoolExecutor(2, thread_name_prefix="overpass")
    try:
        pause = 4.0
        while True:
            for url in MIRRORS:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise last
                if url in asked.values():
                    continue
                asked[pool.submit(_ask, url, query, min(timeout, remaining))] = url
                if out := reply(min(HEDGE_S, remaining) if len(asked) < 2 else remaining):
                    return out[0]
            nap = max(0.0, min(pause, deadline - time.monotonic()))
            if not asked:
                time.sleep(nap)
            elif out := reply(nap):
                return out[0]
            pause = min(pause * 2, 30)
    finally:
        for f in asked:
            f.add_done_callback(_discard)
        pool.shutdown(wait=False, cancel_futures=True)


def _bb(bbox: list[float]) -> str:
    w, s, e, n = bbox
    return f"{s},{w},{n},{e}"


def _relation_polygon(rel: dict[str, Any]) -> Polygon | MultiPolygon | None:
    lines = [LineString([(p["lon"], p["lat"]) for p in m["geometry"]])
             for m in rel.get("members", []) if m.get("type") == "way" and m.get("role") in ("outer", "")
             and len(m.get("geometry") or []) >= 2]
    if not lines:
        return None
    polys = list(polygonize(linemerge(lines)))
    if not polys:
        return None
    geom = unary_union(polys)
    return geom if geom.is_valid else geom.buffer(0)


GEOBOUNDARIES = "https://www.geoboundaries.org/api/current/gbOpen"


def _singular(word: str) -> str:
    if word.endswith("ies"):
        return word[:-3] + "y"
    return word[:-1] if word.endswith("s") and not word.endswith("ss") else word


def _fits(units: list[dict[str, Any]], aoi, min_units: int) -> bool:
    """Whether the units split the place: enough of them, covering most of it, and none that is nearly all of it (the
    place itself plus slivers of its neighbours ranks nothing)."""
    if len(units) < min_units or max(u["geometry"].area for u in units) > 0.9 * aoi.area:
        return False
    return unary_union([u["geometry"] for u in units]).area >= 0.5 * aoi.area


def _units_in(path: Path, aoi, iso3: str, adm: str) -> list[dict[str, Any]]:
    """The units of one geoBoundaries file that cover a meaningful part of `aoi`, clipped to it."""
    units = []
    for i, f in enumerate(iter_items(path)):
        try:
            geom = shape(f["geometry"])
        except (KeyError, ValueError, TypeError, AttributeError):
            continue
        if geom.is_empty or not box(*geom.bounds).intersects(aoi):  # cheap test first: most units are elsewhere
            continue
        if not geom.is_valid:
            geom = geom.buffer(0)
        clipped = geom.intersection(aoi)
        if clipped.is_empty or clipped.area < 0.002 * aoi.area:
            continue
        props = f.get("properties") or {}
        name = props.get("shapeName") or f"{adm} {i}"
        units.append({"id": f"gb-{iso3}-{adm}-{props.get('shapeID', i)}",
                      "name": name.title() if name.isupper() else name, "geometry": clipped})
    return units


def geoboundaries_units(aoi, iso3: str, min_units: int = 3,
                        max_units: int = 40) -> tuple[str, str, list[dict[str, Any]]] | None:
    """Official-source boundaries from geoBoundaries (gbOpen), at the finest ADM level with at most max_units
    pieces in `aoi`, the place's real shape. Returns (adm, unit label e.g. "district"/"county", units)."""
    best = None
    cache = get_settings().http_cache / "geoboundaries"
    for adm in ("ADM1", "ADM2", "ADM3"):
        try:
            meta = request_json("GET", f"{GEOBOUNDARIES}/{iso3}/{adm}/", service="geoBoundaries", cache_dir=cache,
                                retries=1, timeout=60)
            path = download(meta["simplifiedGeometryGeoJSON"], service="geoBoundaries", cache_dir=cache)
        except (UpstreamError, KeyError, ValueError):
            continue  # this level doesn't exist for the country
        try:
            units = _units_in(path, aoi, iso3, adm)
        except ValueError:  # not GeoJSON (an error page, say): don't keep it in the cache
            log.warning("geoBoundaries %s %s is unreadable", iso3, adm)
            path.unlink(missing_ok=True)
            continue
        if len(units) > max_units:
            break  # finer levels only get bigger
        if _fits(units, aoi, min_units):
            best = (adm, _singular((meta.get("boundaryCanonical") or "").strip().lower()) or None, units)
    return best


def admin_units(aoi, min_units: int = 3, max_units: int = 40) -> tuple[int, list[dict[str, Any]]] | None:
    """OSM administrative units of `aoi` (the place's real shape) at the coarsest level that splits it usefully.

    Returns (admin_level, [{id, name, geometry (clipped to aoi)}]) or None when OSM has nothing suitable.
    """
    listing = overpass(f'[out:json][timeout:90];rel["boundary"="administrative"]["admin_level"~"^([4-9]|10)$"]'
                       f"({_bb(list(aoi.bounds))});out tags bb;")
    by_level: dict[int, list[dict]] = {}
    for el in listing.get("elements", []):
        b = el.get("bounds")
        lvl = el.get("tags", {}).get("admin_level", "")
        if not b or not lvl.isdigit():
            continue
        rb = box(b["minlon"], b["minlat"], b["maxlon"], b["maxlat"])
        # Skip units that merely brush the AOI, and ones that swallow it whole.
        if rb.intersection(aoi).area < 0.02 * min(rb.area, aoi.area) or rb.buffer(1e-4).contains(aoi):
            continue
        by_level.setdefault(int(lvl), []).append(el)
    # Bounding boxes only suggest a level; the shapes decide, so a finer one may be needed.
    for level in [lv for lv in sorted(by_level) if min_units <= len(by_level[lv]) <= max_units][:3]:
        units = _osm_units([el["id"] for el in by_level[level]], aoi, max_units)
        if _fits(units, aoi, min_units):
            return level, units
    return None


def _osm_units(ids: list[int], aoi, max_units: int) -> list[dict[str, Any]]:
    data = overpass(f"[out:json][timeout:120];rel(id:{','.join(map(str, ids))});out geom;", timeout=120, budget=150)
    units = []
    for rel in data.get("elements", []):
        geom = _relation_polygon(rel)
        if geom is None:
            continue
        clipped = geom.intersection(aoi)
        if clipped.is_empty or clipped.area < 0.01 * aoi.area / max_units:
            continue
        tags = rel.get("tags", {})
        units.append({"id": f"osm-r{rel['id']}", "name": tags.get("name:en") or tags.get("name") or f"Unit {rel['id']}",
                      "geometry": clipped})
    return units


def grid_units(bbox: list[float], target: int = 25) -> list[dict[str, Any]]:
    """Fallback when OSM boundaries don't fit: a near-square grid, honestly labelled as grid cells."""
    w, s, e, n = bbox
    import math
    cols = max(2, round(math.sqrt(target * (e - w) / max(n - s, 1e-9) * math.cos(math.radians((s + n) / 2)))))
    rows = max(2, round(target / cols))
    dx, dy = (e - w) / cols, (n - s) / rows
    letters = "ABCDEFGHIJKLMNOPQRSTUVWXYZ"
    return [{"id": f"cell-{r}-{c}", "name": f"Cell {letters[r % 26]}{c + 1}",
             "geometry": box(w + c * dx, n - (r + 1) * dy, w + (c + 1) * dx, n - r * dy)}
            for r in range(rows) for c in range(cols)]


def points_query(bbox: list[float], selectors: list[str]) -> str:
    return f"[out:json][timeout:90];({''.join(f'nwr{sel}({_bb(bbox)});' for sel in selectors)});out center tags;"


def points(bbox: list[float], selectors: list[str], budget: float = 150, visitor: str | None = None,
           caveats: list[str] | None = None) -> list[dict[str, Any]]:
    """Nodes/ways/relations matching any `[k=v]` selector, as points (ways and relations at their centre)."""

    def parse(path: Path) -> list[dict[str, Any]]:
        out = []
        try:
            for el in _whole(path)["elements"]:
                at = el if "lat" in el else el.get("center") or {}
                if at.get("lat") is not None and at.get("lon") is not None:
                    out.append({"osm_id": f"{el['type'][0]}{int(el['id'])}", "lat": float(at["lat"]), "lon": float(at["lon"]),
                                "tags": {str(k): str(v)[:300] for k, v in (el.get("tags") or {}).items()}})
        except (KeyError, TypeError, AttributeError, IndexError) as exc:
            raise ValueError(f"not a list of places: {exc!r}") from exc
        if not all(abs(p["lat"]) <= 90 and abs(p["lon"]) <= 180 for p in out):
            raise ValueError("coordinates out of range")
        return out

    return overpass(points_query(bbox, selectors), budget=budget, parse=parse, visitor=visitor, caveats=caveats)
