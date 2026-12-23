"""The day that a carried run comes from.

Revision ID: 0038
Revises: 0037
Create Date: 2026-12-23
"""

import sqlalchemy as sa
from alembic import op

revision: str = "0038"
down_revision: str | None = "0037"
branch_labels: str | tuple[str, ...] | None = None
depends_on: str | tuple[str, ...] | None = None


def upgrade() -> None:
    """Add plan_session.carried_from, null for each session before this revision."""
    op.add_column("plan_session", sa.Column("carried_from", sa.Date, nullable=True))


def downgrade() -> None:
    """A carried run keeps its content and its day, and no longer says where it comes from."""
    with op.batch_alter_table("plan_session") as batch:
        batch.drop_column("carried_from")
