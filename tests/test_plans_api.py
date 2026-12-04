import json
from collections.abc import AsyncIterator, Generator, Iterator
from contextlib import contextmanager
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

import pytest
from claude_agent_sdk import ClaudeAgentOptions, ResultMessage
from fastapi.testclient import TestClient
from sqlalchemy import Engine

from run_app.adapters.claude import ClaudeProposer
from run_app.adapters.claude_fake import GeneratedProposer
from run_app.adapters.db import (
    SqlActivityStore,
    SqlPlanBuildStore,
    SqlPlanStore,
    SqlResultStore,
    SqlSettingsStore,
)
from run_app.api.plans import plan_manager
from run_app.app import build_app
from run_app.guardrails import check
from run_app.managers.baseline import BaselineManager
from run_app.managers.pace_zones import PaceZoneManager
from run_app.managers.plans import PlanManager
from run_app.managers.settings import SettingsManager
from run_app.models import (
    BaselineCorrections,
    BaselineValues,
    DistanceUnit,
    Event,
    Guardrail,
    GuardrailContext,
    PlanState,
    ProposalRequest,
    Result,
)
from run_app.plan import plan_start
from tests.plans import HALF, MILE_M, STARTS_ON, TEMPLATE, ZONES, design_plan

TODAY = date(2026, 12, 4)
NOW = datetime(2026, 12, 4, 18, tzinfo=UTC)
FIXTURES = Path(__file__).parent / "fixtures"
HALF_BODY = {"name": "Spring Half", "distance_m": 21_097.5, "run_on": "2027-03-28", "goal_s": 6300}
CORRECTIONS = BaselineCorrections(24 * MILE_M, 5, 10 * MILE_M, 372.8)
RESULT = Result(21_097.5, 6300, date(2026, 11, 1), "Half")


async def _claude(*, prompt: str, options: ClaudeAgentOptions) -> AsyncIterator[object]:
    """Answer with the valid proposal, as the SDK does: a result with the structured output."""
    del prompt, options
    answer = json.loads((FIXTURES / "proposal-valid.json").read_text())
    yield ResultMessage("success", 2600, 2400, False, 2, "session", structured_output=answer)  # noqa: FBT003


@contextmanager
def _client(engine: Engine, tmp_path: Path) -> Generator[TestClient]:
    settings = SqlSettingsStore(engine)
    activities = SqlActivityStore(engine)
    manager = PlanManager(
        ClaudeProposer("claude", None, tmp_path, query=_claude),
        SqlPlanStore(engine),
        SqlPlanBuildStore(engine),
        baseline=BaselineManager(activities, settings, lambda: TODAY),
        zones=PaceZoneManager(SqlResultStore(engine), activities, lambda: TODAY, lambda: NOW),
        settings=SettingsManager(settings),
        today=lambda: TODAY,
        now=lambda: NOW,
    )
    app = build_app()
    app.dependency_overrides[plan_manager] = lambda: manager
    with TestClient(app) as client:
        yield client


@pytest.fixture
def client(migrated_engine: Engine, tmp_path: Path) -> Iterator[TestClient]:
    SqlResultStore(migrated_engine).save(RESULT, NOW)
    SqlSettingsStore(migrated_engine).save_weekly_template(TEMPLATE)
    SqlSettingsStore(migrated_engine).save_baseline(CORRECTIONS)
    with _client(migrated_engine, tmp_path) as client:
        yield client


def test_a_build_runs_in_the_background_and_the_plan_waits(
    client: TestClient, migrated_engine: Engine
) -> None:
    assert client.get("/api/plan-builds/latest").json() is None

    started = client.post("/api/plan-builds", json=HALF_BODY)

    assert started.status_code == 202
    assert started.json()["state"] == "running"
    assert started.json()["event"] == HALF_BODY
    latest = client.get("/api/plan-builds/latest").json()
    assert (latest["state"], latest["tries"], latest["error"]) == ("ready", [], None)
    plan = SqlPlanStore(migrated_engine).get(latest["plan_id"])
    assert plan is not None
    assert (plan.state, len(plan.weeks)) == (PlanState.PENDING, 16)
    # The weeks of the valid proposal: the build asked the fake Claude, not the app's proposer.
    assert [w.volume_m for w in plan.weeks] == [w.volume_m for w in design_plan().weeks]


def test_one_build_at_a_time(client: TestClient, migrated_engine: Engine) -> None:
    SqlPlanBuildStore(migrated_engine).start(HALF, NOW)

    response = client.post("/api/plan-builds", json=HALF_BODY)

    assert response.status_code == 409
    assert response.json()["detail"] == "A plan build is already running."


def test_a_build_needs_pace_zones(migrated_engine: Engine, tmp_path: Path) -> None:
    with _client(migrated_engine, tmp_path) as client:
        response = client.post("/api/plan-builds", json=HALF_BODY)

    assert response.status_code == 409
    assert "race or time trial" in response.json()["detail"]


def test_an_event_out_of_range_is_rejected(client: TestClient) -> None:
    response = client.post("/api/plan-builds", json={**HALF_BODY, "distance_m": 1000})

    assert response.status_code == 422
    assert response.json()["detail"] == "Enter a distance from 5K to the marathon."


def test_the_fake_retry_proposer_fails_once_then_passes(
    migrated_engine: Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("RUN_PROPOSER", "fake-retry")
    SqlResultStore(migrated_engine).save(RESULT, NOW)
    SqlSettingsStore(migrated_engine).save_baseline(CORRECTIONS)
    today = datetime.now(UTC).astimezone().date()  # the app's today, in local time
    event_on = plan_start(today) + timedelta(weeks=15, days=6)

    with TestClient(build_app()) as client:
        started = client.post("/api/plan-builds", json={**HALF_BODY, "run_on": str(event_on)})
        assert started.status_code == 202
        latest = client.get("/api/plan-builds/latest").json()

    assert latest["state"] == "ready"
    [first] = latest["tries"]
    assert {f["guardrail"] for f in first["failures"]} == {"long_run_share"}


@pytest.mark.parametrize(
    ("distance_m", "weeks", "weekly_mi"),
    [
        (5000, 4, 24),
        (HALF.distance_m, 16, 24),
        (HALF.distance_m, 16, 18),
        (42_195, 30, 24),
        (42_195, 4, 24),
        (5000, 16, 60),
    ],
)
def test_the_generated_proposal_passes_and_its_first_retry_try_breaks_one_long_run(
    distance_m: float, weeks: int, weekly_mi: float
) -> None:
    event = Event("Race", distance_m, STARTS_ON + timedelta(weeks=weeks - 1, days=6), 3600 * 4)
    baseline = BaselineValues(weekly_mi * MILE_M, 5, 10 * MILE_M, 372.8)
    request = ProposalRequest(
        event, STARTS_ON, weeks, DistanceUnit.MILES, baseline, ZONES, TEMPLATE
    )
    context = GuardrailContext(event, STARTS_ON, TEMPLATE, baseline.weekly_distance_m, ZONES)

    proposal = GeneratedProposer().propose(request)

    assert check(proposal, context) == []
    assert len(proposal.weeks) == weeks
    broken = GeneratedProposer(retry=True).propose(request)
    assert [f.guardrail for f in check(broken, context)] == [Guardrail.LONG_RUN_SHARE]
