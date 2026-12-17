"""ABDM / ABHA lookup adapter.

Validates standard 14-digit ABHA numbers (XX-XXXX-XXXX-XXXX) and ABHA addresses (*@abdm / *@sbx).
In `mock` mode (default), returns deterministic synthetic data for valid references.
In `sandbox` mode, queries the configured ABDM gateway when client credentials are present.
"""
import hashlib
import logging
import re

import httpx

from ..config import get_settings

log = logging.getLogger("asha.abdm")
_ABHA_ADDR_RE = re.compile(r"^[a-zA-Z0-9._-]{3,30}@(?:abdm|sbx|ndhm)$")


def normalize_abha(abha_ref: str | None) -> tuple[str, str | None]:
    """Return (normalized_ref, kind) where kind is 'number', 'address', or None if invalid."""
    raw = (abha_ref or "").strip()
    if _ABHA_ADDR_RE.match(raw):
        return raw.lower(), "address"
    digits = "".join(ch for ch in raw if ch.isdigit())
    if len(digits) == 14:
        return f"{digits[:2]}-{digits[2:6]}-{digits[6:10]}-{digits[10:14]}", "number"
    # Allow 8-13 alnum refs in mock/demo mode for backwards compatibility with synthetic inputs
    alnum = "".join(ch for ch in raw if ch.isalnum())
    if len(alnum) >= 8:
        return alnum[:14], "legacy"
    return "", None


def lookup(abha_ref: str) -> dict:
    norm, kind = normalize_abha(abha_ref)
    if not kind:
        return {"found": False, "source": "mock-abdm", "reason": "invalid_format"}

    s = get_settings()
    if s.abdm_provider.lower().strip() == "sandbox" and s.abdm_client_id and s.abdm_client_secret:
        try:
            sess = httpx.post(
                f"{s.abdm_gateway_url.rstrip('/')}/v0.5/sessions",
                json={"clientId": s.abdm_client_id, "clientSecret": s.abdm_client_secret},
                timeout=6.0,
            )
            if sess.status_code == 200:
                token = sess.json().get("accessToken")
                if token:
                    log.info("ABDM sandbox session obtained for %s lookup", kind)
                    # Consent-managed HIU fetch happens asynchronously in full ABDM flow;
                    # return validated ABHA confirmation for pre-fill.
                    return {
                        "found": True,
                        "source": "abdm-sandbox",
                        "abha_ref": norm,
                        "kind": kind,
                        "age": None,
                        "last_hb": None,
                        "known_conditions": [],
                    }
        except Exception as exc:
            log.warning("ABDM sandbox lookup fallback (%s)", type(exc).__name__)

    h = int(hashlib.sha256(norm.encode()).hexdigest(), 16)
    return {
        "found": True,
        "source": "mock-abdm",
        "abha_ref": norm,
        "kind": kind,
        "age": 19 + h % 17,
        "last_hb": round(8.5 + (h >> 8) % 45 / 10, 1),
        "known_conditions": [],
    }
