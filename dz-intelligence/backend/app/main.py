"""DZ Intelligence — FastAPI application (REST API + static frontend)."""
from __future__ import annotations

import json
import logging
import math
import os
import threading
from datetime import date, datetime
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd
from fastapi import Depends, FastAPI, File, Form, Header, HTTPException, Query, Request, UploadFile
from fastapi.responses import FileResponse, JSONResponse, PlainTextResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from sqlalchemy import select

from . import db, insights as insights_mod, plans, security, services, store_data
from .analytics import core
from .assistant import engine as assistant
from .config import settings
from .ingest import importer
from .ml import anomaly, delivery, forecasting, order_risk, pricing, recommend, segmentation, sentiment
from .reference import STATUSES, WILAYAS

log = logging.getLogger("dzi")
logging.basicConfig(level=os.getenv("DZI_LOG", "INFO"), format="%(asctime)s %(levelname)s %(name)s: %(message)s")


# ---------------------------------------------------------------------------------- JSON helpers
def clean(obj: Any) -> Any:
    """Make analytics output JSON-safe: numpy scalars, NaN/inf -> None, timestamps -> ISO."""
    if isinstance(obj, dict):
        return {str(k): clean(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple, set)):
        return [clean(v) for v in obj]
    if isinstance(obj, (np.integer,)):
        return int(obj)
    if isinstance(obj, (np.floating, float)):
        f = float(obj)
        return None if math.isnan(f) or math.isinf(f) else f
    if isinstance(obj, (np.bool_,)):
        return bool(obj)
    if isinstance(obj, (pd.Timestamp, datetime, date)):
        return obj.isoformat()
    if obj is pd.NaT:
        return None
    return obj


class CleanJSON(JSONResponse):
    def render(self, content: Any) -> bytes:
        return json.dumps(clean(content), ensure_ascii=False, separators=(",", ":")).encode("utf-8")


app = FastAPI(title="DZ Intelligence API", version="1.0.0", default_response_class=CleanJSON,
              docs_url="/api/docs", openapi_url="/api/openapi.json")


@app.exception_handler(services.ServiceError)
async def _service_error(_: Request, exc: services.ServiceError):
    return CleanJSON({"error": exc.code}, status_code=exc.status)


@app.exception_handler(importer.ImportError_)
async def _import_error(_: Request, exc: importer.ImportError_):
    return CleanJSON({"error": "import_failed", "detail": str(exc)}, status_code=422)


@app.middleware("http")
async def _security_headers(request: Request, call_next):
    resp = await call_next(request)
    resp.headers.setdefault("X-Content-Type-Options", "nosniff")
    resp.headers.setdefault("X-Frame-Options", "DENY")
    resp.headers.setdefault("Referrer-Policy", "same-origin")
    return resp


# ---------------------------------------------------------------------------------- auth helpers
def current_user(authorization: str | None = Header(default=None)) -> dict:
    token = authorization.split(" ", 1)[1] if authorization and authorization.lower().startswith("bearer ") else None
    user = security.user_for_token(token)
    if not user:
        raise HTTPException(401, "unauthorized")
    user["_token"] = token
    return user


class Ctx:
    def __init__(self, user: dict, store: dict):
        self.user, self.store = user, store
        self.features = plans.features(store["plan"])

    def require(self, feature: str) -> None:
        if feature not in self.features:
            raise HTTPException(402, detail={"error": "plan_required", "feature": feature,
                                             "plan": plans.required_plan(feature)})

    def data(self) -> store_data.StoreData:
        return store_data.load(self.store["id"])


def ctx(store_id: int, user: dict = Depends(current_user)) -> Ctx:
    return Ctx(user, services.get_store(user["id"], store_id))


def lang_q(lang: str = Query("ar")) -> str:
    return lang if lang in ("ar", "fr") else "ar"


# ---------------------------------------------------------------------------------- public
class RegisterIn(BaseModel):
    email: str
    name: str = ""
    password: str
    store_name: str = ""
    with_demo_data: bool = False


class LoginIn(BaseModel):
    email: str
    password: str


@app.get("/api/health")
def health():
    with db.tx() as c:
        c.execute(select(1))
    return {"status": "ok", "version": app.version, "llm": bool(settings.anthropic_api_key)}


@app.get("/api/meta")
def meta():
    return {"plans": {k: {"price_dzd": v["price_dzd"], "stores": v["stores"], "features": sorted(v["features"])}
                      for k, v in plans.PLANS.items()},
            "wilayas": [{"code": w[0], "fr": w[1], "ar": w[2], "region": w[3]} for w in WILAYAS],
            "statuses": STATUSES, "demo": {"email": services.DEMO_EMAIL, "password": services.DEMO_PASSWORD}}


_login_attempts: dict[str, list[float]] = {}
_login_lock = threading.Lock()


def _throttle(key: str, limit: int = 8, window: float = 300.0, record: bool = True) -> None:
    """Raise 429 when `key` already has `limit` hits in the window; optionally record a new hit."""
    now = datetime.utcnow().timestamp()
    with _login_lock:
        if len(_login_attempts) > 50_000:  # bound memory
            _login_attempts.clear()
        hits = [t for t in _login_attempts.get(key, []) if now - t < window]
        if len(hits) >= limit:
            _login_attempts[key] = hits
            raise HTTPException(429, "too_many_attempts")
        if record:
            hits.append(now)
        _login_attempts[key] = hits


def _record_failure(key: str) -> None:
    with _login_lock:
        _login_attempts.setdefault(key, []).append(datetime.utcnow().timestamp())


@app.post("/api/auth/register")
def register(body: RegisterIn, request: Request):
    _throttle(f"reg:{request.client.host if request.client else '-'}", limit=10, window=3600)
    uid = services.create_user(body.email, body.name, body.password)
    sid = services.create_store(uid, body.store_name or body.name or "My store", plan="professional")
    if body.with_demo_data:
        services.load_demo_data(sid)
        services.warm_cache_async(sid)
    return {"token": security.create_session(uid), "store_id": sid}


@app.post("/api/auth/login")
def login(body: LoginIn, request: Request):
    email = body.email.strip().lower()
    ip = request.client.host if request.client else "-"
    key = f"login:{ip}:{email}"
    # only failed attempts count, per IP + email, so nobody can lock out another user (or the demo)
    _throttle(key, record=False)
    with db.tx() as c:
        user = c.execute(select(db.users).where(db.users.c.email == email)).mappings().first()
    if not user or not security.verify_password(body.password, user["password_hash"]):
        _record_failure(key)
        raise HTTPException(401, "invalid_credentials")
    return {"token": security.create_session(user["id"])}


@app.post("/api/auth/logout")
def logout(user: dict = Depends(current_user)):
    security.end_session(user["_token"])
    return {"ok": True}


@app.get("/api/me")
def me(user: dict = Depends(current_user)):
    stores = services.user_stores(user["id"])
    for s in stores:
        s.pop("webhook_key", None)
        s["features"] = sorted(plans.features(s["plan"]))
    return {"id": user["id"], "email": user["email"], "name": user["name"], "stores": stores,
            "is_demo": user["email"] == services.DEMO_EMAIL}


# ---------------------------------------------------------------------------------- stores
class StoreIn(BaseModel):
    name: str = Field(min_length=1, max_length=120)


class StoreUpdate(BaseModel):
    name: str | None = None
    return_fee: float | None = None


class PlanIn(BaseModel):
    plan: str


def _no_demo_changes(c: Ctx) -> None:
    if c.user["email"] == services.DEMO_EMAIL:
        raise HTTPException(403, "demo_read_only")


@app.post("/api/stores")
def create_store(body: StoreIn, user: dict = Depends(current_user)):
    if user["email"] == services.DEMO_EMAIL:
        raise HTTPException(403, "demo_read_only")
    return {"id": services.create_store(user["id"], body.name)}


@app.get("/api/stores/{store_id}")
def get_store(c: Ctx = Depends(ctx)):
    s = dict(c.store)
    if "webhook" not in c.features:
        s.pop("webhook_key", None)
    s["features"] = sorted(c.features)
    return s


@app.patch("/api/stores/{store_id}")
def patch_store(body: StoreUpdate, c: Ctx = Depends(ctx)):
    _no_demo_changes(c)
    services.update_store(c.store["id"], name=body.name, return_fee=body.return_fee)
    return {"ok": True}


@app.post("/api/stores/{store_id}/plan")
def change_plan(body: PlanIn, c: Ctx = Depends(ctx)):
    """Plan change. Payment collection (CIB / Edahabia / BaridiMob) is not wired yet: this switches the plan directly."""
    _no_demo_changes(c)
    services.set_plan_for_owner(c.user["id"], body.plan)
    return {"ok": True, "plan": body.plan}


@app.post("/api/stores/{store_id}/demo-data")
def load_demo(c: Ctx = Depends(ctx)):
    _no_demo_changes(c)
    with db.tx() as conn:
        has = conn.execute(select(db.orders.c.id).where(db.orders.c.store_id == c.store["id"]).limit(1)).first()
    if has:
        raise HTTPException(409, "store_not_empty")
    rep = services.load_demo_data(c.store["id"])
    services.warm_cache_async(c.store["id"])
    return rep


# ---------------------------------------------------------------------------------- data import
@app.post("/api/stores/{store_id}/import")
async def import_file(kind: str = Form(...), file: UploadFile = File(...), c: Ctx = Depends(ctx)):
    _no_demo_changes(c)
    c.require("import")
    if kind not in importer.IMPORTERS:
        raise HTTPException(400, "invalid_kind")
    raw = await file.read(settings.max_upload_mb * 1024 * 1024 + 1)
    if len(raw) > settings.max_upload_mb * 1024 * 1024:
        raise HTTPException(413, "file_too_large")
    df = importer.read_table(raw, file.filename or "")
    if df.empty:
        raise HTTPException(422, "empty_file")
    report = importer.IMPORTERS[kind](c.store["id"], df, file.filename or "")
    store_data.invalidate(c.store["id"])
    services.warm_cache_async(c.store["id"])
    return report


@app.get("/api/stores/{store_id}/imports")
def list_imports(c: Ctx = Depends(ctx)):
    with db.tx() as conn:
        rows = conn.execute(select(db.imports).where(db.imports.c.store_id == c.store["id"])
                            .order_by(db.imports.c.id.desc()).limit(30)).mappings().all()
    return [{**dict(r), "report": json.loads(r["report"])} for r in rows]


TEMPLATES = {
    "orders": "order_id,date,status,customer_name,phone,wilaya,commune,courier,delivery_type,product_sku,product_name,category,qty,unit_price,unit_cost,shipping_fee,shipping_cost,campaign,source\n"
              "CMD-1001,2026-11-20 19:42,livré,Amine B.,0555123456,16,Bab Ezzouar,Transporteur A,home,SW-01,Montre connectée,Électronique,1,6900,3600,600,550,Promo Novembre,meta\n"
              "CMD-1002,2026-11-20 23:15,retour,سارة,0661234567,سطيف,العلمة,Transporteur B,stopdesk,BAG-02,حقيبة,أزياء,2,2200,800,400,400,,organic\n",
    "products": "sku,name,category,price,cost,stock\nSW-01,Montre connectée,Électronique,6900,3600,40\nBAG-02,حقيبة,أزياء,2200,800,120\n",
    "ads": "date,campaign,spend,impressions,clicks\n2026-11-20,Promo Novembre,4500,38000,620\n",
    "reviews": "date,sku,rating,text\n2026-11-21,SW-01,5,منتج ممتاز والتوصيل سريع\n",
}


@app.get("/api/templates/{kind}.csv")
def template(kind: str):
    if kind not in TEMPLATES:
        raise HTTPException(404)
    return Response("﻿" + TEMPLATES[kind], media_type="text/csv; charset=utf-8",
                    headers={"Content-Disposition": f'attachment; filename="dzi_{kind}_template.csv"'})


class WebhookOrder(BaseModel):
    order_id: str
    date: str | None = None
    status: str = "pending"
    customer_name: str = ""
    phone: str = ""
    wilaya: str | int | None = None
    commune: str = ""
    courier: str = ""
    delivery_type: str = "home"
    shipping_fee: float = 0
    shipping_cost: float = 0
    campaign: str = ""
    source: str = ""
    items: list[dict] = Field(default_factory=list)


@app.post("/api/webhook/{store_id}/{key}")
def webhook(store_id: int, key: str, orders: list[WebhookOrder]):
    """Push orders (new or status updates) from a store or a courier integration. Business plan."""
    with db.tx() as conn:
        store = conn.execute(select(db.stores).where(db.stores.c.id == store_id)).mappings().first()
    import hmac
    if not store or not store["webhook_key"] or not hmac.compare_digest(store["webhook_key"], key):
        raise HTTPException(404)
    if "webhook" not in plans.features(store["plan"]):
        raise HTTPException(402, "plan_required")
    if len(orders) > 1000:
        raise HTTPException(413, "too_many_orders")
    rows = []
    for o in orders:
        items = o.items or [{"sku": "ITEM", "name": "Item", "qty": 1, "price": 0}]
        for it in items:
            rows.append({"order_id": o.order_id, "date": o.date or datetime.utcnow().isoformat(), "status": o.status,
                         "customer_name": o.customer_name, "phone": o.phone, "wilaya": o.wilaya, "commune": o.commune,
                         "courier": o.courier, "delivery_type": o.delivery_type, "product_sku": it.get("sku", ""),
                         "product_name": it.get("name", ""), "category": it.get("category", ""), "qty": it.get("qty", 1),
                         "unit_price": it.get("price", 0), "unit_cost": it.get("cost", 0), "shipping_fee": o.shipping_fee,
                         "shipping_cost": o.shipping_cost, "campaign": o.campaign, "source": o.source})
    if not rows:
        return {"created": 0, "updated": 0}
    rep = importer.import_orders(store_id, pd.DataFrame(rows).astype(str), "webhook")
    store_data.invalidate(store_id)
    return {k: rep[k] for k in ("created", "updated", "warnings")}


# ---------------------------------------------------------------------------------- analytics
@app.get("/api/stores/{store_id}/overview")
def overview(days: int = Query(30, ge=1, le=365), lang: str = Depends(lang_q), c: Ctx = Depends(ctx)):
    d = c.data()
    out = {"kpis": core.kpis(d, days), "series": core.daily_series(d, max(days, 30)),
           "status": core.status_breakdown(d, days), "top_products": core.product_stats(d, days)[:6],
           "wilayas": core.wilaya_stats(d, days, lang)[:10], "sources": core.source_mix(d, days),
           "has_data": not d.orders.empty, "as_of": d.now,
           "data_range": [d.orders["created_at"].min(), d.orders["created_at"].max()] if not d.orders.empty else None}
    if "forecast" in c.features and not d.orders.empty:
        try:
            fc = forecasting.store_forecast(d, horizon=7)
            out["forecast"] = {"total": fc["total"], "next": fc["forecast"], "model": fc["model"],
                               "accuracy": fc.get("accuracy"), "expected_sales": fc.get("expected_sales")}
        except Exception:
            log.exception("overview forecast failed for store %s", c.store["id"])
    return out


@app.get("/api/stores/{store_id}/orders")
def list_orders(status: str | None = None, wilaya: int | None = None, courier: str | None = None,
                q: str | None = Query(None, max_length=80), page: int = Query(1, ge=1, le=10000),
                size: int = Query(25, ge=5, le=100), c: Ctx = Depends(ctx)):
    d = c.data()
    o = d.orders
    if status:
        o = o[o["status"] == status]
    if wilaya:
        o = o[o["wilaya"] == wilaya]
    if courier:
        o = o[o["courier"] == courier]
    if q:
        qq = q.strip()
        from .reference import normalize_phone
        ph = normalize_phone(qq)
        mask = o["external_id"].str.contains(qq, case=False, regex=False, na=False)
        mask |= o["customer_name"].fillna("").str.contains(qq, case=False, regex=False)
        if ph:
            mask |= o["phone"] == ph
        o = o[mask]
    o = o.sort_values("created_at", ascending=False)
    total = int(len(o))
    chunk = o.iloc[(page - 1) * size: page * size]
    rows = [{"id": int(r.id), "external_id": r.external_id, "created_at": r.created_at, "status": r.status,
             "customer": r.customer_name if isinstance(r.customer_name, str) else "", "phone": r.phone,
             "wilaya": None if pd.isna(r.wilaya) else int(r.wilaya), "courier": r.courier, "total": float(r.total),
             "product": r.main_sku, "items": int(r.n_items), "campaign": r.campaign, "source": r.source,
             "delivery_type": r.delivery_type} for r in chunk.itertuples()]
    return {"total": total, "page": page, "size": size, "rows": rows,
            "couriers": sorted(c for c in d.orders["courier"].dropna().unique() if c and c != "—")}


@app.get("/api/stores/{store_id}/insights")
def get_insights(lang: str = Depends(lang_q), c: Ctx = Depends(ctx)):
    return insights_mod.generate(c.data(), lang, c.features)


@app.get("/api/stores/{store_id}/forecast")
def forecast(horizon: int = Query(14, ge=1, le=60), metric: str = Query("orders", pattern="^(orders|sales)$"),
             c: Ctx = Depends(ctx)):
    c.require("forecast")
    d = c.data()
    if d.orders.empty:
        return {"available": False}
    return {"available": True, "store": forecasting.store_forecast(d, horizon, metric),
            "products": forecasting.product_forecasts(d, horizon), "anomalies": anomaly.detect(d)}


@app.get("/api/stores/{store_id}/products")
def products(days: int = Query(30, ge=1, le=365), c: Ctx = Depends(ctx)):
    c.require("products")
    d = c.data()
    out = {"products": core.product_stats(d, days)}
    if "forecast" in c.features:
        out["stock"] = forecasting.product_forecasts(d, 14)
        out["bundles"] = recommend.bundles(d)
        out["rules"] = recommend.rules(d)
    return out


@app.get("/api/stores/{store_id}/wilayas")
def wilayas(days: int = Query(90, ge=1, le=365), lang: str = Depends(lang_q), c: Ctx = Depends(ctx)):
    c.require("wilayas")
    return {"wilayas": core.wilaya_stats(c.data(), days, lang)}


@app.get("/api/stores/{store_id}/delivery")
def delivery_view(lang: str = Depends(lang_q), c: Ctx = Depends(ctx)):
    c.require("delivery")
    d = c.data()
    return {**delivery.summary(d, lang), "matrix": delivery.matrix(d, lang=lang)}


@app.get("/api/stores/{store_id}/risk")
def risk(c: Ctx = Depends(ctx)):
    c.require("risk")
    return order_risk.score_open_orders(c.data())


class ScoreIn(BaseModel):
    phone: str | None = None
    wilaya: int | None = None
    sku: str | None = None
    total: float | None = None
    courier: str | None = None
    delivery_type: str | None = "home"
    campaign: str | None = None
    source: str | None = None
    hour: int | None = None


@app.post("/api/stores/{store_id}/risk/score")
def risk_score(body: ScoreIn, c: Ctx = Depends(ctx)):
    """Score an incoming order before confirming it (e.g. from the store's checkout)."""
    c.require("risk")
    payload = {k: v for k, v in body.model_dump().items() if v is not None}
    from .reference import normalize_phone
    if "phone" in payload:
        payload["phone"] = normalize_phone(payload["phone"])
    if "hour" not in payload:
        payload["hour"] = datetime.now().hour
    return order_risk.score_single(c.data(), payload)


@app.get("/api/stores/{store_id}/customers")
def customers(c: Ctx = Depends(ctx)):
    c.require("customers")
    d = c.data()
    return {**segmentation.segment(d), "cohorts": core.cohorts(d)}


@app.get("/api/stores/{store_id}/customers/{phone}")
def customer(phone: str, c: Ctx = Depends(ctx)):
    c.require("customers")
    d = c.data()
    prof = segmentation.customer_profile(d, phone)
    if not prof:
        raise HTTPException(404, "customer_not_found")
    prof["recommendations"] = recommend.for_customer(d, phone)
    return prof


@app.get("/api/stores/{store_id}/ads")
def ads(days: int = Query(30, ge=1, le=365), c: Ctx = Depends(ctx)):
    c.require("ads")
    d = c.data()
    return {"campaigns": core.ad_stats(d, days), "funnel": core.ad_funnel(d, days), "timing": core.timing(d),
            "sources": core.source_mix(d, days)}


@app.get("/api/stores/{store_id}/profit")
def profit(days: int = Query(30, ge=1, le=365), c: Ctx = Depends(ctx)):
    c.require("profit")
    d = c.data()
    out = {"waterfall": core.profit_waterfall(d, days), "series": core.daily_series(d, max(days, 30))}
    if "pricing" in c.features:
        out["pricing"] = pricing.recommend_prices(d)
    return out


@app.get("/api/stores/{store_id}/reviews")
def reviews(c: Ctx = Depends(ctx)):
    c.require("reviews")
    return sentiment.summary(c.data())


@app.get("/api/stores/{store_id}/models")
def models(c: Ctx = Depends(ctx)):
    """Model card: how each model was evaluated (for transparency and the academic report)."""
    d = c.data()
    out: dict = {"rows": int(len(d.orders)), "closed_orders": int(len(d.closed))}
    if d.orders.empty:
        return out
    fc = forecasting.store_forecast(d, 14)
    out["forecast"] = {"selected": fc["model"], "metrics": fc["metrics"], "accuracy": fc.get("accuracy"),
                       "improvement_vs_naive": fc.get("improvement_vs_naive")}
    m = order_risk.get_model(d)
    if m:
        out["risk"] = {**m.metrics, "importance": m.feature_importance()[:12], "trained_at": m.trained_at}
    seg = segmentation.segment(d)
    if seg.get("available"):
        out["segmentation"] = {"k": seg["k"], "silhouette": seg["silhouette"], "clusters": seg["clusters"]}
    se = sentiment.summary(d)
    if se.get("available"):
        out["sentiment"] = {"accuracy_vs_stars": se["lexicon_accuracy_vs_stars"], "total": se["total"]}
    out["pricing"] = [{k: p.get(k) for k in ("sku", "status", "elasticity", "se", "n_days")} for p in pricing.recommend_prices(d)]
    return out


class AskIn(BaseModel):
    question: str = Field(min_length=1, max_length=1000)
    lang: str | None = None
    history: list[dict] = Field(default_factory=list)


@app.post("/api/stores/{store_id}/assistant")
def ask(body: AskIn, c: Ctx = Depends(ctx)):
    c.require("assistant")
    return assistant.answer(c.data(), body.question, body.lang, c.features, body.history[-6:])


@app.get("/api/stores/{store_id}/report.csv")
def report_csv(days: int = Query(30, ge=1, le=365), c: Ctx = Depends(ctx)):
    c.require("reports")
    d = c.data()
    rows = core.daily_series(d, days)
    lines = ["date,orders,sales,delivered,failed,ad_spend,net_profit"]
    lines += [f"{r['date']},{r['orders']:.0f},{r['sales']:.0f},{r['delivered']:.0f},{r['failed']:.0f},{r['ad_spend']:.0f},{r['profit']:.0f}" for r in rows]
    return PlainTextResponse("﻿" + "\n".join(lines), media_type="text/csv; charset=utf-8",
                             headers={"Content-Disposition": f'attachment; filename="dzi_report_{days}d.csv"'})


# ---------------------------------------------------------------------------------- frontend
FRONT = Path(settings.frontend_dir)
if FRONT.exists():
    app.mount("/static", StaticFiles(directory=FRONT), name="static")


@app.get("/", include_in_schema=False)
@app.get("/app", include_in_schema=False)
def index():
    return FileResponse(FRONT / "index.html", headers={"Cache-Control": "no-cache"})


@app.on_event("startup")
def _startup():
    db.engine()
    if settings.demo_on_start:
        threading.Thread(target=services.ensure_demo_account, daemon=True).start()
