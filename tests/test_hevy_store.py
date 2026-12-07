from dataclasses import replace
from datetime import UTC, date, datetime, timedelta

import pytest
from sqlalchemy import Engine, text

from run_app.adapters.hevy_db import SqlHevyStore
from run_app.errors import DatabaseUnavailableError
from run_app.hevy import (
    DeletedWorkout,
    HevyConnection,
    HevyTemplate,
    RoutineDraft,
    RoutineExercise,
    RoutineRecord,
    RoutineSet,
    RoutineSlot,
    RoutineState,
    StoredHevyKey,
    WorkoutRead,
)
from run_app.models import ExerciseKey
from tests.fakes import a_workout
from tests.test_hevy_send import approved

NOW = datetime(2026, 12, 4, 18, tzinfo=UTC)
TUESDAY = RoutineSlot(date(2026, 12, 8), 0)
FRIDAY = RoutineSlot(date(2026, 12, 11), 0)
DRAFT = RoutineDraft(
    "RUN · Lift A · Tue Dec 8",
    "Planned by run.",
    7,
    (
        RoutineExercise("D04AC939", (RoutineSet(8, None, 22.68),) * 3, 90),
        RoutineExercise("123", (RoutineSet(None, 30, None),) * 2, 45),
    ),
)
SENT = RoutineRecord(TUESDAY, "r1", DRAFT.title, RoutineState.SENT, DRAFT, sent_at=NOW)
SQUAT = HevyTemplate("D04AC939", "Goblet Squat", custom=False)


def _connected(engine: Engine, user_id: str = "u1") -> SqlHevyStore:
    store = SqlHevyStore(engine)
    store.save_key(StoredHevyKey("key-1", user_id), NOW)
    return store


def test_the_key_round_trips_and_its_repr_hides_it(migrated_engine: Engine) -> None:
    store = SqlHevyStore(migrated_engine)
    assert (store.load_key(), store.connection()) == (None, HevyConnection(connected=False))

    store.save_key(StoredHevyKey("secret-key", "u1"), NOW)

    assert store.load_key() == StoredHevyKey("secret-key", "u1")
    assert store.connection() == HevyConnection(connected=True, connected_at=NOW)
    assert "secret-key" not in repr(store.load_key())


def test_a_new_key_of_the_same_user_keeps_the_folder_templates_and_routines(
    migrated_engine: Engine,
) -> None:
    store = _connected(migrated_engine)
    store.save_folder_id(7)
    store.save_template(ExerciseKey.GOBLET_SQUAT, SQUAT)
    store.save_routine(SENT)

    store.save_key(StoredHevyKey("key-2", "u1"), NOW)

    assert store.load_key() == StoredHevyKey("key-2", "u1")
    assert store.folder_id() == 7
    assert store.templates() == {ExerciseKey.GOBLET_SQUAT: SQUAT}
    assert store.routines() == {TUESDAY: SENT}


def test_a_key_of_another_user_forgets_the_folder_templates_and_routine_ids(
    migrated_engine: Engine,
) -> None:
    store = _connected(migrated_engine)
    store.save_folder_id(7)
    store.save_template(ExerciseKey.GOBLET_SQUAT, SQUAT)
    store.save_routine(replace(SENT, error="Hevy is not reachable.", retry_at=NOW))
    removed = replace(SENT, slot=FRIDAY, routine_id="r2", state=RoutineState.REMOVED)
    store.save_routine(removed)

    store.save_key(StoredHevyKey("key-2", "u2"), NOW)

    assert (store.folder_id(), store.templates()) == (None, {})
    assert store.routines() == {
        TUESDAY: replace(SENT, routine_id=None, state=RoutineState.SENDING),
        FRIDAY: replace(removed, routine_id=None),
    }


def test_templates_round_trip_and_a_template_can_be_forgotten(migrated_engine: Engine) -> None:
    store = _connected(migrated_engine)
    plank = HevyTemplate("123", "Copenhagen plank", custom=True)
    store.save_template(ExerciseKey.GOBLET_SQUAT, HevyTemplate("old", "Goblet Squat", custom=False))
    store.save_template(ExerciseKey.GOBLET_SQUAT, SQUAT)
    store.save_template(ExerciseKey.COPENHAGEN_PLANK, plank)
    store.forget_template(ExerciseKey.GOBLET_SQUAT)

    assert store.templates() == {ExerciseKey.COPENHAGEN_PLANK: plank}


def test_a_template_of_an_exercise_that_left_the_catalog_is_skipped(
    migrated_engine: Engine,
) -> None:
    store = _connected(migrated_engine)
    store.save_template(ExerciseKey.GOBLET_SQUAT, SQUAT)
    with migrated_engine.begin() as connection:
        connection.execute(
            text("INSERT INTO hevy_exercise_template VALUES (9, 'gone', 'X', 'Gone', 0)")
        )

    assert store.templates() == {ExerciseKey.GOBLET_SQUAT: SQUAT}


def test_saving_a_routine_twice_keeps_one_row_and_its_draft(migrated_engine: Engine) -> None:
    store = _connected(migrated_engine)
    sending = RoutineRecord(TUESDAY, None, DRAFT.title, RoutineState.SENDING, None)
    store.save_routine(sending)
    store.save_routine(SENT)

    assert store.routines() == {TUESDAY: SENT}
    assert store.routines()[TUESDAY].draft == DRAFT
    with migrated_engine.connect() as connection:
        assert connection.execute(text("SELECT count(*) FROM hevy_routine")).scalar_one() == 1


def test_a_draft_stored_before_rest_timers_reads_with_none(migrated_engine: Engine) -> None:
    store = _connected(migrated_engine)
    store.save_routine(SENT)
    with migrated_engine.begin() as connection:
        connection.execute(
            text(
                "UPDATE hevy_routine SET draft = "
                "json_remove(draft, '$.exercises[0].rest_s', '$.exercises[1].rest_s')"
            )
        )

    draft = store.routines()[TUESDAY].draft

    assert draft is not None
    assert [e.rest_s for e in draft.exercises] == [None, None]


def test_a_stored_draft_that_no_longer_reads_is_a_database_error(migrated_engine: Engine) -> None:
    store = _connected(migrated_engine)
    store.save_routine(SENT)
    with migrated_engine.begin() as connection:
        connection.execute(text("UPDATE hevy_routine SET draft = '{\"title\": 1}'"))

    with pytest.raises(DatabaseUnavailableError):
        store.routines()


def test_moving_a_routine_keeps_its_id_and_replaces_a_row_without_one(
    migrated_engine: Engine,
) -> None:
    store = _connected(migrated_engine)
    store.save_routine(replace(SENT, state=RoutineState.REMOVED))
    store.save_routine(RoutineRecord(FRIDAY, None, "RUN · Lift B", RoutineState.SENDING, None))
    moved = replace(SENT, slot=FRIDAY, title="RUN · Lift B")

    store.move_routine(TUESDAY, moved)

    assert store.routines() == {FRIDAY: moved}


START = datetime(2026, 12, 9, 0, 30, tzinfo=UTC)
READ = START + timedelta(hours=3)
LATER = READ + timedelta(hours=1)


def _workout_rows(engine: Engine) -> list[tuple[str, str | None, str | None]]:
    with engine.connect() as connection:
        query = "SELECT workout_id, routine_id, deleted_at FROM hevy_workout ORDER BY workout_id"
        return [tuple(row) for row in connection.execute(text(query))]


def test_a_workout_saved_twice_keeps_one_row_and_its_newer_edit(migrated_engine: Engine) -> None:
    store = _connected(migrated_engine)
    first = a_workout("w1", START, 40, routine_id="r1")
    edited = a_workout("w1", START, 45, routine_id="r1", updated_at=START + timedelta(hours=2))

    store.save_workouts([first], READ)
    store.save_workouts([edited], LATER)
    store.save_workouts([first], LATER)  # An older edit that a read gives again changes nothing.

    assert store.workouts(date(2026, 12, 8)) == [edited]
    assert _workout_rows(migrated_engine) == [("w1", "r1", None)]


def test_the_newest_event_of_a_workout_wins_and_a_deleted_one_is_not_listed(
    migrated_engine: Engine,
) -> None:
    """Hevy lists the events newest first."""
    store = _connected(migrated_engine)
    gone = DeletedWorkout("w1", START + timedelta(days=1))
    store.save_workouts([gone, a_workout("w1", START, 40), a_workout("w2", START, 30)], READ)
    store.save_workouts([DeletedWorkout("w9", None)], READ)  # Unknown: nothing to delete.

    assert store.workouts(date(2026, 12, 8)) == [a_workout("w2", START, 30)]
    assert _workout_rows(migrated_engine) == [("w2", None, None)]

    store.save_workouts([DeletedWorkout("w2", None)], LATER)
    store.save_workouts([a_workout("w2", START, 30)], LATER)  # An edit from before the delete.
    assert store.workouts(date(2026, 12, 8)) == []
    restored = a_workout("w2", START, 30, updated_at=LATER + timedelta(minutes=1))
    store.save_workouts([restored], LATER)
    assert store.workouts(date(2026, 12, 8)) == [restored]


def test_the_workouts_start_from_a_day_and_a_body_that_no_longer_reads_is_skipped(
    migrated_engine: Engine, caplog: pytest.LogCaptureFixture
) -> None:
    store = _connected(migrated_engine)
    early = a_workout("w0", START - timedelta(days=2), 40)
    store.save_workouts([a_workout("w1", START, 40), a_workout("w2", START, 30), early], READ)
    with migrated_engine.begin() as connection:
        connection.execute(text("UPDATE hevy_workout SET body = '{}' WHERE workout_id = 'w2'"))

    assert [w.id for w in store.workouts(date(2026, 12, 8))] == ["w1"]
    assert "The stored Hevy workout w2 no longer reads; it is skipped" in caplog.messages
    assert [w.id for w in store.workouts(date(2026, 12, 6))] == ["w0", "w1"]


def test_the_unplanned_workouts_and_the_slot_of_every_routine_with_an_id(
    migrated_engine: Engine,
) -> None:
    store = _connected(migrated_engine)
    store.save_workouts([a_workout("w1", START, 40), a_workout("w2", START, 30)], READ)
    past = replace(SENT, slot=RoutineSlot(date(2026, 11, 3), 1), routine_id="r0")
    for record in (SENT, past, RoutineRecord(FRIDAY, None, "x", RoutineState.SENDING, None)):
        store.save_routine(record)
    with migrated_engine.begin() as connection:
        connection.execute(
            text("UPDATE hevy_workout SET unplanned_at = '2026-12-09 05:00:00' WHERE id = 2")
        )

    assert store.unplanned_workouts() == frozenset({"w2"})
    assert store.routine_slots() == {"r1": TUESDAY, "r0": past.slot}


def _links(engine: Engine) -> list[tuple[str | None, bool]]:
    with engine.connect() as connection:
        query = "SELECT hevy_workout_id, hevy_manual_link FROM plan_session WHERE kind = 'lift'"
        return sorted({(row[0], bool(row[1])) for row in connection.execute(text(query))}, key=str)


def test_the_read_cursor_round_trips_and_a_failed_read_keeps_it(migrated_engine: Engine) -> None:
    store = SqlHevyStore(migrated_engine)
    store.save_read(WorkoutRead(START, READ))  # No key: nothing is stored.
    assert store.read_state() == WorkoutRead()
    store = _connected(migrated_engine)
    assert store.read_state() == WorkoutRead()

    store.save_read(WorkoutRead(START, READ))
    store.save_read(WorkoutRead(START, LATER, "Hevy is not reachable."))

    assert store.read_state() == WorkoutRead(START, LATER, "Hevy is not reachable.")


def test_a_key_of_another_user_forgets_the_workouts_the_cursor_and_the_hevy_links(
    migrated_engine: Engine,
) -> None:
    store = _connected(migrated_engine)
    approved(migrated_engine)
    store.save_workouts([a_workout("w1", START, 40)], READ)
    store.save_read(WorkoutRead(START, READ))
    with migrated_engine.begin() as connection:
        connection.execute(
            text(
                "UPDATE plan_session SET hevy_workout_id = 'w1', hevy_manual_link = 1"
                " WHERE id = (SELECT min(id) FROM plan_session WHERE kind = 'lift')"
            )
        )

    store.save_key(StoredHevyKey("key-2", "u1"), NOW)
    assert store.workouts(date(2026, 12, 8)) == [a_workout("w1", START, 40)]
    assert store.read_state() == WorkoutRead(START, READ)
    assert _links(migrated_engine) == [("w1", True), (None, False)]

    store.save_key(StoredHevyKey("key-3", "u2"), NOW)
    assert (store.workouts(date(2026, 12, 8)), store.read_state()) == ([], WorkoutRead())
    assert _links(migrated_engine) == [(None, False)]
