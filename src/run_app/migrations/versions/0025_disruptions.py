"""Disruptions: the disruption table, and the disruption of an adjustment.

Revision ID: 0025
Revises: 0024
Create Date: 2026-12-05
"""

import sqlalchemy as sa
from alembic import op

revision: str = "0025"
down_revision: str | None = "0024"
branch_labels: str | tuple[str, ...] | None = None
depends_on: str | tuple[str, ...] | None = None


def upgrade() -> None:
    """A sick entry has no end date. `adjustment.disruption_id` marks the rule changes and the
    proposals of a disruption: not a foreign key, so that its log rows outlive a delete."""
    op.create_table(
        "disruption",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("starts_on", sa.Date, nullable=False),
        sa.Column("ends_on", sa.Date, nullable=True),
        sa.Column("mode", sa.Text, nullable=False),
        sa.Column("reason", sa.Text, nullable=False),
        sa.Column("revision", sa.Integer, nullable=False),
        sa.Column("created_at", sa.DateTime, nullable=False),
        sa.Column("updated_at", sa.DateTime, nullable=False),
        sa.CheckConstraint("mode IN ('reduced', 'off', 'sick')", name="ck_disruption_mode"),
    )
    op.add_column("adjustment", sa.Column("disruption_id", sa.Integer, nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("adjustment") as batch:
        batch.drop_column("disruption_id")
    op.drop_table("disruption")
