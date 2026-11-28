"""Garmin connection.

Revision ID: 0002
Revises: 0001
Create Date: 2026-11-28
"""

import sqlalchemy as sa
from alembic import op

revision: str = "0002"
down_revision: str | None = "0001"
branch_labels: str | tuple[str, ...] | None = None
depends_on: str | tuple[str, ...] | None = None


def upgrade() -> None:
    """Create the table that holds the one Garmin Personal API key."""
    op.create_table(
        "garmin_connection",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("api_key", sa.Text, nullable=False),
        sa.Column("expires_on", sa.Date, nullable=False),
        sa.CheckConstraint("id = 1", name="ck_garmin_connection_single_row"),
    )


def downgrade() -> None:
    """Drop the Garmin connection table."""
    op.drop_table("garmin_connection")
