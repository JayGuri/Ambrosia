"""Check flood detection against Sen1Floods11: water hand-labelled by experts, mainly on Sentinel-2 optical images,
within two days of a radar pass (Bonafilia et al., CVPR Workshops 2020; https://github.com/cloudtostreet/Sen1Floods11).

    python validation/sen1floods11.py fetch CACHE [--splits test,bolivia] [--shard 0/4]   # radar, resumable
    python validation/sen1floods11.py score CACHE [--splits test,bolivia]

`fetch` runs the app's own steps on a box around each group of tiles: the labelled radar pass is the period to check,
and the reference period is the 60 days that end 30 days earlier. That rule was fixed before any result was seen.
`score` runs app.services.sar.detect on it and compares the tiles pixel by pixel.
"""

from __future__ import annotations

import argparse
import csv
import io
import json
import math
import sys
from collections import defaultdict
from datetime import date, timedelta
from pathlib import Path

import httpx
import numpy as np
import rasterio
from rasterio.enums import Resampling

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app.errors import AnalysisError  # noqa: E402
from app.services import pc  # noqa: E402
from app.services.raster import make_grid, slope_deg  # noqa: E402
from app.services.sar import detect as d  # noqa: E402
from app.services.sar import run  # noqa: E402

BASE = "https://storage.googleapis.com/sen1floods11/v1.1/"
CELL = 0.2   # degrees: neighbouring tiles share one analysis box
PAD = 0.03   # degrees of surroundings, so the threshold sees more than the flood
# Radar pass and direction of each flood, from Sen1Floods11_Metadata.geojson (its Cambodia tiles are named Mekong).
EVENTS = {"Bolivia": ("2018-02-15", "descending"), "Ghana": ("2018-09-18", "ascending"),
          "India": ("2016-08-12", "descending"), "Mekong": ("2018-08-05", "ascending"),
          "Nigeria": ("2018-09-21", "ascending"), "Pakistan": ("2017-06-28", "descending"),
          "Paraguay": ("2018-10-31", "descending"), "Somalia": ("2018-05-07", "ascending"),
          "Spain": ("2019-09-17", "descending"), "Sri-Lanka": ("2017-05-30", "descending"),
          "USA": ("2019-05-22", "ascending")}


def tiles(cache: Path, splits: list[str]) -> dict[tuple, list[tuple[str, tuple]]]:
    """{(event, column, row): [(tile, bounds), ...]}, with the label files downloaded into the cache."""
    (cache / "labels").mkdir(parents=True, exist_ok=True)
    cells = defaultdict(list)
    with httpx.Client(timeout=60, transport=httpx.HTTPTransport(retries=4)) as client:
        for split in splits:
            text = client.get(f"{BASE}splits/flood_handlabeled/flood_{split}_data.csv").raise_for_status().text
            for name in (row[1].removesuffix("_LabelHand.tif") for row in csv.reader(io.StringIO(text)) if row):
                path = cache / "labels" / f"{name}.tif"
                if not path.exists():
                    url = f"{BASE}data/flood_events/HandLabeled/LabelHand/{name}_LabelHand.tif"
                    path.write_bytes(client.get(url).raise_for_status().content)
                with rasterio.open(path) as src:
                    b = tuple(src.bounds)
                cells[name.split("_")[0], round((b[0] + b[2]) / 2 / CELL), round((b[1] + b[3]) / 2 / CELL)].append((name, b))
    return cells


def box_of(members: list[tuple[str, tuple]]) -> list[float]:
    b = np.array([m[1] for m in members])
    return [b[:, 0].min() - PAD, b[:, 1].min() - PAD, b[:, 2].max() + PAD, b[:, 3].max() + PAD]


def fetch(cache: Path, cells: dict, shard: tuple[int, int]) -> None:
    for i, (key, members) in enumerate(sorted(cells.items())):
        out = cache / ("_".join(map(str, key)) + ".npz")
        if i % shard[1] != shard[0] or out.exists():
            continue
        day, orbit = EVENTS[key[0]]
        bbox, on = box_of(members), date.fromisoformat(day)
        grid = make_grid(bbox, run.TARGET_RES_M, max_px=2000)

        def search(a: date, b: date, orbit=orbit, bbox=bbox) -> list[dict]:
            return [s for s in pc.search("sentinel-1-rtc", bbox, a.isoformat(), b.isoformat())
                    if s["properties"].get("sat:orbit_state") == orbit]

        try:
            pre, post, _ = run.pick_scenes(search(on - timedelta(days=90), on - timedelta(days=30)), search(on, on), bbox)
            pre_db = run.composite(pre, grid, lambda: None)
            post_db = run.composite(post, grid, lambda: None)
            occ = run.ancillary("jrc-gsw", "occurrence", grid, Resampling.average, nodata=255)
            slope = slope_deg(run.ancillary("cop-dem-glo-30", "data", grid, Resampling.bilinear), grid)
        except AnalysisError as exc:
            print("SKIP", key, exc.code, flush=True)
            continue
        tmp = out.with_suffix(".tmp.npz")
        np.savez_compressed(tmp, bbox=bbox, scenes=[len(pre), len(post)], pre=pre_db.astype("float16"),
                            post=post_db.astype("float16"), occ=occ.astype("float16"), slope=slope.astype("float16"))
        tmp.replace(out)
        print("ok", key, len(pre), len(post), f"{grid.width}x{grid.height}", flush=True)


def compare(cache: Path, cells: dict, detect=d.detect) -> dict[str, np.ndarray]:
    """Per flood: label pixels counted as [hit, false alarm, miss, correct dry] for new water, then for all water."""
    counts: dict[str, np.ndarray] = defaultdict(lambda: np.zeros((2, 4), dtype="int64"))
    for key, members in sorted(cells.items()):
        path = cache / ("_".join(map(str, key)) + ".npz")
        if not path.exists():
            continue
        z = np.load(path)
        grid = make_grid(z["bbox"].tolist(), run.TARGET_RES_M, max_px=2000)
        occ = z["occ"].astype("float32")
        patch = max(4, math.ceil(run.MIN_PATCH_KM2 / float(grid.pixel_area_km2().mean())))
        det = detect(z["pre"].astype("float32"), z["post"].astype("float32"), occ, z["slope"].astype("float32"),
                     min_pixels=patch)
        w, s, e, n = grid.bbox
        for name, _ in members:
            with rasterio.open(cache / "labels" / f"{name}.tif") as src:
                label, t = src.read(1), src.transform
            cols = ((t.c + t.a * (np.arange(label.shape[1]) + 0.5) - w) / (e - w) * grid.width).astype(int)
            rows = ((n - t.f - t.e * (np.arange(label.shape[0]) + 0.5)) / (n - s) * grid.height).astype(int)
            at = np.ix_(rows, cols)
            seen, water = (label >= 0) & det.valid[at], label == 1
            permanent, flood = det.permanent[at], det.flood[at]
            for k, (found, true, ok) in enumerate(((flood, water, seen & ~permanent), (flood | permanent, water, seen))):
                counts[key[0]][k] += [np.sum(ok & found & true), np.sum(ok & found & ~true),
                                      np.sum(ok & ~found & true), np.sum(ok & ~found & ~true)]
    return dict(counts)


def rates(c: np.ndarray) -> tuple[float, float, float]:
    """(share of flagged pixels that are water, share of water found, overlap = IoU)"""
    hit, false, miss, _ = (float(v) for v in c)
    return hit / max(hit + false, 1), hit / max(hit + miss, 1), hit / max(hit + false + miss, 1)


def report(counts: dict[str, np.ndarray]) -> None:
    print(f"{'':10} {'new water':^29} {'all water':^29}  label km²\n{'':10} " + "  correct  found   overlap    " * 2)
    for name, c in [*sorted(counts.items()), ("ALL", sum(counts.values()))]:
        print(f"{name:10} " + "  ".join("  ".join(f"{100 * v:6.1f}%" for v in rates(c[k])) + "    " for k in (0, 1))
              + f"{(c[1][0] + c[1][2]) / 1e4:7.0f}")


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("step", choices=["fetch", "score"])
    p.add_argument("cache", type=Path)
    p.add_argument("--splits", default="test,bolivia")
    p.add_argument("--shard", default="0/1")
    a = p.parse_args()
    found = tiles(a.cache, a.splits.split(","))
    if a.step == "fetch":
        fetch(a.cache, found, tuple(map(int, a.shard.split("/"))))
    else:
        result = compare(a.cache, found)
        report(result)
        (a.cache / "scores.json").write_text(json.dumps({k: v.tolist() for k, v in result.items()}))
