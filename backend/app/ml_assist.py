"""Optional second opinion. If a trained model file exists it may only *raise* concern (send a
case to an officer); it can never lower a rule-based result. Trained on synthetic data by
ml/train_model.py - a placeholder for a clinically validated model."""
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


def features(age, weeks, sys, dia, hb, symptoms) -> list[float]:
    s = set(symptoms or [])
    return [age or 0, weeks or 0, sys or 0, dia or 0, hb or 0] + [1.0 if x in s else 0.0 for x in ALL_SYMPTOMS]


def probability(age, weeks, sys, dia, hb, symptoms) -> float | None:
    model = _load()
    if model is None:
        return None
    try:
        return float(model.predict_proba([features(age, weeks, sys, dia, hb, symptoms)])[0][1])
    except Exception:
        return None
