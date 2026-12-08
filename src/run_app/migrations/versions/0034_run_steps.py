"""The steps of each hard session.

Revision ID: 0034
Revises: 0033
Create Date: 2026-12-08
"""

import sqlalchemy as sa
from alembic import op

revision: str = "0034"
down_revision: str | None = "0033"
branch_labels: str | tuple[str, ...] | None = None
depends_on: str | tuple[str, ...] | None = None


def upgrade() -> None:
    """Add plan_step. The hard sessions before this revision have no steps."""
    op.create_table(
        "plan_step",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("session_id", sa.Integer, sa.ForeignKey("plan_session.id"), nullable=False),
        sa.Column("position", sa.Integer, nullable=False),
        sa.Column("kind", sa.Text, nullable=False),
        sa.Column("distance_m", sa.Double, nullable=False),
        sa.Column("reps", sa.Integer, nullable=False),
        sa.Column("recovery_m", sa.Double, nullable=False),
        sa.UniqueConstraint("session_id", "position", name="uq_plan_step_session_id_position"),
    )


def downgrade() -> None:
    op.drop_table("plan_step")
