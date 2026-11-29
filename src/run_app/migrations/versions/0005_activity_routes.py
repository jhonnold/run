"""Route thumbnails of run activities, taken from their activity files.

Revision ID: 0005
Revises: 0004
Create Date: 2026-11-29
"""

import sqlalchemy as sa
from alembic import op

revision: str = "0005"
down_revision: str | None = "0004"
branch_labels: str | tuple[str, ...] | None = None
depends_on: str | tuple[str, ...] | None = None


def upgrade() -> None:
    """Create the activity_route table."""
    op.create_table(
        "activity_route",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("garmin_id", sa.BigInteger, nullable=False, unique=True),
        sa.Column("computed_at", sa.DateTime, nullable=False),
        sa.Column("points", sa.JSON, nullable=True),
    )


def downgrade() -> None:
    """Drop the activity_route table."""
    op.drop_table("activity_route")
