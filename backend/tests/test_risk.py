import json

import numpy as np
import pytest
from shapely.geometry import box, mapping

from app.services import osm, risk
from app.services.http import iter_features
from app.services.raster import Grid

BBOX = [73.6, 16.2, 73.8, 16.4]


def test_levels_and_singular():
    assert [risk.level_for(s) for s in (5, 20, 40, 60, 90)] == ["none", "low", "moderate", "high", "severe"]
    assert osm._singular("counties") == "county" and osm._singular("districts") == "district"
    assert osm._singular("sub-district") == "sub-district" and osm._singular("process") == "process"


def test_low_lying_flags_valley_not_ridge():
    g = Grid((73.0, 16.0, 73.2, 16.2), 200, 200)
    x = np.abs(np.linspace(-1, 1, 200))
    dem = np.tile(x * 200, (200, 1)).astype("float32")  # V-shaped valley, floor at column 100
    low = risk.low_lying(dem, g)
    assert low[:, 98:102].all() and not low[:, :20].any()


def test_unit_metrics_sums_per_unit():
    labels = np.array([[1, 1, 2, 2], [1, 1, 2, 0]])
    area = np.ones_like(labels, dtype=float)
    low = np.array([[True, False, True, True], [False, False, False, False]])
    slope = np.zeros(labels.shape)
    occ = np.array([[0, 0, 90, 10], [0, 0, 0, 0]], dtype=float)
    lc = np.array([[50, 0, 0, 0], [0, 0, 50, 0]])
    pop = np.array([[100, 0, 10, 10], [0, 0, 0, 0]], dtype=float)
    m1, m2 = risk.unit_metrics(labels, 2, area, low, slope, occ, lc, pop)
    assert m1["area_km2"] == 4 and m1["low_lying_pct"] == 25 and m1["built_pct"] == 25 and m1["population"] == 100
    # unit 2: one permanent-water pixel is excluded from land; one of two land pixels is low and seasonal
    assert m2["low_lying_pct"] == 50 and m2["water_recurrence_pct"] == 50 and m2["pop_low_share"] == 0.5


def test_score_monotonic_and_drivers():
    base = {"area_km2": 100, "low_lying_pct": 10, "steep_pct": 0, "built_pct": 2, "water_recurrence_pct": 0,
            "population": 20_000, "pop_low_share": 0.1}
    wet = {**base, "low_lying_pct": 70, "water_recurrence_pct": 12, "pop_low_share": 0.7}
    a, b = risk.score(base, 0, 2), risk.score(wet, 120, 0)
    assert b["score"] > a["score"] and b["hazard"] > a["hazard"]
    assert any("low-lying" in d for d in b["drivers"]) and any("rain" in d for d in b["drivers"])
    assert 0 <= a["score"] <= 100 and a["level"] in ("none", "low")
    # missing population degrades to built-up exposure, never crashes
    assert risk.score({**base, "population": None, "pop_low_share": None}, None, None)["vulnerability"] == 0


def test_grid_units_cover_bbox():
    cells = osm.grid_units([0, 0, 2, 1], target=8)
    assert len(cells) >= 4 and abs(sum(c["geometry"].area for c in cells) - 2) < 1e-9
    assert cells[0]["name"].startswith("Cell ")


@pytest.fixture
def sources(monkeypatch):
    left, right = box(73.6, 16.2, 73.7, 16.4), box(73.7, 16.2, 73.8, 16.4)
    monkeypatch.setattr(risk.places, "country_iso3", lambda lat, lon: "IND")
    monkeypatch.setattr(risk.osm, "geoboundaries_units", lambda bbox, iso3: ("ADM3", "sub-district", [
        {"id": "w", "name": "Westvale", "geometry": left}, {"id": "e", "name": "Eastford", "geometry": right}]))
    monkeypatch.setattr(risk.osm, "points", lambda bbox, sel: [{"osm_id": "n1", "lat": 16.3, "lon": 73.75, "tags": {}}])
    monkeypatch.setattr(risk, "rain_72h", lambda pts: [10.0, 140.0])

    def anc(collection, asset, grid, resampling, nodata=None):
        shape = (grid.height, grid.width)
        if collection.startswith("cop-dem"):
            cols = np.linspace(0, 1, shape[1])
            return np.tile(np.where(cols < 0.5, 300 + 400 * cols, 20.0), (shape[0], 1)).astype("float32")
        if collection == "jrc-gsw":
            return np.zeros(shape, dtype="float32")
        return np.full(shape, 50.0 if collection == "esa-worldcover" else np.nan, dtype="float32")

    monkeypatch.setattr(risk, "_ancillary", anc)
    monkeypatch.setattr(risk, "read", lambda href, grid, **kw: np.full((grid.height, grid.width), 2.0, dtype="float32"))


def test_risk_end_to_end(authed, sources):
    r = authed.post("/api/analyses", json={"kind": "risk", "params": {"place": {"name": "Test, India", "bbox": BBOX}}})
    a = r.json()["analysis"]
    assert a["status"] == "succeeded", a.get("error")
    res = a["result"]
    assert res["unit_label"] == "sub-district" and res["boundary_source"] == "geoBoundaries"
    east, west = res["districts"]
    assert east["name"] == "Eastford" and east["score"] > west["score"]  # flat, wet, rainy side ranks first
    assert east["hospitals"] == 1 and west["hospitals"] == 0 and east["rain_72h_mm"] == 140
    gj = json.loads(authed.get(f"/api/analyses/{a['id']}/files/districts.geojson").content)
    props = {f["properties"]["id"]: f["properties"] for f in gj["features"]}
    assert set(props) == {"w", "e"} and props["e"]["level"] == east["level"]
    assert res["briefing"]["headline"].startswith("Eastford is the highest-risk sub-district")
    assert east["flooded_pct"] is None and "flood_source" not in res  # no detection of mine overlaps


def test_risk_reports_observed_flooding_from_my_detection(authed, sources, monkeypatch):
    from app import jobs
    from tests.test_analyses_api import detection_payload
    flood = {"type": "FeatureCollection", "features": [
        {"type": "Feature", "geometry": json.loads(json.dumps(box(73.7, 16.2, 73.75, 16.4).__geo_interface__)),
         "properties": {}}]}
    monkeypatch.setitem(jobs.RUNNERS, "detection", lambda ctx, p: jobs.JobOutput(
        result={}, headline="x", level="high", files={"flood.geojson": (json.dumps(flood).encode(), "application/geo+json")}))
    det = authed.post("/api/analyses", json=detection_payload(place={"name": "Test, India", "bbox": BBOX})).json()["analysis"]
    a = authed.post("/api/analyses", json={"kind": "risk", "params": {"place": {"name": "Test, India", "bbox": BBOX}}}).json()["analysis"]
    res = a["result"]
    by = {d["name"]: d for d in res["districts"]}
    assert abs(by["Eastford"]["flooded_pct"] - 50) < 0.5 and by["Westvale"]["flooded_pct"] == 0
    assert any("flooded now" in d for d in by["Eastford"]["drivers"])
    assert res["flood_source"]["analysis_id"] == det["id"]


def test_boundary_files_are_read_one_feature_at_a_time(tmp_path):
    feats = [{"type": "Feature", "properties": {"shapeName": n, "shapeID": n}, "geometry": g} for n, g in [
        ("KĀGAL", mapping(box(73.6, 16.2, 73.7, 16.4))), ("far away", mapping(box(10, 10, 11, 11))),
        ("broken", None), ("Shirol ]},{", mapping(box(73.7, 16.2, 73.8, 16.4)))]]
    path = tmp_path / "adm.geojson"
    for indent in (None, 2):
        path.write_text(json.dumps({"type": "FeatureCollection", "features": feats}, indent=indent, ensure_ascii=False),
                        encoding="utf-8")
        for chunk in (1, 7, 1 << 20):  # features split across reads at every possible place
            assert list(iter_features(path, chunk)) == json.loads(json.dumps(feats))
    assert [u["name"] for u in osm._units_in(path, box(*BBOX), "IND", "ADM3")] == ["Kāgal", "Shirol ]},{"]
    for bad in ("<html>busy</html>", '{"features": [{"type": "Fea'):
        path.write_text(bad, encoding="utf-8")
        with pytest.raises(ValueError):
            list(iter_features(path))


def test_browser_rain_goes_to_the_nearest_unit():
    sent = [{"lat": 16.0, "lon": 73.0, "mm": 5.04}, {"lat": 16.0, "lon": 74.0, "mm": 80.0}]
    assert risk.nearest_rain(sent, [(16.1, 73.2), (15.9, 73.9)]) == [5.0, 80.0]
