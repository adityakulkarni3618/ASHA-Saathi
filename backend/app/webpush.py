"""Zero-dependency W3C Web Push (VAPID + RFC 8291 aes128gcm) dispatcher.

Uses `cryptography` for P-256 ECDH + AES-GCM payload encryption and `pyjwt` (ES256)
for VAPID headers, plus `httpx` to deliver pushes when the browser tab is closed.
Payloads are strictly de-identified (alert type, counts, and navigation route only).
"""
import base64
import hashlib
import json
import logging
import os
import struct
import threading
import time
from urllib.parse import urlparse

import httpx
import jwt
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF
from sqlalchemy import event, select
from sqlalchemy.orm import Session

from .config import get_settings
from .db import SessionLocal, utcnow
from .models import PushSubscription

log = logging.getLogger("asha.push")
_SECP256R1_ORDER = 0xFFFFFFFF00000000FFFFFFFFFFFFFFFFBCE6FAADA7179E84F3B9CAC2FC632551


def _b64u_enc(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def _b64u_dec(s: str) -> bytes:
    pad = "=" * ((4 - len(s) % 4) % 4)
    return base64.urlsafe_b64decode(s + pad)


def _hkdf(salt: bytes, ikm: bytes, info: bytes, length: int) -> bytes:
    return HKDF(algorithm=hashes.SHA256(), length=length, salt=salt, info=info).derive(ikm)


def endpoint_digest(endpoint: str) -> str:
    return hashlib.sha256(endpoint.strip().encode("utf-8")).hexdigest()


def _vapid_keypair() -> tuple[ec.EllipticCurvePrivateKey, str]:
    s = get_settings()
    priv_raw = (s.vapid_private_key or "").strip()
    if priv_raw:
        if "BEGIN" in priv_raw:
            priv = serialization.load_pem_private_key(priv_raw.encode("utf-8"), password=None)
        else:
            val = int.from_bytes(_b64u_dec(priv_raw), "big")
            priv = ec.derive_private_key(val, ec.SECP256R1())
    else:
        # Derive a stable VAPID P-256 private scalar from SECRET_KEY so Render works zero-config
        seed = _hkdf(b"asha-saathi-vapid-v1", s.secret_key.encode("utf-8"), b"ecdsa-p256", 48)
        scalar = (int.from_bytes(seed, "big") % (_SECP256R1_ORDER - 1)) + 1
        priv = ec.derive_private_key(scalar, ec.SECP256R1())

    pub_raw = priv.public_key().public_bytes(
        serialization.Encoding.X962,
        serialization.PublicFormat.UncompressedPoint,
    )
    pub_b64u = (s.vapid_public_key or "").strip() or _b64u_enc(pub_raw)
    return priv, pub_b64u


def public_vapid_key() -> str:
    return _vapid_keypair()[1]


def build_vapid_headers(endpoint: str) -> dict[str, str]:
    parsed = urlparse(endpoint)
    aud = f"{parsed.scheme}://{parsed.netloc}"
    priv, pub_b64u = _vapid_keypair()
    now = int(time.time())
    token = jwt.encode(
        {"aud": aud, "exp": now + 12 * 3600, "sub": get_settings().vapid_subject},
        priv,
        algorithm="ES256",
    )
    return {
        "Authorization": f"vapid t={token}, k={pub_b64u}",
        "TTL": "1800",
        "Urgency": "high",
        "Content-Encoding": "aes128gcm",
        "Content-Type": "application/octet-stream",
    }


def encrypt_rfc8291(payload: bytes, p256dh_b64u: str, auth_b64u: str) -> bytes:
    """Encrypt a push message according to RFC 8291 (`aes128gcm`)."""
    ua_pub_bytes = _b64u_dec(p256dh_b64u)
    auth_secret = _b64u_dec(auth_b64u)
    ua_pub = ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), ua_pub_bytes)

    eph_priv = ec.generate_private_key(ec.SECP256R1())
    eph_pub_bytes = eph_priv.public_key().public_bytes(
        serialization.Encoding.X962,
        serialization.PublicFormat.UncompressedPoint,
    )
    shared = eph_priv.exchange(ec.ECDH(), ua_pub)
    salt = os.urandom(16)

    key_info = b"WebPush: info\x00" + ua_pub_bytes + eph_pub_bytes
    ikm = _hkdf(auth_secret, shared, key_info, 32)
    cek = _hkdf(salt, ikm, b"Content-Encoding: aes128gcm\x00", 16)
    nonce = _hkdf(salt, ikm, b"Content-Encoding: nonce\x00", 12)

    ct = AESGCM(cek).encrypt(nonce, payload + b"\x02", None)
    header = salt + struct.pack("!IB", 4096, len(eph_pub_bytes)) + eph_pub_bytes
    return header + ct


def send_one(sub_endpoint: str, p256dh: str, auth: str, body: dict, client: httpx.Client | None = None) -> tuple[bool, int]:
    """Deliver a single push payload; returns (delivered_ok, status_code)."""
    headers = build_vapid_headers(sub_endpoint)
    encrypted = encrypt_rfc8291(json.dumps(body, separators=(",", ":")).encode("utf-8"), p256dh, auth)
    c = client or httpx.Client(timeout=6.0)
    try:
        res = c.post(sub_endpoint, content=encrypted, headers=headers)
        return (200 <= res.status_code < 300), res.status_code
    except Exception as exc:
        log.debug("Push delivery failed (%s)", type(exc).__name__)
        return False, 0
    finally:
        if client is None:
            c.close()


def _deliver_for_targets(user_ids: list[int] | None, phc_id: int | None, roles: tuple[str, ...] | None, body: dict) -> int:
    delivered = 0
    with SessionLocal() as db:
        q = select(PushSubscription)
        if user_ids is not None:
            if not user_ids:
                return 0
            q = q.where(PushSubscription.user_id.in_(user_ids))
        if roles is not None:
            q = q.where(PushSubscription.role.in_(roles))
        if phc_id is not None and roles is not None:
            # Admins watch all PHCs; officers watch their own PHC
            q = q.where((PushSubscription.phc_id == phc_id) | (PushSubscription.role == "admin"))
        subs = db.execute(q).scalars().all()
        if not subs:
            return 0

        now = utcnow()
        with httpx.Client(timeout=6.0) as client:
            for sub in subs:
                ok, code = send_one(sub.endpoint, sub.p256dh, sub.auth, body, client=client)
                if ok:
                    sub.last_sent_at = now
                    delivered += 1
                elif code in (404, 410):
                    db.delete(sub)
        db.commit()
    return delivered


def schedule_push(user_ids: list[int] | None, phc_id: int | None, roles: tuple[str, ...] | None, body: dict) -> None:
    """Send push notifications asynchronously on a background thread so API calls stay fast."""
    def _run():
        try:
            _deliver_for_targets(user_ids, phc_id, roles, body)
        except Exception:
            log.debug("Background push dispatch error", exc_info=True)

    threading.Thread(target=_run, name="asha-webpush", daemon=True).start()


def queue_push_notification(db: Session, *, phc_id: int | None = None, roles: tuple[str, ...] | None = None, user_ids: list[int] | None = None, body: dict) -> None:
    """Attach a push payload to Session.info so callers can flush after commit."""
    pending = db.info.setdefault("_pending_pushes", [])
    pending.append((user_ids, phc_id, roles, body))


def flush_queued_pushes(db: Session, sync: bool = False) -> int:
    pending = db.info.pop("_pending_pushes", None) or []
    total = 0
    for user_ids, phc_id, roles, body in pending:
        if sync:
            total += _deliver_for_targets(user_ids, phc_id, roles, body)
        else:
            schedule_push(user_ids, phc_id, roles, body)
    return total


@event.listens_for(Session, "after_commit")
def _on_after_commit_push(session: Session) -> None:
    if session.info.get("_pending_pushes"):
        flush_queued_pushes(session, sync=False)


@event.listens_for(Session, "after_rollback")
def _on_after_rollback_push(session: Session) -> None:
    session.info.pop("_pending_pushes", None)

