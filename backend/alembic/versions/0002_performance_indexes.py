"""Add query performance indexes for district-scale queue, revisit, and outbox scans.

Revision ID: 0002_perf_indexes
Revises: 0001_initial
Create Date: 2026-12-20
"""
from typing import Sequence, Union

from alembic import op

revision: str = "0002_perf_indexes"
down_revision: Union[str, None] = "0001_initial"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_index("ix_referrals_status_due", "referrals", ["status", "due_at"])
    op.create_index("ix_visits_visit_date", "visits", ["visit_date"])
    op.create_index("ix_sms_outbox_status", "sms_outbox", ["status"])
    op.create_index("ix_women_next_visit_due", "women", ["next_visit_due"])


def downgrade() -> None:
    op.drop_index("ix_women_next_visit_due", table_name="women")
    op.drop_index("ix_sms_outbox_status", table_name="sms_outbox")
    op.drop_index("ix_visits_visit_date", table_name="visits")
    op.drop_index("ix_referrals_status_due", table_name="referrals")
