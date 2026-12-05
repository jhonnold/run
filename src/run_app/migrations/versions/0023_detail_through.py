"""The detail window of each plan: the last plan week with full sessions.

Revision ID: 0023
Revises: 0022
Create Date: 2026-12-04
"""

import sqlalchemy as sa
from alembic import op

revision: str = "0023"
down_revision: str | None = "0022"
branch_labels: str | tuple[str, ...] | None = None
depends_on: str | tuple[str, ...] | None = None


def upgrade() -> None:
    """Add plan.detail_through with the window that each stored plan had: weeks 1 to 2 of an
    event plan and all 4 weeks of a maintenance plan. A recovery block keeps none: every week of
    it has sessions."""
    with op.batch_alter_table("plan") as batch:
        batch.add_column(sa.Column("detail_through", sa.Integer, nullable=True))
    op.execute("UPDATE plan SET detail_through = 2 WHERE kind = 'event'")
    op.execute("UPDATE plan SET detail_through = 4 WHERE kind = 'maintenance'")


def downgrade() -> None:
    with op.batch_alter_table("plan") as batch:
        batch.drop_column("detail_through")
