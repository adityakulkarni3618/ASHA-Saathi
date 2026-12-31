"""WhatsApp Cloud / webhook adapter alongside SMS & IVR for rural low-bandwidth access.

Supports:
- `mock` (default): logs masked number and returns mock delivery receipt.
- `meta`: Meta WhatsApp Cloud API (`WHATSAPP_PHONE_ID`, `WHATSAPP_API_TOKEN`).
- `webhook`: Generic HTTPS JSON gateway (`WHATSAPP_API_URL`, optional `WHATSAPP_API_TOKEN`).
"""
import logging
import uuid

import httpx

from ..config import get_settings

log = logging.getLogger("asha.whatsapp")


def _digits_india(phone: str) -> str:
    digits = "".join(ch for ch in phone if ch.isdigit())
    if len(digits) == 10:
        return "91" + digits
    return digits or phone


def send_message(to: str, body: str) -> tuple[bool, str | None, str | None]:
    """Send a WhatsApp message and return (ok, provider_ref, error_message)."""
    s = get_settings()
    provider = s.whatsapp_provider.lower().strip()
    masked = "***" + to[-4:] if to else "***"

    if provider == "mock":
        log.info("MOCK WHATSAPP to %s: %s", masked, body)
        return True, f"wa-mock-{uuid.uuid4().hex[:12]}", None

    try:
        if provider == "webhook":
            if not s.whatsapp_api_url:
                return False, None, "WHATSAPP_API_URL not configured"
            headers = {"Content-Type": "application/json"}
            if s.whatsapp_api_token:
                headers["Authorization"] = f"Bearer {s.whatsapp_api_token}"
            r = httpx.post(s.whatsapp_api_url, json={"to": "+" + _digits_india(to), "body": body}, headers=headers, timeout=8.0)
            if 200 <= r.status_code < 300:
                return True, f"wa-wh-{r.status_code}", None
            return False, None, f"HTTP {r.status_code}"

        if provider == "meta":
            if not (s.whatsapp_phone_id and s.whatsapp_api_token):
                return False, None, "WHATSAPP_PHONE_ID or WHATSAPP_API_TOKEN not configured"
            url = f"https://graph.facebook.com/v19.0/{s.whatsapp_phone_id}/messages"
            payload = {
                "messaging_product": "whatsapp",
                "to": _digits_india(to),
                "type": "text",
                "text": {"body": body[:1024]},
            }
            r = httpx.post(
                url,
                json=payload,
                headers={"Authorization": f"Bearer {s.whatsapp_api_token}", "Content-Type": "application/json"},
                timeout=8.0,
            )
            if 200 <= r.status_code < 300:
                data = r.json() if r.headers.get("content-type", "").startswith("application/json") else {}
                msgs = data.get("messages") or [{}]
                return True, str(msgs[0].get("id") or "wa-meta-ok")[:80], None
            return False, None, f"Meta WhatsApp HTTP {r.status_code}"

        return False, None, f"Unknown whatsapp_provider: {provider}"
    except Exception as exc:
        log.warning("WhatsApp send error (%s): %s", provider, type(exc).__name__)
        return False, None, f"{type(exc).__name__}"
