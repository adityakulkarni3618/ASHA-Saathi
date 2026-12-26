"""Add user token_version for session revocation and SMS next_retry_at for backoff.

Revision ID: 0008_scale_revocation_backoff
Revises: 0007_visit_notes
Create Date: 2026-12-26
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "0008_scale_revocation_backoff"
down_revision: Union[str, None] = "0007_visit_notes"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("users", sa.Column("token_version", sa.Integer(), nullable=False, server_default="1"))
    op.add_column("sms_outbox", sa.Column("next_retry_at", sa.DateTime(), nullable=True))
    op.create_index("ix_sms_outbox_next_retry_at", "sms_outbox", ["next_retry_at"], unique=False)


def downgrade() -> None:
    op.drop_index("ix_sms_outbox_next_retry_at", table_name="sms_outbox")
    op.drop_column("sms_outbox", "next_retry_at")
    op.drop_column("users", "token_version")
