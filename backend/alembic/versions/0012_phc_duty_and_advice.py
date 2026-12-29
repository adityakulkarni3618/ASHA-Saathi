"""Add PHC officer duty status and custom quick-advice templates.

Revision ID: 0012_phc_duty_and_advice
Revises: 0011_phc_ops_fru
Create Date: 2026-12-29
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "0012_phc_duty_and_advice"
down_revision: Union[str, None] = "0011_phc_ops_fru"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("phcs", sa.Column("duty_status", sa.String(length=20), nullable=False, server_default="on_duty"))
    op.add_column("phcs", sa.Column("duty_note", sa.String(length=200), nullable=False, server_default=""))
    op.add_column("phcs", sa.Column("custom_advice", sa.JSON(), nullable=False, server_default="[]"))


def downgrade() -> None:
    op.drop_column("phcs", "custom_advice")
    op.drop_column("phcs", "duty_note")
    op.drop_column("phcs", "duty_status")
