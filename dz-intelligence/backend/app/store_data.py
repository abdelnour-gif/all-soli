"""Loads one store's data into pandas frames, cached until the store's data changes."""
from __future__ import annotations

import threading
from dataclasses import dataclass, field
from datetime import datetime

import numpy as np
import pandas as pd
from sqlalchemy import func, select

from . import db
from .reference import FINAL_FAIL, FINAL_OK, phone_operator, WILAYA_BY_CODE


@dataclass
class StoreData:
    store: dict
    orders: pd.DataFrame          # one row per order, enriched
    items: pd.DataFrame           # one row per order line, enriched with order fields
    products: pd.DataFrame
    spend: pd.DataFrame
    campaigns: pd.DataFrame
    reviews: pd.DataFrame
    now: pd.Timestamp
    cache: dict = field(default_factory=dict)  # per-version memo for heavy computations

    @property
    def closed(self) -> pd.DataFrame:
        """Orders with a final outcome (delivered / returned / cancelled)."""
        return self.orders[self.orders["is_final"]]


_cache: dict[int, tuple[tuple, StoreData]] = {}
_lock = threading.Lock()


def _version(store_id: int) -> tuple:
    with db.tx() as c:
        o = c.execute(select(func.count(), func.max(db.orders.c.id)).where(db.orders.c.store_id == store_id)).one()
        i = c.execute(select(func.max(db.imports.c.id)).where(db.imports.c.store_id == store_id)).scalar()
        s = c.execute(select(db.stores).where(db.stores.c.id == store_id)).mappings().one()
    return (o[0], o[1], i, s["plan"], s["return_fee"])


def invalidate(store_id: int) -> None:
    with _lock:
        _cache.pop(store_id, None)


def load(store_id: int, now: datetime | None = None) -> StoreData:
    ver = _version(store_id)
    with _lock:
        hit = _cache.get(store_id)
        if hit and hit[0] == ver and now is None:
            return hit[1]
    data = _load(store_id, now)
    if now is None:
        with _lock:
            _cache[store_id] = (ver, data)
    return data


def _load(store_id: int, now: datetime | None) -> StoreData:
    eng = db.engine()
    with eng.connect() as c:
        store = dict(c.execute(select(db.stores).where(db.stores.c.id == store_id)).mappings().one())
        orders = pd.read_sql(select(db.orders).where(db.orders.c.store_id == store_id), c)
        items = pd.read_sql(
            select(db.order_items).join(db.orders, db.orders.c.id == db.order_items.c.order_id)
            .where(db.orders.c.store_id == store_id), c)
        products = pd.read_sql(select(db.products).where(db.products.c.store_id == store_id), c)
        customers = pd.read_sql(select(db.customers.c.id, db.customers.c.phone, db.customers.c.name)
                                .where(db.customers.c.store_id == store_id), c)
        campaigns = pd.read_sql(select(db.campaigns).where(db.campaigns.c.store_id == store_id), c)
        spend = pd.read_sql(select(db.ad_spend).where(db.ad_spend.c.store_id == store_id), c)
        reviews = pd.read_sql(select(db.reviews).where(db.reviews.c.store_id == store_id), c)

    for df, cols in ((orders, ["created_at", "delivered_at"]), (reviews, ["created_at"])):
        for col in cols:
            df[col] = pd.to_datetime(df[col])
    spend["day"] = pd.to_datetime(spend["day"])

    # id columns that are entirely NULL come back as object dtype: align types before joining
    for df, col in ((orders, "customer_id"), (orders, "campaign_id"), (customers, "id"), (campaigns, "id"),
                    (spend, "campaign_id")):
        df[col] = pd.to_numeric(df[col], errors="coerce").astype("float64")
    orders = orders.merge(customers.rename(columns={"id": "customer_id", "name": "customer_name"}),
                          on="customer_id", how="left")
    orders = orders.merge(campaigns[["id", "name"]].rename(columns={"id": "campaign_id", "name": "campaign"}),
                          on="campaign_id", how="left")
    orders["campaign"] = orders["campaign"].fillna("")
    orders["courier"] = orders["courier"].fillna("—")
    orders["source"] = orders["source"].fillna("unknown")
    orders["is_final"] = orders["status"].isin(FINAL_OK | FINAL_FAIL)
    orders["delivered"] = (orders["status"] == "delivered").astype(int)
    orders["failed"] = orders["status"].isin(FINAL_FAIL).astype(int)
    orders["day"] = orders["created_at"].dt.normalize()
    orders["hour"] = orders["created_at"].dt.hour
    orders["dow"] = orders["created_at"].dt.dayofweek
    orders["region"] = orders["wilaya"].map(lambda w: WILAYA_BY_CODE[int(w)][3] if pd.notna(w) and int(w) in WILAYA_BY_CODE else "unknown")
    orders["operator"] = orders["phone"].map(phone_operator)
    orders["delivery_days"] = (orders["delivered_at"] - orders["created_at"]).dt.total_seconds() / 86400

    if not items.empty:
        items["line_revenue"] = items["qty"] * items["unit_price"]
        cost_fallback = items["product_id"].map(products.set_index("id")["cost"])
        items["unit_cost"] = items["unit_cost"].where(items["unit_cost"] > 0, cost_fallback).fillna(0)
        items["line_cost"] = items["qty"] * items["unit_cost"]
        items = items.merge(products[["id", "sku", "name", "category"]].rename(columns={"id": "product_id"}),
                            on="product_id", how="left")
        cogs = items.groupby("order_id")["line_cost"].sum()
        n_items = items.groupby("order_id")["qty"].sum()
        orders["cogs"] = orders["id"].map(cogs).fillna(0)
        orders["n_items"] = orders["id"].map(n_items).fillna(1).astype(int)
        main = items.sort_values("line_revenue", ascending=False).drop_duplicates("order_id").set_index("order_id")
        orders["main_sku"] = orders["id"].map(main["sku"]).fillna("")
        orders["main_category"] = orders["id"].map(main["category"]).fillna("")
        items = items.merge(orders[["id", "created_at", "day", "status", "is_final", "delivered", "failed", "wilaya",
                                    "courier", "customer_id"]].rename(columns={"id": "order_id"}), on="order_id")
    else:
        orders["cogs"] = 0.0
        orders["n_items"] = 1
        orders["main_sku"] = ""
        orders["main_category"] = ""

    orders = orders.sort_values("created_at").reset_index(drop=True)
    _customer_history(orders)

    spend = spend.merge(campaigns[["id", "name", "platform"]].rename(columns={"id": "campaign_id", "name": "campaign"}),
                        on="campaign_id", how="left")
    ref_now = pd.Timestamp(now) if now else (orders["created_at"].max() if not orders.empty else pd.Timestamp.utcnow().tz_localize(None))
    if now is None and not orders.empty:
        # the "present" is the latest of the real clock and the data, so old demo data still looks live
        ref_now = max(pd.Timestamp(datetime.utcnow()), ref_now) if (pd.Timestamp(datetime.utcnow()) - ref_now).days < 3 else ref_now
    return StoreData(store=store, orders=orders, items=items, products=products, spend=spend,
                     campaigns=campaigns, reviews=reviews, now=pd.Timestamp(ref_now))


OUTCOME_LAG_DAYS = 5  # failed orders carry no timestamp: assume the refusal is known ~5 days after ordering


def _customer_history(orders: pd.DataFrame) -> None:
    """Customer history *as it was known when each order was placed* (no look-ahead leakage).

    prev_orders counts earlier orders; prev_delivered / prev_failed count only earlier orders whose
    outcome was already known at that moment (delivered_at, or created_at + OUTCOME_LAG_DAYS for failures).
    """
    if orders.empty:
        orders["prev_orders"] = orders["prev_delivered"] = orders["prev_failed"] = 0
        return
    orders["prev_orders"] = orders.groupby("phone").cumcount()
    ev = orders[orders["is_final"] & orders["phone"].notna()][["phone", "created_at", "delivered_at", "delivered", "failed"]].copy()
    if ev.empty:
        orders["prev_delivered"] = orders["prev_failed"] = 0
    else:
        ev["known_at"] = ev["delivered_at"].where(ev["delivered"] == 1, ev["created_at"] + pd.Timedelta(days=OUTCOME_LAG_DAYS))
        ev["known_at"] = ev["known_at"].fillna(ev["created_at"] + pd.Timedelta(days=OUTCOME_LAG_DAYS))
        ev["known_at"] = ev["known_at"].astype("datetime64[ns]")
        ev = ev.sort_values("known_at")
        ev["cum_delivered"] = ev.groupby("phone")["delivered"].cumsum()
        ev["cum_failed"] = ev.groupby("phone")["failed"].cumsum()
        left = orders[["created_at", "phone"]].reset_index().dropna(subset=["phone"]).sort_values("created_at")
        left["created_at"] = left["created_at"].astype("datetime64[ns]")
        merged = pd.merge_asof(left, ev[["phone", "known_at", "cum_delivered", "cum_failed"]],
                               left_on="created_at", right_on="known_at", by="phone", allow_exact_matches=False)
        merged = merged.set_index("index")
        orders["prev_delivered"] = merged["cum_delivered"].reindex(orders.index).fillna(0).astype(int)
        orders["prev_failed"] = merged["cum_failed"].reindex(orders.index).fillna(0).astype(int)
    orders.loc[orders["phone"].isna(), ["prev_orders", "prev_delivered", "prev_failed"]] = 0


def safe_div(a, b, default=0.0):
    try:
        if b in (0, None) or (isinstance(b, float) and np.isnan(b)):
            return default
        return a / b
    except Exception:
        return default
