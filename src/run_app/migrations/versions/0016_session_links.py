"""Session links: the Garmin id of the activity linked to each plan session.

Revision ID: 0016
Revises: 0015
Create Date: 2026-12-04
"""

import sqlalchemy as sa
from alembic import op

revision: str = "0016"
down_revision: str | None = "0015"
branch_labels: str | tuple[str, ...] | None = None
depends_on: str | tuple[str, ...] | None = None

_INDEX = "uq_plan_session_plan_id_garmin_id"


def upgrade() -> None:
    """Add plan_session.garmin_id. Within one plan, an activity links to one session at most.

    The column has no foreign key, like activity_file and activity_route. SQLite treats NULLs
    as distinct, so the sessions with no link do not collide.
    """
    op.add_column("plan_session", sa.Column("garmin_id", sa.BigInteger, nullable=True))
    op.create_index(_INDEX, "plan_session", ["plan_id", "garmin_id"], unique=True)


def downgrade() -> None:
    """Plan the sessions in the new states, and the runs and lifts that only a link completed,
    then drop the link. 0015 knew only planned runs and lifts completed by a hand mark."""
    op.execute(
        "UPDATE plan_session SET state = 'planned' "
        "WHERE state IN ('partial', 'missed', 'skipped') "
        "OR (kind = 'run' AND state = 'completed') "
        "OR (kind = 'lift' AND state = 'completed' AND marked_at IS NULL)"
    )
    op.drop_index(_INDEX, table_name="plan_session")
    with op.batch_alter_table("plan_session") as batch:
        batch.drop_column("garmin_id")
