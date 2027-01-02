"""Add blood_group column on women for Rh-negative Anti-D alert tracking.

Revision ID: 0015_blood_group_rh
Revises: 0014_hbnc_fru_family_teleconsult
Create Date: 2027-01-02
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "0015_blood_group_rh"
down_revision: Union[str, None] = "0014_hbnc_fru_family_teleconsult"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("women", sa.Column("blood_group", sa.String(length=8), nullable=True))


def downgrade() -> None:
    op.drop_column("women", "blood_group")
