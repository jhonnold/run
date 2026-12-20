"""The best efforts of each run and the day on which a week of the Records page starts.

Revision ID: 0037
Revises: 0036
Create Date: 2026-12-20
"""

import sqlalchemy as sa
from alembic import op

revision: str = "0037"
down_revision: str | None = "0036"
branch_labels: str | tuple[str, ...] | None = None
depends_on: str | tuple[str, ...] | None = None


def upgrade() -> None:
    """Add best_effort_scan, best_effort and week_start."""
    op.create_table(
        "best_effort_scan",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("garmin_id", sa.BigInteger, nullable=False, unique=True),
        sa.Column("scanned_at", sa.DateTime, nullable=False),
    )
    op.create_table(
        "best_effort",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("garmin_id", sa.BigInteger, nullable=False),
        sa.Column("distance", sa.Text, nullable=False),
        sa.Column("elapsed_s", sa.Double, nullable=False),
        sa.Column("excluded", sa.Boolean, nullable=False, server_default=sa.false()),
        sa.UniqueConstraint("garmin_id", "distance"),
    )
    op.create_table(
        "week_start",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("day", sa.Text, nullable=False),
        sa.CheckConstraint("id = 1", name="ck_week_start_single_row"),
    )


def downgrade() -> None:
    op.drop_table("week_start")
    op.drop_table("best_effort")
    op.drop_table("best_effort_scan")
