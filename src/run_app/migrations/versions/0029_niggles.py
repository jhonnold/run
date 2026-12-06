"""Niggles: the niggle table, the niggle of an adjustment, and the exercises a niggle took out.

Revision ID: 0029
Revises: 0028
Create Date: 2026-12-05
"""

import sqlalchemy as sa
from alembic import op

revision: str = "0029"
down_revision: str | None = "0028"
branch_labels: str | tuple[str, ...] | None = None
depends_on: str | tuple[str, ...] | None = None

_PARTS = "'foot', 'ankle', 'achilles', 'calf', 'shin', 'knee', 'hamstring', 'quad', 'hip', 'back'"


def upgrade() -> None:
    """A niggle is open until `resolved_on`. `adjustment.niggle_id` marks its rule changes: not a
    foreign key, as `disruption_id`."""
    op.create_table(
        "niggle",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("body_part", sa.Text, nullable=False),
        sa.Column("side", sa.Text, nullable=False),
        sa.Column("severity", sa.Integer, nullable=False),
        sa.Column("starts_on", sa.Date, nullable=False),
        sa.Column("resolved_on", sa.Date, nullable=True),
        sa.Column("created_at", sa.DateTime, nullable=False),
        sa.Column("updated_at", sa.DateTime, nullable=False),
        sa.CheckConstraint(f"body_part IN ({_PARTS})", name="ck_niggle_body_part"),
        sa.CheckConstraint("side IN ('left', 'right', 'both')", name="ck_niggle_side"),
        sa.CheckConstraint("severity BETWEEN 1 AND 10", name="ck_niggle_severity"),
    )
    op.add_column("adjustment", sa.Column("niggle_id", sa.Integer, nullable=True))
    op.add_column(
        "plan_session",
        sa.Column("ruled_out", sa.JSON, nullable=False, server_default=sa.text("'[]'")),
    )
    op.add_column("plan_session", sa.Column("uncapped_m", sa.Double, nullable=True))
    op.add_column("plan_session", sa.Column("uncapped_zone", sa.Text, nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("plan_session") as batch:
        batch.drop_column("ruled_out")
        batch.drop_column("uncapped_m")
        batch.drop_column("uncapped_zone")
    with op.batch_alter_table("adjustment") as batch:
        batch.drop_column("niggle_id")
    op.drop_table("niggle")
