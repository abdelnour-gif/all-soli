"""Descriptive analytics: KPIs, real net profit, wilayas, products, ads, timing and cohorts.

Profit model for cash-on-delivery commerce (per order):
  delivered  ->  products + shipping fee paid by customer - courier cost - cost of goods
  returned   ->  -(courier cost + return fee)          (goods come back to stock)
  cancelled  ->  0                                      (cancelled before shipping)
  in progress->  not counted until final
Ad spend is subtracted at store / campaign level.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from ..reference import wilaya_name
from ..store_data import StoreData, safe_div


def order_profit(o: pd.DataFrame, return_fee: float) -> pd.Series:
    delivered = o["status"].eq("delivered")
    returned = o["status"].eq("returned")
    return pd.Series(np.where(delivered, o["total"] + o["shipping_fee"] - o["shipping_cost"] - o["cogs"],
                              np.where(returned, -(o["shipping_cost"] + return_fee), 0.0)), index=o.index)


def window(data: StoreData, days: int, offset: int = 0) -> pd.DataFrame:
    end = data.now.normalize() + pd.Timedelta(days=1) - pd.Timedelta(days=offset)
    start = end - pd.Timedelta(days=days)
    o = data.orders
    return o[(o["created_at"] >= start) & (o["created_at"] < end)]


def spend_window(data: StoreData, days: int, offset: int = 0) -> pd.DataFrame:
    end = data.now.normalize() + pd.Timedelta(days=1) - pd.Timedelta(days=offset)
    start = end - pd.Timedelta(days=days)
    s = data.spend
    return s[(s["day"] >= start) & (s["day"] < end)]


def _summary(o: pd.DataFrame, spend: float, return_fee: float) -> dict:
    final = o[o["is_final"]]
    delivered = o[o["status"] == "delivered"]
    profit = float(order_profit(o, return_fee).sum()) - spend
    return {
        "orders": int(len(o)),
        "gross_sales": float(o["total"].sum()),
        "delivered_orders": int(len(delivered)),
        "returned_orders": int((o["status"] == "returned").sum()),
        "cancelled_orders": int((o["status"] == "cancelled").sum()),
        "in_progress": int((~o["is_final"]).sum()),
        "delivered_revenue": float(delivered["total"].sum()),
        "delivery_rate": safe_div(len(delivered), len(final)),
        "aov": safe_div(float(o["total"].sum()), len(o)),
        "ad_spend": spend,
        "net_profit": profit,
        "customers": int(o["phone"].nunique()),
        "cost_per_delivered": safe_div(spend, len(delivered)),
    }


def kpis(data: StoreData, days: int = 30) -> dict:
    fee = data.store["return_fee"]
    cur = _summary(window(data, days), float(spend_window(data, days)["spend"].sum()), fee)
    prev = _summary(window(data, days, days), float(spend_window(data, days, days)["spend"].sum()), fee)
    change = {}
    first = data.orders["created_at"].min() if not data.orders.empty else None
    prev_start = data.now.normalize() + pd.Timedelta(days=1) - pd.Timedelta(days=2 * days)
    comparable = first is not None and first <= prev_start + pd.Timedelta(days=max(1, days // 10))
    for k, v in (cur.items() if comparable else []):
        pv = prev.get(k)
        if isinstance(v, (int, float)) and pv:
            change[k] = (v - pv) / abs(pv) if k != "delivery_rate" else v - pv
    today = window(data, 1)
    return {"days": days, "current": cur, "previous": prev, "change": change,
            "today": _summary(today, float(spend_window(data, 1)["spend"].sum()), fee)}


def daily_series(data: StoreData, days: int = 90) -> list[dict]:
    o = window(data, days)
    idx = pd.date_range(data.now.normalize() - pd.Timedelta(days=days - 1), data.now.normalize(), freq="D")
    g = o.groupby("day")
    df = pd.DataFrame({
        "orders": g.size(), "sales": g["total"].sum(),
        "delivered": g["delivered"].sum(), "failed": g["failed"].sum(),
        "profit": order_profit(o, data.store["return_fee"]).groupby(o["day"]).sum(),
    }).reindex(idx, fill_value=0)
    sp = spend_window(data, days).groupby("day")["spend"].sum().reindex(idx, fill_value=0)
    df["ad_spend"] = sp
    df["profit"] = df["profit"] - df["ad_spend"]
    return [{"date": d.strftime("%Y-%m-%d"), **{k: float(v) for k, v in r.items()}} for d, r in df.iterrows()]


def status_breakdown(data: StoreData, days: int = 30) -> dict:
    o = window(data, days)
    return {k: int(v) for k, v in o["status"].value_counts().items()}


def wilaya_stats(data: StoreData, days: int = 90, lang: str = "ar") -> list[dict]:
    o = window(data, days).dropna(subset=["wilaya"])
    if o.empty:
        return []
    o = o.assign(profit=order_profit(o, data.store["return_fee"]))
    g = o.groupby("wilaya")
    final = o[o["is_final"]].groupby("wilaya")
    df = pd.DataFrame({
        "orders": g.size(), "sales": g["total"].sum(), "profit": g["profit"].sum(),
        "delivered": final["delivered"].sum(), "final": final.size(),
        "avg_days": o[o["status"] == "delivered"].groupby("wilaya")["delivery_days"].mean(),
    }).fillna(0)
    df["delivery_rate"] = df["delivered"] / df["final"].replace(0, np.nan)
    df["share"] = df["orders"] / df["orders"].sum()
    df = df.sort_values("orders", ascending=False)
    return [{"code": int(w), "name": wilaya_name(w, lang), "orders": int(r.orders), "sales": float(r.sales),
             "profit": float(r.profit), "share": float(r.share),
             "delivery_rate": None if pd.isna(r.delivery_rate) else float(r.delivery_rate),
             "avg_days": float(r.avg_days) if r.avg_days else None} for w, r in df.iterrows()]


def product_stats(data: StoreData, days: int = 30) -> list[dict]:
    it = data.items
    if it.empty:
        return []
    end = data.now.normalize() + pd.Timedelta(days=1)
    cur = it[(it["created_at"] >= end - pd.Timedelta(days=days)) & (it["created_at"] < end)]
    prev = it[(it["created_at"] >= end - pd.Timedelta(days=2 * days)) & (it["created_at"] < end - pd.Timedelta(days=days))]
    prev_units = prev.groupby("product_id")["qty"].sum()
    rows = []
    for pid, g in cur.groupby("product_id"):
        p = data.products.set_index("id").loc[pid]
        final = g[g["is_final"]]
        deliv = g[g["status"] == "delivered"]
        units = int(g["qty"].sum())
        pu = float(prev_units.get(pid, 0))
        rows.append({
            "product_id": int(pid), "sku": p["sku"], "name": p["name"], "category": p["category"],
            "units": units, "orders": int(g["order_id"].nunique()), "sales": float(g["line_revenue"].sum()),
            "delivered_revenue": float(deliv["line_revenue"].sum()),
            "gross_margin": float((deliv["line_revenue"] - deliv["line_cost"]).sum()),
            "margin_pct": safe_div(float((deliv["line_revenue"] - deliv["line_cost"]).sum()), float(deliv["line_revenue"].sum())),
            "delivery_rate": safe_div(float(final["delivered"].sum()), len(final), None),
            "trend": safe_div(units - pu, pu, None), "stock": None if pd.isna(p["stock"]) else int(p["stock"]),
            "price": float(p["price"]), "cost": float(p["cost"]),
        })
    return sorted(rows, key=lambda r: r["sales"], reverse=True)


def ad_stats(data: StoreData, days: int = 30) -> list[dict]:
    o = window(data, days)
    sp = spend_window(data, days)
    fee = data.store["return_fee"]
    rows = []
    names = sorted(set(sp["campaign"].dropna()) | set(o["campaign"][o["campaign"] != ""]))
    for name in names:
        co = o[o["campaign"] == name]
        cs = sp[sp["campaign"] == name]
        spend = float(cs["spend"].sum())
        final = co[co["is_final"]]
        delivered = co[co["status"] == "delivered"]
        profit = float(order_profit(co, fee).sum()) - spend
        clicks = int(cs["clicks"].sum())
        rows.append({
            "campaign": name, "platform": (cs["platform"].iloc[0] if len(cs) else "meta"),
            "spend": spend, "impressions": int(cs["impressions"].sum()), "clicks": clicks,
            "ctr": safe_div(clicks, float(cs["impressions"].sum())),
            "orders": int(len(co)), "delivered": int(len(delivered)),
            "delivery_rate": safe_div(len(delivered), len(final), None),
            "conversion_rate": safe_div(len(co), clicks, None),
            "cpa": safe_div(spend, len(co), None),
            "cost_per_delivered": safe_div(spend, len(delivered), None),
            "roas": safe_div(float(co["total"].sum()), spend, None),
            "real_roas": safe_div(float(delivered["total"].sum()), spend, None),
            "net_profit": profit,
        })
    for r in rows:
        r["verdict"] = _ad_verdict(r)
    return sorted(rows, key=lambda r: r["net_profit"], reverse=True)


def _ad_verdict(r: dict) -> str:
    if r["spend"] <= 0:
        return "organic"
    if r["net_profit"] > 0 and (r["delivery_rate"] or 0) >= 0.65:
        return "scale"
    if r["net_profit"] > 0:
        return "keep"
    if (r["delivery_rate"] or 0) < 0.55:
        return "fake_orders"
    return "stop"


def ad_funnel(data: StoreData, days: int = 30) -> dict:
    o = window(data, days)
    sp = spend_window(data, days)
    ad_orders = o[o["campaign"] != ""]
    return {"impressions": int(sp["impressions"].sum()), "clicks": int(sp["clicks"].sum()),
            "orders": int(len(ad_orders)), "shipped": int(ad_orders["status"].isin(["shipped", "delivered", "returned"]).sum()),
            "delivered": int((ad_orders["status"] == "delivered").sum())}


def profit_waterfall(data: StoreData, days: int = 30) -> dict:
    o = window(data, days)
    fee = data.store["return_fee"]
    d = o[o["status"] == "delivered"]
    r = o[o["status"] == "returned"]
    spend = float(spend_window(data, days)["spend"].sum())
    steps = [
        ("delivered_sales", float(d["total"].sum())),
        ("shipping_collected", float(d["shipping_fee"].sum())),
        ("cogs", -float(d["cogs"].sum())),
        ("shipping_delivered", -float(d["shipping_cost"].sum())),
        ("returns_cost", -float(r["shipping_cost"].sum() + fee * len(r))),
        ("ad_spend", -spend),
    ]
    net = sum(v for _, v in steps)
    lost_sales = float(o[o["failed"] == 1]["total"].sum())
    return {"steps": [{"key": k, "value": v} for k, v in steps], "net_profit": net,
            "margin": safe_div(net, steps[0][1]), "lost_sales_from_failed": lost_sales,
            "returns_cost": -steps[4][1]}


def timing(data: StoreData, days: int = 180) -> dict:
    """Orders and delivery success by weekday x hour -> best time to advertise."""
    o = window(data, days)
    if o.empty:
        return {"heatmap": [], "best_slots": [], "by_dow": []}
    final = o[o["is_final"]]
    n_weeks = max(days / 7, 1)
    heat = o.groupby(["dow", "hour"]).size() / n_weeks
    succ = final.groupby(["dow", "hour"])["delivered"].mean()
    cells = []
    for (dw, h), v in heat.items():
        cells.append({"dow": int(dw), "hour": int(h), "orders_per_week": float(v),
                      "delivery_rate": float(succ.get((dw, h), np.nan)) if (dw, h) in succ.index else None})
    # value of a slot = delivered orders it produces per week
    blocks = o.assign(block=(o["hour"] // 3) * 3)
    fb = blocks[blocks["is_final"]]
    agg = pd.DataFrame({"orders": blocks.groupby(["dow", "block"]).size() / n_weeks,
                        "rate": fb.groupby(["dow", "block"])["delivered"].mean()}).dropna()
    agg["delivered_per_week"] = agg["orders"] * agg["rate"]
    best = agg.sort_values("delivered_per_week", ascending=False).head(5)
    by_dow = o.groupby("dow").size() / n_weeks
    rate_dow = final.groupby("dow")["delivered"].mean()
    return {
        "heatmap": cells,
        "best_slots": [{"dow": int(d), "start_hour": int(b), "end_hour": int(b) + 3,
                        "orders_per_week": float(r.orders), "delivery_rate": float(r.rate)} for (d, b), r in best.iterrows()],
        "by_dow": [{"dow": int(d), "orders_per_week": float(v), "delivery_rate": float(rate_dow.get(d, np.nan))}
                   for d, v in by_dow.items()],
    }


def cohorts(data: StoreData, months: int = 6) -> list[dict]:
    """Monthly retention: share of a month's first-time customers who ordered again in month +k."""
    o = data.orders.dropna(subset=["phone"])
    if o.empty:
        return []
    o = o.assign(month=o["created_at"].dt.to_period("M"))
    first = o.groupby("phone")["month"].min().rename("cohort")
    o = o.join(first, on="phone")
    o["k"] = (o["month"] - o["cohort"]).apply(lambda x: x.n)
    last = data.now.to_period("M")
    out = []
    for cohort in sorted(o["cohort"].unique())[-months:]:
        members = o[o["cohort"] == cohort]
        size = members["phone"].nunique()
        row = {"cohort": str(cohort), "size": int(size), "retention": []}
        for k in range(months):
            if cohort + k > last:
                row["retention"].append(None)
            else:
                row["retention"].append(safe_div(members[members["k"] == k]["phone"].nunique(), size) if k else 1.0)
        out.append(row)
    return out


def source_mix(data: StoreData, days: int = 30) -> list[dict]:
    o = window(data, days)
    g = o.groupby("source")
    fin = o[o["is_final"]].groupby("source")["delivered"].mean()
    return [{"source": s, "orders": int(n), "share": safe_div(n, len(o)), "delivery_rate": float(fin.get(s, np.nan))}
            for s, n in g.size().sort_values(ascending=False).items()]
