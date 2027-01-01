from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy import select
from sqlalchemy.orm import Session

from .. import ratelimit, services
from ..db import get_db, iso
from ..models import Woman
from ..schemas import FruCheckinIn, PublicWithdrawIn
from ..security import normalize_code, normalize_phone, subject_hash, valid_code
from ..services import OpError

router = APIRouter(prefix="/api/public", tags=["public"])


@router.get("/status/{code}")
def public_status(code: str, request: Request, db: Session = Depends(get_db)):
    """What the woman (or her family) can look up with her code: one word and a time. No name, no
    readings, nothing about why. A withdrawn or unknown code gets the same 404."""
    ratelimit.check(f"status:{request.client.host if request.client else 'x'}", 20, 60)
    code = normalize_code(code)
    if not valid_code(code):
        raise HTTPException(404, "Code not found")
    w = db.execute(select(Woman).where(Woman.code == code)).scalar_one_or_none()
    if w is None:
        raise HTTPException(404, "Code not found")
    updated = w.last_visit_at
    if w.visits and w.visits[0].referral and w.visits[0].referral.decided_at:
        updated = w.visits[0].referral.decided_at
    return {"status": services.status_label(w), "updated_at": iso(updated)}


@router.post("/withdraw")
def public_withdraw(body: PublicWithdrawIn, request: Request, db: Session = Depends(get_db)):
    """Self-service consent withdrawal for a woman using her code + registered mobile number.
    Returns a uniform 404 when the code or phone does not match so it never leaks registration."""
    ratelimit.check(f"pub_withdraw:{request.client.host if request.client else 'x'}", 8, 60)
    code = normalize_code(body.code)
    phone = normalize_phone(body.phone)
    if not valid_code(code) or not phone:
        raise HTTPException(404, "Record not found or phone does not match")
    w = db.execute(select(Woman).where(Woman.code == code)).scalar_one_or_none()
    if w is None or not w.phone_hash or w.phone_hash != subject_hash(phone):
        raise HTTPException(404, "Record not found or phone does not match")
    res = services.withdraw_consent(db, None, w, "public_web")
    db.commit()
    return res


@router.get("/fru-pass/{fru_token}")
def get_fru_pass(fru_token: str, request: Request, db: Session = Depends(get_db)):
    """Scoped arrival pass view for receiving CHC/FRU hospital desk (accesses single approved referral only)."""
    ratelimit.check(f"fru_pass:{request.client.host if request.client else 'x'}", 30, 60)
    try:
        return services.fru_pass_view(db, fru_token)
    except OpError as e:
        raise HTTPException(e.status, e.message)


@router.post("/fru-pass/{fru_token}/checkin")
def checkin_fru_pass(fru_token: str, body: FruCheckinIn, request: Request, db: Session = Depends(get_db)):
    """Mark arrival / admission / delivery from the scoped CHC/FRU arrival pass."""
    ratelimit.check(f"fru_pass_post:{request.client.host if request.client else 'x'}", 20, 60)
    try:
        res = services.fru_pass_checkin(db, fru_token, body.outcome, body.note)
        db.commit()
        return res
    except OpError as e:
        db.rollback()
        raise HTTPException(e.status, e.message)
