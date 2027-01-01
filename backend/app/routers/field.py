"""Everything an ASHA uses: her women, the offline-safe sync endpoint, voice parsing, ABDM lookup."""
import asyncio
import os
import tempfile
from datetime import datetime, timedelta
from functools import lru_cache

from fastapi import APIRouter, Depends, File, HTTPException, Query, UploadFile
from sqlalchemy import or_, select
from sqlalchemy.orm import Session, joinedload, selectinload

from .. import audit, nlu, services
from ..config import get_settings
from ..db import get_db, iso, utcnow
from ..deps import require
from ..integrations import abdm
from ..models import PHC, Referral, SyncLog, User, Village, Visit, Woman
from ..risk import ALL_SYMPTOMS, CRITICAL_SYMPTOMS, DANGER_SYMPTOMS, ENGINE_VERSION, MILD_SYMPTOMS
from ..schemas import AmbulanceTapIn, SyncIn, VoiceParseIn
from ..security import subject_hash
from ..services import OpError

router = APIRouter(prefix="/api", tags=["field"])

_AUDIO_EXTS = {
    "audio/webm": ".webm",
    "audio/ogg": ".ogg",
    "audio/wav": ".wav",
    "audio/x-wav": ".wav",
    "audio/mp4": ".m4a",
    "audio/mpeg": ".mp3",
}


@lru_cache(maxsize=1)
def _whisper_model():
    from faster_whisper import WhisperModel  # type: ignore

    model_name = os.getenv("WHISPER_MODEL", "small").strip() or "small"
    return WhisperModel(model_name, device="cpu", compute_type="int8")


@router.get("/bootstrap")
def bootstrap(
    since: str | None = Query(default=None),
    user: User = Depends(require("asha")),
    db: Session = Depends(get_db),
):
    """Everything the phone needs to work offline: her women with visit history and her PHC's villages.
    When `since` (ISO timestamp) is passed, returns only changed women plus `active_codes` for deletion sync."""
    now = utcnow()
    since_dt = None
    if since:
        try:
            dt = datetime.fromisoformat(since.strip().replace("Z", "+00:00"))
            if dt.tzinfo is not None:
                dt = (dt - dt.utcoffset()).replace(tzinfo=None)
            since_dt = dt - timedelta(seconds=5)  # slight clock-skew guard
        except ValueError:
            since_dt = None

    active_codes = db.execute(select(Woman.code).where(Woman.asha_id == user.id)).scalars().all()
    q = (
        select(Woman)
        .options(
            joinedload(Woman.village),
            selectinload(Woman.visits).selectinload(Visit.referral),
        )
        .where(Woman.asha_id == user.id)
        .order_by(Woman.display_name)
    )
    if since_dt is not None:
        changed_ref_ids = select(Referral.woman_id).where(
            or_(
                Referral.created_at >= since_dt,
                Referral.decided_at >= since_dt,
                Referral.outcome_at >= since_dt,
                Referral.escalated_at >= since_dt,
            )
        )
        q = q.where(
            or_(
                Woman.consent_at >= since_dt,
                Woman.last_visit_at >= since_dt,
                Woman.delivery_date >= since_dt,
                Woman.missed_at >= since_dt,
                Woman.id.in_(changed_ref_ids),
            )
        )
    women = db.execute(q).scalars().unique().all()
    villages = db.execute(select(Village).where(Village.phc_id == user.phc_id).order_by(Village.name)).scalars().all()
    phc = db.get(PHC, user.phc_id) if user.phc_id else None
    return {
        "women": [services.woman_view(w, with_visits=True) for w in women],
        "villages": [{"id": v.id, "name": v.name} for v in villages],
        "phc": None if not phc else {
            "id": phc.id, "name": phc.name, "block": phc.block, "district": phc.district,
            "sla_minutes": phc.sla_minutes or get_settings().sla_minutes,
            "phc_phone": phc.phc_phone or "",
            "fru_name": phc.fru_name or "",
            "fru_phone": phc.fru_phone or "",
            "working_hours": phc.working_hours or "",
            "blood_bank": bool(phc.blood_bank),
            "duty_status": phc.duty_status or "on_duty",
            "duty_note": phc.duty_note or "",
            "custom_advice": list(phc.custom_advice or []),
        },
        "symptoms": ALL_SYMPTOMS,
        "server_time": iso(now),
        "incremental": since_dt is not None,
        "active_codes": active_codes,
    }


@router.post("/sync")
def sync(body: SyncIn, user: User = Depends(require("asha")), db: Session = Depends(get_db)):
    """Idempotent batch endpoint. The phone queues every action with a client-made UUID and replays
    the queue until each is acknowledged; a repeated UUID returns the stored result, so a dropped
    connection can never create a duplicate or lose a request. Each op commits on its own."""
    results = []
    remap: dict[str, str] = {}  # a code the server had to change -> its replacement, within this batch
    for op in body.ops:
        d = op.model_dump()
        code_field = "code" if op.op == "create_woman" else "woman_code"
        if code_field == "woman_code" and services.normalize_code(d["woman_code"]) in remap:
            d["woman_code"] = op.woman_code = remap[services.normalize_code(d["woman_code"])]
        try:
            if op.op == "create_woman":
                w, created = services.create_woman(db, user, d)
                db.commit()
                if w.code != services.normalize_code(op.code):
                    remap[services.normalize_code(op.code)] = w.code
                results.append({"client_uuid": op.client_uuid, "status": "ok" if created else "duplicate",
                                "data": {"code": w.code, "code_changed": w.code != services.normalize_code(op.code)}})
            elif op.op == "create_visit":
                v, created = services.record_visit(db, user, d)
                db.commit()
                results.append({"client_uuid": op.client_uuid, "status": "ok" if created else "duplicate",
                                "data": services.visit_view(v)})
            elif op.op == "record_delivery":
                w, created = services.record_delivery(db, user, d)
                db.commit()
                results.append({"client_uuid": op.client_uuid, "status": "ok" if created else "duplicate",
                                "data": {"delivery_date": services.iso(w.delivery_date), "delivery_outcome": w.delivery_outcome, "birth_weight_kg": w.birth_weight_kg}})
            elif op.op == "update_birth_plan":
                w, created = services.update_birth_plan(db, user, d)
                db.commit()
                results.append({"client_uuid": op.client_uuid, "status": "ok" if created else "duplicate",
                                "data": {"edd_date": services.iso(w.edd_date), "birth_plan": w.birth_plan or {}}})
            elif op.op == "log_missed_visit":
                w, created = services.log_missed_visit(db, user, d)
                db.commit()
                results.append({"client_uuid": op.client_uuid, "status": "ok" if created else "duplicate",
                                "data": {"missed_reason": w.missed_reason, "next_visit_due": services.iso(w.next_visit_due)}})
            else:
                try:
                    w = services.find_woman(db, user, op.woman_code)
                except OpError as e:
                    if e.code == "not_found":  # already erased: withdrawing twice is fine
                        results.append({"client_uuid": op.client_uuid, "status": "duplicate", "data": {"erased": True}})
                        continue
                    raise
                data = services.withdraw_consent(db, user, w, op.via)
                db.commit()
                results.append({"client_uuid": op.client_uuid, "status": "ok", "data": data})
        except OpError as e:
            db.rollback()
            results.append({"client_uuid": op.client_uuid, "status": "error", "error": e.code, "detail": e.message})
    ok_n = sum(1 for r in results if r["status"] == "ok")
    dup_n = sum(1 for r in results if r["status"] == "duplicate")
    err_list = [r for r in results if r["status"] == "error"]
    if results:
        db.add(SyncLog(
            user_id=user.id,
            total_ops=len(results),
            ok_ops=ok_n,
            dup_ops=dup_n,
            failed_ops=len(err_list),
            first_error=(err_list[0].get("error") or err_list[0].get("detail") or "")[:120] if err_list else None,
        ))
        db.commit()
    services.dispatch_outbox(db)
    return {"results": results}


@router.get("/women")
def list_women(user: User = Depends(require("asha")), db: Session = Depends(get_db)):
    rows = db.execute(
        select(Woman)
        .options(joinedload(Woman.village), selectinload(Woman.visits).selectinload(Visit.referral))
        .where(Woman.asha_id == user.id)
        .order_by(Woman.display_name)
    ).scalars().unique().all()
    return [services.woman_view(w) for w in rows]


@router.get("/women/{code}")
def get_woman(code: str, user: User = Depends(require("asha")), db: Session = Depends(get_db)):
    try:
        return services.woman_view(services.find_woman(db, user, code), with_visits=True)
    except OpError as e:
        raise HTTPException(e.status, e.message)


@router.post("/voice/parse")
def voice_parse(body: VoiceParseIn, user: User = Depends(require("asha"))):
    return nlu.parse(body.transcript, body.lang)


def _audio_suffix(audio: UploadFile) -> str:
    ctype = (audio.content_type or "").split(";")[0].strip().lower()
    if ctype in _AUDIO_EXTS:
        return _AUDIO_EXTS[ctype]
    ext = os.path.splitext(audio.filename or "")[1].lower()
    return ext if ext in (".webm", ".ogg", ".wav", ".m4a", ".mp3") else ".webm"


def _run_whisper(model, path: str, lang: str) -> str:
    segments, _ = model.transcribe(path, language=lang if lang in ("mr", "hi", "en") else None)
    return " ".join(s.text for s in segments).strip()


@router.get("/risk/rules")
def risk_rules_summary(user: User = Depends(require("asha", "officer", "admin"))):
    """Transparent summary of clinical screening rule tiers & thresholds."""
    return {
        "engine_version": ENGINE_VERSION,
        "critical_symptoms": sorted(CRITICAL_SYMPTOMS),
        "danger_symptoms": sorted(DANGER_SYMPTOMS),
        "mild_symptoms": MILD_SYMPTOMS,
        "thresholds": {
            "bp_critical": "sys >= 160 or dia >= 110 or sys < 80",
            "bp_high": "sys >= 140 or dia >= 90",
            "bp_watch": "sys >= 130 or dia >= 85 or 80 <= sys <= 89",
            "hb_high": "< 7.0",
            "hb_moderate": "7.0 - 9.9",
            "hb_mild": "10.0 - 10.9",
            "temp_high": ">= 38.5 C or < 35.5 C (watch >= 38.0 C)",
            "pulse_critical": ">= 120 or < 45 bpm (watch >= 110)",
            "spo2_critical": "< 92% (high < 95%)",
            "urine_protein": "+2 or +1 with high BP -> pre-eclampsia flag",
            "newborn_danger": "resp_rate >= 60/min, temp >= 38.0 or < 35.5 C, or jaundice",
            "levels": {"high": "any high trigger or score >= 50", "watch": "score >= 20"},
        },
    }


@router.get("/field/claims")
def field_claims(days: int = Query(default=30, ge=1, le=365), user: User = Depends(require("asha")), db: Session = Depends(get_db)):
    """ASHA's personal monthly NHM / HBNC incentive activity ledger summary."""
    return services.nhm_claims_summary(db, user, days=days)


@router.get("/field/claims/register")
def field_claims_register(days: int = Query(default=30, ge=1, le=365), user: User = Depends(require("asha")), db: Session = Depends(get_db)):
    """De-identified itemized monthly NHM / HBNC voucher lines for printing or register reconciliation."""
    return services.nhm_claims_register(db, user, days=days)


@router.post("/voice/transcribe")
async def voice_transcribe(lang: str = "mr", audio: UploadFile = File(...), user: User = Depends(require("asha"))):
    """Server-side speech-to-text with open-source Whisper (faster-whisper), for phones whose
    browser has no speech recognition. Optional dependency; the client falls back to the form."""
    try:
        model = _whisper_model()
    except ImportError:
        raise HTTPException(501, "Server transcription is not installed. Install faster-whisper to enable it.")

    data = await audio.read()
    if not data:
        raise HTTPException(400, "Empty audio upload")
    if len(data) > 5 * 1024 * 1024:
        raise HTTPException(413, "Recording too long")
    fd, tmp_path = tempfile.mkstemp(suffix=_audio_suffix(audio))
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(data)
        text = await asyncio.to_thread(_run_whisper, model, tmp_path, lang)
    except Exception as exc:
        raise HTTPException(422, f"Could not decode audio recording ({type(exc).__name__})")
    finally:
        if os.path.exists(tmp_path):
            os.remove(tmp_path)
    return {"transcript": text, **nlu.parse(text, lang if lang in ("mr", "hi", "en") else "mr")}


@router.get("/integrations/abdm/lookup")
def abdm_lookup(abha: str, user: User = Depends(require("asha"))):
    return abdm.lookup(abha)


@router.post("/events/108")
def log_108_tap(body: AmbulanceTapIn, user: User = Depends(require("asha")), db: Session = Depends(get_db)):
    try:
        w = services.find_woman(db, user, body.woman_code)
    except OpError as e:
        raise HTTPException(e.status, e.message)
    h = subject_hash(w.code)
    audit.log(db, user, "ambulance_call_tapped", "visit", h, {"visit_uuid": body.visit_uuid or ""})
    db.commit()
    return {"logged": True}
