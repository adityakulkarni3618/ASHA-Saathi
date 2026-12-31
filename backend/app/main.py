import asyncio
import logging
import os
import time
import uuid
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse, PlainTextResponse
from fastapi.staticfiles import StaticFiles
from sqlalchemy import func, select, text

from . import __version__, services
from .config import DEFAULT_SECRET, DEFAULT_SMS_SECRET, get_settings
from .db import Base, SessionLocal, engine
from .models import ConsentRecord, Referral, SmsMessage, Visit, Woman
from .routers import admin, auth, field, ivr, officer, public, push, sms, whatsapp

log = logging.getLogger("asha")
settings = get_settings()


def _tick():
    with SessionLocal() as db:
        n = services.escalate_overdue(db)
        db.commit()
        services.dispatch_outbox(db)
        if n:
            log.warning("escalated %d overdue referral(s)", n)


async def _worker():
    while True:
        try:
            await asyncio.to_thread(_tick)
        except Exception:  # keep the loop alive; the next tick retries
            log.exception("background tick failed")
        await asyncio.sleep(settings.sla_check_seconds)


def _run_migrations():
    try:
        from alembic import command
        from alembic.config import Config

        ini = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "alembic.ini"))
        if os.path.exists(ini):
            cfg = Config(ini)
            cfg.set_main_option("sqlalchemy.url", settings.sqlalchemy_database_url)
            command.upgrade(cfg, "head")
            return
    except Exception:
        log.exception("alembic auto-migration failed")
        raise


@asynccontextmanager
async def lifespan(app: FastAPI):
    if settings.is_production:
        if settings.secret_key == DEFAULT_SECRET or len(settings.secret_key) < 32:
            raise RuntimeError("Refusing to start in production with a default or short SECRET_KEY")
        if settings.sms_webhook_secret in (DEFAULT_SMS_SECRET, "change-me", ""):
            raise RuntimeError("Refusing to start in production with the default SMS_WEBHOOK_SECRET")
    if settings.auto_migrate:
        _run_migrations()
    else:
        Base.metadata.create_all(engine)
    if settings.seed_on_start:
        from .seed import seed

        with SessionLocal() as db:
            log.info("seed: %s", seed(db))
    task = asyncio.create_task(_worker()) if settings.run_background_worker else None
    yield
    if task:
        task.cancel()


app = FastAPI(title=settings.app_name, version=__version__, lifespan=lifespan,
              description="Pregnancy risk screening, referral and audit backend for ASHA workers.")

if settings.cors_origins:
    app.add_middleware(CORSMiddleware, allow_origins=[o.strip() for o in settings.cors_origins.split(",")],
                       allow_methods=["*"], allow_headers=["*"])


@app.middleware("http")
async def security_headers(request: Request, call_next):
    req_id = request.headers.get("X-Request-ID") or uuid.uuid4().hex[:12]
    t0 = time.monotonic()
    resp = await call_next(request)
    resp.headers["X-Request-ID"] = req_id
    resp.headers["X-Content-Type-Options"] = "nosniff"
    resp.headers["X-Frame-Options"] = "DENY"
    resp.headers["Referrer-Policy"] = "no-referrer"
    resp.headers["Permissions-Policy"] = "microphone=(self), camera=(self), geolocation=()"
    resp.headers["Content-Security-Policy"] = (
        "default-src 'self'; img-src 'self' data:; style-src 'self' 'unsafe-inline'; script-src 'self'; "
        "connect-src 'self'; manifest-src 'self'; worker-src 'self'; frame-ancestors 'none'"
    )
    if request.url.path.startswith("/api"):
        resp.headers["Cache-Control"] = "no-store"  # never let a proxy or browser keep health data
    elif request.url.path == "/" or request.url.path.endswith((".js", ".css", ".html", ".webmanifest", ".json")):
        resp.headers["Cache-Control"] = "no-cache"  # revalidate app shell so ES modules stay in sync
    if settings.is_production:
        log.info("req_id=%s method=%s path=%s status=%s ms=%.1f",
                 req_id, request.method, request.url.path, resp.status_code, (time.monotonic() - t0) * 1000)
    return resp


@app.get("/healthz", tags=["ops"])
def healthz():
    return {"ok": True, "version": __version__}


@app.get("/readyz", tags=["ops"])
def readyz():
    try:
        with SessionLocal() as db:
            db.execute(text("SELECT 1"))
        return {"ok": True, "db": "ready", "version": __version__}
    except Exception:
        return JSONResponse({"ok": False, "db": "unavailable"}, status_code=503)


@app.get("/metrics", include_in_schema=False)
def prometheus_metrics():
    """De-identified operational Prometheus metrics for Grafana / health-systems monitoring."""
    with SessionLocal() as db:
        women = db.execute(select(func.count(Woman.id))).scalar_one()
        visits_by_level = dict(db.execute(select(Visit.risk_level, func.count(Visit.id)).group_by(Visit.risk_level)).all())
        pending = db.execute(select(func.count(Referral.id)).where(Referral.status == "pending")).scalar_one()
        escalated = db.execute(select(func.count(Referral.id)).where(Referral.escalated_at.is_not(None))).scalar_one()
        outbox_by_status = dict(db.execute(select(SmsMessage.status, func.count(SmsMessage.id)).group_by(SmsMessage.status)).all())
        withdrawals = db.execute(select(func.count(ConsentRecord.id)).where(ConsentRecord.event == "withdrawn")).scalar_one()

    lines = [
        "# HELP asha_women_total Active registered women",
        "# TYPE asha_women_total gauge",
        f"asha_women_total {women}",
        "# HELP asha_visits_total Recorded visits by risk level",
        "# TYPE asha_visits_total counter",
    ]
    for lvl in ("low", "watch", "high"):
        lines.append(f'asha_visits_total{{risk_level="{lvl}"}} {visits_by_level.get(lvl, 0)}')
    lines += [
        "# HELP asha_referrals_pending Pending officer referrals",
        "# TYPE asha_referrals_pending gauge",
        f"asha_referrals_pending {pending}",
        "# HELP asha_referrals_escalated_total SLA-escalated referrals",
        "# TYPE asha_referrals_escalated_total counter",
        f"asha_referrals_escalated_total {escalated}",
        "# HELP asha_sms_outbox SMS outbox queue depth by status",
        "# TYPE asha_sms_outbox gauge",
    ]
    for st in ("queued", "sent", "failed"):
        lines.append(f'asha_sms_outbox{{status="{st}"}} {outbox_by_status.get(st, 0)}')
    lines += [
        "# HELP asha_consent_withdrawals_total Total consent withdrawals",
        "# TYPE asha_consent_withdrawals_total counter",
        f"asha_consent_withdrawals_total {withdrawals}",
    ]
    return PlainTextResponse("\n".join(lines) + "\n", media_type="text/plain; version=0.0.4; charset=utf-8")


for r in (auth.router, field.router, officer.router, public.router, push.router, sms.router, ivr.router, whatsapp.router, admin.router):
    app.include_router(r)

_frontend = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", settings.frontend_dir))
if os.path.isdir(_frontend):

    @app.get("/sw.js", include_in_schema=False)
    def service_worker():
        return FileResponse(os.path.join(_frontend, "sw.js"), media_type="text/javascript", headers={"Cache-Control": "no-cache"})

    app.mount("/", StaticFiles(directory=_frontend, html=True), name="frontend")
