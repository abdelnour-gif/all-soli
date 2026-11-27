"""Business assistant: answers merchant questions in Arabic / Darija / French from the store's own data.

Two layers:
1. A deterministic engine (always on, offline): detects the intent of the question, runs the right
   analysis and writes the answer with the real numbers. Nothing is invented.
2. Optional LLM layer (when ANTHROPIC_API_KEY is set): Claude rewrites a richer answer, but only
   from the JSON facts computed in step 1, and is told to say so when the facts don't cover it.
"""
from __future__ import annotations

import json
import logging
import re

from ..analytics import core
from ..config import settings
from ..insights import DOW, generate as generate_insights, money, pct
from ..ml import delivery, forecasting, order_risk, pricing, segmentation, sentiment
from ..reference import _fold, normalize_wilaya, wilaya_name
from ..store_data import StoreData

log = logging.getLogger(__name__)

INTENTS: dict[str, list[str]] = {
    "forecast": ["توقع", "تتوقع", "التوقع", "الاسبوع القادم", "الأسبوع القادم", "غدا", "غداً", "المستقبل", "قداش نبيع",
                 "prevision", "prévision", "prevoir", "demain", "semaine prochaine", "forecast", "predict", "next week"],
    "restock": ["مخزون", "المخزون", "اعادة شراء", "إعادة شراء", "اعادة الشراء", "نفاد", "نشري", "نعاود نشري", "يخلص", "stock", "reappro", "réappro",
                "rupture", "restock", "reorder", "inventory"],
    "products": ["منتج", "المنتجات", "الأكثر مبيعا", "الاكثر مبيعا", "رابح", "الرابحة", "produit", "produits",
                 "meilleures ventes", "best seller", "top product", "products"],
    "wilayas": ["ولاية", "الولايات", "ولايات", "منطقة", "wilaya", "wilayas", "region", "région"],
    "delivery": ["توصيل", "شركة التوصيل", "شركات التوصيل", "الموصل", "livraison", "livreur", "transporteur",
                 "courier", "delivery", "shipping"],
    "returns": ["ارجاع", "إرجاع", "مرتجع", "رفض", "يرفض", "ترفض", "يترفض", "مرفوض", "الغاء", "إلغاء", "يلغى", "يتلغى",
                "يرجع", "يرجعو", "ما يستلمش", "retour", "retours", "refus",
                "annul", "return", "refused", "cancel", "risque", "risk", "خطر"],
    "ads": ["اعلان", "إعلان", "اعلانات", "الإعلانات", "حملة", "حملات", "فيسبوك", "تيك توك", "pub", "publicité",
            "campagne", "facebook", "meta", "tiktok", "roas", "ads", "campaign"],
    "timing": ["وقت", "متى", "أفضل وقت", "افضل وقت", "ساعة", "quand", "moment", "heure", "when", "best time"],
    "profit": ["ربح", "الربح", "أرباح", "ارباح", "صافي", "خسارة", "فايدة", "profit", "bénéfice", "benefice", "marge",
               "rentab", "net"],
    "pricing": ["سعر", "السعر", "الأسعار", "اسعار", "ثمن", "prix", "tarif", "price", "pricing"],
    "customers": ["زبون", "الزبائن", "زبائن", "عملاء", "العملاء", "وفي", "client", "clients", "fidèle", "customer"],
    "reviews": ["تعليق", "تعليقات", "آراء", "اراء", "رأي", "شكاوى", "شكوى", "avis", "commentaire", "plainte",
                "review", "complaint"],
    "sales": ["مبيعات", "المبيعات", "بعت", "طلبات", "الطلبات", "اليوم", "هذا الشهر", "ventes", "commandes",
              "aujourd", "ce mois", "chiffre", "sales", "orders", "today", "kpi"],
    "advice": ["نصيحة", "نصائح", "ماذا أفعل", "ماذا افعل", "واش ندير", "اقتراح", "conseil", "que faire", "recommand",
               "advice", "what should", "insight"],
}


# keywords match at the start of a word, optionally after Arabic clitics (و ف ب ل ال)
_KW = {w: re.compile(r"(?:^|\s)(?:و|ف|ب|ل|ك)?(?:ال)?" + re.escape(_fold(w)))
       for words in INTENTS.values() for w in words}


def detect_lang(text: str) -> str:
    return "ar" if re.search(r"[؀-ۿ]", text) else "fr"


def detect_intents(text: str) -> list[str]:
    t = " " + re.sub(r"[^\w\s%]", " ", _fold(text)) + " "
    scores = {}
    for intent, words in INTENTS.items():
        s = sum(1 for w in words if _KW[w].search(t))
        if s:
            scores[intent] = s
    # specific questions beat generic ones when the keyword scores tie
    specific = ["reviews", "returns", "pricing", "timing", "restock", "forecast", "delivery", "ads", "profit",
                "wilayas", "customers", "products", "sales", "advice"]
    order = sorted(scores, key=lambda k: (-scores[k], specific.index(k)))
    # "best time for an ad" is timing, not ads in general
    if "timing" in order and "ads" in order:
        order.remove("ads")
    if "restock" in order and "products" in order:
        order.remove("products")
    if "ads" in order and "customers" in order:
        order.remove("customers")  # "which ads bring real customers" is about ads
    return order[:2] or ["advice"]


def _days_in(text: str) -> int:
    t = _fold(text)
    if any(w in t for w in ["اليوم", "aujourd", "today"]):
        return 1
    if any(w in t for w in ["اسبوع", "semaine", "week", "7"]):
        return 7
    if any(w in t for w in ["3 اشهر", "ثلاث", "trimestre", "90", "quarter"]):
        return 90
    if any(w in t for w in ["سنه", "عام", "annee", "année", "year", "365"]):
        return 365
    return 30


class Answer:
    def __init__(self, lang: str):
        self.lang = lang
        self.lines: list[str] = []
        self.table: dict | None = None
        self.facts: dict = {}

    def t(self, ar: str, fr: str) -> str:
        return ar if self.lang == "ar" else fr

    def add(self, ar: str, fr: str) -> None:
        self.lines.append(self.t(ar, fr))


def _sales(d: StoreData, a: Answer, q: str) -> None:
    days = _days_in(q)
    k = core.kpis(d, days)
    c, ch = k["current"], k["change"]
    period = {1: a.t("اليوم", "aujourd'hui"), 7: a.t("آخر 7 أيام", "les 7 derniers jours"),
              30: a.t("آخر 30 يوماً", "les 30 derniers jours"), 90: a.t("آخر 3 أشهر", "les 3 derniers mois"),
              365: a.t("آخر سنة", "la dernière année")}[days]
    trend = ch.get("orders")
    a.add(f"خلال {period}: {c['orders']} طلب بقيمة {money(c['gross_sales'], 'ar')}"
          + (f" ({'+' if trend >= 0 else ''}{trend * 100:.0f}% مقارنة بالفترة السابقة)" if trend is not None else "") + ".",
          f"Sur {period} : {c['orders']} commandes pour {money(c['gross_sales'], 'fr')}"
          + (f" ({'+' if trend >= 0 else ''}{trend * 100:.0f}% vs période précédente)" if trend is not None else "") + ".")
    a.add(f"المُسلّم: {c['delivered_orders']} طلب ({money(c['delivered_revenue'], 'ar')})، المرتجع: {c['returned_orders']}، الملغى: {c['cancelled_orders']}، قيد المعالجة: {c['in_progress']}. نسبة التسليم {pct(c['delivery_rate'])}.",
          f"Livrées : {c['delivered_orders']} ({money(c['delivered_revenue'], 'fr')}), retours : {c['returned_orders']}, annulées : {c['cancelled_orders']}, en cours : {c['in_progress']}. Taux de livraison {pct(c['delivery_rate'])}.")
    a.add(f"الربح الصافي بعد التكاليف والإعلانات: {money(c['net_profit'], 'ar')}. متوسط قيمة الطلب {money(c['aov'], 'ar')}.",
          f"Profit net après coûts et publicité : {money(c['net_profit'], 'fr')}. Panier moyen {money(c['aov'], 'fr')}.")
    a.facts["kpis"] = {"period_days": days, **c, "change": ch}


def _forecast(d: StoreData, a: Answer, q: str) -> None:
    fc = forecasting.store_forecast(d, horizon=7)
    f0 = fc["forecast"][0]
    a.add(f"غداً أتوقع حوالي {f0['value']:.0f} طلب (المجال المرجّح {f0['lower']:.0f}–{f0['upper']:.0f}).",
          f"Demain je prévois environ {f0['value']:.0f} commandes (intervalle probable {f0['lower']:.0f}–{f0['upper']:.0f}).")
    a.add(f"خلال 7 أيام: {fc['total']:.0f} طلب، منها {fc.get('expected_delivered_orders', 0):.0f} مُسلّم تقريباً، بمبيعات {money(fc.get('expected_sales', 0), 'ar')}.",
          f"Sur 7 jours : {fc['total']:.0f} commandes, dont ~{fc.get('expected_delivered_orders', 0):.0f} livrées, pour {money(fc.get('expected_sales', 0), 'fr')}.")
    a.add(f"النموذج: {fc['model']} — دقته في اختبار الأسابيع الأخيرة {pct(fc.get('accuracy'))}"
          + (f"، أفضل من النموذج البسيط بـ {pct(fc['improvement_vs_naive'])}" if fc.get("improvement_vs_naive", 0) > 0 else "") + ".",
          f"Modèle : {fc['model']} — précision en backtest {pct(fc.get('accuracy'))}"
          + (f", {pct(fc['improvement_vs_naive'])} meilleur que le modèle naïf" if fc.get("improvement_vs_naive", 0) > 0 else "") + ".")
    top = forecasting.product_forecasts(d, horizon=7)[:5]
    a.table = {"columns": [a.t("المنتج", "Produit"), a.t("متوقع 7 أيام", "Prévu 7 j"), a.t("المخزون", "Stock")],
               "rows": [[p["name"], f"{p['forecast_units']:.0f}", "—" if p["stock"] is None else p["stock"]] for p in top]}
    a.facts["forecast"] = {k: fc[k] for k in ("model", "total", "accuracy", "expected_delivery_rate")} | {"daily": fc["forecast"]}
    a.facts["product_forecast_7d"] = [{k: p[k] for k in ("name", "forecast_units", "stock", "days_of_cover")} for p in top]


def _restock(d: StoreData, a: Answer, q: str) -> None:
    pf = forecasting.product_forecasts(d, horizon=14)
    urgent = [p for p in pf if p["stock_status"] in ("out", "critical", "low")]
    if not urgent:
        a.add("المخزون يكفي لكل المنتجات خلال الأسبوعين القادمين حسب التوقعات.",
              "Le stock suffit pour tous les produits sur les deux prochaines semaines.")
    else:
        a.add(f"{len(urgent)} منتج يحتاج إعادة شراء (حسب توقع الطلب لـ 14 يوماً + 7 أيام مدة التوريد):",
              f"{len(urgent)} produits à réapprovisionner (prévision 14 jours + 7 jours de délai fournisseur) :")
        for p in urgent[:6]:
            cover = "0" if p["stock_status"] == "out" else f"{p['days_of_cover']:.1f}"
            a.add(f"• {p['name']}: المخزون {p['stock']} يكفي {cover} يوم — اطلب {p['reorder_qty']} وحدة.",
                  f"• {p['name']} : stock {p['stock']}, couvre {cover} jours — commander {p['reorder_qty']} unités.")
    a.facts["restock"] = [{k: p[k] for k in ("name", "stock", "daily_rate", "days_of_cover", "reorder_qty", "stock_status")} for p in pf]


def _products(d: StoreData, a: Answer, q: str) -> None:
    rows = core.product_stats(d, _days_in(q))[:6]
    if not rows:
        a.add("لا توجد مبيعات في هذه الفترة.", "Aucune vente sur cette période.")
        return
    best = max(rows, key=lambda r: r["gross_margin"])
    a.add(f"الأكثر مبيعاً: {rows[0]['name']} ({money(rows[0]['sales'], 'ar')}). الأكثر ربحاً بعد التسليم: {best['name']} (هامش {money(best['gross_margin'], 'ar')}).",
          f"Meilleure vente : {rows[0]['name']} ({money(rows[0]['sales'], 'fr')}). Plus rentable après livraison : {best['name']} (marge {money(best['gross_margin'], 'fr')}).")
    a.table = {"columns": [a.t("المنتج", "Produit"), a.t("المبيعات", "Ventes"), a.t("نسبة التسليم", "Livraison"), a.t("الاتجاه", "Tendance")],
               "rows": [[r["name"], money(r["sales"], a.lang), pct(r["delivery_rate"]),
                         "—" if r["trend"] is None else f"{r['trend'] * 100:+.0f}%"] for r in rows]}
    a.facts["products"] = rows


def _wilayas(d: StoreData, a: Answer, q: str) -> None:
    rows = core.wilaya_stats(d, 90, a.lang)
    if not rows:
        a.add("لا توجد بيانات ولايات.", "Pas de données par wilaya.")
        return
    top = rows[:5]
    worst = sorted([r for r in rows if r["orders"] >= 30 and r["delivery_rate"] is not None], key=lambda r: r["delivery_rate"])[:3]
    a.add("أكثر الولايات طلباً (آخر 90 يوماً): " + "، ".join(f"{r['name']} {pct(r['share'])}" for r in top) + ".",
          "Wilayas les plus actives (90 jours) : " + ", ".join(f"{r['name']} {pct(r['share'])}" for r in top) + ".")
    if worst:
        a.add("أضعف نسب التسليم: " + "، ".join(f"{r['name']} {pct(r['delivery_rate'])}" for r in worst) + ".",
              "Taux de livraison les plus faibles : " + ", ".join(f"{r['name']} {pct(r['delivery_rate'])}" for r in worst) + ".")
    a.table = {"columns": [a.t("الولاية", "Wilaya"), a.t("الطلبات", "Commandes"), a.t("التسليم", "Livraison"), a.t("الربح", "Profit")],
               "rows": [[r["name"], r["orders"], pct(r["delivery_rate"]), money(r["profit"], a.lang)] for r in rows[:10]]}
    a.facts["wilayas"] = rows[:15]


def _delivery(d: StoreData, a: Answer, q: str) -> None:
    w = normalize_wilaya(q) if re.search(r"\D", q) else None
    s = delivery.summary(d, a.lang)
    if w:
        rec = next((r for r in s["recommendations"] if r["wilaya"] == w), None)
        if rec and rec["best"]["courier"] == rec["current"]["courier"]:
            a.add(f"في {rec['name']}: أنت تستعمل الأفضل حالياً — {rec['best']['courier']} (نسبة تسليم {pct(rec['best']['rate'])}، {rec['best']['n']} طلب، {rec['best']['days'] or 0:.1f} يوم).",
                  f"À {wilaya_name(w, 'fr')} : vous utilisez déjà le meilleur — {rec['best']['courier']} ({pct(rec['best']['rate'])} livrées, {rec['best']['n']} cmd, {rec['best']['days'] or 0:.1f} j).")
            a.facts["wilaya_recommendation"] = rec
        elif rec:
            a.add(f"في {rec['name']}: أنصح بـ {rec['best']['courier']} (نسبة تسليم {pct(rec['best']['rate'])}، {rec['best']['n']} طلب، {rec['best']['days'] or 0:.1f} يوم) "
                  f"مقابل {rec['current']['courier']} المستعمل حالياً ({pct(rec['current']['rate'])}).",
                  f"À {wilaya_name(w, 'fr')} : je recommande {rec['best']['courier']} ({pct(rec['best']['rate'])} livrées, {rec['best']['n']} cmd, {rec['best']['days'] or 0:.1f} j) "
                  f"contre {rec['current']['courier']} utilisé aujourd'hui ({pct(rec['current']['rate'])}).")
            a.facts["wilaya_recommendation"] = rec
    a.add("أداء شركات التوصيل (آخر 6 أشهر): " + "، ".join(f"{c['courier']} {pct(c['delivery_rate'])}" for c in s["couriers"]) + ".",
          "Performance des transporteurs (6 mois) : " + ", ".join(f"{c['courier']} {pct(c['delivery_rate'])}" for c in s["couriers"]) + ".")
    if s["switch_count"]:
        a.add(f"تغيير شركة التوصيل في {s['switch_count']} ولاية قد يضيف حوالي {money(s['potential_monthly_gain'], 'ar')} شهرياً.",
              f"Changer de transporteur dans {s['switch_count']} wilayas pourrait rapporter ~{money(s['potential_monthly_gain'], 'fr')} par mois.")
    a.table = {"columns": [a.t("الولاية", "Wilaya"), a.t("الحالية", "Actuel"), a.t("المقترحة", "Recommandé"), a.t("ربح/طلب", "Gain/cmd")],
               "rows": [[r["name"], f"{r['current']['courier']} {pct(r['current']['rate'])}", f"{r['best']['courier']} {pct(r['best']['rate'])}",
                         money(r["gain_per_order"], a.lang)] for r in s["recommendations"] if r["switch"]][:8]}
    a.facts["couriers"] = s["couriers"]
    a.facts["switches"] = [r for r in s["recommendations"] if r["switch"]][:10]


def _returns(d: StoreData, a: Answer, q: str) -> None:
    r = order_risk.score_open_orders(d)
    c = core.kpis(d, 30)["current"]
    a.add(f"خلال 30 يوماً: {c['returned_orders']} مرتجع و {c['cancelled_orders']} ملغى، أي نسبة تسليم {pct(c['delivery_rate'])}.",
          f"Sur 30 jours : {c['returned_orders']} retours et {c['cancelled_orders']} annulations, soit {pct(c['delivery_rate'])} de livraison.")
    if r.get("available") and r["orders"]:
        high = [o for o in r["orders"] if o["level"] == "high"]
        a.add(f"من {r['open_orders']} طلب مفتوح، أتوقع رفض/إرجاع حوالي {r['expected_failures']:.0f}. {len(high)} طلب خطره مرتفع.",
              f"Sur {r['open_orders']} commandes ouvertes, ~{r['expected_failures']:.0f} refus/retours attendus. {len(high)} à risque élevé.")
        imp = r.get("importance", [])[:4]
        if imp:
            names = {"total": a.t("قيمة الطلب", "montant"), "campaign_c": a.t("الحملة الإعلانية", "campagne"),
                     "night": a.t("الطلب ليلاً", "commande de nuit"), "is_new": a.t("زبون جديد", "nouveau client"),
                     "delivery_type": a.t("نوع التوصيل", "type de livraison"), "prev_fail_rate": a.t("سوابق الزبون", "historique client"),
                     "courier": a.t("شركة التوصيل", "transporteur"), "main_sku": a.t("المنتج", "produit"),
                     "wilaya_c": a.t("الولاية", "wilaya"), "region": a.t("المنطقة", "région")}
            a.add("أهم أسباب الرفض حسب النموذج: " + "، ".join(names.get(i["feature"], i["feature"]) for i in imp) + ".",
                  "Principaux facteurs de refus selon le modèle : " + ", ".join(names.get(i["feature"], i["feature"]) for i in imp) + ".")
        a.table = {"columns": [a.t("الطلب", "Commande"), a.t("الخطر", "Risque"), a.t("الولاية", "Wilaya"), a.t("الإجراء", "Action")],
                   "rows": [[o["external_id"], pct(o["risk"]), wilaya_name(o["wilaya"], a.lang), o["action"]] for o in r["orders"][:8]]}
        a.facts["risk"] = {"open": r["open_orders"], "expected_failures": r["expected_failures"], "importance": imp,
                           "top_orders": r["orders"][:8], "model_metrics": r.get("metrics")}
    hs = delivery.return_hotspots(d, lang=a.lang)[:3]
    if hs:
        a.add("نقاط الإرجاع الساخنة: " + "، ".join(f"{h['sku']} في {h['name']} ({pct(h['recent_rate'])})" for h in hs) + ".",
              "Points chauds de retours : " + ", ".join(f"{h['sku']} à {wilaya_name(h['wilaya'], 'fr')} ({pct(h['recent_rate'])})" for h in hs) + ".")
        a.facts["hotspots"] = hs


def _ads(d: StoreData, a: Answer, q: str) -> None:
    ads = [x for x in core.ad_stats(d, _days_in(q)) if x["spend"] > 0]
    if not ads:
        a.add("لا توجد بيانات إنفاق إعلاني. استورد ملف Meta Ads من صفحة البيانات.",
              "Aucune donnée publicitaire. Importez l'export Meta Ads depuis la page Données.")
        return
    best = ads[0]
    worst = min(ads, key=lambda x: x["real_roas"] or 0)
    a.add(f"أفضل حملة: «{best['campaign']}» — ربح صافي {money(best['net_profit'], 'ar')}، نسبة تسليم {pct(best['delivery_rate'])}، تكلفة الطلب المسلّم {money(best['cost_per_delivered'], 'ar')}.",
          f"Meilleure campagne : « {best['campaign']} » — profit net {money(best['net_profit'], 'fr')}, livraison {pct(best['delivery_rate'])}, coût par livraison {money(best['cost_per_delivered'], 'fr')}.")
    if worst is not best:
        a.add(f"أضعف حملة: «{worst['campaign']}» — العائد الحقيقي {worst['real_roas'] or 0:.1f}× فقط ونسبة تسليم {pct(worst['delivery_rate'])}؛ كثير من طلباتها لا تُسلّم.",
              f"Campagne la plus faible : « {worst['campaign']} » — ROAS réel {worst['real_roas'] or 0:.1f}× et {pct(worst['delivery_rate'])} de livraison ; beaucoup de commandes non livrées.")
    a.add("ملاحظة: العائد الحقيقي يحسب فقط الطلبات المُسلّمة فعلاً، وليس كل الطلبات.",
          "Note : le ROAS réel ne compte que les commandes réellement livrées.")
    a.table = {"columns": [a.t("الحملة", "Campagne"), a.t("الإنفاق", "Dépense"), a.t("الطلبات", "Cmd"), a.t("التسليم", "Livr."), a.t("العائد الحقيقي", "ROAS réel"), a.t("الربح", "Profit")],
               "rows": [[x["campaign"], money(x["spend"], a.lang), x["orders"], pct(x["delivery_rate"]),
                         f"{x['real_roas'] or 0:.1f}×", money(x["net_profit"], a.lang)] for x in ads]}
    a.facts["ads"] = ads


def _timing(d: StoreData, a: Answer, q: str) -> None:
    tm = core.timing(d)
    if not tm["best_slots"]:
        a.add("لا توجد بيانات كافية.", "Pas assez de données.")
        return
    slots = tm["best_slots"][:3]
    a.add("أفضل الفترات (طلبات مُسلّمة أكثر): " + "، ".join(f"{DOW['ar'][s['dow']]} {s['start_hour']}:00–{s['end_hour']}:00" for s in slots) + ".",
          "Meilleurs créneaux (plus de commandes livrées) : " + ", ".join(f"{DOW['fr'][s['dow']]} {s['start_hour']}h–{s['end_hour']}h" for s in slots) + ".")
    by = sorted(tm["by_dow"], key=lambda r: -r["orders_per_week"])
    a.add(f"أقوى يوم: {DOW['ar'][by[0]['dow']]}، وأضعف يوم: {DOW['ar'][by[-1]['dow']]}. أطلق الحملة قبل الذروة بساعتين ليأخذ الإعلان وقته في التعلّم.",
          f"Jour le plus fort : {DOW['fr'][by[0]['dow']]}, le plus faible : {DOW['fr'][by[-1]['dow']]}. Lancez la campagne deux heures avant le pic.")
    a.facts["timing"] = {"best_slots": slots, "by_dow": tm["by_dow"]}


def _profit(d: StoreData, a: Answer, q: str) -> None:
    days = _days_in(q)
    w = core.profit_waterfall(d, days)
    s = {x["key"]: x["value"] for x in w["steps"]}
    a.add(f"الربح الصافي الحقيقي ({days} يوم): {money(w['net_profit'], 'ar')} (هامش {pct(w['margin'])} من المبيعات المُسلّمة).",
          f"Profit net réel ({days} jours) : {money(w['net_profit'], 'fr')} (marge {pct(w['margin'])} des ventes livrées).")
    a.add(f"المبيعات المسلّمة {money(s['delivered_sales'], 'ar')} + رسوم التوصيل المحصّلة {money(s['shipping_collected'], 'ar')} − تكلفة السلع {money(-s['cogs'], 'ar')} − التوصيل {money(-s['shipping_delivered'], 'ar')} − تكلفة المرتجعات {money(-s['returns_cost'], 'ar')} − الإعلانات {money(-s['ad_spend'], 'ar')}.",
          f"Ventes livrées {money(s['delivered_sales'], 'fr')} + frais de port encaissés {money(s['shipping_collected'], 'fr')} − coût marchandises {money(-s['cogs'], 'fr')} − livraison {money(-s['shipping_delivered'], 'fr')} − retours {money(-s['returns_cost'], 'fr')} − publicité {money(-s['ad_spend'], 'fr')}.")
    a.add(f"المرتجعات كلّفتك {money(w['returns_cost'], 'ar')}، وضاعت مبيعات بقيمة {money(w['lost_sales_from_failed'], 'ar')} بسبب الطلبات غير المُسلّمة.",
          f"Les retours vous ont coûté {money(w['returns_cost'], 'fr')}, et {money(w['lost_sales_from_failed'], 'fr')} de ventes ont été perdues.")
    a.facts["profit"] = w


def _pricing(d: StoreData, a: Answer, q: str) -> None:
    rows = pricing.recommend_prices(d)
    ok = [r for r in rows if r.get("status") == "ok"]
    if not ok:
        a.add("لا يمكن اقتراح سعر بثقة: لم تتغير الأسعار بما يكفي في البيانات (نحتاج تخفيضات أو تجارب أسعار سابقة).",
              "Impossible de recommander un prix avec confiance : les prix n'ont pas assez varié (il faut des promotions passées).")
    for r in ok[:4]:
        a.add(f"• {r['name']}: السعر الحالي {money(r['price'], 'ar')} ← المقترح {money(r['recommended_price'], 'ar')} (مرونة {r['elasticity']:.2f}، ربح إضافي متوقع {money(r['monthly_gain'], 'ar')}/شهر).",
              f"• {r['name']} : prix actuel {money(r['price'], 'fr')} → recommandé {money(r['recommended_price'], 'fr')} (élasticité {r['elasticity']:.2f}, gain attendu {money(r['monthly_gain'], 'fr')}/mois).")
    nos = [r for r in rows if r.get("status") != "ok"]
    if nos:
        a.add("منتجات بدون دليل كافٍ لتغيير السعر: " + "، ".join(r["name"] for r in nos[:5]) + ".",
              "Produits sans preuve suffisante pour changer le prix : " + ", ".join(r["name"] for r in nos[:5]) + ".")
    a.facts["pricing"] = rows


def _customers(d: StoreData, a: Answer, q: str) -> None:
    s = segmentation.segment(d)
    if not s.get("available"):
        a.add("عدد الزبائن غير كافٍ للتحليل بعد.", "Pas encore assez de clients pour l'analyse.")
        return
    names = {"champions": a.t("الأبطال", "Champions"), "loyal": a.t("الأوفياء", "Fidèles"),
             "promising": a.t("واعدون", "Prometteurs"), "new": a.t("جدد", "Nouveaux"),
             "at_risk": a.t("مهددون بالمغادرة", "À risque"), "lost": a.t("خاملون", "Perdus"),
             "refusers": a.t("يرفضون الطرود", "Refuseurs")}
    a.add(f"لديك {s['total_customers']} زبون؛ {pct(s['repeat_rate'])} ممن استلموا طلباً اشتروا مرة ثانية.",
          f"Vous avez {s['total_customers']} clients ; {pct(s['repeat_rate'])} des clients livrés ont racheté.")
    for g in s["segments"][:5]:
        a.add(f"• {names.get(g['segment'], g['segment'])}: {g['customers']} زبون، {pct(g['revenue_share'])} من الإيرادات.",
              f"• {names.get(g['segment'], g['segment'])} : {g['customers']} clients, {pct(g['revenue_share'])} du CA.")
    if s["blacklist"]:
        a.add(f"{len(s['blacklist'])} رقم هاتف رفض طلبين أو أكثر دون أي استلام — اطلب منهم عربوناً.",
              f"{len(s['blacklist'])} numéros ont refusé 2 colis ou plus sans jamais recevoir — demandez un acompte.")
    a.facts["segments"] = s["segments"]


def _reviews(d: StoreData, a: Answer, q: str) -> None:
    s = sentiment.summary(d)
    if not s.get("available"):
        a.add("لا توجد تعليقات. استورد ملف التعليقات من صفحة البيانات.", "Aucun avis. Importez vos avis depuis la page Données.")
        return
    dist = s["distribution"]
    total = max(s["total"], 1)
    a.add(f"{s['total']} تعليق: {pct(dist.get('positive', 0) / total)} إيجابي، {pct(dist.get('negative', 0) / total)} سلبي.",
          f"{s['total']} avis : {pct(dist.get('positive', 0) / total)} positifs, {pct(dist.get('negative', 0) / total)} négatifs.")
    topics = {"delivery": a.t("التوصيل", "livraison"), "quality": a.t("الجودة", "qualité"), "price": a.t("السعر", "prix"),
              "size": a.t("المقاس", "taille"), "service": a.t("الخدمة", "service")}
    if s["complaint_topics"]:
        a.add("مواضيع الشكاوى: " + "، ".join(f"{topics.get(k, k)} ({v})" for k, v in s["complaint_topics"].items()) + ".",
              "Sujets des plaintes : " + ", ".join(f"{topics.get(k, k)} ({v})" for k, v in s["complaint_topics"].items()) + ".")
    worst = s["products"][:3]
    if worst:
        a.add("المنتجات الأكثر انتقاداً: " + "، ".join(f"{p['name']} ({pct(p['negative'])})" for p in worst) + ".",
              "Produits les plus critiqués : " + ", ".join(f"{p['name']} ({pct(p['negative'])})" for p in worst) + ".")
    a.facts["reviews"] = {k: s[k] for k in ("total", "distribution", "complaint_topics")} | {"products": worst}


def _advice(d: StoreData, a: Answer, q: str) -> None:
    ins = generate_insights(d, a.lang)[:5]
    if not ins:
        a.add("لا توجد بيانات كافية بعد. ابدأ باستيراد ملف الطلبات.", "Pas encore assez de données. Commencez par importer vos commandes.")
        return
    a.add("أهم ما أنصحك به الآن:", "Mes recommandations prioritaires :")
    for i in ins:
        a.add(f"• {i['title']} — {i['action']}", f"• {i['title']} — {i['action']}")
    a.facts["insights"] = [{k: i[k] for k in ("title", "body", "action", "impact", "severity")} for i in ins]


HANDLERS = {"sales": _sales, "forecast": _forecast, "restock": _restock, "products": _products, "wilayas": _wilayas,
            "delivery": _delivery, "returns": _returns, "ads": _ads, "timing": _timing, "profit": _profit,
            "pricing": _pricing, "customers": _customers, "reviews": _reviews, "advice": _advice}

SUGGESTIONS = {
    "ar": ["كم بعت هذا الأسبوع؟", "ما توقع الطلبات للأسبوع القادم؟", "ما المنتجات التي يجب إعادة شرائها؟",
           "ما أفضل شركة توصيل في بسكرة؟", "ما الإعلانات التي تجلب زبائن حقيقيين؟", "كم طلباً قد يُرفض؟",
           "ما الربح الصافي هذا الشهر؟", "متى أطلق حملة إعلانية؟", "ما السعر الأفضل لمنتجاتي؟"],
    "fr": ["Combien j'ai vendu cette semaine ?", "Quelle prévision pour la semaine prochaine ?", "Quels produits réapprovisionner ?",
           "Quel transporteur à Biskra ?", "Quelles pubs ramènent de vrais clients ?", "Combien de commandes risquent d'être refusées ?",
           "Quel est mon bénéfice net ce mois ?", "Quand lancer une campagne ?", "Quel est le meilleur prix ?"],
}


def answer(data: StoreData, question: str, lang: str | None = None, allowed: set[str] | None = None,
           history: list[dict] | None = None) -> dict:
    question = (question or "").strip()[:1000]
    lang = lang if lang in ("ar", "fr") else detect_lang(question)
    a = Answer(lang)
    if data.orders.empty:
        a.add("لا توجد بيانات بعد. ابدأ باستيراد ملف الطلبات (CSV أو Excel) من صفحة «البيانات».",
              "Aucune donnée. Commencez par importer vos commandes (CSV ou Excel) depuis la page « Données ».")
        return {"answer": "\n".join(a.lines), "intents": [], "lang": lang, "table": None, "source": "engine",
                "suggestions": SUGGESTIONS[lang][:4]}
    intents = detect_intents(question)
    for it in intents:
        try:
            HANDLERS[it](data, a, question)
        except Exception:  # an analysis failing must not kill the whole answer
            log.exception("assistant handler %s failed", it)
            a.add("تعذّر حساب جزء من الإجابة.", "Une partie de la réponse n'a pas pu être calculée.")
    text = "\n".join(a.lines)
    source = "engine"
    if settings.anthropic_api_key and question:
        llm = _llm_answer(question, lang, a.facts, text, history or [])
        if llm:
            text, source = llm, "llm"
    return {"answer": text, "intents": intents, "lang": lang, "table": a.table, "source": source,
            "suggestions": [s for s in SUGGESTIONS[lang] if s != question][:4]}


SYSTEM_PROMPT = """You are the business assistant of DZ Intelligence, an analytics platform for Algerian e-commerce stores
that sell mostly with cash on delivery. You answer the store owner's question using ONLY the JSON facts provided,
which were computed from the store's real data by the platform's analytics and machine-learning models.

Rules:
- Answer in the language of the question: Modern Standard Arabic if the question is in Arabic or Darija, French otherwise.
- Use the exact numbers from the facts. Never invent numbers, products, wilayas or couriers.
- If the facts do not contain what is needed, say so briefly and suggest which data to import.
- Money is in Algerian dinars (DZD; "دج" in Arabic, "DA" in French).
- Be concise and practical: the direct answer first, then 1-3 concrete actions. Plain text, short lines, no markdown tables.
- A "delivered" order is the only one that brings money; returned orders cost shipping plus a return fee."""


def _llm_answer(question: str, lang: str, facts: dict, draft: str, history: list[dict]) -> str | None:
    try:
        import anthropic
    except ImportError:
        return None
    try:
        client = anthropic.Anthropic(api_key=settings.anthropic_api_key, timeout=60.0, max_retries=2)
        msgs = []
        for h in history[-6:]:
            if h.get("role") in ("user", "assistant") and h.get("content"):
                msgs.append({"role": h["role"], "content": str(h["content"])[:2000]})
        facts_json = json.dumps(facts, ensure_ascii=False, default=str)[:60000]
        msgs.append({"role": "user", "content":
                     f"<facts>\n{facts_json}\n</facts>\n<draft_answer>\n{draft}\n</draft_answer>\n\nQuestion: {question}"})
        resp = client.beta.messages.create(
            model=settings.anthropic_model, max_tokens=2000, system=SYSTEM_PROMPT, messages=msgs,
            output_config={"effort": "low"},
            betas=["server-side-fallback-2026-07-01"], fallbacks="default",
        )
        if resp.stop_reason == "refusal":
            return None
        text = "".join(b.text for b in resp.content if b.type == "text").strip()
        return text or None
    except Exception:
        log.exception("LLM call failed; using the deterministic answer")
        return None
