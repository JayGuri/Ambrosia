"""Geocoding on OpenStreetMap data. Photon answers the search box: it is built for search-as-you-type, which
Nominatim's usage policy rules out. Nominatim (1 request/second, cached) supplies the chosen place's outline. Each
covers for the other, because either can refuse a hosting provider's shared address. For the same reason the browser
asks Photon itself first (frontend/src/lib/geocode.js) and only falls back to this."""

from __future__ import annotations

import logging
import math
import threading
import time
from typing import Any

from pyproj import Geod
from shapely.geometry import mapping, shape

from app.config import get_settings
from app.services.http import UpstreamError, get_json
from app.services.iso_countries import ISO3

log = logging.getLogger(__name__)

NOMINATIM = "https://nominatim.openstreetmap.org"
PHOTON = "https://photon.komoot.io"
MAX_VERTICES = 2000
_geod = Geod(ellps="WGS84")
_lock = threading.Lock()
_last_call = 0.0


def _throttled_get(path: str, params: dict[str, Any]) -> Any:
    global _last_call
    cache = get_settings().http_cache / "nominatim"
    with _lock:  # ponytail: process-wide 1 req/s; fine for one API process
        wait = 1.05 - (time.time() - _last_call)
        if wait > 0:
            time.sleep(wait)
        try:
            return get_json(f"{NOMINATIM}{path}", service="OpenStreetMap geocoder", params=params,
                            cache_dir=cache, retries=1, timeout=20)
        finally:
            _last_call = time.time()


def _count_vertices(geom: Any) -> int:
    if hasattr(geom, "geoms"):
        return sum(_count_vertices(g) for g in geom.geoms)
    if geom.geom_type == "Polygon":
        return len(geom.exterior.coords) + sum(len(i.coords) for i in geom.interiors)
    return len(getattr(geom, "coords", []))


def simplify_boundary(geojson: dict | None) -> tuple[dict | None, float | None]:
    """Return (simplified GeoJSON geometry ≤ MAX_VERTICES, geodesic area km²) for polygonal input."""
    if not geojson or geojson.get("type") not in ("Polygon", "MultiPolygon"):
        return None, None
    geom = shape(geojson)
    if not geom.is_valid:
        geom = geom.buffer(0)
    area_km2 = abs(_geod.geometry_area_perimeter(geom)[0]) / 1e6
    tol = 0.0005
    while _count_vertices(geom) > MAX_VERTICES and tol < 0.5:
        geom = geom.simplify(tol, preserve_topology=True)
        tol *= 2
    return mapping(geom), round(area_km2, 1)


def to_place(item: dict[str, Any]) -> dict[str, Any]:
    s, n, w, e = (float(v) for v in item["boundingbox"])
    boundary, area = simplify_boundary(item.get("geojson"))
    display = item.get("display_name", "")
    return {
        "name": item.get("name") or display.split(",")[0],
        "display_name": display,
        "lat": float(item["lat"]),
        "lon": float(item["lon"]),
        "bbox": [w, s, e, n],
        "kind": plain_kind(item.get("addresstype") or item.get("type") or "place"),
        "osm_type": item.get("osm_type"),
        "osm_id": int(item["osm_id"]) if item.get("osm_id") is not None else None,
        "area_km2": area,
        "boundary": boundary,
    }


def language(accept_language: str | None) -> str:
    """Nominatim's accept-language from the browser's header (bounded, sanitised), always ending in English."""
    tags = [t.split(";")[0].strip() for t in (accept_language or "").split(",")[:4]]
    tags = [t for t in tags if t and len(t) <= 12 and all(c.isalnum() or c == "-" for c in t)]
    return ",".join([*tags, "en"])


# Half-width in degrees of the box around a place mapped as a point, until Nominatim supplies a better one.
POINT_BOX = {"city": 0.08, "town": 0.04}


def _photon_place(f: dict[str, Any]) -> dict[str, Any]:
    p = f["properties"]
    lon, lat = f["geometry"]["coordinates"]
    if p.get("extent"):
        w, n, e, s = p["extent"]
    else:
        r = POINT_BOX.get(p.get("osm_value"), 0.02)
        w, s, e, n = lon - r, lat - r, lon + r, lat + r
    parts = [p["name"], *(p.get(k) for k in ("district", "city", "county", "state", "country"))]
    kind = p.get("type") if p.get("osm_value") == "administrative" else p.get("osm_value")
    return {"name": p["name"], "display_name": ", ".join(dict.fromkeys(x for x in parts if x)), "lat": lat, "lon": lon,
            "bbox": [w, s, e, n], "kind": plain_kind(kind or "place"),
            "osm_type": {"N": "node", "W": "way", "R": "relation"}.get(p.get("osm_type")), "osm_id": p.get("osm_id"),
            "country": p.get("countrycode"), "area_km2": None, "boundary": None}


def _photon(path: str, params: dict[str, Any]) -> list[dict[str, Any]]:
    try:
        out = get_json(f"{PHOTON}{path}", service="Place search", params=params,
                       cache_dir=get_settings().http_cache / "photon", retries=1, timeout=8)
    except UpstreamError as exc:
        log.warning("photon %s failed: %s", path, exc)
        raise
    return [f for f in out.get("features", []) if f.get("properties", {}).get("name")]


def _photon_search(q: str, limit: int, lang: str) -> list[dict[str, Any]]:
    first = lang.split(",")[0].split("-")[0].lower()
    found = _photon("/api/", {"q": q, "limit": 15, "lang": first if first in ("en", "de", "fr") else "en"})

    def order(f: dict[str, Any]) -> int:  # same groups as rank(); Photon's own order decides within them
        cat = f["properties"].get("osm_key")
        return 0 if cat in AREA_CLASSES else 1 if cat in WATER_CLASSES else 2
    return [_photon_place(f) for f in sorted(found, key=order)[:limit]]


def search(q: str, limit: int = 6, lang: str = "en") -> list[dict[str, Any]]:
    try:
        if found := _photon_search(q, limit, lang):
            return found
    except (UpstreamError, ValueError, KeyError):
        pass
    return _nominatim_search(q, limit, lang)


def lookup(osm_type: str, osm_id: int, lang: str = "en") -> dict[str, Any] | None:
    """One known OSM object with its real outline."""
    items = _throttled_get("/lookup", {"osm_ids": f"{osm_type[0].upper()}{osm_id}", "format": "jsonv2", "polygon_geojson": 1,
                                       "polygon_threshold": 0.0005, "accept-language": lang})
    return to_place(items[0]) if items else None


def _nominatim_search(q: str, limit: int, lang: str) -> list[dict[str, Any]]:
    items = _throttled_get("/search", {"q": q, "format": "jsonv2", "limit": limit, "polygon_geojson": 1,
                                       "polygon_threshold": 0.0005, "addressdetails": 0, "accept-language": lang})
    items.sort(key=lambda i: rank(i, q))
    return [to_place(i) for i in items]


AREA_CLASSES = {"boundary", "place"}
WATER_CLASSES = {"natural", "waterway", "water", "landuse"}


def rank(item: dict[str, Any], q: str = "") -> tuple:
    """Places people analyse (admin areas, towns) first, then water bodies and land, then buildings, roads and
    shops, which match names like "Vashi" but are useless as an area. Within a group, a place named exactly what
    was typed beats a near-miss ("Vashi" over the Uzbek village "Voshi", which ties on importance), then Nominatim's
    importance; a real outline breaks ties."""
    cat = item.get("category") or item.get("class")
    group = 0 if cat in AREA_CLASSES else 1 if cat in WATER_CLASSES else 2
    exact = bool(q) and (item.get("name") or "").strip().casefold() == q.strip().casefold()
    return (group, not exact, -round(float(item.get("importance") or 0), 2),
            item.get("geojson", {}).get("type") not in ("Polygon", "MultiPolygon"))


# OSM's address types in everyday words. "county" and "state_district" are what most countries call a district.
PLAIN_KINDS = {"state": "province or state", "state_district": "district", "county": "district",
               "municipality": "municipality", "city_district": "city district", "borough": "city district",
               "suburb": "neighbourhood", "quarter": "neighbourhood", "neighbourhood": "neighbourhood",
               "hamlet": "village", "isolated_dwelling": "village", "region": "region", "province": "province or state"}


def plain_kind(kind: str) -> str:
    return PLAIN_KINDS.get(kind, kind.replace("_", " "))


def reverse(lat: float, lon: float, lang: str = "en") -> dict[str, Any] | None:
    item = _throttled_get("/reverse", {"lat": lat, "lon": lon, "format": "jsonv2", "zoom": 10,
                                        "polygon_geojson": 1, "polygon_threshold": 0.0005, "accept-language": lang})
    if not item or "error" in item:
        return None
    return to_place(item)


def country_iso3(lat: float, lon: float) -> str | None:
    """ISO 3166-1 alpha-3 code of the country containing the point."""
    try:
        near = _photon("/reverse", {"lat": lat, "lon": lon, "radius": 50, "limit": 1})
        if near and (code := ISO3.get(near[0]["properties"].get("countrycode", ""))):
            return code
    except (UpstreamError, ValueError):
        pass
    item = _throttled_get("/reverse", {"lat": lat, "lon": lon, "format": "jsonv2", "zoom": 3, "extratags": 1})
    if not isinstance(item, dict):
        return None
    return (item.get("extratags") or {}).get("ISO3166-1:alpha3")


def amenities(bbox: list[float], amenity: str, limit: int = 50) -> list[dict[str, Any]]:
    """Up to `limit` (50 is both services' maximum) OSM objects with amenity=<amenity> inside bbox."""
    w, s, e, n = bbox
    lat, lon = (s + n) / 2, (w + e) / 2
    radius = math.hypot((e - w) * 111.32 * math.cos(math.radians(lat)), (n - s) * 110.57) / 2  # km, centre to corner
    try:
        near = _photon("/reverse", {"lat": lat, "lon": lon, "radius": math.ceil(radius), "limit": limit,
                                    "osm_tag": f"amenity:{amenity}"})
        found = [(f["properties"], *f["geometry"]["coordinates"]) for f in near]
        return [{"osm_id": f"{p['osm_type'].lower()}{p['osm_id']}", "lat": y, "lon": x, "tags": {"name": p["name"]}}
                for p, x, y in found if w <= x <= e and s <= y <= n]
    except (UpstreamError, ValueError, KeyError):
        pass
    items = _throttled_get("/search", {"amenity": amenity, "viewbox": f"{w},{n},{e},{s}", "bounded": 1,
                                       "limit": limit, "format": "jsonv2", "namedetails": 1})
    out = []
    for it in items if isinstance(items, list) else []:
        names = it.get("namedetails") or {}
        out.append({"osm_id": f"{it['osm_type'][0]}{it['osm_id']}", "lat": float(it["lat"]), "lon": float(it["lon"]),
                    "tags": {"name": names.get("name:en") or it.get("name") or names.get("name")}})
    return out
