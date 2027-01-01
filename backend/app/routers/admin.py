"""Admin operations: PHC/village setup, ASHA & officer account management, and de-identified CSV exports."""
import csv
import hashlib
import io
import json
import os
from datetime import timedelta

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import StreamingResponse
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from .. import __version__, audit, ratelimit, services
from ..config import get_settings
from ..db import get_db, iso, utcnow
from ..deps import require
from ..integrations import health as adapter_health
from ..models import PHC, AuditLog, InviteCode, Referral, SmsMessage, SyncLog, User, Village, WebAuthnCredential
from ..schemas import InviteCreateIn, IvrInboundIn, PhcCreateIn, PhcPatchIn, ReassignIn, SmsInboundIn, UserCreateIn, UserPatchIn, VillageCreateIn, WhatsAppInboundIn
from ..security import encrypt, hash_password, mask_phone, new_code, normalize_code, normalize_phone, subject_hash
from . import ivr as ivr_router
from . import officer as officer_router
from . import sms as sms_router
from . import whatsapp as whatsapp_router

router = APIRouter(prefix="/api/admin", tags=["admin"])


def _admin_user_view(u: User) -> dict:
    return {
        "id": u.id, "username": u.username, "full_name": u.full_name, "role": u.role,
        "phc_id": u.phc_id, "language": u.language, "active": u.active,
        "has_phone": bool(u.phone_hash),
    }


def _phc_view(p: PHC) -> dict:
    return {
        "id": p.id, "name": p.name, "block": p.block, "district": p.district,
        "coordinator_name": p.coordinator_name, "has_coordinator_phone": bool(p.coordinator_phone_enc),
        "sla_minutes": p.sla_minutes,
        "phc_phone": p.phc_phone or "",
        "fru_name": p.fru_name or "",
        "fru_phone": p.fru_phone or "",
        "working_hours": p.working_hours or "",
        "blood_bank": bool(p.blood_bank),
        "duty_status": p.duty_status or "on_duty",
        "duty_note": p.duty_note or "",
        "custom_advice": list(p.custom_advice or []),
    }


def _clean_advice(items: list[str] | None) -> list[str]:
    return [str(x).strip()[:160] for x in (items or []) if str(x).strip()][:10]


@router.get("/system")
def system_readiness(user: User = Depends(require("admin")), db: Session = Depends(get_db)):
    """Secret-free operational readiness summary (active adapters, DB dialect, audit integrity, outbox)."""
    s = get_settings()
    bind = db.get_bind()
    outbox = dict(db.execute(select(SmsMessage.status, func.count(SmsMessage.id)).group_by(SmsMessage.status)).all())
    dialect = bind.dialect.name if bind is not None else "unknown"
    return {
        "version": __version__,
        "environment": s.environment,
        "db_dialect": dialect,
        "ephemeral_db_warning": s.is_production and dialect == "sqlite",
        "audit_chain": audit.verify_chain(db),
        "sla_minutes": s.sla_minutes,
        "background_worker": bool(s.run_background_worker),
        "redis_configured": bool(s.redis_url),
        "redis_ok": ratelimit._get_redis() is not None if s.redis_url.strip() else False,
        "webauthn_credentials": db.execute(select(func.count(WebAuthnCredential.id))).scalar_one(),
        "risk_model_present": os.path.exists(s.risk_model_path),
        "adapters": {
            "sms": s.sms_provider,
            "phc": s.phc_provider,
            "abdm": s.abdm_provider,
            "whatsapp": s.whatsapp_provider,
        },
        "outbox": {k: outbox.get(k, 0) for k in ("queued", "sent", "failed")},
    }


@router.get("/adapters")
def adapters_status(user: User = Depends(require("admin"))):
    """Secret-free adapter configuration and missing credential checklist."""
    return adapter_health.diagnose_adapters()


@router.post("/adapters/probe")
def adapters_probe(live: bool = Query(default=True), user: User = Depends(require("admin"))):
    """Non-destructive adapter connectivity check for MSG91/Twilio/Webhook/PHC FHIR/ABDM/Whisper."""
    return adapter_health.probe_adapters(live=live)


@router.get("/dlt-check")
def dlt_template_check(user: User = Depends(require("admin"))):
    """Verify SMS template lengths, encoding segments, and DLT/MSG91 credential readiness."""
    return adapter_health.validate_dlt_templates()


@router.get("/phcs")
def list_phcs(user: User = Depends(require("admin")), db: Session = Depends(get_db)):
    rows = db.execute(select(PHC).order_by(PHC.id)).scalars().all()
    return [_phc_view(p) for p in rows]


@router.post("/phcs", status_code=201)
def create_phc(body: PhcCreateIn, user: User = Depends(require("admin")), db: Session = Depends(get_db)):
    phone = normalize_phone(body.coordinator_phone)
    p = PHC(
        name=body.name.strip(),
        block=body.block.strip(),
        district=body.district.strip(),
        coordinator_name=body.coordinator_name.strip(),
        coordinator_phone_enc=encrypt(phone),
        sla_minutes=body.sla_minutes,
        phc_phone=body.phc_phone.strip(),
        fru_name=body.fru_name.strip(),
        fru_phone=body.fru_phone.strip(),
        working_hours=body.working_hours.strip(),
        blood_bank=bool(body.blood_bank),
        duty_status=body.duty_status,
        duty_note=body.duty_note.strip(),
        custom_advice=_clean_advice(body.custom_advice),
    )
    db.add(p)
    db.flush()
    audit.log(db, user, "phc_created", "phc", str(p.id), {"block": p.block, "district": p.district})
    db.commit()
    return _phc_view(p)


@router.patch("/phcs/{phc_id}")
def patch_phc(phc_id: int, body: PhcPatchIn, user: User = Depends(require("admin")), db: Session = Depends(get_db)):
    p = db.get(PHC, phc_id)
    if p is None:
        raise HTTPException(404, "PHC not found")
    if body.name is not None:
        p.name = body.name.strip()
    if body.block is not None:
        p.block = body.block.strip()
    if body.district is not None:
        p.district = body.district.strip()
    if body.coordinator_name is not None:
        p.coordinator_name = body.coordinator_name.strip()
    if body.coordinator_phone is not None:
        phone = normalize_phone(body.coordinator_phone)
        p.coordinator_phone_enc = encrypt(phone)
    if body.sla_minutes is not None:
        p.sla_minutes = body.sla_minutes
    if body.phc_phone is not None:
        p.phc_phone = body.phc_phone.strip()
    if body.fru_name is not None:
        p.fru_name = body.fru_name.strip()
    if body.fru_phone is not None:
        p.fru_phone = body.fru_phone.strip()
    if body.working_hours is not None:
        p.working_hours = body.working_hours.strip()
    if body.blood_bank is not None:
        p.blood_bank = bool(body.blood_bank)
    if body.duty_status is not None:
        p.duty_status = body.duty_status
    if body.duty_note is not None:
        p.duty_note = body.duty_note.strip()
    if body.custom_advice is not None:
        p.custom_advice = _clean_advice(body.custom_advice)
    audit.log(db, user, "phc_updated", "phc", str(p.id), {})
    db.commit()
    return _phc_view(p)


@router.post("/outbox/retry")
def retry_failed_sms(user: User = Depends(require("admin")), db: Session = Depends(get_db)):
    rows = db.execute(select(SmsMessage).where(SmsMessage.status == "failed")).scalars().all()
    for m in rows:
        m.status = "queued"
        m.attempts = 0
        m.next_retry_at = None
        m.last_error = None
    db.commit()
    sent = services.dispatch_outbox(db)
    return {"requeued": len(rows), "sent": sent}


@router.get("/villages")
def list_villages(user: User = Depends(require("admin")), db: Session = Depends(get_db)):
    rows = db.execute(select(Village).order_by(Village.phc_id, Village.name)).scalars().all()
    return [{"id": v.id, "name": v.name, "phc_id": v.phc_id} for v in rows]


@router.post("/villages", status_code=201)
def create_village(body: VillageCreateIn, user: User = Depends(require("admin")), db: Session = Depends(get_db)):
    if db.get(PHC, body.phc_id) is None:
        raise HTTPException(404, "PHC not found")
    v = Village(name=body.name.strip(), phc_id=body.phc_id)
    db.add(v)
    db.flush()
    audit.log(db, user, "village_created", "village", str(v.id), {"phc_id": body.phc_id})
    db.commit()
    return {"id": v.id, "name": v.name, "phc_id": v.phc_id}


@router.get("/users")
def list_users(user: User = Depends(require("admin")), db: Session = Depends(get_db)):
    rows = db.execute(select(User).order_by(User.id)).scalars().all()
    return [_admin_user_view(u) for u in rows]


@router.post("/users", status_code=201)
def create_user(body: UserCreateIn, user: User = Depends(require("admin")), db: Session = Depends(get_db)):
    uname = body.username.strip().lower()
    if db.execute(select(User).where(User.username == uname)).scalar_one_or_none():
        raise HTTPException(409, "Username already exists")
    if body.role in ("asha", "officer"):
        if not body.phc_id or db.get(PHC, body.phc_id) is None:
            raise HTTPException(400, "Valid phc_id is required for ASHA and officer accounts")
    elif body.role == "fru_staff" and body.phc_id is not None and db.get(PHC, body.phc_id) is None:
        raise HTTPException(400, "Specified phc_id does not exist")
    phone = normalize_phone(body.phone)
    u = User(
        username=uname,
        password_hash=hash_password(body.password),
        full_name=body.full_name.strip(),
        role=body.role,
        phc_id=body.phc_id if body.role != "admin" else None,
        phone_enc=encrypt(phone),
        phone_hash=subject_hash(phone) if phone else None,
        language=body.language,
        active=True,
    )
    db.add(u)
    db.flush()
    audit.log(db, user, "user_created", "user", str(u.id), {"role": u.role, "phc_id": u.phc_id, "phone_masked": mask_phone(phone)})
    db.commit()
    return _admin_user_view(u)


@router.patch("/users/{user_id}")
def patch_user(user_id: int, body: UserPatchIn, user: User = Depends(require("admin")), db: Session = Depends(get_db)):
    target = db.get(User, user_id)
    if target is None:
        raise HTTPException(404, "User not found")
    if target.id == user.id and body.active is False:
        raise HTTPException(400, "Cannot deactivate your own admin account")
    changed = {}
    if body.active is not None:
        target.active = body.active
        changed["active"] = body.active
        if body.active is False:
            target.token_version = (target.token_version or 1) + 1
    if body.language is not None:
        target.language = body.language
        changed["language"] = body.language
    if body.password is not None:
        target.password_hash = hash_password(body.password)
        target.token_version = (target.token_version or 1) + 1
        changed["password_reset"] = True
    audit.log(db, user, "user_updated", "user", str(target.id), changed)
    db.commit()
    return _admin_user_view(target)


@router.post("/users/{user_id}/revoke")
def revoke_user_sessions(user_id: int, user: User = Depends(require("admin")), db: Session = Depends(get_db)):
    """Immediately revoke all active JWT tokens for a lost or compromised device."""
    target = db.get(User, user_id)
    if target is None:
        raise HTTPException(404, "User not found")
    target.token_version = (target.token_version or 1) + 1
    audit.log(db, user, "sessions_revoked", "user", str(target.id), {"by_admin": user.id})
    db.commit()
    return _admin_user_view(target)


@router.get("/export/referrals.csv")
def export_referrals_csv(user: User = Depends(require("officer", "admin")), db: Session = Depends(get_db)):
    """De-identified referral & outcome CSV export (no woman names or phone numbers)."""
    q = select(Referral).order_by(Referral.id.desc())
    if user.role != "admin":
        q = q.where(Referral.phc_id == user.phc_id)
    rows = db.execute(q.limit(2000)).scalars().all()
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["referral_id", "phc_id", "subject_ref", "status", "outcome", "risk_level", "risk_score", "critical", "escalated", "created_at", "decided_at", "outcome_at", "external_ref"])
    for r in rows:
        v = r.visit
        w.writerow([
            r.id, r.phc_id, subject_hash(r.woman.code), r.status, r.outcome or "",
            v.risk_level, v.risk_score, v.critical, r.escalated_at is not None,
            iso(r.created_at) or "", iso(r.decided_at) or "", iso(r.outcome_at) or "", r.external_ref or "",
        ])
    buf.seek(0)
    return StreamingResponse(
        iter([buf.getvalue()]),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": 'attachment; filename="asha-saathi-referrals.csv"'},
    )


@router.get("/export/handover.csv")
def export_shift_handover_csv(user: User = Depends(require("officer", "admin")), db: Session = Depends(get_db)):
    """De-identified active shift handover list (pending, escalated, or approved awaiting arrival)."""
    now = utcnow()
    q = select(Referral).where(
        or_(
            Referral.status == "pending",
            (Referral.status == "approved") & (Referral.outcome.is_(None) | (Referral.outcome == "awaiting_arrival")),
        )
    )
    if user.role != "admin":
        q = q.where(Referral.phc_id == user.phc_id)
    rows = db.execute(q.limit(2000)).scalars().all()
    rows.sort(key=lambda r: (
        0 if r.status == "pending" else 1,
        not r.visit.critical,
        r.due_at,
    ))
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["referral_id", "phc_id", "subject_ref", "stage", "visit_type", "risk_level", "critical", "minutes_left", "created_at", "decided_at", "external_ref"])
    for r in rows:
        v = r.visit
        stage = (
            "escalated_overdue"
            if r.status == "pending" and (r.escalated_at is not None or r.due_at <= now)
            else ("pending_decision" if r.status == "pending" else "awaiting_arrival")
        )
        mins_left = int((r.due_at - now).total_seconds() // 60) if r.status == "pending" else ""
        w.writerow([
            r.id, r.phc_id, subject_hash(r.woman.code), stage, v.visit_type,
            v.risk_level, v.critical, mins_left, iso(r.created_at) or "", iso(r.decided_at) or "", r.external_ref or "",
        ])
    buf.seek(0)
    return StreamingResponse(
        iter([buf.getvalue()]),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": 'attachment; filename="asha-saathi-shift-handover.csv"'},
    )


@router.get("/export/audit.csv")
def export_audit_csv(user: User = Depends(require("officer", "admin")), db: Session = Depends(get_db)):
    rows = db.execute(select(AuditLog).order_by(AuditLog.id.desc()).limit(5000)).scalars().all()
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["id", "ts", "actor_role", "actor_id", "action", "entity", "entity_ref", "details", "hash"])
    for e in rows:
        w.writerow([e.id, iso(e.ts), e.actor_role, e.actor_id or "", e.action, e.entity, e.entity_ref, json.dumps(e.details, ensure_ascii=False), e.hash])
    buf.seek(0)
    return StreamingResponse(
        iter([buf.getvalue()]),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": 'attachment; filename="asha-saathi-audit.csv"'},
    )


@router.get("/export/hmis.csv")
def export_hmis_csv(days: int = Query(default=30, ge=1, le=365), user: User = Depends(require("officer", "admin")), db: Session = Depends(get_db)):
    """De-identified monthly district / PHC HMIS & RCH aggregate CSV export."""
    rows = services.hmis_monthly_rows(db, user, days=days)
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["phc_id", "phc_name", "block", "district", "registered_women", "anc_visits", "pnc_hbnc_visits", "high_risk_visits", "deliveries", "lbw_babies", "referrals_approved", "referrals_arrived", "referrals_escalated"])
    for r in rows:
        w.writerow([
            r["phc_id"], r["phc_name"], r["block"], r["district"], r["registered_women"],
            r["anc_visits"], r["pnc_hbnc_visits"], r["high_risk_visits"], r["deliveries"],
            r["lbw_babies"], r["referrals_approved"], r["referrals_arrived"], r["referrals_escalated"],
        ])
    buf.seek(0)
    return StreamingResponse(
        iter([buf.getvalue()]),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": 'attachment; filename="asha-saathi-hmis-monthly.csv"'},
    )


@router.get("/export/weekly-summary.json")
def export_weekly_summary(user: User = Depends(require("officer", "admin")), db: Session = Depends(get_db)):
    """De-identified weekly district/PHC KPI digest for supervisor review."""
    payload = {
        "generated_at": iso(utcnow()),
        "scope": "all_phcs" if user.role == "admin" else f"phc:{user.phc_id}",
        "summary": officer_router.stats(user=user, db=db),
        "timeseries_7d": officer_router.stats_timeseries(days=7, user=user, db=db),
        "by_phc": officer_router.stats_by_phc(user=user, db=db),
    }
    return StreamingResponse(
        iter([json.dumps(payload, indent=2)]),
        media_type="application/json; charset=utf-8",
        headers={"Content-Disposition": 'attachment; filename="asha-saathi-weekly-summary.json"'},
    )


@router.post("/sim/sms")
def sim_sms(body: SmsInboundIn, user: User = Depends(require("admin")), db: Session = Depends(get_db)):
    """Admin-only interactive SMS simulator delegating to the real inbound SMS handler."""
    return sms_router.inbound(body, x_webhook_secret=get_settings().sms_webhook_secret, db=db)


@router.post("/sim/whatsapp")
def sim_whatsapp(body: WhatsAppInboundIn, user: User = Depends(require("admin")), db: Session = Depends(get_db)):
    """Admin-only interactive WhatsApp simulator delegating to the real inbound WhatsApp handler."""
    return whatsapp_router.inbound(body, x_webhook_secret=get_settings().sms_webhook_secret, db=db)


@router.post("/reassign")
def reassign_asha_cohort(body: ReassignIn, user: User = Depends(require("officer", "admin")), db: Session = Depends(get_db)):
    """Reassign women (all or by village/codes) when an ASHA goes on leave or transfers."""
    try:
        res = services.reassign_women(db, user, body.from_asha_id, body.to_asha_id, body.village_id, body.woman_codes)
        db.commit()
        return res
    except services.OpError as e:
        db.rollback()
        raise HTTPException(e.status, e.message)


@router.get("/sync-diagnostics")
def sync_diagnostics(user: User = Depends(require("officer", "admin")), db: Session = Depends(get_db)):
    """De-identified offline sync batch health and failed operation counts (zero PII)."""
    q = select(SyncLog, User.username, User.phc_id).outerjoin(User, User.id == SyncLog.user_id).order_by(SyncLog.id.desc())
    if user.role == "officer":
        q = q.where(User.phc_id == user.phc_id)
    rows = db.execute(q.limit(50)).all()
    sms_failed = db.execute(select(func.count(SmsMessage.id)).where(SmsMessage.status == "failed")).scalar_one()
    sms_queued = db.execute(select(func.count(SmsMessage.id)).where(SmsMessage.status == "queued")).scalar_one()
    return {
        "sms_failed": sms_failed,
        "sms_queued": sms_queued,
        "recent_batches": [
            {
                "id": sl.id,
                "ts": iso(sl.ts),
                "username": uname or "asha",
                "total_ops": sl.total_ops,
                "ok_ops": sl.ok_ops,
                "dup_ops": sl.dup_ops,
                "failed_ops": sl.failed_ops,
                "first_error": sl.first_error,
            }
            for sl, uname, _ in rows
        ],
    }


@router.post("/sim/ivr")
def sim_ivr(
    body: IvrInboundIn,
    format: str = Query(default="json", pattern="^(json|twiml)$"),
    user: User = Depends(require("admin")),
    db: Session = Depends(get_db),
):
    """Admin-only interactive IVR simulator delegating to the real inbound IVR handler."""
    return ivr_router.inbound(body, format=format, x_webhook_secret=get_settings().sms_webhook_secret, db=db)


def _invite_view(inv: InviteCode, phcs_by_id: dict[int, PHC]) -> dict:
    phc = phcs_by_id.get(inv.phc_id)
    now = utcnow()
    status = "used" if inv.used_at is not None else ("expired" if inv.expires_at < now else "active")
    return {
        "id": inv.id,
        "code_hint": inv.code_hint,
        "role": inv.role,
        "phc_id": inv.phc_id,
        "phc_name": phc.name if phc else "",
        "status": status,
        "used_by_id": inv.used_by_id,
        "used_at": iso(inv.used_at),
        "expires_at": iso(inv.expires_at),
        "created_at": iso(inv.created_at),
    }


@router.get("/invites")
def list_invites(user: User = Depends(require("admin")), db: Session = Depends(get_db)):
    """List PHC onboarding invite codes (no plaintext secret codes stored or returned)."""
    rows = db.execute(select(InviteCode).order_by(InviteCode.id.desc()).limit(100)).scalars().all()
    phcs = {p.id: p for p in db.execute(select(PHC)).scalars().all()}
    return [_invite_view(inv, phcs) for inv in rows]


@router.post("/invites", status_code=201)
def create_invite(body: InviteCreateIn, user: User = Depends(require("admin")), db: Session = Depends(get_db)):
    """Generate a single-use, expiring PHC invite code bound to a specific role and PHC."""
    phc = db.get(PHC, body.phc_id)
    if phc is None:
        raise HTTPException(404, "PHC not found")
    raw_part = new_code()
    display_code = f"PHC-{raw_part[:4]}-{raw_part[4:]}"
    norm = normalize_code(display_code)
    code_h = hashlib.sha256(norm.encode()).hexdigest()
    now = utcnow()
    inv = InviteCode(
        code_hash=code_h,
        code_hint="…" + raw_part[-4:],
        role=body.role,
        phc_id=body.phc_id,
        created_by_id=user.id,
        expires_at=now + timedelta(days=body.expires_days),
        created_at=now,
    )
    db.add(inv)
    db.flush()
    audit.log(db, user, "invite_created", "invite", str(inv.id), {"role": body.role, "phc_id": body.phc_id, "expires_days": body.expires_days})
    db.commit()
    res = _invite_view(inv, {phc.id: phc})
    res["invite_code"] = display_code
    return res

