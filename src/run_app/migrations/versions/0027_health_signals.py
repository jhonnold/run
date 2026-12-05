"""Health signals: the daily values from Garmin and each read of them.

Revision ID: 0027
Revises: 0026
Create Date: 2026-12-04
"""

import sqlalchemy as sa
from alembic import op

revision: str = "0027"
down_revision: str | None = "0026"
branch_labels: str | tuple[str, ...] | None = None
depends_on: str | tuple[str, ...] | None = None


def upgrade() -> None:
    """Create the health_signal_value and health_signal_sync tables."""
    op.create_table(
        "health_signal_value",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("day", sa.Date, nullable=False),
        sa.Column("signal", sa.Text, nullable=False),
        sa.Column("value", sa.Double, nullable=False),
        sa.Column("fetched_at", sa.DateTime, nullable=False),
        sa.UniqueConstraint("day", "signal", name="uq_health_signal_value_day_signal"),
    )
    op.create_table(
        "health_signal_sync",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("started_at", sa.DateTime, nullable=False),
        sa.Column("finished_at", sa.DateTime, nullable=False),
        sa.Column("error", sa.Text, nullable=True),
    )


def downgrade() -> None:
    """Drop the health signal tables."""
    op.drop_table("health_signal_sync")
    op.drop_table("health_signal_value")
