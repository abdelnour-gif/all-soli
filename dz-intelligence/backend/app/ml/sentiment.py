"""Review analysis for Arabic (MSA + Algerian Darija), French and English.

A transparent lexicon model with negation handling and topic detection. It needs no training
data, works offline, and every score can be explained by the words that produced it. When the
store has enough rated reviews, the lexicon's accuracy against the star ratings is reported.
"""
from __future__ import annotations

import re
from collections import Counter

import pandas as pd

from ..reference import _fold
from ..store_data import StoreData

POS = """ممتاز ممتازة رائع رائعة روعة جميل جميلة جيد جيدة ممتازه رائعه جيده سريع سريعة أنصح انصح شكرا شكراً
مليح مليحة بزاف_مليح عجبني يعطيك_الصحة صحة_ليك نقي نظيف مرضي راضي راضية جودة_عالية في_المستوى أحسن احسن
top super excellent excellente parfait parfaite bien bon bonne rapide merci recommande conforme génial genial
satisfait satisfaite magnifique great good perfect fast love recommend amazing nice""".split()
NEG = """سيء سيئ سيئة رديء رديئة ضعيف ضعيفة تأخر تاخر متأخر غالي مغشوش مكسور مكسورة خايب خايبة ماعجبنيش
ماشي_مليح ما_يخدمش مايخدمش قليل_الأدب نصاب احتيال سرقة خسارة ندمت مقلق كذب كذاب غلط مزور
mauvais mauvaise nul nulle lent lente déçu decu déçue cassé casse arnaque médiocre mediocre retard cher
problème probleme jamais horrible bad slow broken fake scam late poor worst disappointed""".split()
NEGATORS = {"ما", "لا", "ليس", "مش", "ماشي", "غير", "pas", "non", "jamais", "not", "no", "never"}

TOPICS = {
    "delivery": "توصيل التوصيل تأخر وصل وصلني الموصل livraison livreur retard delivery shipping courier arrived",
    "quality": "جودة الجودة مغشوش مكسور يخدم qualité qualite cassé casse quality broken fake",
    "price": "سعر السعر غالي رخيص ثمن prix cher price expensive cheap",
    "size": "مقاس المقاس قياس taille pointure size",
    "service": "خدمة الخدمة الهاتف يرد أدب service appel téléphone telephone rude",
}
POS_SET = {_fold(w.replace("_", " ")) for w in POS}
NEG_SET = {_fold(w.replace("_", " ")) for w in NEG}
TOPIC_SETS = {t: {_fold(w) for w in ws.split()} for t, ws in TOPICS.items()}


def _tokens(text: str) -> list[str]:
    return re.findall(r"[\w']+", _fold(text), flags=re.UNICODE)


def analyse(text: str) -> dict:
    toks = _tokens(text)
    joined = " ".join(toks)
    score, hits = 0.0, []
    for phrase in [p for p in POS_SET | NEG_SET if " " in p]:
        if phrase in joined:
            score += 1.5 if phrase in POS_SET else -1.5
            hits.append(phrase)
    for i, t in enumerate(toks):
        # strip common Arabic prefixes (و، ف، ب، ال) when matching
        cands = {t, re.sub(r"^(و|ف|ب)", "", t), re.sub(r"^(وال|ال)", "", t)}
        pol = 1 if cands & POS_SET else (-1 if cands & NEG_SET else 0)
        if not pol:
            continue
        if any(toks[j] in NEGATORS for j in range(max(0, i - 2), i)):
            pol = -pol
        score += pol
        hits.append(t)
    topics = [name for name, ws in TOPIC_SETS.items() if any(t in ws or t.lstrip("وال") in ws for t in toks)]
    label = "positive" if score > 0.4 else ("negative" if score < -0.4 else "neutral")
    return {"score": score, "label": label, "words": hits[:6], "topics": topics}


def summary(data: StoreData) -> dict:
    if "sentiment" in data.cache:
        return data.cache["sentiment"]
    r = data.reviews
    if r.empty:
        return {"available": False}
    res = [analyse(t) for t in r["text"]]
    df = r.assign(label=[x["label"] for x in res], score=[x["score"] for x in res],
                  topics=[x["topics"] for x in res])
    names = data.products.set_index("id")["name"].to_dict()
    skus = data.products.set_index("id")["sku"].to_dict()
    per_product = []
    for pid, g in df.dropna(subset=["product_id"]).groupby("product_id"):
        neg = g[g["label"] == "negative"]
        topic_counts = Counter(t for ts in neg["topics"] for t in ts)
        per_product.append({"product_id": int(pid), "sku": skus.get(pid), "name": names.get(pid, ""),
                            "reviews": int(len(g)), "positive": float((g["label"] == "positive").mean()),
                            "negative": float((g["label"] == "negative").mean()),
                            "avg_rating": float(g["rating"].mean()) if g["rating"].notna().any() else None,
                            "top_complaints": [t for t, _ in topic_counts.most_common(3)]})
    per_product.sort(key=lambda x: -x["negative"])
    neg_topics = Counter(t for ts in df[df["label"] == "negative"]["topics"] for t in ts)
    accuracy = None
    rated = df.dropna(subset=["rating"])
    rated = rated[rated["rating"] != 3]
    if len(rated) >= 30:
        truth = rated["rating"] >= 4
        pred = rated["label"] == "positive"
        decided = rated["label"] != "neutral"
        accuracy = float((truth[decided] == pred[decided]).mean()) if decided.any() else None
    recent = df.sort_values("created_at", ascending=False).head(15)
    out = {"available": True, "total": int(len(df)),
           "distribution": {k: int(v) for k, v in df["label"].value_counts().items()},
           "complaint_topics": dict(neg_topics.most_common()), "products": per_product,
           "lexicon_accuracy_vs_stars": accuracy,
           "recent": [{"date": x["created_at"].strftime("%Y-%m-%d"), "text": x["text"], "label": x["label"],
                       "rating": None if pd.isna(x["rating"]) else int(x["rating"]),
                       "product": names.get(x["product_id"], "")} for _, x in recent.iterrows()]}
    data.cache["sentiment"] = out
    return out
