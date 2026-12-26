import hashlib

from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy import select
from sqlalchemy.orm import Session

from .. import audit, ratelimit
from ..config import get_settings
from ..db import get_db, utcnow
from ..deps import current_user
from ..models import PHC, InviteCode, User
from ..schemas import InviteActivateIn, LoginIn, PasswordChangeIn, ProfilePatchIn
from ..security import create_token, decrypt, encrypt, hash_password, mask_phone, normalize_code, normalize_phone, subject_hash, verify_password

router = APIRouter(prefix="/api/auth", tags=["auth"])


def user_view(u: User, db: Session) -> dict:
    phc = db.get(PHC, u.phc_id) if u.phc_id else None
    phone = decrypt(u.phone_enc) if u.phone_enc else None
    return {
        "id": u.id, "username": u.username, "full_name": u.full_name, "role": u.role, "language": u.language,
        "phone_masked": mask_phone(phone),
        "phc": None if not phc else {"id": phc.id, "name": phc.name, "block": phc.block, "district": phc.district},
    }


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
    return {"token": create_token(user.id, user.role, minutes, user.token_version or 1), "user": user_view(user, db)}


@router.get("/me")
def me(user: User = Depends(current_user), db: Session = Depends(get_db)):
    return user_view(user, db)


@router.post("/password")
def change_password(body: PasswordChangeIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    if not verify_password(body.current_password, user.password_hash):
        raise HTTPException(400, "Current password is incorrect")
    user.password_hash = hash_password(body.new_password)
    user.token_version = (user.token_version or 1) + 1
    s = get_settings()
    minutes = s.token_minutes_asha if user.role == "asha" else s.token_minutes_officer
    audit.log(db, user, "password_changed", "user", str(user.id), {})
    db.commit()
    return {"ok": True, "token": create_token(user.id, user.role, minutes, user.token_version)}


@router.post("/logout-all")
def logout_other_sessions(user: User = Depends(current_user), db: Session = Depends(get_db)):
    """Revoke all previously issued tokens for this user and return a fresh session token."""
    user.token_version = (user.token_version or 1) + 1
    s = get_settings()
    minutes = s.token_minutes_asha if user.role == "asha" else s.token_minutes_officer
    audit.log(db, user, "sessions_revoked", "user", str(user.id), {})
    db.commit()
    return {"ok": True, "token": create_token(user.id, user.role, minutes, user.token_version)}


@router.patch("/profile")
def update_profile(body: ProfilePatchIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    user.language = body.language
    audit.log(db, user, "profile_updated", "user", str(user.id), {"language": body.language})
    db.commit()
    return user_view(user, db)


@router.post("/activate", status_code=201)
def activate_with_invite(body: InviteActivateIn, request: Request, db: Session = Depends(get_db)):
    """Activate a new ASHA or PHC Officer account using a single-use admin invite code."""
    ratelimit.check(f"activate:{request.client.host if request.client else 'x'}", 6, 60)
    code_norm = normalize_code(body.invite_code)
    if len(code_norm) < 6:
        raise HTTPException(400, "Invalid, used, or expired invite code")
    code_h = hashlib.sha256(code_norm.encode()).hexdigest()
    inv = db.execute(select(InviteCode).where(InviteCode.code_hash == code_h)).scalar_one_or_none()
    now = utcnow()
    if inv is None or inv.used_at is not None or inv.expires_at < now or inv.role not in ("asha", "officer"):
        audit.log(db, None, "invite_activate_failed", "invite", "", {})
        db.commit()
        raise HTTPException(400, "Invalid, used, or expired invite code")

    uname = body.username.strip().lower()
    if db.execute(select(User).where(User.username == uname)).scalar_one_or_none():
        raise HTTPException(409, "Username already exists")

    phone = normalize_phone(body.phone)
    u = User(
        username=uname,
        password_hash=hash_password(body.password),
        full_name=body.full_name.strip(),
        role=inv.role,
        phc_id=inv.phc_id,
        phone_enc=encrypt(phone),
        phone_hash=subject_hash(phone) if phone else None,
        language=body.language,
        active=True,
    )
    db.add(u)
    db.flush()
    inv.used_by_id = u.id
    inv.used_at = now
    s = get_settings()
    minutes = s.token_minutes_asha if u.role == "asha" else s.token_minutes_officer
    audit.log(db, u, "invite_activated", "invite", str(inv.id), {"role": u.role, "phc_id": u.phc_id, "phone_masked": mask_phone(phone)})
    db.commit()
    return {"token": create_token(u.id, u.role, minutes, u.token_version or 1), "user": user_view(u, db)}

