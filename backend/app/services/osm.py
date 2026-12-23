"""OpenStreetMap via Overpass: mirror fallback, caching, admin boundaries and point features."""

from __future__ import annotations

import logging
import time
from pathlib import Path
from typing import Any

from shapely.geometry import LineString, MultiPolygon, Polygon, box, shape
from shapely.ops import linemerge, polygonize, unary_union

from app.config import get_settings
from app.services.http import UpstreamError, download, iter_features, request_json

log = logging.getLogger(__name__)

# overpass-api.de hands requests to one of two machines (lz4, z) and is often busy while one of them is free.
MIRRORS = ("https://overpass-api.de/api/interpreter",
           "https://lz4.overpass-api.de/api/interpreter",
           "https://overpass.kumi.systems/api/interpreter",
           "https://overpass.private.coffee/api/interpreter",
           "https://z.overpass-api.de/api/interpreter")


def overpass(query: str, timeout: float = 60, budget: float = 150) -> dict[str, Any]:
    """Run an Overpass QL query, cycling through the public mirrors until one answers or `budget` seconds pass.

    The mirrors fail in bursts (all three can return 502 within seconds), so after each full pass we wait a little
    longer before the next one instead of giving up early. Responses are cached on disk."""
    cache = get_settings().http_cache / "overpass"
    deadline = time.monotonic() + budget
    last: Exception | None = None
    pause = 4.0
    while True:
        for url in MIRRORS:
            remaining = deadline - time.monotonic()
            if remaining < 5:
                raise last if isinstance(last, UpstreamError) else UpstreamError("OpenStreetMap", "all Overpass mirrors failed")
            try:
                out = request_json("POST", url, service="OpenStreetMap", data={"data": query}, cache_dir=cache,
                                   retries=0, timeout=min(timeout, remaining))
            except (UpstreamError, ValueError) as exc:  # ValueError: mirror returned an HTML error page
                log.info("overpass mirror %s failed: %s", url, exc)
                last = exc
                continue
            if out.get("remark") and "runtime error" in out["remark"]:
                last = UpstreamError("OpenStreetMap", out["remark"][:160])
                continue
            return out
        time.sleep(max(0.0, min(pause, deadline - time.monotonic() - 5)))
        pause = min(pause * 2, 30)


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
    covered = unary_union([u["geometry"] for u in units]).area / aoi.area if units else 0
    return len(units) >= min_units and covered >= 0.5


def _units_in(path: Path, aoi, iso3: str, adm: str) -> list[dict[str, Any]]:
    """The units of one geoBoundaries file that cover a meaningful part of `aoi`, clipped to it."""
    units = []
    for i, f in enumerate(iter_features(path)):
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


def geoboundaries_units(bbox: list[float], iso3: str, min_units: int = 3,
                        max_units: int = 40) -> tuple[str, str, list[dict[str, Any]]] | None:
    """Official-source boundaries from geoBoundaries (gbOpen), at the finest ADM level with at most max_units
    pieces in the area. Returns (adm, unit label e.g. "district"/"county", units)."""
    aoi = box(*bbox)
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


def admin_units(bbox: list[float], min_units: int = 3, max_units: int = 40) -> tuple[int, list[dict[str, Any]]] | None:
    """OSM administrative units covering bbox at the coarsest level that splits it into a useful number of pieces.

    Returns (admin_level, [{id, name, geometry (clipped to bbox)}]) or None when OSM has nothing suitable.
    """
    aoi = box(*bbox)
    listing = overpass(f'[out:json][timeout:90];rel["boundary"="administrative"]["admin_level"~"^([4-9]|10)$"]'
                       f"({_bb(bbox)});out tags bb;")
    by_level: dict[int, list[dict]] = {}
    for el in listing.get("elements", []):
        b = el.get("bounds")
        lvl = el.get("tags", {}).get("admin_level", "")
        if not b or not lvl.isdigit():
            continue
        rb = box(b["minlon"], b["minlat"], b["maxlon"], b["maxlat"])
        # Skip units that merely brush the AOI, and ones that swallow it whole.
        if rb.intersection(aoi).area < 0.02 * min(rb.area, aoi.area) or rb.contains(aoi):
            continue
        by_level.setdefault(int(lvl), []).append(el)
    level = next((lv for lv in sorted(by_level) if min_units <= len(by_level[lv]) <= max_units), None)
    if level is None:
        return None
    ids = ",".join(str(el["id"]) for el in by_level[level])
    data = overpass(f"[out:json][timeout:120];rel(id:{ids});out geom;", timeout=120, budget=240)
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
    return (level, units) if _fits(units, aoi, min_units) else None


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


def points(bbox: list[float], selectors: list[str]) -> list[dict[str, Any]]:
    """Nodes/ways/relations matching any `[k=v]` selector, as points (ways and relations at their centre)."""
    body = "".join(f"nwr{sel}({_bb(bbox)});" for sel in selectors)
    data = overpass(f"[out:json][timeout:90];({body});out center tags;")
    out = []
    for el in data.get("elements", []):
        lat = el.get("lat", el.get("center", {}).get("lat"))
        lon = el.get("lon", el.get("center", {}).get("lon"))
        if lat is not None and lon is not None:
            out.append({"osm_id": f"{el['type'][0]}{el['id']}", "lat": lat, "lon": lon, "tags": el.get("tags", {})})
    return out
