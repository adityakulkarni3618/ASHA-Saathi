"""Zero-downtime SECRET_KEY rotation CLI.

Re-encrypts encrypted phone numbers and recomputes HMAC pseudonyms + audit-log hashes in a
single transaction when rotating SECRET_KEY:

    python -m app.rotate_key --old-key "<old>" --new-key "<new>"
"""
import argparse
import base64
import hashlib
import hmac

from cryptography.fernet import Fernet, InvalidToken
from sqlalchemy import select

from . import audit
from .db import SessionLocal, iso
from .models import PHC, AuditLog, ConsentRecord, SmsMessage, User, Woman


def _fernet_for(secret: str) -> Fernet:
    key = base64.urlsafe_b64encode(hashlib.sha256(secret.encode()).digest())
    return Fernet(key)


def _hmac_for(secret: str, value: str) -> str:
    return hmac.new(secret.encode(), value.upper().encode(), hashlib.sha256).hexdigest()[:20]


def rotate(db, old_secret: str, new_secret: str) -> dict:
    if len(new_secret) < 32:
        raise ValueError("new_secret must be at least 32 characters")
    f_old = _fernet_for(old_secret)
    f_new = _fernet_for(new_secret)

    def _re_enc(cipher: str | None) -> tuple[str | None, str | None]:
        if not cipher:
            return None, None
        try:
            plain = f_old.decrypt(cipher.encode()).decode()
        except InvalidToken:
            plain = f_new.decrypt(cipher.encode()).decode()
        return plain, f_new.encrypt(plain.encode()).decode()

    counts = {"phcs": 0, "users": 0, "women": 0, "sms": 0, "consent": 0, "audit": 0}
    code_map: dict[str, str] = {}

    for p in db.execute(select(PHC)).scalars():
        if p.coordinator_phone_enc:
            _, p.coordinator_phone_enc = _re_enc(p.coordinator_phone_enc)
            counts["phcs"] += 1

    for u in db.execute(select(User)).scalars():
        if u.phone_enc:
            plain, u.phone_enc = _re_enc(u.phone_enc)
            if plain:
                u.phone_hash = _hmac_for(new_secret, plain)
            counts["users"] += 1

    for w in db.execute(select(Woman)).scalars():
        old_h = _hmac_for(old_secret, w.code)
        new_h = _hmac_for(new_secret, w.code)
        code_map[old_h] = new_h
        if w.phone_enc:
            plain, w.phone_enc = _re_enc(w.phone_enc)
            if plain:
                w.phone_hash = _hmac_for(new_secret, plain)
            counts["women"] += 1
        if getattr(w, "family_phone_enc", None):
            _, w.family_phone_enc = _re_enc(w.family_phone_enc)

    for c in db.execute(select(ConsentRecord)).scalars():
        if c.subject_hash in code_map:
            c.subject_hash = code_map[c.subject_hash]
            counts["consent"] += 1

    for m in db.execute(select(SmsMessage)).scalars():
        _, m.to_enc = _re_enc(m.to_enc)
        if m.subject_hash and m.subject_hash in code_map:
            m.subject_hash = code_map[m.subject_hash]
        counts["sms"] += 1

    prev = ""
    for e in db.execute(select(AuditLog).order_by(AuditLog.id)).scalars():
        if e.entity_ref in code_map:
            e.entity_ref = code_map[e.entity_ref]
        e.prev_hash = prev
        e.hash = audit._digest(prev, iso(e.ts), e.actor_id, e.actor_role, e.action, e.entity, e.entity_ref, e.details)
        prev = e.hash
        counts["audit"] += 1

    db.commit()
    return counts


def main():
    parser = argparse.ArgumentParser(description="Rotate SECRET_KEY and re-encrypt PII fields.")
    parser.add_argument("--old-key", required=True)
    parser.add_argument("--new-key", required=True)
    args = parser.parse_args()
    with SessionLocal() as db:
        print("Rotated:", rotate(db, args.old_key, args.new_key))


if __name__ == "__main__":
    main()
