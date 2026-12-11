from collections.abc import Iterator
from datetime import UTC, date, datetime

import pytest
from fastapi.testclient import TestClient

from run_app.api.predictions import prediction_manager
from run_app.app import build_app
from run_app.errors import InvalidEventError
from run_app.managers.baseline import BaselineManager
from run_app.managers.pace_zones import PaceZoneManager
from run_app.managers.predictions import PredictionManager
from run_app.models import BaselineCorrections, Result
from tests.fakes import FakeActivityLookup, FakeResultStore, FakeSettingsStore

TODAY = date(2026, 12, 4)
NOW = datetime(2026, 12, 4, 18, tzinfo=UTC)
TEN_K = Result(distance_m=10_000, duration_s=2650, run_on=date(2026, 11, 22), name="10K")
HALF = 21_097.5


class _Step:
    def __init__(self, step: float) -> None:
        self.step = step

    def approved_step(self, result: Result) -> float:
        return self.step if result == TEN_K else 0.0


def _manager(*, result: bool = True, baseline: bool = True, step: float = 0) -> PredictionManager:
    settings = FakeSettingsStore()
    settings.baseline = BaselineCorrections(40_000, 5, 10_000, 360) if baseline else None
    results = FakeResultStore(*([TEN_K] if result else []))
    zones = PaceZoneManager(results, FakeActivityLookup(), lambda: TODAY, lambda: NOW, _Step(step))
    return PredictionManager(
        zones,
        BaselineManager(FakeActivityLookup(), settings, lambda: TODAY),
    )


def test_the_prediction_uses_the_latest_result_and_the_longest_run() -> None:
    prediction = _manager().predict(HALF)

    assert prediction is not None
    assert (prediction.fast_s, prediction.slow_s, prediction.goal_s) == (5924, 6166, 5940)
    assert (prediction.result, prediction.longest_run_m) == (TEN_K, 10_000)


def test_an_approved_trend_step_moves_the_prediction() -> None:
    faster = _manager(step=1).predict(HALF)
    slower = _manager(step=-1).predict(HALF)

    assert faster is not None
    assert slower is not None
    assert faster.fast_s < 5924 < slower.fast_s
    assert faster.result == TEN_K


@pytest.mark.parametrize(("result", "baseline"), [(False, True), (True, False)])
def test_no_prediction_without_a_result_or_a_baseline(*, result: bool, baseline: bool) -> None:
    assert _manager(result=result, baseline=baseline).predict(HALF) is None


@pytest.mark.parametrize("distance_m", [3000, 42_196])
def test_a_distance_out_of_the_event_limits_is_invalid(distance_m: float) -> None:
    with pytest.raises(InvalidEventError):
        _manager().predict(distance_m)


def _client(manager: PredictionManager) -> Iterator[TestClient]:
    app = build_app()
    app.dependency_overrides[prediction_manager] = lambda: manager
    with TestClient(app) as client:
        yield client


@pytest.fixture
def client() -> Iterator[TestClient]:
    yield from _client(_manager())


@pytest.fixture
def empty_client() -> Iterator[TestClient]:
    yield from _client(_manager(result=False))


def test_the_api_gives_the_predicted_range(client: TestClient) -> None:
    response = client.get("/api/predictions", params={"distance_m": HALF})

    assert response.status_code == 200
    assert response.json() == {
        "method": "Daniels VDOT equivalent time",
        "distance_m": HALF,
        "time_s": pytest.approx(6045.3, abs=0.1),
        "fast_s": 5924,
        "slow_s": 6166,
        "goal_s": 5940,
        "result": {
            "name": "10K",
            "distance_m": 10_000,
            "duration_s": 2650,
            "run_on": "2026-11-22",
            "garmin_id": None,
        },
        "longest_run_m": 10_000,
    }


def test_the_api_gives_null_without_a_result(empty_client: TestClient) -> None:
    response = empty_client.get("/api/predictions", params={"distance_m": HALF})

    assert response.status_code == 200
    assert response.json() is None


@pytest.mark.parametrize("params", [{"distance_m": 3000}, {}])
def test_the_api_rejects_a_distance_out_of_the_limits(
    client: TestClient, params: dict[str, float]
) -> None:
    response = client.get("/api/predictions", params=params)

    assert response.status_code == 422
