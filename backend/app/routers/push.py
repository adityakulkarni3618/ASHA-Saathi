"""W3C Web Push (VAPID) subscription endpoints."""
from fastapi import APIRouter, Depends, Header
from sqlalchemy import select
from sqlalchemy.orm import Session

from .. import audit, webpush
from ..db import get_db
from ..deps import current_user
from ..models import PushSubscription, User
from ..schemas import PushSubscribeIn, PushUnsubscribeIn

router = APIRouter(prefix="/api/push", tags=["push"])


@router.get("/public-key")
def push_public_key(user: User = Depends(current_user)):
    """Return the server's URL-safe base64 VAPID applicationServerKey."""
    return {"public_key": webpush.public_vapid_key()}


@router.get("/subscriptions")
def list_my_subscriptions(user: User = Depends(current_user), db: Session = Depends(get_db)):
    rows = db.execute(select(PushSubscription).where(PushSubscription.user_id == user.id)).scalars().all()
    return [{"id": s.id, "endpoint_hint": "…" + s.endpoint[-24:], "user_agent": s.user_agent} for s in rows]


@router.post("/subscribe", status_code=201)
def subscribe_push(
    body: PushSubscribeIn,
    user: User = Depends(current_user),
    user_agent: str = Header(default=""),
    db: Session = Depends(get_db),
):
    endpoint = body.endpoint.strip()
    ehash = webpush.endpoint_digest(endpoint)
    sub = db.execute(select(PushSubscription).where(PushSubscription.endpoint_hash == ehash)).scalar_one_or_none()
    if sub is None:
        sub = PushSubscription(
            user_id=user.id,
            phc_id=user.phc_id,
            role=user.role,
            endpoint=endpoint,
            endpoint_hash=ehash,
            p256dh=body.keys.p256dh,
            auth=body.keys.auth,
            user_agent=user_agent[:120],
        )
        db.add(sub)
    else:
        sub.user_id = user.id
        sub.phc_id = user.phc_id
        sub.role = user.role
        sub.endpoint = endpoint
        sub.p256dh = body.keys.p256dh
        sub.auth = body.keys.auth
        sub.user_agent = user_agent[:120]
    db.flush()
    audit.log(db, user, "push_subscribed", "push", ehash[:12], {"role": user.role})
    db.commit()
    return {"ok": True, "id": sub.id}


@router.post("/unsubscribe")
def unsubscribe_push(body: PushUnsubscribeIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    ehash = webpush.endpoint_digest(body.endpoint)
    sub = db.execute(
        select(PushSubscription).where(PushSubscription.endpoint_hash == ehash, PushSubscription.user_id == user.id)
    ).scalar_one_or_none()
    if sub is not None:
        db.delete(sub)
        audit.log(db, user, "push_unsubscribed", "push", ehash[:12], {})
        db.commit()
    return {"ok": True}
