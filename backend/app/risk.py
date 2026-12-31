"""Transparent, rule-based maternal & postnatal risk screening.

Every rule is listed here, produces a coded reason, and is mirrored line-for-line in
frontend/js/risk.js so an ASHA gets the same provisional answer with no network. A parity test
(tests/test_risk_parity.py) runs both implementations on the same inputs.

The thresholds follow the danger signs and high-risk criteria used in MoHFW's Pradhan Mantri
Surakshit Matritva Abhiyan (PMSMA), Home-Based Newborn/Postnatal Care (HBNC/PNC), and ASHA
training material. They are a screening aid, not a diagnosis, and must be reviewed by the
programme's medical officer before any real-world use (see docs/CLINICAL_SAFETY.md).
"""
from dataclasses import dataclass, field

ENGINE_VERSION = "rules-1.3"

CRITICAL_SYMPTOMS = {
    "convulsions", "vaginal_bleeding", "unconscious",
    "heavy_postpartum_bleeding", "newborn_danger",
}
DANGER_SYMPTOMS = {
    "severe_headache", "blurred_vision", "severe_abdominal_pain",
    "reduced_fetal_movement", "leaking_fluid", "breathlessness",
    "high_fever_chills", "foul_discharge",
}
MILD_SYMPTOMS = {"swelling": 15, "fever": 20, "severe_vomiting": 15}
ALL_SYMPTOMS = sorted(CRITICAL_SYMPTOMS | DANGER_SYMPTOMS | set(MILD_SYMPTOMS) | {"labour_pain"})


@dataclass
class Assessment:
    level: str = "low"  # low | watch | high
    score: int = 0
    confidence: int = 95
    uncertain: bool = False
    critical: bool = False
    advice: str = "routine"  # call_108 | refer_phc | wait_officer | revisit_7d | routine
    reasons: list = field(default_factory=list)
    needs_officer: bool = False
    version: str = ENGINE_VERSION

    def as_dict(self) -> dict:
        return {
            "level": self.level, "score": self.score, "confidence": self.confidence,
            "uncertain": self.uncertain, "critical": self.critical, "advice": self.advice,
            "reasons": self.reasons, "needs_officer": self.needs_officer, "version": self.version,
        }


def assess(
    age: int | None,
    weeks: int | None,
    bp_sys: int | None,
    bp_dia: int | None,
    hb: float | None,
    symptoms: list[str] | None,
    entered_via: str = "app",
    readback_confirmed: bool = True,
    visit_type: str = "anc",
    postpartum_days: int | None = None,
    temp_c: float | None = None,
    pulse: int | None = None,
    spo2: int | None = None,
    urine_protein: str | None = None,
    baby_temp_c: float | None = None,
    baby_resp_rate: int | None = None,
    jaundice_seen: bool = False,
) -> Assessment:
    symptoms = {s for s in (symptoms or []) if s in ALL_SYMPTOMS}
    vtype = "pnc" if visit_type == "pnc" else "anc"
    a = Assessment()
    score = 0
    force_high = False
    suspect = False
    conf = 95

    def add(code: str, points: int, severity: str, **params):
        nonlocal score
        score += points
        a.reasons.append({"code": code, "points": points, "severity": severity, "params": params})

    # ---- data quality: implausible values mean "do not trust, ask a human" -------------------
    bp_present = bp_sys is not None and bp_dia is not None
    if (bp_sys is None) != (bp_dia is None):
        suspect = True
        a.reasons.append({"code": "bp_incomplete", "points": 0, "severity": "info", "params": {}})
    if bp_present and not (50 <= bp_sys <= 300 and 30 <= bp_dia <= 200 and bp_dia < bp_sys):
        suspect = True
        bp_present = False
        a.reasons.append({"code": "bp_implausible", "points": 0, "severity": "info",
                          "params": {"sys": bp_sys, "dia": bp_dia}})
    if hb is not None and not (3 <= hb <= 18):
        suspect = True
        a.reasons.append({"code": "hb_implausible", "points": 0, "severity": "info", "params": {"hb": hb}})
        hb = None
    if age is None or not (10 <= age <= 60):
        suspect = True
        a.reasons.append({"code": "age_implausible", "points": 0, "severity": "info", "params": {"age": age}})
    if vtype == "anc":
        if weeks is not None and not (1 <= weeks <= 45):
            suspect = True
            a.reasons.append({"code": "weeks_implausible", "points": 0, "severity": "info", "params": {"weeks": weeks}})
            weeks = None
    else:
        if postpartum_days is not None and not (0 <= postpartum_days <= 42):
            suspect = True
            a.reasons.append({"code": "pnc_days_implausible", "points": 0, "severity": "info", "params": {"days": postpartum_days}})
            postpartum_days = None
    if temp_c is not None and not (34.0 <= temp_c <= 43.0):
        suspect = True
        a.reasons.append({"code": "temp_implausible", "points": 0, "severity": "info", "params": {"temp": temp_c}})
        temp_c = None
    if pulse is not None and not (35 <= pulse <= 220):
        suspect = True
        a.reasons.append({"code": "pulse_implausible", "points": 0, "severity": "info", "params": {"pulse": pulse}})
        pulse = None
    if spo2 is not None and not (50 <= spo2 <= 100):
        suspect = True
        a.reasons.append({"code": "spo2_implausible", "points": 0, "severity": "info", "params": {"spo2": spo2}})
        spo2 = None
    if vtype == "pnc":
        if baby_temp_c is not None and not (32.0 <= baby_temp_c <= 42.0):
            suspect = True
            a.reasons.append({"code": "baby_temp_implausible", "points": 0, "severity": "info", "params": {"temp": baby_temp_c}})
            baby_temp_c = None
        if baby_resp_rate is not None and not (15 <= baby_resp_rate <= 120):
            suspect = True
            a.reasons.append({"code": "baby_resp_implausible", "points": 0, "severity": "info", "params": {"rr": baby_resp_rate}})
            baby_resp_rate = None

    # ---- blood pressure -----------------------------------------------------------------------
    bp_high = False
    if bp_present:
        if bp_sys >= 160 or bp_dia >= 110:
            add("bp_severe", 60, "critical", sys=bp_sys, dia=bp_dia)
            a.critical = True
            force_high = True
            bp_high = True
        elif bp_sys >= 140 or bp_dia >= 90:
            add("bp_high", 45, "high", sys=bp_sys, dia=bp_dia)
            force_high = True
            bp_high = True
        elif bp_sys < 80:
            add("bp_shock", 60, "critical", sys=bp_sys, dia=bp_dia)
            a.critical = True
            force_high = True
        elif bp_sys >= 130 or bp_dia >= 85:
            add("bp_borderline", 15, "watch", sys=bp_sys, dia=bp_dia)
        elif bp_sys < 90:
            add("bp_low", 20, "watch", sys=bp_sys, dia=bp_dia)

    # ---- haemoglobin --------------------------------------------------------------------------
    if hb is not None:
        if hb < 7:
            add("hb_severe", 50, "high", hb=hb)
            force_high = True
        elif hb < 10:
            add("hb_moderate", 25, "watch", hb=hb)
        elif hb < 11:
            add("hb_mild", 10, "info", hb=hb)

    # ---- age / gestation ----------------------------------------------------------------------
    if age is not None and 10 <= age <= 60:
        if age < 18:
            add("age_young", 20, "watch", age=age)
        elif age >= 35:
            add("age_older", 15, "watch", age=age)
    if vtype == "anc" and weeks is not None and weeks >= 42:
        add("post_term", 20, "watch", weeks=weeks)

    # ---- symptoms -----------------------------------------------------------------------------
    for s in sorted(symptoms & CRITICAL_SYMPTOMS):
        add("sym_" + s, 70, "critical")
        a.critical = True
        force_high = True
    for s in sorted(symptoms & DANGER_SYMPTOMS):
        add("sym_" + s, 45, "high")
        force_high = True
    for s, pts in sorted(MILD_SYMPTOMS.items()):
        if s in symptoms:
            add("sym_" + s, pts, "watch")
    if "labour_pain" in symptoms:
        if weeks is not None and weeks < 37:
            add("preterm_labour", 60, "high", weeks=weeks)
        else:
            add("labour_signs", 50, "high")
        force_high = True
    if bp_high and symptoms & {"severe_headache", "blurred_vision", "swelling"}:
        add("preeclampsia_pattern", 10, "critical")
        a.critical = True
        force_high = True

    # ---- expanded vitals & dipstick / newborn ------------------------------------------------
    if temp_c is not None:
        if temp_c >= 38.5:
            add("temp_high_fever", 45, "high", temp=temp_c)
            force_high = True
        elif temp_c >= 38.0:
            add("temp_fever", 20, "watch", temp=temp_c)
        elif temp_c < 35.5:
            add("temp_hypothermia", 45, "high", temp=temp_c)
            force_high = True
    if pulse is not None:
        if pulse >= 120 or pulse < 45:
            add("pulse_critical", 55, "critical", pulse=pulse)
            a.critical = True
            force_high = True
        elif pulse >= 110:
            add("pulse_high", 25, "watch", pulse=pulse)
    if spo2 is not None:
        if spo2 < 92:
            add("spo2_critical", 65, "critical", spo2=spo2)
            a.critical = True
            force_high = True
        elif spo2 < 95:
            add("spo2_low", 45, "high", spo2=spo2)
            force_high = True
    uprot = urine_protein if urine_protein in ("nil", "trace", "+1", "+2") else None
    if uprot == "+2":
        if bp_high or "swelling" in symptoms:
            add("preeclampsia_proteinuria", 50, "critical", val=uprot)
            a.critical = True
        else:
            add("urine_protein_high", 45, "high", val=uprot)
        force_high = True
    elif uprot == "+1":
        if bp_high:
            add("preeclampsia_proteinuria", 45, "high", val=uprot)
            force_high = True
        else:
            add("urine_protein_watch", 20, "watch", val=uprot)

    if vtype == "pnc":
        if baby_temp_c is not None and (baby_temp_c >= 38.0 or baby_temp_c < 35.5):
            add("baby_temp_danger", 50, "high", temp=baby_temp_c)
            force_high = True
        if baby_resp_rate is not None and baby_resp_rate >= 60:
            add("baby_fast_breathing", 60, "critical", rr=baby_resp_rate)
            a.critical = True
            force_high = True
        if jaundice_seen:
            add("baby_jaundice", 45, "high")
            force_high = True

    # ---- confidence ---------------------------------------------------------------------------
    if bp_sys is None and bp_dia is None:
        conf -= 25
        a.reasons.append({"code": "bp_missing", "points": 0, "severity": "info", "params": {}})
    if bp_sys is None and bp_dia is None and hb is None:
        conf -= 15  # a visit with no measurements at all gives us almost nothing to judge
    if vtype == "anc" and weeks is None:
        conf -= 10
    if vtype == "pnc" and postpartum_days is None:
        conf -= 10
    if entered_via == "voice" and not readback_confirmed:
        conf -= 40
        a.reasons.append({"code": "voice_unconfirmed", "points": 0, "severity": "info", "params": {}})
    if suspect:
        conf = min(conf, 30)
    conf = max(5, min(99, conf))

    # ---- decision -----------------------------------------------------------------------------
    a.score = min(100, score)
    if force_high or a.score >= 50:
        a.level = "high"
    elif a.score >= 20:
        a.level = "watch"
    else:
        a.level = "low"
    a.confidence = conf
    a.uncertain = conf < 60
    a.needs_officer = a.level == "high" or a.uncertain

    if a.critical:
        a.advice = "call_108"
    elif a.level == "high":
        a.advice = "refer_phc"
    elif a.uncertain:
        a.advice = "wait_officer"
    elif a.level == "watch":
        a.advice = "revisit_7d"
    else:
        a.advice = "routine"
    return a
