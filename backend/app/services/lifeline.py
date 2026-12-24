"""The "lifeline" analysis: which critical facilities can still be reached by road once flooded roads close.

Ported from the original Lifeline Engine (dual-pass Dijkstra from a hub over an OSM drive network), generalised
to any place, with the flood taken from a real detection or a user-drawn circle.
"""

from __future__ import annotations

import json
import logging
import re
from typing import Any

import networkx as nx
import numpy as np
import osmnx as ox
import shapely
from pyproj import CRS, Transformer
from shapely.geometry import LineString, Point, box, mapping, shape
from shapely.ops import transform, unary_union
from sqlalchemy import select

from app import jobs
from app.db import session_scope
from app.errors import AnalysisError
from app.models import Analysis, AnalysisFile
from app.services import briefing, osm, places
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


# osmnx's "drive" network filter (osmnx 2.2 _overpass._get_network_filter), so routing matches osmnx semantics.
DRIVE_FILTER = ('["highway"]["area"!~"yes"]["access"!~"private"]["highway"!~"abandoned|bridleway|bus_guideway|'
                'construction|corridor|cycleway|elevator|escalator|footway|no|path|pedestrian|planned|platform|proposed|'
                'raceway|razed|rest_area|service|services|steps|track"]["motor_vehicle"!~"no"]["motorcar"!~"no"]'
                '["service"!~"alley|driveway|emergency_access|parking|parking_aisle|private"]')
EDGE_BUFFER_DEG = 0.005  # ~500 m beyond the place, as osmnx does, so roads leaving the box aren't cut into stubs


def load_network(bbox: list[float]) -> nx.MultiDiGraph:
    """Drivable OSM road network for bbox. Downloaded with our own Overpass client (mirror rotation, an overall time
    budget, disk cache) rather than osmnx's, which retries 429/502/504 forever and could hang a job indefinitely."""
    w, s, e, n = bbox
    b = EDGE_BUFFER_DEG
    query = f"[out:json][timeout:120];(way{DRIVE_FILTER}({s - b},{w - b},{n + b},{e + b});>;);out;"
    try:
        data = osm.overpass(query, timeout=90, budget=240)
    except UpstreamError as exc:
        raise AnalysisError("upstream_unavailable", "The OpenStreetMap road network could not be downloaded. "
                                                    "Try again shortly.") from exc
    if not any(el.get("type") == "way" for el in data.get("elements", [])):
        raise AnalysisError("no_roads", "OpenStreetMap has no drivable roads in this area.")
    # _create_graph is osmnx's own JSON-to-graph step (pinned osmnx==2.2.0); the rest is its public API.
    G = ox.graph._create_graph([data], bidirectional=False)
    G = ox.truncate.largest_component(G, strongly=False)
    return ox.simplification.simplify_graph(G)


def edge_line(G: nx.MultiDiGraph, u: int, v: int, data: dict) -> LineString:
    geom = data.get("geometry")
    if geom is not None:
        return geom
    return LineString([(G.nodes[u]["x"], G.nodes[u]["y"]), (G.nodes[v]["x"], G.nodes[v]["y"])])


def blocked_edges(G: nx.MultiDiGraph, flood: Any) -> list[tuple[int, int, int]]:
    edges = ox.graph_to_gdfs(G, nodes=False, fill_edge_geometry=True)
    hits = edges.sindex.query(flood, predicate="intersects")
    return [tuple(edges.index[i]) for i in hits]


def _km(lon1: float, lat1: float, lon2: float, lat2: float) -> float:
    kx = 111.32 * np.cos(np.radians((lat1 + lat2) / 2))
    return float(np.hypot((lon2 - lon1) * kx, (lat2 - lat1) * 110.57))


def dry_hub(crisis: nx.MultiDiGraph, flood, lon: float, lat: float):
    """Node nearest (lon, lat) that is outside the flood and on the largest road component left once flooded roads
    close, so routes from it reach the most of the network. None when nothing dry remains."""
    if not crisis.number_of_nodes():
        return None
    comp = list(max(nx.weakly_connected_components(crisis), key=len))
    xs = np.array([crisis.nodes[n]["x"] for n in comp])
    ys = np.array([crisis.nodes[n]["y"] for n in comp])
    dry = ~shapely.contains_xy(flood, xs, ys)
    if not dry.any():
        return None
    d = np.hypot((xs - lon) * np.cos(np.radians(lat)), ys - lat)
    d[~dry] = np.inf
    return comp[int(np.argmin(d))]


def path_line(G: nx.MultiDiGraph, path: list[int]) -> list[list[float]]:
    coords: list[list[float]] = []
    for u, v in zip(path[:-1], path[1:], strict=True):
        data = min(G.get_edge_data(u, v).values(), key=lambda d: d.get("length", 0))
        seg = list(edge_line(G, u, v, data).coords)
        if coords and seg and tuple(coords[-1]) != tuple(seg[0]) and tuple(coords[-1]) == tuple(seg[-1]):
            seg.reverse()
        coords.extend([round(x, 6), round(y, 6)] for x, y in (seg[1:] if coords else seg))
    return coords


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


def facilities_for(bbox: list[float], types: list[str], caveats: list[str]) -> list[dict[str, Any]]:
    try:  # one query for every type: each extra one can wait minutes when the public servers are busy
        pts = osm.points(bbox, [sel for t in types for sel in SELECTORS[t]], budget=150)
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
        out.append({"id": p["osm_id"], "name": tags.get("name:en") or tags.get("name") or t.replace("_", " ").title(),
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
    G = load_network(bbox)
    ctx.report("Finding hospitals and schools", 0.35)
    caveats: list[str] = []
    facilities = facilities_for(bbox, params["facility_types"], caveats)
    if not facilities:
        raise AnalysisError("no_facilities", "OpenStreetMap lists none of the selected facility types here.")

    defaulted = not params.get("hub")
    hub_in = params.get("hub") or {"lat": (bbox[1] + bbox[3]) / 2, "lon": (bbox[0] + bbox[2]) / 2}
    hub = ox.distance.nearest_nodes(G, X=hub_in["lon"], Y=hub_in["lat"])
    hub_pt = Point(G.nodes[hub]["x"], G.nodes[hub]["y"])

    ctx.report("Closing flooded roads", 0.45)
    blocked = blocked_edges(G, flood)
    crisis = G.copy()
    crisis.remove_edges_from(blocked)
    moved_km = 0.0
    if flood.contains(hub_pt):
        if not defaulted:
            raise AnalysisError("hub_flooded", "The starting point is inside the flood area. Choose a hub on dry ground.")
        # The place centre is flooded (always so for a circle at the centre): start from the nearest dry road instead.
        hub = dry_hub(crisis, flood, hub_in["lon"], hub_in["lat"])
        if hub is None:
            raise AnalysisError("hub_flooded", "The flood covers the whole road network here, so no dry starting point exists.")
        hub_pt = Point(G.nodes[hub]["x"], G.nodes[hub]["y"])
        moved_km = _km(hub_in["lon"], hub_in["lat"], hub_pt.x, hub_pt.y)
        caveats.append(f"The place centre is flooded, so routes start from the nearest dry road, {moved_km:.1f} km away.")
    seen_pairs, blocked_m, blocked_feats = set(), 0.0, []
    for u, v, k in blocked:
        data = G.edges[u, v, k]
        if (v, u) not in seen_pairs:
            blocked_m += data.get("length", 0.0)
            blocked_feats.append({"type": "Feature", "geometry": mapping(edge_line(G, u, v, data)),
                                  "properties": {"layer": "blocked_road", "name": data.get("name") if isinstance(
                                      data.get("name"), str) else None}})
        seen_pairs.add((u, v))

    ctx.report("Finding routes on normal roads", 0.55)
    base_len, base_path = nx.single_source_dijkstra(G, hub, weight="length")
    ctx.report("Finding routes with flooded roads closed", 0.7)
    cris_len, cris_path = nx.single_source_dijkstra(crisis, hub, weight="length")

    ctx.report("Checking each facility", 0.85)
    hub_xy = (hub_pt.x, hub_pt.y)
    facilities.sort(key=lambda f: (f["lon"] - hub_xy[0]) ** 2 + (f["lat"] - hub_xy[1]) ** 2)
    facilities = facilities[:MAX_FACILITIES]
    nodes, dists = ox.distance.nearest_nodes(G, X=[f["lon"] for f in facilities], Y=[f["lat"] for f in facilities],
                                             return_dist=True)
    results, features = [], []
    for f, node, dist in zip(facilities, nodes, dists, strict=True):
        flooded = flood.contains(Point(f["lon"], f["lat"]))
        if dist > MAX_SNAP_M:
            continue  # not on the drivable network (island, campus interior with no mapped access)
        b, c = base_len.get(node), cris_len.get(node)
        status, detour = ("cut_off", None) if flooded else classify(b, c)
        results.append({**f, "status": status, "flooded": flooded, "baseline_m": round(b) if b is not None else None,
                        "crisis_m": round(c) if c is not None and not flooded else None, "detour_factor": detour,
                        "_node": node})
    if not results:
        raise AnalysisError("no_facilities", "None of the facilities found are reachable from the road network.")

    # Routes: problem facilities first, then nearest, capped so the layer file stays light.
    order = sorted(results, key=lambda r: ({"cut_off": 0, "limited": 1, "accessible": 2}[r["status"]],
                                           r["baseline_m"] or 0))
    for r in order[:MAX_ROUTES]:
        node = r["_node"]
        if node in base_path and len(base_path[node]) > 1:
            features.append({"type": "Feature", "geometry": {"type": "LineString", "coordinates": path_line(G, base_path[node])},
                             "properties": {"layer": "route_baseline", "id": r["id"], "status": r["status"]}})
        if r["status"] == "limited" and node in cris_path:
            features.append({"type": "Feature", "geometry": {"type": "LineString", "coordinates": path_line(G, cris_path[node])},
                             "properties": {"layer": "route_crisis", "id": r["id"], "status": r["status"]}})
    for r in results:
        r.pop("_node")
        features.append({"type": "Feature", "geometry": {"type": "Point", "coordinates": [r["lon"], r["lat"]]},
                         "properties": {"layer": "facility", "id": r["id"], "name": r["name"], "type": r["type"],
                                        "status": r["status"]}})
    features = [{"type": "Feature", "geometry": mapping(flood), "properties": {"layer": "flood"}}] + blocked_feats + features
    features.append({"type": "Feature", "geometry": {"type": "Point", "coordinates": [hub_pt.x, hub_pt.y]},
                     "properties": {"layer": "hub", "name": "Routes start here"}})

    summary = {"total": len(results), **{s: sum(r["status"] == s for r in results)
                                          for s in ("accessible", "limited", "cut_off")},
               "roads_blocked_km": round(float(blocked_m) / 1000, 2),
               "by_type": {t: {"total": sum(r["type"] == t for r in results),
                               **{s: sum(r["type"] == t and r["status"] == s for r in results) for s in ("limited", "cut_off")}}
                           for t in sorted({r["type"] for r in results})}}
    hub_out = {"lat": round(hub_pt.y, 6), "lon": round(hub_pt.x, 6), "snapped": True, "moved_km": round(moved_km, 2)}
    result = {"hub": hub_out, "summary": summary, "facilities": results, "layers_file": "lifeline.geojson",
              "flood_source": fl["source"],
              "briefing": briefing.lifeline(briefing.where(params["place"]), summary, results, params["facility_types"],
                                            caveats, scenario_km=fl["radius_m"] / 1000 if fl["source"] == "circle" else None)}
    level = level_for(summary, scenario=fl["source"] == "circle")
    files = {"lifeline.geojson": (json.dumps({"type": "FeatureCollection", "features": features},
                                             separators=(",", ":")).encode(), "application/geo+json")}
    return jobs.JobOutput(result=result, headline=result["briefing"]["headline"], level=level, files=files)
