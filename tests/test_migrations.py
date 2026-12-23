from datetime import UTC, date, datetime
from pathlib import Path

from alembic import command
from alembic.script import ScriptDirectory
from sqlalchemy import Engine, inspect, text

from run_app.adapters.db import (
    SqlPlanBuildStore,
    SqlPlanStore,
    SqlSchemaProbe,
    create_db_engine,
    migration_config,
    upgrade_to_head,
)
from run_app.models import (
    BuildState,
    EquipmentProfile,
    Event,
    ExerciseKey,
    HandMark,
    LiftExercise,
    LiftingSession,
    PaceZoneName,
    Phase,
    PlanKind,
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
_BUILD_0011 = """
INSERT INTO plan_build VALUES
    (1, 1, 'ready', 1, '[]', NULL, 1, '2026-12-04 18:00:00', '2026-12-04 18:01:00');
"""
_MARK_0013 = """
UPDATE plan_session SET state = 'completed', marked_at = '2026-12-07 18:00:00', marked_min = 38
    WHERE id = 2;
"""
_MAINTENANCE_0014 = """
INSERT INTO maintenance_target VALUES (1, 38624);
INSERT INTO plan VALUES
    (2, 'maintenance', 'pending', NULL, '2026-12-07', 38624, '2026-12-04 18:00:00', NULL, 38624);
INSERT INTO plan_week VALUES (2, 2, 1, '2026-12-07', 'base', 38624, 12875, 10);
INSERT INTO plan_session VALUES
    (3, 2, 2, '2026-12-07', 'lift', NULL, NULL, NULL, '', 'planned', 'home', NULL, NULL);
INSERT INTO plan_exercise VALUES (2, 3, 0, 'dead_bug', 3, 10, 0);
INSERT INTO lift_rebuild VALUES (1, 3, 1, '2026-12-04 18:00:00');
INSERT INTO plan_build VALUES (2, NULL, 'ready', 1, '[]', NULL, 2, '2026-12-04 18:00:00',
    '2026-12-04 18:01:00', 'maintenance', 38624, 1);
"""


def _foreign_keys(engine: Engine, table: str) -> set[tuple[str, str]]:
    return {
        (fk["constrained_columns"][0], fk["referred_table"])
        for fk in inspect(engine).get_foreign_keys(table)
    }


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
    # A lift from before the profiles has the home profile and no hand mark, and an exercise
    # from before rest timers has 60 seconds.
    squat = LiftExercise(ExerciseKey.GOBLET_SQUAT, 3, 8, 11.34, rest_s=60)
    assert plan.lifts == (LiftingSession(day(1, 0), (squat,), "Legs", 2),)
    assert plan.lifts[0].profile is EquipmentProfile.HOME
    assert plan.sessions[0].activity is plan.lifts[0].activity is None
    tables = inspect(engine)
    assert [i["name"] for i in tables.get_indexes("plan_session")] == [
        "ix_plan_session_plan_id_on_date",
        "uq_plan_session_plan_id_garmin_id",
        "uq_plan_session_plan_id_hevy_workout_id",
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
    tables = inspect(engine)
    assert [i["name"] for i in tables.get_indexes("plan_session")] == [
        "ix_plan_session_plan_id_on_date"
    ]
    assert _foreign_keys(engine, "plan_session") == {("plan_id", "plan"), ("week_id", "plan_week")}
    engine.dispose()


def test_an_event_plan_and_build_stored_before_maintenance_plans_load(database_path: Path) -> None:
    engine = create_db_engine(f"sqlite:///{database_path}")
    _upgrade(engine, "0011", _PLAN_0011 + _BUILD_0011)
    _upgrade(engine, "0012", _LIFT_0012)
    _upgrade(engine, "0013", _MARK_0013)

    upgrade_to_head(engine)

    plan = SqlPlanStore(engine).get(1)
    build = SqlPlanBuildStore(engine).get(1)
    assert plan is not None
    assert build is not None
    half = Event("Spring Half", 21097.5, date(2027, 3, 28), 6300)
    assert (plan.kind, plan.event, plan.weekly_target_m) == (PlanKind.EVENT, half, None)
    assert plan.lifts[0].mark == HandMark(38, datetime(2026, 12, 7, 18, tzinfo=UTC))
    assert (build.kind, build.event, build.state, build.plan_id) == (
        PlanKind.EVENT,
        half,
        BuildState.READY,
        1,
    )
    assert (build.weekly_target_m, build.base_plan_id) == (None, None)
    assert plan.event is not None
    assert plan.event.tune_ups == ()
    assert _foreign_keys(engine, "plan_build") == {
        ("event_id", "event"),
        ("plan_id", "plan"),
        ("base_plan_id", "plan"),
    }
    engine.dispose()


def test_a_downgrade_deletes_the_maintenance_plans_and_keeps_the_event_plans(
    database_path: Path,
) -> None:
    engine = create_db_engine(f"sqlite:///{database_path}")
    _upgrade(engine, "0011", _PLAN_0011 + _BUILD_0011)
    _upgrade(engine, "0014", _MAINTENANCE_0014)
    config = migration_config()

    with engine.begin() as connection:
        config.attributes["connection"] = connection
        command.downgrade(config, "0013")
        plans = connection.execute(text("SELECT id, kind FROM plan")).all()
        builds = connection.execute(text("SELECT id, event_id FROM plan_build")).all()
        sessions = connection.execute(text("SELECT id FROM plan_session")).all()
        exercises = connection.execute(text("SELECT id FROM plan_exercise")).all()

    assert (plans, builds, sessions, exercises) == ([(1, "event")], [(1, 1)], [(1,)], [])
    tables = inspect(engine)
    assert "maintenance_target" not in tables.get_table_names()
    assert "weekly_target_m" not in {c["name"] for c in tables.get_columns("plan")}
    event_id = next(c for c in tables.get_columns("plan_build") if c["name"] == "event_id")
    assert not event_id["nullable"]
    assert {c["name"] for c in tables.get_columns("plan_build")} == {
        "id",
        "event_id",
        "state",
        "tries",
        "failures",
        "error",
        "plan_id",
        "started_at",
        "finished_at",
    }
    assert _foreign_keys(engine, "plan_build") == {("event_id", "event"), ("plan_id", "plan")}
    engine.dispose()


def test_a_downgrade_drops_the_tune_up_races_and_keeps_the_event(database_path: Path) -> None:
    engine = create_db_engine(f"sqlite:///{database_path}")
    _upgrade(engine, "0011", _PLAN_0011)
    _upgrade(
        engine, "0015", "INSERT INTO tune_up_race VALUES (1, 1, 'City 10K', 10000, '2027-02-28');"
    )
    config = migration_config()

    with engine.begin() as connection:
        config.attributes["connection"] = connection
        command.downgrade(config, "0014")
        events = connection.execute(text("SELECT id, name FROM event")).all()

    assert events == [(1, "Spring Half")]
    assert "tune_up_race" not in inspect(engine).get_table_names()
    engine.dispose()


def test_a_downgrade_to_0015_plans_the_new_states_and_drops_the_link(database_path: Path) -> None:
    engine = create_db_engine(f"sqlite:///{database_path}")
    _upgrade(engine, "0011", _PLAN_0011)
    _upgrade(engine, "0012", _LIFT_0012)
    _upgrade(engine, "0013", _MARK_0013)
    _upgrade(
        engine,
        "0016",
        """
        UPDATE plan_session SET state = 'completed', garmin_id = 5 WHERE id = 1;
        UPDATE plan_session SET garmin_id = 6 WHERE id = 2;
        INSERT INTO plan_session (id, plan_id, week_id, on_date, kind, description, state,
            profile, garmin_id)
            VALUES (3, 1, 1, '2026-12-09', 'lift', '', 'completed', 'home', 7),
            (4, 1, 1, '2026-12-10', 'lift', '', 'missed', 'home', NULL);
        INSERT INTO plan_session (id, plan_id, week_id, on_date, kind, run_type, distance_m,
            pace_zone, description, state)
            VALUES (5, 1, 1, '2026-12-11', 'run', 'easy', 8047, 'easy', '', 'partial'),
            (6, 1, 1, '2026-12-12', 'run', 'easy', 8047, 'easy', '', 'skipped');
        """,
    )
    config = migration_config()

    with engine.begin() as connection:
        config.attributes["connection"] = connection
        command.downgrade(config, "0015")
        states = connection.execute(text("SELECT id, state FROM plan_session")).all()

    # Only the lift with a hand mark stays completed.
    assert states == [(i, "completed" if i == 2 else "planned") for i in range(1, 7)]
    tables = inspect(engine)
    assert "garmin_id" not in {column["name"] for column in tables.get_columns("plan_session")}
    assert [i["name"] for i in tables.get_indexes("plan_session")] == [
        "ix_plan_session_plan_id_on_date"
    ]
    assert _foreign_keys(engine, "plan_session") == {("plan_id", "plan"), ("week_id", "plan_week")}
    engine.dispose()


def test_a_downgrade_to_0016_drops_manual_links_and_keeps_the_links(database_path: Path) -> None:
    engine = create_db_engine(f"sqlite:///{database_path}")
    _upgrade(engine, "0011", _PLAN_0011)
    _upgrade(
        engine,
        "0017",
        """
        UPDATE plan_session SET state = 'completed', garmin_id = 5, manual_link = 1 WHERE id = 1;
        INSERT INTO unplanned_activity (garmin_id, at) VALUES (6, '2026-12-08 18:00:00');
        """,
    )
    config = migration_config()

    with engine.begin() as connection:
        config.attributes["connection"] = connection
        command.downgrade(config, "0016")
        links = connection.execute(text("SELECT id, state, garmin_id FROM plan_session")).all()

    assert links == [(1, "completed", 5)]
    tables = inspect(engine)
    assert "unplanned_activity" not in tables.get_table_names()
    assert "manual_link" not in {column["name"] for column in tables.get_columns("plan_session")}
    assert {i["name"] for i in tables.get_indexes("plan_session")} == {
        "ix_plan_session_plan_id_on_date",
        "uq_plan_session_plan_id_garmin_id",
    }
    assert _foreign_keys(engine, "plan_session") == {("plan_id", "plan"), ("week_id", "plan_week")}
    engine.dispose()


def test_a_downgrade_drops_the_hevy_tables(database_path: Path) -> None:
    engine = create_db_engine(f"sqlite:///{database_path}")
    _upgrade(
        engine,
        "0018",
        "INSERT INTO hevy_connection VALUES (1, 'key', 'u1', 7, '2026-12-04 18:00:00');",
    )
    config = migration_config()

    with engine.begin() as connection:
        config.attributes["connection"] = connection
        command.downgrade(config, "0017")

    tables = set(inspect(engine).get_table_names())
    assert {"hevy_connection", "hevy_exercise_template", "hevy_routine"}.isdisjoint(tables)
    assert "unplanned_activity" in tables
    engine.dispose()


def test_a_downgrade_to_0018_drops_the_adjustments(database_path: Path) -> None:
    engine = create_db_engine(f"sqlite:///{database_path}")
    _upgrade(engine, "0011", _PLAN_0011)
    _upgrade(
        engine,
        "0019",
        """
        INSERT INTO adjustment (at, plan_id, trigger, trigger_key, status, reason, tries,
            failures, changes)
            VALUES ('2026-12-10 07:00:00', 1, 'missed', 'missed:2026-12-09:threshold',
            'applied', 'Moved.', 1, '[]', '[]');
        """,
    )
    config = migration_config()

    with engine.begin() as connection:
        config.attributes["connection"] = connection
        command.downgrade(config, "0018")
        # Raw SQL: the plan table of 0018 has no column of later revisions.
        states = connection.execute(text("SELECT state FROM plan")).scalars().all()

    assert "adjustment" not in inspect(engine).get_table_names()
    assert states == ["active"]
    engine.dispose()


def test_a_downgrade_to_0019_drops_the_trigger_facts(database_path: Path) -> None:
    engine = create_db_engine(f"sqlite:///{database_path}")
    _upgrade(engine, "0011", _PLAN_0011)
    _upgrade(
        engine,
        "0020",
        """
        INSERT INTO adjustment (at, plan_id, trigger, trigger_key, status, reason, tries,
            failures, changes, trigger_facts)
            VALUES ('2026-12-10 07:00:00', 1, 'missed', 'missed:2026-12-09:threshold',
            'applied', 'Moved.', 1, '[]', '[]', '{"planned_m": 8000.0}');
        """,
    )
    config = migration_config()

    with engine.begin() as connection:
        config.attributes["connection"] = connection
        command.downgrade(config, "0019")
        reasons = connection.execute(text("SELECT reason FROM adjustment")).scalars().all()

    assert reasons == ["Moved."]
    columns = {c["name"] for c in inspect(engine).get_columns("adjustment")}
    assert "trigger_facts" not in columns
    engine.dispose()


def test_a_downgrade_deletes_the_recovery_blocks_and_mobility_and_keeps_the_event_plan(
    database_path: Path,
) -> None:
    engine = create_db_engine(f"sqlite:///{database_path}")
    _upgrade(engine, "0011", _PLAN_0011 + _BUILD_0011)
    _upgrade(
        engine,
        "0021",
        """
        UPDATE plan SET state = 'replaced' WHERE id = 1;
        INSERT INTO plan (id, kind, state, event_id, starts_on, baseline_weekly_m, created_at,
            approved_at, garmin_id) VALUES (2, 'recovery', 'active', 1, '2027-03-29', 64000,
            '2027-03-29 05:00:00', '2027-03-29 05:00:00', 3001);
        INSERT INTO plan_week VALUES (2, 2, 1, '2027-03-29', 'base', 38400, 0, 0);
        INSERT INTO plan_session (id, plan_id, week_id, on_date, kind, description, state, minutes)
            VALUES (2, 2, 2, '2027-03-30', 'mobility', 'Mobility', 'planned', 20);
        INSERT INTO plan_build (id, state, tries, failures, started_at, kind, base_plan_id)
            VALUES (2, 'failed', 1, '[]', '2027-04-12 05:00:00', 'maintenance', 2);
        INSERT INTO recovery_length VALUES (1, 'one_week');
        """,
    )
    config = migration_config()

    with engine.begin() as connection:
        config.attributes["connection"] = connection
        command.downgrade(config, "0020")
        plans = connection.execute(text("SELECT id, kind FROM plan")).all()
        sessions = connection.execute(text("SELECT id FROM plan_session")).all()
        bases = connection.execute(text("SELECT id, base_plan_id FROM plan_build")).all()

    assert (plans, sessions, bases) == ([(1, "event")], [(1,)], [(1, None), (2, None)])
    tables = inspect(engine)
    assert "recovery_length" not in tables.get_table_names()
    assert "garmin_id" not in {column["name"] for column in tables.get_columns("plan")}
    assert "minutes" not in {column["name"] for column in tables.get_columns("plan_session")}
    # The adjustment log of 0019 and 0020 stays.
    assert "trigger_facts" in {column["name"] for column in tables.get_columns("adjustment")}
    engine.dispose()


def test_a_downgrade_to_0021_drops_the_major_adjustments(database_path: Path) -> None:
    engine = create_db_engine(f"sqlite:///{database_path}")
    _upgrade(engine, "0011", _PLAN_0011)
    _upgrade(
        engine,
        "0022",
        """
        INSERT INTO adjustment (at, plan_id, trigger, trigger_key, status, reason, tries,
            failures, changes, weeks, rules, note, follows_id, reject_note)
            VALUES ('2026-12-10 07:00:00', 1, 'partial', NULL, 'running', '', 0, '[]', '[]',
            '[]', '["volume"]', 'Keep the long run', 1, 'Not that day');
        """,
    )
    config = migration_config()

    with engine.begin() as connection:
        config.attributes["connection"] = connection
        command.downgrade(config, "0021")
        triggers = connection.execute(text("SELECT trigger FROM adjustment")).scalars().all()

    assert triggers == ["partial"]
    columns = {c["name"] for c in inspect(engine).get_columns("adjustment")}
    assert not columns & {"weeks", "rules", "note", "follows_id", "reject_note"}
    engine.dispose()


def test_the_detail_window_of_each_stored_plan_stays_as_it_was(database_path: Path) -> None:
    engine = create_db_engine(f"sqlite:///{database_path}")
    _upgrade(engine, "0011", _PLAN_0011 + _BUILD_0011)
    _upgrade(engine, "0014", _MAINTENANCE_0014)
    _upgrade(
        engine,
        "0021",
        """
        INSERT INTO plan (id, kind, state, event_id, starts_on, baseline_weekly_m, created_at)
            VALUES (3, 'recovery', 'replaced', 1, '2027-03-29', 64000, '2027-03-29 05:00:00');
        """,
    )
    config = migration_config()

    with engine.begin() as connection:
        config.attributes["connection"] = connection
        command.upgrade(config, "0023")
        windows = connection.execute(text("SELECT id, detail_through FROM plan ORDER BY id"))
        # An event plan has weeks 1 to 2, a maintenance plan all 4, and a recovery block none.
        assert windows.all() == [(1, 2), (2, 4), (3, None)]
        command.downgrade(config, "0022")

    tables = inspect(engine)
    assert "detail_through" not in {c["name"] for c in tables.get_columns("plan")}
    # The major adjustments of 0022 stay.
    assert "weeks" in {c["name"] for c in tables.get_columns("adjustment")}
    engine.dispose()


def test_a_downgrade_to_0023_drops_the_undo_and_keeps_the_rows(database_path: Path) -> None:
    engine = create_db_engine(f"sqlite:///{database_path}")
    _upgrade(engine, "0011", _PLAN_0011)
    _upgrade(
        engine,
        "0024",
        """
        INSERT INTO adjustment (at, plan_id, trigger, trigger_key, status, reason, tries,
            failures, changes, undoes_id)
            VALUES ('2026-12-10 07:00:00', 1, 'partial', 'activity:1', 'undone', 'Cut.', 1,
            '[]', '[]', NULL),
            ('2026-12-10 08:00:00', 1, 'partial', NULL, 'applied', 'Put back.', 0, '[]', '[]', 1);
        """,
    )
    config = migration_config()

    with engine.begin() as connection:
        config.attributes["connection"] = connection
        command.downgrade(config, "0023")
        reasons = connection.execute(text("SELECT reason FROM adjustment")).scalars().all()

    assert reasons == ["Cut.", "Put back."]
    assert "undoes_id" not in {c["name"] for c in inspect(engine).get_columns("adjustment")}
    engine.dispose()


def test_a_downgrade_to_0024_drops_the_disruptions_and_keeps_the_rows(database_path: Path) -> None:
    engine = create_db_engine(f"sqlite:///{database_path}")
    _upgrade(engine, "0011", _PLAN_0011)
    _upgrade(
        engine,
        "0025",
        """
        INSERT INTO disruption (starts_on, ends_on, mode, reason, revision, created_at, updated_at)
            VALUES ('2026-12-14', '2026-12-18', 'reduced', 'Travel', 1, '2026-12-05 18:00:00',
            '2026-12-05 18:00:00');
        INSERT INTO adjustment (at, plan_id, trigger, status, reason, tries, failures, changes,
            disruption_id)
            VALUES ('2026-12-05 18:00:00', 1, 'disruption', 'applied', 'By rule.', 0, '[]', '[]',
            1);
        """,
    )
    config = migration_config()

    with engine.begin() as connection:
        config.attributes["connection"] = connection
        command.downgrade(config, "0024")
        reasons = connection.execute(text("SELECT reason FROM adjustment")).scalars().all()

    assert reasons == ["By rule."]
    tables = inspect(engine)
    assert "disruption" not in tables.get_table_names()
    assert "disruption_id" not in {c["name"] for c in tables.get_columns("adjustment")}
    engine.dispose()


def test_a_downgrade_to_0025_drops_the_plan_a_roll_came_from(database_path: Path) -> None:
    engine = create_db_engine(f"sqlite:///{database_path}")
    _upgrade(engine, "0011", _PLAN_0011)
    _upgrade(engine, "0026", "UPDATE plan SET rolled_from_id = 7;")
    config = migration_config()

    with engine.begin() as connection:
        config.attributes["connection"] = connection
        command.downgrade(config, "0025")
        plans = connection.execute(text("SELECT COUNT(*) FROM plan")).scalar_one()

    assert plans == 1
    assert "rolled_from_id" not in {c["name"] for c in inspect(engine).get_columns("plan")}
    engine.dispose()


def test_a_downgrade_drops_the_health_signal_tables(database_path: Path) -> None:
    engine = create_db_engine(f"sqlite:///{database_path}")
    upgrade_to_head(engine)
    config = migration_config()

    with engine.begin() as connection:
        config.attributes["connection"] = connection
        command.downgrade(config, "0026")

    tables = inspect(engine).get_table_names()
    assert "health_signal_value" not in tables
    assert "health_signal_sync" not in tables
    assert "disruption" in tables
    engine.dispose()


def test_a_downgrade_to_0027_drops_the_hevy_workouts_and_links(database_path: Path) -> None:
    engine = create_db_engine(f"sqlite:///{database_path}")
    _upgrade(engine, "0011", _PLAN_0011)
    _upgrade(
        engine,
        "0028",
        """
        UPDATE plan_session SET state = 'completed', hevy_workout_id = 'w1' WHERE id = 1;
        INSERT INTO hevy_workout (workout_id, title, started_at, ended_at, updated_at, body,
            read_at) VALUES ('w1', 'Lift', '2026-12-08 18:00:00', '2026-12-08 18:40:00',
            '2026-12-08 18:40:00', '{}', '2026-12-08 19:00:00');
        """,
    )
    config = migration_config()

    with engine.begin() as connection:
        config.attributes["connection"] = connection
        command.downgrade(config, "0027")
        states = connection.execute(text("SELECT id, state FROM plan_session")).all()

    assert states == [(1, "completed")]
    tables = inspect(engine)
    assert "hevy_workout" not in tables.get_table_names()
    assert {"hevy_workout_id", "hevy_manual_link"}.isdisjoint(
        column["name"] for column in tables.get_columns("plan_session")
    )
    assert "workouts_since" not in {c["name"] for c in tables.get_columns("hevy_connection")}
    assert {i["name"] for i in tables.get_indexes("plan_session")} == {
        "ix_plan_session_plan_id_on_date",
        "uq_plan_session_plan_id_garmin_id",
    }
    assert _foreign_keys(engine, "plan_session") == {("plan_id", "plan"), ("week_id", "plan_week")}
    engine.dispose()


def test_a_downgrade_to_0029_drops_the_build_reason_and_keeps_the_builds(
    database_path: Path,
) -> None:
    engine = create_db_engine(f"sqlite:///{database_path}")
    _upgrade(engine, "0011", _PLAN_0011 + _BUILD_0011)
    _upgrade(
        engine, "0030", "UPDATE plan_build SET reason = 'template', replan_from = '2026-12-09';"
    )
    config = migration_config()

    with engine.begin() as connection:
        config.attributes["connection"] = connection
        command.downgrade(config, "0029")
        builds = connection.execute(text("SELECT COUNT(*) FROM plan_build")).scalar_one()

    assert builds == 1
    columns = {c["name"] for c in inspect(engine).get_columns("plan_build")}
    assert {"reason", "replan_from"}.isdisjoint(columns)
    engine.dispose()


def test_a_downgrade_to_0031_drops_the_plan_types_and_keeps_the_plans(database_path: Path) -> None:
    engine = create_db_engine(f"sqlite:///{database_path}")
    _upgrade(engine, "0011", _PLAN_0011 + _BUILD_0011)
    _upgrade(
        engine,
        "0032",
        """
        UPDATE plan SET plan_type = 'hansons_half_beginner';
        UPDATE plan_build SET plan_type = 'hansons_half_beginner';
        """,
    )
    config = migration_config()

    with engine.begin() as connection:
        config.attributes["connection"] = connection
        command.downgrade(config, "0031")
        counts = connection.execute(
            text("SELECT (SELECT COUNT(*) FROM plan), (SELECT COUNT(*) FROM plan_build)")
        ).one()

    assert tuple(counts) == (1, 1)
    for table in ("plan", "plan_build"):
        assert "plan_type" not in {c["name"] for c in inspect(engine).get_columns(table)}
    engine.dispose()


def test_a_downgrade_to_0032_drops_the_rest_timers_and_keeps_the_exercises(
    database_path: Path,
) -> None:
    engine = create_db_engine(f"sqlite:///{database_path}")
    _upgrade(engine, "0011", _PLAN_0011)
    _upgrade(engine, "0012", _LIFT_0012)
    _upgrade(
        engine,
        "0033",
        """
        UPDATE plan_exercise SET rest_s = 90;
        INSERT INTO rest_timers VALUES (1, 90, 45, 60);
        """,
    )
    config = migration_config()

    with engine.begin() as connection:
        config.attributes["connection"] = connection
        command.downgrade(config, "0032")
        exercises = connection.execute(text("SELECT COUNT(*) FROM plan_exercise")).scalar_one()

    assert exercises == 1
    assert "rest_s" not in {c["name"] for c in inspect(engine).get_columns("plan_exercise")}
    assert "rest_timers" not in inspect(engine).get_table_names()
    engine.dispose()


def test_a_downgrade_to_0033_drops_the_steps_and_keeps_the_sessions(database_path: Path) -> None:
    engine = create_db_engine(f"sqlite:///{database_path}")
    _upgrade(engine, "0011", _PLAN_0011)
    _upgrade(
        engine,
        "0034",
        """
        INSERT INTO plan_step VALUES (1, (SELECT MIN(id) FROM plan_session), 0, 'work', 1000, 1, 0);
        """,
    )
    config = migration_config()

    with engine.begin() as connection:
        config.attributes["connection"] = connection
        command.downgrade(config, "0033")
        sessions = connection.execute(text("SELECT COUNT(*) FROM plan_session")).scalar_one()

    assert sessions >= 1
    assert "plan_step" not in inspect(engine).get_table_names()
    engine.dispose()


def test_a_downgrade_to_0037_drops_the_carried_day_and_keeps_the_run(database_path: Path) -> None:
    engine = create_db_engine(f"sqlite:///{database_path}")
    _upgrade(engine, "0011", _PLAN_0011)
    _upgrade(engine, "0037", "UPDATE plan_session SET on_date = '2026-12-14';")
    _upgrade(engine, "0038", "")
    config = migration_config()

    with engine.begin() as connection:
        before = connection.execute(text("SELECT carried_from FROM plan_session")).scalars().all()
        connection.execute(text("UPDATE plan_session SET carried_from = '2026-12-13'"))
        config.attributes["connection"] = connection
        command.downgrade(config, "0037")
        days = connection.execute(text("SELECT on_date FROM plan_session")).scalars().all()

    assert set(before) == {None}
    assert set(days) == {"2026-12-14"}
    columns = {c["name"] for c in inspect(engine).get_columns("plan_session")}
    assert "carried_from" not in columns
    engine.dispose()


def test_a_downgrade_to_0030_drops_the_long_run_limits_and_keeps_the_template(
    database_path: Path,
) -> None:
    engine = create_db_engine(f"sqlite:///{database_path}")
    _upgrade(
        engine,
        "0031",
        """
        INSERT INTO weekly_template VALUES (1, '["sunday"]', 'sunday', '[]', 60, 240, 0.5,
            32186.88);
        """,
    )
    config = migration_config()

    with engine.begin() as connection:
        config.attributes["connection"] = connection
        command.downgrade(config, "0030")
        minutes = connection.execute(text("SELECT max_long_run_min FROM weekly_template")).all()

    assert minutes == [(240,)]
    columns = {c["name"] for c in inspect(engine).get_columns("weekly_template")}
    assert {"long_run_share_max", "long_run_max_m"}.isdisjoint(columns)
    engine.dispose()


def test_a_downgrade_to_0028_drops_the_niggles_and_keeps_the_rows(database_path: Path) -> None:
    engine = create_db_engine(f"sqlite:///{database_path}")
    _upgrade(engine, "0011", _PLAN_0011)
    _upgrade(
        engine,
        "0029",
        """
        INSERT INTO niggle (body_part, side, severity, starts_on, created_at, updated_at)
            VALUES ('achilles', 'left', 3, '2026-12-07', '2026-12-07 18:00:00',
            '2026-12-07 18:00:00');
        INSERT INTO adjustment (at, plan_id, trigger, status, reason, tries, failures, changes,
            niggle_id)
            VALUES ('2026-12-07 18:00:00', 1, 'niggle', 'applied', 'By rule.', 0, '[]', '[]', 1);
        UPDATE plan_session SET ruled_out = '[{"exercise": "step_up", "sets": 3, "reps": 8,
            "load_kg": 0}]', uncapped_m = 8046.72,
            uncapped_zone = 'threshold';
        """,
    )
    config = migration_config()

    with engine.begin() as connection:
        config.attributes["connection"] = connection
        command.downgrade(config, "0028")
        reasons = connection.execute(text("SELECT reason FROM adjustment")).scalars().all()

    assert reasons == ["By rule."]
    tables = inspect(engine)
    assert "niggle" not in tables.get_table_names()
    assert "niggle_id" not in {c["name"] for c in tables.get_columns("adjustment")}
    columns = {c["name"] for c in tables.get_columns("plan_session")}
    assert {"ruled_out", "uncapped_m", "uncapped_zone"}.isdisjoint(columns)
    assert {i["name"] for i in tables.get_indexes("plan_session")} == {
        "ix_plan_session_plan_id_on_date",
        "uq_plan_session_plan_id_garmin_id",
        "uq_plan_session_plan_id_hevy_workout_id",
    }
    assert _foreign_keys(engine, "plan_session") == {("plan_id", "plan"), ("week_id", "plan_week")}
    engine.dispose()
