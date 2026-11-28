"""Synthetic Algerian e-commerce store used for the demo account and the tests.

The data is fictional (fictional couriers, products and customers) but it carries realistic,
learnable structure so every model has something real to find:
  * weekly seasonality, growth trend, a Ramadan surge and a summer dip;
  * return/refusal risk driven by courier x region, product, price, first-time buyers,
    late-night orders, stop-desk delivery and one low-quality ad campaign;
  * promotions that change prices, so price elasticity can be estimated;
  * reviews in Arabic, Darija and French with sentiment and topics.
"""
from __future__ import annotations

from datetime import date, datetime, timedelta

import numpy as np
import pandas as pd

from .reference import WILAYAS

COURIERS = {
    # name: base success logit, region bonus, mean delivery days, home cost, stopdesk cost
    "Sahara Express": dict(base=1.25, region={"south": 0.75, "highlands": 0.35, "center": -0.25, "east": -0.1, "west": -0.1},
                           days=3.1, home=650, desk=450),
    "Atlas Livraison": dict(base=1.45, region={"center": 0.45, "east": 0.25, "west": 0.1, "south": -0.9, "highlands": -0.2},
                            days=2.2, home=550, desk=400),
    "Rapide DZ": dict(base=1.05, region={"west": 0.55, "center": 0.05, "east": -0.35, "south": -0.4, "highlands": 0.1},
                      days=2.6, home=450, desk=350),
    "Casbah Colis": dict(base=1.3, region={"east": 0.55, "center": 0.15, "west": -0.45, "south": -0.6, "highlands": 0.0},
                         days=2.4, home=500, desk=380),
}

PRODUCTS = [
    # sku, name, category, price, cost, base demand share, product risk logit, elasticity, stock
    ("MW-CLASSIC", "ساعة يد كلاسيك", "إكسسوارات", 3900, 1700, 0.13, -0.15, -1.6, 5),
    ("SW-FIT2", "ساعة ذكية FitPro 2", "إلكترونيات", 6900, 3600, 0.10, -0.55, -1.9, 140),
    ("EB-AIR", "سماعات بلوتوث Air", "إلكترونيات", 3500, 1500, 0.12, -0.35, -2.1, 260),
    ("TOTE-CNV", "حقيبة قماشية Canvas", "أزياء", 2200, 800, 0.09, 0.15, -1.3, 48),
    ("ABAYA-NOIR", "عباءة سوداء أنيقة", "أزياء", 5500, 2600, 0.11, -0.25, -1.2, 180),
    ("SNEAK-URB", "حذاء رياضي Urban", "أزياء", 4800, 2300, 0.08, -0.6, -1.5, 90),
    ("SERUM-VC", "سيروم فيتامين C", "تجميل", 2400, 700, 0.10, 0.35, -1.1, 400),
    ("HAIR-OIL", "زيت الشعر الطبيعي", "تجميل", 1800, 500, 0.07, 0.3, -0.9, 9),
    ("PAN-SET", "طقم مقالي غرانيت", "منزل", 8900, 5200, 0.05, 0.1, -1.4, 120),
    ("LAMP-LED", "مصباح LED ذكي", "منزل", 2900, 1200, 0.06, -0.05, -1.7, 3),
    ("KIDS-WATCH", "ساعة أطفال GPS", "إلكترونيات", 5200, 2900, 0.04, -0.3, -1.6, 150),
    ("PERF-OUD", "عطر عود ملكي", "تجميل", 4200, 1600, 0.05, 0.05, -1.0, 0),
]

PRODUCT_RISK = {p[0]: p[6] for p in PRODUCTS}

CAMPAIGNS = {
    # name: share of ad orders, risk logit, daily spend DZD
    "Ramadan Mega Sale": dict(share=0.18, risk=0.1, spend=5200),
    "Retargeting - Visitors": dict(share=0.22, risk=0.45, spend=3000),
    "Lookalike Buyers 3%": dict(share=0.28, risk=0.15, spend=4600),
    "Broad - Cheap Clicks": dict(share=0.32, risk=-0.85, spend=4200),
}

FIRST_NAMES = ["محمد", "أمين", "ياسين", "سارة", "مريم", "أحمد", "خديجة", "إيمان", "رياض", "سمير", "نسرين",
               "عبد الرحمن", "فاطمة", "يوسف", "هدى", "كريم", "ليلى", "بلال", "أسماء", "وليد", "Sofiane",
               "Lina", "Amine", "Nadia", "Rayan", "Yasmine", "Karim", "Meriem"]
LAST_NAMES = ["بن علي", "بوعلام", "حداد", "مسعودي", "بلقاسم", "زروقي", "قاسمي", "بوزيد", "شريف", "Benali",
              "Haddad", "Boudiaf", "Mansouri", "Kaci", "Saidi"]

# rough relative population weights (larger wilayas order more)
_POP = {16: 9, 31: 5, 19: 4.5, 25: 3.5, 9: 3.5, 35: 2.6, 15: 3, 6: 2.7, 5: 3, 13: 2.6, 17: 3, 28: 2.6,
        23: 1.9, 22: 1.6, 27: 2, 42: 1.6, 34: 1.8, 10: 1.8, 26: 1.9, 18: 1.6, 21: 2, 47: 1.2, 30: 1.4, 39: 1.6,
        7: 1.9, 14: 2, 2: 2.3, 29: 2, 48: 1.7, 44: 1.8, 43: 1.8, 12: 1.6, 24: 1.2, 3: 1.2, 4: 1.4, 40: 0.9,
        41: 1, 46: 0.9, 36: 0.9, 20: 0.8, 38: 0.7, 32: 0.6, 45: 0.5, 8: 0.6, 1: 0.5, 11: 0.4, 55: 0.6, 51: 0.4,
        57: 0.3, 58: 0.25, 49: 0.25, 53: 0.3, 33: 0.15, 37: 0.15, 52: 0.15, 56: 0.12, 50: 0.1, 54: 0.08}

REVIEW_TEMPLATES = {
    "pos": ["المنتج ممتاز والتوصيل كان سريع، شكرا", "جودة رائعة أنصح به", "وصلني في يومين، منتج في المستوى",
            "Très bon produit, livraison rapide", "Qualité top, je recommande", "صراحة عجبني بزاف، مليح",
            "خدمة ممتازة والسعر مناسب", "Produit conforme à la description, merci", "روعة، سأطلب مرة أخرى"],
    "neg": ["التوصيل تأخر كثيرا ولا أحد يرد على الهاتف", "الجودة ضعيفة ليست كما في الصورة",
            "Livraison très lente, déçu", "Le produit est arrivé cassé", "السعر غالي مقارنة بالجودة",
            "ماعجبنيش، المقاس ماشي صحيح", "Qualité médiocre, pas comme la photo", "الموصل كان قليل الأدب وتأخر",
            "المنتج مغشوش ما يخدمش"],
    "neu": ["المنتج عادي", "Correct sans plus", "وصل المنتج، سنرى مع الاستعمال", "Pas mal pour le prix"],
}


def _ramadan_factor(d: date) -> float:
    """Approximate Ramadan windows (sales surge in the last two weeks before Eid)."""
    windows = [(date(2025, 3, 1), date(2025, 3, 30)), (date(2026, 2, 18), date(2026, 3, 19)),
               (date(2027, 2, 8), date(2027, 3, 9))]
    for start, end in windows:
        if start <= d <= end:
            progress = (d - start).days / max((end - start).days, 1)
            return 1.15 + 0.55 * progress
        if end < d <= end + timedelta(days=3):
            return 0.6  # Eid holidays: orders drop
    return 1.0


def generate(days: int = 365, end: date | None = None, seed: int = 7, base_orders: float = 38.0):
    """Return (orders_df, products_df, ad_spend_df, reviews_df) in the importer's canonical columns."""
    rng = np.random.default_rng(seed)
    end = end or date.today()
    start = end - timedelta(days=days - 1)
    wil_codes = np.array([w[0] for w in WILAYAS])
    wil_region = {w[0]: w[3] for w in WILAYAS}
    wil_p = np.array([_POP.get(c, 0.3) for c in wil_codes], dtype=float)
    wil_p /= wil_p.sum()
    prod_p = np.array([p[5] for p in PRODUCTS])
    total_share = float(prod_p.sum())
    prod_p /= total_share
    camp_names = list(CAMPAIGNS)
    camp_p = np.array([CAMPAIGNS[c]["share"] for c in camp_names])
    courier_names = list(COURIERS)
    courier_pref = np.array([0.24, 0.30, 0.24, 0.22])
    dow_factor = [1.08, 0.92, 0.95, 0.97, 1.02, 0.86, 1.2]  # Mon..Sun ; Friday low, Sunday high

    # promotions: random 5-10 day windows with 10-25% discount per product
    promos: dict[str, list[tuple[date, date, float]]] = {}
    for p in PRODUCTS:
        windows = []
        for _ in range(rng.integers(3, 7)):
            s = start + timedelta(days=int(rng.integers(0, max(days - 10, 1))))
            windows.append((s, s + timedelta(days=int(rng.integers(5, 11))), float(rng.choice([0.1, 0.15, 0.2, 0.25]))))
        promos[p[0]] = windows

    customers: list[tuple[str, str, int]] = []  # phone, name, wilaya
    history: dict[str, list[int]] = {}  # phone -> outcomes (1 delivered, 0 failed)
    good: list[tuple[str, str, int]] = []  # customers with a delivered order
    rows = []
    order_no = 10000
    for i in range(days):
        d = start + timedelta(days=i)
        trend = 0.75 + 0.5 * (i / days)
        summer = 0.85 if d.month in (7, 8) else (1.1 if d.month == 9 else 1.0)
        lam = base_orders * trend * dow_factor[d.weekday()] * summer * _ramadan_factor(d)
        n = rng.poisson(lam)
        for _ in range(n):
            order_no += 1
            repeat = customers and rng.random() < 0.3
            if repeat and good and rng.random() < 0.8:
                # satisfied, recent customers are the ones who come back
                pool = good[-1200:]
                phone, name, wil = pool[int(rng.integers(0, len(pool)))]
            elif repeat:
                phone, name, wil = customers[int(rng.integers(0, len(customers)))]
            else:
                wil = int(rng.choice(wil_codes, p=wil_p))
                phone = f"0{rng.choice(['5', '6', '7'])}{rng.integers(10_000_000, 99_999_999)}"
                name = f"{rng.choice(FIRST_NAMES)} {rng.choice(LAST_NAMES)}"
                customers.append((phone, name, wil))
            region = wil_region[wil]
            hour = int(np.clip(rng.normal(19, 4.5), 0, 23))
            ts = datetime(d.year, d.month, d.day, hour, int(rng.integers(0, 60)))
            n_items = 1 if rng.random() < 0.82 else 2
            idx = rng.choice(len(PRODUCTS), size=n_items, replace=False, p=prod_p)
            # frequently bought together: watch + earbuds
            if n_items == 1 and PRODUCTS[idx[0]][0] == "SW-FIT2" and rng.random() < 0.3:
                idx = np.array([idx[0], 2])
            lines = []
            for j in idx:
                sku, pname, cat, price, cost, _, _, elast, _ = PRODUCTS[j]
                disc = next((pct for s, e, pct in promos[sku] if s <= d <= e), 0.0)
                unit = round(price * (1 - disc) / 50) * 50
                lines.append((sku, pname, cat, unit, cost, disc, elast))
            qty = [1 if rng.random() < 0.9 else 2 for _ in lines]

            source = rng.choice(["meta", "tiktok", "organic", "instagram"], p=[0.58, 0.14, 0.2, 0.08])
            campaign = str(rng.choice(camp_names, p=camp_p)) if source == "meta" else ""
            if campaign == "Ramadan Mega Sale" and _ramadan_factor(d) == 1.0:
                campaign = "Lookalike Buyers 3%"
            dtype = "stopdesk" if rng.random() < 0.27 else "home"
            # courier choice is mostly habit, slightly region-aware -> leaves room for the recommender
            cp = courier_pref.copy()
            if region == "south":
                cp = cp * np.array([1.6, 1.0, 0.9, 0.8])
            cp /= cp.sum()
            courier = str(rng.choice(courier_names, p=cp))
            cinfo = COURIERS[courier]
            ship_cost = (cinfo["desk"] if dtype == "stopdesk" else cinfo["home"]) + (300 if region == "south" else 0)
            ship_fee = 400 if dtype == "stopdesk" else (600 if region != "south" else 900)
            total = sum(l[3] * q for l, q in zip(lines, qty))

            past = history.get(phone, [])
            logit = cinfo["base"] + cinfo["region"].get(region, 0)
            logit += sum(PRODUCT_RISK[l[0]] for l in lines) / len(lines)
            logit -= 0.00012 * max(total - 3000, 0)
            logit += 0.35 if not past else (1.3 * (np.mean(past) - 0.5) + 0.4)
            logit -= 0.55 if hour >= 23 or hour <= 4 else 0
            logit -= 0.35 if dtype == "stopdesk" else 0
            logit += CAMPAIGNS[campaign]["risk"] if campaign else (0.35 if source == "organic" else 0)
            p_ok = 1 / (1 + np.exp(-logit))
            age = (end - d).days
            u = rng.random()
            delivered_at = ""
            if age <= 1:
                status = "pending" if rng.random() < 0.7 else "confirmed"
            elif age <= 4 and rng.random() < 0.65:
                status = "shipped"
            elif u < p_ok:
                status = "delivered"
                dd = max(1, int(round(rng.normal(cinfo["days"] + (1.5 if region == "south" else 0), 0.8))))
                delivered_at = (ts + timedelta(days=dd)).isoformat(sep=" ")
            else:
                status = "cancelled" if rng.random() < 0.35 else "returned"
            if status in ("delivered", "returned", "cancelled"):
                history.setdefault(phone, []).append(1 if status == "delivered" else 0)
            if status == "delivered":
                good.append((phone, name, wil))

            for (sku, pname, cat, unit, cost, _, _), q in zip(lines, qty):
                rows.append({
                    "order_id": f"DZ-{order_no}", "date": ts.isoformat(sep=" "), "status": status,
                    "customer_name": name, "phone": phone, "wilaya": wil, "commune": "",
                    "courier": courier, "delivery_type": dtype, "product_sku": sku, "product_name": pname,
                    "category": cat, "qty": q, "unit_price": unit, "unit_cost": cost,
                    "shipping_fee": ship_fee, "shipping_cost": ship_cost, "campaign": campaign,
                    "source": source, "delivered_at": delivered_at,
                })
        # promo uplift: extra single-product orders for discounted items (elasticity-driven)
        for sku, pname, cat, price, cost, share, prisk, elast, _ in PRODUCTS:
            disc = next((pct for s, e, pct in promos[sku] if s <= d <= e), 0.0)
            if disc <= 0:
                continue
            uplift = (1 - disc) ** elast - 1  # e.g. 20% off with elasticity -1.6 -> +43%
            extra = rng.poisson(lam * share / total_share * uplift)
            for _ in range(extra):
                order_no += 1
                wil = int(rng.choice(wil_codes, p=wil_p))
                phone = f"0{rng.choice(['5', '6', '7'])}{rng.integers(10_000_000, 99_999_999)}"
                name = f"{rng.choice(FIRST_NAMES)} {rng.choice(LAST_NAMES)}"
                customers.append((phone, name, wil))
                region = wil_region[wil]
                courier = str(rng.choice(courier_names, p=courier_pref / courier_pref.sum()))
                cinfo = COURIERS[courier]
                hour = int(np.clip(rng.normal(19, 4.5), 0, 23))
                ts = datetime(d.year, d.month, d.day, hour, int(rng.integers(0, 60)))
                unit = round(price * (1 - disc) / 50) * 50
                logit = cinfo["base"] + cinfo["region"].get(region, 0) + prisk + 0.35 - 0.1
                age = (end - d).days
                if age <= 1:
                    status = "pending"
                elif age <= 4 and rng.random() < 0.65:
                    status = "shipped"
                else:
                    status = "delivered" if rng.random() < 1 / (1 + np.exp(-logit)) else "returned"
                delivered_at = (ts + timedelta(days=max(1, int(round(cinfo["days"]))))).isoformat(sep=" ") \
                    if status == "delivered" else ""
                rows.append({
                    "order_id": f"DZ-{order_no}", "date": ts.isoformat(sep=" "), "status": status,
                    "customer_name": name, "phone": phone, "wilaya": wil, "commune": "", "courier": courier,
                    "delivery_type": "home", "product_sku": sku, "product_name": pname, "category": cat, "qty": 1,
                    "unit_price": unit, "unit_cost": cost, "shipping_fee": 600,
                    "shipping_cost": cinfo["home"] + (300 if region == "south" else 0),
                    "campaign": "Lookalike Buyers 3%", "source": "meta", "delivered_at": delivered_at,
                })

    orders = pd.DataFrame(rows)
    products = pd.DataFrame([{"sku": p[0], "name": p[1], "category": p[2], "price": p[3], "cost": p[4],
                              "stock": p[8]} for p in PRODUCTS])

    spend_rows = []
    for i in range(days):
        d = start + timedelta(days=i)
        for cname, info in CAMPAIGNS.items():
            if cname == "Ramadan Mega Sale" and _ramadan_factor(d) == 1.0:
                continue
            spend = info["spend"] * (0.75 + 0.5 * i / days) * rng.uniform(0.8, 1.2)
            cpm = rng.uniform(90, 160) if "Cheap" not in cname else rng.uniform(50, 80)
            impressions = int(spend / cpm * 1000)
            ctr = rng.uniform(0.012, 0.025) if "Cheap" not in cname else rng.uniform(0.03, 0.05)
            spend_rows.append({"date": d.isoformat(), "campaign": cname, "spend": round(spend, 2),
                               "impressions": impressions, "clicks": int(impressions * ctr), "platform": "meta"})
    ad_spend = pd.DataFrame(spend_rows)

    review_rows = []
    sku_risk = {p[0]: p[6] for p in PRODUCTS}
    for i in range(int(days * 1.3)):
        sku = PRODUCTS[int(rng.choice(len(PRODUCTS), p=prod_p))][0]
        p_pos = 1 / (1 + np.exp(-(0.9 + 1.5 * sku_risk[sku])))
        kind = "pos" if rng.random() < p_pos else ("neg" if rng.random() < 0.75 else "neu")
        rating = {"pos": rng.choice([4, 5]), "neg": rng.choice([1, 2]), "neu": 3}[kind]
        d = start + timedelta(days=int(rng.integers(0, days)))
        review_rows.append({"date": d.isoformat(), "sku": sku, "rating": int(rating),
                            "text": str(rng.choice(REVIEW_TEMPLATES[kind]))})
    reviews = pd.DataFrame(review_rows)
    return orders, products, ad_spend, reviews
