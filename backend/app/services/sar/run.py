"""The "detection" analysis: Sentinel-1 before/after composites -> flood map, stats, files."""

from __future__ import annotations

import json
import math
import warnings
from concurrent.futures import ThreadPoolExecutor
from typing import Any

import numpy as np
from rasterio.enums import Resampling
from shapely.geometry import box
from sqlalchemy import select

from app import jobs
from app.config import get_settings
from app.db import session_scope
from app.errors import AnalysisError
from app.models import Analysis
from app.services import briefing, pc
from app.services.http import UpstreamError
from app.services.raster import Grid, inside_mask, make_grid, mosaic, place_geometry, read, slope_deg
from app.services.sar import detect as d
from app.services.sar import render

MAX_SCENES = 6          # per window; more adds little once speckle is median-filtered
TARGET_RES_M = 20.0
MIN_PATCH_KM2 = 0.01
LOW_MEMORY_MB = 1536    # below this (free-tier hosts) composite one scene at a time on a coarser grid


def budget() -> tuple[int, int]:
    """(largest grid side in pixels, scenes read in parallel) this server's memory allows."""
    return (1100, 1) if get_settings().memory_budget_mb < LOW_MEMORY_MB else (2000, 4)


def pick_scenes(pre: list[dict], post: list[dict], bbox: list[float]) -> tuple[list[dict], list[dict], str]:
    """Use one orbit direction for both windows (mixing look geometries fakes change) — the one with the most
    usable pairs — and keep the scenes that cover the most of the area."""
    aoi = box(*bbox)

    def cover(item: dict) -> float:
        return box(*item["bbox"]).intersection(aoi).area / aoi.area

    best = None
    for orbit in ("ascending", "descending"):
        a = [i for i in pre if i["properties"].get("sat:orbit_state") == orbit and cover(i) > 0.05]
        b = [i for i in post if i["properties"].get("sat:orbit_state") == orbit and cover(i) > 0.05]
        if a and b and (best is None or min(len(a), len(b)) > min(len(best[0]), len(best[1]))):
            best = (a, b, orbit)
    if best is None:
        which = ("reference period" if not pre else "period to check" if not post
                 else "reference period and the period to check (no common orbit)")
        raise AnalysisError("no_scenes", f"No Sentinel-1 radar passes cover this area in the {which}. "
                                         "Lengthen the periods or choose a nearby place.")
    a, b, orbit = best
    return sorted(a, key=cover, reverse=True)[:MAX_SCENES], sorted(b, key=cover, reverse=True)[:MAX_SCENES], orbit


def composite(items: list[dict], grid: Grid, on_scene, workers: int = 4, band: str = "vv") -> np.ndarray:
    """Median of linear backscatter across scenes, in dB."""
    stack = np.empty((len(items), grid.height, grid.width), dtype="float32")  # filled in place: no second copy

    def one(k: int) -> None:
        stack[k] = read(pc.signed_href(items[k], band), grid, resampling=Resampling.average)
        on_scene()

    with ThreadPoolExecutor(workers) as pool:
        list(pool.map(one, range(len(items))))
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", RuntimeWarning)  # all-NaN columns are expected outside swaths
        return d.to_db(np.nanmedian(stack, axis=0, overwrite_input=True))


def ancillary(collection: str, asset: str, grid: Grid, resampling: Resampling, nodata: float | None = None) -> np.ndarray:
    items = pc.search(collection, list(grid.bbox), limit=20)
    if not items:
        return np.full((grid.height, grid.width), np.nan, dtype="float32")
    return mosaic([read(pc.signed_href(i, asset), grid, resampling=resampling, nodata=nodata) for i in items])


def previous_detection(user_id: str, analysis_id: str, bbox: list[float]) -> dict | None:
    """The user's latest earlier successful detection of substantially the same area (IoU >= 0.6)."""
    aoi = box(*bbox)
    with session_scope() as db:
        rows = db.scalars(select(Analysis).where(Analysis.user_id == user_id, Analysis.kind == "detection",
                                                 Analysis.status == "succeeded", Analysis.id != analysis_id)
                          .order_by(Analysis.created_at.desc()).limit(50)).all()
        for r in rows:
            other = box(*r.bbox)
            if aoi.intersection(other).area / aoi.union(other).area >= 0.6:
                return {"previous_id": r.id, "previous_flood_km2": r.result["stats"]["flood_km2"]}
    return None


def precheck(params: dict[str, Any]) -> None:
    """Before queuing: radar scenes with a common orbit exist in both periods. Search is cheap; a doomed
    multi-minute run that spends quota is not. A provider outage skips the check and the job reports it."""
    bbox = params["place"]["bbox"]
    try:
        pre = pc.search("sentinel-1-rtc", bbox, params["pre"]["start"], params["pre"]["end"], limit=80)
        post = pc.search("sentinel-1-rtc", bbox, params["post"]["start"], params["post"]["end"], limit=80)
    except UpstreamError:
        return
    pick_scenes(pre, post, bbox)  # raises AnalysisError("no_scenes", ...)


@jobs.register("detection")
def run(ctx: jobs.JobContext, params: dict[str, Any]) -> jobs.JobOutput:
    bbox = params["place"]["bbox"]
    ctx.report("Finding radar passes over this area", 0.03)
    pre_all = pc.search("sentinel-1-rtc", bbox, params["pre"]["start"], params["pre"]["end"], limit=80)
    post_all = pc.search("sentinel-1-rtc", bbox, params["post"]["start"], params["post"]["end"], limit=80)
    pre_items, post_items, orbit = pick_scenes(pre_all, post_all, bbox)

    max_px, workers = budget()
    grid = make_grid(bbox, TARGET_RES_M, max_px=max_px)
    total, done = len(pre_items) + len(post_items), [0]

    def tick(stage: str):
        def f():
            done[0] += 1
            ctx.report(stage, 0.08 + 0.62 * done[0] / total)
        return f

    ctx.report(f"Combining {len(pre_items)} radar passes from the reference period", 0.08)
    pre_db = composite(pre_items, grid, tick("Combining radar passes from the reference period"), workers)
    ctx.report(f"Combining {len(post_items)} radar passes from the period to check", 0.08 + 0.62 * done[0] / total)
    post_db = composite(post_items, grid, tick("Combining radar passes from the period to check"), workers)

    ctx.report("Loading rivers, lakes and terrain", 0.72)
    occ = ancillary("jrc-gsw", "occurrence", grid, Resampling.average, nodata=255)
    dem = ancillary("cop-dem-glo-30", "data", grid, Resampling.bilinear)
    slope = slope_deg(dem, grid)

    ctx.report("Comparing the two periods", 0.82)
    px_km2 = grid.pixel_area_km2()
    det = d.detect(pre_db, post_db, occ, slope, min_pixels=max(4, math.ceil(MIN_PATCH_KM2 / float(px_km2.mean()))))
    # Count only inside the chosen place (its boundary when it has one); the threshold used the whole bbox.
    inside = inside_mask(place_geometry(params["place"]), grid)
    det.flood &= inside
    det.permanent &= inside
    det.valid &= inside
    area = np.broadcast_to(px_km2, det.flood.shape)
    aoi_km2 = float(area[inside].sum())
    valid_km2 = float(area[det.valid].sum())
    if aoi_km2 <= 0 or valid_km2 < 0.05 * aoi_km2:
        raise AnalysisError("no_coverage", "The radar scenes found barely overlap this area. Try different dates.")
    flood_km2 = float(area[det.flood].sum())
    perm_km2 = float(area[det.permanent].sum())
    land_km2 = max(valid_km2 - perm_km2, 1e-9)
    stats = {"aoi_km2": round(aoi_km2, 2), "flood_km2": round(flood_km2, 3),
             "flood_pct": round(100 * flood_km2 / land_km2, 2), "permanent_water_km2": round(perm_km2, 3),
             "resolution_m": round(grid.resolution_m, 1), "scenes_pre": len(pre_items), "scenes_post": len(post_items),
             "threshold_db": det.threshold_db, "threshold_method": det.method,
             "orbit": orbit, "valid_pct": round(100 * valid_km2 / aoi_km2, 1),
             "land_km2": round(land_km2, 2), "no_radar_km2": round(aoi_km2 - valid_km2, 2)}
    severity = d.severity(flood_km2, stats["flood_pct"])
    conf = d.confidence(det, len(pre_items), len(post_items), valid_km2 / aoi_km2)
    depth = d.depth_proxy(det)
    patches = d.patches(det.flood, grid)

    comparison = previous_detection(ctx.user_id, ctx.analysis_id, bbox)
    if comparison:
        prev = comparison["previous_flood_km2"]
        comparison["change_pct"] = round(100 * (flood_km2 - prev) / prev, 1) if prev > 0 else 0.0

    ctx.report("Drawing the maps", 0.9)
    geojson = render.flood_geojson(det, grid)
    files = {"flood.geojson": (json.dumps(geojson, separators=(",", ":")).encode(), "application/geo+json"),
             "overlay.png": (render.overlay_png(det), "image/png"),
             "panel.png": (render.panel_png(pre_db, post_db, det), "image/png")}
    result = {"stats": stats, "severity": severity, "confidence": conf, "depth_proxy": depth, "patches": patches,
              "flood_geojson_file": "flood.geojson", "overlay": {"file": "overlay.png", "bbox": list(grid.bbox)},
              "panel_file": "panel.png", "comparison": comparison,
              "scenes": {"pre": [i["id"] for i in pre_items], "post": [i["id"] for i in post_items]},
              "briefing": briefing.detection(briefing.where(params["place"]), stats, severity, conf, depth, patches,
                                             comparison)}
    headline = result["briefing"]["headline"]
    return jobs.JobOutput(result=result, headline=headline, level=severity, files=files)
