"""Account / store services and the demo account bootstrap."""
from __future__ import annotations

import logging
import re
import secrets
import threading
from datetime import datetime

from sqlalchemy import func, insert, select, update

from . import db, store_data
from .ingest import importer
from .security import hash_password

log = logging.getLogger(__name__)
DEMO_EMAIL = "demo@dz-intelligence.app"
DEMO_PASSWORD = "demo1234"
EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


class ServiceError(ValueError):
    def __init__(self, code: str, status: int = 400):
        super().__init__(code)
        self.code = code
        self.status = status


def create_user(email: str, name: str, password: str) -> int:
    email = (email or "").strip().lower()
    if not EMAIL_RE.match(email):
        raise ServiceError("invalid_email")
    if len(password or "") < 8:
        raise ServiceError("weak_password")
    name = (name or "").strip()[:120] or email.split("@")[0]
    with db.tx() as c:
        if c.execute(select(db.users.c.id).where(db.users.c.email == email)).first():
            raise ServiceError("email_taken", 409)
        return c.execute(insert(db.users).values(email=email, name=name, password_hash=hash_password(password),
                                                 created_at=datetime.utcnow())).inserted_primary_key[0]


def create_store(owner_id: int, name: str, plan: str = "professional", is_demo: bool = False) -> int:
    from .plans import PLANS
    with db.tx() as c:
        n = c.execute(select(func.count()).select_from(db.stores).where(db.stores.c.owner_id == owner_id)).scalar()
        current = c.execute(select(db.stores.c.plan).where(db.stores.c.owner_id == owner_id)).scalars().all()
        best = max(current, key=lambda p: list(PLANS).index(p)) if current else plan
        if n and n >= PLANS[best]["stores"]:
            raise ServiceError("store_limit", 403)
        return c.execute(insert(db.stores).values(
            owner_id=owner_id, name=(name or "").strip()[:120] or "My store", plan=best if current else plan,
            currency="DZD", return_fee=200.0, webhook_key=secrets.token_urlsafe(24), is_demo=is_demo,
            created_at=datetime.utcnow())).inserted_primary_key[0]


def user_stores(user_id: int) -> list[dict]:
    with db.tx() as c:
        rows = c.execute(select(db.stores).where(db.stores.c.owner_id == user_id).order_by(db.stores.c.id)).mappings().all()
    return [dict(r) for r in rows]


def get_store(user_id: int, store_id: int) -> dict:
    with db.tx() as c:
        row = c.execute(select(db.stores).where(db.stores.c.id == store_id,
                                                db.stores.c.owner_id == user_id)).mappings().first()
    if not row:
        raise ServiceError("store_not_found", 404)
    return dict(row)


def update_store(store_id: int, **vals) -> None:
    clean = {}
    if "name" in vals and vals["name"]:
        clean["name"] = str(vals["name"]).strip()[:120]
    if "return_fee" in vals and vals["return_fee"] is not None:
        fee = float(vals["return_fee"])
        if not 0 <= fee <= 5000:
            raise ServiceError("invalid_return_fee")
        clean["return_fee"] = fee
    if "plan" in vals and vals["plan"]:
        from .plans import PLANS
        if vals["plan"] not in PLANS:
            raise ServiceError("invalid_plan")
        clean["plan"] = vals["plan"]
    if clean:
        with db.tx() as c:
            c.execute(update(db.stores).where(db.stores.c.id == store_id).values(**clean))
        store_data.invalidate(store_id)


def set_plan_for_owner(owner_id: int, plan: str) -> None:
    from .plans import PLANS
    if plan not in PLANS:
        raise ServiceError("invalid_plan")
    with db.tx() as c:
        c.execute(update(db.stores).where(db.stores.c.owner_id == owner_id).values(plan=plan))


def load_demo_data(store_id: int, days: int = 365) -> dict:
    from .demo import generate
    orders, products, spend, reviews = generate(days=days)
    rep = {
        "products": importer.import_products(store_id, products.astype(str), "demo_products.csv"),
        "orders": importer.import_orders(store_id, orders.astype(str), "demo_orders.csv"),
        "ads": importer.import_ad_spend(store_id, spend.astype(str), "demo_ads.csv"),
        "reviews": importer.import_reviews(store_id, reviews.astype(str), "demo_reviews.csv"),
    }
    store_data.invalidate(store_id)
    return {k: {kk: v[kk] for kk in ("rows", "created", "updated")} for k, v in rep.items()}


def ensure_demo_account() -> None:
    """Create the public demo account once (idempotent)."""
    with db.tx() as c:
        uid = c.execute(select(db.users.c.id).where(db.users.c.email == DEMO_EMAIL)).scalar()
    if uid:
        return
    log.info("Creating demo account with one year of synthetic data…")
    uid = create_user(DEMO_EMAIL, "Demo", DEMO_PASSWORD)
    sid = create_store(uid, "متجر تجريبي — DZ Shop", plan="business", is_demo=True)
    load_demo_data(sid)
    warm_cache_async(sid)


def warm_cache_async(store_id: int) -> None:
    """Train the models / compute insights in the background so the first page view is fast."""
    def run():
        try:
            from .insights import generate
            from .plans import features
            data = store_data.load(store_id)
            for lang in ("ar", "fr"):
                generate(data, lang, features(data.store["plan"]))
        except Exception:
            log.exception("cache warm-up failed for store %s", store_id)
    threading.Thread(target=run, daemon=True).start()
