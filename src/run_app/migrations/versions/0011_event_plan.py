"""Goal events, plans with skeleton weeks and sessions, and plan builds.

Revision ID: 0011
Revises: 0010
Create Date: 2026-12-04
"""

import sqlalchemy as sa
from alembic import op

revision: str = "0011"
down_revision: str | None = "0010"
branch_labels: str | tuple[str, ...] | None = None
depends_on: str | tuple[str, ...] | None = None


def upgrade() -> None:
    """Create the event, plan, plan_week, plan_session and plan_build tables."""
    op.create_table(
        "event",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("name", sa.Text, nullable=False),
        sa.Column("distance_m", sa.Double, nullable=False),
        sa.Column("run_on", sa.Date, nullable=False),
        sa.Column("goal_s", sa.Double, nullable=False),
        sa.Column("created_at", sa.DateTime, nullable=False),
    )
    op.create_table(
        "plan",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("kind", sa.Text, nullable=False),
        sa.Column("state", sa.Text, nullable=False),
        sa.Column("event_id", sa.Integer, sa.ForeignKey("event.id"), nullable=True),
        sa.Column("starts_on", sa.Date, nullable=False),
        sa.Column("baseline_weekly_m", sa.Double, nullable=False),
        sa.Column("created_at", sa.DateTime, nullable=False),
        sa.Column("approved_at", sa.DateTime, nullable=True),
    )
    op.create_table(
        "plan_week",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("plan_id", sa.Integer, sa.ForeignKey("plan.id"), nullable=False),
        sa.Column("number", sa.Integer, nullable=False),
        sa.Column("starts_on", sa.Date, nullable=False),
        sa.Column("phase", sa.Text, nullable=False),
        sa.Column("volume_m", sa.Double, nullable=False),
        sa.Column("long_run_m", sa.Double, nullable=False),
        sa.UniqueConstraint("plan_id", "number", name="uq_plan_week_plan_id_number"),
    )
    op.create_table(
        "plan_session",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("plan_id", sa.Integer, sa.ForeignKey("plan.id"), nullable=False),
        sa.Column("week_id", sa.Integer, sa.ForeignKey("plan_week.id"), nullable=False),
        sa.Column("on_date", sa.Date, nullable=False),
        sa.Column("kind", sa.Text, nullable=False),
        sa.Column("run_type", sa.Text, nullable=False),
        sa.Column("distance_m", sa.Double, nullable=False),
        sa.Column("pace_zone", sa.Text, nullable=False),
        sa.Column("description", sa.Text, nullable=False),
        sa.Column("state", sa.Text, nullable=False),
    )
    op.create_index("ix_plan_session_plan_id_on_date", "plan_session", ["plan_id", "on_date"])
    op.create_table(
        "plan_build",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("event_id", sa.Integer, sa.ForeignKey("event.id"), nullable=False),
        sa.Column("state", sa.Text, nullable=False),
        sa.Column("tries", sa.Integer, nullable=False),
        sa.Column("failures", sa.JSON, nullable=False),
        sa.Column("error", sa.Text, nullable=True),
        sa.Column("plan_id", sa.Integer, sa.ForeignKey("plan.id"), nullable=True),
        sa.Column("started_at", sa.DateTime, nullable=False),
        sa.Column("finished_at", sa.DateTime, nullable=True),
    )


def downgrade() -> None:
    """Drop the plan tables."""
    op.drop_table("plan_build")
    op.drop_index("ix_plan_session_plan_id_on_date", table_name="plan_session")
    op.drop_table("plan_session")
    op.drop_table("plan_week")
    op.drop_table("plan")
    op.drop_table("event")
