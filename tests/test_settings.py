from collections.abc import Iterator
from dataclasses import replace

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine

from run_app.adapters.db import SqlSettingsStore
from run_app.api.settings import settings_manager
from run_app.app import build_app
from run_app.errors import InvalidHomeGymError, InvalidTargetError, InvalidWeeklyTemplateError
from run_app.managers.settings import DEFAULT_WEEKLY_TEMPLATE, SettingsManager
from run_app.models import (
    BaselineCorrections,
    DistanceUnit,
    ExerciseKey,
    GearKey,
    HomeGym,
    RecoveryLength,
    RestTimers,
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
    assert store.load_baseline() is None
    assert store.load_maintenance_target() is None
    assert store.load_recovery_length() is None
    assert store.load_week_start() is None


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
    limits = replace(TEMPLATE, long_run_share_max=0.45, long_run_max_m=32_000)
    store.save_weekly_template(limits)

    assert store.load_weekly_template() == limits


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


def test_the_store_keeps_the_last_baseline_corrections(migrated_engine: Engine) -> None:
    store = SqlSettingsStore(migrated_engine)
    store.save_baseline(BaselineCorrections(weekly_distance_m=40000, longest_run_m=16000))
    corrections = BaselineCorrections(runs_per_week=4.5, easy_pace_s_per_km=345)
    store.save_baseline(corrections)

    assert store.load_baseline() == corrections


def test_the_store_keeps_the_last_maintenance_target(migrated_engine: Engine) -> None:
    store = SqlSettingsStore(migrated_engine)
    store.save_maintenance_target(32_000)
    store.save_maintenance_target(40_233.6)

    assert store.load_maintenance_target() == 40_233.6


def test_the_store_keeps_the_last_recovery_length_and_week_start(migrated_engine: Engine) -> None:
    store = SqlSettingsStore(migrated_engine)
    store.save_recovery_length(RecoveryLength.ONE_WEEK)
    store.save_recovery_length(RecoveryLength.TWO_WEEKS)
    store.save_week_start(Weekday.SATURDAY)
    store.save_week_start(Weekday.SUNDAY)

    assert store.load_recovery_length() is RecoveryLength.TWO_WEEKS
    assert store.load_week_start() is Weekday.SUNDAY


def test_the_store_keeps_the_last_rest_timers(migrated_engine: Engine) -> None:
    store = SqlSettingsStore(migrated_engine)
    assert store.load_rest_timers() is None
    store.save_rest_timers(RestTimers(legs_s=120))
    store.save_rest_timers(RestTimers(legs_s=90, core_s=45, upper_s=75))

    assert store.load_rest_timers() == RestTimers(legs_s=90, core_s=45, upper_s=75)


def test_the_defaults_apply_before_the_first_save() -> None:
    manager = SettingsManager(FakeSettingsStore())

    assert manager.units() == Units(DistanceUnit.MILES, WeightUnit.POUNDS)
    assert manager.weekly_template() == DEFAULT_WEEKLY_TEMPLATE
    assert manager.home_gym() == HomeGym(gear=frozenset())
    assert manager.recovery_length() is RecoveryLength.BY_DISTANCE
    assert manager.rest_timers() == RestTimers(legs_s=60, core_s=60, upper_s=60)
    choices = manager.exercise_list()
    assert choices
    assert all(choice.approved and choice.exercise.needs == () for choice in choices)
    assert ExerciseKey.BACK_SQUAT in {exercise.key for exercise in manager.gym_exercises()}


def test_the_maintenance_target_is_saved_within_its_limits() -> None:
    store = FakeSettingsStore()
    manager = SettingsManager(store)
    assert manager.maintenance_target() is None

    for weekly_m in (8_000, 160_000):
        assert manager.save_maintenance_target(weekly_m) == weekly_m
        assert manager.maintenance_target() == weekly_m
    for weekly_m, unit, reason in (
        (7_999, DistanceUnit.MILES, "from 5 to 99 mi"),
        (160_001, DistanceUnit.KILOMETERS, "from 8 to 160 km"),
    ):
        manager.save_units(Units(unit, WeightUnit.POUNDS))
        with pytest.raises(InvalidTargetError, match=reason):
            manager.save_maintenance_target(weekly_m)
    assert store.maintenance_target == 160_000


def test_added_gear_is_trimmed_and_kept_once() -> None:
    store = FakeSettingsStore()
    home_gym = HomeGym(gear=frozenset(), custom_gear=(" Sled ", "sled", "Sandbag"))

    saved = SettingsManager(store).save_home_gym(home_gym)

    assert saved.custom_gear == ("Sled", "Sandbag")
    assert store.home_gym == saved


@pytest.mark.parametrize(
    ("name", "reason"),
    [("  ", "Name the gear that you add."), ("kettlebell", "kettlebell is already in the list.")],
)
def test_added_gear_that_breaks_a_rule_is_not_saved(name: str, reason: str) -> None:
    store = FakeSettingsStore()

    with pytest.raises(InvalidHomeGymError, match=reason):
        SettingsManager(store).save_home_gym(HomeGym(gear=frozenset(), custom_gear=(name,)))
    assert store.home_gym is None


def test_an_approved_exercise_that_the_gear_no_longer_allows_stays_approved() -> None:
    store = FakeSettingsStore()
    manager = SettingsManager(store)
    manager.save_home_gym(HomeGym(gear=frozenset({GearKey.KETTLEBELL})))
    manager.save_approved_exercises(frozenset({ExerciseKey.KETTLEBELL_SWING}))

    manager.save_home_gym(HomeGym(gear=frozenset()))
    manager.save_approved_exercises(frozenset({ExerciseKey.DEAD_BUG}))

    assert store.approved == frozenset({ExerciseKey.KETTLEBELL_SWING, ExerciseKey.DEAD_BUG})
    # The gym leaves out the exercises that the runner turned down at home, and no others.
    gym = {exercise.key for exercise in manager.gym_exercises()}
    assert ExerciseKey.SIDE_PLANK not in gym
    assert {ExerciseKey.KETTLEBELL_SWING, ExerciseKey.DEAD_BUG} <= gym


@pytest.mark.parametrize(
    ("template", "reason"),
    [
        (replace(TEMPLATE, run_days=frozenset()), "Pick at least one run day."),
        (
            replace(TEMPLATE, long_run_day=Weekday.MONDAY),
            "The long run day must be a run day.",
        ),
        (replace(TEMPLATE, long_run_share_max=0.6), "Pick a long run share from 25% to 50%."),
        (
            replace(TEMPLATE, long_run_max_m=50_000),
            "Pick a longest long run from 5 to 26.2 mi.",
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


def test_the_api_gives_the_defaults_before_the_first_save(client: TestClient) -> None:
    assert client.get("/api/settings/units").json() == {"distance": "mi", "weight": "lb"}
    assert client.get("/api/settings/weekly-template").json() == {
        "run_days": ["tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"],
        "long_run_day": "saturday",
        "lifting_days": ["tuesday", "thursday"],
        "max_session_min": 60,
        "max_long_run_min": 150,
        "long_run_share_max": None,
        "long_run_max_m": None,
    }
    assert client.get("/api/settings/recovery-length").json() == {"length": "by_distance"}
    assert client.get("/api/settings/week-start").json() == {"day": "monday"}
    assert client.get("/api/settings/rest-timers").json() == {
        "legs_s": 60,
        "core_s": 60,
        "upper_s": 60,
    }


def test_the_api_saves_the_rest_timers_and_rejects_one_out_of_range(client: TestClient) -> None:
    timers = {"legs_s": 90, "core_s": 0, "upper_s": 300}
    saved = client.put("/api/settings/rest-timers", json=timers)
    too_long = client.put("/api/settings/rest-timers", json={**timers, "legs_s": 301})
    negative = client.put("/api/settings/rest-timers", json={**timers, "core_s": -1})

    assert saved.json() == timers
    assert (too_long.status_code, negative.status_code) == (422, 422)
    assert client.get("/api/settings/rest-timers").json() == timers


def test_the_api_saves_the_recovery_length_and_week_start_and_rejects_unknown_ones(
    client: TestClient,
) -> None:
    saved = client.put("/api/settings/recovery-length", json={"length": "one_week"})
    unknown = client.put("/api/settings/recovery-length", json={"length": "three_weeks"})
    day = client.put("/api/settings/week-start", json={"day": "sunday"})
    no_day = client.put("/api/settings/week-start", json={"day": "someday"})

    assert saved.json() == {"length": "one_week"}
    assert unknown.status_code == 422
    assert client.get("/api/settings/recovery-length").json() == {"length": "one_week"}
    assert day.json() == {"day": "sunday"}
    assert no_day.status_code == 422
    assert client.get("/api/settings/week-start").json() == {"day": "sunday"}


def test_the_api_saves_the_units(client: TestClient) -> None:
    saved = client.put("/api/settings/units", json={"distance": "km", "weight": "kg"})

    assert saved.json() == {"distance": "km", "weight": "kg"}
    assert client.get("/api/settings/units").json() == {"distance": "km", "weight": "kg"}


def _exercises(client: TestClient) -> dict[str, bool]:
    body = client.get("/api/settings/exercises").json()
    return {exercise["key"]: exercise["approved"] for exercise in body["exercises"]}


def test_the_api_saves_the_home_gym(client: TestClient) -> None:
    before = client.get("/api/settings/home-gym").json()
    assert before["gear"] == []
    assert before["custom_gear"] == []
    assert {"key": "kettlebell", "name": "Kettlebell"} in before["catalog"]

    body = {"gear": ["kettlebell", "dumbbells"], "custom_gear": ["Sled"]}
    saved = client.put("/api/settings/home-gym", json=body).json()

    assert saved["gear"] == ["dumbbells", "kettlebell"]
    assert saved["custom_gear"] == ["Sled"]
    assert client.get("/api/settings/home-gym").json() == saved


def test_added_gear_with_no_name_shows_why(client: TestClient) -> None:
    response = client.put("/api/settings/home-gym", json={"gear": [], "custom_gear": [" "]})

    assert response.status_code == 422
    assert response.json() == {"detail": "Name the gear that you add."}


def test_the_api_suggests_only_exercises_that_the_gear_allows(client: TestClient) -> None:
    client.put("/api/settings/home-gym", json={"gear": ["kettlebell"], "custom_gear": []})

    body = client.get("/api/settings/exercises").json()
    keys = [exercise["key"] for exercise in body["exercises"]]

    assert "kettlebell_swing" in keys
    assert "back_squat" not in keys
    goblet = next(e for e in body["exercises"] if e["key"] == "goblet_squat")
    assert goblet == {
        "key": "goblet_squat",
        "name": "Goblet squat",
        "group": "legs",
        "needs": [["Dumbbells", "Kettlebell"]],
        "approved": True,
    }


def test_a_removed_exercise_stays_removed(client: TestClient) -> None:
    approved = [key for key, on in _exercises(client).items() if key != "dead_bug" and on]

    saved = client.put("/api/settings/exercises", json={"approved": approved})

    assert {e["key"]: e["approved"] for e in saved.json()["exercises"]}["dead_bug"] is False
    assert _exercises(client)["dead_bug"] is False
    assert _exercises(client)["side_plank"] is True


def test_a_new_suggestion_after_a_gear_change_is_not_approved(client: TestClient) -> None:
    client.put("/api/settings/exercises", json={"approved": list(_exercises(client))})

    client.put("/api/settings/home-gym", json={"gear": ["plyo_box"], "custom_gear": []})

    assert _exercises(client)["box_jump"] is False
    assert _exercises(client)["dead_bug"] is True
