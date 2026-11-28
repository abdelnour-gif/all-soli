"""End-to-end tests: API + importer + every model on the synthetic demo store."""
import io
import os
import sys
import tempfile
from pathlib import Path

import pandas as pd
import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))
os.environ["DZI_DEMO"] = "0"
TMP = tempfile.mkdtemp()
os.environ["DATABASE_URL"] = os.getenv("DZI_TEST_DB", f"sqlite:///{TMP}/test.sqlite")

from fastapi.testclient import TestClient  # noqa: E402

from app import db  # noqa: E402

db.reset_engine(os.environ["DATABASE_URL"])
from app.main import app  # noqa: E402


@pytest.fixture(autouse=True)
def _reset_rate_limits():
    """Every test starts with a clean login/registration limiter (the limiter itself is tested separately)."""
    import app.main as m
    m._login_attempts.clear()
    yield


@pytest.fixture(scope="module")
def client():
    with TestClient(app) as c:
        yield c


@pytest.fixture(scope="module")
def auth(client):
    r = client.post("/api/auth/register", json={"email": "owner@test.dz", "password": "password123",
                                                "name": "Owner", "store_name": "Test", "with_demo_data": True})
    assert r.status_code == 200, r.text
    tok = r.json()["token"]
    sid = r.json()["store_id"]
    h = {"Authorization": f"Bearer {tok}"}
    # demo data is loaded with the professional plan; upgrade to unlock every module
    assert client.post(f"/api/stores/{sid}/plan", json={"plan": "business"}, headers=h).status_code == 200
    return h, sid


def test_health(client):
    assert client.get("/api/health").json()["status"] == "ok"


def test_auth_errors(client):
    assert client.get("/api/me").status_code == 401
    assert client.post("/api/auth/login", json={"email": "x@y.z", "password": "nope"}).status_code == 401
    r = client.post("/api/auth/register", json={"email": "bad", "password": "password123"})
    assert r.json()["error"] == "invalid_email"


def test_overview(client, auth):
    h, sid = auth
    r = client.get(f"/api/stores/{sid}/overview?days=30", headers=h)
    assert r.status_code == 200
    k = r.json()["kpis"]["current"]
    assert k["orders"] > 500 and 0.5 < k["delivery_rate"] < 0.95
    assert "forecast" in r.json()


def test_other_user_cannot_read_store(client, auth):
    _, sid = auth
    r = client.post("/api/auth/register", json={"email": "intruder@test.dz", "password": "password123"})
    h2 = {"Authorization": f"Bearer {r.json()['token']}"}
    assert client.get(f"/api/stores/{sid}/overview", headers=h2).status_code == 404


def test_plan_gating(client):
    r = client.post("/api/auth/register", json={"email": "starter@test.dz", "password": "password123"})
    h = {"Authorization": f"Bearer {r.json()['token']}"}
    sid = r.json()["store_id"]
    client.post(f"/api/stores/{sid}/plan", json={"plan": "starter"}, headers=h)
    r = client.get(f"/api/stores/{sid}/forecast", headers=h)
    assert r.status_code == 402 and r.json()["detail"]["plan"] == "professional"


def test_forecast_beats_or_matches_naive(client, auth):
    h, sid = auth
    f = client.get(f"/api/stores/{sid}/forecast?horizon=14", headers=h).json()["store"]
    m = f["metrics"]
    assert m[f["model"]]["wape"] <= m["seasonal_naive"]["wape"]
    assert len(f["forecast"]) == 14 and all(x["lower"] <= x["value"] <= x["upper"] for x in f["forecast"])


def test_risk_model_learns(client, auth):
    h, sid = auth
    r = client.get(f"/api/stores/{sid}/risk", headers=h).json()
    m = r["metrics"]["models"]
    assert r["available"] and m[r["metrics"]["selected"].replace("logistic", "logistic_regression")]["auc"] > 0.62
    assert m["historical_rate"]["auc"] == 0.5
    assert r["orders"] and r["orders"][0]["reasons"]
    s = client.post(f"/api/stores/{sid}/risk/score", headers=h,
                    json={"wilaya": 7, "sku": "SW-FIT2", "total": 14000, "hour": 2, "delivery_type": "stopdesk"}).json()
    assert 0 < s["risk"] < 1 and s["couriers"]


def test_delivery_finds_planted_pattern(client, auth):
    """The generator makes Sahara Express strong and Atlas weak in the south."""
    h, sid = auth
    d = client.get(f"/api/stores/{sid}/delivery", headers=h).json()
    south = [r for r in d["recommendations"] if r["wilaya"] in (7, 30, 39, 47, 1, 8, 55)]
    assert south and all(r["best"]["courier"] != "Atlas Livraison" for r in south)


def test_segments_pricing_reviews_ads(client, auth):
    h, sid = auth
    seg = client.get(f"/api/stores/{sid}/customers", headers=h).json()
    names = {s["segment"] for s in seg["segments"]}
    assert {"loyal", "refusers", "new"} <= names
    prof = client.get(f"/api/stores/{sid}/profit", headers=h).json()
    ok = [p for p in prof["pricing"] if p["status"] == "ok"]
    assert ok and all(-3.5 < p["elasticity"] < -0.3 for p in ok)
    rev = client.get(f"/api/stores/{sid}/reviews", headers=h).json()
    assert rev["lexicon_accuracy_vs_stars"] > 0.8
    ads = client.get(f"/api/stores/{sid}/ads", headers=h).json()["campaigns"]
    cheap = next(a for a in ads if a["campaign"] == "Broad - Cheap Clicks")
    best = max(ads, key=lambda a: a["delivery_rate"] or 0)
    assert cheap["delivery_rate"] < best["delivery_rate"] - 0.15


def test_insights_and_assistant(client, auth):
    h, sid = auth
    ins = client.get(f"/api/stores/{sid}/insights?lang=ar", headers=h).json()
    assert len(ins) >= 5 and {"critical", "warning", "opportunity"} & {i["severity"] for i in ins}
    r = client.post(f"/api/stores/{sid}/assistant", headers=h, json={"question": "كم بعت هذا الأسبوع؟"}).json()
    assert r["intents"] == ["sales"] and "طلب" in r["answer"]
    r = client.post(f"/api/stores/{sid}/assistant", headers=h, json={"question": "Quel transporteur à Biskra ?"}).json()
    assert "delivery" in r["intents"] and r["lang"] == "fr"


def test_import_messy_csv_and_status_update(client, auth):
    h, _ = auth
    r = client.post("/api/stores", json={"name": "Second"}, headers=h)
    sid = r.json()["id"]
    csv = ("رقم الطلب;التاريخ;الحالة;الهاتف;الولاية;المنتج;الكمية;السعر\n"
           "A-1;21/11/2026 20:10;livré;+213 555 12 34 56;Sétif;Montre;1;6 900\n"
           "A-2;21/11/2026 23:40;en attente;0661234567;16 - Alger;Sac;2;2.200,00\n"
           "A-3;22/11/2026;مرتجع;661234567;وهران;Montre;1;6900\n")
    files = {"file": ("orders.csv", io.BytesIO(csv.encode("utf-8")), "text/csv")}
    rep = client.post(f"/api/stores/{sid}/import", data={"kind": "orders"}, files=files, headers=h).json()
    assert rep["created"] == 3, rep
    ov = client.get(f"/api/stores/{sid}/overview?days=365", headers=h).json()
    assert ov["kpis"]["current"]["orders"] >= 0
    # re-import with a new status updates instead of duplicating
    csv2 = "رقم الطلب;التاريخ;الحالة;الهاتف;الولاية;المنتج;الكمية;السعر\nA-2;21/11/2026 23:40;livré;0661234567;16;Sac;2;2200\n"
    files = {"file": ("orders.csv", io.BytesIO(csv2.encode("utf-8")), "text/csv")}
    rep = client.post(f"/api/stores/{sid}/import", data={"kind": "orders"}, files=files, headers=h).json()
    assert rep["created"] == 0 and rep["updated"] == 1


def test_normalizers():
    from app.reference import normalize_phone, normalize_status, normalize_wilaya
    assert normalize_wilaya("Bordj Bou Arréridj") == 34 and normalize_wilaya("قسنطينة") == 25
    assert normalize_wilaya("16 - Alger") == 16 and normalize_wilaya("xyz") is None
    assert normalize_phone("+213 6 61 23 45 67") == "0661234567" and normalize_phone("123") is None
    assert normalize_status("Livrée") == "delivered" and normalize_status("مرتجع") == "returned"
    assert normalize_status("Annulé") == "cancelled"


def test_excel_import_and_store_limit(client):
    r = client.post("/api/auth/register", json={"email": "xlsx@test.dz", "password": "password123"})
    h = {"Authorization": f"Bearer {r.json()['token']}"}
    sid = r.json()["store_id"]
    df = pd.DataFrame({"N commande": ["X1", "X2"], "Date": ["2026-11-01 10:00", "2026-11-02 21:30"],
                       "Statut": ["Livré", "Retourné"], "Téléphone": ["0555000111", "0666000222"],
                       "Wilaya": ["Oran", "Béjaïa"], "Produit": ["Lampe", "Lampe"], "Prix": [2900, 2900]})
    buf = io.BytesIO()
    df.to_excel(buf, index=False)
    files = {"file": ("orders.xlsx", buf.getvalue(), "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")}
    rep = client.post(f"/api/stores/{sid}/import", data={"kind": "orders"}, files=files, headers=h).json()
    assert rep["created"] == 2 and not rep["warnings"], rep
    # professional plan: only one store allowed
    assert client.post("/api/stores", json={"name": "Second"}, headers=h).status_code == 403


def test_orders_explorer_and_customer_profile(client, auth):
    h, sid = auth
    r = client.get(f"/api/stores/{sid}/orders?status=returned&size=10", headers=h).json()
    assert r["total"] > 100 and all(o["status"] == "returned" for o in r["rows"])
    phone = r["rows"][0]["phone"]
    by_phone = client.get(f"/api/stores/{sid}/orders?q={phone}", headers=h).json()
    assert by_phone["total"] >= 1 and all(o["phone"] == phone for o in by_phone["rows"])
    prof = client.get(f"/api/stores/{sid}/customers/{phone}", headers=h).json()
    assert prof["segment"] in {"refusers", "lost", "loyal", "at_risk", "promising", "new", "champions"}
    assert client.get(f"/api/stores/{sid}/customers/0000000000", headers=h).status_code == 404


def test_assistant_llm_path_and_fallback(client, auth, monkeypatch):
    """With an API key the assistant asks Claude to phrase the answer from the computed facts;
    on refusal or error it silently falls back to the deterministic answer."""
    import types
    import anthropic
    from app.config import settings
    h, sid = auth
    calls = []

    class FakeMessages:
        def __init__(self, mode):
            self.mode = mode

        def create(self, **kw):
            calls.append(kw)
            if self.mode == "error":
                raise anthropic.APIConnectionError(request=None)
            block = types.SimpleNamespace(type="text", text="LLM ANSWER")
            return types.SimpleNamespace(stop_reason="refusal" if self.mode == "refusal" else "end_turn", content=[block])

    def fake_client(mode):
        return lambda **kw: types.SimpleNamespace(beta=types.SimpleNamespace(messages=FakeMessages(mode)))

    object.__setattr__(settings, "anthropic_api_key", "test-key")
    try:
        for mode, expected in (("ok", "llm"), ("refusal", "engine"), ("error", "engine")):
            monkeypatch.setattr(anthropic, "Anthropic", fake_client(mode))
            r = client.post(f"/api/stores/{sid}/assistant", headers=h, json={"question": "ما الربح الصافي هذا الشهر؟"}).json()
            assert r["source"] == expected, (mode, r)
            assert (r["answer"] == "LLM ANSWER") == (expected == "llm")
        kw = calls[0]
        assert kw["model"] == settings.anthropic_model and "<facts>" in kw["messages"][-1]["content"]
        assert kw["fallbacks"] == "default"
    finally:
        object.__setattr__(settings, "anthropic_api_key", "")


def test_login_throttle_counts_only_failures(client):
    client.post("/api/auth/register", json={"email": "busy@test.dz", "password": "password123"})
    for _ in range(12):  # many successful logins never lock the account (demo account case)
        assert client.post("/api/auth/login", json={"email": "busy@test.dz", "password": "password123"}).status_code == 200
    codes = [client.post("/api/auth/login", json={"email": "busy@test.dz", "password": "wrong-pass"}).status_code for _ in range(9)]
    assert codes[:8] == [401] * 8 and codes[8] == 429


def test_status_reimport_keeps_courier_and_ignores_product_reference(client, auth):
    h, _ = auth
    r = client.post("/api/auth/register", json={"email": "keep@test.dz", "password": "password123"})
    h2, sid = {"Authorization": f"Bearer {r.json()['token']}"}, r.json()["store_id"]
    first = "N commande,Date,Statut,Téléphone,Wilaya,Transporteur,Référence produit,Produit,Prix\nK-1,2026-11-01,expédié,0555000111,16,Courier X,REF-9,Lampe,2900\n"
    up = lambda txt: client.post(f"/api/stores/{sid}/import", data={"kind": "orders"}, headers=h2,
                                 files={"file": ("o.csv", io.BytesIO(txt.encode()), "text/csv")}).json()
    rep = up(first)
    assert rep["created"] == 1 and rep["mapping"]["order_id"] == "N commande", rep
    rep = up("N commande,Date,Statut\nK-1,2026-11-01,livré\n")
    assert rep["updated"] == 1
    rows = client.get(f"/api/stores/{sid}/orders", headers=h2).json()["rows"]
    assert rows[0]["status"] == "delivered" and rows[0]["courier"] == "Courier X"


@pytest.mark.parametrize("days,per_day", [(1, 3), (10, 2), (25, 4), (30, 5), (45, 3), (90, 2)])
def test_every_endpoint_works_for_young_and_small_stores(client, days, per_day):
    """A merchant's first upload can be tiny: no endpoint may fail, whatever the history length."""
    from app.demo import generate
    r = client.post("/api/auth/register", json={"email": f"young{days}@test.dz", "password": "password123"})
    h, sid = {"Authorization": f"Bearer {r.json()['token']}"}, r.json()["store_id"]
    client.post(f"/api/stores/{sid}/plan", json={"plan": "business"}, headers=h)
    orders, products, spend, reviews = generate(days=days, base_orders=per_day, seed=days)
    for kind, df in (("products", products), ("orders", orders), ("ads", spend), ("reviews", reviews.head(20))):
        buf = io.BytesIO(df.to_csv(index=False).encode("utf-8"))
        rep = client.post(f"/api/stores/{sid}/import", data={"kind": kind}, files={"file": (f"{kind}.csv", buf, "text/csv")}, headers=h)
        assert rep.status_code == 200, (kind, rep.text)
    for ep in ("overview?days=30", "insights?lang=ar", "insights?lang=fr", "forecast?horizon=14", "forecast?metric=sales",
               "products", "wilayas", "delivery", "risk", "customers", "ads", "profit", "reviews", "models", "orders",
               "report.csv"):
        resp = client.get(f"/api/stores/{sid}/{ep}", headers=h)
        assert resp.status_code == 200, (days, ep, resp.text[:300])
    for q in ("كم بعت هذا الأسبوع؟", "توقع الأسبوع القادم", "ما أفضل شركة توصيل؟", "Quel est mon bénéfice ?", "نصيحة"):
        resp = client.post(f"/api/stores/{sid}/assistant", headers=h, json={"question": q})
        assert resp.status_code == 200 and resp.json()["answer"], (days, q)


def test_minimal_file_windows_arabic_encoding_all_endpoints(client):
    """Only order id, date, product, price — no phone, wilaya, courier, status, cost — saved as cp1256."""
    r = client.post("/api/auth/register", json={"email": "minimal@test.dz", "password": "password123"})
    h, sid = {"Authorization": f"Bearer {r.json()['token']}"}, r.json()["store_id"]
    client.post(f"/api/stores/{sid}/plan", json={"plan": "business"}, headers=h)
    lines = ["رقم الطلب;التاريخ;المنتج;السعر"] + [f"M-{i};{(i % 28) + 1:02d}/10/2026;{['ساعة', 'حقيبة', 'عطر'][i % 3]};{1500 + i * 10}" for i in range(120)]
    raw = "\r\n".join(lines).encode("cp1256")
    rep = client.post(f"/api/stores/{sid}/import", data={"kind": "orders"}, headers=h,
                      files={"file": ("export.csv", io.BytesIO(raw), "text/csv")})
    assert rep.status_code == 200 and rep.json()["created"] == 120, rep.text
    for ep in ("overview?days=90", "insights?lang=ar", "forecast", "products", "wilayas", "delivery", "risk",
               "customers", "ads", "profit", "reviews", "models", "orders", "report.csv"):
        resp = client.get(f"/api/stores/{sid}/{ep}", headers=h)
        assert resp.status_code == 200, (ep, resp.text[:300])
    a = client.post(f"/api/stores/{sid}/assistant", headers=h, json={"question": "واش ندير باش نزيد الربح؟"})
    assert a.status_code == 200
