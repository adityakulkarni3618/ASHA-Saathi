import base64
import json
import os
import struct
import tempfile
from datetime import timedelta

import jwt
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF
from sqlalchemy import create_engine, inspect, select

from app import services, webpush
from app.db import utcnow
from app.models import PushSubscription, Referral
from tests.test_api import sync, visit_op, woman_op


def _b64u_enc(b: bytes) -> str:
    return base64.urlsafe_b64encode(b).rstrip(b"=").decode("ascii")


def _decrypt_rfc8291(blob: bytes, ua_priv: ec.EllipticCurvePrivateKey, ua_pub_bytes: bytes, auth_secret: bytes) -> bytes:
    salt = blob[:16]
    rs, idlen = struct.unpack("!IB", blob[16:21])
    assert rs == 4096 and idlen == 65
    eph_pub_bytes = blob[21 : 21 + idlen]
    ct = blob[21 + idlen :]
    eph_pub = ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), eph_pub_bytes)
    shared = ua_priv.exchange(ec.ECDH(), eph_pub)
    ikm = HKDF(hashes.SHA256(), 32, salt=auth_secret, info=b"WebPush: info\x00" + ua_pub_bytes + eph_pub_bytes).derive(shared)
    cek = HKDF(hashes.SHA256(), 16, salt=salt, info=b"Content-Encoding: aes128gcm\x00").derive(ikm)
    nonce = HKDF(hashes.SHA256(), 12, salt=salt, info=b"Content-Encoding: nonce\x00").derive(ikm)
    plain_padded = AESGCM(cek).decrypt(nonce, ct, None)
    assert plain_padded.endswith(b"\x02")
    return plain_padded[:-1]


def test_rfc8291_encryption_and_vapid_headers():
    ua_priv = ec.generate_private_key(ec.SECP256R1())
    ua_pub = ua_priv.public_key().public_bytes(serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint)
    auth_secret = os.urandom(16)
    msg = json.dumps({"title": "ASHA Saathi", "body": "New referral waiting", "url": "/#/queue"}).encode("utf-8")

    blob = webpush.encrypt_rfc8291(msg, _b64u_enc(ua_pub), _b64u_enc(auth_secret))
    assert _decrypt_rfc8291(blob, ua_priv, ua_pub, auth_secret) == msg

    hdrs = webpush.build_vapid_headers("https://fcm.googleapis.com/fcm/send/abc123")
    assert hdrs["Content-Encoding"] == "aes128gcm"
    assert hdrs["Authorization"].startswith("vapid t=")
    tok = hdrs["Authorization"].split("vapid t=")[1].split(",")[0]
    pub_bytes = webpush._b64u_dec(webpush.public_vapid_key())
    pub_key = ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), pub_bytes)
    claims = jwt.decode(tok, pub_key, algorithms=["ES256"], audience="https://fcm.googleapis.com")
    assert claims["aud"] == "https://fcm.googleapis.com"


def test_push_subscription_lifecycle_dispatch_and_410_cleanup(client, asha, officer, db, monkeypatch):
    # Public VAPID key requires auth and returns a URL-safe P-256 point (65 bytes -> 87 b64u chars)
    assert client.get("/api/push/public-key").status_code == 401
    pk = client.get("/api/push/public-key", headers=officer)
    assert pk.status_code == 200 and len(webpush._b64u_dec(pk.json()["public_key"])) == 65

    ua_priv = ec.generate_private_key(ec.SECP256R1())
    ua_pub = ua_priv.public_key().public_bytes(serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint)
    auth_secret = os.urandom(16)
    sub_payload = {
        "endpoint": "https://push.example.test/sub/officer-1",
        "keys": {"p256dh": _b64u_enc(ua_pub), "auth": _b64u_enc(auth_secret)},
    }
    res = client.post("/api/push/subscribe", json=sub_payload, headers=officer)
    assert res.status_code == 201 and res.json()["ok"] is True
    assert len(client.get("/api/push/subscriptions", headers=officer).json()) == 1

    # Also subscribe ASHA for referral approval alerts
    res_a = client.post(
        "/api/push/subscribe",
        json={"endpoint": "https://push.example.test/sub/asha-1", "keys": sub_payload["keys"]},
        headers=asha,
    )
    assert res_a.status_code == 201

    sent_log: list[tuple[str, dict]] = []

    def fake_send_one(endpoint, p256dh, auth, body, client=None):
        sent_log.append((endpoint, body))
        if endpoint.endswith("dead"):
            return False, 410
        return True, 201

    monkeypatch.setattr(webpush, "send_one", fake_send_one)

    # Register & record a critical visit -> verify zero-PII push scheduled to officer
    reg = sync(client, asha, woman_op(name="SecretPushWoman", code="PUSH2345"))
    code = reg[0]["data"]["code"]

    captured: list[tuple] = []
    orig_schedule = webpush.schedule_push
    monkeypatch.setattr(webpush, "schedule_push", lambda u, p, r, b: captured.append((u, p, r, b)))
    sync(client, asha, visit_op(code, bp_sys=170, bp_dia=115, symptoms=["severe_headache"]))
    assert any(r == ("officer", "admin") and "CRITICAL" in b["title"] for _, _, r, b in captured)
    assert all("SecretPushWoman" not in json.dumps(b) for _, _, _, b in captured)

    # Deliver captured push synchronously + test 410 Gone automatic pruning
    stale = PushSubscription(
        user_id=1,
        phc_id=1,
        role="officer",
        endpoint="https://push.example.test/sub/dead",
        endpoint_hash=webpush.endpoint_digest("https://push.example.test/sub/dead"),
        p256dh=sub_payload["keys"]["p256dh"],
        auth=sub_payload["keys"]["auth"],
    )
    db.add(stale)
    db.commit()

    delivered = webpush._deliver_for_targets(None, 1, ("officer", "admin"), captured[0][3])
    assert delivered == 1
    assert any(ep.endswith("officer-1") for ep, _ in sent_log)
    assert db.execute(select(PushSubscription).where(PushSubscription.endpoint.like("%/dead"))).scalar_one_or_none() is None

    # Escalation overdue pushes to officer & decision pushes to ASHA
    captured.clear()
    ref = db.execute(select(Referral).order_by(Referral.id.desc()).limit(1)).scalar_one()
    ref.due_at = utcnow() - timedelta(minutes=5)
    db.commit()
    assert services.escalate_overdue(db) >= 1
    db.commit()
    assert any(r == ("officer", "admin") and "Overdue" in b["title"] for _, _, r, b in captured)

    captured.clear()
    dec = client.post(f"/api/referrals/{ref.id}/decision", json={"decision": "approve", "note": "Come now"}, headers=officer)
    assert dec.status_code == 200
    assert any(u is not None and "Approved" in b["title"] for u, _, _, b in captured)

    # Unsubscribe removes endpoint cleanly
    monkeypatch.setattr(webpush, "schedule_push", orig_schedule)
    unsub = client.post("/api/push/unsubscribe", json={"endpoint": sub_payload["endpoint"]}, headers=officer)
    assert unsub.status_code == 200 and client.get("/api/push/subscriptions", headers=officer).json() == []


def test_alembic_0010_push_migration():
    from alembic import command
    from alembic.config import Config

    with tempfile.TemporaryDirectory() as tmp:
        mig_db = os.path.join(tmp, "mig0010.db")
        cfg = Config(os.path.join(os.path.dirname(os.path.dirname(__file__)), "alembic.ini"))
        cfg.set_main_option("sqlalchemy.url", f"sqlite:///{mig_db}")
        command.upgrade(cfg, "head")
        eng = create_engine(f"sqlite:///{mig_db}")
        assert "push_subscriptions" in inspect(eng).get_table_names()
        eng.dispose()
