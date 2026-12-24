"""The "risk" analysis: rank administrative units by flood risk = hazard x exposure x vulnerability.

score = 100 * (0.5 H + 0.3 E + 0.2 V), each component in [0, 1] on absolute (not area-relative) scales so a
"high" in one region means the same as a "high" in another.

  H  hazard        low-lying land (within 10 m of the lowest point in a 2 km window), seasonal water history (JRC:
                   wet in 5-50 % of observations since 1984) and 72 h forecast rain (Open-Meteo, ECMWF)
  E  exposure      population density (Meta HRSL) and built-up share (ESA WorldCover)
  V  vulnerability share of people living on low-lying land, and hospital scarcity (OSM hospitals per 100k)
"""

from __future__ import annotations

import contextlib
import datetime
import json
import logging
import math
from concurrent.futures import ThreadPoolExecutor
from typing import Any

import numpy as np
from rasterio import features
from rasterio.enums import Resampling
from scipy import ndimage
from shapely.geometry import Point, box, mapping
from sqlalchemy import select

from app import jobs
from app.config import get_settings
from app.db import session_scope
from app.errors import AnalysisError
from app.models import Analysis
from app.services import briefing, osm, pc, places
from app.services.http import UpstreamError, get_json
from app.services.iso_countries import ISO3
from app.services.raster import Grid, make_grid, mosaic, place_geometry, read, slope_deg

log = logging.getLogger(__name__)

WEIGHTS = {"hazard": 0.5, "exposure": 0.3, "vulnerability": 0.2}
HRSL = "/vsicurl/https://dataforgood-fb-data.s3.amazonaws.com/hrsl-cogs/hrsl_general/hrsl_general-latest.vrt"
LOW_LYING_M = 10.0
LOCAL_WINDOW_M = 2000.0
BUILT_CLASS = 50  # ESA WorldCover "built-up"


def level_for(score: float) -> str:
    return "none" if score < 15 else "low" if score < 35 else "moderate" if score < 55 else "high" if score < 75 \
        else "severe"


def low_lying(dem: np.ndarray, grid: Grid) -> np.ndarray:
    """Within LOW_LYING_M of the lowest point in a ~2 km window: valley floors and plains where water collects.

    Checked against the 2019 Krishna floods: Shirol and Miraj score highest and hill talukas lowest. Height above
    nearest permanent water was tried and rejected, because hillside reservoirs make it misleading."""
    size = max(3, int(LOCAL_WINDOW_M / grid.resolution_m) | 1)
    filled = np.nan_to_num(dem, nan=float(np.nanmax(dem)) if np.isfinite(dem).any() else 0.0)
    return np.isfinite(dem) & (filled - ndimage.minimum_filter(filled, size=size) < LOW_LYING_M)


def unit_metrics(labels: np.ndarray, n: int, area: np.ndarray, low: np.ndarray, slope: np.ndarray,
                 occ: np.ndarray, landcover: np.ndarray, pop: np.ndarray | None) -> list[dict[str, Any]]:
    """Per-unit sums via bincount. labels: 0 = outside every unit, 1..n = unit index + 1."""
    lab = labels.ravel()
    a = area.ravel()

    def total(weights: np.ndarray) -> np.ndarray:
        return np.bincount(lab, weights=weights.ravel(), minlength=n + 1)[1:]

    occ0 = np.nan_to_num(occ, nan=0.0)
    permanent = occ0 > 50
    land = ~permanent
    land_area = total(a * land.ravel())
    out = []
    sums = {
        "area": total(a),
        "low": total(a * (low & land).ravel()),
        "steep": total(a * ((slope > 8) & land).ravel()),
        "built": total(a * (landcover == BUILT_CLASS).ravel()),
        "seasonal": total(a * ((occ0 > 5) & ~permanent).ravel()),
    }
    if pop is not None:
        p = np.nan_to_num(pop, nan=0.0)
        sums["pop"] = total(p)
        sums["pop_low"] = total(p * (low & land))
    for i in range(n):
        la = max(land_area[i], 1e-9)
        m = {"area_km2": float(sums["area"][i]), "low_lying_pct": 100 * sums["low"][i] / la,
             "steep_pct": 100 * sums["steep"][i] / la, "built_pct": 100 * sums["built"][i] / max(sums["area"][i], 1e-9),
             "water_recurrence_pct": 100 * sums["seasonal"][i] / la,
             "population": int(sums["pop"][i]) if pop is not None else None,
             "pop_low_share": float(sums["pop_low"][i] / sums["pop"][i]) if pop is not None and sums["pop"][i] > 0
             else None}
        out.append(m)
    return out


def score(m: dict[str, Any], rain_72h: float | None, hospitals: int | None) -> dict[str, Any]:
    clip = lambda x: float(min(1.0, max(0.0, x)))  # noqa: E731
    rain = clip((rain_72h or 0) / 150)
    hazard = 0.45 * clip(m["low_lying_pct"] / 60) + 0.30 * clip(m["water_recurrence_pct"] / 10) + 0.25 * rain
    density = m["population"] / max(m["area_km2"], 1e-9) if m["population"] is not None else None
    built = clip(m["built_pct"] / 30)
    exposure = 0.6 * clip(math.log10(density + 1) / 4) + 0.4 * built if density is not None else built
    parts = []
    if m["pop_low_share"] is not None:
        parts.append((0.6, clip(m["pop_low_share"] / 0.6)))
    if hospitals is not None and m["population"]:
        parts.append((0.4, clip(1 - hospitals / (m["population"] / 100_000) / 3)))
    vulnerability = sum(w * v for w, v in parts) / sum(w for w, _ in parts) if parts else 0.0
    s = 100 * (WEIGHTS["hazard"] * hazard + WEIGHTS["exposure"] * exposure + WEIGHTS["vulnerability"] * vulnerability)
    drivers = []
    if m["low_lying_pct"] >= 25:
        drivers.append(f"{m['low_lying_pct']:.0f}% of land is low-lying")
    if m["water_recurrence_pct"] >= 3:
        drivers.append(f"{m['water_recurrence_pct']:.0f}% of land has flooded seasonally since 1984")
    if rain_72h is not None and rain_72h >= 50:
        drivers.append(f"{rain_72h:.0f} mm of rain forecast in the next 72 h")
    if density is not None and density >= 1000:
        drivers.append(f"{density:,.0f} people per km²")
    if m["pop_low_share"] is not None and m["pop_low_share"] >= 0.3:
        drivers.append(f"{100 * m['pop_low_share']:.0f}% of residents live on low-lying land")
    if hospitals == 0 and m["population"] and m["population"] > 50_000:
        drivers.append("no hospital mapped in OpenStreetMap")
    # One rounding, here: every view shows these integers, and structural + rain_points == score.
    rain_pts = 100 * WEIGHTS["hazard"] * 0.25 * rain
    total, structural = round(s), round(s - rain_pts)
    return {"score": total, "level": level_for(total), "structural": structural, "rain_points": total - structural,
            "hazard": round(hazard, 3), "exposure": round(exposure, 3),
            "vulnerability": round(vulnerability, 3), "drivers": drivers}


def rain_72h(points: list[tuple[float, float]]) -> list[float | None]:
    """Forecast precipitation over the next 3 days at each (lat, lon), one batched Open-Meteo call."""
    try:
        data = get_json("https://api.open-meteo.com/v1/forecast", service="Open-Meteo", timeout=60, params={
            "latitude": ",".join(f"{la:.4f}" for la, _ in points),
            "longitude": ",".join(f"{lo:.4f}" for _, lo in points),
            "daily": "precipitation_sum", "forecast_days": 3, "timezone": "UTC"})
    except UpstreamError:
        return [None] * len(points)
    rows = data if isinstance(data, list) else [data]
    return [round(float(np.nansum(np.array(r["daily"]["precipitation_sum"], dtype=float))), 1) for r in rows]


def nearest_rain(sent: list[dict[str, float]], points: list[tuple[float, float]]) -> list[float | None]:
    """Rain at each (lat, lon) from the closest point the browser sent; the forecast grid is ~25 km anyway."""
    def far(p: dict[str, float], la: float, lo: float) -> float:
        return (p["lat"] - la) ** 2 + ((p["lon"] - lo) * math.cos(math.radians(la))) ** 2
    return [round(min(sent, key=lambda p: far(p, la, lo))["mm"], 1) for la, lo in points]


def observed_flood(user_id: str, bbox: list[float]) -> tuple[Any, dict[str, Any]] | None:
    """The user's newest succeeded flood detection overlapping bbox, as (flood geometry, source info)."""
    from app.services.lifeline import flood_from_detection  # shared loader; validates owner and status

    with session_scope() as db:
        rows = db.execute(select(Analysis.id, Analysis.bbox, Analysis.params).where(
            Analysis.user_id == user_id, Analysis.kind == "detection", Analysis.status == "succeeded")
            .order_by(Analysis.created_at.desc()).limit(20)).all()
    place = box(*bbox)
    for aid, b, params in rows:
        if not (b and box(*b).intersects(place)):
            continue
        try:
            geom = flood_from_detection(user_id, aid)
        except AnalysisError:  # no flood map or no flooding: nothing observed to report from this one
            continue
        return geom, {"analysis_id": aid, "post_end": params.get("post", {}).get("end")}
    return None


def _ancillary(collection: str, asset: str, grid: Grid, resampling: Resampling, nodata: float | None = None):
    items = pc.search(collection, list(grid.bbox), limit=60)
    if not items:
        return np.full((grid.height, grid.width), np.nan, dtype="float32")
    # Small hosts (free tiers) read one tile at a time; parallel warps are what ran a 512 MB server out of memory.
    with ThreadPoolExecutor(1 if get_settings().memory_budget_mb < 1536 else 6) as pool:
        return mosaic(list(pool.map(lambda i: read(pc.signed_href(i, asset), grid, resampling=resampling,
                                                   nodata=nodata), items)))


def find_units(place: dict[str, Any], caveats: list[str]) -> tuple[Any, list[dict], str, str]:
    """geoBoundaries (official sources) -> OpenStreetMap -> a labelled grid, in that order."""
    bbox, area = place["bbox"], place_geometry(place)
    iso3 = ISO3.get(place.get("country") or "")
    if iso3 is None:
        inside = area.representative_point()
        with contextlib.suppress(UpstreamError):
            iso3 = places.country_iso3(inside.y, inside.x)
    if iso3:
        found = osm.geoboundaries_units(area, iso3)
        if found:
            adm, label, units = found
            label = label or {"ADM1": "state/province", "ADM2": "district", "ADM3": "subdistrict"}[adm]
            return adm, units, label, "geoBoundaries"
    try:
        found = osm.admin_units(area)
    except UpstreamError:
        found = None
    if found:
        level, units = found
        return level, units, "district" if level <= 6 else "subdistrict", "OpenStreetMap"
    caveats.append("No administrative boundaries fit this area, so it was split into a regular grid of cells.")
    return None, osm.grid_units(bbox), "grid cell", "grid"


HOSPITALS = ['["amenity"="hospital"]', '["healthcare"="hospital"]']


@jobs.register("risk")
def run(ctx: jobs.JobContext, params: dict[str, Any]) -> jobs.JobOutput:
    bbox = params["place"]["bbox"]
    caveats: list[str] = []
    ctx.report("Finding district boundaries", 0.04)
    admin_level, units, unit_label, source = find_units(params["place"], caveats)
    area_geom = place_geometry(params["place"])
    units = [{**u, "geometry": g} for u in units if not (g := u["geometry"].intersection(area_geom)).is_empty
             and g.area > 0.002 * area_geom.area]
    if not units:
        raise AnalysisError("no_units", "No administrative units overlap this place.")

    grid = make_grid(bbox, 100.0, max_px=1500)
    ctx.report("Reading terrain", 0.15)
    dem = _ancillary("cop-dem-glo-90", "data", grid, Resampling.bilinear)
    ctx.report("Reading flood history since 1984", 0.3)
    occ = _ancillary("jrc-gsw", "occurrence", grid, Resampling.average, nodata=255)
    ctx.report("Reading land cover", 0.42)
    landcover = _ancillary("esa-worldcover", "map", grid, Resampling.mode, nodata=0)
    ctx.report("Reading population", 0.55)
    try:
        pop = read(HRSL, grid, resampling=Resampling.sum)
        if not np.isfinite(pop).any() or np.nansum(pop) < 1:
            pop = None
    except Exception:  # noqa: BLE001 — population layer is optional; degrade honestly
        log.warning("HRSL read failed", exc_info=True)
        pop = None
    if pop is None:
        caveats.append("High-resolution population data does not cover this area; exposure uses built-up land only.")

    ctx.report("Scoring each area", 0.7)
    labels = features.rasterize(((u["geometry"], i + 1) for i, u in enumerate(units)), out_shape=(grid.height, grid.width),
                                transform=grid.transform, fill=0, dtype="int32", all_touched=False)
    area = np.broadcast_to(grid.pixel_area_km2(), labels.shape)
    metrics = unit_metrics(labels, len(units), area, low_lying(dem, grid), slope_deg(dem, grid), occ, landcover, pop)

    ctx.report("Getting the 3-day rain forecast", 0.8)
    centers = [(u["geometry"].representative_point().y, u["geometry"].representative_point().x) for u in units]
    sent = params.get("rain")
    rains = nearest_rain(sent, centers) if sent else rain_72h(centers)
    if sent:
        caveats.append(briefing.BROWSER_WEATHER)
    today = datetime.datetime.now(datetime.UTC).date()
    rain_window = None if all(r is None for r in rains) else \
        {"start": today.isoformat(), "end": (today + datetime.timedelta(days=2)).isoformat()}
    if all(r is None for r in rains):
        caveats.append("The rain forecast could not be fetched, so forecast rain is left out of the hazard score.")
    ctx.report("Counting hospitals", 0.88)
    try:
        hospitals_pts = osm.points(bbox, HOSPITALS, visitor=ctx.user_id, caveats=caveats)
    except UpstreamError:
        hospitals_pts = None
        caveats.append("Hospital locations could not be fetched; vulnerability uses population on low-lying land only.")

    # Observed flooding is reported per unit and as a driver, but left out of the score so the validated weights hold.
    observed = observed_flood(ctx.user_id, bbox)
    if observed:
        caveats.append(f"'Flooded now' comes from your flood detection ending {observed[1]['post_end']}; "
                       "it is shown alongside the score, not included in it.")

    districts, feats = [], []
    for i, (u, m) in enumerate(zip(units, metrics, strict=True)):
        if m["area_km2"] <= 0:
            continue
        n_hosp = None
        if hospitals_pts is not None:
            n_hosp = len({p["osm_id"] for p in hospitals_pts if u["geometry"].contains(Point(p["lon"], p["lat"]))})
        sc = score(m, rains[i], n_hosp)
        flooded = None
        if observed:
            flooded = round(100 * u["geometry"].intersection(observed[0]).area / u["geometry"].area, 1)
            if flooded >= 1:
                sc["drivers"].insert(0, f"{flooded:.0f}% is flooded now")
        d = {"id": u["id"], "name": u["name"], **sc, "population": m["population"], "area_km2": round(m["area_km2"], 1),
             "low_lying_pct": round(m["low_lying_pct"], 1), "steep_pct": round(m["steep_pct"], 1),
             "built_pct": round(m["built_pct"], 1), "water_recurrence_pct": round(m["water_recurrence_pct"], 1),
             "rain_72h_mm": rains[i], "hospitals": n_hosp, "flooded_pct": flooded}
        districts.append(d)
        feats.append({"type": "Feature", "geometry": mapping(u["geometry"].simplify(grid.resolution_m / 111_320 / 2)),
                      "properties": {"id": d["id"], "name": d["name"], "score": d["score"], "level": d["level"]}})
    districts.sort(key=lambda d: d["score"], reverse=True)

    ctx.report("Writing results", 0.95)
    result = {"admin_level": admin_level, "unit_label": unit_label, "boundary_source": source,
              "districts_file": "districts.geojson",
              "districts": districts, "weights": WEIGHTS,
              "rain_window": rain_window, "map_from_browser": osm.BROWSER_MAP in caveats,
              **({"flood_source": observed[1]} if observed else {}),
              "briefing": briefing.risk(briefing.where(params["place"]), unit_label, districts, caveats, rain_window)}
    files = {"districts.geojson": (json.dumps({"type": "FeatureCollection", "features": feats},
                                              separators=(",", ":")).encode(), "application/geo+json")}
    top = districts[0] if districts else None
    return jobs.JobOutput(result=result, headline=result["briefing"]["headline"],
                          level=top["level"] if top else "none", files=files)
