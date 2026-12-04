from dataclasses import replace
from datetime import UTC, date, datetime

import pytest
from sqlalchemy import Engine, text

from run_app.adapters.hevy_db import SqlHevyStore
from run_app.errors import DatabaseUnavailableError
from run_app.hevy import (
    HevyConnection,
    HevyTemplate,
    RoutineDraft,
    RoutineExercise,
    RoutineRecord,
    RoutineSet,
    RoutineSlot,
    RoutineState,
    StoredHevyKey,
)
from run_app.models import ExerciseKey

NOW = datetime(2026, 12, 4, 18, tzinfo=UTC)
TUESDAY = RoutineSlot(date(2026, 12, 8), 0)
FRIDAY = RoutineSlot(date(2026, 12, 11), 0)
DRAFT = RoutineDraft(
    "RUN · Lift A · Tue Dec 8",
    "Planned by run.",
    7,
    (
        RoutineExercise("D04AC939", (RoutineSet(8, None, 22.68),) * 3),
        RoutineExercise("123", (RoutineSet(None, 30, None),) * 2),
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
