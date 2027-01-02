"""Inbound WhatsApp webhook reusing the same structured VISIT / STATUS / WITHDRAW commands."""
import hmac

from fastapi import APIRouter, Depends, Header, HTTPException
from sqlalchemy.orm import Session

from ..config import get_settings
from ..db import get_db
from ..integrations import whatsapp as wa_adapter
from ..schemas import SmsInboundIn, WhatsAppInboundIn
from . import sms as sms_router

router = APIRouter(prefix="/api/whatsapp", tags=["whatsapp"])

WA_HELP = (
    "ASHA Saathi WhatsApp:\n"
    "• VISIT <CODE> BP 150/100 HB 8.5 WK 34 [TEMP 38.6] [SPO2 92] [PROT +2] SYM headache\n"
    "• STATUS <CODE>\n"
    "• WITHDRAW <CODE>"
)


@router.post("/inbound")
def inbound(
    body: WhatsAppInboundIn,
    x_webhook_secret: str = Header(default=""),
    db: Session = Depends(get_db),
):
    expected = get_settings().sms_webhook_secret
    if not expected or not hmac.compare_digest(x_webhook_secret, expected):
        raise HTTPException(401, "Bad webhook secret")
    txt = (body.text or "").strip()
    if not txt or txt.upper() in ("HI", "HELLO", "HELP", "MENU", "START", "?"):
        reply = WA_HELP
        wa_adapter.send_message(body.sender, reply)
        return {"channel": "whatsapp", "reply": reply}

    # Reuse validated SMS command parser cleanly without duplicating business logic.
    sms_in = SmsInboundIn(**{"from": body.sender[-20:], "text": txt[:300]})
    res = sms_router.inbound(sms_in, x_webhook_secret=x_webhook_secret, db=db)
    reply = res["reply"]
    if txt.upper().startswith("VISIT "):
        # Tag channel cleanly in response metadata; reuse SMS reply text
        pass
    wa_adapter.send_message(body.sender, reply)
    return {"channel": "whatsapp", **res}
