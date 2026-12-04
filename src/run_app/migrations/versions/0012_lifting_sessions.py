"""Lifting sessions: plan sessions without run columns, their exercises and the lifting load.

Revision ID: 0012
Revises: 0011
Create Date: 2026-12-04
"""

import sqlalchemy as sa
from alembic import op

revision: str = "0012"
down_revision: str | None = "0011"
branch_labels: str | tuple[str, ...] | None = None
depends_on: str | tuple[str, ...] | None = None


def _run_columns(*, nullable: bool) -> None:
    with op.batch_alter_table("plan_session") as batch:
        batch.alter_column("run_type", existing_type=sa.Text(), nullable=nullable)
        batch.alter_column("distance_m", existing_type=sa.Double(), nullable=nullable)
        batch.alter_column("pace_zone", existing_type=sa.Text(), nullable=nullable)


def upgrade() -> None:
    """Let a plan session have no run columns, add plan_exercise and plan_week.lift_sets.

    SQLite cannot alter a column, so the batch copies plan_session into a new table.
    """
    _run_columns(nullable=True)
    op.add_column(
        "plan_week", sa.Column("lift_sets", sa.Integer, nullable=False, server_default="0")
    )
    op.create_table(
        "plan_exercise",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("session_id", sa.Integer, sa.ForeignKey("plan_session.id"), nullable=False),
        sa.Column("position", sa.Integer, nullable=False),
        sa.Column("exercise", sa.Text, nullable=False),
        sa.Column("sets", sa.Integer, nullable=False),
        sa.Column("reps", sa.Integer, nullable=False),
        sa.Column("load_kg", sa.Double, nullable=False),
        sa.UniqueConstraint("session_id", "position", name="uq_plan_exercise_session_id_position"),
    )


def downgrade() -> None:
    """Drop the lifting sessions and their exercises, then restore the run columns."""
    op.drop_table("plan_exercise")
    op.execute("DELETE FROM plan_session WHERE kind = 'lift'")
    with op.batch_alter_table("plan_week") as batch:
        batch.drop_column("lift_sets")
    _run_columns(nullable=False)
