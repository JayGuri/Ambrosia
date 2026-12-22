"""The "forecast" analysis: 7-day flood-onset outlook for a point from ECMWF forecasts + GloFAS discharge."""

from __future__ import annotations

import functools
import json
from datetime import UTC, datetime
from typing import Any

import joblib
import numpy as np
import pandas as pd

from app import jobs
from app.config import BACKEND_DIR
from app.errors import AnalysisError
from app.services import briefing
from app.services.forecast.features import FEATURES, compute_features, daily_frame
from app.services.http import UpstreamError, get_json

MODEL_PATH = BACKEND_DIR / "ml" / "artifacts" / "forecast_model.joblib"
FORECAST = "https://api.open-meteo.com/v1/forecast"
FLOOD = "https://flood-api.open-meteo.com/v1/flood"
PAST_DAYS, DAYS = 31, 7
LABELS = {f.name: f for f in FEATURES}
# Drivers worth explaining to a person; place constants (elevation, latitude, river flag) are context, not drivers.
EXPLAINABLE = ["p1", "p3", "p7", "p14", "p30", "pmax7", "sm1", "sm1_d7", "sm2", "q_ratio", "q_d3"]


def level_for(p: float) -> str:
    return "none" if p < 0.2 else "low" if p < 0.4 else "moderate" if p < 0.6 else "high" if p < 0.8 else "severe"


@functools.lru_cache(maxsize=1)
def load_bundle(mtime: float) -> dict[str, Any]:  # mtime in the key: retraining is picked up without a restart
    # joblib unpickles, so this must only ever read the server's own artifact: MODEL_PATH is fixed, written by
    # ml/train.py at deploy time, and never derived from user input or downloaded at runtime.
    return joblib.load(MODEL_PATH)


def bundle() -> dict[str, Any]:
    if not MODEL_PATH.exists():
        raise AnalysisError("model_unavailable", "The forecast model has not been trained on this server yet.")
    return load_bundle(MODEL_PATH.stat().st_mtime)


def fetch_inputs(lat: float, lon: float) -> tuple[pd.DataFrame, float]:
    """31 days of recent conditions plus the 7-day forecast, as one daily frame (same layers as training)."""
    w = get_json(FORECAST, service="Open-Meteo", timeout=60, params={
        "latitude": lat, "longitude": lon, "models": "ecmwf_ifs025", "timezone": "GMT",
        "daily": "precipitation_sum", "hourly": "soil_moisture_0_to_7cm,soil_moisture_7_to_28cm",
        "past_days": PAST_DAYS, "forecast_days": DAYS})
    try:
        f = get_json(FLOOD, service="Open-Meteo flood", timeout=60, params={
            "latitude": lat, "longitude": lon, "daily": "river_discharge", "past_days": PAST_DAYS, "forecast_days": DAYS})
        discharge = dict(zip(f["daily"]["time"], f["daily"]["river_discharge"], strict=True))
    except (UpstreamError, KeyError):
        discharge = {}
    hourly = pd.DataFrame({"sm1": w["hourly"]["soil_moisture_0_to_7cm"], "sm2": w["hourly"]["soil_moisture_7_to_28cm"]},
                          index=pd.to_datetime(w["hourly"]["time"])).apply(pd.to_numeric, errors="coerce")
    daily_sm = hourly.resample("D").mean()
    dates = w["daily"]["time"]
    frame = daily_frame(dates, w["daily"]["precipitation_sum"],
                        [daily_sm["sm1"].get(pd.Timestamp(d)) for d in dates],
                        [daily_sm["sm2"].get(pd.Timestamp(d)) for d in dates],
                        [discharge.get(d) for d in dates] if discharge else None)
    return frame, float(w.get("elevation") or 0.0)


def from_browser(w: dict[str, Any]) -> tuple[pd.DataFrame, float]:
    """The same daily frame as fetch_inputs, from weather the browser sent (validated by schemas.PointWeather)."""
    d = w["days"]
    flow = [x["discharge"] for x in d]
    return daily_frame([x["date"] for x in d], [x["precip_mm"] for x in d], [x["sm1"] for x in d], [x["sm2"] for x in d],
                       flow if any(v is not None for v in flow) else None), float(w["elevation_m"])


def score(b: dict[str, Any], X: pd.DataFrame) -> np.ndarray:
    return b["calibrator"].predict(b["model"].predict_proba(X[b["features"]])[:, 1])


def percentile(b: dict[str, Any], feature: str, value: float) -> float:
    q = np.asarray(b["reference"]["quantiles"][feature])
    return round(float(np.interp(value, q, np.linspace(0, 100, len(q)), left=0, right=100)), 0)


def drivers(b: dict[str, Any], row: pd.DataFrame, top: int = 4) -> list[dict[str, Any]]:
    """One-at-a-time ablation: how much the probability moves when a feature is reset to its typical non-flood
    value. Model-agnostic and honest about direction; not an additive decomposition."""
    base = float(score(b, row)[0])
    median = b["reference"]["median"]
    effects = []
    for f in EXPLAINABLE:
        if row["has_river"].iloc[0] == 0 and f.startswith("q_"):
            continue
        alt = row.copy()
        alt[f] = median[f]
        effects.append((base - float(score(b, alt)[0]), f))
    effects.sort(key=lambda e: abs(e[0]), reverse=True)
    out = []
    for delta, f in effects[:top]:
        if abs(delta) < 0.01:
            continue
        v = float(row[f].iloc[0])
        out.append({"feature": f, "label": LABELS[f].label, "value": round(v, 3), "unit": LABELS[f].unit,
                    "percentile": percentile(b, f, v), "direction": "up" if delta > 0 else "down",
                    "effect": round(delta, 3)})
    return out


@jobs.register("forecast")
def run(ctx: jobs.JobContext, params: dict[str, Any]) -> jobs.JobOutput:
    b = bundle()
    lat, lon = params["place"]["lat"], params["place"]["lon"]
    ctx.report("Getting the weather and river forecast", 0.1)
    sent = params.get("weather")
    frame, elevation = from_browser(sent) if sent else fetch_inputs(lat, lon)
    ctx.report("Working out rain, soil and river conditions", 0.5)
    feats = compute_features(frame, elevation, lat)
    today = pd.Timestamp(datetime.now(UTC).date())
    feats = feats[feats.index >= today].iloc[:DAYS]
    if feats.empty:
        raise AnalysisError("upstream_unavailable", "Forecast data for this place is incomplete. Try again shortly.")
    ctx.report("Scoring the next 7 days", 0.75)
    probs = score(b, feats)
    days = []
    for (ts, row), p in zip(feats.iterrows(), probs, strict=True):
        has_river = row["has_river"] == 1
        days.append({"date": ts.date().isoformat(), "probability": round(float(p), 3), "level": level_for(float(p)),
                     "precip_mm": round(float(row["p1"]), 1), "precip_72h_mm": round(float(row["p3"]), 1),
                     "soil_moisture": round(float(row["sm1"]), 3),
                     "discharge_m3s": round(float(np.expm1(row["q_log"])), 2) if has_river else None,
                     "discharge_ratio": round(float(row["q_ratio"]), 2) if has_river else None})
    peak_i = int(np.argmax(probs))
    peak = {k: days[peak_i][k] for k in ("date", "probability", "level")}
    q = frame["discharge"].dropna()
    has_river = bool(feats["has_river"].iloc[0] == 1)
    result = {
        "days": days, "peak": peak, "drivers": drivers(b, feats.iloc[[peak_i]]),
        "river": {"has_river": has_river,
                  "discharge_p95_m3s": round(float(np.percentile(q, 95)), 2) if has_river and len(q) else None},
        "model": {"version": b["version"], **_card_metrics()},
        "elevation_m": round(elevation, 1),
    }
    result["briefing"] = briefing.forecast(params["place"]["name"], result)
    if sent:
        result["briefing"]["caveats"].append(briefing.BROWSER_WEATHER)
    return jobs.JobOutput(result=result, headline=result["briefing"]["headline"], level=peak["level"])


def _card_metrics() -> dict[str, float | None]:
    card = MODEL_PATH.parent / "model_card.json"
    if not card.exists():
        return {"roc_auc": None, "pr_auc": None}
    m = json.loads(card.read_text(encoding="utf-8"))["metrics"]
    return {"roc_auc": m.get("roc_auc"), "pr_auc": m.get("pr_auc")}

