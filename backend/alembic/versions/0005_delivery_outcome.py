"""Add delivery outcome and birth weight tracking to switch women cleanly to HBNC/PNC.

Revision ID: 0005_delivery_outcome
Revises: 0004_preventive_care
Create Date: 2026-12-24
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "0005_delivery_outcome"
down_revision: Union[str, None] = "0004_preventive_care"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("women", sa.Column("delivery_outcome", sa.String(24), nullable=True))
    op.add_column("women", sa.Column("birth_weight_kg", sa.Float(), nullable=True))


def downgrade() -> None:
    op.drop_column("women", "birth_weight_kg")
    op.drop_column("women", "delivery_outcome")
