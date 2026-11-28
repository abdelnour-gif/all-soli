"""Demand forecasting with honest model selection.

Three candidate models are back-tested on the most recent weeks (rolling origin):
  * seasonal_naive  - the value from the same weekday last week (classic baseline)
  * dow_average     - recent 4-week level x weekday profile
  * gradient_boost  - HistGradientBoosting on lags, rolling means and calendar features
                      (Ramadan, Eid, weekend, summer), forecast recursively
The model with the lowest WAPE wins; prediction intervals come from its back-test errors.
With too little history we fall back to the baselines and say so.
"""
from __future__ import annotations

import warnings

import numpy as np
import pandas as pd
from sklearn.ensemble import HistGradientBoostingRegressor

from .calendar import calendar_features

LAGS = [1, 2, 7, 14, 21, 28]
MIN_DAYS_GBM = 120
MIN_DAYS_ANY = 21


def wape(y, yhat) -> float:
    y, yhat = np.asarray(y, float), np.asarray(yhat, float)
    denom = np.abs(y).sum()
    return float(np.abs(y - yhat).sum() / denom) if denom > 0 else float("nan")


def mae(y, yhat) -> float:
    return float(np.mean(np.abs(np.asarray(y, float) - np.asarray(yhat, float))))


# --- candidate models -------------------------------------------------------------------------

def _seasonal_naive(hist: pd.Series, horizon: int) -> np.ndarray:
    last_week = hist.iloc[-7:].to_numpy()
    return np.array([last_week[i % 7] for i in range(horizon)], dtype=float)


def _dow_average(hist: pd.Series, horizon: int) -> np.ndarray:
    recent = hist.iloc[-28:]
    level = recent.mean()
    longer = hist.iloc[-112:]
    prof = longer.groupby(longer.index.dayofweek).mean()
    prof = (prof / prof.mean()).reindex(range(7)).fillna(1.0) if prof.mean() > 0 else pd.Series(1.0, index=range(7))
    idx = pd.date_range(hist.index[-1] + pd.Timedelta(days=1), periods=horizon, freq="D")
    return np.array([level * prof[d.dayofweek] for d in idx], dtype=float)


def _features(y: pd.Series) -> pd.DataFrame:
    df = calendar_features(y.index)
    for lag in LAGS:
        df[f"lag_{lag}"] = y.shift(lag)
    df["roll7"] = y.shift(1).rolling(7).mean()
    df["roll28"] = y.shift(1).rolling(28).mean()
    df["same_dow_mean4"] = (y.shift(7) + y.shift(14) + y.shift(21) + y.shift(28)) / 4
    df["t"] = np.arange(len(y))
    return df


class _GBM:
    def __init__(self, seed: int = 0):
        self.model = HistGradientBoostingRegressor(max_iter=250, learning_rate=0.05, max_leaf_nodes=15,
                                                   min_samples_leaf=10, l2_regularization=1.0, random_state=seed,
                                                   loss="poisson")

    def fit(self, hist: pd.Series) -> "_GBM":
        X = _features(hist)
        ok = X.notna().all(axis=1)
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            self.model.fit(X[ok], hist[ok].clip(lower=0))
        return self

    def predict(self, hist: pd.Series, horizon: int) -> np.ndarray:
        y = hist.copy()
        out = []
        for _ in range(horizon):
            nxt = y.index[-1] + pd.Timedelta(days=1)
            y.loc[nxt] = np.nan
            X = _features(y).iloc[[-1]]
            pred = float(self.model.predict(X)[0])
            y.loc[nxt] = max(pred, 0.0)
            out.append(max(pred, 0.0))
        return np.array(out)


def _gbm_forecast(hist: pd.Series, horizon: int) -> np.ndarray:
    return _GBM().fit(hist).predict(hist, horizon)


def _ensemble(hist: pd.Series, horizon: int) -> np.ndarray:
    """Equal-weight average of the seasonal profile and gradient boosting (reduces variance)."""
    return 0.5 * _dow_average(hist, horizon) + 0.5 * _gbm_forecast(hist, horizon)


MODELS = {"seasonal_naive": _seasonal_naive, "dow_average": _dow_average, "gradient_boost": _gbm_forecast,
          "ensemble": _ensemble}


def backtest(series: pd.Series, horizon: int = 14, folds: int = 3, models: list[str] | None = None) -> dict:
    """Rolling-origin evaluation. Returns per-model metrics and the residuals of each model."""
    n = len(series)
    gbm_ok = n >= MIN_DAYS_GBM + horizon * folds
    models = models or [m for m in MODELS if m not in ("gradient_boost", "ensemble") or gbm_ok]
    results: dict[str, dict] = {}
    preds: dict[str, list] = {}
    truth: list = []
    for f in range(folds, 0, -1):
        cut = n - f * horizon
        if cut < MIN_DAYS_ANY:
            continue
        hist, test = series.iloc[:cut], series.iloc[cut:cut + horizon]
        truth.append(test.to_numpy())
        fold = {}
        for name in models:
            if name == "ensemble":
                continue
            fold[name] = MODELS[name](hist, len(test))
        if "ensemble" in models:  # reuse the component forecasts instead of refitting
            fold["ensemble"] = 0.5 * fold.get("dow_average", _dow_average(hist, len(test))) + \
                0.5 * fold.get("gradient_boost", _gbm_forecast(hist, len(test)))
        for name, pr in fold.items():
            preds.setdefault(name, []).append(pr)
    for name in models:
        if name not in preds:
            continue
        y, p = np.concatenate(truth), np.concatenate(preds[name])
        results[name] = {"wape": wape(y, p), "mae": mae(y, p), "bias": float((p - y).sum() / max(y.sum(), 1e-9)),
                         "_residuals": (y - p)}
    return results


def forecast(series: pd.Series, horizon: int = 14, history_days: int = 60) -> dict:
    """series: daily values indexed by date (missing days must already be zero-filled)."""
    series = series.astype(float)
    n = len(series)
    idx = pd.date_range(series.index[-1] + pd.Timedelta(days=1), periods=horizon, freq="D") if n else []
    hist_out = [{"date": d.strftime("%Y-%m-%d"), "value": float(v)} for d, v in series.iloc[-history_days:].items()]
    if n < MIN_DAYS_ANY:
        level = float(series.mean()) if n else 0.0
        return {"model": "mean", "reliable": False, "note": "not_enough_history", "history": hist_out,
                "forecast": [{"date": d.strftime("%Y-%m-%d"), "value": level, "lower": 0.0, "upper": level * 2}
                             for d in idx], "metrics": {}, "total": level * horizon}

    bt_h = min(horizon, 14)
    results = backtest(series, horizon=bt_h)
    if not results:  # short history: shrink the back-test window until at least one fold fits
        results = backtest(series, horizon=min(bt_h, 7), folds=max(1, (n - MIN_DAYS_ANY) // 7),
                           models=["seasonal_naive", "dow_average"])
    if not results:
        level = float(series.iloc[-28:].mean())
        return {"model": "mean", "reliable": False, "note": "not_enough_history", "history": hist_out,
                "forecast": [{"date": d.strftime("%Y-%m-%d"), "value": level, "lower": 0.0, "upper": level * 2}
                             for d in idx], "metrics": {}, "total": level * horizon, "accuracy": None,
                "improvement_vs_naive": 0.0}
    best = min(results, key=lambda m: (np.nan_to_num(results[m]["wape"], nan=9e9)))
    pred = MODELS[best](series, horizon)
    resid = results[best]["_residuals"]
    lo_q, hi_q = np.quantile(resid, [0.1, 0.9]) if len(resid) >= 10 else (-pred.std(), pred.std())
    fc = [{"date": d.strftime("%Y-%m-%d"), "value": float(v),
           "lower": float(max(v + lo_q * np.sqrt(1 + i / 14), 0)), "upper": float(v + hi_q * np.sqrt(1 + i / 14))}
          for i, (d, v) in enumerate(zip(idx, pred))]
    metrics = {m: {k: v for k, v in r.items() if not k.startswith("_")} for m, r in results.items()}
    naive = metrics.get("seasonal_naive", {}).get("wape")
    improvement = (naive - metrics[best]["wape"]) / naive if naive and best != "seasonal_naive" else 0.0
    return {"model": best, "reliable": metrics[best]["wape"] < 0.35, "history": hist_out, "forecast": fc,
            "metrics": metrics, "improvement_vs_naive": improvement, "total": float(pred.sum()),
            "accuracy": max(0.0, 1 - metrics[best]["wape"])}


def daily(data_orders: pd.DataFrame, value: str, end: pd.Timestamp, days: int = 400) -> pd.Series:
    """Zero-filled daily series of `value` ('orders' counts rows; otherwise sums a column)."""
    start = end.normalize() - pd.Timedelta(days=days - 1)
    o = data_orders[(data_orders["day"] >= start) & (data_orders["day"] <= end.normalize())]
    s = o.groupby("day").size() if value == "orders" else o.groupby("day")[value].sum()
    first = o["day"].min() if len(o) else end.normalize()
    idx = pd.date_range(max(first, start), end.normalize(), freq="D")
    return s.reindex(idx, fill_value=0).astype(float)


def store_forecast(data, horizon: int = 14, metric: str = "orders") -> dict:
    key = ("forecast", horizon, metric)
    if key in data.cache:
        return data.cache[key]
    o = data.orders
    # today is incomplete: forecast from yesterday so a partial day does not drag the model down
    end = data.now.normalize() - pd.Timedelta(days=1)
    col = {"orders": "orders", "sales": "total"}[metric]
    series = daily(o, col, end)
    res = forecast(series, horizon + 1)
    res["forecast"] = res["forecast"][1:] if len(res["forecast"]) > horizon else res["forecast"]
    res["total"] = float(sum(f["value"] for f in res["forecast"]))
    final = o[o["is_final"] & (o["created_at"] >= data.now - pd.Timedelta(days=60))]
    rate = float(final["delivered"].mean()) if len(final) else 0.7
    res["expected_delivery_rate"] = rate
    if metric == "orders":
        aov = float(o[o["created_at"] >= data.now - pd.Timedelta(days=30)]["total"].mean() or 0)
        res["expected_sales"] = res["total"] * aov
        res["expected_delivered_orders"] = res["total"] * rate
    data.cache[key] = res
    return res


def product_forecasts(data, horizon: int = 14, lead_time_days: int = 7) -> list[dict]:
    """Per-product unit forecasts with restock advice (days of cover, reorder quantity)."""
    key = ("product_forecasts", horizon, lead_time_days)
    if key in data.cache:
        return data.cache[key]
    it = data.items
    out = []
    if it.empty:
        return out
    end = data.now.normalize() - pd.Timedelta(days=1)
    start = end - pd.Timedelta(days=180)
    recent = it[(it["day"] >= start) & (it["day"] <= end)]
    for pid, g in recent.groupby("product_id"):
        p = data.products.set_index("id").loc[pid]
        s = g.groupby("day")["qty"].sum()
        idx = pd.date_range(max(g["day"].min(), start), end, freq="D")
        s = s.reindex(idx, fill_value=0).astype(float)
        if len(s) >= 42:
            res = backtest(s, horizon=7, folds=3, models=["seasonal_naive", "dow_average"])
            best = min(res, key=lambda m: np.nan_to_num(res[m]["wape"], nan=9e9)) if res else "dow_average"
            pred = MODELS[best](s, horizon)
            err = res.get(best, {}).get("wape", float("nan"))
        else:
            best, pred, err = "mean", np.full(horizon, s.mean()), float("nan")
        last7 = float(s.iloc[-7:].sum())
        prev7 = float(s.iloc[-14:-7].sum()) if len(s) >= 14 else 0.0
        daily_rate = float(pred.mean())
        stock = None if pd.isna(p["stock"]) else int(p["stock"])
        cover = (stock / daily_rate) if stock is not None and daily_rate > 0 else None
        need = daily_rate * (lead_time_days + horizon)
        reorder = max(0, int(np.ceil(need - (stock or 0)))) if stock is not None else None
        status = "unknown"
        if stock is not None:
            status = "out" if stock <= 0 else ("critical" if cover is not None and cover < lead_time_days
                                               else ("low" if cover is not None and cover < lead_time_days + 7 else "ok"))
        out.append({
            "product_id": int(pid), "sku": p["sku"], "name": p["name"], "category": p["category"],
            "forecast_units": float(pred.sum()), "daily_rate": daily_rate, "model": best,
            "wape": None if np.isnan(err) else err, "last7": last7, "prev7": prev7,
            "momentum": (last7 - prev7) / prev7 if prev7 > 0 else None,
            "stock": stock, "days_of_cover": cover, "reorder_qty": reorder, "stock_status": status,
            "daily": [float(v) for v in pred],
        })
    out.sort(key=lambda r: r["forecast_units"], reverse=True)
    data.cache[key] = out
    return out
