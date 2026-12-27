"""Server-side WebAuthn (FIDO2) challenge lifecycle and cryptographic signature verification."""
import base64
import hashlib
import hmac
import json
import os
import time
import uuid
from urllib.parse import urlparse

import jwt
from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec, padding, rsa

from . import ratelimit
from .config import get_settings

_CHALLENGE_TTL_S = 300
_mem_challenges: dict[str, float] = {}


class WebAuthnError(Exception):
    def __init__(self, message: str, status: int = 400):
        super().__init__(message)
        self.message = message
        self.status = status


def b64u_encode(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def b64u_decode(s: str) -> bytes:
    pad = "=" * ((4 - len(s) % 4) % 4)
    try:
        return base64.urlsafe_b64decode(s + pad)
    except Exception as exc:
        raise WebAuthnError("Malformed base64url payload") from exc


def resolve_rp_id(host_header: str | None) -> str:
    raw = (host_header or "localhost").split(",")[0].strip()
    if raw.startswith("["):  # IPv6 literal
        host = raw.split("]")[0].lstrip("[")
    else:
        host = raw.split(":")[0]
    return host.lower() or "localhost"


def _store_nonce(jti: str) -> None:
    r = ratelimit._get_redis()
    if r is not None:
        try:
            r.set(f"webauthn:ch:{jti}", "1", ex=_CHALLENGE_TTL_S)
            return
        except Exception:
            pass
    now = time.monotonic()
    if len(_mem_challenges) > 2048:
        stale = [k for k, exp in _mem_challenges.items() if exp <= now]
        for k in stale:
            _mem_challenges.pop(k, None)
    _mem_challenges[jti] = now + _CHALLENGE_TTL_S


def _consume_nonce(jti: str) -> bool:
    r = ratelimit._get_redis()
    if r is not None:
        try:
            return bool(r.delete(f"webauthn:ch:{jti}"))
        except Exception:
            pass
    exp = _mem_challenges.pop(jti, None)
    return exp is not None and exp >= time.monotonic()


def issue_challenge(purpose: str, user_id: int | None, rp_id: str) -> tuple[str, str]:
    challenge = b64u_encode(os.urandom(32))
    jti = uuid.uuid4().hex
    _store_nonce(jti)
    now = int(time.time())
    payload = {
        "purpose": purpose,
        "ch": challenge,
        "uid": user_id,
        "rp": rp_id,
        "jti": jti,
        "exp": now + _CHALLENGE_TTL_S,
        "iat": now,
    }
    tok = jwt.encode(payload, get_settings().secret_key, algorithm="HS256")
    return challenge, tok


def consume_challenge(token: str, expected_purpose: str) -> dict:
    try:
        payload = jwt.decode(token, get_settings().secret_key, algorithms=["HS256"])
    except jwt.PyJWTError as exc:
        raise WebAuthnError("Expired or invalid biometric challenge", 401) from exc
    if payload.get("purpose") != expected_purpose:
        raise WebAuthnError("Challenge purpose mismatch", 400)
    jti = str(payload.get("jti") or "")
    if not jti or not _consume_nonce(jti):
        raise WebAuthnError("Challenge already used or expired", 401)
    return payload


def verify_client_data(client_data_b64u: str, expected_type: str, expected_challenge: str, expected_rp_id: str) -> bytes:
    raw = b64u_decode(client_data_b64u)
    try:
        data = json.loads(raw.decode("utf-8"))
    except Exception as exc:
        raise WebAuthnError("Invalid clientDataJSON") from exc
    if data.get("type") != expected_type:
        raise WebAuthnError("Invalid WebAuthn ceremony type")
    if not hmac.compare_digest(str(data.get("challenge") or ""), expected_challenge):
        raise WebAuthnError("WebAuthn challenge mismatch", 401)
    origin = str(data.get("origin") or "")
    parsed = urlparse(origin)
    origin_host = (parsed.hostname or "").lower()
    if origin_host != expected_rp_id.lower():
        raise WebAuthnError("WebAuthn origin mismatch", 401)
    return raw


def validate_spki_key(spki_b64u: str, alg: int) -> None:
    try:
        pub = serialization.load_der_public_key(b64u_decode(spki_b64u))
    except Exception as exc:
        raise WebAuthnError("Malformed SPKI public key") from exc
    if alg == -7 and not isinstance(pub, ec.EllipticCurvePublicKey):
        raise WebAuthnError("Algorithm -7 requires an ECDSA public key")
    if alg == -257 and not isinstance(pub, rsa.RSAPublicKey):
        raise WebAuthnError("Algorithm -257 requires an RSA public key")


def verify_assertion(
    spki_b64u: str,
    alg: int,
    rp_id: str,
    client_data_raw: bytes,
    auth_data_b64u: str,
    sig_b64u: str,
    prev_sign_count: int,
) -> int:
    auth_data = b64u_decode(auth_data_b64u)
    if len(auth_data) < 37:
        raise WebAuthnError("Truncated authenticatorData")

    expected_rp_hash = hashlib.sha256(rp_id.encode("utf-8")).digest()
    if not hmac.compare_digest(auth_data[:32], expected_rp_hash):
        raise WebAuthnError("WebAuthn RP ID hash mismatch", 401)

    flags = auth_data[32]
    if not (flags & 0x01):  # User Present (UP)
        raise WebAuthnError("User presence flag missing", 401)

    sign_count = int.from_bytes(auth_data[33:37], "big")
    if (prev_sign_count > 0 or sign_count > 0) and sign_count <= prev_sign_count:
        raise WebAuthnError("Credential sign counter did not advance", 401)

    signed_payload = auth_data + hashlib.sha256(client_data_raw).digest()
    signature = b64u_decode(sig_b64u)
    try:
        pub = serialization.load_der_public_key(b64u_decode(spki_b64u))
        if alg == -7 and isinstance(pub, ec.EllipticCurvePublicKey):
            pub.verify(signature, signed_payload, ec.ECDSA(hashes.SHA256()))
        elif alg == -257 and isinstance(pub, rsa.RSAPublicKey):
            pub.verify(signature, signed_payload, padding.PKCS1v15(), hashes.SHA256())
        else:
            raise WebAuthnError("Unsupported public key type")
    except InvalidSignature as exc:
        raise WebAuthnError("Invalid biometric signature", 401) from exc
    except WebAuthnError:
        raise
    except Exception as exc:
        raise WebAuthnError("Biometric signature verification failed", 401) from exc

    return sign_count


def reset_challenges():
    _mem_challenges.clear()
