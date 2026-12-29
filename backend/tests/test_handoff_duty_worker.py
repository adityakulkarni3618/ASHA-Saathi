import os
import tempfile

from sqlalchemy import create_engine, inspect, select

from app.models import AuditLog, Referral, SmsMessage
from tests.test_api import sync, visit_op, woman_op


def test_phc_duty_away_auto_escalates_and_custom_advice(client, asha, officer, admin, db):
    # Admin configures custom quick-advice templates for PHC #1
    patch = client.patch(
        "/api/admin/phcs/1",
        json={"custom_advice": ["Bring MCP card & Hb report.", "Proceed to SDH Baramati FRU."]},
        headers=admin,
    )
    assert patch.status_code == 200
    assert patch.json()["custom_advice"] == ["Bring MCP card & Hb report.", "Proceed to SDH Baramati FRU."]
    assert client.get("/api/bootstrap", headers=asha).json()["phc"]["custom_advice"] == [
        "Bring MCP card & Hb report.",
        "Proceed to SDH Baramati FRU.",
    ]

    # Officer marks PHC Away -> FRU handover
    duty = client.patch(
        "/api/phc/duty",
        json={"duty_status": "away_fru", "duty_note": "Doctor on FRU call until 6pm"},
        headers=officer,
    )
    assert duty.status_code == 200 and duty.json()["duty_status"] == "away_fru"
    assert client.get("/api/phc/duty", headers=officer).json()["custom_advice"] == [
        "Bring MCP card & Hb report.",
        "Proceed to SDH Baramati FRU.",
    ]

    # High-risk visit submitted while Away-FRU -> immediately escalated + coordinator SMS queued
    sync(client, asha, woman_op(name="AwayPatient", code="AWAY2345"))
    sync(client, asha, visit_op("AWAY2345", bp_sys=162, bp_dia=108))
    ref = db.execute(select(Referral).order_by(Referral.id.desc()).limit(1)).scalar_one()
    assert ref.escalated_at is not None

    esc_sms = db.execute(
        select(SmsMessage).where(SmsMessage.purpose == "coordinator_escalated").order_by(SmsMessage.id.desc()).limit(1)
    ).scalar_one_or_none()
    assert esc_sms is not None and "AWAY2345" in esc_sms.body

    aud = db.execute(select(AuditLog).where(AuditLog.action == "phc_duty_changed")).scalar_one()
    assert aud.details["duty_status"] == "away_fru"

    # Toggle back On Duty
    back = client.patch("/api/phc/duty", json={"duty_status": "on_duty", "duty_note": ""}, headers=officer)
    assert back.status_code == 200 and back.json()["duty_status"] == "on_duty"


def test_alembic_0012_duty_and_advice_migration():
    from alembic import command
    from alembic.config import Config

    with tempfile.TemporaryDirectory() as tmp:
        mig_db = os.path.join(tmp, "mig0012.db")
        cfg = Config(os.path.join(os.path.dirname(os.path.dirname(__file__)), "alembic.ini"))
        cfg.set_main_option("sqlalchemy.url", f"sqlite:///{mig_db}")
        command.upgrade(cfg, "head")
        eng = create_engine(f"sqlite:///{mig_db}")
        cols = {c["name"] for c in inspect(eng).get_columns("phcs")}
        assert {"duty_status", "duty_note", "custom_advice"} <= cols
        eng.dispose()
