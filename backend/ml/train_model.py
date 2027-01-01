"""Train the optional second-opinion model on SYNTHETIC data.

    python ml/train_model.py

Labels come from the same clinical thresholds plus noise, so this model mostly agrees with the
rules. It exists to show the plumbing (explainable gradient-boosted trees that can only raise
concern); replace the data with real, consented, anonymised outcomes and have it clinically
validated before relying on it.
"""
import json
import os
import sys

import joblib
import numpy as np
from sklearn.ensemble import GradientBoostingClassifier
from sklearn.metrics import recall_score, roc_auc_score
from sklearn.model_selection import train_test_split

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from app.ml_assist import features  # noqa: E402
from app.risk import ALL_SYMPTOMS, assess  # noqa: E402

rng = np.random.default_rng(42)
X, y = [], []
for _ in range(6000):
    age = int(rng.integers(15, 45))
    weeks = int(rng.integers(8, 41))
    sys_bp = int(rng.normal(116, 17))
    dia_bp = int(sys_bp * rng.uniform(0.6, 0.72))
    hb = round(float(rng.normal(10.6, 1.8)), 1)
    temp_c = round(float(rng.normal(37.0, 0.7)), 1)
    pulse = int(rng.normal(84, 15))
    spo2 = int(min(100, max(82, rng.normal(97.5, 2.2))))
    uprot = str(rng.choice(["nil", "trace", "+1", "+2"], p=[0.72, 0.14, 0.10, 0.04]))
    syms = [s for s in ALL_SYMPTOMS if rng.random() < 0.04]
    label = assess(age, weeks, sys_bp, dia_bp, hb, syms, temp_c=temp_c, pulse=pulse, spo2=spo2, urine_protein=uprot).level == "high"
    if rng.random() < 0.03:  # label noise
        label = not label
    X.append(features(age, weeks, sys_bp, dia_bp, hb, syms, temp_c=temp_c, pulse=pulse, spo2=spo2, urine_protein=uprot))
    y.append(int(label))

X_tr, X_te, y_tr, y_te = train_test_split(X, y, test_size=0.2, random_state=42, stratify=y)
model = GradientBoostingClassifier(n_estimators=120, max_depth=3, random_state=0).fit(X_tr, y_tr)
probs = model.predict_proba(X_te)[:, 1]
preds = (probs >= 0.5).astype(int)

feature_names = ["age", "weeks", "bp_sys", "bp_dia", "hb", "temp_c", "pulse", "spo2", "urine_protein"] + ALL_SYMPTOMS
top_features = sorted(
    [{"feature": n, "importance": round(float(imp), 4)} for n, imp in zip(feature_names, model.feature_importances_)],
    key=lambda x: -x["importance"],
)[:8]

os.makedirs(os.path.dirname(__file__), exist_ok=True)
out = os.path.join(os.path.dirname(__file__), "model.joblib")
joblib.dump(model, out)
metrics = {
    "synthetic_only": True,
    "samples": len(y),
    "positive_rate": round(float(np.mean(y)), 3),
    "holdout_roc_auc": round(float(roc_auc_score(y_te, probs)), 4),
    "holdout_recall": round(float(recall_score(y_te, preds)), 4),
    "top_features": top_features,
}
with open(os.path.join(os.path.dirname(__file__), "model_metrics.json"), "w", encoding="utf-8") as f:
    json.dump(metrics, f, indent=2)
print(f"saved {out}; auc={metrics['holdout_roc_auc']} recall={metrics['holdout_recall']}")
