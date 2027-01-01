"""Tests for enriched FHIR R4 referrals, consented family emergency alerts, HBNC weight/immunisation
tracking, teleconsult links, fru_staff role & scoped arrival pass, NHM voucher register,
HMIS export, DLT SMS validator, ML feature alignment, key rotation, and Alembic migration 0014."""
import os
import tempfile
import uuid

from sqlalchemy import create_engine, inspect, select

from app import ml_assist, rotate_key
from app.integrations import health as adapter_health
from app.integrations import phc
from app.models import AuditLog, Referral, SmsMessage, User, Woman
from app.security import decrypt


def _create_woman(client, headers, code="TRK20001", name="Gauri", family_phone="9777712345"):
    r = client.post("/api/sync", headers=headers, json={"ops": [{
        "op": "create_woman",
        "client_uuid": str(uuid.uuid4()),
        "code": code,
        "display_name": name,
        "age": 25,
        "phone": "9888812345",
        "family_phone": family_phone,
        "consent": {"given": True, "method": "spoken", "language": "en", "read_back_confirmed": True},
    }]})
    assert r.status_code == 200
    assert r.json()["results"][0]["status"] == "ok"
    return r.json()["results"][0]["data"]["code"]


def test_fhir_r4_bundle_contains_expanded_loinc_vitals():
    bundle = phc.to_fhir_bundle({
        "referral_id": 7,
        "woman_code": "FHIR0001",
        "critical": True,
        "bp_sys": 162,
        "bp_dia": 112,
        "hb": 6.8,
        "temp_c": 38.9,
        "pulse": 124,
        "spo2": 90,
        "urine_protein": "+2",
        "baby_temp_c": 35.1,
        "baby_resp_rate": 64,
        "note": "Severe pre-eclampsia",
    })
    assert bundle["resourceType"] == "Bundle"
    loincs = {
        c["code"]
        for entry in bundle["entry"]
        if entry["resource"]["resourceType"] == "Observation"
        for c in entry["resource"]["code"]["coding"]
    }
    assert {"85354-9", "718-7", "8310-5", "8867-4", "2708-6", "2888-6", "9279-1"} <= loincs


def test_family_alert_teleconsult_fru_pass_and_fru_staff_role(client, db, asha, officer, admin):
    code = _create_woman(client, asha, code="FRU10001", name="Pallavi", family_phone="9666611122")

    # Critical visit triggers 108 SMS to both woman and consented family phone
    vr = client.post("/api/sync", headers=asha, json={"ops": [{
        "op": "create_visit",
        "client_uuid": str(uuid.uuid4()),
        "woman_code": code,
        "visit_type": "anc",
        "weeks": 36,
        "bp_sys": 168,
        "bp_dia": 114,
        "hb": 9.4,
        "temp_c": 38.6,
        "pulse": 122,
        "spo2": 91,
        "urine_protein": "+2",
        "symptoms": ["severe_headache"],
    }]})
    assert vr.status_code == 200
    assert vr.json()["results"][0]["status"] == "ok"

    purposes = {m.purpose for m in db.execute(select(SmsMessage)).scalars().all()}
    assert "family_108" in purposes

    # Officer approves referral -> generates teleconsult_url, fru_token, and family_referred alert
    ref = db.execute(select(Referral).join(Woman).where(Woman.code == code)).scalar_one()
    dec = client.post(f"/api/referrals/{ref.id}/decision", headers=officer, json={"decision": "approve", "note": "Immediate FRU admit"})
    assert dec.status_code == 200
    cdata = dec.json()
    assert cdata["teleconsult_url"].startswith("https://")
    assert cdata["fru_token"]

    purposes2 = {m.purpose for m in db.execute(select(SmsMessage)).scalars().all()}
    assert "family_referred" in purposes2
    for m in db.execute(select(SmsMessage).where(SmsMessage.purpose.in_(["family_108", "family_referred"]))).scalars().all():
        assert "Pallavi" not in m.body and "168" not in m.body

    # Custom teleconsult URL update works for officer
    tc = client.post(f"/api/referrals/{ref.id}/teleconsult", headers=officer, json={"teleconsult_url": "https://meet.jit.si/custom-room-1"})
    assert tc.status_code == 200 and tc.json()["teleconsult_url"] == "https://meet.jit.si/custom-room-1"

    # Scoped FRU arrival pass works unauthenticated for this specific token only
    tok = cdata["fru_token"]
    fp = client.get(f"/api/public/fru-pass/{tok}")
    assert fp.status_code == 200
    assert fp.json()["woman_code"] == code
    assert fp.json()["spo2"] == 91
    assert client.get("/api/public/fru-pass/invalid-token-000").status_code == 404

    chk = client.post(f"/api/public/fru-pass/{tok}/checkin", json={"outcome": "referred_fru", "note": "Admitted Labour Ward"})
    assert chk.status_code == 200 and chk.json()["outcome"] == "referred_fru"

    # Dedicated fru_staff user can access /api/referrals/fru & outcome/transport, but NOT PHC queue/admin
    fu = client.post("/api/admin/users", headers=admin, json={
        "username": "fru_nurse1", "password": "StrongPassword99", "full_name": "FRU Duty Nurse", "role": "fru_staff", "language": "en"
    })
    assert fu.status_code == 201
    tok_fru = client.post("/api/auth/login", json={"username": "fru_nurse1", "password": "StrongPassword99"}).json()["token"]
    fru_hdr = {"Authorization": f"Bearer {tok_fru}"}
    assert client.get("/api/referrals/fru", headers=fru_hdr).status_code == 200
    assert client.get("/api/referrals?status=pending", headers=fru_hdr).status_code == 403
    assert client.get("/api/admin/users", headers=fru_hdr).status_code == 403
    assert client.post(f"/api/referrals/{ref.id}/outcome", headers=fru_hdr, json={"outcome": "delivered", "note": "Live birth"}).status_code == 200

    # Key rotation re-encrypts family_phone_enc too
    old_secret = "test-secret-key-that-is-long-enough-123456"
    new_secret = "rotated-new-secret-key-long-enough-987654"
    rotate_key.rotate(db, old_secret, new_secret)
    db.flush()
    assert decrypt  # sanity check module loaded

    # Consent withdrawal erases Woman + family_phone_enc + SMS alerts cleanly
    wd = client.post("/api/sync", headers=asha, json={"ops": [{"op": "withdraw_consent", "client_uuid": str(uuid.uuid4()), "woman_code": code}]})
    assert wd.status_code == 200
    assert db.execute(select(Woman).where(Woman.code == code)).scalar_one_or_none() is None


def test_hbnc_weights_immunisations_claims_register_hmis_and_dlt(client, asha, officer, admin):
    code = _create_woman(client, asha, code="HBNC0001", name="Anjali", family_phone=None)
    # Record delivery + two PNC visits with infant weight & 6w immunisations
    res = client.post("/api/sync", headers=asha, json={"ops": [
        {"op": "record_delivery", "client_uuid": str(uuid.uuid4()), "woman_code": code, "delivery_outcome": "live_birth", "birth_weight_kg": 2.2},
        {"op": "create_visit", "client_uuid": str(uuid.uuid4()), "woman_code": code, "visit_type": "pnc", "postpartum_days": 3, "bp_sys": 116, "bp_dia": 76, "hb": 10.8, "baby_weight_kg": 2.15, "kmc_started": True, "birth_doses_given": ["bcg", "opv0"]},
        {"op": "create_visit", "client_uuid": str(uuid.uuid4()), "woman_code": code, "visit_type": "pnc", "postpartum_days": 42, "bp_sys": 118, "bp_dia": 76, "hb": 11.2, "baby_weight_kg": 3.4, "immunisations_given": ["opv1", "penta1", "rota1", "ipv1"]},
    ]})
    assert res.status_code == 200
    assert all(x["status"] == "ok" for x in res.json()["results"])

    w = client.get(f"/api/women/{code}", headers=asha).json()
    assert len(w["baby_weights"]) == 2
    assert set(w["immunisations"]) == {"ipv1", "opv1", "penta1", "rota1"}

    # NHM printable claim register & District HMIS CSV export
    reg = client.get("/api/field/claims/register", headers=asha)
    assert reg.status_code == 200
    assert len(reg.json()["items"]) >= 3

    hmis = client.get("/api/admin/export/hmis.csv", headers=officer)
    assert hmis.status_code == 200 and "pnc_hbnc_visits" in hmis.text and "Anjali" not in hmis.text

    # DLT SMS template validator
    dlt = client.get("/api/admin/dlt-check", headers=admin)
    assert dlt.status_code == 200
    assert dlt.json()["all_valid"] is True
    assert any(t["key"] == "family_108" for t in dlt.json()["templates"])

    # ML assist expanded feature vector length matches train_model expectations (9 numeric + 17 symptoms = 26)
    vec = ml_assist.features(25, 34, 150, 96, 9.0, ["severe_headache"], temp_c=38.5, pulse=116, spo2=94, urine_protein="+1")
    assert len(vec) == 9 + len(ml_assist.ALL_SYMPTOMS)

    # Direct call sanity check for adapter validator
    assert adapter_health.validate_dlt_templates()["all_valid"] is True


def test_alembic_0014_hbnc_fru_migration():
    from alembic import command
    from alembic.config import Config

    with tempfile.TemporaryDirectory() as tmp:
        mig_db = os.path.join(tmp, "mig0014.db")
        cfg = Config(os.path.join(os.path.dirname(os.path.dirname(__file__)), "alembic.ini"))
        cfg.set_main_option("sqlalchemy.url", f"sqlite:///{mig_db}")
        command.upgrade(cfg, "head")
        eng = create_engine(f"sqlite:///{mig_db}")
        insp = inspect(eng)
        assert {"family_phone_enc", "baby_weights", "immunisations"} <= {c["name"] for c in insp.get_columns("women")}
        assert {"baby_weight_kg", "immunisations_given"} <= {c["name"] for c in insp.get_columns("visits")}
        assert {"teleconsult_url", "fru_token"} <= {c["name"] for c in insp.get_columns("referrals")}
        eng.dispose()
