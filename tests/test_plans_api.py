import json
from collections.abc import AsyncIterator, Generator, Iterator
from contextlib import contextmanager
from dataclasses import replace
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

import pytest
from claude_agent_sdk import ClaudeAgentOptions, ResultMessage
from fastapi.testclient import TestClient
from sqlalchemy import Engine

from run_app.adapters.claude import ClaudeProposer
from run_app.adapters.claude_fake import GeneratedProposer
from run_app.adapters.claude_prompt import parse_proposal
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
from run_app.lifting import FULL_GYM, heavy_legs, suggest
from run_app.managers.baseline import BaselineManager
from run_app.managers.pace_zones import PaceZoneManager
from run_app.managers.plans import PlanManager
from run_app.managers.settings import SettingsManager
from run_app.models import (
    BaselineCorrections,
    BaselineValues,
    DistanceUnit,
    EquipmentProfile,
    Event,
    GearKey,
    Guardrail,
    GuardrailContext,
    HomeGym,
    LiftRequest,
    PlanState,
    ProposalRequest,
    Result,
    Weekday,
    WeightUnit,
)
from run_app.plan import DETAIL_WEEKS, plan_start
from tests.plans import (
    GEAR,
    HALF,
    LB_KG,
    MILE_M,
    STARTS_ON,
    TEMPLATE,
    ZONES,
    design_plan,
    without_lifts,
)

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
    SqlSettingsStore(migrated_engine).save_home_gym(HomeGym(GEAR))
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
    assert [s.exercises for s in plan.lifts] == [s.exercises for s in design_plan().lifts]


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


def _build(client: TestClient) -> int:
    client.post("/api/plan-builds", json=HALF_BODY)
    plan_id: int = client.get("/api/plans").json()["pending"]["id"]
    return plan_id


def test_the_runner_approves_the_new_plan_and_it_replaces_the_active_plan(
    client: TestClient, migrated_engine: Engine
) -> None:
    assert client.get("/api/plans").json() == {"active": None, "pending": None}
    first = _build(client)
    assert client.get("/api/plans").json()["active"] is None

    approved = client.post(f"/api/plans/{first}/approve")

    assert approved.status_code == 200
    active = approved.json()["active"]
    assert (active["id"], active["state"], approved.json()["pending"]) == (first, "active", None)
    assert (len(active["weeks"]), active["weeks"][0]["phase"]) == (16, "base")
    assert active["sessions"][0]["pace_zone"] == "easy"
    assert [w["lift_sets"] for w in active["weeks"][:3]] == [20, 0, 20]
    monday, friday = active["lifts"]
    assert {k: v for k, v in monday.items() if k not in {"id", "exercises"}} == {
        "on": "2026-12-07",
        "description": "Legs + core",
        "minutes": 25.0,
        "groups": ["legs", "core", "upper"],
        "heavy_legs": True,
        "state": "planned",
        "profile": "home",
        "marked_at": None,
        "marked_min": None,
    }
    assert isinstance(monday["id"], int)
    assert monday["exercises"][0] == {
        "exercise": "goblet_squat",
        "name": "Goblet squat",
        "group": "legs",
        "timed": False,
        "sets": 3,
        "reps": 8,
        "load_kg": pytest.approx(25 * LB_KG),
    }
    assert friday["heavy_legs"] is False
    assert (friday["exercises"][2]["name"], friday["exercises"][2]["timed"]) == ("Side plank", True)
    assert active["event"] == HALF_BODY
    second = _build(client)
    client.post(f"/api/plans/{second}/approve")
    old = SqlPlanStore(migrated_engine).get(first)
    assert old is not None
    assert old.state is PlanState.REPLACED


def test_the_runner_rejects_the_new_plan(client: TestClient) -> None:
    plan_id = _build(client)

    rejected = client.post(f"/api/plans/{plan_id}/reject")

    assert rejected.json() == {"active": None, "pending": None}
    again = client.post(f"/api/plans/{plan_id}/approve")
    assert again.status_code == 409
    assert again.json()["detail"] == "This plan is not waiting for approval."
    assert client.post("/api/plans/999/reject").status_code == 404


def test_a_plan_that_fails_the_guardrails_now_stays_pending(
    client: TestClient, migrated_engine: Engine
) -> None:
    build = SqlPlanBuildStore(migrated_engine).start(HALF, NOW)
    invalid = parse_proposal(
        json.loads((FIXTURES / "proposal-invalid.json").read_text()),
        STARTS_ON,
        DistanceUnit.MILES,
        WeightUnit.POUNDS,
    )
    plan = SqlPlanStore(migrated_engine).add_pending(build.id, invalid, STARTS_ON, 24 * MILE_M, NOW)

    response = client.post(f"/api/plans/{plan.id}/approve")

    assert response.status_code == 409
    assert "of the week (max 33%)" in response.json()["detail"]
    plans = client.get("/api/plans").json()
    assert (plans["active"], plans["pending"]["id"]) == (None, plan.id)


def test_a_plan_from_before_lifting_sessions_has_none(
    client: TestClient, migrated_engine: Engine
) -> None:
    build = SqlPlanBuildStore(migrated_engine).start(HALF, NOW)
    old = without_lifts(design_plan())
    SqlPlanStore(migrated_engine).add_pending(build.id, old, STARTS_ON, 24 * MILE_M, NOW)

    pending = client.get("/api/plans").json()["pending"]

    assert pending["lifts"] == []
    assert {w["lift_sets"] for w in pending["weeks"]} == {0}


def test_the_guardrail_values(client: TestClient) -> None:
    limits = client.get("/api/guardrails").json()

    assert limits["weekly_increase_max"] == 0.1
    assert (limits["heavy_leg_sets"], limits["lifting_drop_max"]) == (6, 0.75)
    assert limits["minutes_per_set"] == 2.5
    assert limits["long_run_share_max"] == pytest.approx(1 / 3)
    assert limits["taper_weeks"][1] == {"max_distance_m": 21_100, "weeks": 3}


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
    # The default template lifts on Tuesday and Thursday, with body weight exercises only.
    plan = SqlPlanStore(migrated_engine).get(latest["plan_id"])
    assert plan is not None
    assert [lift.on.strftime("%a") for lift in plan.lifts] == ["Tue", "Thu"] * 2
    assert all(e.load_kg == 0 for lift in plan.lifts for e in lift.exercises)


@pytest.mark.parametrize(
    ("distance_m", "weeks", "weekly_mi"),
    [
        (5000, 4, 24),
        (HALF.distance_m, 16, 24),
        (HALF.distance_m, 16, 18),
        (42_195, 30, 24),
        (42_195, 4, 24),
        (HALF.distance_m, 4, 24),
        (5000, 16, 60),
    ],
)
@pytest.mark.parametrize(
    ("lifting_days", "gear"),
    [
        (TEMPLATE.lifting_days, GEAR),
        # The day before the threshold run and the day before the long run: light legs.
        (frozenset({Weekday.WEDNESDAY, Weekday.SATURDAY}), GEAR),
        (frozenset[Weekday](), GEAR),
        (TEMPLATE.lifting_days, None),
    ],
)
def test_the_generated_proposal_passes_and_its_first_retry_try_breaks_one_long_run(
    distance_m: float,
    weeks: int,
    weekly_mi: float,
    lifting_days: frozenset[Weekday],
    gear: frozenset[GearKey] | None,
) -> None:
    event = Event("Race", distance_m, STARTS_ON + timedelta(weeks=weeks - 1, days=6), 3600 * 4)
    baseline = BaselineValues(weekly_mi * MILE_M, 5, 10 * MILE_M, 372.8)
    template = replace(TEMPLATE, lifting_days=lifting_days)
    exercises = () if gear is None else tuple(suggest(gear))
    request = ProposalRequest(
        event,
        STARTS_ON,
        weeks,
        DistanceUnit.MILES,
        baseline,
        ZONES,
        template,
        exercises=exercises,
    )
    context = GuardrailContext(
        event,
        STARTS_ON,
        template,
        baseline.weekly_distance_m,
        ZONES,
        frozenset(e.key for e in exercises),
        gym_exercises=frozenset(e.key for e in suggest(FULL_GYM)),
    )

    proposal = GeneratedProposer().propose(request)

    assert check(proposal, context) == []
    assert len(proposal.weeks) == weeks
    assert len(proposal.lifts) == len(lifting_days) * DETAIL_WEEKS * bool(exercises)
    broken = GeneratedProposer(retry=True).propose(request)
    assert [f.guardrail for f in check(broken, context)] == [Guardrail.LONG_RUN_SHARE]
    # Each lift switches to the gym and back home with other exercises, and still passes.
    allowed = {EquipmentProfile.HOME: exercises, EquipmentProfile.GYM: tuple(suggest(FULL_GYM))}
    for lift in proposal.lifts:
        switched = lift
        for profile in (EquipmentProfile.GYM, EquipmentProfile.HOME):
            sets = sum(e.sets for e in switched.exercises)
            lift_request = LiftRequest(
                switched,
                profile,
                allowed[profile],
                (),
                sets,
                heavy_legs=False,
                max_session_min=60,
                weight=WeightUnit.POUNDS,
            )
            rebuilt = GeneratedProposer(retry=True).propose_lift(lift_request)
            lifts = tuple(rebuilt if other.on == lift.on else other for other in proposal.lifts)
            assert check(replace(proposal, lifts=lifts), context) == []
            assert rebuilt.profile == profile
            assert sum(e.sets for e in rebuilt.exercises) == sets
            assert heavy_legs(rebuilt) == heavy_legs(lift)
            assert {e.exercise for e in rebuilt.exercises}.isdisjoint(
                {e.exercise for e in switched.exercises}
            )
            switched = rebuilt
