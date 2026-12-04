"""Tune-up races: the extra events that a goal event carries.

Revision ID: 0015
Revises: 0014
Create Date: 2026-12-04
"""

import sqlalchemy as sa
from alembic import op

revision: str = "0015"
down_revision: str | None = "0014"
branch_labels: str | tuple[str, ...] | None = None
depends_on: str | tuple[str, ...] | None = None


def upgrade() -> None:
    """Add the tune_up_race table: at most one tune-up race a day for each event row."""
    op.create_table(
        "tune_up_race",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("event_id", sa.Integer, sa.ForeignKey("event.id"), nullable=False),
        sa.Column("name", sa.Text, nullable=False),
        sa.Column("distance_m", sa.Double, nullable=False),
        sa.Column("run_on", sa.Date, nullable=False),
        sa.UniqueConstraint("event_id", "run_on", name="uq_tune_up_race_event_id_run_on"),
    )


def downgrade() -> None:
    """Drop the tune-up races. The events stay."""
    op.drop_table("tune_up_race")
