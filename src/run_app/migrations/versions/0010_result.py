"""The results of races and time trials, from which the pace zones come.

Revision ID: 0010
Revises: 0009
Create Date: 2026-12-04
"""

import sqlalchemy as sa
from alembic import op

revision: str = "0010"
down_revision: str | None = "0009"
branch_labels: str | tuple[str, ...] | None = None
depends_on: str | tuple[str, ...] | None = None


def upgrade() -> None:
    """Create the result table. A result entered by hand has no Garmin id."""
    op.create_table(
        "result",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("garmin_id", sa.BigInteger, nullable=True, unique=True),
        sa.Column("name", sa.Text, nullable=False),
        sa.Column("distance_m", sa.Double, nullable=False),
        sa.Column("duration_s", sa.Double, nullable=False),
        sa.Column("run_on", sa.Date, nullable=False),
        sa.Column("logged_at", sa.DateTime, nullable=False),
    )


def downgrade() -> None:
    """Drop the result table."""
    op.drop_table("result")
