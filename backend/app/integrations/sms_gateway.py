"""SMS gateway adapter.

Supports:
- `mock` (default): logs masked number and marks sent.
- `msg91`: India DLT-ready MSG91 Flow API (`MSG91_AUTH_KEY`, `MSG91_SENDER_ID`, `MSG91_TEMPLATE_ID`).
- `twilio`: Twilio Messages REST API (`TWILIO_ACCOUNT_SID`, `TWILIO_AUTH_TOKEN`, `TWILIO_FROM_NUMBER`).
- `webhook`: Generic HTTPS JSON gateway (`SMS_GATEWAY_URL`, optional `SMS_GATEWAY_TOKEN`).
"""
import logging
import uuid

import httpx

from ..config import get_settings

log = logging.getLogger("asha.sms")


def _e164_india(phone: str) -> str:
    digits = "".join(ch for ch in phone if ch.isdigit())
    if len(digits) == 10:
        return "+91" + digits
    if digits.startswith("91") and len(digits) == 12:
        return "+" + digits
    return "+" + digits if digits else phone


def send_with_receipt(to: str, body: str) -> tuple[bool, str | None, str | None]:
    """Send an SMS and return (ok, provider_ref, error_message)."""
    s = get_settings()
    provider = s.sms_provider.lower().strip()
    masked = "***" + to[-4:] if to else "***"

    if provider == "mock":
        log.info("MOCK SMS to %s: %s", masked, body)
        return True, f"mock-{uuid.uuid4().hex[:12]}", None

    try:
        if provider == "webhook":
            if not s.sms_gateway_url:
                return False, None, "SMS_GATEWAY_URL not configured"
            headers = {"Content-Type": "application/json"}
            if s.sms_gateway_token:
                headers["Authorization"] = f"Bearer {s.sms_gateway_token}"
            r = httpx.post(s.sms_gateway_url, json={"to": _e164_india(to), "body": body}, headers=headers, timeout=8.0)
            if 200 <= r.status_code < 300:
                ref = None
                try:
                    ref = str(r.json().get("id") or r.json().get("message_id") or "")[:80] or None
                except Exception:
                    pass
                return True, ref or f"wh-{r.status_code}", None
            return False, None, f"HTTP {r.status_code}"

        if provider == "msg91":
            if not s.msg91_auth_key or not s.msg91_template_id:
                return False, None, "MSG91 credentials/template_id not configured"
            mobile = _e164_india(to).lstrip("+")
            payload = {
                "template_id": s.msg91_template_id,
                "sender": s.msg91_sender_id,
                "short_url": "0",
                "recipients": [{"mobiles": mobile, "var1": body}],
            }
            r = httpx.post(
                "https://control.msg91.com/api/v5/flow/",
                json=payload,
                headers={"authkey": s.msg91_auth_key, "Content-Type": "application/json"},
                timeout=8.0,
            )
            if 200 <= r.status_code < 300:
                data = r.json() if r.headers.get("content-type", "").startswith("application/json") else {}
                return True, str(data.get("request_id") or "msg91-ok")[:80], None
            return False, None, f"MSG91 HTTP {r.status_code}"

        if provider == "twilio":
            if not (s.twilio_account_sid and s.twilio_auth_token and s.twilio_from_number):
                return False, None, "Twilio credentials not configured"
            url = f"https://api.twilio.com/2010-04-01/Accounts/{s.twilio_account_sid}/Messages.json"
            r = httpx.post(
                url,
                data={"To": _e164_india(to), "From": s.twilio_from_number, "Body": body},
                auth=(s.twilio_account_sid, s.twilio_auth_token),
                timeout=8.0,
            )
            if 200 <= r.status_code < 300:
                sid = r.json().get("sid")
                return True, str(sid)[:80] if sid else "twilio-ok", None
            return False, None, f"Twilio HTTP {r.status_code}"

        return False, None, f"Unknown SMS provider '{provider}'"
    except Exception as exc:
        log.warning("SMS delivery error (%s to %s): %s", provider, masked, type(exc).__name__)
        return False, None, str(exc)[:180]


def send(to: str, body: str) -> bool:
    ok, _, err = send_with_receipt(to, body)
    if not ok and err and err.startswith("Unknown SMS provider"):
        raise NotImplementedError(err)
    return ok
