import os
import tempfile

from sqlalchemy import create_engine, inspect, select

from app.db import Base
from app.models import AuditLog, Referral, SmsMessage
from tests.conftest import login
from tests.test_api import sync, visit_op, woman_op


def test_dynamic_per_phc_sla_and_fru_directory(client, admin, db):
    # Create a custom PHC with 15-min SLA override + FRU directory details
    res = client.post(
        "/api/admin/phcs",
        json={
            "name": "Khed PHC",
            "block": "Khed",
            "district": "Pune",
            "coordinator_name": "Meera Tai",
            "coordinator_phone": "9888888888",
            "sla_minutes": 15,
            "phc_phone": "104",
            "fru_name": "District Hospital Aundh",
            "fru_phone": "020-25881100",
            "working_hours": "24x7 Maternity",
            "blood_bank": True,
        },
        headers=admin,
    )
    assert res.status_code == 201
    phc_id = res.json()["id"]
    assert res.json()["sla_minutes"] == 15 and res.json()["blood_bank"] is True

    # Patch SLA to 12 minutes
    patched = client.patch(f"/api/admin/phcs/{phc_id}", json={"sla_minutes": 12}, headers=admin)
    assert patched.status_code == 200 and patched.json()["sla_minutes"] == 12

    # Create ASHA assigned to Khed PHC
    u = client.post(
        "/api/admin/users",
        json={
            "username": "asha_khed",
            "password": "Password123",
            "full_name": "ASHA Khed",
            "role": "asha",
            "phc_id": phc_id,
            "language": "mr",
        },
        headers=admin,
    )
    assert u.status_code == 201
    h_khed = login(client, "asha_khed", "Password123")

    me = client.get("/api/auth/me", headers=h_khed).json()
    assert me["phc"]["sla_minutes"] == 12 and me["phc"]["fru_name"] == "District Hospital Aundh" and me["phc"]["blood_bank"] is True

    boot = client.get("/api/bootstrap", headers=h_khed).json()
    assert boot["phc"]["fru_phone"] == "020-25881100"

    # High-risk visit opens referral with 12-min custom SLA (<= 13m window, not 30m default)
    reg = sync(client, h_khed, woman_op(name="KhedPatient", code="KHED2345", village_id=None))
    assert reg[0]["status"] == "ok", reg
    code = reg[0]["data"]["code"]
    vres = sync(client, h_khed, visit_op(code, bp_sys=158, bp_dia=104))
    assert vres[0]["status"] == "ok", vres
    ref = db.execute(select(Referral).where(Referral.phc_id == phc_id)).scalar_one()
    sla_delta_min = round((ref.due_at - ref.created_at).total_seconds() / 60)
    assert sla_delta_min == 12


def test_stats_timeseries_cursor_pagination_and_weekly_digest(client, asha, officer, admin, db):
    sync(client, asha, woman_op(name="PrivateChartName", code="CHRT2345"))
    sync(client, asha, visit_op("CHRT2345", bp_sys=154, bp_dia=98))

    ts = client.get("/api/stats/timeseries?days=7", headers=officer)
    assert ts.status_code == 200
    days = ts.json()
    assert len(days) == 7 and sum(d["total"] for d in days) >= 1

    # Keyset cursor pagination across referrals, audit, and outbox
    all_refs = client.get("/api/referrals?status=all&limit=20", headers=officer).json()
    if len(all_refs) >= 2:
        p1 = client.get("/api/referrals?status=all&limit=1&cursor_id=1", headers=officer).json()
        assert len(p1) == 1 and p1[0]["id"] > 1

    a1 = client.get("/api/audit?limit=2", headers=officer).json()
    assert len(a1) == 2
    a2 = client.get(f"/api/audit?limit=2&cursor_id={a1[-1]['id']}", headers=officer).json()
    assert all(row["id"] < a1[-1]["id"] for row in a2)

    o1 = client.get("/api/outbox?limit=1", headers=admin).json()
    if o1:
        o2 = client.get(f"/api/outbox?limit=2&cursor_id={o1[0]['id']}", headers=admin).json()
        assert all(row["id"] < o1[0]["id"] for row in o2)

    digest = client.get("/api/admin/export/weekly-summary.json", headers=officer)
    assert digest.status_code == 200
    d = digest.json()
    assert "summary" in d and len(d["timeseries_7d"]) == 7 and "by_phc" in d
    assert "PrivateChartName" not in digest.text


def test_alembic_0011_phc_ops_migration():
    from alembic import command
    from alembic.config import Config

    with tempfile.TemporaryDirectory() as tmp:
        mig_db = os.path.join(tmp, "mig0011.db")
        cfg = Config(os.path.join(os.path.dirname(os.path.dirname(__file__)), "alembic.ini"))
        cfg.set_main_option("sqlalchemy.url", f"sqlite:///{mig_db}")
        command.upgrade(cfg, "head")
        eng = create_engine(f"sqlite:///{mig_db}")
        cols = {c["name"] for c in inspect(eng).get_columns("phcs")}
        assert {"sla_minutes", "phc_phone", "fru_name", "fru_phone", "working_hours", "blood_bank"} <= cols
        eng.dispose()
