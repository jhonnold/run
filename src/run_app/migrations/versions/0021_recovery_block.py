"""Recovery blocks: the minutes of a mobility session, the run that finished the goal event of a
block, and the block length that Settings selects.

Revision ID: 0021
Revises: 0020
Create Date: 2026-12-04
"""

import sqlalchemy as sa
from alembic import op

revision: str = "0021"
down_revision: str | None = "0020"
branch_labels: str | tuple[str, ...] | None = None
depends_on: str | tuple[str, ...] | None = None

_RECOVERY_PLANS = "(SELECT id FROM plan WHERE kind = 'recovery')"


def upgrade() -> None:
    """Add `plan_session.minutes`, `plan.garmin_id` and the recovery_length table."""
    with op.batch_alter_table("plan_session") as batch:
        batch.add_column(sa.Column("minutes", sa.Integer, nullable=True))
    with op.batch_alter_table("plan") as batch:
        batch.add_column(sa.Column("garmin_id", sa.BigInteger, nullable=True))
    op.create_table(
        "recovery_length",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("length", sa.Text, nullable=False),
        sa.CheckConstraint("id = 1", name="ck_recovery_length_single_row"),
    )


def downgrade() -> None:
    """Delete the recovery blocks with their mobility sessions, which the old code cannot load,
    then drop the new columns and the table. A build that followed a block keeps no base plan."""
    op.execute(f"UPDATE plan_build SET base_plan_id = NULL WHERE base_plan_id IN {_RECOVERY_PLANS}")  # noqa: S608 - fixed text
    for table in ("plan_session", "plan_week"):
        op.execute(f"DELETE FROM {table} WHERE plan_id IN {_RECOVERY_PLANS}")  # noqa: S608 - fixed table names
    op.execute("DELETE FROM plan WHERE kind = 'recovery'")
    op.drop_table("recovery_length")
    with op.batch_alter_table("plan") as batch:
        batch.drop_column("garmin_id")
    with op.batch_alter_table("plan_session") as batch:
        batch.drop_column("minutes")
