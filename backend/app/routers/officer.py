import asyncio
import hmac
import json

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Request
from fastapi.responses import StreamingResponse
from sqlalchemy import case, func, select
from sqlalchemy.orm import Session, joinedload, selectinload

from .. import audit, events, services
from ..config import get_settings
from ..db import SessionLocal, get_db, iso, utcnow
from ..deps import require
from ..models import PHC, AuditLog, ConsentRecord, Referral, SmsMessage, User, Village, Visit, Woman
from ..schemas import DecisionIn, OutcomeIn, PhcDutyIn, TeleconsultIn, TransportIn
from ..services import OpError

router = APIRouter(prefix="/api", tags=["officer"])


def _scope(q, model, user: User):
    if user.role == "admin" or (user.role == "fru_staff" and user.phc_id is None):
        return q
    return q.where(model.phc_id == user.phc_id)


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
    user: User = Depends(require("officer", "admin", "fru_staff")),
):
    """Real-time Server-Sent Events stream of pending referral counts for the officer dashboard."""

    async def gen():
        last = None
        sub_phc = None if (user.role == "admin" or (user.role == "fru_staff" and user.phc_id is None)) else user.phc_id
        with events.QueueSubscription(sub_phc) as sub:
            while True:
                if await request.is_disconnected():
                    break
                with SessionLocal() as s:
                    snap = _queue_snapshot(s, user)
                if snap != last:
                    last = snap
                    yield f"event: queue\ndata: {json.dumps(snap)}\n\n"
                else:
                    yield ": ping\n\n"
                if once:
                    break
                await sub.wait(timeout_s=15.0)

    return StreamingResponse(
        gen(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


@router.get("/phc/duty")
def get_phc_duty(
    phc_id: int | None = Query(default=None),
    user: User = Depends(require("officer", "admin")),
    db: Session = Depends(get_db),
):
    target_id = phc_id if (user.role == "admin" and phc_id) else (user.phc_id or 1)
    p = db.get(PHC, target_id)
    if p is None:
        raise HTTPException(404, "PHC not found")
    return {
        "phc_id": p.id,
        "name": p.name,
        "duty_status": p.duty_status or "on_duty",
        "duty_note": p.duty_note or "",
        "custom_advice": list(p.custom_advice or []),
    }


@router.patch("/phc/duty")
def set_phc_duty(
    body: PhcDutyIn,
    user: User = Depends(require("officer", "admin")),
    db: Session = Depends(get_db),
):
    """Toggle Medical Officer On-Duty / Away-FRU handover status."""
    target_id = body.phc_id if (user.role == "admin" and body.phc_id) else (user.phc_id or 1)
    p = db.get(PHC, target_id)
    if p is None:
        raise HTTPException(404, "PHC not found")
    p.duty_status = body.duty_status
    p.duty_note = body.duty_note.strip()
    audit.log(db, user, "phc_duty_changed", "phc", str(p.id), {"duty_status": p.duty_status})
    events.queue_notify(db, p.id)
    db.commit()
    return {
        "phc_id": p.id,
        "name": p.name,
        "duty_status": p.duty_status,
        "duty_note": p.duty_note,
        "custom_advice": list(p.custom_advice or []),
    }


@router.get("/referrals")
def referrals(
    status: str = "pending",
    limit: int = Query(default=200, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
    cursor_id: int | None = Query(default=None, ge=1),
    user: User = Depends(require("officer", "admin")),
    db: Session = Depends(get_db),
):
    if status not in ("pending", "approved", "rejected", "all"):
        raise HTTPException(400, "Unknown status")
    q = _scope(select(Referral), Referral, user).options(
        joinedload(Referral.visit),
        joinedload(Referral.woman).joinedload(Woman.village),
        joinedload(Referral.woman).joinedload(Woman.asha),
        joinedload(Referral.woman).selectinload(Woman.visits),
    )
    if status != "all":
        q = q.where(Referral.status == status)
    if cursor_id is not None:
        q = q.where(Referral.id > cursor_id)
        rows = db.execute(q.order_by(Referral.id).limit(limit)).scalars().unique().all()
    else:
        rows = db.execute(q.order_by(Referral.due_at).offset(offset).limit(limit)).scalars().unique().all()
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
def record_outcome(referral_id: int, body: OutcomeIn, user: User = Depends(require("asha", "officer", "admin", "fru_staff")), db: Session = Depends(get_db)):
    try:
        ref = services.record_referral_outcome(db, user, referral_id, body.outcome, body.note)
        db.commit()
    except OpError as e:
        db.rollback()
        raise HTTPException(e.status, e.message)
    return services.case_view(ref)


@router.post("/referrals/{referral_id}/transport")
def update_transport(referral_id: int, body: TransportIn, user: User = Depends(require("asha", "officer", "admin", "fru_staff")), db: Session = Depends(get_db)):
    try:
        ref = services.record_transport(db, user, referral_id, body.transport_status, body.ambulance_ref)
        db.commit()
    except OpError as e:
        db.rollback()
        raise HTTPException(e.status, e.message)
    return services.case_view(ref)


@router.post("/referrals/{referral_id}/teleconsult")
def set_teleconsult(referral_id: int, body: TeleconsultIn, user: User = Depends(require("asha", "officer", "admin")), db: Session = Depends(get_db)):
    try:
        ref = services.set_teleconsult_url(db, user, referral_id, body.teleconsult_url)
        db.commit()
    except OpError as e:
        db.rollback()
        raise HTTPException(e.status, e.message)
    return services.case_view(ref)


@router.get("/referrals/fru")
def fru_desk(
    limit: int = Query(default=100, ge=1, le=300),
    user: User = Depends(require("officer", "admin", "fru_staff")),
    db: Session = Depends(get_db),
):
    """CHC / FRU receiving desk feed: approved referrals and active high-risk transport arrivals."""
    q = (
        _scope(select(Referral), Referral, user)
        .options(
            joinedload(Referral.visit),
            joinedload(Referral.woman).joinedload(Woman.village),
            joinedload(Referral.woman).joinedload(Woman.asha),
            joinedload(Referral.woman).selectinload(Woman.visits),
        )
        .where(Referral.status == "approved")
        .order_by(Referral.decided_at.desc())
        .limit(limit)
    )
    rows = db.execute(q).scalars().unique().all()
    stage_order = {"en_route": 0, "assigned": 1, "requested": 2, "none": 3, "arrived": 4}
    cases = [services.case_view(r) for r in rows]
    cases.sort(key=lambda c: (stage_order.get(c.get("transport_status", "none"), 3), not c["visit"]["risk"]["critical"]))
    return cases


@router.get("/phc/ashas")
def phc_ashas(user: User = Depends(require("officer", "admin")), db: Session = Depends(get_db)):
    """List ASHAs and villages in the officer's PHC (or all for admin) for leave reassignment & supervision."""
    uq = select(User).where(User.role == "asha")
    vq = select(Village)
    if user.role != "admin":
        uq = uq.where(User.phc_id == user.phc_id)
        vq = vq.where(Village.phc_id == user.phc_id)
    ashas = db.execute(uq.order_by(User.full_name)).scalars().all()
    villages = db.execute(vq.order_by(Village.name)).scalars().all()
    return {
        "ashas": [{"id": a.id, "username": a.username, "full_name": a.full_name, "active": a.active, "phc_id": a.phc_id} for a in ashas],
        "villages": [{"id": v.id, "name": v.name, "phc_id": v.phc_id} for v in villages],
    }


@router.get("/stats/nhm-claims")
def nhm_claims(
    days: int = Query(default=30, ge=1, le=365),
    asha_id: int | None = Query(default=None, ge=1),
    user: User = Depends(require("officer", "admin")),
    db: Session = Depends(get_db),
):
    """De-identified NHM / HBNC incentive activity ledger summary for supervision."""
    return services.nhm_claims_summary(db, user, days=days, asha_id=asha_id)


@router.get("/watchlist")
def watchlist(
    limit: int = Query(default=200, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
    user: User = Depends(require("officer", "admin")),
    db: Session = Depends(get_db),
):
    """Women at 'Watch' level (not in the review queue) whose next visit is due."""
    q = (
        _scope(select(Woman), Woman, user)
        .options(joinedload(Woman.village), selectinload(Woman.visits).selectinload(Visit.referral))
        .where(Woman.last_level == "watch")
        .order_by(Woman.next_visit_due, Woman.last_visit_at)
        .offset(offset)
        .limit(limit)
    )
    return [services.woman_view(w) for w in db.execute(q).scalars().unique().all()]


@router.get("/stats")
def stats(user: User = Depends(require("officer", "admin")), db: Session = Depends(get_db)):
    from datetime import timedelta

    now = utcnow()
    wq = _scope(select(func.count(Woman.id)), Woman, user)
    women = db.execute(wq).scalar_one()
    overdue_revisits = db.execute(
        _scope(select(func.count(Woman.id)), Woman, user).where(Woman.next_visit_due.is_not(None), Woman.next_visit_due < now)
    ).scalar_one()
    ref_agg = db.execute(
        _scope(
            select(
                func.sum(case((Referral.status == "pending", 1), else_=0)),
                func.sum(case((Referral.escalated_at.is_not(None), 1), else_=0)),
                func.sum(case((Referral.decided_at.is_not(None), 1), else_=0)),
                func.sum(case((Referral.decided_at <= Referral.due_at, 1), else_=0)),
            ),
            Referral,
            user,
        )
    ).one()
    pend, esc, decided_cnt, on_time_cnt = (int(x or 0) for x in ref_agg)
    lat_rows = db.execute(
        _scope(select(Referral.created_at, Referral.decided_at), Referral, user).where(Referral.decided_at.is_not(None))
    ).all()
    mins = [(d_at - c_at).total_seconds() / 60 for c_at, d_at in lat_rows]
    sla_pct = round((on_time_cnt / decided_cnt) * 100, 1) if decided_cnt else None
    out_rows = db.execute(
        _scope(select(Referral.outcome, func.count(Referral.id)), Referral, user)
        .where(Referral.decided_at.is_not(None), Referral.status == "approved")
        .group_by(Referral.outcome)
    ).all()
    outcomes: dict[str, int] = {(k or "awaiting_arrival"): cnt for k, cnt in out_rows}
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
        "women": women, "overdue_revisits": overdue_revisits, "pending": pend, "escalated_total": esc, "decided": decided_cnt,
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
    ref_agg_rows = db.execute(
        _scope(
            select(
                Referral.phc_id,
                func.sum(case((Referral.status == "pending", 1), else_=0)),
                func.sum(case((Referral.escalated_at.is_not(None), 1), else_=0)),
                func.sum(case((Referral.decided_at.is_not(None), 1), else_=0)),
                func.sum(case((Referral.decided_at <= Referral.due_at, 1), else_=0)),
                func.sum(case((Referral.outcome.in_(("arrived", "treated_phc", "referred_fru", "delivered")), 1), else_=0)),
            ),
            Referral,
            user,
        ).group_by(Referral.phc_id)
    ).all()
    ref_stats = {
        pid: tuple(int(v or 0) for v in rest)
        for pid, *rest in ref_agg_rows
    }
    lat_map: dict[int, list[float]] = {}
    for pid, c_at, d_at in db.execute(
        _scope(select(Referral.phc_id, Referral.created_at, Referral.decided_at), Referral, user).where(Referral.decided_at.is_not(None))
    ).all():
        lat_map.setdefault(pid, []).append((d_at - c_at).total_seconds() / 60)

    rows = []
    for p in phcs:
        pend, esc, decided_cnt, on_time_cnt, arrived = ref_stats.get(p.id, (0, 0, 0, 0, 0))
        mins = lat_map.get(p.id, [])
        rows.append({
            "phc_id": p.id, "name": p.name, "block": p.block, "district": p.district,
            "women": women_by_phc.get(p.id, 0),
            "visits_7d": visits_7d.get(p.id, 0),
            "high_risk_7d": high_7d.get(p.id, 0),
            "pending": pend, "escalated_total": esc, "decided": decided_cnt,
            "sla_compliance_pct": round((on_time_cnt / decided_cnt) * 100, 1) if decided_cnt else None,
            "median_minutes_to_decision": round(sorted(mins)[len(mins) // 2], 1) if mins else None,
            "arrived_or_treated": arrived,
        })
    rows.sort(key=lambda r: (-r["escalated_total"], -r["pending"], r["name"]))
    return rows


@router.get("/stats/timeseries")
def stats_timeseries(
    days: int = Query(default=7, ge=3, le=30),
    user: User = Depends(require("officer", "admin")),
    db: Session = Depends(get_db),
):
    """Daily risk-mix and SLA compliance trend over the last N days."""
    from datetime import timedelta

    now = utcnow()
    today = now.date()
    start_day = today - timedelta(days=days - 1)
    start_dt = now.replace(hour=0, minute=0, second=0, microsecond=0) - timedelta(days=days - 1)

    buckets: dict[str, dict] = {
        (start_day + timedelta(days=i)).isoformat(): {
            "date": (start_day + timedelta(days=i)).isoformat(),
            "low": 0,
            "watch": 0,
            "high": 0,
            "total": 0,
            "decided": 0,
            "sla_met": 0,
        }
        for i in range(days)
    }

    vq = select(Visit.visit_date, Visit.risk_level).join(Woman, Woman.id == Visit.woman_id).where(Visit.visit_date >= start_dt)
    if user.role != "admin":
        vq = vq.where(Woman.phc_id == user.phc_id)
    for dt, lvl in db.execute(vq).all():
        key = dt.date().isoformat()
        if key in buckets:
            buckets[key]["total"] += 1
            if lvl in ("low", "watch", "high"):
                buckets[key][lvl] += 1

    rq = _scope(select(Referral.decided_at, Referral.due_at), Referral, user).where(
        Referral.decided_at.is_not(None), Referral.decided_at >= start_dt
    )
    for d_at, due_at in db.execute(rq).all():
        key = d_at.date().isoformat()
        if key in buckets:
            buckets[key]["decided"] += 1
            if due_at is not None and d_at <= due_at:
                buckets[key]["sla_met"] += 1

    return [buckets[k] for k in sorted(buckets)]


@router.get("/audit")
def audit_list(
    limit: int = Query(default=100, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
    cursor_id: int | None = Query(default=None, ge=1),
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
    if cursor_id is not None:
        q = q.where(AuditLog.id < cursor_id)
        rows = db.execute(q.order_by(AuditLog.id.desc()).limit(limit)).scalars().all()
    else:
        rows = db.execute(q.order_by(AuditLog.id.desc()).offset(offset).limit(limit)).scalars().all()
    return [{"id": e.id, "ts": iso(e.ts), "actor_role": e.actor_role, "actor_id": e.actor_id, "action": e.action,
             "entity": e.entity, "ref": e.entity_ref, "details": e.details, "hash": e.hash[:12]} for e in rows]


@router.get("/audit/verify")
def audit_verify(user: User = Depends(require("officer", "admin")), db: Session = Depends(get_db)):
    return audit.verify_chain(db)


@router.get("/outbox")
def outbox(
    limit: int = Query(default=100, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
    cursor_id: int | None = Query(default=None, ge=1),
    user: User = Depends(require("admin")),
    db: Session = Depends(get_db),
):
    q = select(SmsMessage)
    if cursor_id is not None:
        q = q.where(SmsMessage.id < cursor_id)
        rows = db.execute(q.order_by(SmsMessage.id.desc()).limit(limit)).scalars().all()
    else:
        rows = db.execute(q.order_by(SmsMessage.id.desc()).offset(offset).limit(limit)).scalars().all()
    return [{"id": m.id, "to": m.to_masked, "purpose": m.purpose, "body": m.body, "status": m.status,
             "attempts": m.attempts, "provider_ref": m.provider_ref, "last_error": m.last_error, "at": iso(m.created_at)} for m in rows]


@router.post("/sla/run")
def run_sla(user: User = Depends(require("admin")), db: Session = Depends(get_db)):
    n = services.escalate_overdue(db)
    db.commit()
    sent = services.dispatch_outbox(db)
    return {"escalated": n, "sms_sent": sent}


@router.post("/sla/cron")
def run_sla_cron(x_webhook_secret: str = Header(default=""), db: Session = Depends(get_db)):
    """Secret-authenticated endpoint for external cron / uptime monitors to run SLA & SMS outbox ticks."""
    expected = get_settings().sms_webhook_secret
    if not expected or not hmac.compare_digest(x_webhook_secret, expected):
        raise HTTPException(401, "Bad webhook secret")
    n = services.escalate_overdue(db)
    db.commit()
    sent = services.dispatch_outbox(db)
    return {"escalated": n, "sms_sent": sent}
