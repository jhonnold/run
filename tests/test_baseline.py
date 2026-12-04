from collections.abc import Iterator
from dataclasses import replace
from datetime import UTC, date, datetime, timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine

from run_app.adapters.db import SqlActivityStore, SqlSettingsStore
from run_app.api.settings import baseline_manager
from run_app.app import build_app
from run_app.baseline import effective_values, propose_baseline
from run_app.errors import InvalidBaselineError
from run_app.managers.baseline import BaselineManager
from run_app.models import Activity, ActivityType, BaselineCorrections, BaselineProposal
from tests.fakes import FakeActivityLookup, FakeSettingsStore

TODAY = date(2026, 12, 2)
"""A Wednesday. This week starts on Monday, November 30."""
THIS_WEEK = date(2026, 11, 30)


def _run(day: date, km: float, pace_s_per_km: float = 330, garmin_id: int = 0) -> Activity:
    start = datetime(day.year, day.month, day.day, 7)  # noqa: DTZ001 - local time, no offset
    return Activity(
        garmin_id=garmin_id or day.toordinal(),
        type=ActivityType.RUN,
        name="Run",
        started_at_local=start,
        started_at_utc=start.replace(tzinfo=UTC),
        duration_s=km * pace_s_per_km,
        distance_m=km * 1000,
    )


def _weeks_back(weeks: int, day: int = 2) -> date:
    """A day of the week `weeks` weeks before this week. Day 0 is Monday."""
    return THIS_WEEK - timedelta(weeks=weeks) + timedelta(days=day)


def _proposal(*activities: Activity) -> BaselineProposal:
    proposal = propose_baseline(activities, TODAY).proposal
    assert proposal is not None
    return proposal


def test_the_chart_has_the_12_weeks_of_the_activities_page_with_this_week_last() -> None:
    baseline = propose_baseline(
        [
            _run(date(2026, 9, 13), 9),  # A Sunday, the day before the first week.
            _run(date(2026, 9, 14), 5),
            _run(date(2026, 11, 23), 4),  # A Monday.
            _run(date(2026, 11, 29), 6),  # The Sunday of the same week.
            _run(TODAY, 3),
        ],
        TODAY,
    )

    assert [week.start for week in baseline.weeks] == [
        date(2026, 9, 14) + timedelta(weeks=index) for index in range(12)
    ]
    assert baseline.weeks[0].meters == 5000
    assert baseline.weeks[-2].meters == pytest.approx(10000)
    assert baseline.weeks[-1].meters == 3000
    assert [baseline.weeks[i].longest_m for i in (0, 1, -2, -1)] == [5000, 0, 6000, 3000]


def test_strength_activities_and_runs_with_no_distance_do_not_count() -> None:
    run = _run(_weeks_back(1), 5)
    strength = Activity(
        garmin_id=1,
        type=ActivityType.STRENGTH,
        name="Strength",
        started_at_local=run.started_at_local,
        started_at_utc=run.started_at_utc,
        duration_s=1800,
        distance_m=2000,
    )
    treadmill = Activity(
        garmin_id=2,
        type=ActivityType.RUN,
        name="Treadmill",
        started_at_local=run.started_at_local,
        started_at_utc=run.started_at_utc,
        duration_s=1800,
    )

    baseline = propose_baseline([run, strength, treadmill], TODAY)

    assert baseline.weeks[-2].meters == 5000


def test_with_fewer_than_4_full_weeks_of_runs_there_is_no_proposal() -> None:
    baseline = propose_baseline(
        [_run(_weeks_back(3), 5), _run(_weeks_back(1), 5), _run(TODAY, 5)],
        TODAY,
    )

    assert baseline.history_weeks == 3
    assert baseline.proposal is None


def test_with_no_runs_there_is_no_proposal() -> None:
    baseline = propose_baseline([], TODAY)

    assert baseline.history_weeks == 0
    assert baseline.proposal is None
    assert len(baseline.weeks) == 12


def test_the_averages_divide_by_the_full_weeks_from_the_first_run() -> None:
    runs = [_run(_weeks_back(weeks), 8) for weeks in (5, 4, 3, 2, 1)]
    runs.append(_run(_weeks_back(1, day=5), 12))
    runs.append(_run(TODAY, 30))  # This week does not count.

    baseline = propose_baseline(runs, TODAY)

    assert baseline.history_weeks == 5
    assert baseline.proposal is not None
    values = baseline.proposal.values
    assert values.weekly_distance_m == pytest.approx(52000 / 5)
    assert values.runs_per_week == pytest.approx(6 / 5)


def test_a_long_history_is_averaged_over_the_11_full_weeks() -> None:
    runs = [_run(_weeks_back(weeks), 10) for weeks in range(1, 12)]

    baseline = propose_baseline(runs, TODAY)

    assert baseline.history_weeks == 11
    assert baseline.proposal is not None
    assert baseline.proposal.values.weekly_distance_m == pytest.approx(10000)


def test_the_longest_run_has_its_date() -> None:
    proposal = _proposal(
        _run(_weeks_back(6), 8),
        _run(_weeks_back(3, day=5), 16),
        _run(_weeks_back(1), 10),
    )

    assert proposal.values.longest_run_m == 16000
    assert proposal.longest_run_on == date(2026, 11, 14)


def test_the_easy_pace_is_the_median_of_the_slower_half_of_the_runs() -> None:
    proposal = _proposal(
        _run(_weeks_back(5), 5, pace_s_per_km=300, garmin_id=1),
        _run(_weeks_back(4), 5, pace_s_per_km=390, garmin_id=2),
        _run(_weeks_back(3), 5, pace_s_per_km=330, garmin_id=3),
        _run(_weeks_back(2), 5, pace_s_per_km=360, garmin_id=4),
        _run(_weeks_back(1), 5, pace_s_per_km=240, garmin_id=5),
    )

    assert proposal.easy_runs == 3
    assert proposal.values.easy_pace_s_per_km == pytest.approx(360)


def test_the_manager_reads_only_the_weeks_of_the_chart() -> None:
    manager = BaselineManager(
        FakeActivityLookup(*(_run(_weeks_back(weeks), 5) for weeks in range(1, 15))),
        FakeSettingsStore(),
        lambda: TODAY,
    )

    baseline = manager.baseline()

    assert baseline.proposed.history_weeks == 11
    assert baseline.corrections == BaselineCorrections()
    proposal = baseline.proposed.proposal
    assert proposal is not None
    assert effective_values(baseline) == proposal.values
    corrected = manager.save_corrections(BaselineCorrections(runs_per_week=6))
    assert effective_values(corrected) == replace(proposal.values, runs_per_week=6)


def test_with_no_proposal_the_runner_must_enter_each_value() -> None:
    store = FakeSettingsStore()
    manager = BaselineManager(FakeActivityLookup(), store, lambda: TODAY)

    with pytest.raises(InvalidBaselineError, match="Enter each value"):
        manager.save_corrections(BaselineCorrections(weekly_distance_m=30000))
    assert store.baseline is None
    assert effective_values(manager.baseline()) is None

    corrections = BaselineCorrections(30000, 4, 12000, 360)
    assert manager.save_corrections(corrections).corrections == corrections
    assert store.baseline == corrections


@pytest.fixture
def client(migrated_engine: Engine) -> Iterator[TestClient]:
    activities = SqlActivityStore(migrated_engine)
    activities.upsert([_run(_weeks_back(weeks), 8, garmin_id=weeks) for weeks in range(1, 6)])
    manager = BaselineManager(activities, SqlSettingsStore(migrated_engine), lambda: TODAY)
    app = build_app()
    app.dependency_overrides[baseline_manager] = lambda: manager
    with TestClient(app) as client:
        yield client


def test_the_api_gives_the_weeks_and_the_proposal(client: TestClient) -> None:
    body = client.get("/api/settings/baseline").json()

    assert len(body["weeks"]) == 12
    assert body["weeks"][-2] == {"start": "2026-11-23", "meters": 8000}
    assert body["history_weeks"] == 5
    assert body["proposed"] == {
        "weekly_distance_m": 8000,
        "runs_per_week": 1,
        "longest_run_m": 8000,
        "easy_pace_s_per_km": 330,
        "longest_run_on": "2026-11-25",
        "easy_runs": 3,
    }
    assert body["corrections"] == {
        "weekly_distance_m": None,
        "runs_per_week": None,
        "longest_run_m": None,
        "easy_pace_s_per_km": None,
    }


def test_the_api_keeps_a_correction(client: TestClient) -> None:
    saved = client.put("/api/settings/baseline", json={"runs_per_week": 4.5}).json()

    assert saved["corrections"]["runs_per_week"] == 4.5
    assert client.get("/api/settings/baseline").json() == saved


@pytest.mark.parametrize(
    "body",
    [{"weekly_distance_m": 0}, {"runs_per_week": 22}, {"easy_pace_s_per_km": 60}],
)
def test_the_api_rejects_a_value_out_of_range(client: TestClient, body: dict[str, float]) -> None:
    assert client.put("/api/settings/baseline", json=body).status_code == 422
