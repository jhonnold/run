from pathlib import Path

from alembic import command
from alembic.script import ScriptDirectory
from sqlalchemy import inspect, text

from run_app.adapters.db import (
    SqlPlanStore,
    SqlSchemaProbe,
    create_db_engine,
    migration_config,
    upgrade_to_head,
)
from run_app.models import PaceZoneName, Phase, RunSession, RunType, SkeletonWeek
from tests.plans import STARTS_ON, day

_PLAN_0011 = """
INSERT INTO event VALUES (1, 'Spring Half', 21097.5, '2027-03-28', 6300, '2026-12-04 18:00:00');
INSERT INTO plan VALUES (1, 'event', 'active', 1, '2026-12-07', 38624, '2026-12-04 18:00:00', NULL);
INSERT INTO plan_week VALUES (1, 1, 1, '2026-12-07', 'base', 41843, 12875);
INSERT INTO plan_session VALUES (1, 1, 1, '2026-12-08', 'run', 'easy', 8047, 'easy', '', 'planned');
"""


def test_upgrade_creates_database_from_empty(database_path: Path) -> None:
    assert not database_path.exists()
    engine = create_db_engine(f"sqlite:///{database_path}")

    upgrade_to_head(engine)

    head = ScriptDirectory.from_config(migration_config()).get_current_head()
    assert database_path.exists()
    assert SqlSchemaProbe(engine).schema_revision() == head
    engine.dispose()


def test_the_tables_match_the_migrations(database_path: Path) -> None:
    engine = create_db_engine(f"sqlite:///{database_path}")
    upgrade_to_head(engine)
    config = migration_config()

    with engine.connect() as connection:
        config.attributes["connection"] = connection
        command.check(config)
    engine.dispose()


def test_a_plan_stored_before_lifting_sessions_loads_with_none(database_path: Path) -> None:
    engine = create_db_engine(f"sqlite:///{database_path}")
    config = migration_config()
    with engine.begin() as connection:
        config.attributes["connection"] = connection
        command.upgrade(config, "0011")
        for statement in _PLAN_0011.strip().splitlines():
            connection.execute(text(statement))

    upgrade_to_head(engine)

    plan = SqlPlanStore(engine).get(1)
    assert plan is not None
    assert plan.weeks == (SkeletonWeek(1, STARTS_ON, Phase.BASE, 41843, 12875, 1, lift_sets=0),)
    assert plan.sessions == (RunSession(day(1, 1), RunType.EASY, 8047, PaceZoneName.EASY, id=1),)
    assert plan.lifts == ()
    tables = inspect(engine)
    assert [i["name"] for i in tables.get_indexes("plan_session")] == [
        "ix_plan_session_plan_id_on_date"
    ]
    assert {fk["referred_table"] for fk in tables.get_foreign_keys("plan_session")} == {
        "plan",
        "plan_week",
    }
    engine.dispose()
