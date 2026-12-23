"""Lifeline routing on a synthetic street grid: blocking roads must produce detours and cut-offs."""

import json
import time

import networkx as nx
import pytest
from shapely.geometry import box

from app.services import lifeline

STEP = 0.001  # ~111 m


def street_grid(n=7) -> nx.MultiDiGraph:
    """n x n two-way street grid around (73.0, 19.0), node id = r * n + c, edges ~111 m."""
    G = nx.MultiDiGraph(crs="EPSG:4326")
    for r in range(n):
        for c in range(n):
            G.add_node(r * n + c, x=73.0 + c * STEP, y=19.0 + r * STEP)
    for r in range(n):
        for c in range(n):
            for dr, dc in ((0, 1), (1, 0)):
                if r + dr < n and c + dc < n:
                    a, b = r * n + c, (r + dr) * n + c + dc
                    G.add_edge(a, b, length=111.0)
                    G.add_edge(b, a, length=111.0)
    return G


def test_classify():
    assert lifeline.classify(1000, 1000) == ("accessible", 1.0)
    assert lifeline.classify(1000, 1300) == ("limited", 1.3)
    assert lifeline.classify(1000, None) == ("cut_off", None)
    assert lifeline.classify(None, None) == ("cut_off", None)


def test_flood_circle_radius():
    c = lifeline.flood_circle(19.0, 73.0, 1000)
    w, s, e, n = c.bounds
    assert abs((n - s) * 111_320 / 2 - 1000) < 15


@pytest.fixture
def grid_world(monkeypatch):
    G = street_grid()
    monkeypatch.setattr(lifeline, "load_network", lambda bbox: G)
    facs = [  # row 6 col 3 is straight north of the hub at row 0 col 3
        {"osm_id": "n1", "lat": 19.0 + 6 * STEP, "lon": 73.0 + 3 * STEP, "tags": {"amenity": "hospital", "name": "North Hospital"}},
        {"osm_id": "n2", "lat": 19.0 + 1 * STEP, "lon": 73.0 + 6 * STEP, "tags": {"amenity": "hospital", "name": "East Clinic"}},
        {"osm_id": "n3", "lat": 19.0 + 3 * STEP, "lon": 73.0 + 3 * STEP, "tags": {"amenity": "hospital", "name": "Island Hospital"}},
    ]
    monkeypatch.setattr(lifeline.osm, "points", lambda bbox, sel, budget: facs)
    return G


def payload(flood):
    return {"kind": "lifeline", "params": {"place": {"name": "Gridtown", "bbox": [72.998, 18.998, 73.008, 19.008]},
            "hub": {"lat": 19.0, "lon": 73.003}, "facility_types": ["hospital"], "flood": flood}}


def test_lifeline_end_to_end(authed, grid_world):
    # Flood the middle rows 2-4 across columns 1-5: the straight road north is cut; the edges at columns 0/6 remain.
    flood = {"source": "circle", "lat": 19.0 + 3 * STEP, "lon": 73.0 + 3 * STEP, "radius_m": 240}
    a = authed.post("/api/analyses", json=payload(flood)).json()["analysis"]
    assert a["status"] == "succeeded", a.get("error")
    res = {f["name"]: f for f in a["result"]["facilities"]}
    assert res["Island Hospital"]["status"] == "cut_off" and res["Island Hospital"]["flooded"]
    north = res["North Hospital"]
    assert north["status"] == "limited" and north["detour_factor"] >= 1.2 and north["crisis_m"] > north["baseline_m"]
    assert res["East Clinic"]["status"] == "accessible"
    s = a["result"]["summary"]
    assert (s["total"], s["accessible"], s["limited"], s["cut_off"]) == (3, 1, 1, 1) and s["roads_blocked_km"] > 0
    gj = json.loads(authed.get(f"/api/analyses/{a['id']}/files/lifeline.geojson").content)
    layers = {f["properties"]["layer"] for f in gj["features"]}
    assert layers == {"flood", "blocked_road", "route_baseline", "route_crisis", "facility", "hub"}
    fac = [f["properties"] for f in gj["features"] if f["properties"]["layer"] == "facility"]
    assert all({"id", "name", "status"} <= set(p) for p in fac)


def test_hub_inside_flood_fails(authed, grid_world):
    flood = {"source": "circle", "lat": 19.0, "lon": 73.003, "radius_m": 300}
    a = authed.post("/api/analyses", json=payload(flood)).json()["analysis"]
    assert a["status"] == "failed" and a["error"]["code"] == "hub_flooded"


def test_default_hub_moves_to_dry_ground(authed, grid_world):
    # No hub given and the flood sits on the place centre: start from the nearest dry, connected road instead.
    p = payload({"source": "circle", "lat": 19.003, "lon": 73.003, "radius_m": 150})
    del p["params"]["hub"]
    a = authed.post("/api/analyses", json=p).json()["analysis"]
    assert a["status"] == "succeeded", a.get("error")
    hub = a["result"]["hub"]
    assert hub["moved_km"] > 0.1
    assert any("nearest dry road" in c for c in a["result"]["briefing"]["caveats"])


def test_detection_flood_source_must_be_owned(client, grid_world):
    from tests.conftest import signup
    signup(client, "one@example.org")
    from app.db import session_scope
    from app.models import Analysis, AnalysisFile, User
    with session_scope() as db:
        other = User(email="other@example.org")
        db.add(other)
        db.flush()
        det = Analysis(user_id=other.id, kind="detection", status="succeeded", title="x", place_name="x", lat=19.0, lon=73.0,
                       bbox=[72.999, 18.999, 73.007, 19.007], params={})
        db.add(det)
        db.flush()
        db.add(AnalysisFile(analysis_id=det.id, name="flood.geojson", content_type="application/geo+json", size=1,
                            data=json.dumps({"type": "FeatureCollection", "features": [
                                {"type": "Feature", "geometry": box(73.0, 19.002, 73.006, 19.004).__geo_interface__}]})
                            .encode()))
        det_id = det.id
    a = client.post("/api/analyses", json=payload({"source": "detection", "analysis_id": det_id})).json()["analysis"]
    assert a["status"] == "failed" and a["error"]["code"] == "bad_flood_source"


def _overpass_ways():
    # Two-way residential street a-b-c plus a one-way spur c->d; ~111 m per 0.001 deg of latitude.
    nodes = [{"type": "node", "id": i, "lat": 19.0 + 0.001 * k, "lon": 73.0} for k, i in enumerate((1, 2, 3, 4))]
    ways = [{"type": "way", "id": 10, "nodes": [1, 2, 3], "tags": {"highway": "residential"}},
            {"type": "way", "id": 11, "nodes": [3, 4], "tags": {"highway": "residential", "oneway": "yes"}}]
    return {"elements": nodes + ways}


def test_load_network_builds_graph_from_our_overpass_client(monkeypatch):
    queries = []
    monkeypatch.setattr(lifeline.osm, "overpass", lambda q, **kw: queries.append(q) or _overpass_ways())
    G = lifeline.load_network([72.999, 18.999, 73.001, 19.004])
    assert '"highway"' in queries[0] and "way" in queries[0]
    assert G.has_edge(1, 3) and G.has_edge(3, 1) and G.has_edge(3, 4) and not G.has_edge(4, 3)
    assert abs(G.edges[1, 3, 0]["length"] - 222) < 3 and G.graph["crs"] == "epsg:4326"


def test_load_network_errors_instead_of_hanging(monkeypatch):
    monkeypatch.setattr(lifeline.osm, "overpass", lambda q, **kw: {"elements": []})
    with pytest.raises(lifeline.AnalysisError) as e:
        lifeline.load_network([72.999, 18.999, 73.001, 19.004])
    assert e.value.code == "no_roads"

    def down(q, **kw):
        raise lifeline.UpstreamError("OpenStreetMap", "all Overpass mirrors failed")
    monkeypatch.setattr(lifeline.osm, "overpass", down)
    with pytest.raises(lifeline.AnalysisError) as e:
        lifeline.load_network([72.999, 18.999, 73.001, 19.004])
    assert e.value.code == "upstream_unavailable"


def test_lifeline_headline_grammar():
    from app.services import briefing
    s = {"total": 26, "cut_off": 1, "limited": 1, "accessible": 24, "roads_blocked_km": 1.0}
    h = briefing.lifeline("around Vashi", s, [], ["hospital", "police"], [])["headline"]
    assert h == "1 of 26 hospitals and police stations around Vashi is cut off and 1 needs a detour of at least 20%."


def test_lifeline_bullets_singular_and_truncation():
    from app.services import briefing
    fac = [{"name": f"H{i}", "flooded": True, "status": "cut_off", "detour_factor": None} for i in range(5)]
    fac.append({"name": "Dry", "flooded": False, "status": "cut_off", "detour_factor": None})
    s = {"total": 6, "cut_off": 6, "limited": 0, "accessible": 0, "roads_blocked_km": 1.0}
    bullets = briefing.lifeline("in X", s, fac, ["hospital"], [])["bullets"]
    assert "5 facilities stand inside the flood area: H0, H1, H2, H3 and 1 more." in bullets
    assert "1 more is on dry ground but every road to it crosses water: Dry." in bullets
    # OSM names such as "… Hospital and Icu." must not end in ".." (and a list cut short says how many remain).
    fac[3]["name"], fac[5]["name"] = "Lotus Hospital and Icu.", "St. Mary Pvt. Ltd."
    bullets = briefing.lifeline("in X", s, fac, ["hospital"], [])["bullets"]
    assert "5 facilities stand inside the flood area: H0, H1, H2, Lotus Hospital and Icu and 1 more." in bullets
    assert "1 more is on dry ground but every road to it crosses water: St. Mary Pvt. Ltd." in bullets


@pytest.fixture
def mirrors(monkeypatch, tmp_path):
    """Overpass with scripted mirrors: `mirrors(fn)` makes fn(url) the reply, and returns the list of URLs asked."""
    from app.config import get_settings
    from app.services import osm

    monkeypatch.setattr(type(get_settings()), "http_cache", tmp_path)
    monkeypatch.setattr(osm, "HEDGE_S", 0.05)
    monkeypatch.setattr(osm.time, "sleep", lambda s: None)
    asked = []

    def install(fn):
        class Client:
            def post(self, url, **kw):
                asked.append(url)
                return fn(url)
        monkeypatch.setattr(osm, "_client", Client())
        return asked
    return install


def test_overpass_passes_over_every_kind_of_failure_and_caches_only_the_answer(mirrors):
    import httpx

    from app.services import osm

    bad = [httpx.Response(504), httpx.Response(200, text="<html>overloaded</html>"),
           httpx.Response(200, text='{"elements": [1, }'), httpx.Response(200, json={"rows": []}),
           httpx.Response(200, json={"elements": [], "remark": "runtime error: Query timed out"})]
    asked = mirrors(lambda url: bad.pop(0) if bad else httpx.Response(200, json={"elements": [1]}))
    assert osm.overpass("q") == {"elements": [1]} and len(asked) == 6
    assert osm.overpass("q") == {"elements": [1]} and len(asked) == 6  # from the cache
    cached = next(osm.get_settings().http_cache.rglob("*.json"))
    cached.write_text('{"elements": [')  # a damaged file is asked for again, not failed on forever
    assert osm.overpass("q") == {"elements": [1]} and len(asked) == 7


def test_overpass_does_not_wait_for_a_silent_mirror(mirrors):
    import threading

    import httpx

    from app.services import osm

    release = threading.Event()

    def reply(url):
        if url == osm.MIRRORS[0]:
            release.wait(10)
            return httpx.Response(504)
        return httpx.Response(200, json={"elements": [2]})

    mirrors(reply)
    start = time.monotonic()
    assert osm.overpass("slow") == {"elements": [2]}
    assert time.monotonic() - start < 5
    release.set()


def test_overpass_gives_up_when_its_budget_is_spent(mirrors):
    import httpx

    from app.services import osm
    from app.services.http import UpstreamError

    mirrors(lambda url: httpx.Response(502))
    with pytest.raises(UpstreamError):
        osm.overpass("down", budget=0.3)


def test_facilities_of_every_type_come_from_one_query(monkeypatch):
    from app.services import osm

    calls = []
    pts = [{"osm_id": "n1", "lat": 0, "lon": 0, "tags": {"healthcare": "hospital", "amenity": "clinic", "name": "A"}},
           {"osm_id": "n2", "lat": 0, "lon": 0, "tags": {"amenity": "school"}}]
    monkeypatch.setattr(osm, "points", lambda bbox, sels, budget: calls.append(sels) or pts)
    got = lifeline.facilities_for([0, 0, 1, 1], ["hospital", "clinic", "school"], [])
    assert len(calls) == 1 and [(f["id"], f["type"], f["name"]) for f in got] == [("n1", "hospital", "A"), ("n2", "school", "School")]


def test_lifeline_level_grows_with_the_share_cut_off():
    from app.services.lifeline import level_for
    s = lambda cut, lim, total=48: {"total": total, "cut_off": cut, "limited": lim}  # noqa: E731
    assert level_for(s(0, 0)) == "none"
    assert level_for(s(1, 0)) == "moderate"   # one school of 48 is not "high"
    assert level_for(s(5, 0)) == "high"       # >= 10%
    assert level_for(s(15, 0)) == "severe"    # >= 30%
    assert level_for(s(0, 10)) == "moderate" and level_for(s(0, 3)) == "low"
    assert level_for(s(15, 0), scenario=True) == "scenario"
