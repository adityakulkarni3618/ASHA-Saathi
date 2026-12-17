"""Standalone background worker for SLA escalations and SMS outbox dispatch.

Run separately in multi-worker / multi-container production deployments (with
RUN_BACKGROUND_WORKER=false on API nodes):

    python -m app.worker
"""
import logging
import signal
import time

from . import services
from .config import get_settings
from .db import SessionLocal

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
log = logging.getLogger("asha.worker")
_running = True


def _stop(*_):
    global _running
    _running = False


def run_once() -> tuple[int, int]:
    with SessionLocal() as db:
        escalated = services.escalate_overdue(db)
        db.commit()
        sent = services.dispatch_outbox(db)
        return escalated, sent


def main():
    signal.signal(signal.SIGINT, _stop)
    signal.signal(signal.SIGTERM, _stop)
    interval = max(5, get_settings().sla_check_seconds)
    log.info("ASHA Saathi background worker started (interval=%ss)", interval)
    while _running:
        try:
            esc, sent = run_once()
            if esc or sent:
                log.info("tick escalated=%d sms_sent=%d", esc, sent)
        except Exception:
            log.exception("worker tick failed")
        for _ in range(interval):
            if not _running:
                break
            time.sleep(1)
    log.info("ASHA Saathi background worker stopped")


if __name__ == "__main__":
    main()
