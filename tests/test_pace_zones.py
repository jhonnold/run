from collections.abc import Iterator
from dataclasses import replace
from datetime import UTC, date, datetime, timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine

from run_app.adapters.db import SqlActivityStore, SqlHeartRateZoneStore, SqlResultStore
from run_app.api.pace_zones import pace_zone_manager
from run_app.app import build_app
from run_app.errors import ActivityNotFoundError, InvalidResultError
from run_app.managers.pace_zones import PaceZoneManager
from run_app.models import (
    Activity,
    ActivityType,
    BaselineValues,
    HeartRateZones,
    PaceZoneName,
    Result,
)
from run_app.pace_zones import equivalent_time, latest, pace_zones, predict, vdot
from tests.fakes import FakeActivityLookup, FakeResultStore, a_run

TEN_K = Result(distance_m=10_000, duration_s=2650, run_on=date(2026, 11, 22), name="10K")
FIVE_K = Result(distance_m=5000, duration_s=1200, run_on=date(2026, 11, 29), name="Park 5K")
HALF_RESULT = Result(distance_m=21_097.5, duration_s=6000, run_on=date(2026, 11, 1), name="Half")
HALF = 21_097.5
MARATHON = 42_195
TODAY = date(2026, 12, 2)
NOW = datetime(2026, 12, 2, 18, tzinfo=UTC)


def test_the_vdot_matches_the_daniels_tables() -> None:
    # The tables put a 19:57 5K at VDOT 50 and a 3:28:26 marathon at VDOT 45. The formula gives
    # 49.95 for the 5K, and 44.55 for a 3:30:00 marathon.
    assert vdot(5000, 1197) == pytest.approx(49.95, abs=0.01)
    assert vdot(42_195, 12_600) == pytest.approx(44.55, abs=0.01)


def test_the_equivalent_time_inverts_the_vdot_and_matches_the_tables() -> None:
    assert equivalent_time(vdot(10_000, 2650), 10_000) == pytest.approx(2650, abs=0.01)
    # The tables give 3:10:49 at VDOT 50 and 3:28:26 at VDOT 45.
    assert equivalent_time(50, MARATHON) == pytest.approx(11_449, abs=15)
    assert equivalent_time(45, MARATHON) == pytest.approx(12_506, abs=15)


def _baseline(longest_run_m: float) -> BaselineValues:
    return BaselineValues(40_000, 5, longest_run_m, 360)


@pytest.mark.parametrize(
    ("result", "distance_m", "longest_run_m", "time_s", "range_and_goal"),
    [
        (TEN_K, HALF, 16_000, 5872, (5755, 5990, 5760)),
        # A longest run of 10 km is 37% short of 0.75 of a half: 3% slower.
        (TEN_K, HALF, 10_000, 6045, (5924, 6166, 5940)),
        (HALF_RESULT, MARATHON, 32_000, 12_467, (12_218, 12_716, 12_240)),
        (HALF_RESULT, MARATHON, 16_000, 12_960, (12_701, 13_219, 12_720)),
        (FIVE_K, HALF, 16_000, 5510, (5399, 5620, 5400)),
        (FIVE_K, 10_000, 16_000, 2488, (2438, 2538, 2460)),
        (replace(FIVE_K, duration_s=1500), 5000, 8000, 1500, (1470, 1530, 1500)),
        # 16:00 is slower than the range, so the goal is the next 10 s.
        (replace(FIVE_K, duration_s=930), 5000, 10_000, 930, (911, 949, 920)),
    ],
)
def test_the_predicted_range_of_known_inputs(
    result: Result,
    distance_m: float,
    longest_run_m: float,
    time_s: float,
    range_and_goal: tuple[int, int, int],
) -> None:
    prediction = predict(result, _baseline(longest_run_m), distance_m)

    assert prediction.time_s == pytest.approx(time_s, abs=1)
    assert (prediction.fast_s, prediction.slow_s, prediction.goal_s) == range_and_goal
    assert (prediction.distance_m, prediction.result) == (distance_m, result)
    assert prediction.longest_run_m == longest_run_m


def test_a_goal_inside_faster_or_slower_than_the_range() -> None:
    prediction = predict(TEN_K, _baseline(10_000), HALF)

    assert prediction.fast_s <= 6000 <= prediction.slow_s  # 1:40:00 is inside.
    assert prediction.fast_s > 5520  # 1:32:00 is faster.
    assert prediction.slow_s < 6300  # 1:45:00 is slower.


def test_a_longest_run_of_the_share_or_more_does_not_slow_the_prediction() -> None:
    need_m = 0.75 * HALF
    at_share = predict(TEN_K, _baseline(need_m), HALF)

    assert predict(TEN_K, _baseline(30_000), HALF) == replace(at_share, longest_run_m=30_000)
    assert predict(TEN_K, _baseline(need_m - 1000), HALF).fast_s > at_share.fast_s


@pytest.mark.parametrize(
    ("result", "expected_vdot", "paces"),
    [
        (
            TEN_K,
            46.2630,
            [(374.22, 312.45), (284.89, 271.75), (255.43, 245.04), (235.54, 226.82)],
        ),
        (
            FIVE_K,
            49.8062,
            [(352.98, 294.45), (268.41, 256.00), (240.61, 230.81), (221.86, 213.65)],
        ),
    ],
)
def test_the_zones_of_known_results(
    result: Result, expected_vdot: float, paces: list[tuple[float, float]]
) -> None:
    zones = pace_zones(result)

    assert zones.result == result
    assert zones.vdot == pytest.approx(expected_vdot, abs=0.0001)
    assert [zone.name for zone in zones.zones] == list(PaceZoneName)
    assert [(zone.slow_s_per_km, zone.fast_s_per_km) for zone in zones.zones] == [
        (pytest.approx(slow, abs=0.01), pytest.approx(fast, abs=0.01)) for slow, fast in paces
    ]


def test_the_same_result_gives_the_same_zones() -> None:
    assert pace_zones(TEN_K) == pace_zones(Result(10_000, 2650, date(2026, 11, 22), "10K"))


def test_a_faster_result_gives_faster_zones() -> None:
    slower = pace_zones(TEN_K).zones
    faster = pace_zones(Result(10_000, 2500, TEN_K.run_on, "10K")).zones

    for old, new in zip(slower, faster, strict=True):
        assert new.fast_s_per_km < old.fast_s_per_km


def test_a_trend_step_moves_the_zones_and_the_prediction_from_the_result() -> None:
    value = vdot(TEN_K.distance_m, TEN_K.duration_s)
    stepped = pace_zones(TEN_K, value + 1)

    assert pace_zones(TEN_K, value) == pace_zones(TEN_K)
    assert stepped.result == TEN_K
    assert stepped.vdot == value + 1
    for old, new in zip(pace_zones(TEN_K).zones, stepped.zones, strict=True):
        assert new.fast_s_per_km < old.fast_s_per_km
    assert predict(TEN_K, _baseline(16_000), HALF, value) == predict(TEN_K, _baseline(16_000), HALF)
    assert predict(TEN_K, _baseline(16_000), HALF, value + 1).time_s < 5872


def test_latest_picks_the_latest_date_and_a_tie_goes_to_the_last_logged() -> None:
    same_day = Result(5000, 1180, FIVE_K.run_on, "Parkrun")

    assert latest([]) is None
    assert latest([FIVE_K, TEN_K]) == FIVE_K
    assert latest([FIVE_K, same_day, TEN_K]) == same_day


def test_the_store_keeps_results_and_one_row_per_garmin_activity(migrated_engine: Engine) -> None:
    store = SqlResultStore(migrated_engine)
    from_garmin = replace(FIVE_K, garmin_id=1000)

    store.save(TEN_K, NOW)
    store.save(from_garmin, NOW)
    store.save(TEN_K, NOW + timedelta(minutes=1))
    store.save(replace(from_garmin, name="Parkrun"), NOW + timedelta(minutes=2))

    assert store.list() == [TEN_K, TEN_K, replace(from_garmin, name="Parkrun")]


def _manager(store: FakeResultStore, *activities: Activity) -> PaceZoneManager:
    return PaceZoneManager(store, FakeActivityLookup(*activities), lambda: TODAY, lambda: NOW)


class _Steps:
    def approved_step(self, result: Result) -> float:
        return 1.0 if result == TEN_K else 0.0


def test_the_zones_take_the_steps_approved_for_the_latest_result() -> None:
    store = FakeResultStore(TEN_K)
    manager = PaceZoneManager(store, FakeActivityLookup(), lambda: TODAY, lambda: NOW, _Steps())

    assert manager.current() == pace_zones(TEN_K, vdot(TEN_K.distance_m, TEN_K.duration_s) + 1)
    # A new result restarts from its own VDOT.
    assert manager.log(FIVE_K) == pace_zones(FIVE_K)


def test_an_older_result_does_not_change_the_zones() -> None:
    store = FakeResultStore()
    manager = _manager(store)
    assert manager.current() is None

    assert manager.log(FIVE_K) == pace_zones(FIVE_K)
    assert manager.preview(TEN_K) == pace_zones(FIVE_K)
    assert manager.log(TEN_K) == pace_zones(FIVE_K)
    assert store.results == [FIVE_K, TEN_K]


def test_the_preview_equals_the_zones_after_the_log() -> None:
    store = FakeResultStore(TEN_K)
    manager = _manager(store)

    preview = manager.preview(FIVE_K)
    assert store.results == [TEN_K]
    assert manager.log(FIVE_K) == preview
    assert manager.current() == preview


def test_a_result_from_a_garmin_run() -> None:
    manager = _manager(FakeResultStore(), a_run(7, 28, name="Turkey Trot"))

    assert manager.from_activity(7) == Result(6470.0, 2227.0, date(2026, 11, 28), "Turkey Trot", 7)
    with pytest.raises(ActivityNotFoundError):
        manager.from_activity(8)


@pytest.mark.parametrize(
    "result",
    [
        replace(TEN_K, duration_s=0),
        replace(TEN_K, distance_m=1400),
        replace(TEN_K, distance_m=50_000),
        replace(TEN_K, run_on=date(2026, 12, 3)),
    ],
)
def test_an_invalid_result_does_not_save(result: Result) -> None:
    store = FakeResultStore()
    manager = _manager(store)

    with pytest.raises(InvalidResultError):
        manager.preview(result)
    with pytest.raises(InvalidResultError):
        manager.log(result)
    assert store.results == []


@pytest.mark.parametrize(
    "activity",
    [
        replace(a_run(7, 28), distance_m=None),
        replace(a_run(7, 28), type=ActivityType.STRENGTH),
    ],
)
def test_an_activity_with_no_distance_or_not_a_run_is_not_a_result(activity: Activity) -> None:
    store = FakeResultStore()

    with pytest.raises(InvalidResultError):
        _manager(store, activity).from_activity(7)
    assert store.results == []


@pytest.fixture
def client(migrated_engine: Engine) -> Iterator[TestClient]:
    activities = SqlActivityStore(migrated_engine)
    activities.upsert([a_run(7, 28, name="Turkey Trot")])
    manager = PaceZoneManager(
        SqlResultStore(migrated_engine), activities, lambda: TODAY, lambda: NOW
    )
    app = build_app()
    app.dependency_overrides[pace_zone_manager] = lambda: manager
    with TestClient(app) as client:
        yield client


TEN_K_BODY = {"distance_m": 10_000, "duration_s": 2650, "run_on": "2026-11-22", "name": "10K"}


def test_the_api_logs_a_result_and_gives_its_zones(client: TestClient) -> None:
    assert client.get("/api/pace-zones").json() is None

    response = client.post("/api/results", json=TEN_K_BODY)

    assert response.status_code == 201
    body = response.json()
    assert body["method"] == "Daniels VDOT"
    assert body["vdot"] == pytest.approx(46.263, abs=0.001)
    assert body["result"] == {**TEN_K_BODY, "garmin_id": None}
    assert body["zones"][1] == {
        "name": "threshold",
        "slow_s_per_km": pytest.approx(284.89, abs=0.01),
        "fast_s_per_km": pytest.approx(271.75, abs=0.01),
        "heart_rate": None,
    }
    assert [zone["name"] for zone in body["zones"]] == list(PaceZoneName)
    assert client.get("/api/pace-zones").json() == body


def test_each_zone_gets_its_heart_rate_target_once_garmin_gives_the_zones(
    client: TestClient, migrated_engine: Engine
) -> None:
    client.post("/api/results", json=TEN_K_BODY)
    floors = (100, 128, 142, 156, 170)
    SqlHeartRateZoneStore(migrated_engine).upsert([HeartRateZones("RUNNING", floors, NOW)])

    zones = client.get("/api/pace-zones").json()["zones"]

    assert [zone["heart_rate"] for zone in zones] == [
        {"low_zone": 1, "high_zone": 3, "low_bpm": None, "high_bpm": 155},
        {"low_zone": 4, "high_zone": 4, "low_bpm": 156, "high_bpm": 169},
        {"low_zone": 5, "high_zone": 5, "low_bpm": 170, "high_bpm": None},
        None,
    ]


def test_a_faster_log_gives_faster_zones(client: TestClient) -> None:
    slower = client.post("/api/results", json=TEN_K_BODY).json()["zones"]
    faster = client.post("/api/results", json={**TEN_K_BODY, "duration_s": 2500}).json()["zones"]

    for old, new in zip(slower, faster, strict=True):
        assert new["fast_s_per_km"] < old["fast_s_per_km"]


def test_the_api_reads_a_garmin_run_from_the_stored_activity(client: TestClient) -> None:
    body = client.post("/api/results", json={"garmin_id": 7, "duration_s": 1}).json()

    assert body["result"] == {
        "name": "Turkey Trot",
        "distance_m": 6470,
        "duration_s": 2227,
        "run_on": "2026-11-28",
        "garmin_id": 7,
    }
    assert client.post("/api/results", json={"garmin_id": 8}).status_code == 404


@pytest.mark.parametrize(
    "body",
    [
        {**TEN_K_BODY, "duration_s": 0},
        {key: value for key, value in TEN_K_BODY.items() if key != "distance_m"},
        {},
        {**TEN_K_BODY, "run_on": "2026-12-03"},
    ],
)
def test_the_api_rejects_an_invalid_result_and_saves_nothing(
    client: TestClient, body: dict[str, object]
) -> None:
    assert client.post("/api/pace-zones/preview", json=body).status_code == 422
    assert client.post("/api/results", json=body).status_code == 422
    assert client.get("/api/pace-zones").json() is None


def test_a_preview_does_not_save(client: TestClient) -> None:
    response = client.post("/api/pace-zones/preview", json=TEN_K_BODY)

    assert response.status_code == 200
    assert response.json()["result"]["name"] == "10K"
    assert client.get("/api/pace-zones").json() is None
