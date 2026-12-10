"""The laps of an activity matched to steps by hand.

Revision ID: 0035
Revises: 0034
Create Date: 2026-12-10
"""

import sqlalchemy as sa
from alembic import op

revision: str = "0035"
down_revision: str | None = "0034"
branch_labels: str | tuple[str, ...] | None = None
depends_on: str | tuple[str, ...] | None = None


def upgrade() -> None:
    """Add lap_matching."""
    op.create_table(
        "lap_matching",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("garmin_id", sa.BigInteger, nullable=False, unique=True),
        sa.Column("session_id", sa.Integer, nullable=False),
        sa.Column("steps_key", sa.Text, nullable=False),
        sa.Column("legs", sa.JSON, nullable=False),
    )


def downgrade() -> None:
    op.drop_table("lap_matching")
