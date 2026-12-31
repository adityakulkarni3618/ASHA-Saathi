"""Secret-free adapter configuration diagnostics and non-destructive health probes."""
import importlib.util
import os
from urllib.parse import urlparse

import httpx

from ..config import DEFAULT_SMS_SECRET, get_settings


def _valid_http_url(url: str) -> bool:
    u = (url or "").strip()
    if not u:
        return False
    p = urlparse(u)
    return p.scheme in ("http", "https") and bool(p.netloc)


def diagnose_adapters() -> dict:
    """Inspect active adapter configuration and missing credentials without leaking secrets."""
    s = get_settings()

    sms_p = s.sms_provider.lower().strip()
    sms_missing: list[str] = []
    if sms_p == "msg91":
        if not s.msg91_auth_key:
            sms_missing.append("MSG91_AUTH_KEY")
        if not s.msg91_template_id:
            sms_missing.append("MSG91_TEMPLATE_ID")
    elif sms_p == "twilio":
        if not s.twilio_account_sid:
            sms_missing.append("TWILIO_ACCOUNT_SID")
        if not s.twilio_auth_token:
            sms_missing.append("TWILIO_AUTH_TOKEN")
        if not s.twilio_from_number:
            sms_missing.append("TWILIO_FROM_NUMBER")
    elif sms_p == "webhook":
        if not _valid_http_url(s.sms_gateway_url):
            sms_missing.append("SMS_GATEWAY_URL")
    elif sms_p != "mock":
        sms_missing.append(f"unknown_provider:{sms_p}")

    phc_p = s.phc_provider.lower().strip()
    phc_missing: list[str] = []
    if phc_p == "fhir_webhook":
        if not _valid_http_url(s.phc_fhir_url):
            phc_missing.append("PHC_FHIR_URL")
    elif phc_p != "mock":
        phc_missing.append(f"unknown_provider:{phc_p}")

    abdm_p = s.abdm_provider.lower().strip()
    abdm_missing: list[str] = []
    if abdm_p == "sandbox":
        if not s.abdm_client_id:
            abdm_missing.append("ABDM_CLIENT_ID")
        if not s.abdm_client_secret:
            abdm_missing.append("ABDM_CLIENT_SECRET")
    elif abdm_p != "mock":
        abdm_missing.append(f"unknown_provider:{abdm_p}")

    wa_p = s.whatsapp_provider.lower().strip()
    wa_missing: list[str] = []
    if wa_p == "meta":
        if not s.whatsapp_phone_id:
            wa_missing.append("WHATSAPP_PHONE_ID")
        if not s.whatsapp_api_token:
            wa_missing.append("WHATSAPP_API_TOKEN")
    elif wa_p == "webhook":
        if not _valid_http_url(s.whatsapp_api_url):
            wa_missing.append("WHATSAPP_API_URL")
    elif wa_p != "mock":
        wa_missing.append(f"unknown_provider:{wa_p}")

    whisper_installed = importlib.util.find_spec("faster_whisper") is not None

    return {
        "environment": s.environment,
        "sms": {
            "provider": sms_p,
            "configured": len(sms_missing) == 0,
            "missing": sms_missing,
            "webhook_secret_custom": s.sms_webhook_secret not in (DEFAULT_SMS_SECRET, "change-me", ""),
        },
        "phc": {
            "provider": phc_p,
            "configured": len(phc_missing) == 0,
            "missing": phc_missing,
        },
        "abdm": {
            "provider": abdm_p,
            "configured": len(abdm_missing) == 0,
            "missing": abdm_missing,
        },
        "whatsapp": {
            "provider": wa_p,
            "configured": len(wa_missing) == 0,
            "missing": wa_missing,
        },
        "whisper": {
            "installed": whisper_installed,
            "model": os.getenv("WHISPER_MODEL", "small"),
        },
    }


def probe_adapters(live: bool = True) -> dict:
    """Run readiness checks and optional non-destructive endpoint probes."""
    report = diagnose_adapters()
    if not live:
        return report

    s = get_settings()
    if report["abdm"]["provider"] == "sandbox" and report["abdm"]["configured"]:
        try:
            r = httpx.post(
                f"{s.abdm_gateway_url.rstrip('/')}/v0.5/sessions",
                json={"clientId": s.abdm_client_id, "clientSecret": s.abdm_client_secret},
                timeout=4.0,
            )
            report["abdm"]["reachable"] = 200 <= r.status_code < 300
            report["abdm"]["status_code"] = r.status_code
        except Exception as exc:
            report["abdm"]["reachable"] = False
            report["abdm"]["error"] = type(exc).__name__

    if report["phc"]["provider"] == "fhir_webhook" and report["phc"]["configured"]:
        try:
            r = httpx.options(s.phc_fhir_url, timeout=4.0)
            report["phc"]["reachable"] = r.status_code < 500
            report["phc"]["status_code"] = r.status_code
        except Exception as exc:
            report["phc"]["reachable"] = False
            report["phc"]["error"] = type(exc).__name__

    if report["sms"]["provider"] == "webhook" and report["sms"]["configured"]:
        try:
            r = httpx.options(s.sms_gateway_url, timeout=4.0)
            report["sms"]["reachable"] = r.status_code < 500
            report["sms"]["status_code"] = r.status_code
        except Exception as exc:
            report["sms"]["reachable"] = False
            report["sms"]["error"] = type(exc).__name__

    return report
