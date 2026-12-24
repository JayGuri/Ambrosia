import numpy as np

from app.services.raster import Grid, make_grid
from app.services.sar import detect as d

RNG = np.random.default_rng(7)
GRID = Grid((68.0, 27.0, 68.2, 27.2), 200, 200)


def scene(flood_box=(slice(50, 120), slice(40, 140))):
    pre = RNG.normal(-9, 1.0, (200, 200)).astype("float32")      # land
    post = pre + RNG.normal(0, 0.8, (200, 200)).astype("float32")
    post[flood_box] = RNG.normal(-21, 1.0, post[flood_box].shape)  # new open water
    return pre, post


def test_otsu_splits_bimodal():
    x = np.concatenate([RNG.normal(-10, 1, 5000), RNG.normal(0, 1, 5000)])
    assert -6.5 < d.otsu(x) < -3.5


def test_detects_synthetic_flood_area_and_location():
    pre, post = scene()
    zeros = np.zeros_like(pre)
    det = d.detect(pre, post, zeros, zeros)
    assert det.method == "otsu" and d.THRESHOLD_RANGE[0] <= det.threshold_db <= d.THRESHOLD_RANGE[1]
    truth = np.zeros_like(det.flood)
    truth[50:120, 40:140] = True
    iou = (det.flood & truth).sum() / (det.flood | truth).sum()
    assert iou > 0.95
    km2 = float((det.flood * GRID.pixel_area_km2()).sum())
    expected = float((truth * GRID.pixel_area_km2()).sum())
    assert abs(km2 - expected) / expected < 0.05
    top = d.patches(det.flood, GRID)[0]
    assert 27.11 < top["lat"] < 27.15 and 68.03 < top["lon"] < 68.14


def test_no_change_means_no_flood():
    pre, _ = scene()
    post = pre + RNG.normal(0, 0.8, pre.shape).astype("float32")
    zeros = np.zeros_like(pre)
    det = d.detect(pre, post, zeros, zeros)
    assert det.method == "fixed" and det.flood.sum() == 0
    assert d.severity(0.0, 0.0) == "none"


def test_permanent_water_and_steep_slopes_are_excluded():
    pre, post = scene()
    occ = np.zeros_like(pre)
    occ[50:120, 40:90] = 90          # river already there
    slope = np.zeros_like(pre)
    slope[50:120, 90:140] = 12       # hillside / radar shadow
    det = d.detect(pre, post, occ, slope)
    assert det.flood.sum() == 0
    assert det.permanent[50:120, 40:90].all()


def test_speckle_is_removed():
    pre = RNG.normal(-9, 1.0, (200, 200)).astype("float32")
    post = pre.copy()
    post[::17, ::23] = -25            # isolated single-pixel drops
    zeros = np.zeros_like(pre)
    assert d.detect(pre, post, zeros, zeros).flood.sum() == 0


def test_nan_regions_are_invalid_not_flood():
    pre, post = scene()
    post[:, :30] = np.nan
    zeros = np.zeros_like(pre)
    det = d.detect(pre, post, zeros, zeros)
    assert not det.valid[:, :30].any() and not det.flood[:, :30].any()


def test_levels_confidence_and_depth():
    pre, post = scene()
    zeros = np.zeros_like(pre)
    det = d.detect(pre, post, zeros, zeros)
    assert d.depth_proxy(det)["category"] == "strong"
    assert d.confidence(det, 4, 3, 1.0)["level"] == "high"
    assert d.confidence(det, 1, 1, 0.5)["level"] == "low"
    assert d.severity(30, 25) == "severe" and d.severity(3, 1) == "low"


def test_to_db_and_grid():
    assert np.allclose(d.to_db(np.array([1.0, 0.1, 0.01])), [0, -10, -20])
    assert np.isnan(d.to_db(np.array([0.0])))[0]
    g = make_grid([68.0, 27.0, 69.0, 28.0], 20, max_px=1000)
    assert max(g.width, g.height) <= 1000 and abs(g.resolution_m - 111) < 15
    assert abs(float(g.pixel_area_km2().sum() * g.width) - 11_000) / 11_000 < 0.03


def test_briefing_preposition_follows_clipping():
    from app.services import briefing
    assert briefing.where({"name": "Larkana District", "boundary": {"type": "Polygon"}}) == "in Larkana District"
    assert briefing.where({"name": "Larkana District"}) == "around Larkana District"


def test_shallow_and_narrow_water_is_kept():
    pre = np.full((200, 200), -9.0, dtype="float32")
    post = pre.copy()
    post[20:60, 20:60] = -14.5      # wind-roughened or shallow: 5 dB darker, but not as dark as calm water
    post[100:102, 20:180] = -20     # a flooded channel two pixels wide
    zeros = np.zeros_like(pre)
    flood = d.detect(pre, post, zeros, zeros).flood
    assert flood[21:59, 21:59].all() and flood[100:102, 21:179].all()
    assert flood.sum() < 1.02 * (40 * 40 + 2 * 160)


def test_majority_filter_cannot_spill_into_excluded_pixels():
    pre, post = scene()
    occ = np.zeros_like(pre)
    occ[80, :] = 90                  # a permanent stream one pixel wide through the flood
    det = d.detect(pre, post, occ, np.zeros_like(pre))
    assert not det.flood[80].any() and det.flood[79, 50:130].all()
