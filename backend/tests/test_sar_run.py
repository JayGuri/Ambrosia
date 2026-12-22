"""Detection runner end to end through the API, with the satellite archive replaced by synthetic rasters."""

import json

import numpy as np
import pytest

from app.services.sar import run as sar_run

BBOX = [68.0, 27.4, 68.1, 27.5]


def item(i, orbit, collection="sentinel-1-rtc"):
    return {"id": f"{collection}-{i}", "collection": collection, "bbox": [67.5, 27.0, 68.5, 28.0],
            "properties": {"sat:orbit_state": orbit}, "assets": {"vv": {"href": f"{collection}/{i}"}}}


@pytest.fixture
def archive(monkeypatch):
    rng = np.random.default_rng(1)

    def search(collection, bbox, start=None, end=None, **kw):
        if collection != "sentinel-1-rtc":
            return [item(0, None, collection)]
        post = start >= "2022-08-01"
        return [item(f"{'post' if post else 'pre'}{k}", "descending") for k in range(3)] + [item("asc", "ascending")]

    def read(href, grid, **kw):
        shape = (grid.height, grid.width)
        if href.startswith("jrc-gsw") or href.startswith("cop-dem"):
            return np.zeros(shape, dtype="float32")
        lin = 10 ** (rng.normal(-9, 1, shape) / 10)
        if "post" in href:
            lin[: shape[0] // 2, : shape[1] // 2] = 10 ** (-21 / 10)
        return lin.astype("float32")

    monkeypatch.setattr(sar_run.pc, "search", search)
    monkeypatch.setattr(sar_run.pc, "signed_href", lambda it, asset: it["assets"].get(asset, {"href": it["collection"]})["href"])
    monkeypatch.setattr(sar_run, "read", read)


def payload():
    return {"kind": "detection", "params": {"place": {"name": "Larkana, Pakistan", "bbox": BBOX},
            "pre": {"start": "2022-06-01", "end": "2022-06-30"}, "post": {"start": "2022-08-25", "end": "2022-09-10"}}}


def test_detection_end_to_end(authed, archive):
    a = authed.post("/api/analyses", json=payload()).json()["analysis"]
    assert a["status"] == "succeeded", a.get("error")
    res = a["result"]
    st = res["stats"]
    assert st["orbit"] == "descending" and st["scenes_pre"] == 3 and st["scenes_post"] == 3
    assert 0.2 < st["flood_km2"] / st["aoi_km2"] < 0.3          # a quarter of the box was flooded
    assert res["severity"] == "severe" and a["level"] == "severe"
    assert res["briefing"]["headline"].startswith(f"{st['flood_km2']:,.1f} km²")
    gj = json.loads(authed.get(f"/api/analyses/{a['id']}/files/flood.geojson").content)
    assert gj["features"] and gj["features"][0]["properties"]["level"]
    assert authed.get(f"/api/analyses/{a['id']}/files/overlay.png").content[:4] == b"\x89PNG"
    # Second run of the same area compares with the first.
    b = authed.post("/api/analyses", json=payload()).json()["analysis"]
    assert b["result"]["comparison"]["previous_id"] == a["id"]


def test_no_common_orbit_fails_cleanly(authed, monkeypatch):
    monkeypatch.setattr(sar_run.pc, "search", lambda c, b, s=None, e=None, **k:
                        [item("x", "ascending")] if s < "2022-08-01" else [item("y", "descending")])
    a = authed.post("/api/analyses", json=payload()).json()["analysis"]
    assert a["status"] == "failed" and a["error"]["code"] == "no_scenes"


@pytest.mark.live
def test_live_sindh_2022():
    """Real Planetary Computer data: the 2022 Indus floods near Larkana. Run with -m live."""
    class Ctx:
        analysis_id = user_id = "live"
        def report(self, *a): pass
    sar_run.previous_detection = lambda *a: None
    out = sar_run.run(Ctx(), {"place": {"name": "Larkana", "bbox": [68.0, 27.4, 68.4, 27.7]},
                              "pre": {"start": "2022-06-01", "end": "2022-06-30"},
                              "post": {"start": "2022-08-25", "end": "2022-09-10"}})
    assert out.level in ("high", "severe") and out.result["stats"]["flood_km2"] > 150


def test_boundary_limits_counted_area(authed, archive):
    full = authed.post("/api/analyses", json=payload()).json()["analysis"]["result"]["stats"]
    p = payload()
    # Eastern half of the box only: the synthetic flood sits in the north-west quarter, so almost none is counted.
    p["params"]["place"]["boundary"] = {"type": "Polygon", "coordinates": [[[68.05, 27.4], [68.1, 27.4], [68.1, 27.5],
                                                                             [68.05, 27.5], [68.05, 27.4]]]}
    half = authed.post("/api/analyses", json=p).json()["analysis"]["result"]["stats"]
    assert abs(half["aoi_km2"] / full["aoi_km2"] - 0.5) < 0.05
    assert half["flood_km2"] < 0.05 * full["flood_km2"]


def test_boundary_validation(authed, archive):
    p = payload()
    p["params"]["place"]["boundary"] = {"type": "Polygon", "coordinates": [[[10, 10], [11, 10], [11, 11], [10, 10]]]}
    r = authed.post("/api/analyses", json=p)
    assert r.status_code == 422 and "overlap" in r.json()["error"]["message"]
    p["params"]["place"]["boundary"] = {"type": "Polygon", "coordinates": "nonsense"}
    assert authed.post("/api/analyses", json=p).status_code == 422
    p["params"]["place"]["boundary"] = {"type": "Point", "coordinates": [68.05, 27.45]}
    assert authed.post("/api/analyses", json=p).status_code == 202  # point places fall back to the bbox


def test_invalid_boundary_is_rejected_not_repaired(authed, archive):
    p = payload()
    bowtie = [[68.0, 27.4], [68.1, 27.5], [68.1, 27.4], [68.0, 27.5], [68.0, 27.4]]
    p["params"]["place"]["boundary"] = {"type": "Polygon", "coordinates": [bowtie]}
    r = authed.post("/api/analyses", json=p)
    assert r.status_code == 422 and "invalid" in r.json()["error"]["message"]


def test_overview_level_keeps_at_least_2x2_source_pixels_per_grid_pixel():
    from app.services.raster import overview_level
    factors = [2, 4, 8, 16, 32, 64]
    assert overview_level(10, factors, 82) == 1     # 40 m overview for an ~80 m grid
    assert overview_level(10, factors, 20) is None  # the 20 m target grid reads full resolution
    assert overview_level(10, factors, 39) is None  # a 20 m overview would leave less than 2x2 per pixel
    assert overview_level(10, factors, 40) == 0
    assert overview_level(10, [], 500) is None      # no overviews in the file


def test_summed_layers_never_read_overviews(monkeypatch, tmp_path):
    """Population is summed per grid cell; an averaged overview would undercount people."""
    import numpy as np
    import rasterio
    from rasterio.enums import Resampling
    from rasterio.transform import from_origin

    from app.services import raster
    path = tmp_path / "pop.tif"
    with rasterio.open(path, "w", driver="GTiff", width=64, height=64, count=1, dtype="float32", crs="EPSG:4326",
                       transform=from_origin(68.0, 27.064, 0.001, 0.001)) as dst:
        dst.write(np.ones((1, 64, 64), dtype="float32"))
        dst.build_overviews([2, 4, 8], Resampling.average)
    grid = raster.Grid((68.0, 27.0, 68.064, 27.064), 4, 4)  # 16x16 source pixels per cell, ~1.8 km
    assert np.allclose(raster.read(str(path), grid, resampling=Resampling.sum), 256, rtol=0.02)
    averaged = raster.read(str(path), grid, resampling=Resampling.average)  # may use an overview: still 1 per pixel
    assert np.allclose(averaged, 1)
