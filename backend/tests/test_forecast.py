import json
from datetime import UTC, datetime, timedelta

import numpy as np
import pandas as pd
import pytest

from app.services.forecast import features as F
from app.services.forecast import predict
from ml import train


def synthetic_samples(n_events=120, seed=0) -> pd.DataFrame:
    rng = np.random.default_rng(seed)
    rows = []
    for e in range(n_events):
        lat, elev = rng.uniform(-30, 50), rng.uniform(0, 800)
        for label in (1, 0, 0):
            wet = label == 1
            p3 = rng.gamma(4, 25) if wet else rng.gamma(1.5, 6)
            row = {f: rng.normal() for f in F.FEATURE_NAMES}
            row.update(p1=p3 / 3, p3=p3, p7=p3 * 1.5, p14=p3 * 2, p30=p3 * 3, pmax7=p3 / 2,
                       sm1=rng.uniform(0.15, 0.35), has_river=0.0,  # only rain carries signal q_log=0.0, q_ratio=1.0, q_d3=1.0,
                       elevation=elev, abs_lat=abs(lat))
            rows.append({"event_id": str(e), "kind": "pos" if label else "neg", "label": label, **row})
    return pd.DataFrame(rows)


@pytest.fixture(scope="module")
def trained(tmp_path_factory):
    d = tmp_path_factory.mktemp("ml")
    synthetic_samples().to_csv(d / "samples.csv", index=False)
    old = train.DATA, train.ART
    train.DATA, train.ART = d / "samples.csv", d / "artifacts"
    try:
        train.main()
    finally:
        train.DATA, train.ART = old
    return d / "artifacts"


def test_training_writes_card_and_beats_chance(trained):
    card = json.loads((trained / "model_card.json").read_text())
    assert card["metrics"]["roc_auc"] > 0.9 and card["samples"] == 360 and card["events"] == 120
    assert set(card["baselines"]) == {"rain_3day", "discharge_ratio"}
    assert (trained / "forecast_model.joblib").exists()


def test_served_card_has_what_the_methodology_page_reads(trained, client, monkeypatch):
    from app.routers import forecast as router
    monkeypatch.setattr(router, "MODEL_CARD", trained / "model_card.json")
    card = client.get("/api/forecast/model").json()
    assert {"events", "samples", "positive_rate", "evaluation", "limitations"} <= set(card)
    assert {"roc_auc", "pr_auc", "brier_calibrated", "brier_base_rate"} <= set(card["metrics"])
    assert card["features"][1] == {"name": "p3", "label": F.FEATURES[1].label}
    # Cross-fitted: the calibrator is not scored on the scores it was fitted to, so bins don't match exactly.
    assert any(r["mean_predicted"] != r["observed_rate"] for r in card["calibration"])


def test_compute_features_uses_only_history():
    days = pd.date_range("2024-01-01", periods=40).strftime("%Y-%m-%d").tolist()
    rain = [0.0] * 40
    rain[35] = 100.0
    df = F.daily_frame(days, rain, [0.2] * 40, [0.25] * 40, None)
    feats = F.compute_features(df, 10, 19)
    assert feats.loc["2024-02-04", "p3"] == 0  # day before the storm knows nothing about it
    assert feats.loc["2024-02-05", "p1"] == 100 and feats.loc["2024-02-07", "p3"] == 100
    assert (feats["has_river"] == 0).all() and len(feats) == 40 - F.HISTORY_DAYS + 1


@pytest.fixture
def served(trained, monkeypatch):
    monkeypatch.setattr(predict, "MODEL_PATH", trained / "forecast_model.joblib")
    start = datetime.now(UTC).date() - timedelta(days=predict.PAST_DAYS)
    dates = [(start + timedelta(days=i)).isoformat() for i in range(predict.PAST_DAYS + predict.DAYS)]
    rain = [1.0] * len(dates)
    for i in range(predict.PAST_DAYS + 2, predict.PAST_DAYS + 5):
        rain[i] = 80.0  # storm on days +2..+4
    frame = F.daily_frame(dates, rain, [0.2] * len(dates), [0.2] * len(dates), None)  # dry soil: rain must drive it
    monkeypatch.setattr(predict, "fetch_inputs", lambda lat, lon: (frame, 12.0))


def test_forecast_end_to_end(authed, served):
    r = authed.post("/api/analyses", json={"kind": "forecast", "params": {"place": {"name": "Pune, India",
                                                                                   "lat": 18.52, "lon": 73.86}}})
    a = r.json()["analysis"]
    assert a["status"] == "succeeded", a.get("error")
    res = a["result"]
    assert len(res["days"]) == 7 and res["days"][0]["date"] == datetime.now(UTC).date().isoformat()
    probs = [d["probability"] for d in res["days"]]
    assert max(probs) == res["peak"]["probability"] and res["peak"]["level"] in ("moderate", "high", "severe")
    assert probs[0] < res["peak"]["probability"]  # the storm, not today, drives the peak
    assert res["river"]["has_river"] is False and res["days"][0]["discharge_m3s"] is None
    assert res["drivers"] and res["drivers"][0]["direction"] == "up" and 0 <= res["drivers"][0]["percentile"] <= 100
    assert "not the chance" in " ".join(res["briefing"]["caveats"])


def test_forecast_without_model_fails_cleanly(authed, monkeypatch, tmp_path):
    monkeypatch.setattr(predict, "MODEL_PATH", tmp_path / "missing.joblib")
    before = authed.get("/api/auth/me").json()["user"]["usage"]["analyses_today"]
    r = authed.post("/api/analyses", json={"kind": "forecast", "params": {"place": {"name": "X", "lat": 1, "lon": 2}}})
    # Refused before queuing: no doomed job, and no quota spent on it.
    assert r.status_code == 503 and r.json()["error"]["code"] == "model_unavailable"
    assert authed.get("/api/auth/me").json()["user"]["usage"]["analyses_today"] == before


def test_forecast_wording_is_a_signal_not_a_chance():
    from app.services.briefing import _d, _usual, signal
    assert signal(0.093) == "9/100" and "%" not in signal(0.5)
    assert _d("2026-12-26") == "Sat 26 Dec 2026"
    assert [_usual(p).split(" what")[0] for p in (3, 20, 50, 80, 97)] == ["far below", "below", "about", "above", "far above"]


def _browser_weather(**change):
    start = datetime.now(UTC).date() - timedelta(days=31)
    days = [{"date": (start + timedelta(days=i)).isoformat(), "precip_mm": 2.0, "sm1": 0.3, "sm2": 0.3, "discharge": None}
            for i in range(38)]
    days[5].update(change)
    return {"days": days, "elevation_m": 12.0}


def test_forecast_uses_weather_sent_by_the_browser(authed, served, monkeypatch):
    def no_fetch(lat, lon):
        raise AssertionError("the server must not fetch when the browser sent weather")
    monkeypatch.setattr(predict, "fetch_inputs", no_fetch)
    body = {"kind": "forecast", "params": {"place": {"name": "X", "lat": 19.0, "lon": 73.0}, "weather": _browser_weather()}}
    a = authed.post("/api/analyses", json=body).json()["analysis"]
    a = authed.get(f"/api/analyses/{a['id']}").json()["analysis"]
    assert a["status"] == "succeeded" and len(a["result"]["days"]) == 7
    assert any("browser" in c for c in a["result"]["briefing"]["caveats"])


@pytest.mark.parametrize("bad", [{"precip_mm": -1}, {"sm1": 3}, {"date": "2020-01-01"}])
def test_impossible_browser_weather_is_refused(authed, served, bad):
    r = authed.post("/api/analyses", json={"kind": "forecast", "params": {
        "place": {"name": "X", "lat": 19.0, "lon": 73.0}, "weather": _browser_weather(**bad)}})
    assert r.status_code == 422
