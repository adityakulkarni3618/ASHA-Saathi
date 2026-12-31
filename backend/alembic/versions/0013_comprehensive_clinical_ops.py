"""Add expanded maternal/newborn vitals, birth preparedness, missed-visit reasons, transport status, and sync diagnostics.

Revision ID: 0013_comprehensive_clinical_ops
Revises: 0012_phc_duty_and_advice
Create Date: 2026-12-31
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "0013_comprehensive_clinical_ops"
down_revision: Union[str, None] = "0012_phc_duty_and_advice"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("women", sa.Column("edd_date", sa.DateTime(), nullable=True))
    op.add_column("women", sa.Column("missed_reason", sa.String(length=30), nullable=True))
    op.add_column("women", sa.Column("missed_at", sa.DateTime(), nullable=True))
    op.add_column("women", sa.Column("birth_plan", sa.JSON(), nullable=True))

    op.add_column("visits", sa.Column("temp_c", sa.Float(), nullable=True))
    op.add_column("visits", sa.Column("pulse", sa.Integer(), nullable=True))
    op.add_column("visits", sa.Column("spo2", sa.Integer(), nullable=True))
    op.add_column("visits", sa.Column("urine_protein", sa.String(length=10), nullable=True))
    op.add_column("visits", sa.Column("baby_temp_c", sa.Float(), nullable=True))
    op.add_column("visits", sa.Column("baby_resp_rate", sa.Integer(), nullable=True))
    op.add_column("visits", sa.Column("kmc_started", sa.Boolean(), nullable=False, server_default=sa.false()))
    op.add_column("visits", sa.Column("jaundice_seen", sa.Boolean(), nullable=False, server_default=sa.false()))
    op.add_column("visits", sa.Column("attachment_b64", sa.Text(), nullable=True))

    op.add_column("referrals", sa.Column("transport_status", sa.String(length=20), nullable=False, server_default="none"))
    op.add_column("referrals", sa.Column("transport_updated_at", sa.DateTime(), nullable=True))
    op.add_column("referrals", sa.Column("ambulance_ref", sa.String(length=80), nullable=True))

    op.create_table(
        "sync_logs",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("ts", sa.DateTime(), nullable=False),
        sa.Column("user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
        sa.Column("total_ops", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("ok_ops", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("dup_ops", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("failed_ops", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("first_error", sa.String(length=120), nullable=True),
    )
    op.create_index("ix_sync_logs_ts", "sync_logs", ["ts"])
    op.create_index("ix_sync_logs_user_id", "sync_logs", ["user_id"])


def downgrade() -> None:
    op.drop_index("ix_sync_logs_user_id", table_name="sync_logs")
    op.drop_index("ix_sync_logs_ts", table_name="sync_logs")
    op.drop_table("sync_logs")

    op.drop_column("referrals", "ambulance_ref")
    op.drop_column("referrals", "transport_updated_at")
    op.drop_column("referrals", "transport_status")

    op.drop_column("visits", "attachment_b64")
    op.drop_column("visits", "jaundice_seen")
    op.drop_column("visits", "kmc_started")
    op.drop_column("visits", "baby_resp_rate")
    op.drop_column("visits", "baby_temp_c")
    op.drop_column("visits", "urine_protein")
    op.drop_column("visits", "spo2")
    op.drop_column("visits", "pulse")
    op.drop_column("visits", "temp_c")

    op.drop_column("women", "birth_plan")
    op.drop_column("women", "missed_at")
    op.drop_column("women", "missed_reason")
    op.drop_column("women", "edd_date")
