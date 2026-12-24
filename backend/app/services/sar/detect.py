"""Flood detection from before/after Sentinel-1 VV backscatter. Pure numpy — no I/O, fully unit-tested.

Open water is a specular reflector, so newly flooded land shows a sharp backscatter drop. A pixel is flagged
when (a) it darkened past a scene-adaptive threshold, (b) it is now water-dark in absolute terms, (c) it was
not already permanent water and (d) the terrain is flat enough for water to pond and to avoid radar shadow.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
from scipy import ndimage

from app.services.raster import Grid

# Both limits were chosen on the validation tiles of Sen1Floods11 and checked on its test tiles, see
# validation/sen1floods11.py. Asking for more than a 3 dB drop, or for the -15 dB of calm open water, missed much
# shallow, windy or partly covered water.
THRESHOLD_RANGE = (-3.0, -1.5)  # dB
FIXED_THRESHOLD = -3.0
POST_WATER_MAX_DB = -14.0       # -13 found a little more, but saw floods on bare US farmland in quiet months
PERMANENT_OCCURRENCE = 50.0     # JRC: water in more than half of all observations since 1984
MAX_SLOPE_DEG = 5.0


@dataclass
class Detection:
    flood: np.ndarray       # bool, newly flooded
    permanent: np.ndarray   # bool, permanent water
    valid: np.ndarray       # bool, both composites observed
    diff: np.ndarray        # post - pre, dB
    threshold_db: float
    method: str             # "otsu" | "fixed"


def to_db(linear: np.ndarray) -> np.ndarray:
    with np.errstate(divide="ignore", invalid="ignore"):
        return (10.0 * np.log10(np.where(linear > 0, linear, np.nan))).astype("float32")


def otsu(values: np.ndarray, bins: int = 256) -> float:
    """Threshold maximising between-class variance of a 1-D sample."""
    hist, edges = np.histogram(values, bins=bins)
    centers = (edges[:-1] + edges[1:]) / 2
    w0 = np.cumsum(hist)
    w1 = w0[-1] - w0
    m = np.cumsum(hist * centers)
    with np.errstate(divide="ignore", invalid="ignore"):
        mu0 = m / w0
        mu1 = (m[-1] - m) / w1
        between = w0 * w1 * (mu0 - mu1) ** 2
    return float(centers[np.nanargmax(np.nan_to_num(between[:-1], nan=-1))])


def choose_threshold(diff: np.ndarray, valid: np.ndarray) -> tuple[float, str]:
    """Otsu over the change histogram, clamped to the credible range — but only when the histogram really is
    bimodal (class means at least 4 dB apart). A unimodal "nothing changed" histogram gets the fixed default."""
    sample = diff[valid & (diff > -20) & (diff < 10)]
    if sample.size < 500:
        return FIXED_THRESHOLD, "fixed"
    t = otsu(sample)
    dark, rest = sample[sample < t], sample[sample >= t]
    if dark.size < max(50, 0.002 * sample.size) or rest.mean() - dark.mean() < 4.0:
        return FIXED_THRESHOLD, "fixed"
    lo, hi = THRESHOLD_RANGE
    return round(float(np.clip(t, lo, hi)), 2), "otsu"


def detect(pre_db: np.ndarray, post_db: np.ndarray, occurrence: np.ndarray, slope: np.ndarray,
           *, min_pixels: int = 4) -> Detection:
    valid = np.isfinite(pre_db) & np.isfinite(post_db)
    diff = np.where(valid, post_db - pre_db, np.nan).astype("float32")
    threshold, method = choose_threshold(diff, valid)
    permanent = np.nan_to_num(occurrence, nan=0.0) > PERMANENT_OCCURRENCE
    steep = np.nan_to_num(slope, nan=0.0) > MAX_SLOPE_DEG
    with np.errstate(invalid="ignore"):
        raw = valid & (diff < threshold) & (post_db < POST_WATER_MAX_DB) & ~permanent & ~steep
    # Speckle control: each pixel follows the majority of its 3x3 block, then specks below min_pixels go. Unlike a
    # morphological opening, this keeps narrow water and fills single-pixel holes.
    flood = (ndimage.uniform_filter(raw.astype("float32"), 3, mode="constant") > 0.5) & valid & ~permanent & ~steep
    labels, n = ndimage.label(flood, structure=np.ones((3, 3)))
    if n:
        sizes = ndimage.sum_labels(flood, labels, index=np.arange(1, n + 1))
        flood = np.isin(labels, np.flatnonzero(sizes >= min_pixels) + 1)
    return Detection(flood, permanent & valid, valid, diff, threshold, method)


def area_level(km2: float) -> str:
    return "low" if km2 < 1 else "moderate" if km2 < 10 else "high" if km2 < 50 else "severe"


def severity(flood_km2: float, flood_pct: float) -> str:
    if flood_km2 < 0.5 or flood_pct < 0.2:
        return "none"
    return "low" if flood_pct < 2 else "moderate" if flood_pct < 8 else "high" if flood_pct < 20 else "severe"


def patches(flood: np.ndarray, grid: Grid, top: int = 25) -> list[dict]:
    labels, n = ndimage.label(flood, structure=np.ones((3, 3)))
    if not n:
        return []
    idx = np.arange(1, n + 1)
    area = np.broadcast_to(grid.pixel_area_km2(), flood.shape)
    areas = ndimage.sum_labels(area, labels, idx)
    centers = ndimage.center_of_mass(flood, labels, idx)
    w, s, e, nn = grid.bbox
    out = []
    for rank, i in enumerate(np.argsort(areas)[::-1][:top], start=1):
        r, c = centers[i]
        km2 = float(areas[i])
        out.append({"id": rank, "area_km2": round(km2, 3),
                    "lat": round(float(nn - (r + 0.5) / grid.height * (nn - s)), 5),
                    "lon": round(float(w + (c + 0.5) / grid.width * (e - w)), 5), "level": area_level(km2)})
    return out


def depth_proxy(det: Detection) -> dict:
    """How strongly flooded pixels darkened. A proxy for open-water extent and persistence, not depth in metres."""
    drop = -det.diff[det.flood]
    if drop.size == 0:
        return {"mean_db_drop": 0.0, "p95_db_drop": 0.0, "category": "weak"}
    mean = float(np.mean(drop))
    return {"mean_db_drop": round(mean, 2), "p95_db_drop": round(float(np.percentile(drop, 95)), 2),
            "category": "weak" if mean < 4 else "moderate" if mean < 7 else "strong"}


def confidence(det: Detection, scenes_pre: int, scenes_post: int, aoi_valid_frac: float) -> dict:
    reasons, score = [], 0
    if scenes_pre >= 2 and scenes_post >= 2:
        score += 1
        reasons.append(f"Median of {scenes_pre} before and {scenes_post} after scenes suppresses speckle.")
    else:
        reasons.append("Only one scene in a window; speckle and single-date wetness affect the result more.")
    if det.method == "otsu":
        score += 1
        reasons.append(f"The change histogram split cleanly at {det.threshold_db} dB (Otsu).")
    else:
        reasons.append("No clean change split was found, so the conservative -3 dB default threshold was used.")
    if aoi_valid_frac >= 0.9:
        score += 1
    else:
        reasons.append(f"Radar covered {aoi_valid_frac:.0%} of the area in both windows.")
    return {"level": ("low", "low", "medium", "high")[score], "reasons": reasons}
