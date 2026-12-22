# Model card: flood-onset-hgb-1

The machine-readable card, `artifacts/model_card.json`, is written by `ml/train.py` and served at `/api/forecast/model`. This page explains it.

## What it predicts

For a point and a day: **how closely the weather, soil and river conditions match the onset of past reported floods.** The workspace's 7-day flood outlook shows this score for each forecast day.

The score is calibrated on a matched sample in which 27 % of rows are flood onsets. So "40 %" means that, among matched flood and non-flood days, about 40 % of days scoring this way were onsets. **It is not the real-world daily chance of a flood**, which is far lower. The app labels it a *flood signal* for this reason.

## Data

| | |
|---|---|
| Labels | 1,400 GDACS flood events, March 2016 – October 2025, 185 countries and territories (most: Indonesia 41, India 37, Brazil, Colombia and France 30 each) |
| Positives | The event's point on its start date (1,400) |
| Controls | The same point 45 and 80 days earlier (2,448) and on the same day-of-year in another year (1,378). A control is dropped if any GDACS flood lies within 100 km and 30 days of it |
| Samples | 5,226, no missing values (`data/samples.csv`) |
| Inputs | ERA5 rain and soil moisture (Open-Meteo archive), GloFAS river discharge, elevation, latitude |

Matching each flood with controls at the same place forces the model to learn *weather*, not *geography*.

The 16 features are:
- rain over 1, 3, 7, 14 and 30 days;
- the wettest day of the last 7;
- the share of 30-day rain that fell in the last 7 days;
- topsoil moisture and its 7-day change, and subsoil moisture;
- log discharge, discharge vs. its 30-day median, and the 3-day discharge change;
- whether a modelled river is present;
- elevation and absolute latitude.

Every feature for day *d* uses only data from before *d* (`test_compute_features_uses_only_history`). Serving computes the same features with the same code from ECMWF forecasts, so there is no train/serve skew in definitions.

## Model

`HistGradientBoostingClassifier` with:
- `max_iter=300`
- `learning_rate=0.05`
- `max_leaf_nodes=15`
- `min_samples_leaf=20`
- `l2_regularization=1.0`

Isotonic calibration is fitted on the out-of-fold scores. The served model is refit on all data.

## Evaluation

The model is evaluated with 5-fold cross-validation grouped by event: a flood and its own controls are never split between training and testing. The calibration below is cross-fitted, meaning each fold is calibrated by an isotonic fit on the other folds only.

| | ROC-AUC | PR-AUC |
|---|---|---|
| **Model** | **0.733** | **0.517** |
| 3-day rain alone | 0.706 | 0.462 |
| River discharge vs. median alone | 0.595 | 0.358 |
| Chance | 0.500 | 0.268 |

Brier score: 0.169, against 0.196 for always predicting the base rate (lower is better).

| Predicted | Rows | Mean predicted | Observed |
|---|---|---|---|
| 0.0–0.2 | 2,524 | 0.13 | 0.14 |
| 0.2–0.4 | 1,544 | 0.29 | 0.28 |
| 0.4–0.6 | 944 | 0.48 | 0.48 |
| 0.6–0.8 | 165 | 0.73 | 0.79 |
| 0.8–1.0 | 49 | 0.88 | 0.63 |

**Reading this honestly:**
- The model beats chance clearly.
- It beats the best one-feature rule (3-day rain) only modestly: +0.03 ROC-AUC, +0.06 PR-AUC.
- Calibration holds up to about 0.6. Above 0.8 it is overconfident (0.88 predicted, 0.63 observed), on only 49 rows.

Treat a "severe" signal as "strongly flood-like conditions", not as near-certainty.

## Intended use

Use it to flag days in the coming week when conditions at a place look like the start of past large floods, so that someone checks official warnings, river gauges and local knowledge. It complements a forecaster; it is not a warning service.

**Not for:**
- flash floods in small catchments;
- urban drainage flooding;
- coastal surge;
- deciding on evacuation without official guidance.

## Limitations

- **GDACS bias:** GDACS records large, impactful floods. Small and local floods, and regions with less reporting, are under-represented.
- **Location precision:** event coordinates mark a flood's region, not the flooded area itself.
- **Reanalysis vs. forecasts:** training uses reanalysis (observed weather), while serving uses forecasts. Forecast error adds to model error, and grows after day 3.
- **Flat dry-season scores:** when no rain is forecast, scores sit on one isotonic step, so every day shows the same value.

## Reproduce

```bash
cd backend
python -m ml.build_dataset --events 1400   # ~30,000 Open-Meteo units; resumes from cache across days
python -m ml.train
```

The training data is committed (`data/samples.csv`, `data/gdacs_flood_events.csv`), so `ml.train` alone reproduces these numbers.
