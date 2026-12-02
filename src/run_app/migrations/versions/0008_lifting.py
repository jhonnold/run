"""The home gym gear and the exercise list.

Revision ID: 0008
Revises: 0007
Create Date: 2026-12-02
"""

import sqlalchemy as sa
from alembic import op

revision: str = "0008"
down_revision: str | None = "0007"
branch_labels: str | tuple[str, ...] | None = None
depends_on: str | tuple[str, ...] | None = None


def upgrade() -> None:
    """Create the single-row home_gym and exercise_list tables."""
    op.create_table(
        "home_gym",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("gear", sa.JSON, nullable=False),
        sa.Column("custom_gear", sa.JSON, nullable=False),
        sa.CheckConstraint("id = 1", name="ck_home_gym_single_row"),
    )
    op.create_table(
        "exercise_list",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("approved", sa.JSON, nullable=False),
        sa.CheckConstraint("id = 1", name="ck_exercise_list_single_row"),
    )


def downgrade() -> None:
    """Drop the home_gym and exercise_list tables."""
    op.drop_table("exercise_list")
    op.drop_table("home_gym")
