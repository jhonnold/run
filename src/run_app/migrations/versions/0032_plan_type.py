"""The plan type of a plan and of a plan build.

Revision ID: 0032
Revises: 0031
Create Date: 2026-12-06
"""

import sqlalchemy as sa
from alembic import op

revision: str = "0032"
down_revision: str | None = "0031"
branch_labels: str | tuple[str, ...] | None = None
depends_on: str | tuple[str, ...] | None = None


def upgrade() -> None:
    """Add plan.plan_type and plan_build.plan_type. A plan or a build before this revision has
    none, so it keeps the default limits."""
    with op.batch_alter_table("plan") as batch:
        batch.add_column(sa.Column("plan_type", sa.Text, nullable=True))
    with op.batch_alter_table("plan_build") as batch:
        batch.add_column(sa.Column("plan_type", sa.Text, nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("plan_build") as batch:
        batch.drop_column("plan_type")
    with op.batch_alter_table("plan") as batch:
        batch.drop_column("plan_type")
