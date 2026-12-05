"""The plan that a weekly review rolled a maintenance plan from.

Revision ID: 0026
Revises: 0025
Create Date: 2026-12-05
"""

import sqlalchemy as sa
from alembic import op

revision: str = "0026"
down_revision: str | None = "0025"
branch_labels: str | tuple[str, ...] | None = None
depends_on: str | tuple[str, ...] | None = None


def upgrade() -> None:
    """Add plan.rolled_from_id: a roll copies the sessions of the old plan to new ids, so a
    disruption's restore can find them. Not a foreign key, as `adjustment.follows_id`. A plan
    rolled before this revision keeps none."""
    with op.batch_alter_table("plan") as batch:
        batch.add_column(sa.Column("rolled_from_id", sa.Integer, nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("plan") as batch:
        batch.drop_column("rolled_from_id")
