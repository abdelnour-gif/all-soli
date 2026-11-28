"""Algerian reference data: the 58 wilayas, order statuses, phone operators."""
from __future__ import annotations

import re
import unicodedata

# code, French name, Arabic name, region
WILAYAS: list[tuple[int, str, str, str]] = [
    (1, "Adrar", "أدرار", "south"), (2, "Chlef", "الشلف", "west"),
    (3, "Laghouat", "الأغواط", "highlands"), (4, "Oum El Bouaghi", "أم البواقي", "east"),
    (5, "Batna", "باتنة", "east"), (6, "Béjaïa", "بجاية", "center"),
    (7, "Biskra", "بسكرة", "south"), (8, "Béchar", "بشار", "south"),
    (9, "Blida", "البليدة", "center"), (10, "Bouira", "البويرة", "center"),
    (11, "Tamanrasset", "تمنراست", "south"), (12, "Tébessa", "تبسة", "east"),
    (13, "Tlemcen", "تلمسان", "west"), (14, "Tiaret", "تيارت", "highlands"),
    (15, "Tizi Ouzou", "تيزي وزو", "center"), (16, "Alger", "الجزائر", "center"),
    (17, "Djelfa", "الجلفة", "highlands"), (18, "Jijel", "جيجل", "east"),
    (19, "Sétif", "سطيف", "east"), (20, "Saïda", "سعيدة", "west"),
    (21, "Skikda", "سكيكدة", "east"), (22, "Sidi Bel Abbès", "سيدي بلعباس", "west"),
    (23, "Annaba", "عنابة", "east"), (24, "Guelma", "قالمة", "east"),
    (25, "Constantine", "قسنطينة", "east"), (26, "Médéa", "المدية", "center"),
    (27, "Mostaganem", "مستغانم", "west"), (28, "M'Sila", "المسيلة", "highlands"),
    (29, "Mascara", "معسكر", "west"), (30, "Ouargla", "ورقلة", "south"),
    (31, "Oran", "وهران", "west"), (32, "El Bayadh", "البيض", "highlands"),
    (33, "Illizi", "إليزي", "south"), (34, "Bordj Bou Arréridj", "برج بوعريريج", "east"),
    (35, "Boumerdès", "بومرداس", "center"), (36, "El Tarf", "الطارف", "east"),
    (37, "Tindouf", "تندوف", "south"), (38, "Tissemsilt", "تيسمسيلت", "highlands"),
    (39, "El Oued", "الوادي", "south"), (40, "Khenchela", "خنشلة", "east"),
    (41, "Souk Ahras", "سوق أهراس", "east"), (42, "Tipaza", "تيبازة", "center"),
    (43, "Mila", "ميلة", "east"), (44, "Aïn Defla", "عين الدفلى", "center"),
    (45, "Naâma", "النعامة", "highlands"), (46, "Aïn Témouchent", "عين تموشنت", "west"),
    (47, "Ghardaïa", "غرداية", "south"), (48, "Relizane", "غليزان", "west"),
    (49, "Timimoun", "تيميمون", "south"), (50, "Bordj Badji Mokhtar", "برج باجي مختار", "south"),
    (51, "Ouled Djellal", "أولاد جلال", "south"), (52, "Béni Abbès", "بني عباس", "south"),
    (53, "In Salah", "عين صالح", "south"), (54, "In Guezzam", "عين قزام", "south"),
    (55, "Touggourt", "تقرت", "south"), (56, "Djanet", "جانت", "south"),
    (57, "El M'Ghair", "المغير", "south"), (58, "El Meniaa", "المنيعة", "south"),
]

WILAYA_BY_CODE = {w[0]: w for w in WILAYAS}

# Canonical order statuses. Anything imported is mapped onto these.
STATUSES = ["pending", "confirmed", "shipped", "delivered", "returned", "cancelled"]
FINAL_OK = {"delivered"}
FINAL_FAIL = {"returned", "cancelled"}

_STATUS_ALIASES = {
    "delivered": ["delivered", "livre", "livré", "livree", "livrée", "تم التسليم", "مسلم", "مُسلّم",
                  "تسليم", "completed", "complete", "paid", "encaisse", "encaissé", "done"],
    "returned": ["returned", "retour", "retourne", "retourné", "مرتجع", "مسترجع", "ارجاع", "إرجاع",
                 "refused", "refuse", "refusé", "rejected", "مرفوض", "رفض", "echec", "échec", "failed"],
    "cancelled": ["cancelled", "canceled", "annule", "annulé", "annulee", "ملغى", "ملغي", "الغاء", "إلغاء",
                  "no answer", "injoignable", "لا يرد"],
    "shipped": ["shipped", "expedie", "expédié", "en cours", "in transit", "en livraison", "out for delivery",
                "قيد التوصيل", "تم الشحن", "شحن", "dispatched"],
    "confirmed": ["confirmed", "confirme", "confirmé", "مؤكد", "تم التأكيد", "processing", "validated"],
    "pending": ["pending", "new", "nouveau", "en attente", "جديد", "قيد الانتظار", "waiting", "on-hold"],
}


def _fold(text: str) -> str:
    """Lowercase, strip accents and Arabic diacritics, collapse spaces."""
    text = unicodedata.normalize("NFKD", str(text))
    text = "".join(c for c in text if not unicodedata.combining(c))
    text = re.sub(r"[ً-ْـ]", "", text)  # harakat + tatweel
    text = text.replace("أ", "ا").replace("إ", "ا").replace("آ", "ا").replace("ة", "ه").replace("ى", "ي")
    text = text.replace("ئ", "ي").replace("ؤ", "و").replace("ء", "")
    return re.sub(r"\s+", " ", text).strip().lower()


_STATUS_LOOKUP = {_fold(alias): canon for canon, aliases in _STATUS_ALIASES.items() for alias in aliases}
_WILAYA_LOOKUP: dict[str, int] = {}
for _code, _fr, _ar, _ in WILAYAS:
    for _name in (_fr, _ar, _fr.replace("-", " "), _fr.replace("'", "")):
        _WILAYA_LOOKUP[_fold(_name)] = _code
# common alternative spellings
for _alias, _code in {"algiers": 16, "alger centre": 16, "dzair": 16, "bejaia": 6, "setif": 19,
                      "tizi": 15, "bba": 34, "bordj bou arreridj": 34, "sba": 22, "sidi bel abbes": 22,
                      "msila": 28, "boumerdes": 35, "ghardaia": 47, "medea": 26, "tebessa": 12,
                      "naama": 45, "ain defla": 44, "ain temouchent": 46, "el mghair": 57,
                      "constantine": 25, "قسنطينه": 25, "العاصمه": 16, "الجزائر العاصمه": 16}.items():
    _WILAYA_LOOKUP[_fold(_alias)] = _code


def normalize_status(value) -> str:
    if value is None:
        return "pending"
    key = _fold(value)
    if key in _STATUS_LOOKUP:
        return _STATUS_LOOKUP[key]
    for alias, canon in _STATUS_LOOKUP.items():
        if alias and alias in key:
            return canon
    return "pending"


def normalize_wilaya(value) -> int | None:
    """Accepts a code (\"16\", 16, \"16 - Alger\") or a name in French/Arabic."""
    if value is None:
        return None
    text = str(value).strip()
    if not text or text.lower() == "nan":
        return None
    m = re.match(r"^\s*(?:DZ[-_ ]?)?(\d{1,2})(?:\.0)?\b", text, re.I)
    if m and 1 <= int(m.group(1)) <= 58:
        return int(m.group(1))
    key = _fold(text)
    if key in _WILAYA_LOOKUP:
        return _WILAYA_LOOKUP[key]
    for name, code in _WILAYA_LOOKUP.items():
        if len(name) > 3 and name in key:
            return code
    return None


def normalize_phone(value) -> str | None:
    """Return Algerian mobile numbers as 0XXXXXXXXX, or None if unusable."""
    if value is None:
        return None
    digits = re.sub(r"\D", "", str(value))
    if digits.endswith("0") and str(value).endswith(".0"):
        digits = digits[:-1]  # float artefact from spreadsheets
    if digits.startswith("00213"):
        digits = "0" + digits[5:]
    elif digits.startswith("213"):
        digits = "0" + digits[3:]
    elif len(digits) == 9 and digits[0] in "567":
        digits = "0" + digits
    if len(digits) == 10 and digits[0] == "0":
        return digits
    return None


def phone_operator(phone: str | None) -> str:
    if not isinstance(phone, str) or len(phone) < 2:
        return "unknown"
    return {"05": "ooredoo", "06": "mobilis", "07": "djezzy"}.get(phone[:2], "landline")


def wilaya_name(code, lang: str = "ar") -> str:
    w = WILAYA_BY_CODE.get(int(code)) if code is not None else None
    if not w:
        return "—"
    return w[2] if lang == "ar" else w[1]
