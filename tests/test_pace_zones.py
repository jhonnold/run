from collections.abc import Iterator
from dataclasses import replace
from datetime import UTC, date, datetime, timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine

from run_app.adapters.db import SqlActivityStore, SqlResultStore
from run_app.api.pace_zones import pace_zone_manager
from run_app.app import build_app
from run_app.errors import ActivityNotFoundError, InvalidResultError
from run_app.managers.pace_zones import PaceZoneManager
from run_app.models import Activity, ActivityType, PaceZoneName, Result
from run_app.pace_zones import latest, pace_zones, vdot
from tests.fakes import FakeActivityLookup, FakeResultStore, a_run

TEN_K = Result(distance_m=10_000, duration_s=2650, run_on=date(2026, 11, 22), name="10K")
FIVE_K = Result(distance_m=5000, duration_s=1200, run_on=date(2026, 11, 29), name="Park 5K")
TODAY = date(2026, 12, 2)
NOW = datetime(2026, 12, 2, 18, tzinfo=UTC)


def test_the_vdot_matches_the_daniels_tables() -> None:
    # The tables put a 19:57 5K at VDOT 50 and a 3:29:22 marathon at VDOT 45.
    assert vdot(5000, 1197) == pytest.approx(49.95, abs=0.01)
    assert vdot(42_195, 12_600) == pytest.approx(44.55, abs=0.01)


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
    }
    assert [zone["name"] for zone in body["zones"]] == list(PaceZoneName)
    assert client.get("/api/pace-zones").json() == body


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
