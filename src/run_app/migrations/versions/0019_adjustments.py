"""Adjustments: the log of each change to the active plan after a trigger, with its tries.

Revision ID: 0019
Revises: 0017
Create Date: 2026-12-04
"""

import sqlalchemy as sa
from alembic import op

revision: str = "0019"
down_revision: str | None = "0018"
branch_labels: str | tuple[str, ...] | None = None
depends_on: str | tuple[str, ...] | None = None


def upgrade() -> None:
    """Add the table adjustment. `trigger_key` names the cause of a trigger, so that each cause
    starts one adjustment at most. SQLite treats NULLs as distinct, so the adjustments with no
    cause do not collide."""
    op.create_table(
        "adjustment",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("at", sa.DateTime, nullable=False),
        sa.Column("plan_id", sa.Integer, sa.ForeignKey("plan.id"), nullable=False),
        sa.Column("trigger", sa.Text, nullable=False),
        sa.Column("trigger_key", sa.Text, nullable=True),
        sa.Column("trigger_on", sa.Date, nullable=True),
        sa.Column("trigger_run_type", sa.Text, nullable=True),
        sa.Column("kind", sa.Text, nullable=True),
        sa.Column("status", sa.Text, nullable=False),
        sa.Column("reason", sa.Text, nullable=False),
        sa.Column("tries", sa.Integer, nullable=False),
        sa.Column("failures", sa.JSON, nullable=False),
        sa.Column("changes", sa.JSON, nullable=False),
        sa.UniqueConstraint("trigger_key", name="uq_adjustment_trigger_key"),
    )


def downgrade() -> None:
    op.drop_table("adjustment")
