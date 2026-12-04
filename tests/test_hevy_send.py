from datetime import date

import pytest
from sqlalchemy import Engine

from run_app.adapters.db import SqlPlanStore
from run_app.adapters.hevy_db import SqlHevyStore
from run_app.errors import HevyRequestRejectedError, HevyUnavailableError
from run_app.hevy import FOLDER_TITLE, HevyFolder, HevyTemplate, StoredHevyKey, custom_template
from run_app.managers.hevy import HevyManager
from run_app.models import ExerciseKey
from tests.fakes import FakeClock, FakeHevyClient

KEY = StoredHevyKey("secret-hevy-key", "u1")
TODAY = date(2026, 12, 4)
_X = ExerciseKey


@pytest.fixture
def store(migrated_engine: Engine) -> SqlHevyStore:
    store = SqlHevyStore(migrated_engine)
    store.save_key(KEY, FakeClock.START)
    return store


def manager_with(engine: Engine, hevy: FakeHevyClient, clock: FakeClock) -> HevyManager:
    return HevyManager(
        hevy, SqlHevyStore(engine), SqlPlanStore(engine), today=lambda: TODAY, now=clock.now
    )


def _creates(hevy: FakeHevyClient, method: str) -> list[tuple[object, ...]]:
    return [args for name, args in hevy.calls if name == method]


def test_a_built_in_template_is_found_by_its_title_ignoring_case(
    migrated_engine: Engine, store: SqlHevyStore
) -> None:
    hevy = FakeHevyClient()
    hevy.known_templates = [
        HevyTemplate("A1", "Goblet Squat", custom=True),
        HevyTemplate("B2", "goblet squat", custom=False),
    ]

    failures = manager_with(migrated_engine, hevy, FakeClock()).ensure_templates(
        KEY, [_X.GOBLET_SQUAT]
    )

    assert failures == {}
    assert hevy.calls == [("templates", (KEY.api_key, 1))]
    assert store.templates() == {_X.GOBLET_SQUAT: HevyTemplate("B2", "goblet squat", custom=False)}


def test_a_custom_template_with_the_catalog_name_is_reused(
    migrated_engine: Engine, store: SqlHevyStore
) -> None:
    hevy = FakeHevyClient()
    hevy.known_templates = [HevyTemplate("C3", "Copenhagen plank", custom=True)]

    manager_with(migrated_engine, hevy, FakeClock()).ensure_templates(KEY, [_X.COPENHAGEN_PLANK])

    assert _creates(hevy, "create_template") == []
    assert store.templates()[_X.COPENHAGEN_PLANK].id == "C3"


def test_an_exercise_hevy_has_no_template_for_gets_one_custom_template_once(
    migrated_engine: Engine, store: SqlHevyStore
) -> None:
    hevy = FakeHevyClient()
    manager = manager_with(migrated_engine, hevy, FakeClock())

    manager.ensure_templates(KEY, [_X.SUITCASE_CARRY, _X.SUITCASE_CARRY])
    calls = len(hevy.calls)
    manager.ensure_templates(KEY, [_X.SUITCASE_CARRY])

    assert _creates(hevy, "create_template") == [(KEY.api_key, custom_template(_X.SUITCASE_CARRY))]
    assert len(hevy.calls) == calls
    assert store.templates()[_X.SUITCASE_CARRY] == HevyTemplate("t1", "Suitcase carry", custom=True)


@pytest.mark.parametrize(
    ("error", "reason"),
    [
        (HevyRequestRejectedError(400), "Hevy refused the exercise Suitcase carry (400)."),
        (HevyUnavailableError(), "Hevy is not reachable."),
    ],
)
def test_a_template_hevy_does_not_make_fails_only_its_exercise(
    migrated_engine: Engine, store: SqlHevyStore, error: Exception, reason: str
) -> None:
    hevy = FakeHevyClient()
    hevy.known_templates = [HevyTemplate("B2", "Goblet Squat", custom=False)]
    hevy.fail["create_template"] = error

    failures = manager_with(migrated_engine, hevy, FakeClock()).ensure_templates(
        KEY, [_X.SUITCASE_CARRY, _X.GOBLET_SQUAT]
    )

    assert failures == {_X.SUITCASE_CARRY: reason}
    assert set(store.templates()) == {_X.GOBLET_SQUAT}


def test_the_folder_is_found_by_its_title_and_stored(
    migrated_engine: Engine, store: SqlHevyStore
) -> None:
    hevy = FakeHevyClient()
    hevy.known_folders = [HevyFolder(7, "Mine"), HevyFolder(8, FOLDER_TITLE)]
    manager = manager_with(migrated_engine, hevy, FakeClock())

    assert manager.ensure_folder(KEY) == 8
    assert manager.ensure_folder(KEY) == 8
    assert hevy.calls == [("folders", (KEY.api_key, 1))]
    assert store.folder_id() == 8


def test_with_no_folder_of_its_title_one_folder_is_made(
    migrated_engine: Engine, store: SqlHevyStore
) -> None:
    hevy = FakeHevyClient()
    manager = manager_with(migrated_engine, hevy, FakeClock())

    folder_id = manager.ensure_folder(KEY)
    manager.ensure_folder(KEY)

    assert _creates(hevy, "create_folder") == [(KEY.api_key, FOLDER_TITLE)]
    assert store.folder_id() == folder_id
