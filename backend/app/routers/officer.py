from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from .. import audit, services
from ..db import get_db, iso, utcnow
from ..deps import require
from ..models import AuditLog, ConsentRecord, Referral, SmsMessage, User, Visit, Woman
from ..schemas import DecisionIn, OutcomeIn
from ..services import OpError

router = APIRouter(prefix="/api", tags=["officer"])


def _scope(q, model, user: User):
    return q if user.role == "admin" else q.where(model.phc_id == user.phc_id)


@router.get("/referrals")
def referrals(status: str = "pending", user: User = Depends(require("officer", "admin")), db: Session = Depends(get_db)):
    if status not in ("pending", "approved", "rejected", "all"):
        raise HTTPException(400, "Unknown status")
    q = _scope(select(Referral), Referral, user)
    if status != "all":
        q = q.where(Referral.status == status)
    rows = db.execute(q.order_by(Referral.due_at).limit(200)).scalars().all()
    cases = [services.case_view(r) for r in rows]
    if status == "pending":  # critical first, then least time left
        cases.sort(key=lambda c: (not c["visit"]["risk"]["critical"], c["minutes_left"]))
    return cases


@router.post("/referrals/{referral_id}/decision")
def decide(referral_id: int, body: DecisionIn, user: User = Depends(require("officer", "admin")), db: Session = Depends(get_db)):
    try:
        ref = services.decide_referral(db, user, referral_id, body.decision, body.note)
        db.commit()
    except OpError as e:
        db.rollback()
        raise HTTPException(e.status, e.message)
    services.dispatch_outbox(db)
    return services.case_view(ref)


@router.post("/referrals/{referral_id}/outcome")
def record_outcome(referral_id: int, body: OutcomeIn, user: User = Depends(require("asha", "officer", "admin")), db: Session = Depends(get_db)):
    try:
        ref = services.record_referral_outcome(db, user, referral_id, body.outcome, body.note)
        db.commit()
    except OpError as e:
        db.rollback()
        raise HTTPException(e.status, e.message)
    return services.case_view(ref)


@router.get("/watchlist")
def watchlist(user: User = Depends(require("officer", "admin")), db: Session = Depends(get_db)):
    """Women at 'Watch' level (not in the review queue) whose next visit is due."""
    q = _scope(select(Woman), Woman, user).where(Woman.last_level == "watch").order_by(Woman.next_visit_due, Woman.last_visit_at)
    return [services.woman_view(w) for w in db.execute(q.limit(200)).scalars().all()]


@router.get("/stats")
def stats(user: User = Depends(require("officer", "admin")), db: Session = Depends(get_db)):
    from datetime import timedelta

    now = utcnow()
    wq = _scope(select(func.count(Woman.id)), Woman, user)
    women = db.execute(wq).scalar_one()
    overdue_revisits = db.execute(
        _scope(select(func.count(Woman.id)), Woman, user).where(Woman.next_visit_due.is_not(None), Woman.next_visit_due < now)
    ).scalar_one()
    pend = db.execute(_scope(select(func.count(Referral.id)), Referral, user).where(Referral.status == "pending")).scalar_one()
    esc = db.execute(_scope(select(func.count(Referral.id)), Referral, user).where(Referral.escalated_at.is_not(None))).scalar_one()
    decided = db.execute(_scope(select(Referral), Referral, user).where(Referral.decided_at.is_not(None))).scalars().all()
    mins = [(r.decided_at - r.created_at).total_seconds() / 60 for r in decided]
    on_time = sum(1 for r in decided if r.decided_at <= r.due_at)
    sla_pct = round((on_time / len(decided)) * 100, 1) if decided else None
    outcomes: dict[str, int] = {}
    for r in decided:
        if r.status == "approved":
            k = r.outcome or "awaiting_arrival"
            outcomes[k] = outcomes.get(k, 0) + 1
    week_ago = now - timedelta(days=7)
    vq = select(Visit.risk_level, func.count(Visit.id)).join(Woman, Woman.id == Visit.woman_id).where(Visit.visit_date >= week_ago)
    cq = select(Visit.entered_via, func.count(Visit.id)).join(Woman, Woman.id == Visit.woman_id).where(Visit.visit_date >= week_ago)
    if user.role != "admin":
        vq = vq.where(Woman.phc_id == user.phc_id)
        cq = cq.where(Woman.phc_id == user.phc_id)
    by_level = dict(db.execute(vq.group_by(Visit.risk_level)).all())
    by_channel = dict(db.execute(cq.group_by(Visit.entered_via)).all())
    withdrawn = db.execute(select(func.count(ConsentRecord.id)).where(ConsentRecord.event == "withdrawn")).scalar_one()
    return {
        "women": women, "overdue_revisits": overdue_revisits, "pending": pend, "escalated_total": esc, "decided": len(decided),
        "median_minutes_to_decision": round(sorted(mins)[len(mins) // 2], 1) if mins else None,
        "sla_compliance_pct": sla_pct,
        "visits_7d_by_level": {k: by_level.get(k, 0) for k in ("low", "watch", "high")},
        "visits_7d_by_channel": {k: by_channel.get(k, 0) for k in ("app", "voice", "sms", "ivr")},
        "outcomes": outcomes,
        "consent_withdrawals": withdrawn,
    }


@router.get("/audit")
def audit_list(
    limit: int = 100,
    action: str | None = None,
    actor_role: str | None = None,
    user: User = Depends(require("officer", "admin")),
    db: Session = Depends(get_db),
):
    q = select(AuditLog)
    if action:
        q = q.where(AuditLog.action == action.strip())
    if actor_role:
        q = q.where(AuditLog.actor_role == actor_role.strip())
    rows = db.execute(q.order_by(AuditLog.id.desc()).limit(min(limit, 500))).scalars().all()
    return [{"id": e.id, "ts": iso(e.ts), "actor_role": e.actor_role, "actor_id": e.actor_id, "action": e.action,
             "entity": e.entity, "ref": e.entity_ref, "details": e.details, "hash": e.hash[:12]} for e in rows]


@router.get("/audit/verify")
def audit_verify(user: User = Depends(require("officer", "admin")), db: Session = Depends(get_db)):
    return audit.verify_chain(db)


@router.get("/outbox")
def outbox(user: User = Depends(require("admin")), db: Session = Depends(get_db)):
    rows = db.execute(select(SmsMessage).order_by(SmsMessage.id.desc()).limit(100)).scalars().all()
    return [{"id": m.id, "to": m.to_masked, "purpose": m.purpose, "body": m.body, "status": m.status,
             "attempts": m.attempts, "provider_ref": m.provider_ref, "last_error": m.last_error, "at": iso(m.created_at)} for m in rows]


@router.post("/sla/run")
def run_sla(user: User = Depends(require("admin")), db: Session = Depends(get_db)):
    n = services.escalate_overdue(db)
    db.commit()
    services.dispatch_outbox(db)
    return {"escalated": n}
