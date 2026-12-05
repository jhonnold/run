"""Major adjustments: the week changes and rules of a waiting proposal, and the runner's notes.

Revision ID: 0022
Revises: 0021
Create Date: 2026-12-04
"""

import sqlalchemy as sa
from alembic import op

revision: str = "0022"
down_revision: str | None = "0021"
branch_labels: str | tuple[str, ...] | None = None
depends_on: str | tuple[str, ...] | None = None


def upgrade() -> None:
    """Add the columns of a major adjustment. The rows from before have none."""
    op.add_column("adjustment", sa.Column("weeks", sa.JSON, nullable=True))
    op.add_column("adjustment", sa.Column("rules", sa.JSON, nullable=True))
    op.add_column("adjustment", sa.Column("note", sa.Text, nullable=True))
    op.add_column("adjustment", sa.Column("follows_id", sa.Integer, nullable=True))
    op.add_column("adjustment", sa.Column("reject_note", sa.Text, nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("adjustment") as batch:
        batch.drop_column("reject_note")
        batch.drop_column("follows_id")
        batch.drop_column("note")
        batch.drop_column("rules")
        batch.drop_column("weeks")
