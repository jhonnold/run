"""The runner's corrections to the proposed baseline.

Revision ID: 0009
Revises: 0008
Create Date: 2026-12-02
"""

import sqlalchemy as sa
from alembic import op

revision: str = "0009"
down_revision: str | None = "0008"
branch_labels: str | tuple[str, ...] | None = None
depends_on: str | tuple[str, ...] | None = None


def upgrade() -> None:
    """Create the single-row baseline table. A null column keeps the proposed value."""
    op.create_table(
        "baseline",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("weekly_distance_m", sa.Double, nullable=True),
        sa.Column("runs_per_week", sa.Double, nullable=True),
        sa.Column("longest_run_m", sa.Double, nullable=True),
        sa.Column("easy_pace_s_per_km", sa.Double, nullable=True),
        sa.CheckConstraint("id = 1", name="ck_baseline_single_row"),
    )


def downgrade() -> None:
    """Drop the baseline table."""
    op.drop_table("baseline")
