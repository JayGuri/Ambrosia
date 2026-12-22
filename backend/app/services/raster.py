"""A lat/lon analysis grid and a reader that warps any remote COG onto it."""

from __future__ import annotations

import math
import os
from dataclasses import dataclass

import numpy as np
import rasterio
from rasterio import features
from rasterio.enums import Resampling
from rasterio.errors import RasterioIOError
from rasterio.transform import from_bounds
from rasterio.vrt import WarpedVRT

from app.errors import AnalysisError

# Remote-COG friendly GDAL settings: no directory listings, a few retries on flaky range requests.
GDAL_ENV = {
    "GDAL_DISABLE_READDIR_ON_OPEN": "EMPTY_DIR",
    "CPL_VSIL_CURL_ALLOWED_EXTENSIONS": ".tif,.tiff,.vrt",
    "GDAL_HTTP_MAX_RETRY": "4",
    "GDAL_HTTP_RETRY_DELAY": "1",
    "GDAL_HTTP_TIMEOUT": "60",
    "VSI_CACHE": "TRUE",
}
os.environ.update({k: v for k, v in GDAL_ENV.items() if k not in os.environ})

M_PER_DEG = 111_320.0


@dataclass(frozen=True)
class Grid:
    bbox: tuple[float, float, float, float]  # west, south, east, north
    width: int
    height: int

    @property
    def transform(self):
        return from_bounds(*self.bbox, self.width, self.height)

    @property
    def lats(self) -> np.ndarray:
        s, n = self.bbox[1], self.bbox[3]
        step = (n - s) / self.height
        return n - step * (np.arange(self.height) + 0.5)

    @property
    def resolution_m(self) -> float:
        lat = (self.bbox[1] + self.bbox[3]) / 2
        return (self.bbox[2] - self.bbox[0]) / self.width * M_PER_DEG * math.cos(math.radians(lat))

    def pixel_area_km2(self) -> np.ndarray:
        """(height, 1) column of per-row pixel areas; broadcast against a (height, width) mask."""
        w, s, e, n = self.bbox
        dx = (e - w) / self.width * M_PER_DEG
        dy = (n - s) / self.height * M_PER_DEG
        return (dx * dy * np.cos(np.radians(self.lats)) / 1e6)[:, None]


def make_grid(bbox: list[float] | tuple[float, ...], target_m: float, max_px: int = 2400) -> Grid:
    """Grid at ~target_m resolution, coarsened so neither side exceeds max_px."""
    w, s, e, n = bbox
    lat = (s + n) / 2
    width_m = (e - w) * M_PER_DEG * math.cos(math.radians(lat))
    height_m = (n - s) * M_PER_DEG
    res = max(target_m, width_m / max_px, height_m / max_px)
    return Grid((w, s, e, n), max(1, round(width_m / res)), max(1, round(height_m / res)))


def overview_level(src_res_m: float, factors: list[int], grid_res_m: float) -> int | None:
    """Index of the coarsest overview that still puts at least 2×2 source pixels into each grid pixel, or None
    for full resolution. Reading a 10 m radar scene in full for an 80 m grid cost ~160 MB and most of the time."""
    best = None
    for i, f in enumerate(factors):
        if src_res_m * f * 2 <= grid_res_m:
            best = i
    return best


def read(href: str, grid: Grid, *, resampling: Resampling = Resampling.average,
         band: int = 1, nodata: float | None = None, overviews: bool = True) -> np.ndarray:
    """Warp one band of a (remote) raster onto `grid` as float32 with NaN where there is no data."""
    try:
        level = None
        # Summed layers (population counts) must read every source pixel; an averaged overview would undercount.
        if overviews and resampling != Resampling.sum:
            with rasterio.open(href) as src:
                if src.crs and src.crs.is_geographic:
                    src_m = src.res[1] * M_PER_DEG
                elif src.crs and src.crs.linear_units in ("metre", "meter"):
                    src_m = src.res[0]
                else:
                    src_m = None
                if src_m:
                    level = overview_level(src_m, src.overviews(band), grid.resolution_m)
        with rasterio.open(href, **({"overview_level": level} if level is not None else {})) as src:
            src_nodata = nodata if nodata is not None else src.nodata
            with WarpedVRT(src, crs="EPSG:4326", transform=grid.transform, width=grid.width, height=grid.height,
                           resampling=resampling, src_nodata=src_nodata, nodata=np.nan, dtype="float32",
                           warp_mem_limit=32) as vrt:  # MB per warp; GDAL's 64 MB default adds up across threads
                return vrt.read(band).astype("float32", copy=False)
    except RasterioIOError as exc:
        raise AnalysisError("upstream_unavailable", "A satellite data file could not be read. Try again shortly.") from exc


def mosaic(arrays: list[np.ndarray]) -> np.ndarray:
    """First valid value wins, for tiled products (DEM, land cover, water) that do not overlap meaningfully."""
    out = np.full_like(arrays[0], np.nan)
    for a in arrays:
        fill = np.isnan(out) & ~np.isnan(a)
        out[fill] = a[fill]
    return out


def slope_deg(dem: np.ndarray, grid: Grid) -> np.ndarray:
    w, s, e, n = grid.bbox
    dy = (n - s) / grid.height * M_PER_DEG
    dx = (e - w) / grid.width * M_PER_DEG * np.cos(np.radians(grid.lats))[:, None]
    gy, gx = np.gradient(np.nan_to_num(dem, nan=float(np.nanmean(dem)) if np.isfinite(dem).any() else 0.0))
    return np.degrees(np.arctan(np.hypot(gx / dx, gy / dy))).astype("float32")


def place_geometry(place: dict):
    """The analysed area of a place dict: its boundary clipped to its bbox, else the bbox."""
    from shapely.geometry import box, shape

    b = box(*place["bbox"])
    return shape(place["boundary"]).intersection(b) if place.get("boundary") else b


def inside_mask(geom, grid: Grid) -> np.ndarray:
    """True for pixels whose centre lies inside geom."""
    return features.geometry_mask([geom], out_shape=(grid.height, grid.width), transform=grid.transform, invert=True)
