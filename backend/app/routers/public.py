from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy import select
from sqlalchemy.orm import Session

from .. import ratelimit, services
from ..db import get_db, iso
from ..models import Woman
from ..security import normalize_code, valid_code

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
