"""The next week proposal of a weekly review.

Revision ID: 0036
Revises: 0035
Create Date: 2026-12-10
"""

import sqlalchemy as sa
from alembic import op

revision: str = "0036"
down_revision: str | None = "0035"
branch_labels: str | tuple[str, ...] | None = None
depends_on: str | tuple[str, ...] | None = None


def upgrade() -> None:
    """Add next_week."""
    op.create_table(
        "next_week",
        sa.Column("adjustment_id", sa.Integer, sa.ForeignKey("adjustment.id"), primary_key=True),
        sa.Column("plan_id", sa.Integer, sa.ForeignKey("plan.id"), nullable=False),
        sa.Column("starts_on", sa.Date, nullable=False),
        sa.Column("status", sa.Text, nullable=False),
        sa.Column("step", sa.Double, nullable=False),
        sa.Column("change", sa.JSON, nullable=False),
        sa.Column("trend", sa.JSON),
        sa.Column("result", sa.JSON),
        sa.Column("decided_at", sa.DateTime),
    )


def downgrade() -> None:
    op.drop_table("next_week")
