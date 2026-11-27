"""Product recommendations from association rules (market-basket + same-customer history).

For product pairs (A -> B): support, confidence P(B | A) and lift = confidence / P(B).
Baskets are orders; customers who ordered several times also form a basket, which gives
signal even when most orders contain a single product.
"""
from __future__ import annotations

from collections import Counter
from itertools import combinations

import pandas as pd

from ..store_data import StoreData


def rules(data: StoreData, min_count: int = 5, top: int = 30) -> list[dict]:
    key = ("rules", min_count, top)
    if key in data.cache:
        return data.cache[key]
    it = data.items
    if it.empty:
        return []
    order_baskets = it.groupby("order_id")["sku"].apply(lambda s: frozenset(s))
    cust = it.dropna(subset=["customer_id"]).groupby("customer_id")["sku"].apply(lambda s: frozenset(s))
    baskets = list(order_baskets[order_baskets.map(len) > 1]) + list(cust[cust.map(len) > 1])
    n_all = len(order_baskets) + len(cust)
    single = Counter()
    for b in list(order_baskets) + list(cust):
        single.update(b)
    pairs = Counter()
    for b in baskets:
        pairs.update(combinations(sorted(b), 2))
    names = data.products.set_index("sku")["name"].to_dict()
    out = []
    for (a, b), c in pairs.items():
        if c < min_count:
            continue
        for x, y in ((a, b), (b, a)):
            conf = c / single[x]
            lift = conf / (single[y] / n_all)
            if lift > 1.2:
                out.append({"if": x, "if_name": names.get(x, x), "then": y, "then_name": names.get(y, y),
                            "count": int(c), "support": c / n_all, "confidence": conf, "lift": lift})
    out.sort(key=lambda r: (r["lift"] * min(r["count"], 50)), reverse=True)
    data.cache[key] = out[:top]
    return out[:top]


def for_customer(data: StoreData, phone: str, k: int = 3) -> list[dict]:
    it = data.items
    o = data.orders
    cids = o[o["phone"] == phone]["customer_id"].dropna().unique()
    bought = set(it[it["customer_id"].isin(cids)]["sku"])
    scores: dict[str, float] = {}
    for r in rules(data, min_count=3, top=200):
        if r["if"] in bought and r["then"] not in bought:
            scores[r["then"]] = max(scores.get(r["then"], 0), r["lift"] * r["confidence"])
    if not scores:  # fall back to best sellers
        best = it.groupby("sku")["qty"].sum().sort_values(ascending=False)
        scores = {s: float(v) for s, v in best.items() if s not in bought}
    names = data.products.set_index("sku")["name"].to_dict()
    return [{"sku": s, "name": names.get(s, s), "score": float(v)}
            for s, v in sorted(scores.items(), key=lambda kv: -kv[1])[:k]]


def bundles(data: StoreData, k: int = 5) -> list[dict]:
    """Bundle ideas: strong pairs with a suggested bundle price (5% off the sum)."""
    prices = data.products.set_index("sku")["price"].to_dict()
    seen, out = set(), []
    for r in rules(data):
        pair = tuple(sorted((r["if"], r["then"])))
        if pair in seen:
            continue
        seen.add(pair)
        total = prices.get(pair[0], 0) + prices.get(pair[1], 0)
        out.append({**r, "bundle_price": round(total * 0.95 / 50) * 50, "full_price": total})
        if len(out) >= k:
            break
    return out


def frame(rows: list[dict]) -> pd.DataFrame:  # small helper for tests / notebooks
    return pd.DataFrame(rows)
