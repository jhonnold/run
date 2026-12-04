"""Lift profiles: the equipment profile and hand mark of a lifting session, and its rebuilds.

Revision ID: 0013
Revises: 0012
Create Date: 2026-12-04
"""

import sqlalchemy as sa
from alembic import op

revision: str = "0013"
down_revision: str | None = "0012"
branch_labels: str | tuple[str, ...] | None = None
depends_on: str | tuple[str, ...] | None = None


def upgrade() -> None:
    """Add the profile and hand mark columns, give each stored lift the home profile, and add
    lift_rebuild, which counts the calls to Claude."""
    op.add_column("plan_session", sa.Column("profile", sa.Text, nullable=True))
    op.add_column("plan_session", sa.Column("marked_at", sa.DateTime, nullable=True))
    op.add_column("plan_session", sa.Column("marked_min", sa.Integer, nullable=True))
    op.execute("UPDATE plan_session SET profile = 'home' WHERE kind = 'lift'")
    op.create_table(
        "lift_rebuild",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("session_id", sa.Integer, sa.ForeignKey("plan_session.id"), nullable=False),
        sa.Column("tries", sa.Integer, nullable=False),
        sa.Column("at", sa.DateTime, nullable=False),
    )


def downgrade() -> None:
    """Drop the rebuilds, plan the marked lifts again and drop the new columns."""
    op.drop_table("lift_rebuild")
    op.execute("UPDATE plan_session SET state = 'planned' WHERE state = 'completed'")
    with op.batch_alter_table("plan_session") as batch:
        batch.drop_column("marked_min")
        batch.drop_column("marked_at")
        batch.drop_column("profile")
