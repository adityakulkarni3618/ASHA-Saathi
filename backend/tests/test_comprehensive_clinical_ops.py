"""Comprehensive integration tests for clinical vitals, birth plans, missed visits, FRU/transport,
WhatsApp webhook, cohort reassignment, NHM claims, sync diagnostics, and Alembic migration 0013."""
import uuid
from datetime import datetime, timedelta, timezone

from sqlalchemy import select

from app import nlu, risk
from app.models import AuditLog, Referral, User, Woman


def _register_woman(client, asha_headers, code="COPS0001", name="Tarabai"):
    r = client.post("/api/sync", headers=asha_headers, json={"ops": [{
        "op": "create_woman",
        "client_uuid": str(uuid.uuid4()),
        "code": code,
        "display_name": name,
        "age": 24,
        "phone": "9888811111",
        "consent": {"given": True, "method": "spoken", "language": "mr", "read_back_confirmed": True},
    }]})
    assert r.status_code == 200
    assert r.json()["results"][0]["status"] == "ok"
    return r.json()["results"][0]["data"]["code"]


def test_expanded_vitals_and_newborn_risk_rules():
    # Pre-eclampsia proteinuria + borderline/high BP escalates to critical
    a1 = risk.assess(25, 34, 144, 92, 11.2, [], urine_protein="+2")
    assert a1.level == "high" and a1.critical is True
    assert any(r["code"] == "preeclampsia_proteinuria" for r in a1.reasons)

    # Low oxygen SpO2 < 92 triggers critical 108 advice
    a2 = risk.assess(24, 30, 116, 76, 11.5, [], spo2=89, pulse=126)
    assert a2.level == "high" and a2.critical is True and a2.advice == "call_108"
    assert any(r["code"] == "spo2_critical" for r in a2.reasons)
    assert any(r["code"] == "pulse_critical" for r in a2.reasons)

    # PNC Newborn fast breathing & hypothermia/jaundice
    a3 = risk.assess(24, None, 118, 76, 11.2, [], visit_type="pnc", postpartum_days=4, baby_temp_c=35.0, baby_resp_rate=64, jaundice_seen=True)
    assert a3.level == "high" and a3.critical is True
    codes = {r["code"] for r in a3.reasons}
    assert {"baby_temp_danger", "baby_fast_breathing", "baby_jaundice"} <= codes


def test_nlu_extracts_temp_pulse_spo2():
    res_en = nlu.parse("BP 142/92 temp 101.3 pulse 118 spo2 93 Hb 9.2", "en")
    assert res_en["fields"]["bp_sys"] == 142
    assert res_en["fields"]["temp_c"] == 38.5
    assert res_en["fields"]["pulse"] == 118
    assert res_en["fields"]["spo2"] == 93

    res_mr = nlu.parse("रक्तदाब 130/85 तापमान 38.6 नाडी 114 ऑक्सिजन 96", "mr")
    assert res_mr["fields"]["temp_c"] == 38.6
    assert res_mr["fields"]["pulse"] == 114
    assert res_mr["fields"]["spo2"] == 96


def test_birth_plan_missed_visit_attachment_and_erasure(client, db, asha, officer):
    code = _register_woman(client, asha, code="PLAN0001", name="Radha")

    # Sync visit with compressed image attachment & expanded vitals
    fake_img = "data:image/jpeg;base64,/9j/4AAQSkZJRgABAQAAAQABAAD/"
    edd = (datetime.now(timezone.utc) + timedelta(days=45)).isoformat()
    due = (datetime.now(timezone.utc) + timedelta(days=5)).isoformat()
    res = client.post("/api/sync", headers=asha, json={"ops": [
        {
            "op": "update_birth_plan",
            "client_uuid": str(uuid.uuid4()),
            "woman_code": code,
            "edd_date": edd,
            "birth_plan": {"facility": "District FRU", "transport_ready": True, "blood_donor": False, "mcp_card_ready": True},
        },
        {
            "op": "log_missed_visit",
            "client_uuid": str(uuid.uuid4()),
            "woman_code": code,
            "missed_reason": "maika",
            "next_visit_due": due,
        },
        {
            "op": "create_visit",
            "client_uuid": str(uuid.uuid4()),
            "woman_code": code,
            "weeks": 34,
            "bp_sys": 150,
            "bp_dia": 98,
            "hb": 9.8,
            "temp_c": 38.6,
            "pulse": 114,
            "spo2": 93,
            "urine_protein": "+1",
            "attachment_b64": fake_img,
            "symptoms": [],
        },
    ]})
    assert res.status_code == 200
    assert all(x["status"] == "ok" for x in res.json()["results"])

    w_res = client.get(f"/api/women/{code}", headers=asha)
    assert w_res.status_code == 200
    w_data = w_res.json()
    assert w_data["birth_plan"]["facility"] == "District FRU"
    assert w_data["birth_plan"]["transport_ready"] is True
    assert w_data["missed_reason"] is None  # cleared automatically once new visit recorded
    assert w_data["visits"][0]["attachment_b64"] == fake_img
    assert w_data["visits"][0]["temp_c"] == 38.6
    assert w_data["visits"][0]["urine_protein"] == "+1"

    # Officer approves -> transport tracking & FRU desk visibility
    q_cases = client.get("/api/referrals?status=pending", headers=officer).json()
    case = next(c for c in q_cases if c["woman"]["code"] == code)
    assert case["visit"]["attachment_b64"] == fake_img
    ref_id = case["id"]

    dec = client.post(f"/api/referrals/{ref_id}/decision", headers=officer, json={"decision": "approve", "note": "Admit to FRU"})
    assert dec.status_code == 200

    tr = client.post(f"/api/referrals/{ref_id}/transport", headers=asha, json={"transport_status": "en_route", "ambulance_ref": "108-MH12"})
    assert tr.status_code == 200
    assert tr.json()["transport_status"] == "en_route"
    assert tr.json()["ambulance_ref"] == "108-MH12"

    fru = client.get("/api/referrals/fru", headers=officer).json()
    assert any(c["id"] == ref_id and c["transport_status"] == "en_route" for c in fru)

    # Check-in arrived updates both transport and referral outcome
    arr = client.post(f"/api/referrals/{ref_id}/transport", headers=officer, json={"transport_status": "arrived", "ambulance_ref": "108-MH12"})
    assert arr.status_code == 200
    assert arr.json()["outcome"] == "arrived"

    # Withdrawal erases woman + visit + compressed photo attachment cleanly
    wd = client.post("/api/sync", headers=asha, json={"ops": [{"op": "withdraw_consent", "client_uuid": str(uuid.uuid4()), "woman_code": code}]})
    assert wd.status_code == 200
    assert db.execute(select(Woman).where(Woman.code == code)).scalar_one_or_none() is None


def test_whatsapp_inbound_and_adapter_probe(client, admin, asha):
    code = _register_woman(client, asha, code="WA000001", name="Savita")

    bad = client.post("/api/whatsapp/inbound", headers={"X-Webhook-Secret": "wrong"}, json={"from": "9000000001", "text": "HELP"})
    assert bad.status_code == 401

    hlp = client.post("/api/whatsapp/inbound", headers={"X-Webhook-Secret": "hook"}, json={"from": "9000000001", "text": "HELP"})
    assert hlp.status_code == 200 and "VISIT <CODE>" in hlp.json()["reply"]

    vis = client.post("/api/whatsapp/inbound", headers={"X-Webhook-Secret": "hook"}, json={"from": "9000000001", "text": f"VISIT {code} BP 156/104 HB 8.2 WK 35 SYM headache"})
    assert vis.status_code == 200 and vis.json()["channel"] == "whatsapp"

    st = client.post("/api/whatsapp/inbound", headers={"X-Webhook-Secret": "hook"}, json={"from": "9888811111", "text": f"STATUS {code}"})
    assert st.status_code == 200 and "Under review" in st.json()["reply"]

    sys_info = client.get("/api/admin/system", headers=admin).json()
    assert "whatsapp" in sys_info["adapters"]
    probe = client.post("/api/admin/adapters/probe?live=false", headers=admin).json()
    assert probe["whatsapp"]["configured"] is True


def test_reassignment_claims_and_sync_diagnostics(client, db, asha, asha2, officer, admin):
    code = _register_woman(client, asha, code="REAS0001", name="Kalyani")
    u1 = db.execute(select(User).where(User.username == "asha1")).scalar_one()
    u2 = db.execute(select(User).where(User.username == "asha2")).scalar_one()

    res = client.post("/api/admin/reassign", headers=officer, json={"from_asha_id": u1.id, "to_asha_id": u2.id, "woman_codes": [code]})
    assert res.status_code == 200
    assert res.json()["reassigned"] == 1

    # Now owned by asha2, forbidden for asha1
    assert client.get(f"/api/women/{code}", headers=asha).status_code == 403
    assert client.get(f"/api/women/{code}", headers=asha2).status_code == 200

    # Sync diagnostics & NHM monthly claims endpoints
    diag = client.get("/api/admin/sync-diagnostics", headers=admin)
    assert diag.status_code == 200
    assert len(diag.json()["recent_batches"]) >= 1

    claims_asha = client.get("/api/field/claims", headers=asha2)
    assert claims_asha.status_code == 200
    assert claims_asha.json()["registered_women"] >= 1

    claims_off = client.get("/api/stats/nhm-claims", headers=officer)
    assert claims_off.status_code == 200
    assert "estimated_incentive_inr" in claims_off.json()

    # Audit log contains women_reassigned without exposing patient name
    entries = db.execute(select(AuditLog).where(AuditLog.action == "women_reassigned")).scalars().all()
    assert len(entries) == 1
    assert entries[0].details["count"] == 1


def test_alembic_0013_comprehensive_migration():
    import os
    import tempfile
    from alembic import command
    from alembic.config import Config
    from sqlalchemy import create_engine, inspect

    with tempfile.TemporaryDirectory() as tmp:
        mig_db = os.path.join(tmp, "mig0013.db")
        cfg = Config(os.path.join(os.path.dirname(os.path.dirname(__file__)), "alembic.ini"))
        cfg.set_main_option("sqlalchemy.url", f"sqlite:///{mig_db}")
        command.upgrade(cfg, "head")
        eng = create_engine(f"sqlite:///{mig_db}")
        insp = inspect(eng)
        assert {"edd_date", "missed_reason", "missed_at", "birth_plan"} <= {c["name"] for c in insp.get_columns("women")}
        assert {"temp_c", "pulse", "spo2", "urine_protein", "baby_temp_c", "baby_resp_rate", "kmc_started", "jaundice_seen", "attachment_b64"} <= {c["name"] for c in insp.get_columns("visits")}
        assert {"transport_status", "transport_updated_at", "ambulance_ref"} <= {c["name"] for c in insp.get_columns("referrals")}
        assert "sync_logs" in insp.get_table_names()
        eng.dispose()
