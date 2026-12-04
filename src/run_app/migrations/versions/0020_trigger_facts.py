"""Trigger facts: what each trigger measured, in SI units, for the adjustment log.

Revision ID: 0020
Revises: 0019
Create Date: 2026-12-04
"""

import sqlalchemy as sa
from alembic import op

revision: str = "0020"
down_revision: str | None = "0019"
branch_labels: str | tuple[str, ...] | None = None
depends_on: str | tuple[str, ...] | None = None


def upgrade() -> None:
    """Add adjustment.trigger_facts. The rows from before have none."""
    op.add_column("adjustment", sa.Column("trigger_facts", sa.JSON, nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("adjustment") as batch:
        batch.drop_column("trigger_facts")
