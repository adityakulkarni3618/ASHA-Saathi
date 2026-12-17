import uuid
from datetime import timedelta

from sqlalchemy import select

from app import audit, services
from app.db import utcnow
from app.models import AuditLog, ConsentRecord, Referral, SmsMessage, Visit, Woman
from tests.conftest import login


def woman_op(name="Testi", age=24, phone="9111111111", village_id=1, consent=True, readback=True, code="TEST2345"):
    return {"op": "create_woman", "client_uuid": str(uuid.uuid4()), "code": code, "display_name": name, "age": age,
            "village_id": village_id, "phone": phone,
            "consent": {"given": consent, "method": "spoken", "language": "mr", "read_back_confirmed": readback}}


def visit_op(code, **kw):
    op = {"op": "create_visit", "client_uuid": str(uuid.uuid4()), "woman_code": code, "weeks": 30,
          "bp_sys": 118, "bp_dia": 76, "hb": 11.2, "symptoms": []}
    op.update(kw)
    return op


def sync(client, headers, *ops):
    r = client.post("/api/sync", json={"ops": list(ops)}, headers=headers)
    assert r.status_code == 200, r.text
    return r.json()["results"]


# ------------------------------------------------------------------------------ auth & scoping
def test_login_and_wrong_password(client):
    assert client.post("/api/auth/login", json={"username": "asha1", "password": "nope"}).status_code == 401
    h = login(client, "asha1")
    assert client.get("/api/auth/me", headers=h).json()["role"] == "asha"


def test_login_rate_limited(client):
    for _ in range(8):
        client.post("/api/auth/login", json={"username": "asha1", "password": "bad"})
    assert client.post("/api/auth/login", json={"username": "asha1", "password": "bad"}).status_code == 429


def test_roles_are_enforced(client, asha, officer):
    assert client.get("/api/referrals", headers=asha).status_code == 403
    assert client.get("/api/bootstrap", headers=officer).status_code == 403
    assert client.get("/api/bootstrap").status_code == 401


def test_asha_only_sees_her_own_women(client, asha, asha2):
    mine = {w["code"] for w in client.get("/api/women", headers=asha).json()}
    theirs = {w["code"] for w in client.get("/api/women", headers=asha2).json()}
    assert mine and theirs and not (mine & theirs)
    other = next(iter(theirs))
    assert client.get(f"/api/women/{other}", headers=asha).status_code == 403
    r = sync(client, asha, visit_op(other))
    assert r[0]["status"] == "error" and r[0]["error"] == "forbidden"


# ---------------------------------------------------------------------------- consent first
def test_no_consent_no_record(client, asha, db):
    before = db.execute(select(Woman)).scalars().all()
    r = sync(client, asha, woman_op(consent=False), woman_op(readback=False))
    assert [x["error"] for x in r] == ["consent_required", "consent_required"]
    assert len(db.execute(select(Woman)).scalars().all()) == len(before)


def test_register_woman_stores_consent_proof_and_encrypts_phone(client, asha, db):
    r = sync(client, asha, woman_op())
    assert r[0]["status"] == "ok" and r[0]["data"]["code"] == "TEST2345"
    w = db.execute(select(Woman).where(Woman.code == "TEST2345")).scalar_one()
    assert "9111111111" not in (w.phone_enc or "")
    assert db.execute(select(ConsentRecord).where(ConsentRecord.event == "given")).scalars().all()


# ------------------------------------------------------------------- idempotent offline sync
def test_replayed_batch_creates_no_duplicates(client, asha, db):
    w = woman_op()
    v = visit_op("TEST2345", bp_sys=150, bp_dia=100)
    first = sync(client, asha, w, v)
    again = sync(client, asha, w, v)  # the phone retries after a dropped connection
    assert [x["status"] for x in first] == ["ok", "ok"]
    assert [x["status"] for x in again] == ["duplicate", "duplicate"]
    assert again[1]["data"]["risk"] == first[1]["data"]["risk"]
    assert len(db.execute(select(Visit).where(Visit.client_uuid == v["client_uuid"])).scalars().all()) == 1
    assert len(db.execute(select(Referral).where(Referral.woman_id == db.execute(select(Woman.id).where(Woman.code == "TEST2345")).scalar_one())).scalars().all()) == 1


def test_one_bad_op_does_not_block_the_rest(client, asha):
    r = sync(client, asha, woman_op(code="GRAD2345"), visit_op("NOPE2345"), visit_op("GRAD2345"))
    assert [x["status"] for x in r] == ["ok", "error", "ok"]


def test_code_collision_gets_a_new_code(client, asha):
    sync(client, asha, woman_op(code="DUPE2345"))
    r = sync(client, asha, woman_op(name="Other", code="DUPE2345"))
    assert r[0]["status"] == "ok" and r[0]["data"]["code"] != "DUPE2345" and r[0]["data"]["code_changed"]


def test_late_sync_keeps_original_visit_date(client, asha, db):
    sync(client, asha, woman_op())
    old = (utcnow() - timedelta(days=2)).isoformat() + "Z"
    r = sync(client, asha, visit_op("TEST2345", visit_date=old, captured_at=old))
    assert r[0]["data"]["visit_date"].startswith(old[:10])


# ----------------------------------------------------------------- referral & human approval
def test_high_risk_goes_to_officer_and_needs_approval(client, asha, officer, db):
    sync(client, asha, woman_op())
    r = sync(client, asha, visit_op("TEST2345", bp_sys=152, bp_dia=102, symptoms=["severe_headache"]))
    risk = r[0]["data"]["risk"]
    assert risk["level"] == "high" and risk["critical"] and risk["advice"] == "call_108"
    queue = client.get("/api/referrals", headers=officer).json()
    case = next(c for c in queue if c["woman"]["code"] == "TEST2345")
    assert case["status"] == "pending" and case["minutes_left"] <= 30
    assert case["visit"]["risk"]["reasons"], "the officer must see why"
    # nothing irreversible has happened yet: no referral reference
    assert case["external_ref"] is None
    d = client.post(f"/api/referrals/{case['id']}/decision", json={"decision": "approve", "note": ""}, headers=officer)
    assert d.status_code == 200 and d.json()["status"] == "approved" and d.json()["external_ref"].startswith("PHC-REF")
    assert client.post(f"/api/referrals/{case['id']}/decision", json={"decision": "reject", "note": "late"}, headers=officer).status_code == 409


def test_reject_requires_a_reason(client, asha, officer):
    sync(client, asha, woman_op())
    sync(client, asha, visit_op("TEST2345", bp_sys=145, bp_dia=95))
    case = next(c for c in client.get("/api/referrals", headers=officer).json() if c["woman"]["code"] == "TEST2345")
    assert client.post(f"/api/referrals/{case['id']}/decision", json={"decision": "reject", "note": ""}, headers=officer).status_code == 400


def test_unsure_input_escalates_not_guesses(client, asha, officer):
    sync(client, asha, woman_op())
    r = sync(client, asha, visit_op("TEST2345", entered_via="voice", readback_confirmed=False))
    assert r[0]["data"]["risk"]["uncertain"]
    assert any(c["woman"]["code"] == "TEST2345" for c in client.get("/api/referrals", headers=officer).json())


def test_low_risk_visit_creates_no_referral(client, asha, officer):
    sync(client, asha, woman_op())
    r = sync(client, asha, visit_op("TEST2345"))
    assert r[0]["data"]["risk"]["level"] == "low" and r[0]["data"]["referral"] is None


def test_officer_cannot_decide_another_phcs_case(client, db, asha, officer):
    from app.models import PHC, User
    from app.security import hash_password
    other = PHC(name="Other PHC")
    db.add(other)
    db.flush()
    db.add(User(username="off2", password_hash=hash_password("demo1234"), full_name="X", role="officer", phc_id=other.id))
    db.commit()
    sync(client, asha, woman_op())
    sync(client, asha, visit_op("TEST2345", bp_sys=150, bp_dia=100))
    case = next(c for c in client.get("/api/referrals", headers=officer).json() if c["woman"]["code"] == "TEST2345")
    h2 = login(client, "off2")
    assert client.get("/api/referrals", headers=h2).json() == []
    assert client.post(f"/api/referrals/{case['id']}/decision", json={"decision": "approve", "note": ""}, headers=h2).status_code == 404


# ----------------------------------------------------------------------------------- SLA
def test_silent_officer_triggers_escalation(client, asha, admin, db):
    sync(client, asha, woman_op())
    sync(client, asha, visit_op("TEST2345", bp_sys=150, bp_dia=100))
    ref = db.execute(select(Referral).order_by(Referral.id.desc())).scalars().first()
    ref.due_at = utcnow() - timedelta(minutes=1)
    db.commit()
    assert client.post("/api/sla/run", headers=admin).json()["escalated"] >= 1
    assert client.post("/api/sla/run", headers=admin).json()["escalated"] == 0, "escalate once, not every minute"
    purposes = {m.purpose for m in db.execute(select(SmsMessage)).scalars()}
    assert {"asha_escalated", "coordinator_escalated"} <= purposes
    assert db.execute(select(AuditLog).where(AuditLog.action == "referral_escalated")).scalars().first()


# ----------------------------------------------------------------------- withdraw & erase
def test_withdrawal_erases_everything_but_keeps_proof(client, asha, db):
    sync(client, asha, woman_op())
    sync(client, asha, visit_op("TEST2345", bp_sys=150, bp_dia=100))
    r = sync(client, asha, {"op": "withdraw_consent", "client_uuid": str(uuid.uuid4()), "woman_code": "TEST2345", "via": "asha"})
    assert r[0]["status"] == "ok" and r[0]["data"]["erased"]
    assert db.execute(select(Woman).where(Woman.code == "TEST2345")).first() is None
    assert db.execute(select(Visit).where(Visit.woman_id.not_in(select(Woman.id)))).first() is None
    assert db.execute(select(Referral).where(Referral.woman_id.not_in(select(Woman.id)))).first() is None
    assert client.get("/api/public/status/TEST2345").status_code == 404
    events = [c.event for c in db.execute(select(ConsentRecord)).scalars()]
    assert "withdrawn" in events
    for e in db.execute(select(AuditLog)).scalars():
        assert "TEST2345" not in str(e.details) and "TEST2345" not in e.entity_ref
    again = sync(client, asha, {"op": "withdraw_consent", "client_uuid": str(uuid.uuid4()), "woman_code": "TEST2345", "via": "asha"})
    assert again[0]["status"] == "duplicate"


# ------------------------------------------------------------------------------- audit
def test_audit_chain_detects_tampering(client, asha, officer, db):
    sync(client, asha, woman_op())
    sync(client, asha, visit_op("TEST2345", bp_sys=150, bp_dia=100))
    assert client.get("/api/audit/verify", headers=officer).json()["ok"]
    e = db.execute(select(AuditLog).where(AuditLog.action == "visit_recorded").order_by(AuditLog.id.desc())).scalars().first()
    e.details = {**e.details, "level": "low"}
    db.commit()
    res = client.get("/api/audit/verify", headers=officer).json()
    assert res["ok"] is False and res["broken_at"] == e.id


def test_audit_has_no_names_or_readings(client, asha, db):
    sync(client, asha, woman_op(name="Uniquename", phone="9222222222"))
    sync(client, asha, visit_op("TEST2345", bp_sys=151, bp_dia=101))
    blob = " ".join(str(e.details) + e.entity_ref for e in db.execute(select(AuditLog)).scalars())
    assert "Uniquename" not in blob and "9222222222" not in blob and "151" not in blob


# ------------------------------------------------------------------------------ public status
def test_public_status_reveals_only_a_status_word(client, asha, officer):
    sync(client, asha, woman_op())
    sync(client, asha, visit_op("TEST2345", bp_sys=150, bp_dia=100))
    r = client.get("/api/public/status/test-2345")
    assert r.status_code == 200 and set(r.json()) == {"status", "updated_at"} and r.json()["status"] == "Under review"
    case = next(c for c in client.get("/api/referrals", headers=officer).json() if c["woman"]["code"] == "TEST2345")
    client.post(f"/api/referrals/{case['id']}/decision", json={"decision": "approve", "note": ""}, headers=officer)
    assert client.get("/api/public/status/TEST2345").json()["status"] == "Referred"
    assert client.get("/api/public/status/ZZZZ9999").status_code == 404


# ----------------------------------------------------------------------------------- SMS
def sms(client, sender, text):
    return client.post("/api/sms/inbound", json={"from": sender, "text": text}, headers={"X-Webhook-Secret": "hook"})


def test_sms_visit_status_and_withdraw(client, asha, db):
    sync(client, asha, woman_op(phone="9333333333"))
    assert sms(client, "9000000001", "x").json()["reply"].startswith("ASHA Saathi:")
    assert client.post("/api/sms/inbound", json={"from": "1", "text": "STATUS TEST2345"}, headers={"X-Webhook-Secret": "bad"}).status_code == 401
    r = sms(client, "+91 90000 00001", "VISIT TEST2345 BP 150/100 HB 8.5 WK 34 SYM headache").json()
    assert "TEST2345" in r["reply"] and "108" in r["reply"]
    again = sms(client, "9000000001", "VISIT TEST2345 BP 150/100 HB 8.5 WK 34 SYM headache").json()
    assert again["duplicate"] is True
    assert len(db.execute(select(Visit).join(Woman).where(Woman.code == "TEST2345")).scalars().all()) == 1
    assert "Under review" in sms(client, "9999999999", "STATUS TEST2345").json()["reply"]
    assert "not registered" in sms(client, "9876543210", "VISIT TEST2345 BP 120/80").json()["reply"]
    assert "Send WITHDRAW" in sms(client, "9876543210", "WITHDRAW TEST2345").json()["reply"]
    assert "deleted" in sms(client, "9333333333", "WITHDRAW TEST2345").json()["reply"]
    assert db.execute(select(Woman).where(Woman.code == "TEST2345")).first() is None


# ------------------------------------------------------------------------ voice & integrations
def test_voice_parse_and_abdm_lookup(client, asha):
    r = client.post("/api/voice/parse", json={"transcript": "BP 130/90 Hb 9.5 weeks 28 bleeding", "lang": "en"}, headers=asha).json()
    assert r["fields"]["bp_sys"] == 130 and "vaginal_bleeding" in r["fields"]["symptoms"]
    assert client.get("/api/integrations/abdm/lookup?abha=12345678901234", headers=asha).json()["found"]
    assert client.get("/api/integrations/abdm/lookup?abha=12", headers=asha).json()["found"] is False


def test_outbox_messages_hold_no_readings(client, asha, admin):
    sync(client, asha, woman_op())
    sync(client, asha, visit_op("TEST2345", bp_sys=171, bp_dia=111, hb=5.1))
    for m in client.get("/api/outbox", headers=admin).json():
        assert "171" not in m["body"] and "5.1" not in m["body"]
        assert m["to"].startswith("XXXXXX")


def test_security_headers_and_no_store(client):
    r = client.get("/api/public/status/ABCD2345")
    assert r.headers["cache-control"] == "no-store" and r.headers["x-content-type-options"] == "nosniff"
    assert "frame-ancestors 'none'" in r.headers["content-security-policy"]
    assert client.get("/healthz").json()["ok"]
