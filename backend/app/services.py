"""Domain logic. Routers stay thin; everything that changes state lives here, runs inside the
caller's transaction, and writes its audit entry in that same transaction."""
import secrets
from datetime import datetime, timedelta

from sqlalchemy import delete, func, or_, select
from sqlalchemy.orm import Session

from . import audit, events, ml_assist, webpush
from .config import get_settings
from .db import iso, utcnow
from .integrations import ambulance, phc, sms_gateway
from .models import PHC, ConsentRecord, Referral, SmsMessage, User, Village, Visit, Woman
from .risk import assess
from .security import (
    decrypt, encrypt, mask_phone, new_code, normalize_code, normalize_phone, subject_hash, valid_code,
)
from .sms_templates import render


class OpError(Exception):
    def __init__(self, code: str, message: str = "", status: int = 400):
        super().__init__(message or code)
        self.code, self.message, self.status = code, message or code, status


def _is_pg(db: Session) -> bool:
    bind = db.get_bind()
    return bind is not None and bind.dialect.name == "postgresql"


# ------------------------------------------------------------------------------------------- SMS
def queue_sms(db: Session, phone: str | None, body: str, purpose: str, subject: str | None = None):
    phone = normalize_phone(phone)
    if not phone:
        return None
    msg = SmsMessage(to_enc=encrypt(phone), to_masked=mask_phone(phone), body=body, purpose=purpose, subject_hash=subject)
    db.add(msg)
    db.flush()
    return msg


def dispatch_outbox(db: Session, limit: int = 50) -> int:
    sent = 0
    now = utcnow()
    q = (
        select(SmsMessage)
        .where(
            SmsMessage.status == "queued",
            SmsMessage.attempts < 5,
            or_(SmsMessage.next_retry_at.is_(None), SmsMessage.next_retry_at <= now),
        )
        .order_by(SmsMessage.id)
        .limit(limit)
    )
    if _is_pg(db):
        q = q.with_for_update(skip_locked=True)
    rows = db.execute(q).scalars().all()
    for m in rows:
        m.attempts += 1
        try:
            ok, ref, err = sms_gateway.send_with_receipt(decrypt(m.to_enc) or "", m.body)
            if ok:
                m.status, m.sent_at, m.provider_ref, m.last_error, m.next_retry_at = "sent", now, ref, None, None
                sent += 1
            else:
                m.last_error = err
                if m.attempts >= 5:
                    m.status = "failed"
                    m.next_retry_at = None
                else:
                    m.next_retry_at = now + timedelta(minutes=2 ** (m.attempts - 1))
        except Exception as exc:
            m.last_error = str(exc)[:180]
            if m.attempts >= 5:
                m.status = "failed"
                m.next_retry_at = None
            else:
                m.next_retry_at = now + timedelta(minutes=2 ** (m.attempts - 1))
    db.commit()
    return sent


# ----------------------------------------------------------------------------------------- views
def status_label(woman: Woman) -> str:
    visit = woman.visits[0] if woman.visits else None
    if visit is None:
        return "Registered"
    ref = visit.referral
    if ref is None:
        return "Received"
    return {"pending": "Under review", "approved": "Referred", "rejected": "Reviewed"}[ref.status]


def visit_view(v: Visit) -> dict:
    ref = v.referral
    return {
        "id": v.id, "client_uuid": v.client_uuid, "visit_date": iso(v.visit_date),
        "visit_type": v.visit_type, "postpartum_days": v.postpartum_days, "weeks": v.weeks,
        "bp_sys": v.bp_sys, "bp_dia": v.bp_dia, "hb": v.hb,
        "temp_c": v.temp_c, "pulse": v.pulse, "spo2": v.spo2, "urine_protein": v.urine_protein,
        "baby_temp_c": v.baby_temp_c, "baby_resp_rate": v.baby_resp_rate,
        "kmc_started": bool(v.kmc_started), "jaundice_seen": bool(v.jaundice_seen),
        "baby_weight_kg": v.baby_weight_kg, "immunisations_given": v.immunisations_given or [],
        "attachment_b64": v.attachment_b64,
        "symptoms": v.symptoms,
        "ifa_given": v.ifa_given, "td_dose": v.td_dose, "calcium_given": bool(v.calcium_given),
        "birth_doses_given": v.birth_doses_given or [], "notes": v.notes or "",
        "entered_via": v.entered_via, "assisted": v.assisted,
        "risk": {"level": v.risk_level, "score": v.risk_score, "confidence": v.confidence, "uncertain": v.uncertain,
                 "critical": v.critical, "advice": v.advice, "reasons": v.reasons, "version": v.engine_version},
        "referral": None if ref is None else {
            "id": ref.id, "status": ref.status, "due_at": iso(ref.due_at), "escalated": ref.escalated_at is not None,
            "decided_at": iso(ref.decided_at), "decision_note": ref.decision_note, "external_ref": ref.external_ref,
            "outcome": ref.outcome, "outcome_note": ref.outcome_note, "outcome_at": iso(ref.outcome_at),
            "transport_status": ref.transport_status or "none",
            "transport_updated_at": iso(ref.transport_updated_at),
            "ambulance_ref": ref.ambulance_ref,
            "teleconsult_url": ref.teleconsult_url,
            "fru_token": ref.fru_token,
        },
    }


def woman_view(w: Woman, with_visits: bool = False) -> dict:
    now = utcnow()
    overdue_days = None
    if w.next_visit_due and w.next_visit_due < now:
        overdue_days = max(1, int((now - w.next_visit_due).total_seconds() // 86400))
    d = {
        "id": w.id, "client_uuid": w.client_uuid, "code": w.code, "display_name": w.display_name, "age": w.age,
        "village": w.village.name if w.village else None, "village_id": w.village_id,
        "has_phone": bool(w.phone_enc), "has_family_phone": bool(getattr(w, "family_phone_enc", None)),
        "consent_at": iso(w.consent_at), "consent_language": w.consent_language, "assisted": w.assisted,
        "gravida": w.gravida, "high_risk_history": w.high_risk_history,
        "td_status": w.td_status, "ifa_tablets": w.ifa_tablets or 0,
        "birth_doses": w.birth_doses or [],
        "baby_weights": w.baby_weights or [], "immunisations": w.immunisations or [],
        "blood_group": w.blood_group, "rh_negative": bool(w.blood_group and w.blood_group.endswith("-")),
        "edd_date": iso(w.edd_date), "missed_reason": w.missed_reason, "missed_at": iso(w.missed_at),
        "birth_plan": w.birth_plan or {},
        "last_visit_at": iso(w.last_visit_at), "last_level": w.last_level, "last_uncertain": w.last_uncertain,
        "next_visit_due": iso(w.next_visit_due), "delivery_date": iso(w.delivery_date),
        "delivery_outcome": w.delivery_outcome, "birth_weight_kg": w.birth_weight_kg,
        "overdue_days": overdue_days,
        "status": status_label(w),
    }
    if with_visits:
        d["visits"] = [visit_view(v) for v in w.visits]
    return d


def _compute_trend(v: Visit, prior_visits: list[Visit]) -> dict | None:
    prev = prior_visits[0] if prior_visits else None
    if prev is None:
        return None
    bp_sys_delta = (v.bp_sys - prev.bp_sys) if (v.bp_sys is not None and prev.bp_sys is not None) else None
    bp_dia_delta = (v.bp_dia - prev.bp_dia) if (v.bp_dia is not None and prev.bp_dia is not None) else None
    hb_delta = round(v.hb - prev.hb, 1) if (v.hb is not None and prev.hb is not None) else None
    return {
        "prev_visit_date": iso(prev.visit_date),
        "prev_bp": f"{prev.bp_sys}/{prev.bp_dia}" if prev.bp_sys else None,
        "prev_hb": prev.hb,
        "bp_sys_delta": bp_sys_delta,
        "bp_dia_delta": bp_dia_delta,
        "hb_delta": hb_delta,
    }


def case_view(ref: Referral) -> dict:
    v, w = ref.visit, ref.woman
    now = utcnow()
    prior = [x for x in w.visits if x.id != v.id]
    history = [
        {"visit_date": iso(x.visit_date), "level": x.risk_level, "bp": f"{x.bp_sys}/{x.bp_dia}" if x.bp_sys else None, "hb": x.hb}
        for x in prior
    ][:5]
    return {
        "id": ref.id, "status": ref.status, "created_at": iso(ref.created_at), "due_at": iso(ref.due_at),
        "minutes_left": int((ref.due_at - now).total_seconds() // 60) if ref.status == "pending" else None,
        "escalated": ref.escalated_at is not None, "decided_at": iso(ref.decided_at), "decision_note": ref.decision_note,
        "external_ref": ref.external_ref,
        "outcome": ref.outcome, "outcome_note": ref.outcome_note, "outcome_at": iso(ref.outcome_at),
        "transport_status": ref.transport_status or "none",
        "transport_updated_at": iso(ref.transport_updated_at),
        "ambulance_ref": ref.ambulance_ref,
        "teleconsult_url": ref.teleconsult_url,
        "fru_token": ref.fru_token,
        "woman": {"code": w.code, "display_name": w.display_name, "age": w.age, "village": w.village.name if w.village else None,
                  "asha": w.asha.full_name, "assisted": w.assisted, "gravida": w.gravida, "high_risk_history": w.high_risk_history,
                  "blood_group": w.blood_group, "rh_negative": bool(w.blood_group and w.blood_group.endswith("-")),
                  "edd_date": iso(w.edd_date), "birth_plan": w.birth_plan or {},
                  "delivery_date": iso(w.delivery_date), "delivery_outcome": w.delivery_outcome, "birth_weight_kg": w.birth_weight_kg},
        "visit": visit_view(v), "trend": _compute_trend(v, prior), "history": history,
    }


# -------------------------------------------------------------------------------------- consent
def _parse_dt(value, default: datetime) -> datetime:
    """Accept an ISO string from a client and return naive UTC."""
    if not value:
        return default
    try:
        dt = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return default
    if dt.tzinfo is not None:
        dt = (dt - dt.utcoffset()).replace(tzinfo=None)
    return dt


# ---------------------------------------------------------------------------------------- women
def create_woman(db: Session, actor: User, op: dict) -> tuple[Woman, bool]:
    if actor.role != "asha" or not actor.phc_id:
        raise OpError("forbidden", "Only an ASHA can register a woman.", 403)
    existing = db.execute(select(Woman).where(Woman.client_uuid == op["client_uuid"])).scalar_one_or_none()
    if existing:
        if existing.asha_id != actor.id:
            raise OpError("forbidden", "This record belongs to another ASHA.", 403)
        return existing, False

    consent = op.get("consent") or {}
    if not consent.get("given") or not consent.get("read_back_confirmed"):
        raise OpError("consent_required", "No consent, no record: consent must be given and read back.")
    name = (op.get("display_name") or "").strip()
    if not name or len(name) > 80:
        raise OpError("validation", "Name (first name or nickname) is required.")
    age = op.get("age")
    if not isinstance(age, int) or not 10 <= age <= 60:
        raise OpError("validation", "Age must be between 10 and 60.")
    village_id = op.get("village_id")
    if village_id is not None:
        v = db.get(Village, village_id)
        if v is None or v.phc_id != actor.phc_id:
            raise OpError("validation", "Village is not in your PHC area.")

    code = normalize_code(op.get("code") or "")
    if not valid_code(code) or db.execute(select(Woman).where(Woman.code == code)).scalar_one_or_none():
        code = new_code()
        while db.execute(select(Woman).where(Woman.code == code)).scalar_one_or_none():
            code = new_code()

    phone = normalize_phone(op.get("phone"))
    fam_phone = normalize_phone(op.get("family_phone"))
    method = consent.get("method") if consent.get("method") in ("spoken", "assisted") else "spoken"
    lang = consent.get("language") if consent.get("language") in ("mr", "hi", "en") else "mr"
    gravida = op.get("gravida") if isinstance(op.get("gravida"), int) and 1 <= op["gravida"] <= 20 else None
    td_status = op.get("td_status") if op.get("td_status") in ("none", "td1", "td2", "booster") else None
    ifa_tabs = op.get("ifa_tablets") if isinstance(op.get("ifa_tablets"), int) and 0 <= op["ifa_tablets"] <= 500 else 0
    edd_dt = _parse_dt(op.get("edd_date"), None) if op.get("edd_date") else None
    bp_raw = op.get("birth_plan") or {}
    birth_plan = {
        "facility": str(bp_raw.get("facility") or "")[:120],
        "transport_ready": bool(bp_raw.get("transport_ready", False)),
        "blood_donor": bool(bp_raw.get("blood_donor", False)),
        "mcp_card_ready": bool(bp_raw.get("mcp_card_ready", False)),
    } if isinstance(bp_raw, dict) else {}
    bg = op.get("blood_group") if op.get("blood_group") in ("A+", "A-", "B+", "B-", "AB+", "AB-", "O+", "O-") else None
    w = Woman(
        client_uuid=op["client_uuid"], code=code, asha_id=actor.id, phc_id=actor.phc_id, village_id=village_id,
        display_name=name, age=age, phone_enc=encrypt(phone), phone_hash=subject_hash(phone) if phone else None,
        family_phone_enc=encrypt(fam_phone) if fam_phone else None,
        abha_ref=(op.get("abha_ref") or None), consent_at=_parse_dt(consent.get("given_at"), utcnow()),
        consent_method=method, consent_language=lang, assisted=method == "assisted",
        gravida=gravida, high_risk_history=bool(op.get("high_risk_history", False)),
        blood_group=bg, td_status=td_status, ifa_tablets=ifa_tabs, birth_doses=[], baby_weights=[], immunisations=[],
        edd_date=edd_dt, birth_plan=birth_plan,
    )
    db.add(w)
    db.flush()
    db.add(ConsentRecord(subject_hash=subject_hash(code), event="given", method=method, language=lang,
                         read_back_confirmed=True, recorded_by_id=actor.id))
    audit.log(db, actor, "woman_registered", "woman", subject_hash(code),
              {"consent_method": method, "language": lang, "has_phone": bool(phone), "client_code_kept": code == normalize_code(op.get("code") or "")})
    return w, True


def find_woman(db: Session, actor: User, code: str) -> Woman:
    w = db.execute(select(Woman).where(Woman.code == normalize_code(code))).scalar_one_or_none()
    if w is None:
        raise OpError("not_found", "No active record for this code (it may have been withdrawn).", 404)
    if actor.role == "asha" and w.asha_id != actor.id:
        raise OpError("forbidden", "This woman is not on your list.", 403)
    if actor.role == "officer" and w.phc_id != actor.phc_id:
        raise OpError("forbidden", "Outside your PHC.", 403)
    return w


def withdraw_consent(db: Session, actor: User | None, woman: Woman, via: str) -> dict:
    """Erase everything about her. Only a pseudonymous proof-of-consent record and an audit entry
    (which contains no personal data) remain."""
    h = subject_hash(woman.code)
    n_visits = len(woman.visits)
    phc_id = woman.phc_id
    db.execute(delete(SmsMessage).where(SmsMessage.subject_hash == h))
    db.add(ConsentRecord(subject_hash=h, event="withdrawn", method=via, language=woman.consent_language,
                         recorded_by_id=actor.id if actor else None))
    audit.log(db, actor, "consent_withdrawn", "woman", h, {"via": via, "visits_erased": n_visits})
    db.delete(woman)  # ORM cascade removes visits and their referrals
    db.flush()
    events.queue_notify(db, phc_id)
    return {"erased": True, "visits_erased": n_visits}


def record_delivery(db: Session, actor: User, op: dict) -> tuple[Woman, bool]:
    if actor.role != "asha":
        raise OpError("forbidden", "Only an ASHA can record delivery details.", 403)
    woman = find_woman(db, actor, op.get("woman_code", ""))
    now = utcnow()
    del_dt = min(_parse_dt(op.get("delivery_date"), now), now + timedelta(days=1))
    outcome = op.get("delivery_outcome") if op.get("delivery_outcome") in ("live_birth", "stillbirth", "miscarriage") else "live_birth"
    bw_raw = op.get("birth_weight_kg")
    bw = round(float(bw_raw), 2) if isinstance(bw_raw, (int, float)) and not isinstance(bw_raw, bool) else None
    if bw is not None and not (0.4 <= bw <= 6.5):
        raise OpError("validation", "Birth weight must be between 0.4 and 6.5 kg.")

    if (
        woman.delivery_outcome == outcome
        and woman.delivery_date is not None
        and woman.delivery_date.date() == del_dt.date()
        and woman.birth_weight_kg == bw
    ):
        return woman, False

    woman.delivery_date = del_dt
    woman.delivery_outcome = outcome
    woman.birth_weight_kg = bw
    elapsed = max(0, (now.date() - del_dt.date()).days)
    due_days = 1 if (bw is not None and bw < 2.0) else (3 if elapsed <= 7 else 7)
    woman.next_visit_due = now + timedelta(days=due_days)

    h = subject_hash(woman.code)
    audit.log(db, actor, "delivery_recorded", "woman", h, {"outcome": outcome, "lbw": bool(bw is not None and bw < 2.5)})
    return woman, True


def update_birth_plan(db: Session, actor: User, op: dict) -> tuple[Woman, bool]:
    if actor.role != "asha":
        raise OpError("forbidden", "Only an ASHA can update birth preparedness.", 403)
    woman = find_woman(db, actor, op.get("woman_code", ""))
    bp_raw = op.get("birth_plan") or {}
    plan = {
        "facility": str(bp_raw.get("facility") or "").strip()[:120],
        "transport_ready": bool(bp_raw.get("transport_ready", False)),
        "blood_donor": bool(bp_raw.get("blood_donor", False)),
        "mcp_card_ready": bool(bp_raw.get("mcp_card_ready", False)),
    }
    edd_dt = _parse_dt(op.get("edd_date"), None) if op.get("edd_date") else woman.edd_date
    if (woman.birth_plan or {}) == plan and woman.edd_date == edd_dt:
        return woman, False
    woman.birth_plan = plan
    woman.edd_date = edd_dt
    h = subject_hash(woman.code)
    audit.log(db, actor, "birth_plan_updated", "woman", h, {
        "transport_ready": plan["transport_ready"],
        "blood_donor": plan["blood_donor"],
        "mcp_card_ready": plan["mcp_card_ready"],
    })
    return woman, True


def log_missed_visit(db: Session, actor: User, op: dict) -> tuple[Woman, bool]:
    if actor.role != "asha":
        raise OpError("forbidden", "Only an ASHA can reschedule visits.", 403)
    woman = find_woman(db, actor, op.get("woman_code", ""))
    reason = op.get("missed_reason")
    if reason not in ("maika", "hospitalized", "refused", "unavailable"):
        raise OpError("validation", "Invalid missed visit reason.")
    now = utcnow()
    due_dt = _parse_dt(op.get("next_visit_due"), now + timedelta(days=3))
    woman.missed_reason = reason
    woman.missed_at = now
    woman.next_visit_due = due_dt
    h = subject_hash(woman.code)
    audit.log(db, actor, "visit_rescheduled", "woman", h, {"reason": reason})
    return woman, True


# ----------------------------------------------------------------------------------------- visits
def _next_visit_due(visit_date: datetime, level: str, uncertain: bool, weeks: int | None, visit_type: str = "anc", postpartum_days: int | None = None) -> datetime:
    if level == "high" or uncertain:
        days = 1
    elif visit_type == "pnc":
        days = 3 if (postpartum_days is not None and postpartum_days <= 7) else 7
    elif level == "watch" or (weeks is not None and weeks >= 36):
        days = 7
    elif weeks is not None and weeks >= 28:
        days = 14
    else:
        days = 28
    return visit_date + timedelta(days=days)


def record_visit(db: Session, actor: User, op: dict) -> tuple[Visit, bool]:
    if actor.role != "asha":
        raise OpError("forbidden", "Only an ASHA can record a visit.", 403)
    existing = db.execute(select(Visit).where(Visit.client_uuid == op["client_uuid"])).scalar_one_or_none()
    if existing:
        if existing.asha_id != actor.id:
            raise OpError("forbidden", "This record belongs to another ASHA.", 403)
        return existing, False

    woman = find_woman(db, actor, op.get("woman_code", ""))
    now = utcnow()
    captured = _parse_dt(op.get("captured_at"), now)
    visit_date = min(_parse_dt(op.get("visit_date"), captured), now + timedelta(days=1))
    symptoms = [s for s in (op.get("symptoms") or []) if isinstance(s, str)]
    via = op.get("entered_via") if op.get("entered_via") in ("app", "voice", "sms", "ivr", "whatsapp") else "app"
    readback = bool(op.get("readback_confirmed", True))

    def _int(x):
        return int(x) if isinstance(x, (int, float)) and not isinstance(x, bool) else None

    def _flt(x):
        return round(float(x), 1) if isinstance(x, (int, float)) and not isinstance(x, bool) else None

    weeks, sys_, dia = _int(op.get("weeks")), _int(op.get("bp_sys")), _int(op.get("bp_dia"))
    visit_type = "pnc" if op.get("visit_type") == "pnc" else "anc"
    postpartum_days = _int(op.get("postpartum_days"))
    if visit_type == "pnc" and postpartum_days is None and woman.delivery_date is not None:
        postpartum_days = max(0, min(42, (visit_date.date() - woman.delivery_date.date()).days))
    hb = _flt(op.get("hb"))
    temp_c = _flt(op.get("temp_c"))
    pulse = _int(op.get("pulse"))
    spo2 = _int(op.get("spo2"))
    urine_protein = op.get("urine_protein") if op.get("urine_protein") in ("nil", "trace", "+1", "+2") else None
    baby_temp_c = _flt(op.get("baby_temp_c")) if visit_type == "pnc" else None
    baby_resp_rate = _int(op.get("baby_resp_rate")) if visit_type == "pnc" else None
    kmc_started = bool(op.get("kmc_started", False)) if visit_type == "pnc" else False
    jaundice_seen = bool(op.get("jaundice_seen", False)) if visit_type == "pnc" else False
    bw_visit = round(float(op["baby_weight_kg"]), 2) if visit_type == "pnc" and isinstance(op.get("baby_weight_kg"), (int, float)) and not isinstance(op.get("baby_weight_kg"), bool) and 0.4 <= float(op["baby_weight_kg"]) <= 12.0 else None
    imm_given = sorted({x for x in (op.get("immunisations_given") or []) if x in ("opv1", "penta1", "rota1", "ipv1", "opv2", "penta2", "measles1")})
    att_raw = op.get("attachment_b64")
    attachment_b64 = None
    if isinstance(att_raw, str) and att_raw.startswith(("data:image/jpeg;base64,", "data:image/png;base64,", "data:image/webp;base64,")) and len(att_raw) <= 220000:
        attachment_b64 = att_raw

    a = assess(
        woman.age, weeks, sys_, dia, hb, symptoms,
        entered_via=via, readback_confirmed=readback,
        visit_type=visit_type, postpartum_days=postpartum_days,
        temp_c=temp_c, pulse=pulse, spo2=spo2, urine_protein=urine_protein,
        baby_temp_c=baby_temp_c, baby_resp_rate=baby_resp_rate, jaundice_seen=jaundice_seen,
    )
    prob = ml_assist.probability(woman.age, weeks, sys_, dia, hb, symptoms, temp_c=temp_c, pulse=pulse, spo2=spo2, urine_protein=urine_protein)
    if prob is not None and prob >= 0.5 and a.level == "low":
        # the model may only raise concern: send to a human, never downgrade a rule result
        a.reasons.append({"code": "model_flag", "points": 0, "severity": "info", "params": {"p": round(prob, 2)}})
        a.uncertain, a.needs_officer = True, True
        a.advice = "wait_officer" if a.advice == "routine" else a.advice

    # Trajectory check against prior visit (surfaces rapid deterioration without mutating pure assess())
    prev = db.execute(
        select(Visit).where(Visit.woman_id == woman.id, Visit.visit_date < visit_date).order_by(Visit.visit_date.desc()).limit(1)
    ).scalar_one_or_none()
    if prev is not None:
        if sys_ is not None and prev.bp_sys is not None and (
            sys_ - prev.bp_sys >= 30 or (dia is not None and prev.bp_dia is not None and dia - prev.bp_dia >= 15)
        ):
            a.reasons.append({"code": "trend_bp_jump", "points": 0, "severity": "watch",
                              "params": {"prev_sys": prev.bp_sys, "prev_dia": prev.bp_dia, "sys": sys_, "dia": dia}})
        if hb is not None and prev.hb is not None and (prev.hb - hb >= 1.5):
            a.reasons.append({"code": "trend_hb_drop", "points": 0, "severity": "watch",
                              "params": {"prev_hb": prev.hb, "hb": hb}})
    if woman.high_risk_history:
        a.reasons.append({"code": "high_risk_history", "points": 0, "severity": "info", "params": {}})
    if woman.blood_group and woman.blood_group.endswith("-"):
        a.reasons.append({"code": "rh_negative_antid", "points": 0, "severity": "info", "params": {"bg": woman.blood_group}})

    ifa_given = _int(op.get("ifa_given"))
    if ifa_given is not None:
        ifa_given = max(0, min(ifa_given, 360))
    td_dose = op.get("td_dose") if op.get("td_dose") in ("td1", "td2", "booster") else None
    calcium_given = bool(op.get("calcium_given", False))
    birth_doses_given = sorted({d for d in (op.get("birth_doses_given") or []) if d in ("bcg", "opv0", "hepb")})
    notes = str(op.get("notes") or "").strip()[:500]

    v = Visit(
        client_uuid=op["client_uuid"], woman_id=woman.id, asha_id=actor.id, visit_date=visit_date, captured_at=captured,
        visit_type=visit_type, postpartum_days=postpartum_days,
        weeks=weeks, bp_sys=sys_, bp_dia=dia, hb=hb,
        temp_c=temp_c, pulse=pulse, spo2=spo2, urine_protein=urine_protein,
        baby_temp_c=baby_temp_c, baby_resp_rate=baby_resp_rate, kmc_started=kmc_started, jaundice_seen=jaundice_seen,
        baby_weight_kg=bw_visit, immunisations_given=imm_given,
        attachment_b64=attachment_b64,
        symptoms=sorted(set(symptoms)), entered_via=via,
        readback_confirmed=readback, assisted=bool(op.get("assisted")),
        ifa_given=ifa_given, td_dose=td_dose, calcium_given=calcium_given, birth_doses_given=birth_doses_given,
        notes=notes,
        risk_level=a.level, risk_score=a.score,
        confidence=a.confidence, uncertain=a.uncertain, critical=a.critical, reasons=a.reasons, advice=a.advice,
        engine_version=a.version + ("+model" if prob is not None else ""),
    )
    db.add(v)
    db.flush()
    if ifa_given:
        woman.ifa_tablets = (woman.ifa_tablets or 0) + ifa_given
    if td_dose:
        woman.td_status = td_dose
    if birth_doses_given:
        woman.birth_doses = sorted(set(woman.birth_doses or []) | set(birth_doses_given))
    if bw_visit is not None:
        wlist = list(woman.baby_weights or [])
        wlist.append({"date": iso(visit_date), "day": postpartum_days, "kg": bw_visit})
        woman.baby_weights = wlist[-20:]
    if imm_given:
        woman.immunisations = sorted(set(woman.immunisations or []) | set(imm_given))
    if visit_type == "anc" and weeks and woman.edd_date is None:
        woman.edd_date = visit_date + timedelta(weeks=max(0, 40 - weeks))
    if visit_type == "pnc" and woman.delivery_date is None:
        woman.delivery_date = visit_date - timedelta(days=postpartum_days or 0)
    if woman.last_visit_at is None or visit_date >= woman.last_visit_at:
        woman.last_visit_at, woman.last_level, woman.last_uncertain = visit_date, a.level, a.uncertain
        woman.next_visit_due = _next_visit_due(visit_date, a.level, a.uncertain, weeks, visit_type, postpartum_days)
        woman.missed_reason = None
        woman.missed_at = None

    h = subject_hash(woman.code)
    audit.log(db, actor, "visit_recorded", "visit", h,
              {"level": a.level, "score": a.score, "confidence": a.confidence, "uncertain": a.uncertain,
               "via": via, "engine": v.engine_version, "late_sync_min": int((now - captured).total_seconds() // 60)})

    if a.needs_officer:
        phc_row = db.get(PHC, woman.phc_id)
        sla_minutes = (phc_row.sla_minutes if phc_row and phc_row.sla_minutes else get_settings().sla_minutes)
        away_fru = bool(phc_row and phc_row.duty_status == "away_fru")
        ref = Referral(
            visit_id=v.id,
            woman_id=woman.id,
            phc_id=woman.phc_id,
            due_at=now + timedelta(minutes=sla_minutes),
            escalated_at=now if away_fru else None,
            teleconsult_url=f"{get_settings().teleconsult_base_url.rstrip('/')}/asha-saathi-{secrets.token_hex(6)}",
        )
        db.add(ref)
        db.flush()
        events.queue_notify(db, woman.phc_id)
        webpush.queue_push_notification(
            db,
            phc_id=woman.phc_id,
            roles=("officer", "admin"),
            body={
                "title": "ASHA Saathi: CRITICAL Referral" if a.critical else "ASHA Saathi: New Case for Review",
                "body": (
                    "PHC marked Away-FRU: case auto-escalated to coordinator."
                    if away_fru
                    else ("Immediate PHC officer decision required." if a.critical else "A case was added to your PHC review queue.")
                ),
                "tag": "asha-critical" if a.critical else "asha-queue",
                "url": "/#/queue",
            },
        )
        audit.log(db, None, "referral_opened", "referral", h, {"referral_id": ref.id, "reason": "critical" if a.critical else ("high" if a.level == "high" else "uncertain"), "away_auto_escalated": away_fru})
        queue_sms(db, decrypt(woman.phone_enc), render("under_review", woman.consent_language, code=woman.code), "under_review", h)
        if away_fru and phc_row and phc_row.coordinator_phone_enc:
            queue_sms(
                db,
                decrypt(phc_row.coordinator_phone_enc),
                render("coordinator_escalated", "en", code=woman.code, phc=phc_row.name, minutes=0),
                "coordinator_escalated",
                h,
            )
            audit.log(db, None, "referral_escalated", "referral", h, {"referral_id": ref.id, "reason": "phc_away_fru"})
        if a.critical:
            amb = ambulance.prompt_108(True)
            audit.log(db, None, "ambulance_prompted", "visit", h, {"number": amb["number"], "auto_dispatch": False})
            queue_sms(db, decrypt(woman.phone_enc), render("call_108", woman.consent_language, code=woman.code), "call_108", h)
            if getattr(woman, "family_phone_enc", None):
                queue_sms(db, decrypt(woman.family_phone_enc), render("family_108", woman.consent_language, code=woman.code), "family_108", h)
    return v, True


# ------------------------------------------------------------------------------------- referrals
def decide_referral(db: Session, officer: User, referral_id: int, decision: str, note: str) -> Referral:
    if officer.role not in ("officer", "admin"):
        raise OpError("forbidden", "Only a PHC officer can decide a referral.", 403)
    ref = db.get(Referral, referral_id)
    if ref is None or (officer.role == "officer" and ref.phc_id != officer.phc_id):
        raise OpError("not_found", "Referral not found.", 404)
    if ref.status != "pending":
        raise OpError("already_decided", f"Already {ref.status}.", 409)
    note = (note or "").strip()
    if decision not in ("approve", "reject"):
        raise OpError("validation", "Decision must be approve or reject.")
    if decision == "reject" and len(note) < 3:
        raise OpError("validation", "Please write a short reason for not referring.")

    w, v, h = ref.woman, ref.visit, subject_hash(ref.woman.code)
    phc_row = db.get(PHC, ref.phc_id)
    facility = phc_row.name if phc_row else "PHC"
    ref.decided_at, ref.decided_by_id, ref.decision_note = utcnow(), officer.id, note[:500]
    asha = w.asha
    if decision == "approve":
        ref.status = "approved"
        ref.outcome = "awaiting_arrival"
        ref.fru_token = ref.fru_token or secrets.token_urlsafe(18)
        ref.teleconsult_url = ref.teleconsult_url or f"{get_settings().teleconsult_base_url.rstrip('/')}/asha-saathi-{secrets.token_hex(6)}"
        ref.external_ref = phc.submit_referral({
            "referral_id": ref.id,
            "woman_code": w.code,
            "critical": v.critical,
            "visit_type": v.visit_type,
            "bp_sys": v.bp_sys,
            "bp_dia": v.bp_dia,
            "hb": v.hb,
            "temp_c": v.temp_c,
            "pulse": v.pulse,
            "spo2": v.spo2,
            "urine_protein": v.urine_protein,
            "baby_temp_c": v.baby_temp_c,
            "baby_resp_rate": v.baby_resp_rate,
            "note": ref.decision_note,
        })
        queue_sms(db, decrypt(w.phone_enc), render("referred", w.consent_language, code=w.code, facility=facility), "referred", h)
        if getattr(w, "family_phone_enc", None):
            queue_sms(db, decrypt(w.family_phone_enc), render("family_referred", w.consent_language, code=w.code, facility=facility), "family_referred", h)
        queue_sms(db, decrypt(asha.phone_enc), render("asha_referred", asha.language, code=w.code, facility=facility), "asha_referred", h)
    else:
        ref.status = "rejected"
        queue_sms(db, decrypt(w.phone_enc), render("reviewed", w.consent_language, code=w.code), "reviewed", h)
        queue_sms(db, decrypt(asha.phone_enc), render("asha_reviewed", asha.language, code=w.code, note=note[:60]), "asha_reviewed", h)
    audit.log(db, officer, "referral_" + ref.status, "referral", h,
              {"referral_id": ref.id, "minutes_to_decide": int((ref.decided_at - ref.created_at).total_seconds() // 60), "note_len": len(note)})
    events.queue_notify(db, ref.phc_id)
    webpush.queue_push_notification(
        db,
        user_ids=[asha.id],
        body={
            "title": "ASHA Saathi: Referral Approved" if ref.status == "approved" else "ASHA Saathi: Case Reviewed",
            "body": "Open ASHA Saathi to view the PHC officer's decision.",
            "tag": f"asha-decision-{ref.id}",
            "url": "/#/",
        },
    )
    return ref


def record_referral_outcome(db: Session, actor: User, referral_id: int, outcome: str, note: str = "") -> Referral:
    ref = db.get(Referral, referral_id)
    if ref is None:
        raise OpError("not_found", "Referral not found.", 404)
    if (actor.role == "officer" or (actor.role == "fru_staff" and actor.phc_id is not None)) and ref.phc_id != actor.phc_id:
        raise OpError("not_found", "Referral not found.", 404)
    if actor.role == "asha":
        if ref.woman.asha_id != actor.id:
            raise OpError("forbidden", "This referral does not belong to your list.", 403)
        if outcome not in ("arrived", "referred_fru", "delivered"):
            raise OpError("forbidden", "ASHAs can mark arrived, referred to FRU, or delivered.", 403)
    elif actor.role not in ("officer", "admin", "fru_staff"):
        raise OpError("forbidden", "Not allowed.", 403)

    if ref.status != "approved":
        raise OpError("not_approved", "Outcome can only be recorded for an approved referral.", 409)

    ref.outcome = outcome
    ref.outcome_note = (note or "").strip()[:500]
    ref.outcome_at = utcnow()
    ref.outcome_by_id = actor.id
    h = subject_hash(ref.woman.code)
    audit.log(db, actor, "referral_outcome", "referral", h, {"referral_id": ref.id, "outcome": outcome})
    events.queue_notify(db, ref.phc_id)
    return ref


def record_transport(db: Session, actor: User, referral_id: int, transport_status: str, ambulance_ref: str = "") -> Referral:
    ref = db.get(Referral, referral_id)
    if ref is None:
        raise OpError("not_found", "Referral not found.", 404)
    if (actor.role == "officer" or (actor.role == "fru_staff" and actor.phc_id is not None)) and ref.phc_id != actor.phc_id:
        raise OpError("not_found", "Referral not found.", 404)
    if actor.role == "asha" and ref.woman.asha_id != actor.id:
        raise OpError("forbidden", "This referral does not belong to your list.", 403)
    if actor.role not in ("asha", "officer", "admin", "fru_staff"):
        raise OpError("forbidden", "Not allowed.", 403)
    if transport_status not in ("requested", "assigned", "en_route", "arrived"):
        raise OpError("validation", "Invalid transport status.")
    if ref.status == "rejected":
        raise OpError("rejected", "Cannot track transport for a closed/rejected referral.", 409)
    now = utcnow()
    ref.transport_status = transport_status
    ref.transport_updated_at = now
    if ambulance_ref.strip():
        ref.ambulance_ref = ambulance_ref.strip()[:80]
    if transport_status == "arrived" and ref.status == "approved" and (not ref.outcome or ref.outcome == "awaiting_arrival"):
        ref.outcome = "arrived"
        ref.outcome_at = now
        ref.outcome_by_id = actor.id
    h = subject_hash(ref.woman.code)
    audit.log(db, actor, "referral_transport", "referral", h, {"referral_id": ref.id, "transport_status": transport_status})
    events.queue_notify(db, ref.phc_id)
    return ref


def reassign_women(db: Session, actor: User, from_asha_id: int, to_asha_id: int, village_id: int | None = None, woman_codes: list[str] | None = None) -> dict:
    if actor.role not in ("officer", "admin"):
        raise OpError("forbidden", "Only an officer or admin can reassign ASHAs.", 403)
    src = db.get(User, from_asha_id)
    dst = db.get(User, to_asha_id)
    if not src or src.role != "asha" or not dst or dst.role != "asha" or not dst.active:
        raise OpError("validation", "Both source and active destination users must be ASHAs.", 400)
    if from_asha_id == to_asha_id:
        raise OpError("validation", "Source and destination ASHAs must differ.", 400)
    if actor.role == "officer" and (src.phc_id != actor.phc_id or dst.phc_id != actor.phc_id):
        raise OpError("forbidden", "Both ASHAs must belong to your PHC.", 403)
    if src.phc_id != dst.phc_id:
        raise OpError("validation", "Both ASHAs must belong to the same PHC.", 400)
    q = select(Woman).where(Woman.asha_id == from_asha_id)
    if village_id is not None:
        q = q.where(Woman.village_id == village_id)
    if woman_codes:
        codes = [normalize_code(c) for c in woman_codes if normalize_code(c)]
        if codes:
            q = q.where(Woman.code.in_(codes))
    rows = db.execute(q).scalars().all()
    for w in rows:
        w.asha_id = to_asha_id
    audit.log(db, actor, "women_reassigned", "user", str(to_asha_id), {
        "from_asha_id": from_asha_id,
        "to_asha_id": to_asha_id,
        "village_id": village_id,
        "count": len(rows),
    })
    return {"reassigned": len(rows), "from_asha_id": from_asha_id, "to_asha_id": to_asha_id}


def nhm_claims_summary(db: Session, actor: User, days: int = 30, asha_id: int | None = None) -> dict:
    """De-identified NHM / HBNC incentive activity ledger summary (illustrative counts)."""
    now = utcnow()
    since = now - timedelta(days=days)
    wq = select(Woman)
    vq = select(Visit).join(Woman, Woman.id == Visit.woman_id).where(Visit.visit_date >= since)
    rq = select(Referral).join(Visit, Visit.id == Referral.visit_id).where(Referral.created_at >= since, Referral.status == "approved")
    if actor.role == "asha":
        target_asha_id = actor.id
        wq = wq.where(Woman.asha_id == actor.id)
        vq = vq.where(Woman.asha_id == actor.id)
        rq = rq.join(Woman, Woman.id == Referral.woman_id).where(Woman.asha_id == actor.id)
    else:
        target_asha_id = asha_id
        if actor.role == "officer":
            wq = wq.where(Woman.phc_id == actor.phc_id)
            vq = vq.where(Woman.phc_id == actor.phc_id)
            rq = rq.where(Referral.phc_id == actor.phc_id)
        if asha_id is not None:
            wq = wq.where(Woman.asha_id == asha_id)
            vq = vq.where(Woman.asha_id == asha_id)
            rq = rq.join(Woman, Woman.id == Referral.woman_id).where(Woman.asha_id == asha_id)

    women = db.execute(wq).scalars().all()
    visits = db.execute(vq).scalars().all()
    referrals = db.execute(rq).scalars().all()

    anc_visits = sum(1 for v in visits if v.visit_type == "anc")
    pnc_visits = sum(1 for v in visits if v.visit_type == "pnc")
    deliveries_30d = sum(1 for w in women if w.delivery_date and w.delivery_date >= since)
    # Count women with 4+ cumulative ANC visits whose most recent activity falls in this window
    anc_counts: dict[int, int] = {}
    if women:
        all_v = db.execute(
            select(Visit.woman_id, func.count(Visit.id))
            .where(Visit.woman_id.in_([w.id for w in women]), Visit.visit_type == "anc")
            .group_by(Visit.woman_id)
        ).all()
        anc_counts = {wid: int(c) for wid, c in all_v}
    anc4_cohorts = sum(1 for w in women if anc_counts.get(w.id, 0) >= 4 and w.last_visit_at and w.last_visit_at >= since)
    high_risk_referred = len(referrals)
    timely_arrived = sum(1 for r in referrals if r.outcome in ("arrived", "treated_phc", "referred_fru", "delivered"))

    # Standard illustrative NHM activity unit rates (INR; final payout requires district verification)
    estimated_inr = anc4_cohorts * 300 + pnc_visits * 250 + deliveries_30d * 600 + timely_arrived * 150
    return {
        "window_days": days,
        "asha_id": target_asha_id,
        "registered_women": len(women),
        "anc_visits": anc_visits,
        "anc4_completed_cohorts": anc4_cohorts,
        "hbnc_pnc_visits": pnc_visits,
        "deliveries_recorded": deliveries_30d,
        "high_risk_referrals_approved": high_risk_referred,
        "referrals_arrived": timely_arrived,
        "estimated_incentive_inr": estimated_inr,
        "disclaimer": "Illustrative NHM ASHA activity tally only; state/district rates and MCP verification apply.",
    }


def set_teleconsult_url(db: Session, actor: User, referral_id: int, custom_url: str | None = None) -> Referral:
    ref = db.get(Referral, referral_id)
    if ref is None:
        raise OpError("not_found", "Referral not found.", 404)
    if actor.role == "officer" and ref.phc_id != actor.phc_id:
        raise OpError("not_found", "Referral not found.", 404)
    if actor.role == "asha" and ref.woman.asha_id != actor.id:
        raise OpError("forbidden", "This referral does not belong to your list.", 403)
    if actor.role not in ("asha", "officer", "admin"):
        raise OpError("forbidden", "Not allowed.", 403)
    url = (custom_url or "").strip()
    if url and not url.startswith(("https://", "http://")):
        raise OpError("validation", "Teleconsult URL must start with https:// or http://")
    if not url:
        url = f"{get_settings().teleconsult_base_url.rstrip('/')}/asha-saathi-{secrets.token_hex(6)}"
    ref.teleconsult_url = url[:255]
    h = subject_hash(ref.woman.code)
    audit.log(db, actor, "teleconsult_ready", "referral", h, {"referral_id": ref.id})
    events.queue_notify(db, ref.phc_id)
    return ref


def fru_pass_view(db: Session, fru_token: str) -> dict:
    tok = (fru_token or "").strip()
    if len(tok) < 12:
        raise OpError("not_found", "Arrival pass not found.", 404)
    ref = db.execute(select(Referral).where(Referral.fru_token == tok)).scalar_one_or_none()
    if ref is None or ref.status != "approved":
        raise OpError("not_found", "Arrival pass not found or inactive.", 404)
    w, v = ref.woman, ref.visit
    phc_row = db.get(PHC, ref.phc_id)
    return {
        "referral_id": ref.id,
        "external_ref": ref.external_ref,
        "woman_code": w.code,
        "age": w.age,
        "blood_group": w.blood_group,
        "rh_negative": bool(w.blood_group and w.blood_group.endswith("-")),
        "village": w.village.name if w.village else None,
        "phc_name": phc_row.name if phc_row else "PHC",
        "fru_name": phc_row.fru_name if phc_row else "",
        "risk_level": v.risk_level,
        "critical": v.critical,
        "reasons": v.reasons,
        "bp": f"{v.bp_sys}/{v.bp_dia}" if v.bp_sys else None,
        "hb": v.hb,
        "temp_c": v.temp_c,
        "pulse": v.pulse,
        "spo2": v.spo2,
        "urine_protein": v.urine_protein,
        "visit_type": v.visit_type,
        "decision_note": ref.decision_note,
        "transport_status": ref.transport_status or "none",
        "outcome": ref.outcome or "awaiting_arrival",
        "outcome_note": ref.outcome_note or "",
        "attachment_b64": v.attachment_b64,
    }


def fru_pass_checkin(db: Session, fru_token: str, outcome: str = "arrived", note: str = "") -> dict:
    tok = (fru_token or "").strip()
    ref = db.execute(select(Referral).where(Referral.fru_token == tok)).scalar_one_or_none()
    if ref is None or ref.status != "approved":
        raise OpError("not_found", "Arrival pass not found or inactive.", 404)
    if outcome not in ("arrived", "treated_phc", "referred_fru", "delivered"):
        raise OpError("validation", "Invalid outcome.")
    now = utcnow()
    ref.transport_status = "arrived"
    ref.transport_updated_at = now
    ref.outcome = outcome
    if note.strip():
        ref.outcome_note = note.strip()[:300]
    ref.outcome_at = now
    h = subject_hash(ref.woman.code)
    audit.log(db, None, "fru_pass_checkin", "referral", h, {"referral_id": ref.id, "outcome": outcome})
    events.queue_notify(db, ref.phc_id)
    return fru_pass_view(db, tok)


def nhm_claims_register(db: Session, actor: User, days: int = 30) -> dict:
    """De-identified itemized NHM activity ledger rows for ASHA printable claim register."""
    summary = nhm_claims_summary(db, actor, days=days)
    now = utcnow()
    since = now - timedelta(days=days)
    wq = select(Woman)
    vq = select(Visit).join(Woman, Woman.id == Visit.woman_id).where(Visit.visit_date >= since)
    rq = select(Referral).join(Visit, Visit.id == Referral.visit_id).where(Referral.created_at >= since, Referral.status == "approved")
    if actor.role == "asha":
        wq = wq.where(Woman.asha_id == actor.id)
        vq = vq.where(Woman.asha_id == actor.id)
        rq = rq.join(Woman, Woman.id == Referral.woman_id).where(Woman.asha_id == actor.id)
    elif actor.role == "officer":
        wq = wq.where(Woman.phc_id == actor.phc_id)
        vq = vq.where(Woman.phc_id == actor.phc_id)
        rq = rq.where(Referral.phc_id == actor.phc_id)

    items = []
    for w in db.execute(wq).scalars().all():
        anc_n = db.execute(select(func.count(Visit.id)).where(Visit.woman_id == w.id, Visit.visit_type == "anc")).scalar_one()
        if anc_n >= 4 and w.last_visit_at and w.last_visit_at >= since:
            items.append({"woman_code": w.code, "category": "4+ ANC Complete", "date": iso(w.last_visit_at), "amount_inr": 300})
        if w.delivery_date and w.delivery_date >= since:
            items.append({"woman_code": w.code, "category": "Delivery Follow-up", "date": iso(w.delivery_date), "amount_inr": 600})
    for v in db.execute(vq).scalars().all():
        if v.visit_type == "pnc":
            lbl = "HBNC Visit" if v.postpartum_days is None else f"HBNC Day {v.postpartum_days}"
            items.append({"woman_code": v.woman.code, "category": lbl, "date": iso(v.visit_date), "amount_inr": 250})
    for r in db.execute(rq).scalars().all():
        if r.outcome in ("arrived", "treated_phc", "referred_fru", "delivered"):
            items.append({"woman_code": r.woman.code, "category": "Timely High-Risk Arrival", "date": iso(r.outcome_at or r.decided_at), "amount_inr": 150})
    items.sort(key=lambda x: x["date"] or "", reverse=True)
    return {"summary": summary, "items": items}


def hmis_monthly_rows(db: Session, actor: User, days: int = 30) -> list[dict]:
    """De-identified per-PHC monthly HMIS / RCH aggregate rows."""
    since = utcnow() - timedelta(days=days)
    pq = select(PHC).order_by(PHC.id)
    if actor.role == "officer":
        pq = pq.where(PHC.id == actor.phc_id)
    out = []
    for p in db.execute(pq).scalars().all():
        women = db.execute(select(Woman).where(Woman.phc_id == p.id)).scalars().all()
        visits = db.execute(select(Visit).join(Woman, Woman.id == Visit.woman_id).where(Woman.phc_id == p.id, Visit.visit_date >= since)).scalars().all()
        refs = db.execute(select(Referral).where(Referral.phc_id == p.id, Referral.created_at >= since)).scalars().all()
        anc_n = sum(1 for v in visits if v.visit_type == "anc")
        pnc_n = sum(1 for v in visits if v.visit_type == "pnc")
        hr_n = sum(1 for v in visits if v.risk_level == "high")
        del_n = sum(1 for w in women if w.delivery_date and w.delivery_date >= since)
        lbw_n = sum(1 for w in women if w.delivery_date and w.delivery_date >= since and w.birth_weight_kg is not None and w.birth_weight_kg < 2.5)
        app_n = sum(1 for r in refs if r.status == "approved")
        arr_n = sum(1 for r in refs if r.outcome in ("arrived", "treated_phc", "referred_fru", "delivered"))
        esc_n = sum(1 for r in refs if r.escalated_at is not None)
        out.append({
            "phc_id": p.id, "phc_name": p.name, "block": p.block, "district": p.district,
            "registered_women": len(women), "anc_visits": anc_n, "pnc_hbnc_visits": pnc_n,
            "high_risk_visits": hr_n, "deliveries": del_n, "lbw_babies": lbw_n,
            "referrals_approved": app_n, "referrals_arrived": arr_n, "referrals_escalated": esc_n,
        })
    return out


def escalate_overdue(db: Session) -> int:
    now = utcnow()
    q = select(Referral).where(Referral.status == "pending", Referral.escalated_at.is_(None), Referral.due_at <= now)
    if _is_pg(db):
        q = q.with_for_update(skip_locked=True)
    rows = db.execute(q).scalars().all()
    for ref in rows:
        w, h = ref.woman, subject_hash(ref.woman.code)
        ref.escalated_at = now
        phc_row = db.get(PHC, ref.phc_id)
        minutes = (phc_row.sla_minutes if phc_row and phc_row.sla_minutes else get_settings().sla_minutes)
        queue_sms(db, decrypt(w.asha.phone_enc), render("asha_escalated", w.asha.language, code=w.code), "asha_escalated", h)
        if phc_row and phc_row.coordinator_phone_enc:
            queue_sms(db, decrypt(phc_row.coordinator_phone_enc),
                      render("coordinator_escalated", "en", code=w.code, phc=phc_row.name, minutes=minutes), "coordinator_escalated", h)
        audit.log(db, None, "referral_escalated", "referral", h, {"referral_id": ref.id, "sla_minutes": minutes})
        events.queue_notify(db, ref.phc_id)
        webpush.queue_push_notification(
            db,
            phc_id=ref.phc_id,
            roles=("officer", "admin"),
            body={
                "title": "ASHA Saathi: SLA Overdue Escalation",
                "body": f"A pending referral exceeded the {minutes}-minute SLA window.",
                "tag": f"asha-sla-{ref.id}",
                "url": "/#/queue",
            },
        )
    return len(rows)
