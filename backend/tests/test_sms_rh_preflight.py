"""Tests for expanded SMS/WhatsApp rules-1.3 vitals, Rh-negative blood_group alerts,
enriched seed data, preflight checks, and Alembic migration 0015."""
import os
import tempfile
import uuid

from sqlalchemy import create_engine, inspect, select

from app import preflight
from app.models import User, Woman


def test_sms_and_whatsapp_parse_expanded_vitals(client, db, asha):
    reg = client.post("/api/sync", headers=asha, json={"ops": [{
        "op": "create_woman",
        "client_uuid": str(uuid.uuid4()),
        "code": "SMSV0001",
        "display_name": "Neha",
        "age": 26,
        "blood_group": "O-",
        "consent": {"given": True, "method": "spoken", "language": "en", "read_back_confirmed": True},
    }]})
    assert reg.status_code == 200
    assert reg.json()["results"][0]["status"] == "ok"
    code = reg.json()["results"][0]["data"]["code"]

    w = client.get(f"/api/women/{code}", headers=asha).json()
    assert w["blood_group"] == "O-" and w["rh_negative"] is True

    # Send SMS with BP, Temp (Fahrenheit -> C), Pulse, SpO2, Urine Protein +2 -> critical 108
    r = client.post("/api/sms/inbound", headers={"X-Webhook-Secret": "hook"}, json={
        "from": "9000000001",
        "text": f"VISIT {code} BP 148/96 TEMP 101.3 PULSE 122 SPO2 91 PROT +2",
    })
    assert r.status_code == 200
    assert "108" in r.json()["reply"]

    w2 = client.get(f"/api/women/{code}", headers=asha).json()
    v = w2["visits"][0]
    assert v["temp_c"] == 38.5
    assert v["pulse"] == 122
    assert v["spo2"] == 91
    assert v["urine_protein"] == "+2"
    codes = {x["code"] for x in v["risk"]["reasons"]}
    assert {"preeclampsia_proteinuria", "spo2_critical", "pulse_critical", "rh_negative_antid"} <= codes


def test_seed_includes_fru_staff_and_preflight_checks(client, db):
    fru = db.execute(select(User).where(User.username == "fru1")).scalar_one_or_none()
    assert fru is not None and fru.role == "fru_staff"

    # At least one seeded woman has Rh- blood group and one has newborn LBW weights
    women = db.execute(select(Woman)).scalars().all()
    assert any(w.blood_group == "O-" for w in women)
    assert any((w.baby_weights or []) for w in women)

    res = preflight.check_preflight()
    assert "whatsapp" in res["adapters"]


def test_alembic_0015_blood_group_migration():
    from alembic import command
    from alembic.config import Config

    with tempfile.TemporaryDirectory() as tmp:
        mig_db = os.path.join(tmp, "mig0015.db")
        cfg = Config(os.path.join(os.path.dirname(os.path.dirname(__file__)), "alembic.ini"))
        cfg.set_main_option("sqlalchemy.url", f"sqlite:///{mig_db}")
        command.upgrade(cfg, "head")
        eng = create_engine(f"sqlite:///{mig_db}")
        cols = {c["name"] for c in inspect(eng).get_columns("women")}
        assert "blood_group" in cols
        eng.dispose()
