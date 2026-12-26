"""Add invite_codes table for PHC Admin Invite-Code worker onboarding.

Revision ID: 0006_invite_codes
Revises: 0005_delivery_outcome
Create Date: 2026-12-25
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "0006_invite_codes"
down_revision: Union[str, None] = "0005_delivery_outcome"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "invite_codes",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("code_hash", sa.String(64), nullable=False),
        sa.Column("code_hint", sa.String(12), nullable=False),
        sa.Column("role", sa.String(20), nullable=False, server_default="asha"),
        sa.Column("phc_id", sa.Integer(), sa.ForeignKey("phcs.id"), nullable=False),
        sa.Column("created_by_id", sa.Integer(), sa.ForeignKey("users.id"), nullable=True),
        sa.Column("used_by_id", sa.Integer(), sa.ForeignKey("users.id"), nullable=True),
        sa.Column("used_at", sa.DateTime(), nullable=True),
        sa.Column("expires_at", sa.DateTime(), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
    )
    op.create_index("ix_invite_codes_code_hash", "invite_codes", ["code_hash"], unique=True)
    op.create_index("ix_invite_codes_phc_id", "invite_codes", ["phc_id"], unique=False)


def downgrade() -> None:
    op.drop_index("ix_invite_codes_phc_id", table_name="invite_codes")
    op.drop_index("ix_invite_codes_code_hash", table_name="invite_codes")
    op.drop_table("invite_codes")
