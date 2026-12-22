"""Geocoding through OpenStreetMap Nominatim — throttled to its 1 request/second policy and cached."""

from __future__ import annotations

import threading
import time
from typing import Any

from pyproj import Geod
from shapely.geometry import mapping, shape

from app.config import get_settings
from app.services.http import get_json

NOMINATIM = "https://nominatim.openstreetmap.org"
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
                            cache_dir=cache, retries=2, timeout=20)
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


def search(q: str, limit: int = 6, lang: str = "en") -> list[dict[str, Any]]:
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
    """ISO 3166-1 alpha-3 code of the country containing the point, from Nominatim's country relation tags."""
    item = _throttled_get("/reverse", {"lat": lat, "lon": lon, "format": "jsonv2", "zoom": 3, "extratags": 1})
    if not isinstance(item, dict):
        return None
    return (item.get("extratags") or {}).get("ISO3166-1:alpha3")


def amenities(bbox: list[float], amenity: str, limit: int = 50) -> list[dict[str, Any]]:
    """Up to `limit` (Nominatim's maximum is 50) OSM objects with amenity=<amenity> inside bbox."""
    w, s, e, n = bbox
    items = _throttled_get("/search", {"amenity": amenity, "viewbox": f"{w},{n},{e},{s}", "bounded": 1,
                                       "limit": limit, "format": "jsonv2", "namedetails": 1})
    out = []
    for it in items if isinstance(items, list) else []:
        names = it.get("namedetails") or {}
        out.append({"osm_id": f"{it['osm_type'][0]}{it['osm_id']}", "lat": float(it["lat"]), "lon": float(it["lon"]),
                    "tags": {"name": names.get("name:en") or it.get("name") or names.get("name")}})
    return out
