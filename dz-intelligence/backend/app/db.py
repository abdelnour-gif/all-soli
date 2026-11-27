"""Database schema (SQLAlchemy Core). Works on SQLite (default) and PostgreSQL via DATABASE_URL."""
from __future__ import annotations

from contextlib import contextmanager
from pathlib import Path

from sqlalchemy import (Boolean, Column, Date, DateTime, Float, ForeignKey, Index, Integer, MetaData,
                        String, Table, Text, UniqueConstraint, create_engine, event)
from sqlalchemy.engine import Engine

from .config import settings

metadata = MetaData()

users = Table(
    "users", metadata,
    Column("id", Integer, primary_key=True),
    Column("email", String(190), nullable=False, unique=True),
    Column("name", String(120), nullable=False),
    Column("password_hash", String(255), nullable=False),
    Column("created_at", DateTime, nullable=False),
)

sessions = Table(
    "sessions", metadata,
    Column("token_hash", String(64), primary_key=True),
    Column("user_id", Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
    Column("expires_at", DateTime, nullable=False),
)

stores = Table(
    "stores", metadata,
    Column("id", Integer, primary_key=True),
    Column("owner_id", Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True),
    Column("name", String(120), nullable=False),
    Column("plan", String(20), nullable=False, default="starter"),
    Column("currency", String(8), nullable=False, default="DZD"),
    Column("return_fee", Float, nullable=False, default=200.0),   # fee the courier charges on a failed delivery
    Column("webhook_key", String(64), nullable=True),
    Column("is_demo", Boolean, nullable=False, default=False),
    Column("created_at", DateTime, nullable=False),
)

products = Table(
    "products", metadata,
    Column("id", Integer, primary_key=True),
    Column("store_id", Integer, ForeignKey("stores.id", ondelete="CASCADE"), nullable=False),
    Column("sku", String(80), nullable=False),
    Column("name", String(200), nullable=False),
    Column("category", String(80), nullable=True),
    Column("price", Float, nullable=False, default=0),
    Column("cost", Float, nullable=False, default=0),
    Column("stock", Integer, nullable=True),
    UniqueConstraint("store_id", "sku", name="uq_product_sku"),
)

customers = Table(
    "customers", metadata,
    Column("id", Integer, primary_key=True),
    Column("store_id", Integer, ForeignKey("stores.id", ondelete="CASCADE"), nullable=False),
    Column("phone", String(20), nullable=False),
    Column("name", String(160), nullable=True),
    Column("wilaya", Integer, nullable=True),
    UniqueConstraint("store_id", "phone", name="uq_customer_phone"),
)

campaigns = Table(
    "campaigns", metadata,
    Column("id", Integer, primary_key=True),
    Column("store_id", Integer, ForeignKey("stores.id", ondelete="CASCADE"), nullable=False),
    Column("name", String(160), nullable=False),
    Column("platform", String(40), nullable=False, default="meta"),
    UniqueConstraint("store_id", "name", name="uq_campaign_name"),
)

orders = Table(
    "orders", metadata,
    Column("id", Integer, primary_key=True),
    Column("store_id", Integer, ForeignKey("stores.id", ondelete="CASCADE"), nullable=False),
    Column("external_id", String(80), nullable=False),
    Column("customer_id", Integer, ForeignKey("customers.id", ondelete="SET NULL"), nullable=True),
    Column("created_at", DateTime, nullable=False),
    Column("status", String(16), nullable=False),
    Column("wilaya", Integer, nullable=True),
    Column("commune", String(120), nullable=True),
    Column("courier", String(80), nullable=True),
    Column("delivery_type", String(16), nullable=True),   # home | stopdesk
    Column("shipping_fee", Float, nullable=False, default=0),  # paid by the customer
    Column("shipping_cost", Float, nullable=False, default=0),  # paid by the store to the courier
    Column("total", Float, nullable=False, default=0),  # products only, DZD
    Column("campaign_id", Integer, ForeignKey("campaigns.id", ondelete="SET NULL"), nullable=True),
    Column("source", String(40), nullable=True),
    Column("delivered_at", DateTime, nullable=True),
    UniqueConstraint("store_id", "external_id", name="uq_order_ext"),
    Index("ix_orders_store_created", "store_id", "created_at"),
)

order_items = Table(
    "order_items", metadata,
    Column("id", Integer, primary_key=True),
    Column("order_id", Integer, ForeignKey("orders.id", ondelete="CASCADE"), nullable=False, index=True),
    Column("product_id", Integer, ForeignKey("products.id", ondelete="CASCADE"), nullable=False),
    Column("qty", Integer, nullable=False, default=1),
    Column("unit_price", Float, nullable=False),
    Column("unit_cost", Float, nullable=False, default=0),
)

ad_spend = Table(
    "ad_spend", metadata,
    Column("id", Integer, primary_key=True),
    Column("store_id", Integer, ForeignKey("stores.id", ondelete="CASCADE"), nullable=False),
    Column("campaign_id", Integer, ForeignKey("campaigns.id", ondelete="CASCADE"), nullable=False),
    Column("day", Date, nullable=False),
    Column("spend", Float, nullable=False, default=0),
    Column("impressions", Integer, nullable=False, default=0),
    Column("clicks", Integer, nullable=False, default=0),
    UniqueConstraint("campaign_id", "day", name="uq_spend_day"),
)

reviews = Table(
    "reviews", metadata,
    Column("id", Integer, primary_key=True),
    Column("store_id", Integer, ForeignKey("stores.id", ondelete="CASCADE"), nullable=False),
    Column("product_id", Integer, ForeignKey("products.id", ondelete="SET NULL"), nullable=True),
    Column("created_at", DateTime, nullable=False),
    Column("rating", Integer, nullable=True),
    Column("text", Text, nullable=False),
)

model_runs = Table(
    "model_runs", metadata,
    Column("id", Integer, primary_key=True),
    Column("store_id", Integer, ForeignKey("stores.id", ondelete="CASCADE"), nullable=False, index=True),
    Column("model", String(40), nullable=False),
    Column("trained_at", DateTime, nullable=False),
    Column("metrics", Text, nullable=False),  # JSON
)

imports = Table(
    "imports", metadata,
    Column("id", Integer, primary_key=True),
    Column("store_id", Integer, ForeignKey("stores.id", ondelete="CASCADE"), nullable=False, index=True),
    Column("kind", String(20), nullable=False),
    Column("filename", String(255), nullable=True),
    Column("created_at", DateTime, nullable=False),
    Column("report", Text, nullable=False),  # JSON
)

_engine: Engine | None = None


def engine() -> Engine:
    global _engine
    if _engine is None:
        url = settings.database_url
        kwargs = {}
        if url.startswith("sqlite"):
            Path(url.split("///", 1)[-1]).parent.mkdir(parents=True, exist_ok=True)
            kwargs["connect_args"] = {"check_same_thread": False}
        _engine = create_engine(url, future=True, **kwargs)
        if url.startswith("sqlite"):
            @event.listens_for(_engine, "connect")
            def _fk(dbapi_conn, _):  # noqa: ANN001
                cur = dbapi_conn.cursor()
                cur.execute("PRAGMA foreign_keys=ON")
                cur.execute("PRAGMA journal_mode=WAL")
                cur.close()
        metadata.create_all(_engine)
    return _engine


def reset_engine(url: str | None = None) -> None:
    """Testing helper: point the app at another database."""
    global _engine
    if _engine is not None:
        _engine.dispose()
    _engine = None
    if url:
        object.__setattr__(settings, "database_url", url)


@contextmanager
def tx():
    with engine().begin() as conn:
        yield conn
