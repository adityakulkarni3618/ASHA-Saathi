"""Real-time queue change notification bus (in-process + optional Redis Pub/Sub).

When REDIS_URL is configured, separate API workers and the standalone SLA worker
publish queue changes over Redis Pub/Sub so officer SSE streams update immediately
instead of waiting for a fixed DB polling interval. Falls back seamlessly to
in-process wakeup events for single-node deployments and tests.
"""
import asyncio
import logging
import threading

from sqlalchemy import event
from sqlalchemy.orm import Session

from . import ratelimit
from .config import get_settings

log = logging.getLogger("asha.events")

CHANNEL = "asha:queue_events"
_lock = threading.Lock()
_listeners: set[tuple[asyncio.AbstractEventLoop, asyncio.Event, int | None]] = set()
_redis_sub_started = False


def _wake_local(phc_id: int | None = None) -> None:
    with _lock:
        targets = list(_listeners)
    for loop, ev, sub_phc in targets:
        if sub_phc is not None and phc_id is not None and sub_phc != phc_id:
            continue
        try:
            loop.call_soon_threadsafe(ev.set)
        except RuntimeError:
            pass


def _ensure_redis_subscriber() -> None:
    global _redis_sub_started
    if _redis_sub_started:
        return
    url = get_settings().redis_url.strip()
    if not url:
        return
    client = ratelimit._get_redis()
    if client is None:
        return
    with _lock:
        if _redis_sub_started:
            return
        _redis_sub_started = True

    def _run():
        try:
            pubsub = client.pubsub(ignore_subscribe_messages=True)
            pubsub.subscribe(CHANNEL)
            for msg in pubsub.listen():
                data = msg.get("data")
                raw = data.decode("utf-8") if isinstance(data, bytes) else str(data or "*")
                pid = int(raw) if raw.isdigit() else None
                _wake_local(pid)
        except Exception:
            log.debug("Redis pubsub listener stopped", exc_info=True)
        finally:
            global _redis_sub_started
            _redis_sub_started = False

    threading.Thread(target=_run, name="asha-redis-pubsub", daemon=True).start()


def publish_queue_changed(phc_id: int | None = None) -> None:
    """Broadcast a referral queue state change to live SSE streams."""
    _wake_local(phc_id)
    client = ratelimit._get_redis()
    if client is not None:
        try:
            client.publish(CHANNEL, str(phc_id) if phc_id is not None else "*")
        except Exception:
            pass


def queue_notify(db: Session, phc_id: int | None = None) -> None:
    """Defer queue event publication until the current SQLAlchemy transaction commits."""
    pending = db.info.setdefault("_notify_phcs", set())
    pending.add(phc_id)


@event.listens_for(Session, "after_commit")
def _on_after_commit(session: Session) -> None:
    phc_ids = session.info.pop("_notify_phcs", None)
    if phc_ids:
        for pid in phc_ids:
            publish_queue_changed(pid)


@event.listens_for(Session, "after_rollback")
def _on_after_rollback(session: Session) -> None:
    session.info.pop("_notify_phcs", None)


class QueueSubscription:
    """Async waiter for queue changes scoped to an optional PHC."""

    def __init__(self, phc_id: int | None):
        self.phc_id = phc_id
        self.loop = asyncio.get_running_loop()
        self.event = asyncio.Event()

    def __enter__(self):
        _ensure_redis_subscriber()
        with _lock:
            _listeners.add((self.loop, self.event, self.phc_id))
        return self

    def __exit__(self, *_):
        with _lock:
            _listeners.discard((self.loop, self.event, self.phc_id))

    async def wait(self, timeout_s: float = 15.0) -> bool:
        try:
            await asyncio.wait_for(self.event.wait(), timeout=timeout_s)
            self.event.clear()
            return True
        except asyncio.TimeoutError:
            return False


def reset() -> None:
    global _redis_sub_started
    with _lock:
        _listeners.clear()
        _redis_sub_started = False
