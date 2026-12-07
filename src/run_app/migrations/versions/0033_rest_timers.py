"""The rest timer between sets of each planned exercise, and the runner's rest timers.

Revision ID: 0033
Revises: 0032
Create Date: 2026-12-07
"""

import sqlalchemy as sa
from alembic import op

revision: str = "0033"
down_revision: str | None = "0032"
branch_labels: str | tuple[str, ...] | None = None
depends_on: str | tuple[str, ...] | None = None


def upgrade() -> None:
    """Add plan_exercise.rest_s, 60 seconds for the exercises before this revision, and the
    rest_timers table."""
    with op.batch_alter_table("plan_exercise") as batch:
        batch.add_column(sa.Column("rest_s", sa.Integer, nullable=False, server_default="60"))
    op.create_table(
        "rest_timers",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("legs_s", sa.Integer, nullable=False),
        sa.Column("core_s", sa.Integer, nullable=False),
        sa.Column("upper_s", sa.Integer, nullable=False),
        sa.CheckConstraint("id = 1", name="ck_rest_timers_single_row"),
    )


def downgrade() -> None:
    op.drop_table("rest_timers")
    with op.batch_alter_table("plan_exercise") as batch:
        batch.drop_column("rest_s")
