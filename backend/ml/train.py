"""Train the flood-onset model on ml/data/samples.csv and write ml/artifacts/{forecast_model.joblib, model_card.json}.

    python -m ml.train

Evaluation is grouped 5-fold cross-validation by GDACS event, so no event's positive and its own controls are
ever split between train and test (that leak would flatter every metric). The model is compared against two
one-feature baselines a hydrologist would reach for first: 3-day rain and river discharge vs. its 30-day median.
Calibration: isotonic regression fitted on the out-of-fold scores, then applied to the model refit on all data.
The reported Brier score and reliability table are cross-fitted: each fold is calibrated by an isotonic fit on the
other folds only, so the calibrator is never scored on the scores it was fitted to.
"""

from __future__ import annotations

import json
import sys
from datetime import UTC, datetime
from pathlib import Path

import joblib
import numpy as np
import pandas as pd
from sklearn.ensemble import HistGradientBoostingClassifier
from sklearn.isotonic import IsotonicRegression
from sklearn.metrics import average_precision_score, brier_score_loss, roc_auc_score
from sklearn.model_selection import StratifiedGroupKFold

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT.parent))
from app.services.forecast.features import FEATURE_NAMES  # noqa: E402

DATA = ROOT / "data" / "samples.csv"
ART = ROOT / "artifacts"
VERSION = "flood-onset-hgb-1"


def make_model(seed: int = 0) -> HistGradientBoostingClassifier:
    return HistGradientBoostingClassifier(max_iter=300, learning_rate=0.05, max_leaf_nodes=15, min_samples_leaf=20,
                                          l2_regularization=1.0, early_stopping=False, random_state=seed)


def oof_scores(X: pd.DataFrame, y: np.ndarray, groups: np.ndarray, folds: int = 5,
               seed: int = 0) -> tuple[np.ndarray, np.ndarray]:
    """Out-of-fold scores and each row's fold number."""
    out, fold = np.zeros(len(y)), np.zeros(len(y), dtype=int)
    for k, (tr, te) in enumerate(StratifiedGroupKFold(n_splits=folds, shuffle=True, random_state=seed).split(X, y, groups)):
        m = make_model(seed).fit(X.iloc[tr], y[tr])
        out[te], fold[te] = m.predict_proba(X.iloc[te])[:, 1], k
    return out, fold


def _isotonic(s: np.ndarray, y: np.ndarray) -> IsotonicRegression:
    return IsotonicRegression(out_of_bounds="clip", y_min=0.0, y_max=1.0).fit(s, y)


def cross_fitted_calibration(raw: np.ndarray, y: np.ndarray, fold: np.ndarray) -> np.ndarray:
    """Calibrated probabilities for evaluation: fold k is calibrated by an isotonic fit on the other folds."""
    cal = np.zeros(len(y))
    for k in np.unique(fold):
        te = fold == k
        cal[te] = _isotonic(raw[~te], y[~te]).predict(raw[te])
    return cal


def metrics(y: np.ndarray, s: np.ndarray) -> dict[str, float]:
    return {"roc_auc": round(float(roc_auc_score(y, s)), 4), "pr_auc": round(float(average_precision_score(y, s)), 4)}


def calibration_table(y: np.ndarray, p: np.ndarray, bins: int = 5) -> list[dict[str, float]]:
    edges = np.linspace(0, 1, bins + 1)
    rows = []
    for lo, hi in zip(edges[:-1], edges[1:], strict=True):
        m = (p >= lo) & (p < hi if hi < 1 else p <= hi)
        if m.sum():
            rows.append({"bin": f"{lo:.1f}-{hi:.1f}", "n": int(m.sum()), "mean_predicted": round(float(p[m].mean()), 3),
                         "observed_rate": round(float(y[m].mean()), 3)})
    return rows


def main() -> None:
    df = pd.read_csv(DATA, dtype={"event_id": str})
    df = df.dropna(subset=FEATURE_NAMES)
    X, y, groups = df[FEATURE_NAMES], df["label"].to_numpy(), df["event_id"].to_numpy()
    if y.sum() < 50 or (1 - y).sum() < 50:
        raise SystemExit(f"Not enough data to train: {int(y.sum())} positives, {int((1 - y).sum())} negatives.")

    raw, fold = oof_scores(X, y, groups)
    iso = _isotonic(raw, y)  # served
    cal = cross_fitted_calibration(raw, y, fold)  # evaluated
    model_m = metrics(y, raw)
    baselines = {"rain_3day": metrics(y, df["p3"].to_numpy()),
                 "discharge_ratio": metrics(y, df["q_ratio"].to_numpy())}
    model = make_model().fit(X, y)
    neg = df[df["label"] == 0]
    reference = {"median": {f: float(neg[f].median()) for f in FEATURE_NAMES},
                 "quantiles": {f: [float(v) for v in np.quantile(neg[f], np.linspace(0, 1, 101))] for f in FEATURE_NAMES}}

    ART.mkdir(exist_ok=True)
    joblib.dump({"version": VERSION, "features": FEATURE_NAMES, "model": model, "calibrator": iso,
                 "reference": reference}, ART / "forecast_model.joblib", compress=3)
    card = {
        "version": VERSION, "trained_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "task": "Will conditions at this place on this day match those at the onset of a reported flood?",
        "labels": "GDACS flood event onsets 2016-2025 (positives) against the same places 45-80 days earlier and on "
                  "the same day-of-year in another year with no event within 100 km and 30 days (controls).",
        "inputs": "ERA5 precipitation and soil moisture (Open-Meteo archive), GloFAS river discharge, elevation.",
        "samples": int(len(df)), "positives": int(y.sum()), "events": int(df["event_id"].nunique()),
        "evaluation": "Grouped 5-fold cross-validation by event (out-of-fold); calibration cross-fitted across folds.",
        "metrics": {**model_m, "brier_calibrated": round(float(brier_score_loss(y, cal)), 4),
                    "brier_base_rate": round(float(y.mean() * (1 - y.mean())), 4)},
        "baselines": baselines,
        "calibration": calibration_table(y, cal),
        "positive_rate": round(float(y.mean()), 3),
        "limitations": [
            "Probabilities are calibrated on a case-control sample in which about "
            f"{100 * y.mean():.0f}% of rows are flood onsets. They rank how flood-like conditions are; they are not "
            "the real-world daily chance of a flood, which is far lower.",
            "Trained on reanalysis (observed weather). Serving uses ECMWF forecasts, so forecast error adds to "
            "model error, increasingly after day 3.",
            "GDACS reports large, impactful floods. Small or local flash floods are under-represented.",
            "Event coordinates mark a flood's region, not each flooded street.",
        ],
        "features": FEATURE_NAMES,
    }
    (ART / "model_card.json").write_text(json.dumps(card, indent=2), encoding="utf-8")
    print(json.dumps({k: card[k] for k in ("samples", "positives", "events", "metrics", "baselines")}, indent=2))


if __name__ == "__main__":
    main()
