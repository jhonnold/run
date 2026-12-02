from collections.abc import Iterator
from dataclasses import replace

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine

from run_app.adapters.db import SqlSettingsStore
from run_app.api.settings import settings_manager
from run_app.app import build_app
from run_app.errors import InvalidWeeklyTemplateError
from run_app.managers.settings import DEFAULT_WEEKLY_TEMPLATE, SettingsManager
from run_app.models import (
    DistanceUnit,
    ExerciseKey,
    GearKey,
    HomeGym,
    Units,
    Weekday,
    WeeklyTemplate,
    WeightUnit,
)
from tests.fakes import FakeSettingsStore

TEMPLATE = WeeklyTemplate(
    run_days=frozenset({Weekday.SUNDAY, Weekday.TUESDAY, Weekday.THURSDAY}),
    long_run_day=Weekday.SUNDAY,
    lifting_days=frozenset({Weekday.MONDAY}),
    max_session_min=45,
    max_long_run_min=120,
)


def test_the_store_has_no_settings_before_the_first_save(migrated_engine: Engine) -> None:
    store = SqlSettingsStore(migrated_engine)

    assert store.load_units() is None
    assert store.load_weekly_template() is None
    assert store.load_home_gym() is None
    assert store.load_approved_exercises() is None


def test_the_store_keeps_the_last_units(migrated_engine: Engine) -> None:
    store = SqlSettingsStore(migrated_engine)
    store.save_units(Units(DistanceUnit.MILES, WeightUnit.POUNDS))
    store.save_units(Units(DistanceUnit.KILOMETERS, WeightUnit.KILOGRAMS))

    assert store.load_units() == Units(DistanceUnit.KILOMETERS, WeightUnit.KILOGRAMS)


def test_the_store_keeps_the_last_weekly_template(migrated_engine: Engine) -> None:
    store = SqlSettingsStore(migrated_engine)
    store.save_weekly_template(
        WeeklyTemplate(
            run_days=frozenset(Weekday),
            long_run_day=Weekday.SATURDAY,
            lifting_days=frozenset(),
            max_session_min=60,
            max_long_run_min=150,
        ),
    )
    store.save_weekly_template(TEMPLATE)

    assert store.load_weekly_template() == TEMPLATE


def test_the_store_keeps_the_last_home_gym(migrated_engine: Engine) -> None:
    store = SqlSettingsStore(migrated_engine)
    store.save_home_gym(HomeGym(gear=frozenset(GearKey), custom_gear=("Sandbag",)))
    home_gym = HomeGym(gear=frozenset({GearKey.KETTLEBELL}), custom_gear=("Foam roller", "Sled"))
    store.save_home_gym(home_gym)

    assert store.load_home_gym() == home_gym


def test_the_store_keeps_the_last_approved_exercises(migrated_engine: Engine) -> None:
    store = SqlSettingsStore(migrated_engine)
    store.save_approved_exercises(frozenset(ExerciseKey))
    store.save_approved_exercises(frozenset({ExerciseKey.DEAD_BUG}))

    assert store.load_approved_exercises() == frozenset({ExerciseKey.DEAD_BUG})

    store.save_approved_exercises(frozenset())

    assert store.load_approved_exercises() == frozenset()


def test_the_defaults_apply_before_the_first_save() -> None:
    manager = SettingsManager(FakeSettingsStore())

    assert manager.units() == Units(DistanceUnit.MILES, WeightUnit.POUNDS)
    assert manager.weekly_template() == DEFAULT_WEEKLY_TEMPLATE


@pytest.mark.parametrize(
    ("template", "reason"),
    [
        (replace(TEMPLATE, run_days=frozenset()), "Pick at least one run day."),
        (
            replace(TEMPLATE, long_run_day=Weekday.MONDAY),
            "The long run day must be a run day.",
        ),
    ],
)
def test_a_weekly_template_that_breaks_a_rule_is_not_saved(
    template: WeeklyTemplate,
    reason: str,
) -> None:
    store = FakeSettingsStore()

    with pytest.raises(InvalidWeeklyTemplateError, match=reason):
        SettingsManager(store).save_weekly_template(template)
    assert store.template is None


@pytest.fixture
def client(migrated_engine: Engine) -> Iterator[TestClient]:
    app = build_app()
    manager = SettingsManager(SqlSettingsStore(migrated_engine))
    app.dependency_overrides[settings_manager] = lambda: manager
    with TestClient(app) as client:
        yield client


TEMPLATE_JSON = {
    "run_days": ["tuesday", "thursday", "sunday"],
    "long_run_day": "sunday",
    "lifting_days": ["monday"],
    "max_session_min": 45,
    "max_long_run_min": 120,
}


def test_the_api_gives_the_defaults_before_the_first_save(client: TestClient) -> None:
    assert client.get("/api/settings/units").json() == {"distance": "mi", "weight": "lb"}
    assert client.get("/api/settings/weekly-template").json() == {
        "run_days": ["tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"],
        "long_run_day": "saturday",
        "lifting_days": ["tuesday", "thursday"],
        "max_session_min": 60,
        "max_long_run_min": 150,
    }


def test_the_api_saves_the_units(client: TestClient) -> None:
    saved = client.put("/api/settings/units", json={"distance": "km", "weight": "kg"})

    assert saved.json() == {"distance": "km", "weight": "kg"}
    assert client.get("/api/settings/units").json() == {"distance": "km", "weight": "kg"}


def test_the_api_saves_the_weekly_template_from_monday_to_sunday(client: TestClient) -> None:
    body = {**TEMPLATE_JSON, "run_days": ["sunday", "tuesday", "thursday"]}

    saved = client.put("/api/settings/weekly-template", json=body)

    assert saved.json() == TEMPLATE_JSON
    assert client.get("/api/settings/weekly-template").json() == TEMPLATE_JSON


def test_a_weekly_template_with_no_run_day_shows_why_and_saves_nothing(
    client: TestClient,
) -> None:
    body = {**TEMPLATE_JSON, "run_days": [], "long_run_day": "sunday"}

    response = client.put("/api/settings/weekly-template", json=body)

    assert response.status_code == 422
    assert response.json() == {"detail": "Pick at least one run day."}
    assert client.get("/api/settings/weekly-template").json()["run_days"] != []


@pytest.mark.parametrize("minutes", [0, 301])
def test_the_api_rejects_a_session_length_out_of_range(client: TestClient, minutes: int) -> None:
    body = {**TEMPLATE_JSON, "max_session_min": minutes}

    assert client.put("/api/settings/weekly-template", json=body).status_code == 422
