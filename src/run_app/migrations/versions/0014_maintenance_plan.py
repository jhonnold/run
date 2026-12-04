"""Maintenance plans: the weekly volume target, and plans and builds with no event.

Revision ID: 0014
Revises: 0013
Create Date: 2026-12-04
"""

import sqlalchemy as sa
from alembic import op

revision: str = "0014"
down_revision: str | None = "0013"
branch_labels: str | tuple[str, ...] | None = None
depends_on: str | tuple[str, ...] | None = None

_BASE_PLAN_FK = "fk_plan_build_base_plan_id_plan"


def upgrade() -> None:
    """Add the maintenance_target table, the target of a plan, and the kind, target and base plan
    of a build, whose event becomes optional. Each stored build is an event build."""
    op.create_table(
        "maintenance_target",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("weekly_m", sa.Double, nullable=False),
        sa.CheckConstraint("id = 1", name="ck_maintenance_target_single_row"),
    )
    op.add_column("plan", sa.Column("weekly_target_m", sa.Double, nullable=True))
    with op.batch_alter_table("plan_build") as batch:
        batch.add_column(sa.Column("kind", sa.Text, nullable=False, server_default="event"))
        batch.alter_column("event_id", existing_type=sa.Integer, nullable=True)
        batch.add_column(sa.Column("weekly_target_m", sa.Double, nullable=True))
        batch.add_column(sa.Column("base_plan_id", sa.Integer, nullable=True))
        batch.create_foreign_key(_BASE_PLAN_FK, "plan", ["base_plan_id"], ["id"])


def downgrade() -> None:
    """Delete the maintenance builds and plans with their sessions, then drop the new columns
    and the target."""
    op.execute("DELETE FROM plan_build WHERE kind = 'maintenance'")
    for table in ("lift_rebuild", "plan_exercise"):
        op.execute(
            f"DELETE FROM {table} WHERE session_id IN (SELECT s.id FROM plan_session s "  # noqa: S608 - fixed table names
            "JOIN plan p ON s.plan_id = p.id WHERE p.kind = 'maintenance')"
        )
    for table in ("plan_session", "plan_week"):
        op.execute(
            f"DELETE FROM {table} WHERE plan_id IN "  # noqa: S608 - fixed table names
            "(SELECT id FROM plan WHERE kind = 'maintenance')"
        )
    op.execute("DELETE FROM plan WHERE kind = 'maintenance'")
    with op.batch_alter_table("plan_build") as batch:
        batch.drop_constraint(_BASE_PLAN_FK, type_="foreignkey")
        batch.drop_column("base_plan_id")
        batch.drop_column("weekly_target_m")
        batch.alter_column("event_id", existing_type=sa.Integer, nullable=False)
        batch.drop_column("kind")
    with op.batch_alter_table("plan") as batch:
        batch.drop_column("weekly_target_m")
    op.drop_table("maintenance_target")
