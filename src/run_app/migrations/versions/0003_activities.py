"""Activities, raw Garmin responses and sync attempts.

Revision ID: 0003
Revises: 0002
Create Date: 2026-11-29
"""

import sqlalchemy as sa
from alembic import op

revision: str = "0003"
down_revision: str | None = "0002"
branch_labels: str | tuple[str, ...] | None = None
depends_on: str | tuple[str, ...] | None = None


def upgrade() -> None:
    """Create the activity, garmin_response and garmin_sync tables."""
    op.create_table(
        "activity",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("garmin_id", sa.BigInteger, nullable=False, unique=True),
        sa.Column("type", sa.Text, nullable=False),
        sa.Column("name", sa.Text, nullable=False),
        sa.Column("started_at_local", sa.DateTime, nullable=False),
        sa.Column("started_at_utc", sa.DateTime, nullable=False),
        sa.Column("duration_s", sa.Double, nullable=False),
        sa.Column("distance_m", sa.Double, nullable=True),
        sa.Column("average_hr", sa.Integer, nullable=True),
    )
    op.create_table(
        "garmin_response",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("endpoint", sa.Text, nullable=False),
        sa.Column("fetched_at", sa.DateTime, nullable=False),
        sa.Column("body", sa.Text, nullable=False),
    )
    op.create_table(
        "garmin_sync",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("started_at", sa.DateTime, nullable=False),
        sa.Column("finished_at", sa.DateTime, nullable=False),
        sa.Column("error", sa.Text, nullable=True),
    )


def downgrade() -> None:
    """Drop the three tables."""
    op.drop_table("garmin_sync")
    op.drop_table("garmin_response")
    op.drop_table("activity")
