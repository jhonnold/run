"""The runner's units and weekly template.

Revision ID: 0007
Revises: 0006
Create Date: 2026-12-01
"""

import sqlalchemy as sa
from alembic import op

revision: str = "0007"
down_revision: str | None = "0006"
branch_labels: str | tuple[str, ...] | None = None
depends_on: str | tuple[str, ...] | None = None


def upgrade() -> None:
    """Create the single-row units and weekly_template tables."""
    op.create_table(
        "units",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("distance_unit", sa.Text, nullable=False),
        sa.Column("weight_unit", sa.Text, nullable=False),
        sa.CheckConstraint("id = 1", name="ck_units_single_row"),
    )
    op.create_table(
        "weekly_template",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("run_days", sa.JSON, nullable=False),
        sa.Column("long_run_day", sa.Text, nullable=False),
        sa.Column("lifting_days", sa.JSON, nullable=False),
        sa.Column("max_session_min", sa.Integer, nullable=False),
        sa.Column("max_long_run_min", sa.Integer, nullable=False),
        sa.CheckConstraint("id = 1", name="ck_weekly_template_single_row"),
    )


def downgrade() -> None:
    """Drop the units and weekly_template tables."""
    op.drop_table("weekly_template")
    op.drop_table("units")
