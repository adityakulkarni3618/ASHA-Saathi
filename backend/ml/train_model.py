"""Train the optional second-opinion model on SYNTHETIC data.

    python ml/train_model.py

Labels come from the same clinical thresholds plus noise, so this model mostly agrees with the
rules. It exists to show the plumbing (explainable gradient-boosted trees that can only raise
concern); replace the data with real, consented, anonymised outcomes and have it clinically
validated before relying on it.
"""
import os
import sys

import joblib
import numpy as np
from sklearn.ensemble import GradientBoostingClassifier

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
    syms = [s for s in ALL_SYMPTOMS if rng.random() < 0.04]
    label = assess(age, weeks, sys_bp, dia_bp, hb, syms).level == "high"
    if rng.random() < 0.03:  # label noise
        label = not label
    X.append(features(age, weeks, sys_bp, dia_bp, hb, syms))
    y.append(int(label))

model = GradientBoostingClassifier(n_estimators=120, max_depth=3, random_state=0).fit(X, y)
os.makedirs(os.path.dirname(__file__), exist_ok=True)
out = os.path.join(os.path.dirname(__file__), "model.joblib")
joblib.dump(model, out)
print(f"saved {out}; positive rate {np.mean(y):.2f}")
