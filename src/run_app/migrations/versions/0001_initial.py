"""Initial schema.

Revision ID: 0001
Revises:
Create Date: 2026-11-28
"""

revision: str = "0001"
down_revision: str | None = None
branch_labels: str | tuple[str, ...] | None = None
depends_on: str | tuple[str, ...] | None = None


def upgrade() -> None:
    """Create no tables. Alembic adds its version table; later revisions add domain tables."""


def downgrade() -> None:
    """Nothing to drop."""
