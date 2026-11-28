"""AI Decision Agent: turns model outputs into prioritised, explained business actions.

Every insight carries: severity, the module it comes from, a short title, the evidence (numbers
the merchant can check), a concrete action, and an estimated impact in DZD when we can compute it.
Text is produced in Arabic or French.
"""
from __future__ import annotations

import logging

import pandas as pd

from .analytics import core
from .ml import anomaly, delivery, forecasting, order_risk, pricing, recommend, segmentation, sentiment
from .reference import wilaya_name
from .store_data import StoreData

DOW = {"ar": ["الاثنين", "الثلاثاء", "الأربعاء", "الخميس", "الجمعة", "السبت", "الأحد"],
       "fr": ["lundi", "mardi", "mercredi", "jeudi", "vendredi", "samedi", "dimanche"]}
log = logging.getLogger(__name__)
SEVERITY_RANK = {"critical": 0, "warning": 1, "opportunity": 2, "info": 3}


def money(v: float, lang: str = "ar") -> str:
    v = float(v or 0)
    s = f"{abs(v):,.0f}"
    if lang == "fr":
        s = s.replace(",", " ")
        return f"{'-' if v < 0 else ''}{s} DA"
    return f"{'-' if v < 0 else ''}{s} دج"


def pct(v: float | None) -> str:
    return "—" if v is None else f"{v * 100:.0f}%"


def _t(lang: str, ar: str, fr: str) -> str:
    return ar if lang == "ar" else fr


def _ins(kind, severity, module, title, body, action, impact=None, data=None) -> dict:
    return {"kind": kind, "severity": severity, "module": module, "title": title, "body": body, "action": action,
            "impact": impact, "data": data or {}}


def generate(data: StoreData, lang: str = "ar", features: set[str] | None = None) -> list[dict]:
    """features: modules allowed by the store's plan (None = all)."""
    key = ("insights", lang, tuple(sorted(features)) if features is not None else None)
    if key in data.cache:
        return data.cache[key]
    out = _generate(data, lang, features)
    data.cache[key] = out
    return out


def _generate(data: StoreData, lang: str, features: set[str] | None) -> list[dict]:
    allow = (lambda m: True) if features is None else (lambda m: m in features)
    out: list[dict] = []
    if data.orders.empty:
        return out

    # 1. Forecast ---------------------------------------------------------------------------------
    try:
        if allow("forecast"):
            fc = forecasting.store_forecast(data, horizon=7)
            tomorrow = fc["forecast"][0] if fc["forecast"] else None
            if tomorrow:
                out.append(_ins(
                    "forecast", "info", "forecast",
                    _t(lang, f"توقع الأسبوع القادم: {fc['total']:.0f} طلب", f"Prévision 7 jours : {fc['total']:.0f} commandes"),
                    _t(lang,
                       f"غداً حوالي {tomorrow['value']:.0f} طلب (بين {tomorrow['lower']:.0f} و {tomorrow['upper']:.0f}). "
                       f"مع نسبة التسليم الحالية {pct(fc['expected_delivery_rate'])} نتوقع {fc.get('expected_delivered_orders', 0):.0f} طلباً مُسلّماً "
                       f"ومبيعات بحوالي {money(fc.get('expected_sales', 0), lang)}. النموذج المختار: {fc['model']} (دقة {pct(fc.get('accuracy'))} في الاختبار على الأسابيع الأخيرة).",
                       f"Demain environ {tomorrow['value']:.0f} commandes (entre {tomorrow['lower']:.0f} et {tomorrow['upper']:.0f}). "
                       f"Avec le taux de livraison actuel ({pct(fc['expected_delivery_rate'])}), ~{fc.get('expected_delivered_orders', 0):.0f} commandes livrées "
                       f"et ~{money(fc.get('expected_sales', 0), lang)} de ventes. Modèle retenu : {fc['model']} (précision {pct(fc.get('accuracy'))} en backtest)."),
                    _t(lang, "جهّز فريق التأكيد والمخزون لهذا الحجم.", "Préparez l'équipe de confirmation et le stock pour ce volume."),
                    data={"model": fc["model"], "accuracy": fc.get("accuracy")}))

    except Exception:  # one failing analysis must never break the whole list
        log.exception("insight section failed: %s", '# 1. Forecast ---------------------------------------------------------------------------------')

    # 2. Stock ------------------------------------------------------------------------------------
    try:
        if allow("forecast"):
            for p in forecasting.product_forecasts(data, horizon=14):
                if p["stock_status"] not in ("out", "critical"):
                    continue
                mom = p["momentum"]
                trend = _t(lang, f" والطلب عليه ارتفع {pct(mom)} خلال آخر 7 أيام", f", demande en hausse de {pct(mom)} sur 7 jours") \
                    if mom and mom > 0.1 else ""
                if p["stock_status"] == "out":
                    title = _t(lang, f"نفاد المخزون: {p['name']}", f"Rupture de stock : {p['name']}")
                    body = _t(lang, f"المخزون 0 بينما نتوقع بيع {p['forecast_units']:.0f} وحدة خلال 14 يوماً{trend}.",
                              f"Stock à 0 alors que {p['forecast_units']:.0f} unités sont prévues sur 14 jours{trend}.")
                    sev = "critical"
                else:
                    title = _t(lang, f"أعد شراء {p['name']}", f"Réapprovisionner {p['name']}")
                    body = _t(lang, f"المخزون ({p['stock']}) يكفي {p['days_of_cover']:.1f} يوم فقط حسب التوقع ({p['daily_rate']:.1f} وحدة/يوم){trend}.",
                              f"Le stock ({p['stock']}) couvre seulement {p['days_of_cover']:.1f} jours ({p['daily_rate']:.1f} unités/jour){trend}.")
                    sev = "warning"
                price = float(data.products.set_index("sku").loc[p["sku"], "price"]) if p["sku"] in set(data.products["sku"]) else 0
                out.append(_ins("stock", sev, "products", title, body,
                                _t(lang, f"اطلب {p['reorder_qty']} وحدة الآن (تغطية مدة التوريد + أسبوعين).",
                                   f"Commandez {p['reorder_qty']} unités maintenant (délai fournisseur + 2 semaines)."),
                                impact=p["forecast_units"] * price * 0.3, data={"sku": p["sku"], "reorder_qty": p["reorder_qty"]}))

    except Exception:  # one failing analysis must never break the whole list
        log.exception("insight section failed: %s", '# 2. Stock ------------------------------------------------------------------------------------')

    # 3. Courier switches -------------------------------------------------------------------------
    try:
        if allow("delivery"):
            for r in [r for r in delivery.recommendations(data, lang=lang) if r["switch"]][:3]:
                out.append(_ins(
                    "courier", "opportunity", "delivery",
                    _t(lang, f"{r['name']}: استعمل {r['best']['courier']} بدل {r['current']['courier']}",
                       f"{wilaya_name(r['wilaya'], 'fr')} : utilisez {r['best']['courier']} au lieu de {r['current']['courier']}"),
                    _t(lang,
                       f"نسبة التسليم {pct(r['best']['rate'])} مع {r['best']['courier']} ({r['best']['n']} طلب) مقابل {pct(r['current']['rate'])} مع {r['current']['courier']} ({r['current']['n']} طلب). "
                       f"الربح المتوقع +{money(r['gain_per_order'], lang)} لكل طلب بعد احتساب تكلفة التوصيل والإرجاع.",
                       f"Taux de livraison {pct(r['best']['rate'])} avec {r['best']['courier']} ({r['best']['n']} cmd) contre {pct(r['current']['rate'])} avec {r['current']['courier']} ({r['current']['n']} cmd). "
                       f"Gain attendu +{money(r['gain_per_order'], lang)} par commande, coûts de livraison et de retour inclus."),
                    _t(lang, f"حوّل طلبات {r['name']} إلى {r['best']['courier']}.", f"Basculez les commandes de cette wilaya vers {r['best']['courier']}."),
                    impact=r["monthly_gain"], data=r))

    except Exception:  # one failing analysis must never break the whole list
        log.exception("insight section failed: %s", '# 3. Courier switches -------------------------------------------------------------------------')

    # 4. Ads --------------------------------------------------------------------------------------
    try:
        if allow("ads"):
            ads = [a for a in core.ad_stats(data, 30) if a["spend"] > 0]
            best = max(ads, key=lambda a: a["real_roas"] or 0) if ads else None
            for a in ads:
                if a["verdict"] in ("fake_orders", "stop"):
                    out.append(_ins(
                        "ads", "warning", "ads",
                        _t(lang, f"حملة «{a['campaign']}» تجلب طلبات لا تُسلّم", f"La campagne « {a['campaign']} » génère des commandes non livrées"),
                        _t(lang,
                           f"نسبة التسليم {pct(a['delivery_rate'])} فقط. تكلفة كل طلب مُسلّم {money(a['cost_per_delivered'], lang)}"
                           + (f" مقابل {money(best['cost_per_delivered'], lang)} في «{best['campaign']}»" if best and best is not a else "")
                           + f". الربح الصافي للحملة خلال 30 يوماً: {money(a['net_profit'], lang)}.",
                           f"Taux de livraison de seulement {pct(a['delivery_rate'])}. Coût par commande livrée {money(a['cost_per_delivered'], lang)}"
                           + (f" contre {money(best['cost_per_delivered'], lang)} pour « {best['campaign']} »" if best and best is not a else "")
                           + f". Profit net sur 30 jours : {money(a['net_profit'], lang)}."),
                        _t(lang, "خفّض ميزانيتها أو غيّر الاستهداف، وانقل الميزانية للحملة الأفضل.",
                           "Réduisez son budget ou changez le ciblage, et déplacez le budget vers la meilleure campagne."),
                        impact=max(0.0, -a["net_profit"]) + a["spend"] * 0.3, data=a))
                elif a["verdict"] == "keep" and (a["delivery_rate"] or 1) < 0.62:
                    out.append(_ins(
                        "ads", "warning", "ads",
                        _t(lang, f"«{a['campaign']}»: زبائن أقل جودة", f"« {a['campaign']} » : clients de moindre qualité"),
                        _t(lang, f"الحملة رابحة ({money(a['net_profit'], lang)}) لكن نسبة التسليم {pct(a['delivery_rate'])} وتكلفة الطلب المسلّم {money(a['cost_per_delivered'], lang)}.",
                           f"Campagne rentable ({money(a['net_profit'], lang)}) mais taux de livraison {pct(a['delivery_rate'])}, coût par livraison {money(a['cost_per_delivered'], lang)}."),
                        _t(lang, "أكّد طلبات هذه الحملة بالهاتف قبل الشحن.", "Confirmez par téléphone les commandes de cette campagne avant expédition."),
                        data=a))
            if best and best["verdict"] == "scale":
                out.append(_ins(
                    "ads", "opportunity", "ads",
                    _t(lang, f"ضاعف الاستثمار في «{best['campaign']}»", f"Augmentez « {best['campaign']} »"),
                    _t(lang, f"أفضل عائد حقيقي: كل 1 دج يعود بـ {best['real_roas']:.1f} دج من الطلبات المُسلّمة فعلاً، ونسبة التسليم {pct(best['delivery_rate'])}.",
                       f"Meilleur ROAS réel : 1 DA dépensé rapporte {best['real_roas']:.1f} DA de commandes réellement livrées, taux de livraison {pct(best['delivery_rate'])}."),
                    _t(lang, "زِد ميزانيتها تدريجياً (20% كل 3 أيام) وراقب تكلفة الطلب المسلّم.",
                       "Augmentez le budget progressivement (+20 % tous les 3 jours) en surveillant le coût par livraison."),
                    data=best))

    except Exception:  # one failing analysis must never break the whole list
        log.exception("insight section failed: %s", '# 4. Ads --------------------------------------------------------------------------------------')

    # 5. Timing -----------------------------------------------------------------------------------
    try:
        if allow("ads"):
            tm = core.timing(data)
            if tm["best_slots"]:
                s = tm["best_slots"][0]
                out.append(_ins(
                    "timing", "info", "ads",
                    _t(lang, f"أفضل وقت لإطلاق الحملات: {DOW['ar'][s['dow']]} {s['start_hour']}:00–{s['end_hour']}:00",
                       f"Meilleur moment pour lancer une campagne : {DOW['fr'][s['dow']]} {s['start_hour']}h–{s['end_hour']}h"),
                    _t(lang, f"هذه الفترة تنتج {s['orders_per_week']:.1f} طلب أسبوعياً بنسبة تسليم {pct(s['delivery_rate'])}. تجنّب الطلبات بعد منتصف الليل: نسبة رفضها أعلى.",
                       f"Ce créneau produit {s['orders_per_week']:.1f} commandes/semaine avec {pct(s['delivery_rate'])} de livraison. Les commandes après minuit sont plus souvent refusées."),
                    _t(lang, "أطلق الحملات الجديدة قبل هذه الفترة بساعتين.", "Lancez les nouvelles campagnes deux heures avant ce créneau."),
                    data=s))

    except Exception:  # one failing analysis must never break the whole list
        log.exception("insight section failed: %s", '# 5. Timing -----------------------------------------------------------------------------------')

    # 6. Open orders risk -------------------------------------------------------------------------
    try:
        if allow("risk"):
            risk = order_risk.score_open_orders(data)
            if risk.get("available") and risk["orders"]:
                high = [o for o in risk["orders"] if o["level"] == "high"]
                if high:
                    at_stake = sum(o["total"] for o in high)
                    out.append(_ins(
                        "risk", "warning", "risk",
                        _t(lang, f"{len(high)} طلب مفتوح بخطر رفض مرتفع", f"{len(high)} commandes ouvertes à fort risque de refus"),
                        _t(lang, f"من أصل {risk['open_orders']} طلب قيد المعالجة نتوقع رفض/إرجاع حوالي {risk['expected_failures']:.0f}. الطلبات الخطرة تمثل {money(at_stake, lang)}.",
                           f"Sur {risk['open_orders']} commandes en cours, ~{risk['expected_failures']:.0f} refus/retours attendus. Les commandes à risque représentent {money(at_stake, lang)}."),
                        _t(lang, "اتصل بأصحابها للتأكيد قبل الشحن، واطلب عربوناً للطلبات الأغلى.",
                           "Appelez ces clients avant l'expédition et demandez un acompte pour les plus chères."),
                        impact=sum(o["total"] * o["risk"] for o in high) * 0.1, data={"count": len(high)}))

    except Exception:  # one failing analysis must never break the whole list
        log.exception("insight section failed: %s", '# 6. Open orders risk -------------------------------------------------------------------------')

    # 7. Return hotspots --------------------------------------------------------------------------
    try:
        if allow("delivery"):
            names = data.products.set_index("sku")["name"].to_dict()
            for h in delivery.return_hotspots(data, lang=lang)[:2]:
                out.append(_ins(
                    "hotspot", "warning", "delivery",
                    _t(lang, f"إرجاع مرتفع: {names.get(h['sku'], h['sku'])} في {h['name']}",
                       f"Retours élevés : {names.get(h['sku'], h['sku'])} à {wilaya_name(h['wilaya'], 'fr')}"),
                    _t(lang, f"نسبة الرفض/الإرجاع {pct(h['recent_rate'])} مقابل {pct(h['baseline'])} عادةً ({h['orders']} طلب).",
                       f"Taux de refus/retour {pct(h['recent_rate'])} contre {pct(h['baseline'])} habituellement ({h['orders']} commandes)."),
                    _t(lang, "أكّد هذه الطلبات بالهاتف أو جرّب شركة توصيل أخرى في هذه الولاية.",
                       "Confirmez ces commandes par téléphone ou testez un autre transporteur dans cette wilaya."),
                    data=h))

    except Exception:  # one failing analysis must never break the whole list
        log.exception("insight section failed: %s", '# 7. Return hotspots --------------------------------------------------------------------------')

    # 8. Pricing ----------------------------------------------------------------------------------
    try:
        if allow("pricing"):
            for p in [p for p in pricing.recommend_prices(data) if p.get("status") == "ok" and p.get("monthly_gain", 0) > 3000][:2]:
                up = p["recommended_price"] > p["price"]
                out.append(_ins(
                    "pricing", "opportunity", "pricing",
                    _t(lang, f"{'ارفع' if up else 'خفّض'} سعر {p['name']} إلى {money(p['recommended_price'], lang)}",
                       f"{'Augmentez' if up else 'Baissez'} le prix de {p['name']} à {money(p['recommended_price'], lang)}"),
                    _t(lang,
                       f"مرونة الطلب المقدّرة {p['elasticity']:.2f} (±{p['se']:.2f}) من {p['n_days']} يوم من التخفيضات السابقة. "
                       f"التغير المتوقع في الكمية {pct(p['units_change'])} والربح الشهري +{money(p['monthly_gain'], lang)}.",
                       f"Élasticité estimée {p['elasticity']:.2f} (±{p['se']:.2f}) sur {p['n_days']} jours de promotions passées. "
                       f"Variation de volume attendue {pct(p['units_change'])}, profit mensuel +{money(p['monthly_gain'], lang)}."),
                    _t(lang, "جرّب السعر الجديد لأسبوعين وقارن النتائج.", "Testez le nouveau prix pendant deux semaines et comparez."),
                    impact=p["monthly_gain"], data={"sku": p["sku"], "price": p["recommended_price"]}))

    except Exception:  # one failing analysis must never break the whole list
        log.exception("insight section failed: %s", '# 8. Pricing ----------------------------------------------------------------------------------')

    # 9. Anomalies --------------------------------------------------------------------------------
    try:
        if allow("forecast"):
            for e in anomaly.detect(data)["events"][:2]:
                label = {"orders": _t(lang, "عدد الطلبات", "nombre de commandes"), "sales": _t(lang, "المبيعات", "ventes"),
                         "ad_spend": _t(lang, "الإنفاق الإعلاني", "dépenses pub"),
                         "delivery_rate": _t(lang, "نسبة التسليم", "taux de livraison")}[e["metric"]]
                fmt = pct if e["metric"] == "delivery_rate" else (lambda v: f"{v:,.0f}")
                out.append(_ins(
                    "anomaly", "warning" if e["direction"] == "down" else "info", "forecast",
                    _t(lang, f"تغيّر غير عادي في {label} يوم {e['date']}", f"Variation inhabituelle de {label} le {e['date']}"),
                    _t(lang, f"القيمة {fmt(e['actual'])} مقابل {fmt(e['expected'])} متوقعة (z={e['z']:.1f}).",
                       f"Valeur {fmt(e['actual'])} contre {fmt(e['expected'])} attendue (z={e['z']:.1f})."),
                    _t(lang, "تحقّق من السبب: حملة جديدة، مشكلة توصيل، أو خطأ في البيانات.",
                       "Vérifiez la cause : nouvelle campagne, problème de livraison ou erreur de données."),
                    data=e))

    except Exception:  # one failing analysis must never break the whole list
        log.exception("insight section failed: %s", '# 9. Anomalies --------------------------------------------------------------------------------')

    # 10. Customers -------------------------------------------------------------------------------
    try:
        if allow("customers"):
            seg = segmentation.segment(data)
            if seg.get("available"):
                at_risk = next((s for s in seg["segments"] if s["segment"] == "at_risk"), None)
                if at_risk and at_risk["customers"] >= 20:
                    out.append(_ins(
                        "customers", "opportunity", "customers",
                        _t(lang, f"{at_risk['customers']} زبون وفيّ توقّف عن الشراء", f"{at_risk['customers']} clients fidèles ne commandent plus"),
                        _t(lang, f"اشتروا بمعدل {at_risk['avg_orders']:.1f} مرات وآخر طلب منذ {at_risk['avg_recency']:.0f} يوماً في المتوسط. مجموع مشترياتهم {money(at_risk['revenue'], lang)}.",
                           f"En moyenne {at_risk['avg_orders']:.1f} commandes, la dernière il y a {at_risk['avg_recency']:.0f} jours. Total d'achats : {money(at_risk['revenue'], lang)}."),
                        _t(lang, "أرسل لهم عرض استرجاع (خصم أو توصيل مجاني) عبر SMS.",
                           "Envoyez-leur une offre de reconquête (remise ou livraison gratuite) par SMS."),
                        impact=at_risk["revenue"] / max(at_risk["avg_orders"], 1) * 0.1, data=at_risk))

    except Exception:  # one failing analysis must never break the whole list
        log.exception("insight section failed: %s", '# 10. Customers -------------------------------------------------------------------------------')

    # 11. Bundles ---------------------------------------------------------------------------------
    try:
        if allow("products"):
            for b in recommend.bundles(data, k=1):
                out.append(_ins(
                    "bundle", "opportunity", "products",
                    _t(lang, f"عرض مشترك: {b['if_name']} + {b['then_name']}", f"Pack : {b['if_name']} + {b['then_name']}"),
                    _t(lang, f"{pct(b['confidence'])} ممن اشتروا {b['if_name']} اشتروا أيضاً {b['then_name']} (أعلى بـ {b['lift']:.1f}× من المعتاد).",
                       f"{pct(b['confidence'])} des acheteurs de {b['if_name']} achètent aussi {b['then_name']} ({b['lift']:.1f}× plus que la normale)."),
                    _t(lang, f"اعرضهما معاً بسعر {money(b['bundle_price'], lang)} بدل {money(b['full_price'], lang)}.",
                       f"Proposez-les ensemble à {money(b['bundle_price'], lang)} au lieu de {money(b['full_price'], lang)}."),
                    data=b))

    except Exception:  # one failing analysis must never break the whole list
        log.exception("insight section failed: %s", '# 11. Bundles ---------------------------------------------------------------------------------')

    # 12. Reviews ---------------------------------------------------------------------------------
    try:
        if allow("reviews"):
            se = sentiment.summary(data)
            if se.get("available"):
                worst = next((p for p in se["products"] if p["reviews"] >= 10 and p["negative"] >= 0.3), None)
                if worst:
                    topic_names = {"delivery": _t(lang, "التوصيل", "livraison"), "quality": _t(lang, "الجودة", "qualité"),
                                   "price": _t(lang, "السعر", "prix"), "size": _t(lang, "المقاس", "taille"),
                                   "service": _t(lang, "الخدمة", "service")}
                    topics = "، ".join(topic_names.get(t, t) for t in worst["top_complaints"]) if lang == "ar" else \
                        ", ".join(topic_names.get(t, t) for t in worst["top_complaints"])
                    out.append(_ins(
                        "reviews", "warning", "reviews",
                        _t(lang, f"آراء سلبية على {worst['name']}", f"Avis négatifs sur {worst['name']}"),
                        _t(lang, f"{pct(worst['negative'])} من {worst['reviews']} تعليق سلبية. أكثر الشكاوى: {topics}.",
                           f"{pct(worst['negative'])} de {worst['reviews']} avis sont négatifs. Plaintes principales : {topics}."),
                        _t(lang, "راجع المورّد وصور المنتج ووصفه.", "Vérifiez le fournisseur, les photos et la description du produit."),
                        data=worst))

    except Exception:  # one failing analysis must never break the whole list
        log.exception("insight section failed: %s", '# 12. Reviews ---------------------------------------------------------------------------------')

    out.sort(key=lambda i: (SEVERITY_RANK[i["severity"]], -(i["impact"] or 0)))
    for k, i in enumerate(out):
        i["id"] = f"{i['kind']}-{k}"
    return out
