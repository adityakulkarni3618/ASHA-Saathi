import asyncio
import json

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import StreamingResponse
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from .. import audit, services
from ..db import SessionLocal, get_db, iso, utcnow
from ..deps import require
from ..models import PHC, AuditLog, ConsentRecord, Referral, SmsMessage, User, Visit, Woman
from ..schemas import DecisionIn, OutcomeIn
from ..services import OpError

router = APIRouter(prefix="/api", tags=["officer"])


def _scope(q, model, user: User):
    return q if user.role == "admin" else q.where(model.phc_id == user.phc_id)


def _queue_snapshot(db: Session, user: User) -> dict:
    base = _scope(select(Referral).join(Visit, Visit.id == Referral.visit_id), Referral, user).where(Referral.status == "pending")
    pending = db.execute(select(func.count()).select_from(base.subquery())).scalar_one()
    critical = db.execute(
        _scope(select(func.count(Referral.id)).join(Visit, Visit.id == Referral.visit_id), Referral, user)
        .where(Referral.status == "pending", Visit.critical.is_(True))
    ).scalar_one()
    escalated = db.execute(
        _scope(select(func.count(Referral.id)), Referral, user)
        .where(Referral.status == "pending", Referral.escalated_at.is_not(None))
    ).scalar_one()
    latest_id = db.execute(
        _scope(select(func.max(Referral.id)), Referral, user).where(Referral.status == "pending")
    ).scalar_one() or 0
    return {"pending": pending, "critical": critical, "escalated": escalated, "latest_id": latest_id}


@router.get("/referrals/stream")
async def referrals_stream(
    request: Request,
    once: bool = Query(default=False),
    user: User = Depends(require("officer", "admin")),
):
    """Real-time Server-Sent Events stream of pending referral counts for the officer dashboard."""

    async def gen():
        last = None
        idle_ticks = 0
        while True:
            if await request.is_disconnected():
                break
            with SessionLocal() as s:
                snap = _queue_snapshot(s, user)
            if snap != last:
                last = snap
                idle_ticks = 0
                yield f"event: queue\ndata: {json.dumps(snap)}\n\n"
            else:
                idle_ticks += 1
                if idle_ticks >= 5:
                    idle_ticks = 0
                    yield ": ping\n\n"
            if once:
                break
            await asyncio.sleep(3)

    return StreamingResponse(
        gen(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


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


@router.get("/stats/phcs")
def stats_by_phc(user: User = Depends(require("officer", "admin")), db: Session = Depends(get_db)):
    """Block/District supervisor view comparing caseload, high-risk rate, and SLA performance per PHC."""
    from datetime import timedelta

    week_ago = utcnow() - timedelta(days=7)
    phc_q = select(PHC).order_by(PHC.id)
    if user.role != "admin":
        phc_q = phc_q.where(PHC.id == user.phc_id)
    phcs = db.execute(phc_q).scalars().all()

    women_by_phc = dict(db.execute(select(Woman.phc_id, func.count(Woman.id)).group_by(Woman.phc_id)).all())
    visits_7d = dict(
        db.execute(
            select(Woman.phc_id, func.count(Visit.id))
            .join(Woman, Woman.id == Visit.woman_id)
            .where(Visit.visit_date >= week_ago)
            .group_by(Woman.phc_id)
        ).all()
    )
    high_7d = dict(
        db.execute(
            select(Woman.phc_id, func.count(Visit.id))
            .join(Woman, Woman.id == Visit.woman_id)
            .where(Visit.visit_date >= week_ago, Visit.risk_level == "high")
            .group_by(Woman.phc_id)
        ).all()
    )
    refs = db.execute(select(Referral)).scalars().all()
    ref_map: dict[int, list[Referral]] = {}
    for r in refs:
        ref_map.setdefault(r.phc_id, []).append(r)

    rows = []
    for p in phcs:
        plist = ref_map.get(p.id, [])
        pend = sum(1 for r in plist if r.status == "pending")
        esc = sum(1 for r in plist if r.escalated_at is not None)
        decided = [r for r in plist if r.decided_at is not None]
        mins = [(r.decided_at - r.created_at).total_seconds() / 60 for r in decided]
        on_time = sum(1 for r in decided if r.decided_at <= r.due_at)
        arrived = sum(1 for r in plist if r.outcome in ("arrived", "treated_phc", "referred_fru", "delivered"))
        rows.append({
            "phc_id": p.id, "name": p.name, "block": p.block, "district": p.district,
            "women": women_by_phc.get(p.id, 0),
            "visits_7d": visits_7d.get(p.id, 0),
            "high_risk_7d": high_7d.get(p.id, 0),
            "pending": pend, "escalated_total": esc, "decided": len(decided),
            "sla_compliance_pct": round((on_time / len(decided)) * 100, 1) if decided else None,
            "median_minutes_to_decision": round(sorted(mins)[len(mins) // 2], 1) if mins else None,
            "arrived_or_treated": arrived,
        })
    rows.sort(key=lambda r: (-r["escalated_total"], -r["pending"], r["name"]))
    return rows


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
