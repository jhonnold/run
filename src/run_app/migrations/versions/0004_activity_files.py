"""Activity files downloaded from Garmin.

Revision ID: 0004
Revises: 0003
Create Date: 2026-11-29
"""

import sqlalchemy as sa
from alembic import op

revision: str = "0004"
down_revision: str | None = "0003"
branch_labels: str | tuple[str, ...] | None = None
depends_on: str | tuple[str, ...] | None = None


def upgrade() -> None:
    """Create the activity_file table."""
    op.create_table(
        "activity_file",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("garmin_id", sa.BigInteger, nullable=False, unique=True),
        sa.Column("fetched_at", sa.DateTime, nullable=False),
        sa.Column("content", sa.LargeBinary, nullable=True),
    )


def downgrade() -> None:
    """Drop the activity_file table."""
    op.drop_table("activity_file")
