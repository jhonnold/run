from pathlib import Path

from alembic import command
from alembic.script import ScriptDirectory
from sqlalchemy import Engine, inspect, text

from run_app.adapters.db import (
    SqlPlanStore,
    SqlSchemaProbe,
    create_db_engine,
    migration_config,
    upgrade_to_head,
)
from run_app.models import (
    EquipmentProfile,
    ExerciseKey,
    LiftExercise,
    LiftingSession,
    PaceZoneName,
    Phase,
    RunSession,
    RunType,
    SkeletonWeek,
)
from tests.plans import STARTS_ON, day

_PLAN_0011 = """
INSERT INTO event VALUES (1, 'Spring Half', 21097.5, '2027-03-28', 6300, '2026-12-04 18:00:00');
INSERT INTO plan VALUES (1, 'event', 'active', 1, '2026-12-07', 38624, '2026-12-04 18:00:00', NULL);
INSERT INTO plan_week VALUES (1, 1, 1, '2026-12-07', 'base', 41843, 12875);
INSERT INTO plan_session VALUES (1, 1, 1, '2026-12-08', 'run', 'easy', 8047, 'easy', '', 'planned');
"""
_LIFT_0012 = """
INSERT INTO plan_session (id, plan_id, week_id, on_date, kind, description, state)
    VALUES (2, 1, 1, '2026-12-07', 'lift', 'Legs', 'planned');
INSERT INTO plan_exercise (id, session_id, position, exercise, sets, reps, load_kg)
    VALUES (1, 2, 0, 'goblet_squat', 3, 8, 11.34);
"""


def _upgrade(engine: Engine, revision: str, statements: str) -> None:
    config = migration_config()
    with engine.begin() as connection:
        config.attributes["connection"] = connection
        command.upgrade(config, revision)
        for statement in statements.strip().split(";")[:-1]:
            connection.execute(text(statement))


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


def test_a_plan_stored_before_lifting_sessions_and_profiles_loads(database_path: Path) -> None:
    engine = create_db_engine(f"sqlite:///{database_path}")
    _upgrade(engine, "0011", _PLAN_0011)
    _upgrade(engine, "0012", _LIFT_0012)

    upgrade_to_head(engine)

    plan = SqlPlanStore(engine).get(1)
    assert plan is not None
    assert plan.weeks == (SkeletonWeek(1, STARTS_ON, Phase.BASE, 41843, 12875, 1, lift_sets=0),)
    assert plan.sessions == (RunSession(day(1, 1), RunType.EASY, 8047, PaceZoneName.EASY, id=1),)
    # A lift from before the profiles has the home profile and no hand mark.
    squat = LiftExercise(ExerciseKey.GOBLET_SQUAT, 3, 8, 11.34)
    assert plan.lifts == (LiftingSession(day(1, 0), (squat,), "Legs", 2),)
    assert plan.lifts[0].profile is EquipmentProfile.HOME
    tables = inspect(engine)
    assert [i["name"] for i in tables.get_indexes("plan_session")] == [
        "ix_plan_session_plan_id_on_date"
    ]
    assert {fk["referred_table"] for fk in tables.get_foreign_keys("plan_session")} == {
        "plan",
        "plan_week",
    }
    engine.dispose()


def test_a_downgrade_drops_the_profiles_and_plans_the_marked_lifts(database_path: Path) -> None:
    engine = create_db_engine(f"sqlite:///{database_path}")
    _upgrade(engine, "0011", _PLAN_0011)
    _upgrade(engine, "0012", _LIFT_0012)
    marked = "UPDATE plan_session SET state = 'completed', marked_min = 38 WHERE id = 2;"
    _upgrade(engine, "0013", marked)
    config = migration_config()

    with engine.begin() as connection:
        config.attributes["connection"] = connection
        command.downgrade(config, "0012")
        states = connection.execute(text("SELECT id, state FROM plan_session")).all()

    assert states == [(1, "planned"), (2, "planned")]
    columns = {column["name"] for column in inspect(engine).get_columns("plan_session")}
    assert not columns & {"profile", "marked_at", "marked_min"}
    assert "lift_rebuild" not in inspect(engine).get_table_names()
    engine.dispose()
