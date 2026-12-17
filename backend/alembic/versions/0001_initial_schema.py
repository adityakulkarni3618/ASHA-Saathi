"""Initial schema with ANC schedule, referral outcomes, and SMS receipts.

Revision ID: 0001_initial
Revises:
Create Date: 2026-12-14
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "0001_initial"
down_revision: Union[str, None] = None
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "phcs",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("name", sa.String(120), nullable=False),
        sa.Column("block", sa.String(80), nullable=False, server_default=""),
        sa.Column("district", sa.String(80), nullable=False, server_default=""),
        sa.Column("coordinator_name", sa.String(120), nullable=False, server_default=""),
        sa.Column("coordinator_phone_enc", sa.Text(), nullable=True),
    )
    op.create_table(
        "villages",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("name", sa.String(120), nullable=False),
        sa.Column("phc_id", sa.Integer(), sa.ForeignKey("phcs.id"), nullable=False),
    )
    op.create_table(
        "users",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("username", sa.String(60), nullable=False),
        sa.Column("password_hash", sa.String(300), nullable=False),
        sa.Column("full_name", sa.String(120), nullable=False),
        sa.Column("role", sa.String(20), nullable=False),
        sa.Column("phc_id", sa.Integer(), sa.ForeignKey("phcs.id"), nullable=True),
        sa.Column("phone_enc", sa.Text(), nullable=True),
        sa.Column("phone_hash", sa.String(40), nullable=True),
        sa.Column("language", sa.String(4), nullable=False, server_default="mr"),
        sa.Column("active", sa.Boolean(), nullable=False, server_default=sa.true()),
    )
    op.create_index("ix_users_username", "users", ["username"], unique=True)
    op.create_index("ix_users_phone_hash", "users", ["phone_hash"])

    op.create_table(
        "women",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("client_uuid", sa.String(64), nullable=False),
        sa.Column("code", sa.String(8), nullable=False),
        sa.Column("asha_id", sa.Integer(), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("phc_id", sa.Integer(), sa.ForeignKey("phcs.id"), nullable=False),
        sa.Column("village_id", sa.Integer(), sa.ForeignKey("villages.id"), nullable=True),
        sa.Column("display_name", sa.String(80), nullable=False),
        sa.Column("age", sa.Integer(), nullable=False),
        sa.Column("phone_enc", sa.Text(), nullable=True),
        sa.Column("phone_hash", sa.String(40), nullable=True),
        sa.Column("abha_ref", sa.String(40), nullable=True),
        sa.Column("consent_at", sa.DateTime(), nullable=False),
        sa.Column("consent_method", sa.String(20), nullable=False, server_default="spoken"),
        sa.Column("consent_language", sa.String(4), nullable=False, server_default="mr"),
        sa.Column("assisted", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("last_visit_at", sa.DateTime(), nullable=True),
        sa.Column("last_level", sa.String(10), nullable=True),
        sa.Column("last_uncertain", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("next_visit_due", sa.DateTime(), nullable=True),
        sa.Column("gravida", sa.Integer(), nullable=True),
        sa.Column("high_risk_history", sa.Boolean(), nullable=False, server_default=sa.false()),
    )
    op.create_index("ix_women_client_uuid", "women", ["client_uuid"], unique=True)
    op.create_index("ix_women_code", "women", ["code"], unique=True)
    op.create_index("ix_women_asha_id", "women", ["asha_id"])
    op.create_index("ix_women_phc_id", "women", ["phc_id"])

    op.create_table(
        "visits",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("client_uuid", sa.String(64), nullable=False),
        sa.Column("woman_id", sa.Integer(), sa.ForeignKey("women.id", ondelete="CASCADE"), nullable=False),
        sa.Column("asha_id", sa.Integer(), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("visit_date", sa.DateTime(), nullable=False),
        sa.Column("captured_at", sa.DateTime(), nullable=True),
        sa.Column("synced_at", sa.DateTime(), nullable=False),
        sa.Column("weeks", sa.Integer(), nullable=True),
        sa.Column("bp_sys", sa.Integer(), nullable=True),
        sa.Column("bp_dia", sa.Integer(), nullable=True),
        sa.Column("hb", sa.Float(), nullable=True),
        sa.Column("symptoms", sa.JSON(), nullable=False),
        sa.Column("entered_via", sa.String(10), nullable=False, server_default="app"),
        sa.Column("readback_confirmed", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("assisted", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("risk_level", sa.String(10), nullable=False),
        sa.Column("risk_score", sa.Integer(), nullable=False),
        sa.Column("confidence", sa.Integer(), nullable=False),
        sa.Column("uncertain", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("critical", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("reasons", sa.JSON(), nullable=False),
        sa.Column("advice", sa.String(30), nullable=False, server_default="routine"),
        sa.Column("engine_version", sa.String(20), nullable=False, server_default=""),
    )
    op.create_index("ix_visits_client_uuid", "visits", ["client_uuid"], unique=True)
    op.create_index("ix_visits_woman_id", "visits", ["woman_id"])

    op.create_table(
        "referrals",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("visit_id", sa.Integer(), sa.ForeignKey("visits.id", ondelete="CASCADE"), nullable=False, unique=True),
        sa.Column("woman_id", sa.Integer(), sa.ForeignKey("women.id", ondelete="CASCADE"), nullable=False),
        sa.Column("phc_id", sa.Integer(), sa.ForeignKey("phcs.id"), nullable=False),
        sa.Column("status", sa.String(12), nullable=False, server_default="pending"),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("due_at", sa.DateTime(), nullable=False),
        sa.Column("escalated_at", sa.DateTime(), nullable=True),
        sa.Column("decided_at", sa.DateTime(), nullable=True),
        sa.Column("decided_by_id", sa.Integer(), sa.ForeignKey("users.id"), nullable=True),
        sa.Column("decision_note", sa.Text(), nullable=False, server_default=""),
        sa.Column("external_ref", sa.String(60), nullable=True),
        sa.Column("outcome", sa.String(24), nullable=True),
        sa.Column("outcome_note", sa.Text(), nullable=False, server_default=""),
        sa.Column("outcome_at", sa.DateTime(), nullable=True),
        sa.Column("outcome_by_id", sa.Integer(), sa.ForeignKey("users.id"), nullable=True),
    )
    op.create_index("ix_referrals_woman_id", "referrals", ["woman_id"])
    op.create_index("ix_referrals_phc_id", "referrals", ["phc_id"])

    op.create_table(
        "consent_records",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("subject_hash", sa.String(40), nullable=False),
        sa.Column("event", sa.String(12), nullable=False),
        sa.Column("method", sa.String(20), nullable=False, server_default=""),
        sa.Column("language", sa.String(4), nullable=False, server_default=""),
        sa.Column("read_back_confirmed", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("recorded_by_id", sa.Integer(), sa.ForeignKey("users.id"), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
    )
    op.create_index("ix_consent_records_subject_hash", "consent_records", ["subject_hash"])

    op.create_table(
        "sms_outbox",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("to_enc", sa.Text(), nullable=False),
        sa.Column("to_masked", sa.String(20), nullable=False),
        sa.Column("body", sa.Text(), nullable=False),
        sa.Column("purpose", sa.String(30), nullable=False),
        sa.Column("subject_hash", sa.String(40), nullable=True),
        sa.Column("status", sa.String(10), nullable=False, server_default="queued"),
        sa.Column("attempts", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("provider_ref", sa.String(80), nullable=True),
        sa.Column("last_error", sa.String(200), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("sent_at", sa.DateTime(), nullable=True),
    )
    op.create_index("ix_sms_outbox_subject_hash", "sms_outbox", ["subject_hash"])

    op.create_table(
        "audit_log",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("ts", sa.DateTime(), nullable=False),
        sa.Column("actor_id", sa.Integer(), nullable=True),
        sa.Column("actor_role", sa.String(20), nullable=False, server_default="system"),
        sa.Column("action", sa.String(40), nullable=False),
        sa.Column("entity", sa.String(30), nullable=False, server_default=""),
        sa.Column("entity_ref", sa.String(40), nullable=False, server_default=""),
        sa.Column("details", sa.JSON(), nullable=False),
        sa.Column("prev_hash", sa.String(64), nullable=False, server_default=""),
        sa.Column("hash", sa.String(64), nullable=False, server_default=""),
    )
    op.create_index("ix_audit_log_action", "audit_log", ["action"])


def downgrade() -> None:
    for tbl in ("audit_log", "sms_outbox", "consent_records", "referrals", "visits", "women", "users", "villages", "phcs"):
        op.drop_table(tbl)
