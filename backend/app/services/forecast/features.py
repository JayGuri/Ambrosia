"""Feature engineering shared by model training (ERA5 + GloFAS reanalysis) and serving
(ECMWF IFS forecast + GloFAS forecast). One function, so train and serve cannot drift.

Input: a daily frame indexed by date with columns
    precip_mm      daily precipitation sum (mm)
    sm1            soil moisture 0–7 cm (m³/m³, daily mean)
    sm2            soil moisture 7–28 cm (m³/m³, daily mean)
    discharge      GloFAS river discharge (m³/s), NaN where there is no modelled river

Features for day d use only rows with date <= d (precipitation *on* d is known in
hindsight for training and forecast for serving — the same quantity in both).
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import pandas as pd

HISTORY_DAYS = 31  # rows required before the target day


@dataclass(frozen=True)
class Feature:
    name: str
    label: str
    unit: str


FEATURES: tuple[Feature, ...] = (
    Feature("p1", "Rain on the day", "mm"),
    Feature("p3", "Rain, last 3 days", "mm"),
    Feature("p7", "Rain, last 7 days", "mm"),
    Feature("p14", "Rain, last 14 days", "mm"),
    Feature("p30", "Rain, last 30 days", "mm"),
    Feature("pmax7", "Wettest day in last 7", "mm"),
    Feature("p7_share30", "Share of 30-day rain that fell in the last 7 days", "ratio"),
    Feature("sm1", "Topsoil moisture (0–7 cm)", "m³/m³"),
    Feature("sm1_d7", "Topsoil moisture change over 7 days", "m³/m³"),
    Feature("sm2", "Subsoil moisture (7–28 cm)", "m³/m³"),
    Feature("q_log", "River discharge (log)", "log m³/s"),
    Feature("q_ratio", "River discharge vs. its 30-day median", "ratio"),
    Feature("q_d3", "River discharge change over 3 days", "ratio"),
    Feature("has_river", "Point lies on a modelled river", "flag"),
    Feature("elevation", "Ground elevation", "m"),
    Feature("abs_lat", "Absolute latitude", "°"),
)
FEATURE_NAMES: list[str] = [f.name for f in FEATURES]


def daily_frame(dates: list[str], precip: list, sm1: list, sm2: list, discharge: list | None) -> pd.DataFrame:
    """Build the canonical daily input frame from parallel lists (None → NaN)."""
    n = len(dates)
    df = pd.DataFrame(
        {
            "precip_mm": pd.to_numeric(pd.Series(precip, dtype="object"), errors="coerce").to_numpy(),
            "sm1": pd.to_numeric(pd.Series(sm1, dtype="object"), errors="coerce").to_numpy(),
            "sm2": pd.to_numeric(pd.Series(sm2, dtype="object"), errors="coerce").to_numpy(),
            "discharge": (pd.to_numeric(pd.Series(discharge, dtype="object"), errors="coerce").to_numpy()
                          if discharge is not None else np.full(n, np.nan)),
        },
        index=pd.to_datetime(dates),
    )
    df.index.name = "date"
    return df.sort_index()


def compute_features(df: pd.DataFrame, elevation: float, lat: float) -> pd.DataFrame:
    """Return one feature row per date of `df` that has HISTORY_DAYS of history before it."""
    p = df["precip_mm"].fillna(0.0)
    sm1 = df["sm1"].interpolate(limit_direction="both")
    sm2 = df["sm2"].interpolate(limit_direction="both")
    q = df["discharge"]

    out = pd.DataFrame(index=df.index)
    out["p1"] = p
    for k in (3, 7, 14, 30):
        out[f"p{k}"] = p.rolling(k, min_periods=k).sum()
    out["pmax7"] = p.rolling(7, min_periods=7).max()
    out["p7_share30"] = out["p7"] / (out["p30"] + 1.0)
    out["sm1"] = sm1
    out["sm1_d7"] = sm1 - sm1.shift(7)
    out["sm2"] = sm2

    has_river = bool(q.notna().sum() >= 0.8 * len(q)) and float(np.nanmax(q.to_numpy(), initial=0.0)) > 0.5
    if has_river:
        qf = q.interpolate(limit_direction="both").clip(lower=0.0)
        median30 = qf.shift(1).rolling(30, min_periods=20).median()
        out["q_log"] = np.log1p(qf)
        out["q_ratio"] = (qf + 1.0) / (median30 + 1.0)
        out["q_d3"] = (qf + 1.0) / (qf.shift(3) + 1.0)
    else:
        out["q_log"], out["q_ratio"], out["q_d3"] = 0.0, 1.0, 1.0
    out["has_river"] = float(has_river)
    out["elevation"] = float(elevation)
    out["abs_lat"] = abs(float(lat))

    out = out.iloc[HISTORY_DAYS - 1:] if len(out) >= HISTORY_DAYS else out.iloc[0:0]
    return out[FEATURE_NAMES].dropna()
