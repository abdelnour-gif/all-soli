"""Anomaly detection on daily metrics.

Expected value = median of the same weekday over the previous 4 weeks (robust to outliers).
Robust z-score = (actual - expected) / (1.4826 * MAD). |z| >= 3 is reported. An Isolation Forest
over several daily metrics at once catches days that are unusual in combination.
"""
from __future__ import annotations

import numpy as np
import pandas as pd
from sklearn.ensemble import IsolationForest

from ..analytics.core import daily_series
from ..store_data import StoreData


def _robust(series: pd.Series, min_scale: float) -> pd.DataFrame:
    rows = []
    for i in range(28, len(series)):
        same = series.iloc[[i - 7, i - 14, i - 21, i - 28]]
        exp = float(np.median(same))
        mad = float(np.median(np.abs(same - exp)))
        scale = max(1.4826 * mad, min_scale, 0.15 * abs(exp))
        rows.append((series.index[i], float(series.iloc[i]), exp, (float(series.iloc[i]) - exp) / scale))
    return pd.DataFrame(rows, columns=["date", "actual", "expected", "z"]).set_index("date")


def detect(data: StoreData, days: int = 90, report_days: int = 30) -> dict:
    key = ("anomaly", days, report_days)
    if key in data.cache:
        return data.cache[key]
    ds = pd.DataFrame(daily_series(data, days + 28)).set_index("date")
    ds.index = pd.to_datetime(ds.index)
    ds = ds.iloc[:-1]  # today is incomplete
    ds["delivery_rate"] = ds["delivered"] / (ds["delivered"] + ds["failed"]).replace(0, np.nan)
    ds["aov"] = ds["sales"] / ds["orders"].replace(0, np.nan)
    events = []
    cutoff = ds.index.max() - pd.Timedelta(days=report_days)
    for metric, min_scale in (("orders", 3.0), ("sales", 5000.0), ("ad_spend", 500.0)):
        r = _robust(ds[metric], min_scale)
        for d, row in r[(r.index > cutoff) & (r["z"].abs() >= 3)].iterrows():
            events.append({"date": d.strftime("%Y-%m-%d"), "metric": metric, "actual": row["actual"],
                           "expected": row["expected"], "z": float(row["z"]),
                           "direction": "up" if row["z"] > 0 else "down"})
    # delivery-rate drops (only days with enough closed orders)
    dr = ds["delivery_rate"].dropna()
    if len(dr) > 30:
        base, sd = dr.iloc[:-report_days].mean(), dr.iloc[:-report_days].std() or 0.05
        for d, v in dr[dr.index > cutoff].items():
            n = ds.loc[d, "delivered"] + ds.loc[d, "failed"]
            z = (v - base) / max(sd, np.sqrt(base * (1 - base) / max(n, 1)))
            if z <= -3 and n >= 10:
                events.append({"date": d.strftime("%Y-%m-%d"), "metric": "delivery_rate", "actual": float(v),
                               "expected": float(base), "z": float(z), "direction": "down"})
    # multivariate: Isolation Forest
    feats = ds[["orders", "sales", "ad_spend", "aov"]].fillna(0)
    iso_days = []
    if len(feats) >= 40:
        iso = IsolationForest(n_estimators=200, contamination=0.03, random_state=0).fit(feats)
        flags = pd.Series(iso.predict(feats), index=feats.index)
        iso_days = [d.strftime("%Y-%m-%d") for d in flags[(flags == -1) & (flags.index > cutoff)].index]
    events.sort(key=lambda e: (e["date"], -abs(e["z"])), reverse=True)
    res = {"events": events[:20], "isolation_forest_days": iso_days}
    data.cache[key] = res
    return res
