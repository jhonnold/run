"""Heart rate zones of each sport, from Garmin.

Revision ID: 0006
Revises: 0005
Create Date: 2026-11-29
"""

import sqlalchemy as sa
from alembic import op

revision: str = "0006"
down_revision: str | None = "0005"
branch_labels: str | tuple[str, ...] | None = None
depends_on: str | tuple[str, ...] | None = None


def upgrade() -> None:
    """Create the heart_rate_zones table."""
    op.create_table(
        "heart_rate_zones",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("sport", sa.String, nullable=False, unique=True),
        sa.Column("fetched_at", sa.DateTime, nullable=False),
        sa.Column("zone1_floor_bpm", sa.Integer, nullable=False),
        sa.Column("zone2_floor_bpm", sa.Integer, nullable=False),
        sa.Column("zone3_floor_bpm", sa.Integer, nullable=False),
        sa.Column("zone4_floor_bpm", sa.Integer, nullable=False),
        sa.Column("zone5_floor_bpm", sa.Integer, nullable=False),
        sa.Column("max_hr", sa.Integer, nullable=True),
    )


def downgrade() -> None:
    """Drop the heart_rate_zones table."""
    op.drop_table("heart_rate_zones")
