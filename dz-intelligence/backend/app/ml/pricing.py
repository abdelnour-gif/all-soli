"""Profit Intelligence: price elasticity and profit-maximising price per product.

Elasticity is estimated by regressing log(daily units) on log(price) with weekday, trend and
Ramadan controls (OLS, numpy). It is only reported when the product's price actually varied
(promotions); otherwise we say there is not enough evidence instead of inventing a number.

The recommended price maximises expected profit per day, taking the courier economics into
account: only delivered orders pay, failed ones cost shipping + return fee.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from .calendar import calendar_features
from ..store_data import StoreData


def elasticity(units: pd.Series, price: pd.Series) -> dict | None:
    df = pd.DataFrame({"u": units, "p": price}).dropna()
    df = df[df["p"] > 0]
    if len(df) < 60:
        return None
    cv = df["p"].std() / df["p"].mean()
    if cv < 0.02 or df["p"].nunique() < 3:
        return {"status": "no_price_variation"}
    cal = calendar_features(pd.DatetimeIndex(df.index))
    X = np.column_stack([
        np.ones(len(df)), np.log(df["p"]), np.arange(len(df)) / len(df), cal["ramadan"].to_numpy(),
        *[(cal["dow"] == k).astype(float).to_numpy() for k in range(1, 7)],
    ])
    y = np.log1p(df["u"].to_numpy())
    beta, *_ = np.linalg.lstsq(X, y, rcond=None)
    resid = y - X @ beta
    dof = max(len(y) - X.shape[1], 1)
    sigma2 = resid @ resid / dof
    try:
        cov = sigma2 * np.linalg.inv(X.T @ X)
        se = float(np.sqrt(cov[1, 1]))
    except np.linalg.LinAlgError:
        se = float("nan")
    # log1p shrinks the elasticity for low-volume products; rescale by mean units / (mean units + 1)
    mu = df["u"].mean()
    e = float(beta[1]) * (mu + 1) / mu if mu > 0 else float(beta[1])
    return {"status": "ok", "elasticity": e, "se": se * (mu + 1) / mu if mu > 0 else se, "n_days": int(len(df)),
            "price_cv": float(cv)}


def recommend_prices(data: StoreData, days: int = 365) -> list[dict]:
    key = ("pricing", days)
    if key in data.cache:
        return data.cache[key]
    it = data.items
    if it.empty:
        return []
    end = data.now.normalize() - pd.Timedelta(days=1)
    start = end - pd.Timedelta(days=days)
    it = it[(it["day"] >= start) & (it["day"] <= end)]
    fee = data.store["return_fee"]
    closed = data.closed
    ship_cost = float(closed["shipping_cost"].median()) if len(closed) else 500
    ship_fee = float(closed["shipping_fee"].median()) if len(closed) else 600
    out = []
    for pid, g in it.groupby("product_id"):
        p = data.products.set_index("id").loc[pid]
        idx = pd.date_range(max(g["day"].min(), start), end, freq="D")
        units = g.groupby("day")["qty"].sum().reindex(idx, fill_value=0)
        price = (g.groupby("day")["line_revenue"].sum() / g.groupby("day")["qty"].sum()).reindex(idx)
        price = price.ffill().bfill()
        est = elasticity(units, price)
        fin = g[g["is_final"]]
        s = float(fin["delivered"].mean()) if len(fin) else 0.7
        cur_price = float(p["price"])
        cost = float(p["cost"]) or float(g["unit_cost"].median())
        q0 = float(units.iloc[-60:].mean())
        row = {"product_id": int(pid), "sku": p["sku"], "name": p["name"], "price": cur_price, "cost": cost,
               "delivery_rate": s, "daily_units": q0, "status": (est or {}).get("status", "not_enough_data")}

        def profit(px, e):
            q = q0 * (px / cur_price) ** e
            per_order = s * (px + ship_fee - ship_cost - cost) - (1 - s) * (ship_cost + fee)
            return q * per_order

        if est and est.get("status") == "ok":
            e = est["elasticity"]
            row.update({"elasticity": e, "se": est["se"], "n_days": est["n_days"]})
            significant = est["se"] == est["se"] and abs(e) > 2 * est["se"]
            if e < -0.2 and significant:
                # stay inside the price range the store has actually tested (+5%): no blind extrapolation
                lo = max(cur_price * 0.85, float(price.min()))
                hi = min(cur_price * 1.15, float(price.max()) * 1.05)
                grid = np.linspace(min(lo, cur_price), max(hi, cur_price), 31)
                profits = [profit(x, e) for x in grid]
                best = float(grid[int(np.argmax(profits))])
                best = round(best / 50) * 50
                base = profit(cur_price, e)
                row.update({"recommended_price": best, "profit_now": base * 30, "profit_new": profit(best, e) * 30,
                            "monthly_gain": (profit(best, e) - base) * 30,
                            "units_change": (best / cur_price) ** e - 1,
                            "confidence": "high" if abs(e) > 3 * est["se"] else "medium"})
                row["status"] = "ok"
            else:
                row["status"] = "not_significant"
        unit_margin = s * (cur_price + ship_fee - ship_cost - cost) - (1 - s) * (ship_cost + fee)
        row["real_margin_per_order"] = unit_margin
        row["break_even_delivery_rate"] = (ship_cost + fee) / (cur_price + ship_fee - cost + fee) if cur_price + ship_fee - cost + fee > 0 else None
        out.append(row)
    out.sort(key=lambda r: r.get("monthly_gain", 0), reverse=True)
    data.cache[key] = out
    return out
