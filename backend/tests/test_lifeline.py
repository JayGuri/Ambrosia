"""Lifeline routing on a synthetic street grid: blocking roads must produce detours and cut-offs."""

import contextlib
import json
import time

import numpy as np
import pytest
from shapely.geometry import box

from app.services import lifeline, roads

STEP = 0.001  # ~111 m


def overpass_file(tmp_path, elements, name="roads.json"):
    path = tmp_path / name
    path.write_text(json.dumps({"elements": elements}), encoding="utf-8")
    return path


def street_grid(tmp_path, n=7):
    """n x n two-way street grid around (73.0, 19.0), point id = r * n + c + 1, segments ~111 m."""
    nodes = [{"type": "node", "id": r * n + c + 1, "lon": 73.0 + c * STEP, "lat": 19.0 + r * STEP} for r in range(n) for c in range(n)]
    rows = [{"type": "way", "id": 100 + r, "nodes": [r * n + c + 1 for c in range(n)], "tags": {"highway": "residential", "name": f"Row {r}"}}
            for r in range(n)]
    cols = [{"type": "way", "id": 200 + c, "nodes": [r * n + c + 1 for r in range(n)], "tags": {"highway": "residential", "name": f"Col {c}"}}
            for c in range(n)]
    return roads.read(overpass_file(tmp_path, rows + cols + nodes))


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
def grid_world(monkeypatch, tmp_path):
    G = street_grid(tmp_path)
    monkeypatch.setattr(lifeline, "load_network", lambda bbox, user_id, caveats: G)
    facs = [  # row 6 col 3 is straight north of the hub at row 0 col 3
        {"osm_id": "n1", "lat": 19.0 + 6 * STEP, "lon": 73.0 + 3 * STEP, "tags": {"amenity": "hospital", "name": "North Hospital"}},
        {"osm_id": "n2", "lat": 19.0 + 1 * STEP, "lon": 73.0 + 6 * STEP, "tags": {"amenity": "hospital", "name": "East Clinic"}},
        {"osm_id": "n3", "lat": 19.0 + 3 * STEP, "lon": 73.0 + 3 * STEP, "tags": {"amenity": "hospital", "name": "Island Hospital"}},
    ]
    monkeypatch.setattr(lifeline.osm, "points", lambda bbox, sel, **kw: facs)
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


def spur():
    # Two-way street 1-2-3, a one-way spur 3->4, a separate street 8-9, and a node nobody sent. ~111 m a step.
    nodes = [{"type": "node", "id": i, "lat": 19.0 + 0.001 * k, "lon": 73.0} for k, i in enumerate((1, 2, 3, 4))]
    nodes += [{"type": "node", "id": i, "lat": 19.5, "lon": 73.0 + i / 1000} for i in (8, 9)]
    ways = [{"type": "way", "id": 10, "nodes": [1, 2, 3, 77], "tags": {"highway": "residential", "name": "Main Street"}},
            {"type": "way", "id": 11, "nodes": [4, 3], "tags": {"highway": "primary_link", "oneway": "-1"}},
            {"type": "way", "id": 12, "nodes": [8, 9], "tags": {"highway": "residential"}}]
    return ways + nodes


def test_read_builds_the_directed_network(tmp_path):
    net = roads.read(overpass_file(tmp_path, spur()))
    assert net.n == 4  # the separate street is not part of the network
    links = {(round(net.y[u] - 19, 3), round(net.y[v] - 19, 3)) for u, v in zip(net.u, net.v, strict=True)}
    assert links == {(0, .001), (.001, 0), (.001, .002), (.002, .001), (.002, .003)}  # the spur runs one way only
    assert np.allclose(net.length, 111.2, atol=0.1)
    assert net.names[:2] == ["Main Street", "an unnamed primary road"]
    start = int(net.nearest(73.0, 19.003, among=net.main_part())[0][0])
    assert net.y[start] == pytest.approx(19.002)  # never the end of a one-way spur: nothing can be reached from there
    metres, before = net.distances(start)
    end = int(net.nearest(73.0, 19.003)[0][0])
    assert metres[end] == pytest.approx(111.2, abs=0.1) and roads.route(before, end) == [start, end]


@pytest.mark.parametrize("elements", [[{"type": "node", "id": "x", "lat": 1, "lon": 1}], [[[]]], [{"id": 1}],
                                      [{"type": "node", "id": 1, "lat": float("nan"), "lon": 1}], [{"type": "way", "id": 1, "nodes": 5}],
                                      [{"type": "node", "id": 2**70, "lat": 1, "lon": 1}]])
def test_read_refuses_malformed_files(tmp_path, elements):
    with pytest.raises(ValueError):
        roads.read(overpass_file(tmp_path, elements))


def test_reopen_first_prefers_the_stretch_that_reconnects_most(tmp_path):
    """Column 3 leads north from the hub through the water; a second, longer flooded road serves one facility."""
    pt = lambda i, x, y: {"type": "node", "id": i, "lon": 73 + x * STEP, "lat": 19 + y * STEP}  # noqa: E731
    way = lambda i, name, *n: {"type": "way", "id": i, "nodes": list(n), "tags": {"highway": "primary", "name": name}}  # noqa: E731
    net = roads.read(overpass_file(tmp_path, [
        pt(1, 0, 0), pt(2, 0, 4), pt(3, 0, 5), pt(4, 1, 5), pt(5, 9, 0), pt(6, 9, 9),
        way(10, "Bridge Road", 1, 2), way(11, "Hill Road", 2, 3, 4), way(12, "East Road", 1, 5), way(13, "Long Road", 5, 6)]))
    at = lambda x, y: int(net.nearest(73 + x * STEP, 19 + y * STEP)[0][0])  # noqa: E731
    closed = np.array([net.names[w] in ("Bridge Road", "Long Road") for w in net.way])
    stranded = {"a": at(0, 5), "b": at(1, 5), "c": at(9, 9)}
    steps = roads.reopen_first(net, at(0, 0), closed, stranded)
    assert [(s["roads"], sorted(s["reconnects"])) for s in steps] == [(["Bridge Road"], ["a", "b"]), (["Long Road"], ["c"])]
    assert steps[0]["flooded_m"] == pytest.approx(445, abs=2) and steps[0]["geometry"]["type"] == "LineString"
    # The promise must hold: with only that stretch cleared, those facilities (and no others) are back.
    cleared = ~closed | np.array([net.names[w] == "Bridge Road" for w in net.way])
    metres, _ = net.distances(at(0, 0), open_=cleared)
    assert [f for f, p in stranded.items() if np.isfinite(metres[p])] == ["a", "b"]
    assert roads.reopen_first(net, at(0, 0), closed, {}) == []


def test_lifeline_reports_what_to_reopen(authed, grid_world):
    # Water across every street between the hub (row 0) and row 6 strands the North Hospital on dry ground.
    a = authed.post("/api/analyses", json=payload({"source": "circle", "lat": 19.0 + 3 * STEP, "lon": 73.003, "radius_m": 325})).json()["analysis"]
    assert a["status"] == "succeeded", a.get("error")
    first = a["result"]["reopen"][0]
    assert first["rank"] == 1 and [f["name"] for f in first["reconnects"]] == ["North Hospital"] and first["flooded_m"] > 0
    assert any(b.startswith("Reopen first: ") and b.endswith("reconnects North Hospital.") for b in a["result"]["briefing"]["bullets"])
    layers = json.loads(authed.get(f"/api/analyses/{a['id']}/files/lifeline.geojson").content)["features"]
    assert [f["properties"]["rank"] for f in layers if f["properties"]["layer"] == "reopen"] == [1]


def test_load_network_errors_instead_of_hanging(monkeypatch):
    monkeypatch.setattr(lifeline.osm, "overpass", lambda q, **kw: None)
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
    h = briefing.lifeline("around Vashi", {**s, "cut_off": 0, "limited": 0}, [], ["clinic", "hospital", "school"], [])["headline"]
    assert h == "All 26 clinics, hospitals and more around Vashi stay reachable by road from the hub."
    by = {t: {"total": n, "cut_off": 0, "limited": 0} for t, n in (("clinic", 1), ("hospital", 17), ("school", 8))}
    h = briefing.lifeline("around Vashi", {**s, "by_type": by}, [], ["clinic", "fire_station", "hospital", "school"], [])["headline"]
    assert h.startswith("1 of 26 hospitals, schools and more around Vashi is cut off")  # no fire stations were found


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
            @contextlib.contextmanager
            def stream(self, method, url, **kw):
                asked.append(url)
                yield fn(url)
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
    assert not list(osm.cached_file("").parent.glob("*.part"))  # failed downloads don't pile up on a small disk


def test_facilities_of_every_type_come_from_one_query(monkeypatch):
    from app.services import osm

    calls = []
    pts = [{"osm_id": "n1", "lat": 0, "lon": 0, "tags": {"healthcare": "hospital", "amenity": "clinic", "name": " A \u00a0  1 "}},
           {"osm_id": "n2", "lat": 0, "lon": 0, "tags": {"amenity": "school"}}]
    monkeypatch.setattr(osm, "points", lambda bbox, sels, **kw: calls.append(sels) or pts)
    got = lifeline.facilities_for([0, 0, 1, 1], ["hospital", "clinic", "school"], [])
    assert len(calls) == 1 and [(f["id"], f["type"], f["name"]) for f in got] == [("n1", "hospital", "A 1"), ("n2", "school", "School")]


def test_lifeline_level_grows_with_the_share_cut_off():
    from app.services.lifeline import level_for
    s = lambda cut, lim, total=48: {"total": total, "cut_off": cut, "limited": lim}  # noqa: E731
    assert level_for(s(0, 0)) == "none"
    assert level_for(s(1, 0)) == "moderate"   # one school of 48 is not "high"
    assert level_for(s(5, 0)) == "high"       # >= 10%
    assert level_for(s(15, 0)) == "severe"    # >= 30%
    assert level_for(s(0, 10)) == "moderate" and level_for(s(0, 3)) == "low"
    assert level_for(s(15, 0), scenario=True) == "scenario"


def test_caps_on_places_and_drawn_roads_are_disclosed(authed, grid_world, monkeypatch):
    flood = {"source": "circle", "lat": 19.0 + 3 * STEP, "lon": 73.0 + 3 * STEP, "radius_m": 240}
    full = authed.post("/api/analyses", json=payload(flood)).json()["analysis"]["result"]
    assert "nearest to where" not in str(full["briefing"]["caveats"]) and "map draws" not in str(full["briefing"]["caveats"])
    monkeypatch.setattr(lifeline, "MAX_FACILITIES", 2)
    monkeypatch.setattr(lifeline, "MAX_CLOSED_DRAWN", 1)
    a = authed.post("/api/analyses", json=payload(flood)).json()["analysis"]
    notes = " ".join(a["result"]["briefing"]["caveats"])
    assert "lists 3 such places here. This run checked the 2 nearest" in notes and "map draws the 1 with" in notes
    assert a["result"]["summary"]["total"] == 2
    assert a["result"]["summary"]["roads_blocked_km"] == full["summary"]["roads_blocked_km"]  # every closed road still counts
    gj = json.loads(authed.get(f"/api/analyses/{a['id']}/files/lifeline.geojson").content)
    assert sum(f["properties"]["layer"] == "blocked_road" for f in gj["features"]) == 1
