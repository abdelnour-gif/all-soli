"""Delivery Intelligence: which courier works best where, with evidence.

Success rates per (courier, wilaya) are noisy when a pair has few orders, so they are shrunk
toward the courier's rate in that region (Beta-Binomial / empirical Bayes). Each recommendation
states the evidence: rates, sample sizes, delivery time, cost and the expected profit per order.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from ..reference import wilaya_name
from ..store_data import StoreData, safe_div

PRIOR_STRENGTH = 25.0


def courier_table(data: StoreData, days: int = 180) -> list[dict]:
    o = data.closed
    o = o[o["created_at"] >= data.now - pd.Timedelta(days=days)]
    fee = data.store["return_fee"]
    rows = []
    for c, g in o.groupby("courier"):
        d = g[g["status"] == "delivered"]
        rows.append({"courier": c, "orders": int(len(g)), "delivery_rate": float(g["delivered"].mean()),
                     "returned": int((g["status"] == "returned").sum()),
                     "avg_days": float(d["delivery_days"].mean()) if len(d) else None,
                     "p90_days": float(d["delivery_days"].quantile(0.9)) if len(d) else None,
                     "avg_cost": float(g["shipping_cost"].mean()),
                     "returns_cost": float(((g["status"] == "returned") * (g["shipping_cost"] + fee)).sum())})
    return sorted(rows, key=lambda r: r["delivery_rate"], reverse=True)


def _smoothed(data: StoreData, days: int) -> pd.DataFrame:
    o = data.closed
    o = o[(o["created_at"] >= data.now - pd.Timedelta(days=days)) & o["wilaya"].notna()]
    if o.empty:
        return pd.DataFrame()
    region_rate = o.groupby(["courier", "region"])["delivered"].agg(["sum", "count"])
    courier_rate = o.groupby("courier")["delivered"].mean()
    pair = o.groupby(["courier", "wilaya"]).agg(delivered=("delivered", "sum"), n=("delivered", "size"),
                                                days=("delivery_days", "mean"), cost=("shipping_cost", "median"),
                                                region=("region", "first")).reset_index()

    def prior(r):
        key = (r["courier"], r["region"])
        if key in region_rate.index and region_rate.loc[key, "count"] >= 30:
            return region_rate.loc[key, "sum"] / region_rate.loc[key, "count"]
        return courier_rate.get(r["courier"], 0.7)

    pair["prior"] = pair.apply(prior, axis=1)
    pair["rate"] = (pair["delivered"] + PRIOR_STRENGTH * pair["prior"]) / (pair["n"] + PRIOR_STRENGTH)
    pair["raw_rate"] = pair["delivered"] / pair["n"]
    # uncertainty: posterior std of the beta distribution
    a = pair["delivered"] + PRIOR_STRENGTH * pair["prior"]
    b = pair["n"] - pair["delivered"] + PRIOR_STRENGTH * (1 - pair["prior"])
    pair["std"] = np.sqrt(a * b / ((a + b) ** 2 * (a + b + 1)))
    return pair


def matrix(data: StoreData, days: int = 365, lang: str = "ar", top_wilayas: int = 25) -> dict:
    pair = _smoothed(data, days)
    if pair.empty:
        return {"couriers": [], "rows": []}
    couriers = sorted(pair["courier"].unique())
    vol = pair.groupby("wilaya")["n"].sum().sort_values(ascending=False)
    rows = []
    for w in vol.index[:top_wilayas]:
        cells = {}
        for _, r in pair[pair["wilaya"] == w].iterrows():
            cells[r["courier"]] = {"rate": float(r["rate"]), "raw": float(r["raw_rate"]), "n": int(r["n"]),
                                   "days": None if pd.isna(r["days"]) else float(r["days"])}
        rows.append({"wilaya": int(w), "name": wilaya_name(w, lang), "orders": int(vol[w]), "cells": cells})
    return {"couriers": couriers, "rows": rows}


def recommendations(data: StoreData, days: int = 365, lang: str = "ar", min_orders: int = 25) -> list[dict]:
    """Per wilaya: the courier with the best expected profit per order vs the one mostly used today."""
    key = ("delivery_reco", days, lang, min_orders)
    if key in data.cache:
        return data.cache[key]
    pair = _smoothed(data, days)
    if pair.empty:
        return []
    o = data.closed
    o = o[o["created_at"] >= data.now - pd.Timedelta(days=days)]
    fee = data.store["return_fee"]
    margin = float((o["total"] + o["shipping_fee"] - o["cogs"]).median()) if len(o) else 3000.0
    usage = o.groupby(["wilaya", "courier"]).size()
    out = []
    for w, g in pair.groupby("wilaya"):
        if g["n"].sum() < min_orders:
            continue
        g = g.assign(exp_profit=g["rate"] * (margin - g["cost"]) - (1 - g["rate"]) * (g["cost"] + fee))
        best = g.sort_values("exp_profit", ascending=False).iloc[0]
        used = usage.loc[w].sort_values(ascending=False) if w in usage.index.get_level_values(0) else pd.Series(dtype=float)
        current = used.index[0] if len(used) else best["courier"]
        cur = g[g["courier"] == current].iloc[0]
        gain = float(best["exp_profit"] - cur["exp_profit"])
        # require the difference to exceed the combined uncertainty to avoid recommending noise
        significant = (best["rate"] - cur["rate"]) > 1.0 * np.sqrt(best["std"] ** 2 + cur["std"] ** 2)
        monthly_orders = float(g["n"].sum()) / (days / 30)
        out.append({
            "wilaya": int(w), "name": wilaya_name(w, lang), "orders": int(g["n"].sum()),
            "current": {"courier": current, "rate": float(cur["rate"]), "n": int(cur["n"]),
                        "days": None if pd.isna(cur["days"]) else float(cur["days"]), "cost": float(cur["cost"])},
            "best": {"courier": best["courier"], "rate": float(best["rate"]), "n": int(best["n"]),
                     "days": None if pd.isna(best["days"]) else float(best["days"]), "cost": float(best["cost"])},
            "gain_per_order": gain, "monthly_gain": gain * monthly_orders,
            "switch": bool(best["courier"] != current and significant and gain > 0),
            "confidence": "high" if min(best["n"], cur["n"]) >= 60 else ("medium" if min(best["n"], cur["n"]) >= 20 else "low"),
        })
    out.sort(key=lambda r: (not r["switch"], -r["monthly_gain"]))
    data.cache[key] = out
    return out


def return_hotspots(data: StoreData, recent_days: int = 21, lang: str = "ar") -> list[dict]:
    """Wilaya x product pairs whose recent failure rate is significantly above their history."""
    o = data.closed
    cutoff = data.now - pd.Timedelta(days=recent_days)
    out = []
    base_all = float(o["failed"].mean()) if len(o) else 0.3
    for (w, sku), g in o.dropna(subset=["wilaya"]).groupby(["wilaya", "main_sku"]):
        rec = g[g["created_at"] >= cutoff]
        if len(rec) < 6:
            continue
        hist = g[g["created_at"] < cutoff]
        base = (hist["failed"].sum() + 10 * base_all) / (len(hist) + 10)
        rate = rec["failed"].mean()
        z = (rate - base) / np.sqrt(base * (1 - base) / len(rec)) if 0 < base < 1 else 0
        if z > 2.0 and rate > 0.35:
            out.append({"wilaya": int(w), "name": wilaya_name(w, lang), "sku": sku, "recent_rate": float(rate),
                        "baseline": float(base), "orders": int(len(rec)), "z": float(z)})
    # also flag structurally bad pairs (all-time)
    for (w, sku), g in o.dropna(subset=["wilaya"]).groupby(["wilaya", "main_sku"]):
        if len(g) < 25:
            continue
        rate = g["failed"].mean()
        z = (rate - base_all) / np.sqrt(base_all * (1 - base_all) / len(g)) if 0 < base_all < 1 else 0
        if z > 3.0 and not any(x["wilaya"] == int(w) and x["sku"] == sku for x in out):
            out.append({"wilaya": int(w), "name": wilaya_name(w, lang), "sku": sku, "recent_rate": float(rate),
                        "baseline": base_all, "orders": int(len(g)), "z": float(z), "structural": True})
    return sorted(out, key=lambda r: -r["z"])[:15]


def summary(data: StoreData, lang: str = "ar") -> dict:
    recos = recommendations(data, lang=lang)
    switches = [r for r in recos if r["switch"]]
    return {"couriers": courier_table(data), "recommendations": recos[:30],
            "potential_monthly_gain": float(sum(r["monthly_gain"] for r in switches)),
            "switch_count": len(switches), "hotspots": return_hotspots(data, lang=lang),
            "overall_rate": safe_div(float(data.closed["delivered"].sum()), len(data.closed))}
