from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy import select
from sqlalchemy.orm import Session

from .. import audit, ratelimit
from ..config import get_settings
from ..db import get_db
from ..deps import current_user
from ..models import PHC, User
from ..schemas import LoginIn, PasswordChangeIn
from ..security import create_token, hash_password, verify_password

router = APIRouter(prefix="/api/auth", tags=["auth"])


def user_view(u: User, db: Session) -> dict:
    phc = db.get(PHC, u.phc_id) if u.phc_id else None
    return {"id": u.id, "username": u.username, "full_name": u.full_name, "role": u.role, "language": u.language,
            "phc": None if not phc else {"id": phc.id, "name": phc.name, "block": phc.block, "district": phc.district}}


@router.post("/login")
def login(body: LoginIn, request: Request, db: Session = Depends(get_db)):
    ratelimit.check(f"login:{request.client.host if request.client else 'x'}:{body.username.lower()}", 8, 60)
    user = db.execute(select(User).where(User.username == body.username.strip().lower())).scalar_one_or_none()
    if user is None or not user.active or not verify_password(body.password, user.password_hash):
        audit.log(db, None, "login_failed", "user", "", {})
        db.commit()
        raise HTTPException(401, "Wrong username or password")
    s = get_settings()
    minutes = s.token_minutes_asha if user.role == "asha" else s.token_minutes_officer
    audit.log(db, user, "login", "user", str(user.id), {})
    db.commit()
    return {"token": create_token(user.id, user.role, minutes), "user": user_view(user, db)}


@router.get("/me")
def me(user: User = Depends(current_user), db: Session = Depends(get_db)):
    return user_view(user, db)


@router.post("/password")
def change_password(body: PasswordChangeIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    if not verify_password(body.current_password, user.password_hash):
        raise HTTPException(400, "Current password is incorrect")
    user.password_hash = hash_password(body.new_password)
    audit.log(db, user, "password_changed", "user", str(user.id), {})
    db.commit()
    return {"ok": True}
