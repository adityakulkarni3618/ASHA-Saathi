"""Optional second opinion. If a trained model file exists it may only *raise* concern (send a
case to an officer); it can never lower a rule-based result. Trained on synthetic data by
ml/train_model.py - a placeholder for a clinically validated model."""
import json
import os
from functools import lru_cache

from .config import get_settings
from .risk import ALL_SYMPTOMS


@lru_cache
def _load():
    path = get_settings().risk_model_path
    if not os.path.exists(path):
        return None
    try:
        import joblib

        return joblib.load(path)
    except Exception:
        return None


def model_info() -> dict | None:
    path = get_settings().risk_model_path
    meta = os.path.join(os.path.dirname(path), "model_metrics.json")
    if not os.path.exists(meta):
        return None
    try:
        with open(meta, encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return None


_PROT_CODE = {"nil": 0.0, "trace": 0.5, "+1": 1.0, "+2": 2.0}


def features(age, weeks, sys, dia, hb, symptoms, temp_c=None, pulse=None, spo2=None, urine_protein=None) -> list[float]:
    s = set(symptoms or [])
    base = [
        age or 0, weeks or 0, sys or 0, dia or 0, hb or 0,
        temp_c or 37.0, pulse or 80, spo2 or 98, _PROT_CODE.get(urine_protein or "", 0.0),
    ]
    return base + [1.0 if x in s else 0.0 for x in ALL_SYMPTOMS]


def probability(age, weeks, sys, dia, hb, symptoms, temp_c=None, pulse=None, spo2=None, urine_protein=None) -> float | None:
    model = _load()
    if model is None:
        return None
    try:
        return float(model.predict_proba([features(age, weeks, sys, dia, hb, symptoms, temp_c, pulse, spo2, urine_protein)])[0][1])
    except Exception:
        return None
