"""Order risk: probability that an order will be refused, returned or cancelled.

* Features are only what is known when the order is placed (no leakage): wilaya, courier,
  delivery type, product, price, customer history *before* this order, hour, campaign...
* Validation is time-based (train on the past, test on the most recent 20%), and the model
  is compared against two baselines: the historical average and a logistic regression.
* Every prediction comes with its reasons (XGBoost SHAP contributions), so the merchant sees
  *why* an order is risky, not just a score.
* The same model answers "what if this order went with another courier?", which powers the
  courier recommendation.
"""
from __future__ import annotations

import warnings
from datetime import datetime

import numpy as np
import pandas as pd
from sklearn.compose import ColumnTransformer
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import brier_score_loss, log_loss, roc_auc_score
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import OneHotEncoder, StandardScaler

try:
    import xgboost as xgb
except Exception:  # pragma: no cover - xgboost is optional
    xgb = None

from ..store_data import StoreData

CAT_FEATURES = ["wilaya_c", "region", "courier", "delivery_type", "main_sku", "main_category", "campaign_c",
                "source", "operator"]
NUM_FEATURES = ["total", "n_items", "shipping_fee", "hour", "dow", "night", "prev_orders", "prev_delivered",
                "prev_failed", "prev_fail_rate", "is_new"]
MIN_TRAIN = 300


def build_features(o: pd.DataFrame) -> pd.DataFrame:
    X = pd.DataFrame(index=o.index)
    X["wilaya_c"] = o["wilaya"].fillna(0).astype(int).astype(str)
    X["region"] = o["region"].astype(str)
    X["courier"] = o["courier"].astype(str)
    X["delivery_type"] = o["delivery_type"].fillna("home").astype(str)
    X["main_sku"] = o["main_sku"].astype(str)
    X["main_category"] = o["main_category"].astype(str)
    X["campaign_c"] = o["campaign"].replace("", "none").astype(str)
    X["source"] = o["source"].astype(str)
    X["operator"] = o["operator"].astype(str)
    X["total"] = o["total"].astype(float)
    X["n_items"] = o["n_items"].astype(float)
    X["shipping_fee"] = o["shipping_fee"].astype(float)
    X["hour"] = o["hour"].astype(float)
    X["dow"] = o["dow"].astype(float)
    X["night"] = ((o["hour"] >= 23) | (o["hour"] <= 4)).astype(float)
    X["prev_orders"] = o["prev_orders"].astype(float)
    X["prev_delivered"] = o["prev_delivered"].astype(float)
    X["prev_failed"] = o["prev_failed"].astype(float)
    X["prev_fail_rate"] = (o["prev_failed"] + 0.3) / (o["prev_delivered"] + o["prev_failed"] + 1)
    X["is_new"] = (o["prev_orders"] == 0).astype(float)
    return X


class RiskModel:
    def __init__(self):
        self.model = None
        self.categories: dict[str, list[str]] = {}
        self.base_rate = 0.0
        self.metrics: dict = {}
        self.trained_at = None
        self.n_train = 0
        self.kind = "xgboost" if xgb is not None else "logistic"

    # -- encoding: fixed category lists so train / predict / counterfactual agree
    def _encode(self, X: pd.DataFrame) -> pd.DataFrame:
        X = X.copy()
        for c in CAT_FEATURES:
            X[c] = pd.Categorical(X[c].where(X[c].isin(self.categories[c]), "__other__"),
                                  categories=self.categories[c] + ["__other__"])
        return X[CAT_FEATURES + NUM_FEATURES]

    def _fit_xgb(self, X: pd.DataFrame, y: np.ndarray):
        m = xgb.XGBClassifier(n_estimators=300, max_depth=4, learning_rate=0.05, subsample=0.85,
                              colsample_bytree=0.8, min_child_weight=5, reg_lambda=2.0, tree_method="hist",
                              enable_categorical=True, max_cat_to_onehot=8, eval_metric="logloss", n_jobs=2,
                              random_state=0)
        m.fit(self._encode(X), y)
        return m

    @staticmethod
    def _logistic():
        pre = ColumnTransformer([
            ("cat", OneHotEncoder(handle_unknown="ignore", min_frequency=10), CAT_FEATURES),
            ("num", StandardScaler(), NUM_FEATURES)])
        return make_pipeline(pre, LogisticRegression(max_iter=2000, C=0.5))

    def fit(self, closed: pd.DataFrame) -> "RiskModel":
        closed = closed.sort_values("created_at")
        X = build_features(closed)
        y = closed["failed"].to_numpy()
        self.base_rate = float(y.mean())
        self.n_train = int(len(y))
        for c in CAT_FEATURES:
            vc = X[c].value_counts()
            self.categories[c] = sorted(vc[vc >= 5].index.tolist())

        # --- honest, time-based evaluation
        cut = int(len(X) * 0.8)
        Xtr, Xte, ytr, yte = X.iloc[:cut], X.iloc[cut:], y[:cut], y[cut:]
        metrics = {"n_train": cut, "n_test": int(len(yte)), "base_rate": self.base_rate, "models": {}}
        if len(np.unique(yte)) == 2 and len(np.unique(ytr)) == 2:
            with warnings.catch_warnings():
                warnings.simplefilter("ignore")
                hist_rate = np.full(len(yte), ytr.mean())
                metrics["models"]["historical_rate"] = _scores(yte, hist_rate)
                lr = self._logistic().fit(Xtr, ytr)
                metrics["models"]["logistic_regression"] = _scores(yte, lr.predict_proba(Xte)[:, 1])
                if xgb is not None:
                    mx = self._fit_xgb(Xtr, ytr)
                    p = mx.predict_proba(self._encode(Xte))[:, 1]
                    metrics["models"]["xgboost"] = _scores(yte, p)
                    metrics["lift_top20"] = _lift(yte, p, 0.2)
                    metrics["capture_top20"] = _capture(yte, p, 0.2)
        # pick the best by AUC, then refit on everything
        best = max(metrics["models"], key=lambda k: metrics["models"][k]["auc"] or 0) if metrics["models"] else self.kind
        if best == "historical_rate":
            best = "logistic_regression"
        self.kind = "xgboost" if best == "xgboost" and xgb is not None else "logistic"
        metrics["selected"] = self.kind
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            self.model = self._fit_xgb(X, y) if self.kind == "xgboost" else self._logistic().fit(X, y)
        if self.kind == "logistic":
            self._prepare_linear(X)
            self._train_contrib = self._linear_contribs(X.iloc[-3000:], CAT_FEATURES + NUM_FEATURES)
        self.metrics = metrics
        self.trained_at = datetime.utcnow()
        return self

    def predict(self, X: pd.DataFrame) -> np.ndarray:
        if self.kind == "xgboost":
            return self.model.predict_proba(self._encode(X))[:, 1]
        return self.model.predict_proba(X)[:, 1]

    def explain(self, X: pd.DataFrame, top: int = 3) -> list[list[dict]]:
        """Top risk drivers per row, in log-odds units (positive = increases risk)."""
        names = CAT_FEATURES + NUM_FEATURES
        if self.kind == "xgboost":
            booster = self.model.get_booster()
            dm = xgb.DMatrix(self._encode(X), enable_categorical=True)
            contribs = booster.predict(dm, pred_contribs=True)[:, :-1]
        else:
            contribs = self._linear_contribs(X, names)
        out = []
        for i in range(len(X)):
            row = contribs[i]
            order = np.argsort(-np.abs(row))
            reasons = []
            for j in order[:top + 2]:
                if abs(row[j]) < 0.05:
                    continue
                reasons.append({"feature": names[j], "value": _val(X.iloc[i][names[j]]), "impact": float(row[j])})
                if len(reasons) >= top:
                    break
            out.append(reasons)
        return out

    def _linear_contribs(self, X: pd.DataFrame, names: list[str]) -> np.ndarray:
        """Logistic regression: coef x (value - training mean), summed back per original feature."""
        pre, lr = self.model.steps[0][1], self.model.steps[-1][1]
        Z = pre.transform(X)
        Z = Z.toarray() if hasattr(Z, "toarray") else np.asarray(Z)
        centered = (Z - self._z_mean) * lr.coef_[0]
        out = np.zeros((len(X), len(names)))
        for j, f in enumerate(names):
            out[:, j] = centered[:, self._groups[f]].sum(axis=1)
        return out

    def _prepare_linear(self, X: pd.DataFrame) -> None:
        pre = self.model.steps[0][1]
        Z = pre.transform(X)
        Z = Z.toarray() if hasattr(Z, "toarray") else np.asarray(Z)
        self._z_mean = Z.mean(axis=0)
        fnames = list(pre.get_feature_names_out())
        self._groups = {}
        for f in CAT_FEATURES:
            self._groups[f] = [i for i, n in enumerate(fnames) if n.startswith(f"cat__{f}_")]
        for f in NUM_FEATURES:
            self._groups[f] = [i for i, n in enumerate(fnames) if n == f"num__{f}"]

    def feature_importance(self) -> list[dict]:
        if self.kind == "xgboost":
            gain = self.model.get_booster().get_score(importance_type="total_gain")
        else:
            # mean absolute contribution on recent training rows
            gain = {f: float(np.abs(self._train_contrib[:, j]).mean()) for j, f in enumerate(CAT_FEATURES + NUM_FEATURES)}
        total = sum(gain.values()) or 1
        return sorted([{"feature": k, "importance": v / total} for k, v in gain.items()],
                      key=lambda r: r["importance"], reverse=True)


def _val(v):
    if isinstance(v, (np.floating, float)):
        return float(v)
    if isinstance(v, (np.integer, int)):
        return int(v)
    return str(v)


def _scores(y, p) -> dict:
    p = np.clip(p, 1e-6, 1 - 1e-6)
    try:
        auc = float(roc_auc_score(y, p))
    except ValueError:
        auc = None
    return {"auc": auc, "log_loss": float(log_loss(y, p)), "brier": float(brier_score_loss(y, p))}


def _lift(y, p, frac):
    k = max(1, int(len(p) * frac))
    top = np.argsort(-p)[:k]
    return float(y[top].mean() / max(y.mean(), 1e-9))


def _capture(y, p, frac):
    k = max(1, int(len(p) * frac))
    top = np.argsort(-p)[:k]
    return float(y[top].sum() / max(y.sum(), 1))


def get_model(data: StoreData) -> RiskModel | None:
    if "risk_model" in data.cache:
        return data.cache["risk_model"]
    closed = data.closed
    model = None
    if len(closed) >= MIN_TRAIN and closed["failed"].nunique() == 2:
        model = RiskModel().fit(closed)
    data.cache["risk_model"] = model
    return model


def _action(p: float, reasons: list[dict], best_courier: dict | None, current: str) -> str:
    if best_courier and best_courier["courier"] != current and best_courier["gain"] > 0.06:
        return "switch_courier"
    if p >= 0.55:
        return "call_and_deposit"
    if p >= 0.35:
        return "confirm_by_phone"
    return "ship"


def score_open_orders(data: StoreData, limit: int = 200) -> dict:
    model = get_model(data)
    open_o = data.orders[~data.orders["is_final"]].sort_values("created_at", ascending=False).head(limit)
    if model is None:
        return {"available": False, "orders": [], "reason": "not_enough_history"}
    if open_o.empty:
        return {"available": True, "orders": [], "metrics": model.metrics}
    X = build_features(open_o)
    p = model.predict(X)
    reasons = model.explain(X)
    alts = courier_alternatives(data, model, open_o)
    fee = data.store["return_fee"]
    rows = []
    for (idx, o), pi, rs in zip(open_o.iterrows(), p, reasons):
        alt = alts.get(idx, [])
        best = alt[0] if alt else None
        cur = next((a for a in alt if a["courier"] == o["courier"]), None)
        gain = (best["p_success"] - cur["p_success"]) if best and cur else 0.0
        best_info = {**best, "gain": gain} if best else None
        margin = o["total"] + o["shipping_fee"] - o["shipping_cost"] - o["cogs"]
        rows.append({
            "id": int(o["id"]), "external_id": o["external_id"], "created_at": o["created_at"].isoformat(),
            "customer": o.get("customer_name") or "", "phone": o["phone"], "wilaya": None if pd.isna(o["wilaya"]) else int(o["wilaya"]),
            "courier": o["courier"], "status": o["status"], "total": float(o["total"]), "product": o["main_sku"],
            "risk": float(pi), "level": "high" if pi >= 0.45 else ("medium" if pi >= 0.28 else "low"),
            "reasons": rs, "expected_profit": float((1 - pi) * margin - pi * (o["shipping_cost"] + fee)),
            "best_courier": best_info, "action": _action(float(pi), rs, best_info, o["courier"]),
        })
    rows.sort(key=lambda r: r["risk"], reverse=True)
    expected_fail = float(p.sum())
    return {"available": True, "orders": rows, "metrics": model.metrics, "expected_failures": expected_fail,
            "open_orders": int(len(open_o)), "base_rate": model.base_rate,
            "importance": model.feature_importance()[:10]}


def courier_alternatives(data: StoreData, model: RiskModel, orders: pd.DataFrame) -> dict:
    """For each order, success probability and expected profit with every known courier."""
    couriers = [c for c in model.categories.get("courier", []) if c not in ("—", "", "nan")]
    if not couriers or orders.empty:
        return {}
    fee = data.store["return_fee"]
    costs = _courier_costs(data)
    X = build_features(orders)
    per_courier = {}
    for c in couriers:
        Xc = X.copy()
        Xc["courier"] = c
        per_courier[c] = 1 - model.predict(Xc)
    out = {}
    for k, (idx, o) in enumerate(orders.iterrows()):
        region = o["region"]
        dtype = o["delivery_type"] or "home"
        opts = []
        for c in couriers:
            ps = float(per_courier[c][k])
            cost = costs.get((c, region, dtype), costs.get((c, None, dtype), float(o["shipping_cost"])))
            margin = o["total"] + o["shipping_fee"] - cost - o["cogs"]
            opts.append({"courier": c, "p_success": ps, "cost": float(cost),
                         "expected_profit": float(ps * margin - (1 - ps) * (cost + fee))})
        opts.sort(key=lambda r: r["expected_profit"], reverse=True)
        out[idx] = opts
    return out


def _courier_costs(data: StoreData) -> dict:
    o = data.orders
    if "courier_costs" in data.cache:
        return data.cache["courier_costs"]
    costs = {}
    for (c, r, t), v in o.groupby(["courier", "region", "delivery_type"])["shipping_cost"].median().items():
        costs[(c, r, t)] = float(v)
    for (c, t), v in o.groupby(["courier", "delivery_type"])["shipping_cost"].median().items():
        costs[(c, None, t)] = float(v)
    data.cache["courier_costs"] = costs
    return costs


def score_single(data: StoreData, order: dict) -> dict:
    """Score a hypothetical / incoming order (used by the API and the assistant)."""
    model = get_model(data)
    if model is None:
        return {"available": False}
    o = data.orders
    phone = order.get("phone")
    hist = o[(o["phone"] == phone) & o["is_final"]] if phone else o.iloc[0:0]
    from ..reference import WILAYA_BY_CODE, phone_operator
    wil = int(order.get("wilaya") or 16)
    sku = order.get("sku") or ""
    prod = data.products[data.products["sku"] == sku]
    row = pd.DataFrame([{
        "wilaya": wil, "region": WILAYA_BY_CODE.get(wil, (0, "", "", "center"))[3],
        "courier": order.get("courier") or (o["courier"].mode().iloc[0] if len(o) else "—"),
        "delivery_type": order.get("delivery_type") or "home", "main_sku": sku,
        "main_category": prod["category"].iloc[0] if len(prod) else "", "campaign": order.get("campaign") or "",
        "source": order.get("source") or "meta", "operator": phone_operator(phone),
        "total": float(order.get("total") or (prod["price"].iloc[0] if len(prod) else 3000)),
        "n_items": int(order.get("n_items") or 1), "shipping_fee": float(order.get("shipping_fee") or 600),
        "hour": int(order.get("hour", 20)), "dow": int(order.get("dow", datetime.utcnow().weekday())),
        "prev_orders": len(hist), "prev_delivered": int(hist["delivered"].sum()) if len(hist) else 0,
        "prev_failed": int(hist["failed"].sum()) if len(hist) else 0,
        "shipping_cost": float(order.get("shipping_cost") or 500),
        "cogs": float(prod["cost"].iloc[0]) if len(prod) else 0.0,
    }])
    X = build_features(row)
    p = float(model.predict(X)[0])
    alts = courier_alternatives(data, model, row).get(0, [])
    return {"available": True, "risk": p, "reasons": model.explain(X)[0], "couriers": alts,
            "customer_history": {"orders": len(hist), "delivered": int(hist["delivered"].sum()) if len(hist) else 0}}
