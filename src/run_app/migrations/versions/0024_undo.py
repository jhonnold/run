"""Undo: the adjustment that an undo row puts back.

Revision ID: 0024
Revises: 0022
Create Date: 2026-12-05
"""

import sqlalchemy as sa
from alembic import op

revision: str = "0024"
down_revision: str | None = "0022"
branch_labels: str | tuple[str, ...] | None = None
depends_on: str | tuple[str, ...] | None = None


def upgrade() -> None:
    """The rows from before undo nothing."""
    op.add_column("adjustment", sa.Column("undoes_id", sa.Integer, nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("adjustment") as batch:
        batch.drop_column("undoes_id")
