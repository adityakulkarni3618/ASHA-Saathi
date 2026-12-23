"""Add maternal and newborn preventive care fields (Td, IFA, Calcium, birth doses).

Revision ID: 0004_preventive_care
Revises: 0003_pnc_mode
Create Date: 2026-12-23
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "0004_preventive_care"
down_revision: Union[str, None] = "0003_pnc_mode"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("women", sa.Column("td_status", sa.String(20), nullable=True))
    op.add_column("women", sa.Column("ifa_tablets", sa.Integer(), nullable=False, server_default="0"))
    op.add_column("women", sa.Column("birth_doses", sa.JSON(), nullable=True))

    op.add_column("visits", sa.Column("ifa_given", sa.Integer(), nullable=True))
    op.add_column("visits", sa.Column("td_dose", sa.String(12), nullable=True))
    op.add_column("visits", sa.Column("calcium_given", sa.Boolean(), nullable=False, server_default=sa.false()))
    op.add_column("visits", sa.Column("birth_doses_given", sa.JSON(), nullable=True))


def downgrade() -> None:
    op.drop_column("visits", "birth_doses_given")
    op.drop_column("visits", "calcium_given")
    op.drop_column("visits", "td_dose")
    op.drop_column("visits", "ifa_given")

    op.drop_column("women", "birth_doses")
    op.drop_column("women", "ifa_tablets")
    op.drop_column("women", "td_status")
