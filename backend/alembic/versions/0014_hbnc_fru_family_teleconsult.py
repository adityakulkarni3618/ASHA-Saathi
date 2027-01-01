"""Add consented family phone, infant growth/immunisations, FRU pass tokens, and teleconsult URLs.

Revision ID: 0014_hbnc_fru_family_teleconsult
Revises: 0013_comprehensive_clinical_ops
Create Date: 2027-01-01
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "0014_hbnc_fru_family_teleconsult"
down_revision: Union[str, None] = "0013_comprehensive_clinical_ops"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("women", sa.Column("family_phone_enc", sa.Text(), nullable=True))
    op.add_column("women", sa.Column("baby_weights", sa.JSON(), nullable=True))
    op.add_column("women", sa.Column("immunisations", sa.JSON(), nullable=True))

    op.add_column("visits", sa.Column("baby_weight_kg", sa.Float(), nullable=True))
    op.add_column("visits", sa.Column("immunisations_given", sa.JSON(), nullable=True))

    op.add_column("referrals", sa.Column("teleconsult_url", sa.String(length=255), nullable=True))
    op.add_column("referrals", sa.Column("fru_token", sa.String(length=48), nullable=True))
    op.create_index("ix_referrals_fru_token", "referrals", ["fru_token"])


def downgrade() -> None:
    op.drop_index("ix_referrals_fru_token", table_name="referrals")
    op.drop_column("referrals", "fru_token")
    op.drop_column("referrals", "teleconsult_url")

    op.drop_column("visits", "immunisations_given")
    op.drop_column("visits", "baby_weight_kg")

    op.drop_column("women", "immunisations")
    op.drop_column("women", "baby_weights")
    op.drop_column("women", "family_phone_enc")
