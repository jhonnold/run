"""Manual links: the links that the runner set by hand, and the activities that the runner
unplanned.

Revision ID: 0017
Revises: 0016
Create Date: 2026-12-04
"""

import sqlalchemy as sa
from alembic import op

revision: str = "0017"
down_revision: str | None = "0016"
branch_labels: str | tuple[str, ...] | None = None
depends_on: str | tuple[str, ...] | None = None


def upgrade() -> None:
    """Add plan_session.manual_link and the table unplanned_activity, one row per activity.

    unplanned_activity.garmin_id has no foreign key, like plan_session.garmin_id.
    """
    op.add_column(
        "plan_session",
        sa.Column("manual_link", sa.Boolean, nullable=False, server_default=sa.false()),
    )
    op.create_table(
        "unplanned_activity",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("garmin_id", sa.BigInteger, nullable=False),
        sa.Column("at", sa.DateTime, nullable=False),
        sa.UniqueConstraint("garmin_id", name="uq_unplanned_activity_garmin_id"),
    )


def downgrade() -> None:
    """Drop the removals and the manual flag. The manual links stay as automatic links, which
    the next recompute may move."""
    op.drop_table("unplanned_activity")
    with op.batch_alter_table("plan_session") as batch:
        batch.drop_column("manual_link")
