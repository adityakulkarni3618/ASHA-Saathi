"""Add optional clinical observation notes to visits.

Revision ID: 0007_visit_notes
Revises: 0006_invite_codes
Create Date: 2026-12-25
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "0007_visit_notes"
down_revision: Union[str, None] = "0006_invite_codes"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("visits", sa.Column("notes", sa.Text(), nullable=False, server_default=""))


def downgrade() -> None:
    op.drop_column("visits", "notes")
