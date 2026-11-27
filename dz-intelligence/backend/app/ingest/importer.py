"""Import orders / products / ad spend / reviews from CSV or Excel.

Column names are detected automatically (Arabic, French, English, common store-export spellings),
values are cleaned (wilaya names -> codes, phone numbers -> 0XXXXXXXXX, statuses -> canonical),
and rows are upserted so the same export can be imported again to refresh order statuses.
"""
from __future__ import annotations

import io
import json
import re
from datetime import datetime

import numpy as np
import pandas as pd
from sqlalchemy import func, insert, select, update

from .. import db
from ..reference import _fold, normalize_phone, normalize_status, normalize_wilaya

ORDER_FIELDS: dict[str, list[str]] = {
    "order_id": ["order_id", "order id", "id commande", "commande", "order", "order number", "numero commande",
                 "n commande", "reference", "ref", "tracking", "رقم الطلب", "الطلب", "رقم الطلبية", "id"],
    "date": ["date", "created_at", "order date", "date commande", "created", "تاريخ", "تاريخ الطلب", "datetime"],
    "status": ["status", "statut", "etat", "état", "الحالة", "حالة الطلب", "order status", "delivery status"],
    "customer_name": ["customer_name", "customer", "client", "nom", "nom client", "name", "full name",
                      "الاسم", "اسم الزبون", "الزبون", "اسم العميل"],
    "phone": ["phone", "telephone", "téléphone", "tel", "tél", "mobile", "numero", "الهاتف", "رقم الهاتف", "هاتف"],
    "wilaya": ["wilaya", "state", "province", "region", "الولاية", "ولاية", "wilaya code", "code wilaya"],
    "commune": ["commune", "city", "ville", "البلدية", "بلدية", "المدينة"],
    "courier": ["courier", "carrier", "transporteur", "livreur", "societe livraison", "société de livraison",
                "delivery company", "شركة التوصيل", "الناقل", "shipping company"],
    "delivery_type": ["delivery_type", "type livraison", "type de livraison", "نوع التوصيل", "stop desk", "mode"],
    "product_sku": ["product_sku", "sku", "code produit", "product code", "reference produit", "رمز المنتج"],
    "product_name": ["product_name", "product", "produit", "article", "item", "المنتج", "اسم المنتج"],
    "category": ["category", "categorie", "catégorie", "الفئة", "التصنيف", "الصنف"],
    "qty": ["qty", "quantity", "quantite", "quantité", "qte", "الكمية", "كمية"],
    "unit_price": ["unit_price", "price", "prix", "prix unitaire", "السعر", "سعر الوحدة"],
    "line_total": ["line_total", "total", "montant", "amount", "المبلغ", "المجموع", "الإجمالي"],
    "unit_cost": ["unit_cost", "cost", "cout", "coût", "prix achat", "prix d'achat", "التكلفة", "سعر الشراء"],
    "shipping_fee": ["shipping_fee", "frais livraison", "frais de livraison", "delivery fee", "سعر التوصيل",
                     "ثمن التوصيل"],
    "shipping_cost": ["shipping_cost", "cout livraison", "coût livraison", "تكلفة التوصيل", "courier cost"],
    "campaign": ["campaign", "campagne", "utm_campaign", "ad", "الحملة", "الإعلان", "اسم الحملة"],
    "source": ["source", "utm_source", "canal", "channel", "المصدر"],
    "delivered_at": ["delivered_at", "date livraison", "delivery date", "تاريخ التسليم"],
}

PRODUCT_FIELDS = {
    "sku": ORDER_FIELDS["product_sku"], "name": ["name", "nom", "designation", "désignation", "titre", "title", "الاسم"] + ORDER_FIELDS["product_name"],
    "category": ORDER_FIELDS["category"], "price": ["price", "prix", "prix vente", "السعر", "سعر البيع"],
    "cost": ORDER_FIELDS["unit_cost"], "stock": ["stock", "inventory", "quantite stock", "المخزون", "الكمية المتوفرة"],
}

SPEND_FIELDS = {
    "date": ["date", "day", "jour", "reporting starts", "التاريخ", "اليوم"],
    "campaign": ["campaign", "campaign name", "campagne", "nom de la campagne", "الحملة", "اسم الحملة"],
    "spend": ["spend", "amount spent", "amount spent (dzd)", "depense", "dépense", "montant dépensé", "الإنفاق",
              "المبلغ المنفق", "cost"],
    "impressions": ["impressions", "مرات الظهور", "vues"],
    "clicks": ["clicks", "link clicks", "clics", "النقرات"],
    "platform": ["platform", "plateforme", "المنصة"],
}

REVIEW_FIELDS = {
    "date": ["date", "created_at", "التاريخ"],
    "sku": ["sku", "product_sku", "code produit", "رمز المنتج"],
    "rating": ["rating", "note", "stars", "التقييم"],
    "text": ["text", "review", "comment", "commentaire", "avis", "التعليق", "الرأي", "message"],
}


_NOT_PRODUCT_FIELDS = {"order_id", "line_total", "date", "status", "customer_name"}
_PRODUCT_WORDS = re.compile(r"produit|product|article|sku|item|منتج|سلعه")


class ImportError_(ValueError):
    pass


def read_table(raw: bytes, filename: str = "") -> pd.DataFrame:
    name = filename.lower()
    if name.endswith((".xlsx", ".xls")):
        try:
            return pd.read_excel(io.BytesIO(raw), dtype=str)
        except Exception as exc:  # openpyxl missing or broken file
            raise ImportError_(f"Cannot read Excel file: {exc}") from exc
    for enc in ("utf-8-sig", "cp1256", "latin-1"):
        try:
            text = raw.decode(enc)
            break
        except UnicodeDecodeError:
            continue
    else:
        raise ImportError_("Unknown file encoding")
    first = text.splitlines()[0] if text else ""
    sep = max([",", ";", "\t"], key=first.count)
    return pd.read_csv(io.StringIO(text), sep=sep, dtype=str, keep_default_na=False)


def map_columns(df: pd.DataFrame, fields: dict[str, list[str]]) -> dict[str, str]:
    """Return {canonical_field: source_column}. Exact alias match first, then containment."""
    cols = {c: _fold(c).replace("_", " ") for c in df.columns}
    mapping: dict[str, str] = {}
    used: set[str] = set()
    for exact in (True, False):
        for field, aliases in fields.items():
            if field in mapping:
                continue
            folded = [_fold(a).replace("_", " ") for a in aliases]
            for col, fc in cols.items():
                if col in used:
                    continue
                if not exact and field in _NOT_PRODUCT_FIELDS and _PRODUCT_WORDS.search(fc):
                    continue  # "Référence produit" must not become the order id / order total
                hit = fc in folded if exact else any(len(a) > 3 and re.search(rf"(?:^|\s)(?:ال)?{re.escape(a)}(?:\s|$)", fc) for a in folded)
                if hit:
                    mapping[field] = col
                    used.add(col)
                    break
    return mapping


def _num(series: pd.Series, default: float = 0.0) -> pd.Series:
    cleaned = series.astype(str).str.replace(r"[^\d,.\-]", "", regex=True)
    # "1.500,00" / "1 500" / "1,500" -> 1500 ; "12,5" -> 12.5
    def conv(s: str):
        if not s or s in {"-", ".", ","}:
            return np.nan
        if "," in s and "." in s:
            s = s.replace(".", "").replace(",", ".") if s.rfind(",") > s.rfind(".") else s.replace(",", "")
        elif "," in s:
            parts = s.split(",")
            s = s.replace(",", "") if len(parts[-1]) == 3 else s.replace(",", ".")
        try:
            return float(s)
        except ValueError:
            return np.nan
    return cleaned.map(conv).fillna(default)


def _dates(series: pd.Series) -> pd.Series:
    s = series.astype(str).str.strip()
    out = pd.to_datetime(s, errors="coerce", format="ISO8601")
    miss = out.isna()
    if miss.any():
        out[miss] = pd.to_datetime(s[miss], errors="coerce", dayfirst=True, format="mixed")
    return out


def _slug(text: str) -> str:
    s = re.sub(r"[^\w]+", "-", _fold(text), flags=re.UNICODE).strip("-")
    return (s or "item")[:60].upper()


def import_orders(store_id: int, df: pd.DataFrame, filename: str = "") -> dict:
    mapping = map_columns(df, ORDER_FIELDS)
    missing = [f for f in ("order_id", "date") if f not in mapping]
    status_only = "product_name" not in mapping and "product_sku" not in mapping
    if status_only and "status" not in mapping:
        missing.append("product_name")
    if missing:
        raise ImportError_(f"Missing required columns: {', '.join(missing)}. Found: {', '.join(df.columns)}")

    get = lambda f, default="": df[mapping[f]] if f in mapping else pd.Series([default] * len(df), index=df.index)  # noqa: E731
    clean = pd.DataFrame({
        "order_id": get("order_id").astype(str).str.strip(),
        "date": _dates(get("date")),
        "status": get("status", "pending").map(normalize_status),
        "customer_name": get("customer_name").astype(str).str.strip(),
        "phone": get("phone").map(normalize_phone),
        "wilaya": get("wilaya").map(normalize_wilaya),
        "commune": get("commune").astype(str).str.strip(),
        "courier": get("courier").astype(str).str.strip(),
        "delivery_type": get("delivery_type", "home").astype(str).map(
            lambda v: "stopdesk" if re.search(r"stop|desk|bureau|مكتب|agence", v, re.I) else "home"),
        "product_sku": get("product_sku").astype(str).str.strip(),
        "product_name": get("product_name").astype(str).str.strip(),
        "category": get("category").astype(str).str.strip(),
        "qty": _num(get("qty", "1"), 1).clip(lower=1).round().astype(int),
        "unit_price": _num(get("unit_price", "0")),
        "line_total": _num(get("line_total", "0")),
        "unit_cost": _num(get("unit_cost", "0")),
        "shipping_fee": _num(get("shipping_fee", "0")),
        "shipping_cost": _num(get("shipping_cost", "0")),
        "campaign": get("campaign").astype(str).str.strip(),
        "source": get("source").astype(str).str.strip(),
        "delivered_at": _dates(get("delivered_at")) if "delivered_at" in mapping else pd.NaT,
    })
    report = {"rows": int(len(clean)), "mapping": mapping, "warnings": []}
    bad = clean["order_id"].eq("") | clean["date"].isna()
    if bad.any():
        report["warnings"].append(f"{int(bad.sum())} rows skipped (no order id or unreadable date)")
    clean = clean[~bad].copy()
    no_price = clean["unit_price"].le(0) & clean["line_total"].gt(0)
    clean.loc[no_price, "unit_price"] = clean.loc[no_price, "line_total"] / clean.loc[no_price, "qty"]
    clean.loc[clean["product_sku"].isin(["", "nan"]), "product_sku"] = clean["product_name"].map(_slug)
    clean.loc[clean["product_name"].isin(["", "nan"]), "product_name"] = clean["product_sku"]
    for col in ("customer_name", "commune", "courier", "category", "campaign", "source"):
        clean.loc[clean[col].isin(["nan", "None"]), col] = ""
    unknown_w = clean["wilaya"].isna().sum()
    if unknown_w:
        report["warnings"].append(f"{int(unknown_w)} rows with unrecognised wilaya")
    bad_phone = clean["phone"].isna().sum()
    if bad_phone:
        report["warnings"].append(f"{int(bad_phone)} rows with invalid phone number")

    with db.tx() as c:
        if status_only:  # e.g. a courier's status export: update known orders, never invent products
            existing_ids = set(c.execute(select(db.orders.c.external_id).where(db.orders.c.store_id == store_id)).scalars())
            unknown = ~clean["order_id"].isin(existing_ids)
            if unknown.any():
                report["warnings"].append(f"{int(unknown.sum())} rows skipped: unknown orders and no product column")
            clean = clean[~unknown]
        product_ids = _upsert_products(c, store_id, clean)
        customer_ids = _upsert_customers(c, store_id, clean)
        campaign_ids = _upsert_campaigns(c, store_id, clean["campaign"])
        existing = dict(c.execute(select(db.orders.c.external_id, db.orders.c.id)
                                  .where(db.orders.c.store_id == store_id)).all())
        new_orders, updates = [], []
        clean = clean.sort_values("date", kind="stable")
        groups: dict[str, list[dict]] = {}
        for rec in clean.to_dict("records"):
            groups.setdefault(rec["order_id"], []).append(rec)
        for oid, lines in groups.items():
            first = lines[0]
            delivered_at = first["delivered_at"]
            delivered_at = delivered_at.to_pydatetime() if isinstance(delivered_at, pd.Timestamp) and pd.notna(delivered_at) else None
            row = {"status": first["status"], "courier": first["courier"] or None, "delivered_at": delivered_at}
            if oid in existing:
                updates.append((existing[oid], row))
                continue
            wil = first["wilaya"]
            row.update({
                "store_id": store_id, "external_id": oid, "created_at": first["date"].to_pydatetime(),
                "customer_id": customer_ids.get(first["phone"]) if first["phone"] else None,
                "wilaya": int(wil) if wil is not None and pd.notna(wil) else None,
                "commune": first["commune"] or None, "delivery_type": first["delivery_type"],
                "shipping_fee": float(first["shipping_fee"]), "shipping_cost": float(first["shipping_cost"]),
                "total": float(sum(l["unit_price"] * l["qty"] for l in lines)),
                "campaign_id": campaign_ids.get(first["campaign"]) if first["campaign"] else None,
                "source": first["source"] or ("meta" if first["campaign"] else None),
                "_items": [{"product_id": product_ids[l["product_sku"]], "qty": int(l["qty"]),
                            "unit_price": float(l["unit_price"]), "unit_cost": float(l["unit_cost"])} for l in lines],
            })
            new_orders.append(row)

        items_by_ext = {o["external_id"]: o.pop("_items") for o in new_orders}
        for chunk in _chunks(new_orders, 1000):
            c.execute(insert(db.orders), chunk)
        if items_by_ext:
            ids = dict(c.execute(select(db.orders.c.external_id, db.orders.c.id)
                                 .where(db.orders.c.store_id == store_id)).all())
            all_items = [{**it, "order_id": ids[ext]} for ext, its in items_by_ext.items() for it in its]
            for chunk in _chunks(all_items, 2000):
                c.execute(insert(db.order_items), chunk)
        if updates:
            from sqlalchemy import bindparam
            stmt = (update(db.orders).where(db.orders.c.id == bindparam("_id"))
                    .values(status=bindparam("status"),
                            # keep what is stored when the new file / payload does not carry the field
                            courier=func.coalesce(bindparam("courier"), db.orders.c.courier),
                            delivered_at=func.coalesce(bindparam("delivered_at"), db.orders.c.delivered_at)))
            for chunk in _chunks([{"_id": i, **row} for i, row in updates], 1000):
                c.execute(stmt, chunk)
        report.update(created=len(new_orders), updated=len(updates))
        _log_import(c, store_id, "orders", filename, report)
    return report


def _chunks(seq, n):
    for i in range(0, len(seq), n):
        yield seq[i:i + n]


def _upsert_products(c, store_id: int, clean: pd.DataFrame) -> dict[str, int]:
    existing = {r.sku: r for r in c.execute(select(db.products).where(db.products.c.store_id == store_id))}
    latest = clean.sort_values("date").groupby("product_sku").last()
    new_rows = []
    for sku, r in latest.iterrows():
        if sku in existing:
            vals = {}
            if r["unit_cost"] > 0 and not existing[sku].cost:
                vals["cost"] = float(r["unit_cost"])
            if r["unit_price"] > 0:
                vals["price"] = float(r["unit_price"])
            if vals:
                c.execute(update(db.products).where(db.products.c.id == existing[sku].id).values(**vals))
        else:
            new_rows.append({"store_id": store_id, "sku": sku, "name": r["product_name"],
                             "category": r["category"] or None, "price": float(r["unit_price"]),
                             "cost": float(r["unit_cost"])})
    if new_rows:
        c.execute(insert(db.products), new_rows)
    return dict(c.execute(select(db.products.c.sku, db.products.c.id).where(db.products.c.store_id == store_id)).all())


def _upsert_customers(c, store_id: int, clean: pd.DataFrame) -> dict[str, int]:
    existing = dict(c.execute(select(db.customers.c.phone, db.customers.c.id)
                              .where(db.customers.c.store_id == store_id)).all())
    rows = clean.dropna(subset=["phone"]).drop_duplicates("phone")
    new_rows = [{"store_id": store_id, "phone": r.phone, "name": r.customer_name or None,
                 "wilaya": int(r.wilaya) if pd.notna(r.wilaya) else None}
                for r in rows.itertuples() if r.phone not in existing]
    for chunk in _chunks(new_rows, 1000):
        c.execute(insert(db.customers), chunk)
    return dict(c.execute(select(db.customers.c.phone, db.customers.c.id)
                          .where(db.customers.c.store_id == store_id)).all())


def _upsert_campaigns(c, store_id: int, names: pd.Series, platform: pd.Series | None = None) -> dict[str, int]:
    existing = dict(c.execute(select(db.campaigns.c.name, db.campaigns.c.id)
                              .where(db.campaigns.c.store_id == store_id)).all())
    plat = {}
    if platform is not None:
        plat = dict(zip(names, platform))
    new = sorted({n for n in names if n and n not in existing})
    if new:
        c.execute(insert(db.campaigns), [{"store_id": store_id, "name": n,
                                          "platform": (plat.get(n) or "meta").lower()} for n in new])
    return dict(c.execute(select(db.campaigns.c.name, db.campaigns.c.id)
                          .where(db.campaigns.c.store_id == store_id)).all())


def import_products(store_id: int, df: pd.DataFrame, filename: str = "") -> dict:
    mapping = map_columns(df, PRODUCT_FIELDS)
    if "sku" not in mapping and "name" not in mapping:
        raise ImportError_("Missing product column (sku or name)")
    get = lambda f, d="": df[mapping[f]] if f in mapping else pd.Series([d] * len(df), index=df.index)  # noqa: E731
    clean = pd.DataFrame({
        "sku": get("sku").astype(str).str.strip(), "name": get("name").astype(str).str.strip(),
        "category": get("category").astype(str).str.strip(),
        "price": _num(get("price", "0")), "cost": _num(get("cost", "0")),
        "stock": _num(get("stock", ""), np.nan) if "stock" in mapping else np.nan,
    })
    clean.loc[clean["sku"].isin(["", "nan"]), "sku"] = clean["name"].map(_slug)
    clean.loc[clean["name"].isin(["", "nan"]), "name"] = clean["sku"]
    created = updated = 0
    with db.tx() as c:
        existing = dict(c.execute(select(db.products.c.sku, db.products.c.id)
                                  .where(db.products.c.store_id == store_id)).all())
        for r in clean.drop_duplicates("sku", keep="last").itertuples():
            vals = {"name": r.name, "category": r.category or None}
            if r.price > 0:
                vals["price"] = float(r.price)
            if r.cost > 0:
                vals["cost"] = float(r.cost)
            if pd.notna(r.stock):
                vals["stock"] = int(r.stock)
            if r.sku in existing:
                c.execute(update(db.products).where(db.products.c.id == existing[r.sku]).values(**vals))
                updated += 1
            else:
                c.execute(insert(db.products).values(store_id=store_id, sku=r.sku, **{"price": 0, "cost": 0, **vals}))
                created += 1
        report = {"rows": int(len(clean)), "created": created, "updated": updated, "mapping": mapping, "warnings": []}
        _log_import(c, store_id, "products", filename, report)
    return report


def import_ad_spend(store_id: int, df: pd.DataFrame, filename: str = "") -> dict:
    mapping = map_columns(df, SPEND_FIELDS)
    missing = [f for f in ("date", "campaign", "spend") if f not in mapping]
    if missing:
        raise ImportError_(f"Missing required columns: {', '.join(missing)}")
    get = lambda f, d="0": df[mapping[f]] if f in mapping else pd.Series([d] * len(df), index=df.index)  # noqa: E731
    clean = pd.DataFrame({
        "date": _dates(get("date")).dt.date, "campaign": get("campaign").astype(str).str.strip(),
        "spend": _num(get("spend")), "impressions": _num(get("impressions")).astype(int),
        "clicks": _num(get("clicks")).astype(int), "platform": get("platform", "meta").astype(str),
    }).dropna(subset=["date"])
    clean = clean[clean["campaign"] != ""]
    clean = clean.groupby(["campaign", "date"], as_index=False).agg(
        spend=("spend", "sum"), impressions=("impressions", "sum"), clicks=("clicks", "sum"),
        platform=("platform", "first"))
    with db.tx() as c:
        ids = _upsert_campaigns(c, store_id, clean["campaign"], clean["platform"])
        existing = {(r.campaign_id, r.day): r.id for r in c.execute(
            select(db.ad_spend.c.id, db.ad_spend.c.campaign_id, db.ad_spend.c.day)
            .where(db.ad_spend.c.store_id == store_id))}
        new_rows, n_upd = [], 0
        for r in clean.itertuples():
            key = (ids[r.campaign], r.date)
            vals = {"spend": float(r.spend), "impressions": int(r.impressions), "clicks": int(r.clicks)}
            if key in existing:
                c.execute(update(db.ad_spend).where(db.ad_spend.c.id == existing[key]).values(**vals))
                n_upd += 1
            else:
                new_rows.append({"store_id": store_id, "campaign_id": key[0], "day": r.date, **vals})
        for chunk in _chunks(new_rows, 1000):
            c.execute(insert(db.ad_spend), chunk)
        report = {"rows": int(len(clean)), "created": len(new_rows), "updated": n_upd, "mapping": mapping,
                  "warnings": []}
        _log_import(c, store_id, "ads", filename, report)
    return report


def import_reviews(store_id: int, df: pd.DataFrame, filename: str = "") -> dict:
    mapping = map_columns(df, REVIEW_FIELDS)
    if "text" not in mapping:
        raise ImportError_("Missing review text column")
    get = lambda f, d="": df[mapping[f]] if f in mapping else pd.Series([d] * len(df), index=df.index)  # noqa: E731
    dates = _dates(get("date")).fillna(pd.Timestamp(datetime.utcnow()))
    ratings = _num(get("rating", ""), np.nan)
    with db.tx() as c:
        skus = dict(c.execute(select(db.products.c.sku, db.products.c.id)
                              .where(db.products.c.store_id == store_id)).all())
        rows = [{"store_id": store_id, "product_id": skus.get(str(s).strip()), "created_at": d.to_pydatetime(),
                 "rating": int(r) if pd.notna(r) else None, "text": str(t)[:2000]}
                for s, d, r, t in zip(get("sku"), dates, ratings, get("text")) if str(t).strip()]
        for chunk in _chunks(rows, 1000):
            c.execute(insert(db.reviews), chunk)
        report = {"rows": int(len(df)), "created": len(rows), "updated": 0, "mapping": mapping, "warnings": []}
        _log_import(c, store_id, "reviews", filename, report)
    return report


def _log_import(c, store_id: int, kind: str, filename: str, report: dict) -> None:
    c.execute(insert(db.imports).values(store_id=store_id, kind=kind, filename=filename or None,
                                        created_at=datetime.utcnow(), report=json.dumps(report, default=str)))


IMPORTERS = {"orders": import_orders, "products": import_products, "ads": import_ad_spend, "reviews": import_reviews}
