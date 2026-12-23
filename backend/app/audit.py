import hashlib
import json
import threading

from sqlalchemy import event, select, text
from sqlalchemy.orm import Session

from .db import iso, utcnow
from .models import AuditLog, User

_LOCAL_LOCK = threading.RLock()
_PG_AUDIT_LOCK_KEY = 710421


def _digest(prev: str, ts: str, actor_id, role: str, action: str, entity: str, ref: str, details: dict) -> str:
    body = json.dumps([prev, ts, actor_id, role, action, entity, ref, details], sort_keys=True, ensure_ascii=False)
    return hashlib.sha256(body.encode()).hexdigest()


@event.listens_for(Session, "after_transaction_end")
def _release_local_chain_lock(session: Session, transaction):
    if transaction.parent is not None:
        return
    depth = session.info.pop("_audit_lock_depth", 0)
    for _ in range(depth):
        try:
            _LOCAL_LOCK.release()
        except RuntimeError:
            break


def _acquire_chain_lock(db: Session):
    """Serialize hash-chain appends until transaction commit/rollback.

    On PostgreSQL, pg_advisory_xact_lock holds until COMMIT/ROLLBACK across all processes.
    On SQLite, a process-wide RLock is held until the top-level transaction ends.
    """
    bind = db.get_bind()
    if bind is not None and bind.dialect.name == "postgresql":
        db.execute(text("SELECT pg_advisory_xact_lock(:k)"), {"k": _PG_AUDIT_LOCK_KEY})
        return
    _LOCAL_LOCK.acquire()
    db.info["_audit_lock_depth"] = db.info.get("_audit_lock_depth", 0) + 1


def log(db: Session, actor: User | None, action: str, entity: str = "", ref: str = "", details: dict | None = None):
    """Append an audit entry inside the caller's transaction (so the record commits or rolls back
    together with the decision it describes)."""
    details = details or {}
    _acquire_chain_lock(db)
    last = db.execute(select(AuditLog).order_by(AuditLog.id.desc()).limit(1)).scalar_one_or_none()
    prev = last.hash if last else ""
    ts = utcnow().replace(microsecond=0)
    role = actor.role if actor else "system"
    actor_id = actor.id if actor else None
    entry = AuditLog(
        ts=ts, actor_id=actor_id, actor_role=role, action=action, entity=entity, entity_ref=ref,
        details=details, prev_hash=prev,
        hash=_digest(prev, iso(ts), actor_id, role, action, entity, ref, details),
    )
    db.add(entry)
    db.flush()
    return entry


def verify_chain(db: Session) -> dict:
    prev = ""
    count = 0
    for e in db.execute(select(AuditLog).order_by(AuditLog.id)).scalars():
        expected = _digest(prev, iso(e.ts), e.actor_id, e.actor_role, e.action, e.entity, e.entity_ref, e.details)
        if e.prev_hash != prev or e.hash != expected:
            return {"ok": False, "checked": count, "broken_at": e.id}
        prev = e.hash
        count += 1
    return {"ok": True, "checked": count, "broken_at": None}
