"""Customer Intelligence: RFM features + K-Means clustering with automatically named segments.

Besides classic Recency / Frequency / Monetary we add the customer's refusal rate, because in a
cash-on-delivery market a "big spender" who refuses half of their parcels is not a good customer.
K is chosen by silhouette score (3..6). Each cluster is then named from its centroid.
"""
from __future__ import annotations

import numpy as np
import pandas as pd
from sklearn.cluster import KMeans
from sklearn.metrics import silhouette_score
from sklearn.preprocessing import StandardScaler

from ..store_data import StoreData

SEGMENT_ACTIONS = {
    "champions": "vip_offer",
    "loyal": "cross_sell",
    "promising": "second_order_coupon",
    "new": "welcome_followup",
    "at_risk": "winback_campaign",
    "lost": "low_priority",
    "refusers": "require_confirmation",
}


def rfm_table(data: StoreData) -> pd.DataFrame:
    o = data.orders.dropna(subset=["phone"])
    if o.empty:
        return pd.DataFrame()
    now = data.now
    g = o.groupby("phone")
    deliv = o[o["status"] == "delivered"].groupby("phone")["total"].sum()
    t = pd.DataFrame({
        "name": g["customer_name"].last(), "wilaya": g["wilaya"].last(),
        "orders": g.size(), "first": g["created_at"].min(), "last": g["created_at"].max(),
        "delivered": g["delivered"].sum(), "failed": g["failed"].sum(),
    })
    t["monetary"] = deliv.reindex(t.index).fillna(0.0)
    t["recency"] = (now - t["last"]).dt.days.clip(lower=0)
    t["tenure"] = (now - t["first"]).dt.days.clip(lower=0)
    t["fail_rate"] = (t["failed"] + 0.25) / (t["delivered"] + t["failed"] + 1)
    return t


def _name_clusters(centers: pd.DataFrame, med: pd.Series) -> dict[int, str]:
    names = {}
    for k, c in centers.iterrows():
        if c["fail_rate"] > 0.5 and c["failed"] >= 0.8:
            names[k] = "refusers"
        elif c["orders"] >= max(2.5, med["orders"] * 2.5) and c["recency"] < 120:
            names[k] = "champions"
        elif c["orders"] >= 1.8 and c["recency"] < 120:
            names[k] = "loyal"
        elif c["orders"] >= 1.8:
            names[k] = "at_risk"
        elif c["recency"] <= 45:
            names[k] = "new"
        elif c["recency"] <= 150:
            names[k] = "promising"
        else:
            names[k] = "lost"
    return names


def rule_segments(t: pd.DataFrame) -> pd.Series:
    """Transparent RFM rules (order matters: first match wins)."""
    seg = pd.Series("lost", index=t.index)
    d, r = t["delivered"], t["recency"]
    seg[(d == 1) & (r <= 120)] = "promising"
    seg[(d >= 2) & (r > 120)] = "at_risk"
    seg[(d >= 2) & (r <= 120)] = "loyal"
    seg[(d >= 3) & (r <= 90) & (t["monetary"] >= t["monetary"].quantile(0.75))] = "champions"
    seg[(t["tenure"] <= 30) & (d <= 1) & (t["failed"] == 0)] = "new"
    seg[(t["failed"] >= 1) & (d == 0)] = "refusers"
    return seg


def segment(data: StoreData, max_k: int = 6, seed: int = 0) -> dict:
    if "segments" in data.cache:
        return data.cache["segments"]
    t = rfm_table(data)
    if len(t) < 30:
        return {"available": False, "segments": [], "customers": []}
    feats = pd.DataFrame({
        "recency": np.log1p(t["recency"]), "orders": np.log1p(t["orders"]),
        "monetary": np.log1p(t["monetary"]), "fail_rate": t["fail_rate"],
    })
    X = StandardScaler().fit_transform(feats)
    rng = np.random.default_rng(seed)
    sample = rng.choice(len(X), size=min(len(X), 3000), replace=False)
    best = None
    scores = {}
    for k in range(3, max_k + 1):
        km = KMeans(n_clusters=k, n_init=5, random_state=seed).fit(X)
        s = silhouette_score(X[sample], km.labels_[sample]) if len(set(km.labels_[sample])) > 1 else -1
        scores[k] = float(s)
        if best is None or s > best[0]:
            best = (s, k, km)
    _, k, km = best
    t["cluster"] = km.labels_
    names = _name_clusters(t.groupby("cluster")[["recency", "orders", "monetary", "fail_rate", "failed"]].mean(),
                           t[["orders"]].median())
    clusters = []
    for cl, g in t.groupby("cluster"):
        clusters.append({"cluster": int(cl), "label": names[cl], "customers": int(len(g)),
                         "recency_median": float(g["recency"].median()), "orders_mean": float(g["orders"].mean()),
                         "monetary_mean": float(g["monetary"].mean()), "fail_rate": float(g["fail_rate"].mean())})
    t["segment"] = rule_segments(t)

    segs = []
    total_rev = t["monetary"].sum() or 1
    for name, g in t.groupby("segment"):
        segs.append({
            "segment": name, "customers": int(len(g)), "share": float(len(g) / len(t)),
            "revenue": float(g["monetary"].sum()), "revenue_share": float(g["monetary"].sum() / total_rev),
            "avg_orders": float(g["orders"].mean()), "avg_recency": float(g["recency"].mean()),
            "avg_value": float(g["monetary"].mean()), "fail_rate": float(g["failed"].sum() / max((g["failed"] + g["delivered"]).sum(), 1)),
            "action": SEGMENT_ACTIONS.get(name, "monitor"),
        })
    segs.sort(key=lambda s: s["revenue"], reverse=True)
    top = t.sort_values("monetary", ascending=False).head(50)
    customers = [{"phone": ph, "name": r["name"] or "", "wilaya": None if pd.isna(r["wilaya"]) else int(r["wilaya"]),
                  "orders": int(r["orders"]), "delivered": int(r["delivered"]), "failed": int(r["failed"]),
                  "monetary": float(r["monetary"]), "recency": int(r["recency"]), "segment": r["segment"]}
                 for ph, r in top.iterrows()]
    repeat = float((t["delivered"] >= 2).sum() / max((t["delivered"] >= 1).sum(), 1))
    res = {"available": True, "k": int(k), "silhouette": scores, "clusters": clusters, "segments": segs,
           "customers": customers,
           "total_customers": int(len(t)), "repeat_rate": repeat,
           "blacklist": [{"phone": ph, "name": r["name"] or "", "failed": int(r["failed"]), "delivered": int(r["delivered"])}
                         for ph, r in t[(t["failed"] >= 2) & (t["delivered"] == 0)].sort_values("failed", ascending=False).head(30).iterrows()]}
    data.cache["segments"] = res
    return res


def customer_profile(data: StoreData, phone: str) -> dict | None:
    t = rfm_table(data)
    if phone not in t.index:
        return None
    seg = segment(data)
    r = t.loc[phone]
    o = data.orders[data.orders["phone"] == phone].sort_values("created_at", ascending=False)
    label = None
    if seg.get("available"):
        label = next((c["segment"] for c in seg["customers"] if c["phone"] == phone), None)
    return {"phone": phone, "name": r["name"], "orders": int(r["orders"]), "delivered": int(r["delivered"]),
            "failed": int(r["failed"]), "monetary": float(r["monetary"]), "recency": int(r["recency"]),
            "segment": label, "history": [{"id": x["external_id"], "date": x["created_at"].isoformat(), "status": x["status"],
                                           "total": float(x["total"]), "product": x["main_sku"]} for _, x in o.head(20).iterrows()]}
