"""Add Postnatal Care (PNC 42-day) visit fields and delivery_date.

Revision ID: 0003_pnc_mode
Revises: 0002_perf_indexes
Create Date: 2026-12-23
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "0003_pnc_mode"
down_revision: Union[str, None] = "0002_perf_indexes"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("women", sa.Column("delivery_date", sa.DateTime(), nullable=True))
    op.add_column("visits", sa.Column("visit_type", sa.String(8), nullable=False, server_default="anc"))
    op.add_column("visits", sa.Column("postpartum_days", sa.Integer(), nullable=True))


def downgrade() -> None:
    op.drop_column("visits", "postpartum_days")
    op.drop_column("visits", "visit_type")
    op.drop_column("women", "delivery_date")
