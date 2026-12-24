"""The "lifeline" analysis: which critical facilities can still be reached by road once flooded roads close.

Ported from the original Lifeline Engine (dual-pass Dijkstra from a hub over an OSM drive network), generalised
to any place, with the flood taken from a real detection or a user-drawn circle. It also ranks the flooded roads to
reopen first (services/roads.py).
"""

from __future__ import annotations

import json
import logging
import re
from typing import Any

import numpy as np
import shapely
from pyproj import CRS, Transformer
from shapely.geometry import Point, box, mapping, shape
from shapely.ops import transform, unary_union
from sqlalchemy import select

from app import jobs
from app.db import session_scope
from app.errors import AnalysisError
from app.models import Analysis, AnalysisFile
from app.services import briefing, osm, places, roads
from app.services.http import UpstreamError

log = logging.getLogger(__name__)

SELECTORS = {
    "hospital": ['["amenity"="hospital"]', '["healthcare"="hospital"]'],
    "clinic": ['["amenity"="clinic"]', '["amenity"="doctors"]', '["healthcare"="clinic"]'],
    "school": ['["amenity"="school"]'],
    "fire_station": ['["amenity"="fire_station"]'],
    "police": ['["amenity"="police"]'],
    "shelter": ['["social_facility"="shelter"]', '["emergency"="assembly_point"]'],
}
LIMITED_DETOUR = 1.2


def level_for(summary: dict, scenario: bool = False) -> str:
    """Severity grows with the share of facilities cut off, so one school out of 48 is not "high".
    A drawn circle is a what-if, not an observed flood: it gets no severity."""
    if scenario:
        return "scenario"
    total, cut, lim = summary["total"] or 1, summary["cut_off"], summary["limited"]
    if not cut and not lim:
        return "none"
    if cut / total >= 0.3:
        return "severe"
    if cut / total >= 0.1:
        return "high"
    return "moderate" if cut or lim / total >= 0.2 else "low"
MAX_SNAP_M = 1500
MAX_FACILITIES = 300
MAX_ROUTES = 80
MAX_CLOSED_DRAWN = 4000  # a 20 km flood over Delhi closes 103,000 roads: too many for a browser, or for 512 MB


def flood_from_detection(user_id: str, analysis_id: str) -> Any:
    with session_scope() as db:
        a = db.get(Analysis, analysis_id)
        if a is None or a.user_id != user_id or a.kind != "detection":
            raise AnalysisError("bad_flood_source", "The selected flood detection was not found.")
        if a.status != "succeeded":
            raise AnalysisError("bad_flood_source", "The selected flood detection has not finished successfully.")
        f = db.scalar(select(AnalysisFile).where(AnalysisFile.analysis_id == a.id, AnalysisFile.name == "flood.geojson"))
        if f is None:
            raise AnalysisError("bad_flood_source", "The selected detection has no flood map.")
        gj = json.loads(f.data)
    geoms = [shape(feat["geometry"]) for feat in gj.get("features", [])]
    if not geoms:
        raise AnalysisError("bad_flood_source", "The selected detection found no flooding to route around.")
    return unary_union(geoms)


def flood_circle(lat: float, lon: float, radius_m: float) -> Any:
    local = CRS.from_proj4(f"+proj=aeqd +lat_0={lat} +lon_0={lon} +datum=WGS84 +units=m")
    back = Transformer.from_crs(local, "EPSG:4326", always_xy=True).transform
    return transform(back, Point(0, 0).buffer(radius_m, quad_segs=32))


# The "drive" filter of the osmnx library, which this analysis was first built on.
DRIVE_FILTER = ('["highway"]["area"!~"yes"]["access"!~"private"]["highway"!~"abandoned|bridleway|bus_guideway|'
                'construction|corridor|cycleway|elevator|escalator|footway|no|path|pedestrian|planned|platform|proposed|'
                'raceway|razed|rest_area|service|services|steps|track"]["motor_vehicle"!~"no"]["motorcar"!~"no"]'
                '["service"!~"alley|driveway|emergency_access|parking|parking_aisle|private"]')
EDGE_BUFFER_DEG = 0.005  # ~500 m beyond the place, so roads leaving the box aren't cut into stubs


def network_query(bbox: list[float]) -> str:
    w, s, e, n = bbox
    b = EDGE_BUFFER_DEG
    return f"[out:json][timeout:120];way{DRIVE_FILTER}({s - b:.6f},{w - b:.6f},{n + b:.6f},{e + b:.6f});out body;>;out skel qt;"


def facilities_query(bbox: list[float], types: list[str]) -> str:
    return osm.points_query(bbox, _selectors(types))


def _selectors(types: list[str]) -> list[str]:
    return [sel for t in types for sel in SELECTORS[t]]


def load_network(bbox: list[float], user_id: str | None = None, caveats: list[str] | None = None) -> roads.Roads:
    """The drivable roads of a place, from the visitor's browser when it sent them, else from the Overpass mirrors."""
    try:
        net = osm.overpass(network_query(bbox), timeout=90, budget=240, parse=roads.read, streams=True,
                           visitor=user_id, caveats=caveats)
    except UpstreamError as exc:
        raise AnalysisError("upstream_unavailable", "The OpenStreetMap road network could not be downloaded. "
                                                    "Try again shortly.") from exc
    if net is None:
        raise AnalysisError("no_roads", "OpenStreetMap has no drivable roads in this area.")
    return net


def _km(lon1: float, lat1: float, lon2: float, lat2: float) -> float:
    kx = 111.32 * np.cos(np.radians((lat1 + lat2) / 2))
    return float(np.hypot((lon2 - lon1) * kx, (lat2 - lat1) * 110.57))


def dry_hub(net: roads.Roads, open_: np.ndarray, flood, lon: float, lat: float) -> int | None:
    """The road point nearest (lon, lat) that is outside the flood and on the largest piece of road left once flooded
    roads close, so routes from it reach the most of the network. None when nothing dry remains."""
    if not open_.any():
        return None
    main = net.main_part(open_)
    dry = main[~shapely.contains_xy(flood, net.x[main], net.y[main])]
    return int(net.nearest(lon, lat, among=dry)[0][0]) if len(dry) else None


def classify(baseline: float | None, crisis: float | None) -> tuple[str, float | None]:
    if baseline is None or crisis is None:
        return "cut_off", None
    detour = crisis / baseline if baseline > 0 else 1.0
    return ("limited" if detour >= LIMITED_DETOUR else "accessible"), round(detour, 3)


# Nominatim fallback when Overpass is down: amenity values only, at most 50 results each.
NOMINATIM_AMENITIES = {"hospital": ["hospital"], "clinic": ["clinic", "doctors"], "school": ["school"],
                       "fire_station": ["fire_station"], "police": ["police"], "shelter": []}


def _is_type(tags: dict[str, str], t: str) -> bool:
    return any(tags.get(k) == v for sel in SELECTORS[t] for k, v in re.findall(r'"([^"]+)"="([^"]+)"', sel))


def facilities_for(bbox: list[float], types: list[str], caveats: list[str],
                   user_id: str | None = None) -> list[dict[str, Any]]:
    try:  # one query for every type: each extra one can wait minutes when the public servers are busy
        pts = osm.points(bbox, _selectors(types), budget=150, visitor=user_id, caveats=caveats)
        found = [(t, p) for t in types for p in pts if _is_type(p["tags"], t)]
    except UpstreamError:
        found = [(t, p) for t in types for a in NOMINATIM_AMENITIES[t] for p in places.amenities(bbox, a)]
        caveats.append("OpenStreetMap's full query service was unavailable, so facilities came from OSM search, "
                       "which returns at most 50 of each type.")
    out, seen = [], set()
    for t, p in found:
        if p["osm_id"] in seen:
            continue
        seen.add(p["osm_id"])
        tags = p["tags"]
        name = tags.get("name:en") or tags.get("name") or t.replace("_", " ").title()
        out.append({"id": p["osm_id"], "name": " ".join(name.split()),
                    "type": t, "lat": p["lat"], "lon": p["lon"]})
    return out


@jobs.register("lifeline")
def run(ctx: jobs.JobContext, params: dict[str, Any]) -> jobs.JobOutput:
    bbox = params["place"]["bbox"]
    aoi = box(*bbox)
    fl = params["flood"]
    ctx.report("Preparing flood area", 0.03)
    if fl["source"] == "detection":
        flood = flood_from_detection(ctx.user_id, fl["analysis_id"]).intersection(aoi)
    else:
        flood = flood_circle(fl["lat"], fl["lon"], fl["radius_m"]).intersection(aoi)
    if flood.is_empty:
        raise AnalysisError("bad_flood_source", "The flood area does not overlap the selected place.")

    ctx.report("Downloading the road network", 0.08)
    caveats: list[str] = []
    net = load_network(bbox, ctx.user_id, caveats)
    ctx.report("Finding hospitals and schools", 0.35)
    facilities = facilities_for(bbox, params["facility_types"], caveats, ctx.user_id)
    if not facilities:
        raise AnalysisError("no_facilities", "OpenStreetMap lists none of the selected facility types here.")

    hub_in = params.get("hub") or {"lat": (bbox[1] + bbox[3]) / 2, "lon": (bbox[0] + bbox[2]) / 2}
    hub = int(net.nearest(hub_in["lon"], hub_in["lat"], among=net.main_part())[0][0])

    ctx.report("Closing flooded roads", 0.45)
    closed = net.flooded(flood)
    moved_km = 0.0
    if flood.contains(Point(net.x[hub], net.y[hub])):
        if params.get("hub"):
            raise AnalysisError("hub_flooded", "The starting point is inside the flood area. Choose a hub on dry ground.")
        # The place centre is flooded (always so for a circle at the centre): start from the nearest dry road instead.
        hub = dry_hub(net, ~closed, flood, hub_in["lon"], hub_in["lat"])
        if hub is None:
            raise AnalysisError("hub_flooded", "The flood covers the whole road network here, so no dry starting point exists.")
        moved_km = _km(hub_in["lon"], hub_in["lat"], net.x[hub], net.y[hub])
        caveats.append(f"The place centre is flooded, so routes start from the nearest dry road, {moved_km:.1f} km away.")
    hub_xy = (float(net.x[hub]), float(net.y[hub]))
    closed_once = net.one_way_round(np.flatnonzero(closed))  # a two-way street is one road, not two
    blocked_m = float(net.length[closed_once].sum())
    by_way = net.by_way(closed_once)
    if len(by_way) > MAX_CLOSED_DRAWN:
        caveats.append(f"The flood closes {len(by_way):,} roads. All of them count; the map draws the {MAX_CLOSED_DRAWN:,} "
                       "with the longest flooded stretches.")
        by_way = sorted(by_way, key=lambda segs: float(net.length[segs].sum()), reverse=True)[:MAX_CLOSED_DRAWN]
    blocked_feats = [{"type": "Feature", "geometry": net.shape(segs),
                      "properties": {"layer": "blocked_road", "name": net.names[net.way[segs[0]]]}} for segs in by_way]

    ctx.report("Finding routes on normal roads", 0.55)
    base_len, base_from = net.distances(hub)
    ctx.report("Finding routes with flooded roads closed", 0.7)
    cris_len, cris_from = net.distances(hub, open_=~closed)

    ctx.report("Checking each facility", 0.85)
    facilities.sort(key=lambda f: (f["lon"] - hub_xy[0]) ** 2 + (f["lat"] - hub_xy[1]) ** 2)
    if len(facilities) > MAX_FACILITIES:
        caveats.append(f"OpenStreetMap lists {len(facilities):,} such places here. This run checked the {MAX_FACILITIES} "
                       "nearest to where the routes start; move the start to check others.")
        facilities = facilities[:MAX_FACILITIES]
    # Each facility is served by the nearest road that normally can be driven to from the hub.
    nodes, dists = net.nearest([f["lon"] for f in facilities], [f["lat"] for f in facilities],
                               among=np.flatnonzero(np.isfinite(base_len)))
    results, features = [], []
    for f, node, dist in zip(facilities, nodes.tolist(), dists, strict=True):
        flooded = flood.contains(Point(f["lon"], f["lat"]))
        if dist > MAX_SNAP_M:
            continue  # not on the drivable network (island, campus interior with no mapped access)
        b, c = (float(d[node]) if np.isfinite(d[node]) else None for d in (base_len, cris_len))
        status, detour = ("cut_off", None) if flooded else classify(b, c)
        results.append({**f, "status": status, "flooded": flooded, "baseline_m": round(b) if b is not None else None,
                        "crisis_m": round(c) if c is not None and not flooded else None, "detour_factor": detour,
                        "_node": node})
    if not results:
        raise AnalysisError("no_facilities", "None of the facilities found are reachable from the road network.")

    ctx.report("Finding which roads to reopen first", 0.92)
    known = {r["id"]: r for r in results}
    stranded = {r["id"]: r["_node"] for r in results if r["status"] == "cut_off" and not r["flooded"]}
    reopen = []
    for i, step in enumerate(roads.reopen_first(net, hub, closed, stranded), 1):
        features.append({"type": "Feature", "geometry": step.pop("geometry"),
                         "properties": {"layer": "reopen", "rank": i, "name": ", ".join(step["roads"])}})
        reopen.append({"rank": i, **step,
                       "reconnects": [{k: known[f][k] for k in ("id", "name", "type")} for f in step["reconnects"]]})

    # Routes: problem facilities first, then nearest, capped so the layer file stays light.
    order = sorted(results, key=lambda r: ({"cut_off": 0, "limited": 1, "accessible": 2}[r["status"]],
                                           r["baseline_m"] or 0))
    for r in order[:MAX_ROUTES]:
        props = {"id": r["id"], "status": r["status"]}
        if r["baseline_m"] is not None and len(path := roads.route(base_from, r["_node"])) > 1:
            features.append({"type": "Feature", "geometry": net.line(path), "properties": {"layer": "route_baseline", **props}})
        if r["status"] == "limited" and len(path := roads.route(cris_from, r["_node"])) > 1:
            features.append({"type": "Feature", "geometry": net.line(path), "properties": {"layer": "route_crisis", **props}})
    for r in results:
        r.pop("_node")
        features.append({"type": "Feature", "geometry": {"type": "Point", "coordinates": [r["lon"], r["lat"]]},
                         "properties": {"layer": "facility", "id": r["id"], "name": r["name"], "type": r["type"],
                                        "status": r["status"]}})
    features = [{"type": "Feature", "geometry": mapping(flood), "properties": {"layer": "flood"}}] + blocked_feats + features
    features.append({"type": "Feature", "geometry": {"type": "Point", "coordinates": list(hub_xy)},
                     "properties": {"layer": "hub", "name": "Routes start here"}})

    summary = {"total": len(results), **{s: sum(r["status"] == s for r in results)
                                          for s in ("accessible", "limited", "cut_off")},
               "roads_blocked_km": round(blocked_m / 1000, 2),
               "by_type": {t: {"total": sum(r["type"] == t for r in results),
                               **{s: sum(r["type"] == t and r["status"] == s for r in results) for s in ("limited", "cut_off")}}
                           for t in sorted({r["type"] for r in results})}}
    hub_out = {"lat": round(hub_xy[1], 6), "lon": round(hub_xy[0], 6), "snapped": True, "moved_km": round(float(moved_km), 2)}
    result = {"hub": hub_out, "summary": summary, "facilities": results, "reopen": reopen, "layers_file": "lifeline.geojson",
              "flood_source": fl["source"], "map_from_browser": osm.BROWSER_MAP in caveats,
              "briefing": briefing.lifeline(briefing.where(params["place"]), summary, results, params["facility_types"],
                                            caveats, scenario_km=fl["radius_m"] / 1000 if fl["source"] == "circle" else None,
                                            reopen=reopen)}
    level = level_for(summary, scenario=fl["source"] == "circle")
    files = {"lifeline.geojson": (json.dumps({"type": "FeatureCollection", "features": features},
                                             separators=(",", ":")).encode(), "application/geo+json")}
    return jobs.JobOutput(result=result, headline=result["briefing"]["headline"], level=level, files=files)
