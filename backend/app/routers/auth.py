import hashlib

from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy import select
from sqlalchemy.orm import Session

from .. import audit, ratelimit, webauthn_util
from ..config import get_settings
from ..db import get_db, iso, utcnow
from ..deps import current_user
from ..models import PHC, InviteCode, User, WebAuthnCredential
from ..schemas import (
    InviteActivateIn,
    LoginIn,
    PasswordChangeIn,
    ProfilePatchIn,
    WebAuthnLoginOptionsIn,
    WebAuthnLoginVerifyIn,
    WebAuthnRegisterVerifyIn,
)
from ..security import create_token, decrypt, encrypt, hash_password, mask_phone, normalize_code, normalize_phone, subject_hash, verify_password

router = APIRouter(prefix="/api/auth", tags=["auth"])


def user_view(u: User, db: Session) -> dict:
    phc = db.get(PHC, u.phc_id) if u.phc_id else None
    phone = decrypt(u.phone_enc) if u.phone_enc else None
    return {
        "id": u.id, "username": u.username, "full_name": u.full_name, "role": u.role, "language": u.language,
        "phone_masked": mask_phone(phone),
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
    if inv is None or inv.used_at is not None or inv.expires_at < now or inv.role not in ("asha", "officer", "fru_staff"):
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


def _cred_view(c: WebAuthnCredential) -> dict:
    return {
        "id": c.id,
        "credential_id": c.credential_id,
        "device_label": c.device_label,
        "created_at": iso(c.created_at),
        "last_used_at": iso(c.last_used_at),
    }


@router.get("/webauthn/credentials")
def list_webauthn_credentials(user: User = Depends(current_user), db: Session = Depends(get_db)):
    rows = db.execute(select(WebAuthnCredential).where(WebAuthnCredential.user_id == user.id).order_by(WebAuthnCredential.id.desc())).scalars().all()
    return [_cred_view(c) for c in rows]


@router.delete("/webauthn/credentials/{cred_row_id}")
def delete_webauthn_credential(cred_row_id: int, user: User = Depends(current_user), db: Session = Depends(get_db)):
    c = db.get(WebAuthnCredential, cred_row_id)
    if c is None or c.user_id != user.id:
        raise HTTPException(404, "Credential not found")
    db.delete(c)
    audit.log(db, user, "webauthn_revoked", "webauthn", str(cred_row_id), {})
    db.commit()
    return {"ok": True}


@router.post("/webauthn/register/options")
def webauthn_register_options(request: Request, user: User = Depends(current_user), db: Session = Depends(get_db)):
    rp_id = webauthn_util.resolve_rp_id(request.headers.get("host"))
    challenge, token = webauthn_util.issue_challenge("register", user.id, rp_id)
    existing = db.execute(select(WebAuthnCredential.credential_id).where(WebAuthnCredential.user_id == user.id)).scalars().all()
    return {
        "challenge": challenge,
        "challenge_token": token,
        "rp": {"name": "ASHA Saathi", "id": rp_id},
        "user": {
            "id": webauthn_util.b64u_encode(str(user.id).encode("utf-8")),
            "name": user.username,
            "displayName": user.full_name or user.username,
        },
        "pubKeyCredParams": [{"type": "public-key", "alg": -7}, {"type": "public-key", "alg": -257}],
        "excludeCredentials": [{"type": "public-key", "id": cid, "transports": ["internal"]} for cid in existing],
    }


@router.post("/webauthn/register/verify", status_code=201)
def webauthn_register_verify(body: WebAuthnRegisterVerifyIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    try:
        ch = webauthn_util.consume_challenge(body.challenge_token, "register")
        if ch.get("uid") != user.id:
            raise webauthn_util.WebAuthnError("Challenge belongs to another user", 403)
        webauthn_util.verify_client_data(body.client_data_json, "webauthn.create", ch["ch"], ch["rp"])
        webauthn_util.validate_spki_key(body.public_key_spki_b64, body.alg)
    except webauthn_util.WebAuthnError as exc:
        raise HTTPException(exc.status, exc.message)

    existing = db.execute(select(WebAuthnCredential).where(WebAuthnCredential.credential_id == body.credential_id)).scalar_one_or_none()
    if existing is not None and existing.user_id != user.id:
        raise HTTPException(409, "Credential already bound to another account")
    if existing is None:
        existing = WebAuthnCredential(
            user_id=user.id,
            credential_id=body.credential_id,
            public_key_spki_b64=body.public_key_spki_b64,
            alg=body.alg,
            device_label=body.device_label.strip() or "This device",
        )
        db.add(existing)
    else:
        existing.public_key_spki_b64 = body.public_key_spki_b64
        existing.alg = body.alg
        existing.device_label = body.device_label.strip() or existing.device_label
    db.flush()
    audit.log(db, user, "webauthn_enrolled", "webauthn", str(existing.id), {"alg": body.alg})
    db.commit()
    return _cred_view(existing)


@router.post("/webauthn/login/options")
def webauthn_login_options(body: WebAuthnLoginOptionsIn, request: Request, db: Session = Depends(get_db)):
    ratelimit.check(f"webauthn:{request.client.host if request.client else 'x'}", 15, 60)
    creds: list[WebAuthnCredential] = []
    uid: int | None = None
    if body.credential_id:
        c = db.execute(select(WebAuthnCredential).where(WebAuthnCredential.credential_id == body.credential_id)).scalar_one_or_none()
        if c:
            creds = [c]
            uid = c.user_id
    elif body.username:
        u = db.execute(select(User).where(User.username == body.username.strip().lower(), User.active.is_(True))).scalar_one_or_none()
        if u:
            uid = u.id
            creds = db.execute(select(WebAuthnCredential).where(WebAuthnCredential.user_id == u.id)).scalars().all()
    if not creds:
        raise HTTPException(404, "No biometric passkey registered for this account")
    rp_id = webauthn_util.resolve_rp_id(request.headers.get("host"))
    challenge, token = webauthn_util.issue_challenge("login", uid, rp_id)
    return {
        "challenge": challenge,
        "challenge_token": token,
        "rpId": rp_id,
        "allowCredentials": [{"type": "public-key", "id": c.credential_id, "transports": ["internal"]} for c in creds],
    }


@router.post("/webauthn/login/verify")
def webauthn_login_verify(body: WebAuthnLoginVerifyIn, request: Request, db: Session = Depends(get_db)):
    ratelimit.check(f"webauthn:{request.client.host if request.client else 'x'}", 15, 60)
    try:
        ch = webauthn_util.consume_challenge(body.challenge_token, "login")
        cred = db.execute(select(WebAuthnCredential).where(WebAuthnCredential.credential_id == body.credential_id)).scalar_one_or_none()
        if cred is None:
            raise webauthn_util.WebAuthnError("Passkey not recognized", 401)
        if ch.get("uid") is not None and ch["uid"] != cred.user_id:
            raise webauthn_util.WebAuthnError("Credential does not match challenge user", 401)
        user = db.get(User, cred.user_id)
        if user is None or not user.active:
            raise webauthn_util.WebAuthnError("Account inactive or unavailable", 401)
        client_raw = webauthn_util.verify_client_data(body.client_data_json, "webauthn.get", ch["ch"], ch["rp"])
        new_cnt = webauthn_util.verify_assertion(
            cred.public_key_spki_b64,
            cred.alg,
            ch["rp"],
            client_raw,
            body.authenticator_data,
            body.signature,
            cred.sign_count or 0,
        )
    except webauthn_util.WebAuthnError as exc:
        audit.log(db, None, "webauthn_failed", "webauthn", "", {})
        db.commit()
        raise HTTPException(exc.status, exc.message)

    cred.sign_count = new_cnt
    cred.last_used_at = utcnow()
    s = get_settings()
    minutes = s.token_minutes_asha if user.role == "asha" else s.token_minutes_officer
    audit.log(db, user, "webauthn_login", "user", str(user.id), {"cred_id": cred.id})
    db.commit()
    return {"token": create_token(user.id, user.role, minutes, user.token_version or 1), "user": user_view(user, db)}

