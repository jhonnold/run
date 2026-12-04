"""Hevy: the API key, the exercise templates and the routine of each lifting session slot.

Revision ID: 0018
Revises: 0017
Create Date: 2026-12-04
"""

import sqlalchemy as sa
from alembic import op

revision: str = "0018"
down_revision: str | None = "0017"
branch_labels: str | tuple[str, ...] | None = None
depends_on: str | tuple[str, ...] | None = None


def upgrade() -> None:
    """Add the one Hevy key, the template of each exercise, and the routine of each slot."""
    op.create_table(
        "hevy_connection",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("api_key", sa.Text, nullable=False),
        sa.Column("user_id", sa.Text, nullable=False),
        sa.Column("folder_id", sa.Integer, nullable=True),
        sa.Column("connected_at", sa.DateTime, nullable=False),
        sa.CheckConstraint("id = 1", name="ck_hevy_connection_single_row"),
    )
    op.create_table(
        "hevy_exercise_template",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("exercise", sa.Text, nullable=False),
        sa.Column("template_id", sa.Text, nullable=False),
        sa.Column("title", sa.Text, nullable=False),
        sa.Column("custom", sa.Boolean, nullable=False),
        sa.UniqueConstraint("exercise", name="uq_hevy_exercise_template_exercise"),
    )
    op.create_table(
        "hevy_routine",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("on_date", sa.Date, nullable=False),
        sa.Column("slot", sa.Integer, nullable=False),
        sa.Column("routine_id", sa.Text, nullable=True),
        sa.Column("title", sa.Text, nullable=False),
        sa.Column("state", sa.Text, nullable=False),
        sa.Column("draft", sa.JSON, nullable=True),
        sa.Column("sent_at", sa.DateTime, nullable=True),
        sa.Column("error", sa.Text, nullable=True),
        sa.Column("retry_at", sa.DateTime, nullable=True),
        sa.UniqueConstraint("on_date", "slot", name="uq_hevy_routine_on_date_slot"),
        sa.UniqueConstraint("routine_id", name="uq_hevy_routine_routine_id"),
    )


def downgrade() -> None:
    """Drop the Hevy tables. The routines stay in Hevy."""
    op.drop_table("hevy_routine")
    op.drop_table("hevy_exercise_template")
    op.drop_table("hevy_connection")
