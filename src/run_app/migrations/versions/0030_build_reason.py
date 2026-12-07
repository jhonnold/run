"""Why a plan build started, and the first day of a replan.

Revision ID: 0030
Revises: 0029
Create Date: 2026-12-06
"""

import sqlalchemy as sa
from alembic import op

revision: str = "0030"
down_revision: str | None = "0029"
branch_labels: str | tuple[str, ...] | None = None
depends_on: str | tuple[str, ...] | None = None


def upgrade() -> None:
    """Add plan_build.reason and plan_build.replan_from. A build before this revision keeps
    neither: its reason is unknown, and it is no replan."""
    with op.batch_alter_table("plan_build") as batch:
        batch.add_column(sa.Column("reason", sa.Text, nullable=True))
        batch.add_column(sa.Column("replan_from", sa.Date, nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("plan_build") as batch:
        batch.drop_column("replan_from")
        batch.drop_column("reason")
