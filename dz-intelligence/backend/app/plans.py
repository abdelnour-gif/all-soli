"""SaaS plans and the modules each one unlocks. Prices are proposals, not validated market prices."""
from __future__ import annotations

PLANS = {
    "starter": {
        "price_dzd": 1500, "stores": 1,
        "features": {"overview", "products", "wilayas", "profit", "reports", "import"},
    },
    "professional": {
        "price_dzd": 3500, "stores": 1,
        "features": {"overview", "products", "wilayas", "profit", "reports", "import",
                     "forecast", "delivery", "risk", "assistant", "customers", "ads", "reviews"},
    },
    "business": {
        "price_dzd": 7500, "stores": 5,
        "features": {"overview", "products", "wilayas", "profit", "reports", "import",
                     "forecast", "delivery", "risk", "assistant", "customers", "ads", "reviews",
                     "pricing", "api", "webhook", "multi_store", "models"},
    },
}
ORDER = ["starter", "professional", "business"]


def features(plan: str) -> set[str]:
    return PLANS.get(plan, PLANS["starter"])["features"]


def required_plan(feature: str) -> str:
    for p in ORDER:
        if feature in PLANS[p]["features"]:
            return p
    return "business"
