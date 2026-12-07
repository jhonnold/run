"""The runner's long run limits in the weekly template.

Revision ID: 0031
Revises: 0030
Create Date: 2026-12-06
"""

import sqlalchemy as sa
from alembic import op

revision: str = "0031"
down_revision: str | None = "0030"
branch_labels: str | tuple[str, ...] | None = None
depends_on: str | tuple[str, ...] | None = None


def upgrade() -> None:
    """Add weekly_template.long_run_share_max and weekly_template.long_run_max_m. A template
    before this revision has neither: the default share applies, with no longest long run."""
    with op.batch_alter_table("weekly_template") as batch:
        batch.add_column(sa.Column("long_run_share_max", sa.Double, nullable=True))
        batch.add_column(sa.Column("long_run_max_m", sa.Double, nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("weekly_template") as batch:
        batch.drop_column("long_run_max_m")
        batch.drop_column("long_run_share_max")
