"""Build the flood-forecast training set from REAL flood events.

Ground truth: GDACS flood events (Global Disaster Alert and Coordination System).
Design: case-control at the event location, so the model must learn *weather*, not *place*:
  pos      = (event point, event start date)                        label 1
  neg_pre  = same point, 45 and 80 days before the event           label 0
  neg_doy  = same point, same day-of-year, another year            label 0
A negative is dropped if any GDACS flood lies within 100 km and ±30 days of it.

Features come from Open-Meteo: ERA5 archive (rain, soil moisture) + GloFAS reanalysis
(river discharge), via the same `compute_features` used in production.

Usage:  python -m ml.build_dataset --events 900
Resumable: every API response is cached under backend/.cache/http; re-running only
fetches what is missing. Stops cleanly when the free daily quota is exhausted.
"""

from __future__ import annotations

import argparse
import collections
import math
import random
import sys
import time
from datetime import date, datetime, timedelta
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app.services.forecast.features import FEATURE_NAMES, HISTORY_DAYS, compute_features, daily_frame  # noqa: E402
from app.services.http import QuotaExhausted, UpstreamError, get_json, is_cached  # noqa: E402

CACHE = ROOT / ".cache" / "http"
OUT = ROOT / "ml" / "data" / "samples.csv"
EVENTS_OUT = ROOT / "ml" / "data" / "gdacs_flood_events.csv"
GDACS = "https://www.gdacs.org/gdacsapi/api/events/geteventlist/SEARCH"
ARCHIVE = "https://archive-api.open-meteo.com/v1/archive"
FLOOD = "https://flood-api.open-meteo.com/v1/flood"
FIRST_YEAR, LAST_YEAR = 2016, 2025
LAST_DATE = date(2025, 10, 31)  # ERA5 archive lags; keep a safe margin


# ── quota-aware throttle (Open-Meteo free tier: 600/min, 5 000/h, 10 000/day weighted) ──
class Throttle:
    def __init__(self, per_hour: float = 4500, per_min: float = 450):
        self.events: collections.deque[tuple[float, float]] = collections.deque()
        self.per_hour, self.per_min = per_hour, per_min
        self.total = 0.0

    def spend(self, units: float) -> None:
        while True:
            now = time.time()
            while self.events and now - self.events[0][0] > 3600:
                self.events.popleft()
            hour = sum(u for _, u in self.events)
            minute = sum(u for t, u in self.events if now - t < 60)
            if hour + units <= self.per_hour and minute + units <= self.per_min:
                break
            time.sleep(5)
        self.events.append((time.time(), units))
        self.total += units


def call_weight(n_vars: int, n_days: int) -> float:
    return max(1.0, n_vars / 10) * max(1.0, n_days / 14)


# ── GDACS ground truth ──
def gdacs_events() -> pd.DataFrame:
    rows = []
    for year in range(FIRST_YEAR, LAST_YEAR + 1):
        page = 1
        while True:
            data = get_json(GDACS, service="GDACS", cache_dir=CACHE, timeout=90, params={
                "eventlist": "FL", "fromDate": f"{year}-01-01", "toDate": f"{year}-12-31",
                "alertlevel": "Green;Orange;Red", "pagesize": 100, "pagenumber": page})
            feats = data.get("features", [])
            for f in feats:
                p, g = f["properties"], f.get("geometry") or {}
                if g.get("type") != "Point":
                    continue
                lon, lat = g["coordinates"][:2]
                rows.append({"event_id": int(p["eventid"]), "lat": round(float(lat), 3), "lon": round(float(lon), 3),
                             "start": p["fromdate"][:10], "end": p["todate"][:10],
                             "alert": p.get("alertlevel"), "country": p.get("country")})
            if len(feats) < 100:
                break
            page += 1
    df = pd.DataFrame(rows).sort_values("start").drop_duplicates("event_id", keep="first")
    df = df[(df["start"] >= f"{FIRST_YEAR}-03-01") & (df["start"] <= LAST_DATE.isoformat())]
    return df.reset_index(drop=True)


def haversine_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = p2 - p1, math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 6371 * 2 * math.asin(math.sqrt(a))


def near_event(events: pd.DataFrame, lat: float, lon: float, d: date) -> bool:
    lo, hi = (d - timedelta(days=30)).isoformat(), (d + timedelta(days=30)).isoformat()
    window = events[(events["start"] <= hi) & (events["end"] >= lo)]
    return any(haversine_km(lat, lon, r.lat, r.lon) <= 100 for r in window.itertuples())


# ── weather + discharge for a point and date range ──
def fetch_block(lat: float, lon: float, start: date, end: date, throttle: Throttle) -> tuple[pd.DataFrame, float]:
    days = (end - start).days + 1
    a_params = {"latitude": lat, "longitude": lon, "start_date": start.isoformat(), "end_date": end.isoformat(),
                "daily": "precipitation_sum,soil_moisture_0_to_7cm_mean,soil_moisture_7_to_28cm_mean",
                "timezone": "GMT"}
    f_params = {"latitude": lat, "longitude": lon, "start_date": start.isoformat(), "end_date": end.isoformat(),
                "daily": "river_discharge"}
    if not is_cached("GET", ARCHIVE, CACHE, a_params):
        throttle.spend(call_weight(3, days))
    a = get_json(ARCHIVE, service="Open-Meteo archive", params=a_params, cache_dir=CACHE, timeout=60)
    if not is_cached("GET", FLOOD, CACHE, f_params):
        throttle.spend(call_weight(1, days))
    try:
        f = get_json(FLOOD, service="Open-Meteo flood", params=f_params, cache_dir=CACHE, timeout=60)
        discharge = f.get("daily", {}).get("river_discharge")
    except UpstreamError as exc:
        if isinstance(exc, QuotaExhausted):
            raise
        discharge = None  # no river cell here
    d = a["daily"]
    frame = daily_frame(d["time"], d["precipitation_sum"], d["soil_moisture_0_to_7cm_mean"],
                        d["soil_moisture_7_to_28cm_mean"], discharge)
    return frame, float(a.get("elevation") or 0.0)


def feature_row(frame: pd.DataFrame, elevation: float, lat: float, day: date) -> dict | None:
    feats = compute_features(frame.loc[: pd.Timestamp(day)], elevation, lat)
    ts = pd.Timestamp(day)
    if ts not in feats.index:
        return None
    return feats.loc[ts].to_dict()


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--events", type=int, default=900)
    ap.add_argument("--seed", type=int, default=42)
    args = ap.parse_args()

    events = gdacs_events()
    EVENTS_OUT.parent.mkdir(parents=True, exist_ok=True)
    events.to_csv(EVENTS_OUT, index=False)
    print(f"GDACS flood events {FIRST_YEAR}–{LAST_DATE}: {len(events)}")

    rng = random.Random(args.seed)
    order = list(events.index)
    rng.shuffle(order)
    throttle = Throttle()
    rows: list[dict] = []
    done_events = 0
    t0 = time.time()
    try:
        for i in order[: args.events]:
            ev = events.loc[i]
            d = date.fromisoformat(ev["start"])
            lat, lon = float(ev["lat"]), float(ev["lon"])

            block_a, elev = fetch_block(lat, lon, d - timedelta(days=80 + HISTORY_DAYS + 4), d, throttle)
            samples = [("pos", d, 1)] + [("neg_pre", d - timedelta(days=k), 0) for k in (45, 80)]
            for kind, day, label in samples:
                if label == 0 and near_event(events, lat, lon, day):
                    continue
                feats = feature_row(block_a, elev, lat, day)
                if feats:
                    rows.append({"event_id": int(ev["event_id"]), "kind": kind, "lat": lat, "lon": lon,
                                 "date": day.isoformat(), "label": label, **feats})

            years = [y for y in (d.year - 2, d.year - 1, d.year + 1, d.year + 2) if FIRST_YEAR <= y <= LAST_DATE.year]
            rng.shuffle(years)
            for y in years:
                try:
                    d2 = d.replace(year=y)
                except ValueError:
                    d2 = d.replace(year=y, day=28)
                if d2 > LAST_DATE or near_event(events, lat, lon, d2):
                    continue
                block_b, elev_b = fetch_block(lat, lon, d2 - timedelta(days=HISTORY_DAYS + 4), d2, throttle)
                feats = feature_row(block_b, elev_b, lat, d2)
                if feats:
                    rows.append({"event_id": int(ev["event_id"]), "kind": "neg_doy", "lat": lat, "lon": lon,
                                 "date": d2.isoformat(), "label": 0, **feats})
                break

            done_events += 1
            if done_events % 25 == 0:
                print(f"[{datetime.now():%H:%M}] events {done_events}  samples {len(rows)}  "
                      f"units {throttle.total:.0f}  {time.time() - t0:.0f}s", flush=True)
    except QuotaExhausted:
        print("Open-Meteo daily quota exhausted — saving partial dataset; re-run tomorrow to continue.")
    finally:
        df = pd.DataFrame(rows, columns=["event_id", "kind", "lat", "lon", "date", "label", *FEATURE_NAMES])
        df.to_csv(OUT, index=False, float_format="%.5g")
        print(f"wrote {OUT} — {len(df)} samples from {done_events} events "
              f"({int(df['label'].sum()) if len(df) else 0} positive)")


if __name__ == "__main__":
    main()
