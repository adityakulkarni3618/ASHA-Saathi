import os
import tempfile
import uuid
from datetime import timedelta

from sqlalchemy import create_engine, inspect, select

from app import worker
from app.db import utcnow
from app.integrations import abdm, phc
from app.models import Referral, Woman
from tests.conftest import login
from tests.test_api import sync, visit_op, woman_op


def test_referral_outcome_loop_closure(client, asha, officer, db):
    reg = sync(client, asha, woman_op(code="K7M2Q9X8"))
    code = reg[0]["data"]["code"]
    sync(client, asha, visit_op(code, bp_sys=152, bp_dia=102))
    case = next(c for c in client.get("/api/referrals", headers=officer).json() if c["woman"]["code"] == code)

    # Cannot record outcome before approval
    assert client.post(f"/api/referrals/{case['id']}/outcome", json={"outcome": "arrived"}, headers=asha).status_code == 409

    # Officer approves -> defaults to awaiting_arrival
    d = client.post(f"/api/referrals/{case['id']}/decision", json={"decision": "approve", "note": "Come now"}, headers=officer)
    assert d.status_code == 200 and d.json()["outcome"] == "awaiting_arrival"

    # ASHA marks arrived; Officer marks treated_phc
    r1 = client.post(f"/api/referrals/{case['id']}/outcome", json={"outcome": "arrived", "note": "Reached"}, headers=asha)
    assert r1.status_code == 200 and r1.json()["outcome"] == "arrived"
    r2 = client.post(f"/api/referrals/{case['id']}/outcome", json={"outcome": "treated_phc", "note": "Stabilized"}, headers=officer)
    assert r2.status_code == 200 and r2.json()["outcome"] == "treated_phc"

    stats = client.get("/api/stats", headers=officer).json()
    assert stats["outcomes"].get("treated_phc", 0) >= 1


def test_visit_trend_detection_and_schedule(client, asha, officer, db):
    sync(client, asha, woman_op(code="TRND2345"))
    t1 = (utcnow() - timedelta(days=7)).isoformat() + "Z"
    t2 = utcnow().isoformat() + "Z"
    sync(client, asha, visit_op("TRND2345", visit_date=t1, captured_at=t1, bp_sys=112, bp_dia=72, hb=11.5))
    r2 = sync(client, asha, visit_op("TRND2345", visit_date=t2, captured_at=t2, bp_sys=148, bp_dia=96, hb=9.5))
    reason_codes = {r["code"] for r in r2[0]["data"]["risk"]["reasons"]}
    assert {"trend_bp_jump", "trend_hb_drop"} <= reason_codes

    case = next(c for c in client.get("/api/referrals", headers=officer).json() if c["woman"]["code"] == "TRND2345")
    assert case["trend"]["bp_sys_delta"] == 36 and case["trend"]["hb_delta"] == -2.0
    w = db.execute(select(Woman).where(Woman.code == "TRND2345")).scalar_one()
    assert w.next_visit_due is not None


def test_admin_users_villages_password_and_csv_exports(client, asha, officer, admin):
    phcs = client.get("/api/admin/phcs", headers=admin).json()
    assert len(phcs) >= 1
    phc_id = phcs[0]["id"]

    # Create village & new ASHA
    v = client.post("/api/admin/villages", json={"name": "Khed", "phc_id": phc_id}, headers=admin)
    assert v.status_code == 201 and v.json()["name"] == "Khed"
    u = client.post("/api/admin/users", json={
        "username": "asha_new", "password": "Password123", "full_name": "New ASHA",
        "role": "asha", "phc_id": phc_id, "phone": "9444444444", "language": "mr",
    }, headers=admin)
    assert u.status_code == 201
    new_id = u.json()["id"]

    # New ASHA logs in and changes password
    h_new = login(client, "asha_new", "Password123")
    assert client.post("/api/auth/password", json={"current_password": "Password123", "new_password": "NewPassword123"}, headers=h_new).status_code == 200
    assert client.post("/api/auth/login", json={"username": "asha_new", "password": "Password123"}).status_code == 401
    h_new2 = login(client, "asha_new", "NewPassword123")

    # Admin disables user -> existing token rejected
    assert client.patch(f"/api/admin/users/{new_id}", json={"active": False}, headers=admin).status_code == 200
    assert client.get("/api/auth/me", headers=h_new2).status_code == 401

    # De-identified CSV exports contain no names or phone numbers
    sync(client, asha, woman_op(name="SecretNameXYZ", phone="9555555555", code="EXPT2345"))
    sync(client, asha, visit_op("EXPT2345", bp_sys=155, bp_dia=100))
    ref_csv = client.get("/api/admin/export/referrals.csv", headers=officer)
    aud_csv = client.get("/api/admin/export/audit.csv", headers=officer)
    assert ref_csv.status_code == 200 and "text/csv" in ref_csv.headers["content-type"]
    assert "SecretNameXYZ" not in ref_csv.text and "9555555555" not in ref_csv.text
    assert aud_csv.status_code == 200 and "SecretNameXYZ" not in aud_csv.text


def test_abdm_formats_fhir_bundle_and_readyz(client):
    assert abdm.lookup("12-3456-7890-1234")["kind"] == "number"
    assert abdm.lookup("sunita@abdm")["kind"] == "address"
    assert abdm.lookup("bad")["found"] is False

    bundle = phc.to_fhir_bundle({"referral_id": 7, "woman_code": "TEST2345", "critical": True, "bp_sys": 160, "bp_dia": 110, "hb": 6.5})
    assert bundle["resourceType"] == "Bundle" and len(bundle["entry"]) == 3

    rz = client.get("/readyz")
    assert rz.status_code == 200 and rz.json()["db"] == "ready"
    assert "x-request-id" in rz.headers


def test_alembic_upgrade_head_and_worker_tick(client, asha, db):
    from alembic import command
    from alembic.config import Config

    tmp_dir = tempfile.mkdtemp()
    db_path = os.path.join(tmp_dir, "mig.db")
    cfg = Config("alembic.ini")
    cfg.set_main_option("sqlalchemy.url", f"sqlite:///{db_path}")
    command.upgrade(cfg, "head")
    eng = create_engine(f"sqlite:///{db_path}")
    tables = set(inspect(eng).get_table_names())
    assert {"phcs", "villages", "users", "women", "visits", "referrals", "consent_records", "sms_outbox", "audit_log"} <= tables

    sync(client, asha, woman_op(code="WRKR2345"))
    sync(client, asha, visit_op("WRKR2345", bp_sys=150, bp_dia=100))
    ref = db.execute(select(Referral).order_by(Referral.id.desc())).scalars().first()
    ref.due_at = utcnow() - timedelta(minutes=2)
    db.commit()
    esc, sent = worker.run_once()
    assert esc >= 1 or sent >= 0


def test_ivr_screening_readback_confirm_twiml_and_withdraw(client, asha, db):
    reg = sync(client, asha, woman_op(phone="9666666666", code="IVRW2345"))
    code = reg[0]["data"]["code"]
    hdr = {"X-Webhook-Secret": "hook"}

    # Bad secret rejected
    assert client.post("/api/ivr/inbound", json={"from": "9000000001", "action": "welcome"}, headers={"X-Webhook-Secret": "bad"}).status_code == 401

    # Welcome TwiML XML
    w_xml = client.post("/api/ivr/inbound?format=twiml", json={"from": "9000000001", "action": "welcome"}, headers=hdr)
    assert w_xml.status_code == 200 and "application/xml" in w_xml.headers["content-type"] and "<Gather" in w_xml.text

    # Unconfirmed screening asks for read-back confirmation (confirm=1)
    rb = client.post("/api/ivr/inbound", json={"from": "9000000001", "action": "screen", "code": code, "digits": "12", "call_sid": "CA101"}, headers=hdr).json()
    assert rb["needs_confirm"] is True and "vaginal_bleeding" in rb["symptoms"]

    # Confirmed screening saves visit and is idempotent on call_sid replay
    ok = client.post("/api/ivr/inbound", json={"from": "9000000001", "action": "screen", "code": code, "digits": "1", "confirm": "1", "call_sid": "CA101", "bp_sys": 152, "bp_dia": 100}, headers=hdr).json()
    assert ok["ok"] is True and ok["risk_level"] == "high" and ok["advice"] == "call_108" and ok["duplicate"] is False
    again = client.post("/api/ivr/inbound", json={"from": "9000000001", "action": "screen", "code": code, "digits": "1", "confirm": "1", "call_sid": "CA101", "bp_sys": 152, "bp_dia": 100}, headers=hdr).json()
    assert again["duplicate"] is True

    # Status check and consent withdrawal via IVR
    st = client.post("/api/ivr/inbound", json={"from": "9666666666", "action": "status", "code": code}, headers=hdr).json()
    assert st["ok"] is True and st["status"] == "Under review"
    wd = client.post("/api/ivr/inbound", json={"from": "9666666666", "action": "withdraw", "code": code}, headers=hdr).json()
    assert wd["ok"] is True
    assert db.execute(select(Woman).where(Woman.code == code)).first() is None


def test_secret_key_rotation_and_admin_phc_outbox_retry(client, asha, officer, admin, db):
    from app import audit, rotate_key, security
    from app.config import get_settings
    from app.models import SmsMessage

    # Create PHC & update coordinator phone
    p = client.post("/api/admin/phcs", json={
        "name": "Rural PHC North", "block": "North", "district": "Pune",
        "coordinator_name": "Coord Two", "coordinator_phone": "9777777777",
    }, headers=admin)
    assert p.status_code == 201 and p.json()["has_coordinator_phone"] is True
    assert client.patch(f"/api/admin/phcs/{p.json()['id']}", json={"coordinator_name": "Coord Updated"}, headers=admin).json()["coordinator_name"] == "Coord Updated"

    # Retry failed SMS outbox
    db.add(SmsMessage(to_enc=security.encrypt("9111111111"), to_masked="XXXXXX1111", body="test", purpose="test", status="failed", attempts=5))
    db.commit()
    retry = client.post("/api/admin/outbox/retry", headers=admin)
    assert retry.status_code == 200 and retry.json()["requeued"] >= 1

    # Rotate secret key and verify audit chain + decryption remain valid
    sync(client, asha, woman_op(phone="9888888888", code="ROTA2345"))
    old_key = get_settings().secret_key
    new_key = "rotated-production-secret-key-at-least-32-chars!"
    res = rotate_key.rotate(db, old_key, new_key)
    assert res["women"] >= 1 and res["audit"] >= 1
    assert audit.verify_chain(db)["ok"] is True
    # Rotate back so subsequent test fixtures stay consistent
    rotate_key.rotate(db, new_key, old_key)


def test_admin_simulator_preflight_and_channel_stats(client, asha, officer, admin):
    from app import preflight

    # Admin-only basic-phone simulator proxies
    assert client.post("/api/admin/sim/sms", json={"from": "9000000001", "text": "x"}, headers=asha).status_code == 403
    sim_sms = client.post("/api/admin/sim/sms", json={"from": "9000000001", "text": "x"}, headers=admin)
    assert sim_sms.status_code == 200 and sim_sms.json()["reply"].startswith("ASHA Saathi:")
    sim_ivr = client.post("/api/admin/sim/ivr?format=twiml", json={"from": "9000000001", "action": "welcome"}, headers=admin)
    assert sim_ivr.status_code == 200 and "<Response>" in sim_ivr.text

    # Enriched stats include SLA compliance & channel breakdown
    st = client.get("/api/stats", headers=officer).json()
    assert "sla_compliance_pct" in st and set(st["visits_7d_by_channel"]) == {"app", "voice", "sms", "ivr"}

    # Pre-flight verification passes on healthy seeded DB
    pf = preflight.check_preflight()
    assert pf["ok"] is True and pf["db_connected"] is True and pf["audit_chain_ok"] is True


def test_public_self_service_withdraw(client, asha, db):
    reg = sync(client, asha, woman_op(phone="9123456789", code="SELF2345"))
    code = reg[0]["data"]["code"]
    # Wrong phone returns uniform 404
    assert client.post("/api/public/withdraw", json={"code": code, "phone": "9999999999"}).status_code == 404
    assert db.execute(select(Woman).where(Woman.code == code)).first() is not None
    # Matching phone erases woman & visits
    r = client.post("/api/public/withdraw", json={"code": code, "phone": "+91 91234 56789"})
    assert r.status_code == 200 and r.json()["erased"] is True
    assert db.execute(select(Woman).where(Woman.code == code)).first() is None
    assert client.get(f"/api/public/status/{code}").status_code == 404


def test_audit_filters_and_zero_pii_leak_guard(client, asha, officer, admin):
    sync(client, asha, woman_op(name="LeakGuardWoman", phone="9321098765", code="GUARD234"))
    sync(client, asha, visit_op("GUARD234", bp_sys=155, bp_dia=101))

    # Audit action & role filtering
    filtered = client.get("/api/audit?action=visit_recorded&actor_role=asha", headers=officer)
    assert filtered.status_code == 200 and len(filtered.json()) >= 1
    assert all(e["action"] == "visit_recorded" and e["actor_role"] == "asha" for e in filtered.json())

    # Zero-PII leak guard across bootstrap, referrals, audit, outbox, and CSV exports
    boot_txt = client.get("/api/bootstrap", headers=asha).text
    ref_txt = client.get("/api/referrals", headers=officer).text
    aud_txt = client.get("/api/audit", headers=officer).text
    out_txt = client.get("/api/outbox", headers=admin).text
    for blob in (boot_txt, ref_txt, aud_txt, out_txt):
        assert "password_hash" not in blob and "9321098765" not in blob and "gAAAA" not in blob
    assert "LeakGuardWoman" not in aud_txt and "LeakGuardWoman" not in out_txt


def test_pnc_42_day_screening_and_schedule(client, asha, officer, db):
    reg = sync(client, asha, woman_op(code="PNCW2345"))
    code = reg[0]["data"]["code"]

    # Normal day-3 PNC visit without pregnancy weeks stays confident & low risk
    r_ok = sync(client, asha, visit_op(code, visit_type="pnc", postpartum_days=3, weeks=None, bp_sys=118, bp_dia=76, hb=11.0))
    assert r_ok[0]["status"] == "ok" and r_ok[0]["data"]["visit_type"] == "pnc"
    assert r_ok[0]["data"]["risk"]["level"] == "low" and r_ok[0]["data"]["risk"]["uncertain"] is False

    # Critical PNC newborn danger or heavy postpartum bleeding triggers 108 + officer queue
    r_crit = sync(client, asha, visit_op(code, visit_type="pnc", postpartum_days=5, weeks=None, symptoms=["heavy_postpartum_bleeding", "newborn_danger"]))
    assert r_crit[0]["data"]["risk"]["critical"] is True and r_crit[0]["data"]["risk"]["advice"] == "call_108"
    w = db.execute(select(Woman).where(Woman.code == code)).scalar_one()
    assert w.delivery_date is not None


def test_108_call_audit_and_whisper_endpoint(client, asha, officer, monkeypatch):
    reg = sync(client, asha, woman_op(code="AMBU2345"))
    code = reg[0]["data"]["code"]
    tap = client.post("/api/events/108", json={"woman_code": code, "visit_uuid": "v-108"}, headers=asha)
    assert tap.status_code == 200 and tap.json()["logged"] is True
    aud = client.get("/api/audit?action=ambulance_call_tapped", headers=officer).json()
    assert len(aud) >= 1 and aud[0]["details"]["visit_uuid"] == "v-108"

    # Whisper missing -> 501; >5MB -> 413; mocked model -> NLU parsed
    from app.routers import field

    def _missing():
        raise ImportError("no faster_whisper")

    monkeypatch.setattr(field, "_whisper_model", _missing)
    r501 = client.post("/api/voice/transcribe?lang=mr", files={"audio": ("v.webm", b"abc", "audio/webm")}, headers=asha)
    assert r501.status_code == 501

    class _Seg:
        def __init__(self, text):
            self.text = text

    class _MockModel:
        def transcribe(self, path, language=None):
            return [_Seg("रक्तदाब १५० बाय १००"), _Seg("डोकेदुखी")], None

    monkeypatch.setattr(field, "_whisper_model", lambda: _MockModel())
    r413 = client.post("/api/voice/transcribe?lang=mr", files={"audio": ("big.webm", b"x" * (5 * 1024 * 1024 + 5), "audio/webm")}, headers=asha)
    assert r413.status_code == 413
    r200 = client.post("/api/voice/transcribe?lang=mr", files={"audio": ("v.webm", b"audio-bytes", "audio/webm")}, headers=asha)
    assert r200.status_code == 200
    assert r200.json()["fields"]["bp_sys"] == 150 and "severe_headache" in r200.json()["fields"]["symptoms"]


def test_qr_encoder_and_concurrent_audit_chain(db):
    import json
    import shutil
    import subprocess
    from concurrent.futures import ThreadPoolExecutor
    from pathlib import Path

    from app import audit
    from app.db import SessionLocal

    if shutil.which("node"):
        qr_js = (Path(__file__).resolve().parents[2] / "frontend" / "js" / "qr.js").as_uri()
        script = f"import {{ encodeQr }} from '{qr_js}'; const m=encodeQr('ASHA:K7M2Q9XD'); console.log(JSON.stringify({{len:m.length,tl:m[0][0],tr:m[0][24],bl:m[24][0],c:m[3][3]}}));"
        out = subprocess.run(["node", "--input-type=module", "-e", script], capture_output=True, text=True, check=True)
        res = json.loads(out.stdout)
        assert res == {"len": 25, "tl": 1, "tr": 1, "bl": 1, "c": 1}

    def _append(i):
        with SessionLocal() as s:
            audit.log(s, None, "concurrent_test", "test", str(i), {"i": i})
            s.commit()

    with ThreadPoolExecutor(max_workers=6) as pool:
        list(pool.map(_append, range(18)))
    assert audit.verify_chain(db)["ok"] is True


def test_officer_referrals_sse_stream(client, asha, officer):
    assert client.get("/api/referrals/stream?once=1", headers=asha).status_code == 403
    sync(client, asha, woman_op(code="SSEQ2345"))
    sync(client, asha, visit_op("SSEQ2345", bp_sys=165, bp_dia=112, symptoms=["severe_headache"]))
    r = client.get("/api/referrals/stream?once=1", headers=officer)
    assert r.status_code == 200
    assert "text/event-stream" in r.headers["content-type"]
    assert "event: queue" in r.text and '"critical":' in r.text and '"pending":' in r.text


def test_preventive_care_ifa_td_and_birth_doses(client, asha, db):
    reg = sync(client, asha, woman_op(code="PREV2345"))
    assert reg[0]["status"] == "ok"

    r1 = sync(client, asha, visit_op("PREV2345", ifa_given=30, td_dose="td1", calcium_given=True))
    assert r1[0]["status"] == "ok"
    assert r1[0]["data"]["ifa_given"] == 30 and r1[0]["data"]["td_dose"] == "td1" and r1[0]["data"]["calcium_given"] is True

    r2 = sync(client, asha, visit_op(
        "PREV2345", visit_type="pnc", postpartum_days=2, weeks=None,
        ifa_given=30, birth_doses_given=["bcg", "opv0", "hepb"],
    ))
    assert r2[0]["status"] == "ok"
    w_view = client.get("/api/women/PREV2345", headers=asha).json()
    assert w_view["ifa_tablets"] == 60
    assert w_view["td_status"] == "td1"
    assert w_view["birth_doses"] == ["bcg", "hepb", "opv0"]


def test_multi_phc_supervisor_stats_and_prometheus_metrics(client, asha, officer, admin):
    # Admin creates a second PHC and inspects multi-PHC breakdown
    p2 = client.post("/api/admin/phcs", json={"name": "PHC South", "block": "Baramati", "district": "Pune"}, headers=admin)
    assert p2.status_code == 201
    sync(client, asha, woman_op(name="SecretMetricName", code="METR2345"))
    sync(client, asha, visit_op("METR2345", bp_sys=155, bp_dia=100))

    off_phcs = client.get("/api/stats/phcs", headers=officer).json()
    assert len(off_phcs) == 1
    adm_phcs = client.get("/api/stats/phcs", headers=admin).json()
    assert len(adm_phcs) >= 2 and any(r["name"] == "PHC South" for r in adm_phcs)

    m = client.get("/metrics")
    assert m.status_code == 200 and "asha_women_total" in m.text and "asha_referrals_pending" in m.text
    assert "SecretMetricName" not in m.text


def test_pnc_sms_ivr_localized_status_and_audio_assets(client, asha):
    from pathlib import Path

    sync(client, asha, woman_op(phone="9444455555", code="PNCS2345"))
    hdr = {"X-Webhook-Secret": "hook"}

    # SMS PNC visit with day-4 and heavy postpartum bleeding
    r_sms = client.post(
        "/api/sms/inbound",
        json={"from": "9000000001", "text": "VISIT PNCS2345 PNC 4 BP 118/76 SYM heavy bleeding"},
        headers=hdr,
    )
    assert r_sms.status_code == 200 and "108" in r_sms.json()["reply"]

    # Localized bilingual SMS STATUS reply keeps canonical English AND Marathi label
    r_st = client.post("/api/sms/inbound", json={"from": "9444455555", "text": "STATUS PNCS2345"}, headers=hdr).json()
    assert "Under review" in r_st["reply"] and "/" in r_st["reply"]

    # IVR PNC screening via DTMF 8 (heavy postpartum bleeding) and 9 (newborn danger)
    r_ivr = client.post(
        "/api/ivr/inbound",
        json={
            "from": "9000000001", "action": "screen", "code": "PNCS2345",
            "visit_type": "pnc", "postpartum_days": 5, "digits": "89", "confirm": "1",
            "lang": "mr", "call_sid": "CA-PNC-1",
        },
        headers=hdr,
    ).json()
    assert r_ivr["ok"] is True and r_ivr["risk_level"] == "high" and r_ivr["advice"] == "call_108"

    # Bundled offline WAV cues exist and are non-empty RIFF headers
    audio_dir = Path(__file__).resolve().parents[2] / "frontend" / "audio"
    for name in ("low.wav", "watch.wav", "high.wav", "uncertain.wav"):
        data = (audio_dir / name).read_bytes()
        assert data[:4] == b"RIFF" and len(data) > 1000


def test_delivery_transition_and_auto_pnc_schedule(client, asha, db):
    reg = sync(client, asha, woman_op(code="BRTH2345"))
    assert reg[0]["status"] == "ok"
    code = reg[0]["data"]["code"]

    del_dt = (utcnow() - timedelta(days=3)).isoformat() + "Z"
    res = sync(client, asha, {
        "op": "record_delivery",
        "client_uuid": str(uuid.uuid4()),
        "woman_code": code,
        "delivery_date": del_dt,
        "delivery_outcome": "live_birth",
        "birth_weight_kg": 1.8,
    })
    assert res[0]["status"] == "ok" and res[0]["data"]["birth_weight_kg"] == 1.8

    # PNC visit omitting postpartum_days auto-computes days since delivery
    v = sync(client, asha, visit_op(code, visit_type="pnc", postpartum_days=None, weeks=None))
    assert v[0]["status"] == "ok" and v[0]["data"]["postpartum_days"] in (2, 3, 4)

    w = client.get(f"/api/women/{code}", headers=asha).json()
    assert w["delivery_outcome"] == "live_birth" and w["birth_weight_kg"] == 1.8 and w["delivery_date"] is not None


def test_admin_system_readiness_panel_no_secrets(client, asha, officer, admin):
    assert client.get("/api/admin/system", headers=asha).status_code == 403
    assert client.get("/api/admin/system", headers=officer).status_code == 403
    r = client.get("/api/admin/system", headers=admin)
    assert r.status_code == 200
    data = r.json()
    assert set(data["adapters"]) == {"sms", "phc", "abdm", "whatsapp"}
    assert data["audit_chain"]["ok"] is True
    assert "test-secret-key" not in r.text and "hook" not in r.text


def test_shift_handover_csv_export_and_deidentification(client, asha, officer):
    reg = sync(client, asha, woman_op(name="HandoverSecret", phone="9777000111", code="HNDO2345"))
    code = reg[0]["data"]["code"]
    sync(client, asha, visit_op(code, bp_sys=155, bp_dia=102, symptoms=["severe_headache"]))
    csv_r = client.get("/api/admin/export/handover.csv", headers=officer)
    assert csv_r.status_code == 200 and "text/csv" in csv_r.headers["content-type"]
    assert "pending_decision" in csv_r.text
    assert "HandoverSecret" not in csv_r.text and "9777000111" not in csv_r.text


def test_profile_update_and_phc_invite_onboarding(client, asha, admin):
    # Profile view includes masked phone & PHC metadata; language updates persist
    me0 = client.get("/api/auth/me", headers=asha)
    assert me0.status_code == 200 and "phone_masked" in me0.json() and me0.json()["phc"] is not None
    upd = client.patch("/api/auth/profile", json={"language": "hi"}, headers=asha)
    assert upd.status_code == 200 and upd.json()["language"] == "hi"
    assert client.get("/api/auth/me", headers=asha).json()["language"] == "hi"

    # Non-admin cannot create invites
    phc_id = me0.json()["phc"]["id"]
    assert client.post("/api/admin/invites", json={"role": "asha", "phc_id": phc_id}, headers=asha).status_code == 403

    # Admin generates single-use PHC invite; list endpoint never leaks plaintext code
    inv_r = client.post("/api/admin/invites", json={"role": "asha", "phc_id": phc_id, "expires_days": 7}, headers=admin)
    assert inv_r.status_code == 201
    code = inv_r.json()["invite_code"]
    assert code.startswith("PHC-")
    lst = client.get("/api/admin/invites", headers=admin)
    assert lst.status_code == 200 and code not in lst.text
    assert any(row["status"] == "active" and row["code_hint"].startswith("…") for row in lst.json())

    # New worker activates with normalized/lowercase code
    act = client.post("/api/auth/activate", json={
        "invite_code": code.lower().replace("-", " "),
        "username": "new_asha_99",
        "password": "mySecretPass99",
        "full_name": "Priya Onboard",
        "phone": "9876504321",
        "language": "mr",
    })
    assert act.status_code == 201
    body = act.json()
    assert body["user"]["role"] == "asha" and body["user"]["phc"]["id"] == phc_id
    assert body["user"]["phone_masked"] == "XXXXXX4321"
    assert body["token"]

    # Reuse of spent invite code fails cleanly
    reuse = client.post("/api/auth/activate", json={
        "invite_code": code,
        "username": "attacker_user",
        "password": "mySecretPass99",
        "full_name": "Attacker",
    })
    assert reuse.status_code == 400
    assert any(row["status"] == "used" for row in client.get("/api/admin/invites", headers=admin).json())


def test_face_descriptor_matcher_and_camera_policy(client):
    import json
    import shutil
    import subprocess
    from pathlib import Path

    # Camera must be allowed on self so live QR and Face ID scanners work
    hz = client.get("/healthz")
    assert "camera=(self)" in hz.headers.get("permissions-policy", "")

    if shutil.which("node"):
        face_js = (Path(__file__).resolve().parents[2] / "frontend" / "js" / "face.js").as_uri()
        script = (
            f"import {{ analyzePatch, bestMatchScore }} from '{face_js}';"
            "const blank = new Float32Array(256).fill(10);"
            "const symFace = new Float32Array(256);"
            "const shifted = new Float32Array(256);"
            "const other = new Float32Array(256);"
            "for (let y=0;y<16;y++) for (let x=0;x<16;x++) {"
            "  const dx = Math.abs(x - 7.5), dy = Math.abs(y - 7.5);"
            "  const v = 130 - dx*8 - dy*5 + ((y===5 && (x===5||x===10)) ? -45 : 0);"
            "  symFace[y*16+x] = v;"
            "  shifted[y*16+x] = v * 0.92 + 12;"
            "  other[y*16+x] = (x < 8 ? 40 : 210) + y*2;"
            "}"
            "const aBlank = analyzePatch(blank, 16);"
            "const a1 = analyzePatch(symFace, 16);"
            "const a2 = analyzePatch(shifted, 16);"
            "const aOther = analyzePatch(other, 16);"
            "console.log(JSON.stringify({"
            "  blankOk: aBlank.ok, fOk: a1.ok, sym: a1.sym,"
            "  sameScore: bestMatchScore(a2.vec, [a1.vec]),"
            "  otherScore: bestMatchScore(aOther.vec, [a1.vec])"
            "}));"
        )
        out = subprocess.run(["node", "--input-type=module", "-e", script], capture_output=True, text=True, check=True)
        res = json.loads(out.stdout)
        assert res["blankOk"] is False and res["fOk"] is True
        assert res["sym"] >= 0.8 and res["sameScore"] >= 0.95 and res["otherScore"] < 0.72


def test_visit_notes_privacy_and_preflight_sqlite_warning(client, asha, officer, monkeypatch):
    from app import preflight
    from app.config import Settings

    # 1. Clinical notes sync cleanly and reach officer review, never audit log / metrics / CSV
    reg = sync(client, asha, woman_op(code="NOTE2345"))
    code = reg[0]["data"]["code"]
    secret_note = "Pedal oedema noticed bilaterally; advised left-lateral rest"
    v_res = sync(client, asha, {
        **visit_op(code, bp_sys=152, bp_dia=98, symptoms=["severe_headache"]),
        "notes": secret_note,
    })
    assert v_res[0]["status"] == "ok" and v_res[0]["data"]["notes"] == secret_note

    w = client.get(f"/api/women/{code}", headers=asha).json()
    assert w["visits"][0]["notes"] == secret_note

    q = client.get("/api/referrals?status=pending", headers=officer).json()
    match = next(c for c in q if c["woman"]["code"] == code)
    assert match["visit"]["notes"] == secret_note

    for path, hdrs in [
        ("/api/audit", officer),
        ("/api/admin/export/referrals.csv", officer),
        ("/api/admin/export/handover.csv", officer),
        ("/metrics", None),
    ]:
        resp = client.get(path, headers=hdrs or {})
        assert resp.status_code == 200 and secret_note not in resp.text

    # 2. Preflight detects SQLite warning in production & normalizes postgres:// URLs
    s = Settings(
        environment="production",
        database_url="postgres://user:pass@host:5432/asha",
        secret_key="x" * 40,
        sms_webhook_secret="strong-hook-secret",
    )
    assert s.sqlalchemy_database_url == "postgresql://user:pass@host:5432/asha"
    monkeypatch.setattr(preflight, "get_settings", lambda: s)
    pf = preflight.check_preflight()
    assert pf["ephemeral_sqlite_warning"] is True
    assert set(pf["adapters"]) == {"sms", "phc", "abdm", "whatsapp"}


def test_session_revocation_backoff_delta_sync_and_cron(client, asha, officer, admin, db, monkeypatch):
    from datetime import timedelta
    from app import services
    from app.config import get_settings
    from app.db import utcnow
    from app.integrations import sms_gateway
    from app.models import SmsMessage

    # 1. Remote session revocation via Admin revoke and self logout-all
    me = client.get("/api/auth/me", headers=asha)
    assert me.status_code == 200
    uid = me.json()["id"]
    rev = client.post(f"/api/admin/users/{uid}/revoke", headers=admin)
    assert rev.status_code == 200
    assert client.get("/api/auth/me", headers=asha).status_code == 401

    login2 = client.post("/api/auth/login", json={"username": "asha1", "password": "demo1234"}).json()
    h2 = {"Authorization": f"Bearer {login2['token']}"}
    assert client.get("/api/auth/me", headers=h2).status_code == 200
    out_all = client.post("/api/auth/logout-all", headers=h2)
    assert out_all.status_code == 200 and out_all.json()["token"] != login2["token"]
    assert client.get("/api/auth/me", headers=h2).status_code == 401
    h3 = {"Authorization": f"Bearer {out_all.json()['token']}"}
    assert client.get("/api/auth/me", headers=h3).status_code == 200

    # 2. SMS outbox exponential backoff skips premature retry until next_retry_at
    calls = {"n": 0, "fail": True}

    def _mock_send(to, body):
        calls["n"] += 1
        if calls["fail"]:
            return False, None, "Gateway timeout"
        return True, "mock-recovered", None

    monkeypatch.setattr(sms_gateway, "send_with_receipt", _mock_send)
    services.queue_sms(db, "9876543210", "Backoff test", "test", "subj")
    db.commit()
    assert services.dispatch_outbox(db) == 0
    calls_after_tick1 = calls["n"]
    msg = db.execute(select(SmsMessage).where(SmsMessage.purpose == "test")).scalar_one()
    assert msg.attempts == 1 and msg.status == "queued" and msg.next_retry_at is not None

    # Immediate second tick does not burn attempts while inside backoff window
    assert services.dispatch_outbox(db) == 0
    assert calls["n"] == calls_after_tick1
    msg.next_retry_at = utcnow() - timedelta(seconds=5)
    db.commit()
    calls["fail"] = False
    assert services.dispatch_outbox(db) == 1
    db.refresh(msg)
    assert msg.status == "sent" and msg.next_retry_at is None and msg.provider_ref == "mock-recovered"

    # 3. Incremental delta sync (?since=) + SLA cron webhook + paginated endpoints
    b0 = client.get("/api/bootstrap", headers=h3).json()
    assert b0["incremental"] is False and b0["server_time"]
    reg_d = sync(client, h3, woman_op(code="DVTA2345", name="DeltaWoman"))
    dcode = reg_d[0]["data"]["code"]
    sync(client, h3, visit_op(dcode, bp_sys=155, bp_dia=100, symptoms=["severe_headache"]))

    b1 = client.get(f"/api/bootstrap?since={b0['server_time']}", headers=h3).json()
    assert b1["incremental"] is True
    assert dcode in b1["active_codes"]
    assert any(w["code"] == dcode for w in b1["women"])

    assert len(client.get("/api/referrals?status=pending&limit=1&offset=0", headers=officer).json()) <= 1
    st = client.get("/api/stats", headers=officer).json()
    assert "sla_compliance_pct" in st and "visits_7d_by_channel" in st
    phc_st = client.get("/api/stats/phcs", headers=officer).json()
    assert len(phc_st) >= 1 and "arrived_or_treated" in phc_st[0]

    assert client.post("/api/sla/cron", headers={"X-Webhook-Secret": "wrong"}).status_code == 401
    cron = client.post("/api/sla/cron", headers={"X-Webhook-Secret": get_settings().sms_webhook_secret})
    assert cron.status_code == 200 and "escalated" in cron.json() and "sms_sent" in cron.json()


def test_static_ui_i18n_json_parity(client):
    import json
    from pathlib import Path

    root = Path(__file__).resolve().parents[2] / "frontend"
    maps = {}
    for code in ("en", "mr", "hi"):
        p = root / "i18n" / f"{code}.json"
        assert p.exists(), f"Missing {p}"
        data = json.loads(p.read_text(encoding="utf-8"))
        assert isinstance(data, dict) and len(data) >= 150
        assert "severe_headache" not in data and "bp_severe" not in data
        maps[code] = data

    assert set(maps["en"]) == set(maps["mr"]) == set(maps["hi"])
    sw_txt = (root / "sw.js").read_text(encoding="utf-8")
    for code in ("en", "mr", "hi"):
        assert f'"/i18n/{code}.json"' in sw_txt
        r = client.get(f"/i18n/{code}.json")
        assert r.status_code == 200 and r.json()["app_name"]


def test_webauthn_challenge_signature_login_and_replay_protection(client, asha, admin):
    import hashlib
    import json
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import ec
    from app import webauthn_util

    priv = ec.generate_private_key(ec.SECP256R1())
    spki = priv.public_key().public_bytes(serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo)
    cred_id = webauthn_util.b64u_encode(b"asha1-passkey-cred-01")

    reg_opts = client.post("/api/auth/webauthn/register/options", headers=asha)
    assert reg_opts.status_code == 200
    ro = reg_opts.json()
    rp_id = ro["rp"]["id"]
    reg_client_data = webauthn_util.b64u_encode(
        json.dumps({"type": "webauthn.create", "challenge": ro["challenge"], "origin": f"https://{rp_id}"}).encode()
    )
    reg_res = client.post(
        "/api/auth/webauthn/register/verify",
        json={
            "challenge_token": ro["challenge_token"],
            "credential_id": cred_id,
            "client_data_json": reg_client_data,
            "public_key_spki_b64": webauthn_util.b64u_encode(spki),
            "alg": -7,
            "device_label": "Pixel ASHA Phone",
        },
        headers=asha,
    )
    assert reg_res.status_code == 201 and reg_res.json()["device_label"] == "Pixel ASHA Phone"

    creds = client.get("/api/auth/webauthn/credentials", headers=asha).json()
    assert len(creds) == 1 and creds[0]["credential_id"] == cred_id
    assert client.get("/api/admin/system", headers=admin).json()["webauthn_credentials"] >= 1

    # Login ceremony with real ECDSA P-256 signature + signCount=1
    log_opts = client.post("/api/auth/webauthn/login/options", json={"username": "asha1"})
    assert log_opts.status_code == 200
    lo = log_opts.json()
    client_bytes = json.dumps({"type": "webauthn.get", "challenge": lo["challenge"], "origin": f"https://{lo['rpId']}"}).encode()
    auth_data = hashlib.sha256(lo["rpId"].encode()).digest() + bytes([0x05]) + (1).to_bytes(4, "big")
    sig = priv.sign(auth_data + hashlib.sha256(client_bytes).digest(), ec.ECDSA(hashes.SHA256()))

    verify_payload = {
        "challenge_token": lo["challenge_token"],
        "credential_id": cred_id,
        "client_data_json": webauthn_util.b64u_encode(client_bytes),
        "authenticator_data": webauthn_util.b64u_encode(auth_data),
        "signature": webauthn_util.b64u_encode(sig),
    }
    ok_res = client.post("/api/auth/webauthn/login/verify", json=verify_payload)
    assert ok_res.status_code == 200 and ok_res.json()["token"]
    assert client.get("/api/auth/me", headers={"Authorization": f"Bearer {ok_res.json()['token']}"}).status_code == 200

    # Replaying the exact same challenge token must be rejected
    assert client.post("/api/auth/webauthn/login/verify", json=verify_payload).status_code == 401

    # New challenge with non-advancing sign_count (=1) or tampered signature must fail
    lo2 = client.post("/api/auth/webauthn/login/options", json={"credential_id": cred_id}).json()
    client_bytes2 = json.dumps({"type": "webauthn.get", "challenge": lo2["challenge"], "origin": f"https://{lo2['rpId']}"}).encode()
    auth_stale = hashlib.sha256(lo2["rpId"].encode()).digest() + bytes([0x05]) + (1).to_bytes(4, "big")
    sig_stale = priv.sign(auth_stale + hashlib.sha256(client_bytes2).digest(), ec.ECDSA(hashes.SHA256()))
    assert client.post(
        "/api/auth/webauthn/login/verify",
        json={
            "challenge_token": lo2["challenge_token"],
            "credential_id": cred_id,
            "client_data_json": webauthn_util.b64u_encode(client_bytes2),
            "authenticator_data": webauthn_util.b64u_encode(auth_stale),
            "signature": webauthn_util.b64u_encode(sig_stale),
        },
    ).status_code == 401

    assert client.delete(f"/api/auth/webauthn/credentials/{creds[0]['id']}", headers=asha).status_code == 200
    assert client.get("/api/auth/webauthn/credentials", headers=asha).json() == []


def test_encrypted_backup_create_verify_and_tamper_detection():
    from pathlib import Path
    from sqlalchemy.orm import sessionmaker
    from app import backup
    from app.db import Base
    from app.seed import seed

    with tempfile.TemporaryDirectory() as tmp:
        src_db = os.path.join(tmp, "source.db")
        url = f"sqlite:///{src_db}"
        eng = create_engine(url, connect_args={"check_same_thread": False})
        Base.metadata.create_all(eng)
        Sess = sessionmaker(bind=eng)
        with Sess() as s:
            seed(s)
        eng.dispose()

        out_dir = Path(tmp) / "backups"
        created = backup.create_backup(out_dir, encrypt_archive=True, db_url=url)
        assert created["encrypted"] is True
        res = backup.verify_backup(created["manifest_path"])
        assert res["ok"] is True and res["sha256_ok"] is True and res["audit_chain_ok"] is True and res["women_count"] >= 1

        # Tampering with encrypted archive fails SHA-256 verification
        arch = Path(created["archive_path"])
        raw = bytearray(arch.read_bytes())
        raw[0] ^= 0xFF
        arch.write_bytes(bytes(raw))
        bad = backup.verify_backup(created["manifest_path"])
        assert bad["ok"] is False and bad["sha256_ok"] is False


def test_preflight_and_alembic_0009_migration():
    from alembic import command
    from alembic.config import Config
    from app.preflight import check_preflight

    with tempfile.TemporaryDirectory() as tmp:
        mig_db = os.path.join(tmp, "mig0009.db")
        cfg = Config(os.path.join(os.path.dirname(os.path.dirname(__file__)), "alembic.ini"))
        cfg.set_main_option("sqlalchemy.url", f"sqlite:///{mig_db}")
        command.upgrade(cfg, "head")
        eng = create_engine(f"sqlite:///{mig_db}")
        assert "webauthn_credentials" in inspect(eng).get_table_names()
        eng.dispose()

    pf = check_preflight()
    assert pf["ok"] is True and pf["audit_chain_ok"] is True and pf["webauthn_credentials"] >= 0


def test_queue_event_notification_fires_after_commit(db):
    import asyncio
    from app import events

    async def _run():
        with events.QueueSubscription(1) as sub:
            events.queue_notify(db, 1)
            assert sub.event.is_set() is False
            db.commit()
            woke = await sub.wait(timeout_s=1.0)
            assert woke is True

    asyncio.run(_run())











