"""Add per-PHC dynamic SLA override and FRU/helpline directory fields.

Revision ID: 0011_phc_ops_fru
Revises: 0010_push_subscriptions
Create Date: 2026-12-29
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "0011_phc_ops_fru"
down_revision: Union[str, None] = "0010_push_subscriptions"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("phcs", sa.Column("sla_minutes", sa.Integer(), nullable=True))
    op.add_column("phcs", sa.Column("phc_phone", sa.String(length=24), nullable=False, server_default=""))
    op.add_column("phcs", sa.Column("fru_name", sa.String(length=120), nullable=False, server_default=""))
    op.add_column("phcs", sa.Column("fru_phone", sa.String(length=24), nullable=False, server_default=""))
    op.add_column("phcs", sa.Column("working_hours", sa.String(length=120), nullable=False, server_default="24x7 Labor Room · OPD 09:00–17:00"))
    op.add_column("phcs", sa.Column("blood_bank", sa.Boolean(), nullable=False, server_default=sa.false()))


def downgrade() -> None:
    op.drop_column("phcs", "blood_bank")
    op.drop_column("phcs", "working_hours")
    op.drop_column("phcs", "fru_phone")
    op.drop_column("phcs", "fru_name")
    op.drop_column("phcs", "phc_phone")
    op.drop_column("phcs", "sla_minutes")
