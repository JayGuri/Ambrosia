"""Turn a Detection into the files a client shows: a georeferenced overlay, a comparison panel, polygons."""

from __future__ import annotations

import io

import numpy as np
from PIL import Image, ImageDraw, ImageFont
from rasterio import features
from shapely.geometry import mapping, shape

from app.services.raster import Grid
from app.services.sar.detect import Detection, area_level

FLOOD_RGBA = (34, 211, 238, 200)      # cyan: newly flooded
PERMANENT_RGBA = (30, 64, 175, 150)   # deep blue: permanent water
MAX_POLYGONS = 400


def _png(img: Image.Image) -> bytes:
    buf = io.BytesIO()
    img.save(buf, format="PNG", optimize=True)
    return buf.getvalue()


def overlay_png(det: Detection) -> bytes:
    h, w = det.flood.shape
    rgba = np.zeros((h, w, 4), dtype=np.uint8)
    rgba[det.permanent] = PERMANENT_RGBA
    rgba[det.flood] = FLOOD_RGBA
    return _png(Image.fromarray(rgba, "RGBA"))


def _gray(db: np.ndarray, lo: float = -25.0, hi: float = 0.0) -> np.ndarray:
    x = np.clip((np.nan_to_num(db, nan=lo) - lo) / (hi - lo), 0, 1)
    return (x * 255).astype(np.uint8)


def _change(diff: np.ndarray) -> np.ndarray:
    """Diverging: darkening (possible water) in red, brightening in blue, unchanged near white."""
    x = np.clip(np.nan_to_num(diff, nan=0.0) / 10.0, -1, 1)
    r = np.where(x < 0, 255, 255 * (1 - x))
    g = 255 * (1 - np.abs(x))
    b = np.where(x > 0, 255, 255 * (1 + x))
    return np.dstack([r, g, b]).astype(np.uint8)


def panel_png(pre_db: np.ndarray, post_db: np.ndarray, det: Detection, tile: int = 420) -> bytes:
    h, w = det.flood.shape
    scale = tile / max(h, w)
    size = (max(1, round(w * scale)), max(1, round(h * scale)))
    post_rgb = np.dstack([_gray(post_db)] * 3)
    flood_rgb = post_rgb.copy()
    flood_rgb[det.permanent] = PERMANENT_RGBA[:3]
    flood_rgb[det.flood] = FLOOD_RGBA[:3]
    tiles = [("Before (VV dB)", Image.fromarray(_gray(pre_db)).convert("RGB")),
             ("After (VV dB)", Image.fromarray(post_rgb)),
             ("Change (after - before)", Image.fromarray(_change(det.diff))),
             ("Detected flood", Image.fromarray(flood_rgb))]
    pad, label_h = 14, 30
    font = ImageFont.load_default(size=18)
    canvas = Image.new("RGB", (4 * size[0] + 5 * pad, size[1] + label_h + 2 * pad), (11, 15, 25))
    draw = ImageDraw.Draw(canvas)
    for i, (label, img) in enumerate(tiles):
        x = pad + i * (size[0] + pad)
        canvas.paste(img.resize(size, Image.Resampling.NEAREST), (x, pad + label_h))
        draw.text((x, pad), label, fill=(226, 232, 240), font=font)
    return _png(canvas)


def flood_geojson(det: Detection, grid: Grid) -> dict:
    """Flood polygons in WGS84, simplified to about half a pixel; largest MAX_POLYGONS kept."""
    res_deg = (grid.bbox[2] - grid.bbox[0]) / grid.width
    lat_mid = (grid.bbox[1] + grid.bbox[3]) / 2
    km2_per_deg2 = (111.32 ** 2) * np.cos(np.radians(lat_mid))
    polys = []
    for geom, _ in features.shapes(det.flood.astype(np.uint8), mask=det.flood, transform=grid.transform,
                                   connectivity=8):
        g = shape(geom).simplify(res_deg * 0.5, preserve_topology=True)
        if not g.is_empty:
            polys.append((g.area * km2_per_deg2, g))
    polys.sort(key=lambda p: p[0], reverse=True)
    feats = [{"type": "Feature", "geometry": mapping(g),
              "properties": {"id": i, "area_km2": round(a, 4), "level": area_level(a)}}
             for i, (a, g) in enumerate(polys[:MAX_POLYGONS], start=1)]
    return {"type": "FeatureCollection", "features": feats,
            "properties": {"truncated": len(polys) > MAX_POLYGONS, "total_polygons": len(polys)}}
