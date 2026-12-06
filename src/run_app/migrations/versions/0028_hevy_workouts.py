"""Hevy workouts: the workouts read from Hevy, the read cursor, and the Hevy link of a lift.

Revision ID: 0028
Revises: 0027
Create Date: 2026-12-05
"""

import sqlalchemy as sa
from alembic import op

revision: str = "0028"
down_revision: str | None = "0027"
branch_labels: str | tuple[str, ...] | None = None
depends_on: str | tuple[str, ...] | None = None


def upgrade() -> None:
    """Create hevy_workout, one row per Hevy workout id. Add the read cursor to
    hevy_connection, and the Hevy link to plan_session, unique within a plan.

    plan_session.hevy_workout_id has no foreign key, like plan_session.garmin_id.
    """
    op.create_table(
        "hevy_workout",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("workout_id", sa.Text, nullable=False),
        sa.Column("routine_id", sa.Text, nullable=True),
        sa.Column("title", sa.Text, nullable=False),
        sa.Column("started_at", sa.DateTime, nullable=False),
        sa.Column("ended_at", sa.DateTime, nullable=False),
        sa.Column("updated_at", sa.DateTime, nullable=False),
        sa.Column("deleted_at", sa.DateTime, nullable=True),
        sa.Column("unplanned_at", sa.DateTime, nullable=True),
        sa.Column("body", sa.Text, nullable=False),
        sa.Column("read_at", sa.DateTime, nullable=False),
        sa.UniqueConstraint("workout_id", name="uq_hevy_workout_workout_id"),
    )
    with op.batch_alter_table("hevy_connection") as batch:
        batch.add_column(sa.Column("workouts_since", sa.DateTime, nullable=True))
        batch.add_column(sa.Column("workouts_read_at", sa.DateTime, nullable=True))
        batch.add_column(sa.Column("workouts_error", sa.Text, nullable=True))
    with op.batch_alter_table("plan_session") as batch:
        batch.add_column(sa.Column("hevy_workout_id", sa.Text, nullable=True))
        batch.add_column(
            sa.Column("hevy_manual_link", sa.Boolean, nullable=False, server_default=sa.false())
        )
        batch.create_index(
            "uq_plan_session_plan_id_hevy_workout_id",
            ["plan_id", "hevy_workout_id"],
            unique=True,
        )


def downgrade() -> None:
    """Drop the Hevy links, the read cursor and the workouts. A lift that only a Hevy workout
    completed stays completed until the next link."""
    with op.batch_alter_table("plan_session") as batch:
        batch.drop_index("uq_plan_session_plan_id_hevy_workout_id")
        batch.drop_column("hevy_manual_link")
        batch.drop_column("hevy_workout_id")
    with op.batch_alter_table("hevy_connection") as batch:
        batch.drop_column("workouts_error")
        batch.drop_column("workouts_read_at")
        batch.drop_column("workouts_since")
    op.drop_table("hevy_workout")
