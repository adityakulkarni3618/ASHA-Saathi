"""Operational pre-flight verification for ASHA Saathi deployments.

Run before starting or promoting a production deployment:

    python -m app.preflight
"""
import json
import os
import sys

from sqlalchemy import func, inspect, select, text

from . import audit, ratelimit
from .config import DEFAULT_SECRET, DEFAULT_SMS_SECRET, get_settings
from .db import SessionLocal, engine
from .models import WebAuthnCredential


def check_preflight() -> dict:
    s = get_settings()
    checks: dict[str, object] = {"environment": s.environment}
    ok = True

    try:
        with SessionLocal() as db:
            db.execute(text("SELECT 1"))
            bind = db.get_bind()
            dialect = bind.dialect.name if bind is not None else "unknown"
            tables = set(inspect(engine).get_table_names())
            checks["db_connected"] = True
            checks["db_dialect"] = dialect
            checks["tables_present"] = len(tables) >= 9
            if not checks["tables_present"]:
                ok = False
            chain = audit.verify_chain(db)
            checks["audit_chain_ok"] = chain["ok"]
            checks["audit_entries"] = chain["checked"]
            if "webauthn_credentials" in tables:
                checks["webauthn_credentials"] = db.execute(select(func.count(WebAuthnCredential.id))).scalar_one()
            if "alembic_version" in tables:
                checks["alembic_revision"] = db.execute(text("SELECT version_num FROM alembic_version")).scalar_one_or_none()
            if not chain["ok"]:
                ok = False
    except Exception as exc:
        checks["db_connected"] = False
        checks["db_error"] = str(exc)
        ok = False

    if s.redis_url.strip():
        r = ratelimit._get_redis()
        checks["redis_configured"] = True
        checks["redis_ok"] = r is not None
    else:
        checks["redis_configured"] = False

    if s.is_production:
        strong_key = s.secret_key != DEFAULT_SECRET and len(s.secret_key) >= 32
        strong_hook = s.sms_webhook_secret not in (DEFAULT_SMS_SECRET, "change-me", "")
        checks["production_secret_key_ok"] = strong_key
        checks["production_webhook_secret_ok"] = strong_hook
        checks["teleconsult_https_ok"] = s.teleconsult_base_url.lower().startswith("https://")
        checks["ephemeral_sqlite_warning"] = checks.get("db_dialect") == "sqlite"
        if not (strong_key and strong_hook):
            ok = False

    checks["adapters"] = {"sms": s.sms_provider, "phc": s.phc_provider, "abdm": s.abdm_provider, "whatsapp": s.whatsapp_provider}
    checks["risk_model_present"] = os.path.exists(s.risk_model_path)
    checks["ok"] = ok
    return checks


def main():
    res = check_preflight()
    print(json.dumps(res, indent=2))
    sys.exit(0 if res["ok"] else 1)


if __name__ == "__main__":
    main()
