import json
import time
from collections import Counter
from collections.abc import AsyncIterator, Callable, Generator, Iterator, Mapping
from contextlib import contextmanager
from dataclasses import replace
from datetime import UTC, date, datetime, timedelta
from itertools import product
from pathlib import Path

import pytest
from claude_agent_sdk import ClaudeAgentOptions, ResultMessage
from fastapi.testclient import TestClient
from sqlalchemy import Engine, text

from run_app.adapters.claude import ClaudeProposer
from run_app.adapters.claude_fake import GeneratedProposer
from run_app.adapters.claude_prompt import parse_proposal
from run_app.adapters.db import (
    SqlActivityStore,
    SqlAdjustmentStore,
    SqlDisruptionStore,
    SqlPlanBuildStore,
    SqlPlanStore,
    SqlResultStore,
    SqlSettingsStore,
    SqlSickStore,
)
from run_app.api.plans import plan_manager
from run_app.app import build_app
from run_app.disruptions import rule_changes
from run_app.guardrail_limits import (
    LIGHT_QUALITY_SHARE_MAX,
    LONG_RUN_SHARE_MAX,
    MAINTENANCE_LIFTS,
    TOLERANCE,
    WEEKLY_INCREASE_MAX,
    WEEKLY_TARGET_MATCH,
)
from run_app.guardrails import HARD_RUNS, check
from run_app.lifting import FULL_GYM, heavy_legs, suggest
from run_app.managers.adjustments import RESTARTED
from run_app.managers.baseline import BaselineManager
from run_app.managers.originals import OriginalRuns
from run_app.managers.pace_zones import PaceZoneManager
from run_app.managers.plans import PlanManager
from run_app.managers.poller import TickLinker
from run_app.managers.settings import SettingsManager
from run_app.managers.sync import SyncManager
from run_app.models import (
    AdjustmentStatus,
    BaselineCorrections,
    BaselineValues,
    BuildState,
    Disruption,
    DisruptionMode,
    DistanceUnit,
    EquipmentProfile,
    Event,
    GearKey,
    Guardrail,
    GuardrailContext,
    HandMark,
    HomeGym,
    LiftRequest,
    PaceZoneName,
    Phase,
    Plan,
    PlanKind,
    PlanState,
    Proposal,
    ProposalRequest,
    Result,
    RunType,
    SessionState,
    SkeletonWeek,
    Trigger,
    TriggerKind,
    TuneUpRace,
    Weekday,
    WeeklyTemplate,
    WeightUnit,
)
from run_app.pace_zones import pace_zones
from run_app.plan import (
    DETAIL_WEEKS,
    MAINTENANCE_WEEKS,
    MAX_TARGET_M,
    MIN_TARGET_M,
    merged,
    plan_start,
    split_on,
    week_of,
    window_end,
    with_tune_ups,
)
from run_app.plan_types import PLAN_TYPES
from run_app.recovery import block_start, recovery_block
from run_app.weekly_review import reviewed_monday
from tests.fakes import a_run, a_strength
from tests.plans import (
    GEAR,
    HALF,
    LB_KG,
    MILE_M,
    STARTS_ON,
    TEMPLATE,
    ZONES,
    day,
    design_plan,
    without_lifts,
)
from tests.plans import (
    active as stored_plan,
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


def _manager(
    engine: Engine, proposer: ClaudeProposer | GeneratedProposer, today: date = TODAY
) -> PlanManager:
    settings = SqlSettingsStore(engine)
    activities = SqlActivityStore(engine)
    return PlanManager(
        proposer,
        SqlPlanStore(engine),
        SqlPlanBuildStore(engine),
        baseline=BaselineManager(activities, settings, lambda: TODAY),
        zones=PaceZoneManager(SqlResultStore(engine), activities, lambda: TODAY, lambda: NOW),
        settings=SettingsManager(settings),
        today=lambda: today,
        now=lambda: NOW,
        originals=OriginalRuns(SqlDisruptionStore(engine), SqlPlanStore(engine)),
    )


@contextmanager
def _client(
    engine: Engine, tmp_path: Path, proposer: GeneratedProposer | None = None
) -> Generator[TestClient]:
    manager = _manager(engine, proposer or ClaudeProposer("claude", None, tmp_path, query=_claude))
    app = build_app()
    app.dependency_overrides[plan_manager] = lambda: manager
    with TestClient(app) as client:
        yield client


def _save_inputs(engine: Engine) -> None:
    SqlResultStore(engine).save(RESULT, NOW)
    SqlSettingsStore(engine).save_weekly_template(TEMPLATE)
    SqlSettingsStore(engine).save_baseline(CORRECTIONS)
    SqlSettingsStore(engine).save_home_gym(HomeGym(GEAR))


@pytest.fixture
def client(migrated_engine: Engine, tmp_path: Path) -> Iterator[TestClient]:
    _save_inputs(migrated_engine)
    with _client(migrated_engine, tmp_path) as client:
        yield client


@pytest.fixture
def generated(migrated_engine: Engine, tmp_path: Path) -> Iterator[TestClient]:
    """A client whose builds ask the fake proposer, which builds maintenance plans too."""
    _save_inputs(migrated_engine)
    with _client(migrated_engine, tmp_path, GeneratedProposer()) as client:
        yield client


def test_a_build_runs_in_the_background_and_the_plan_waits(
    client: TestClient, migrated_engine: Engine
) -> None:
    assert client.get("/api/plan-builds/latest").json() is None

    started = client.post("/api/plan-builds", json=HALF_BODY)

    assert started.status_code == 202
    assert started.json()["state"] == "running"
    assert started.json()["event"] == {**HALF_BODY, "tune_ups": []}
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
        maintenance = client.post("/api/plan-builds/maintenance", json=_target(20))

    assert response.status_code == 409
    assert "race or time trial" in response.json()["detail"]
    assert (maintenance.status_code, maintenance.json()["detail"]) == (
        409,
        response.json()["detail"],
    )


def test_an_event_out_of_range_is_rejected(client: TestClient) -> None:
    response = client.post("/api/plan-builds", json={**HALF_BODY, "distance_m": 1000})

    assert response.status_code == 422
    assert response.json()["detail"] == "Enter a distance from 5K to the marathon."


WINTER_HALF = {"name": "Winter Half", "distance_m": 21_097.5, "run_on": "2027-02-26"}
"""A tune-up race on Friday of week 12."""


def test_the_tune_up_races_rebuild_the_active_event_plan(
    client: TestClient, migrated_engine: Engine
) -> None:
    def save(*races: dict[str, str | float]) -> tuple[int, str]:
        response = client.post("/api/plan-builds/tune-ups", json={"tune_ups": list(races)})
        return response.status_code, response.json()["detail"]

    assert save(WINTER_HALF) == (
        409,
        "Tune-up races need an event plan. Add a goal event first.",
    )
    client.post(f"/api/plans/{_build(client)}/approve")
    second = _build(client)
    assert save(WINTER_HALF) == (
        409,
        "A new plan waits for your approval. Approve or reject it first.",
    )
    client.post(f"/api/plans/{second}/reject")
    builds = SqlPlanBuildStore(migrated_engine)
    builds.start(HALF, NOW)
    assert save(WINTER_HALF) == (409, "A plan build is already running.")
    builds.abandon_running(NOW, "Stopped.")
    assert save({**WINTER_HALF, "run_on": "2027-03-27"}) == (
        422,
        (
            "Pick a date for the tune-up race from Monday December 7 to Sunday March 21: in a "
            "week that has not started, before the event week."
        ),
    )

    started = client.post("/api/plan-builds/tune-ups", json={"tune_ups": [WINTER_HALF]})

    assert started.status_code == 202
    assert started.json()["event"] == {**HALF_BODY, "tune_ups": [WINTER_HALF]}
    pending = client.get("/api/plans").json()["pending"]
    assert pending["event"]["tune_ups"] == [WINTER_HALF]
    assert [s for s in pending["sessions"] if s["run_type"] == "race"] == [
        {
            "id": pending["sessions"][-1]["id"],
            "on": "2027-02-26",
            "run_type": "race",
            "distance_m": 21_097.5,
            "pace_zone": "threshold",
            "description": "Winter Half",
            "state": "planned",
            "activity": None,
            "steps": [],
            "original": None,
            "carried_from": None,
        }
    ]


@pytest.mark.parametrize(
    "races",
    [
        pytest.param([{**WINTER_HALF, "name": "x" * 61}], id="long name"),
        pytest.param([WINTER_HALF] * 21, id="21 races"),
    ],
)
def test_a_tune_up_request_out_of_bounds_is_rejected(
    client: TestClient, races: list[dict[str, str | float]]
) -> None:
    response = client.post("/api/plan-builds/tune-ups", json={"tune_ups": races})

    assert response.status_code == 422


def _post(client: TestClient, path: str, body: Mapping[str, object]) -> tuple[int, object]:
    response = client.post(f"/api/plan-builds/{path}", json=body)
    return response.status_code, response.json()["detail"]


def _approve_latest(client: TestClient) -> None:
    plan_id = client.get("/api/plan-builds/latest").json()["plan_id"]
    assert client.post(f"/api/plans/{plan_id}/approve").status_code == 200


def test_a_change_to_the_event_rebuilds_the_active_event_plan(generated: TestClient) -> None:
    edited = {**HALF_BODY, "goal_s": 6120}
    assert _post(generated, "event-change", edited) == (
        409,
        "Only an event plan has an event to change. Add a goal event first.",
    )
    generated.post("/api/plan-builds", json=HALF_BODY)
    _approve_latest(generated)
    generated.post("/api/plan-builds/tune-ups", json={"tune_ups": [WINTER_HALF]})
    _approve_latest(generated)
    assert _post(generated, "event-change", HALF_BODY) == (
        422,
        "The event and the goal did not change.",
    )

    started = generated.post("/api/plan-builds/event-change", json=edited)

    assert started.status_code == 202
    assert started.json()["event"] == {**edited, "tune_ups": [WINTER_HALF]}
    plans = generated.get("/api/plans").json()
    assert plans["active"]["event"] == {**HALF_BODY, "tune_ups": [WINTER_HALF]}
    assert plans["pending"]["event"] == {**edited, "tune_ups": [WINTER_HALF]}
    assert _post(generated, "event-change", {**edited, "goal_s": 6000}) == (
        409,
        "A new plan waits for your approval. Approve or reject it first.",
    )
    _approve_latest(generated)
    _approve_maintenance(generated, 20)
    assert _post(generated, "event-change", edited)[0] == 409


def test_removing_the_event_builds_a_maintenance_plan(generated: TestClient) -> None:
    assert _post(generated, "event-removal", _target(20)) == (409, "There is no event to remove.")
    generated.post("/api/plan-builds", json=HALF_BODY)
    _approve_latest(generated)
    assert _post(generated, "event-removal", _target(4)) == (
        422,
        "Enter a weekly volume target from 5 to 99 mi.",
    )

    started = generated.post("/api/plan-builds/event-removal", json=_target(20))

    assert started.status_code == 202
    assert (started.json()["kind"], started.json()["event"]) == ("maintenance", None)
    plans = generated.get("/api/plans").json()
    assert (plans["active"]["kind"], plans["pending"]["kind"]) == ("event", "maintenance")
    # The window of a new event plan is weeks 1 to 2, and of a maintenance plan all 4.
    assert (plans["active"]["detail_through"], plans["pending"]["detail_through"]) == (2, 4)
    assert plans["pending"]["weekly_target_m"] == pytest.approx(20 * MILE_M)
    assert generated.get("/api/maintenance-target").json() == _target(20)
    assert _post(generated, "event-removal", _target(22))[0] == 409


def test_a_database_that_cannot_be_read_is_unavailable(
    client: TestClient, migrated_engine: Engine
) -> None:
    with migrated_engine.begin() as connection:
        connection.execute(text("DROP TABLE plan_build"))

    response = client.get("/api/plan-builds/latest")

    assert (response.status_code, response.json()) == (503, {"detail": "Database unavailable"})


def _build(client: TestClient) -> int:
    client.post("/api/plan-builds", json=HALF_BODY)
    plan_id: int = client.get("/api/plans").json()["pending"]["id"]
    return plan_id


def test_a_run_that_a_disruption_shortened_has_its_original_with_its_steps(
    client: TestClient, migrated_engine: Engine
) -> None:
    client.post(f"/api/plans/{_build(client)}/approve")
    before = client.get("/api/plans").json()["active"]["sessions"]
    assert {s["original"] for s in before} == {None}
    plan = SqlPlanStore(migrated_engine).active()
    assert plan is not None
    threshold = next(s for s in plan.sessions if s.run_type is RunType.THRESHOLD)
    travel = Disruption(threshold.on, threshold.on, reason="Travel")
    changes = rule_changes(plan, travel, ZONES, DistanceUnit.MILES, TODAY)
    SqlDisruptionStore(migrated_engine).save(
        travel, plan.id, changes, "By rule.", propose=False, at=NOW
    )

    after = client.get("/api/plans").json()["active"]["sessions"]

    was = next(s for s in before if s["id"] == threshold.id)
    short = next(s for s in after if s["id"] == threshold.id)
    assert (short["run_type"], short["steps"]) == ("easy", [])
    fields = ("run_type", "distance_m", "pace_zone", "description", "steps")
    assert short["original"] == {field: was[field] for field in fields}
    assert len(short["original"]["steps"]) == 3
    assert [s["id"] for s in after if s["original"] is not None] == [threshold.id]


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
    assert active["sessions"][0]["steps"] == []
    threshold = next(s for s in active["sessions"] if s["run_type"] == "threshold")
    assert [(t["kind"], t["pace_zone"]) for t in threshold["steps"]] == [
        ("warmup", "easy"),
        ("work", "threshold"),
        ("cooldown", "easy"),
    ]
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
        "activity": None,
        "hevy_workout_id": None,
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
        "rest_s": 60,
    }
    assert friday["heavy_legs"] is False
    assert (friday["exercises"][2]["name"], friday["exercises"][2]["timed"]) == ("Side plank", True)
    assert active["event"] == {**HALF_BODY, "tune_ups": []}
    second = _build(client)
    client.post(f"/api/plans/{second}/approve")
    old = SqlPlanStore(migrated_engine).get(first)
    assert old is not None
    assert old.state is PlanState.REPLACED


def test_a_maintenance_plan_is_stored_with_4_full_weeks_and_replaces_the_event_plan(
    client: TestClient, migrated_engine: Engine
) -> None:
    event_plan = _build(client)
    client.post(f"/api/plans/{event_plan}/approve")
    manager = _manager(migrated_engine, GeneratedProposer(retry=True))
    target = 20 * MILE_M

    build_id = manager.start_maintenance(target).id
    manager.run(build_id)

    build = SqlPlanBuildStore(migrated_engine).get(build_id)
    assert build is not None
    assert (build.kind, build.event, build.weekly_target_m) == (PlanKind.MAINTENANCE, None, target)
    # The first try of `fake-retry` falls short of the target in week 4.
    [first] = build.tries
    assert {(f.guardrail, f.week) for f in first.failures} == {(Guardrail.WEEKLY_TARGET, 4)}
    assert build.plan_id is not None
    plan = SqlPlanStore(migrated_engine).get(build.plan_id)
    assert plan is not None
    assert (plan.kind, plan.event, plan.weekly_target_m) == (PlanKind.MAINTENANCE, None, target)
    assert (plan.starts_on, [w.number for w in plan.weeks]) == (STARTS_ON, [1, 2, 3, 4])
    assert {week_of(STARTS_ON, s.on) for s in (*plan.sessions, *plan.lifts)} == {1, 2, 3, 4}
    # Below the 24 mi baseline, every week aims at the target.
    assert all(abs(w.volume_m / target - 1) <= WEEKLY_TARGET_MATCH for w in plan.weeks)
    assert all(w.phase == "base" for w in plan.weeks)

    active = manager.approve(plan.id)

    assert (active.id, active.state) == (plan.id, PlanState.ACTIVE)
    replaced = SqlPlanStore(migrated_engine).get(event_plan)
    assert replaced is not None
    assert replaced.state is PlanState.REPLACED


@pytest.mark.parametrize(
    ("today", "starts_on"),
    [(date(2027, 4, 12), date(2027, 4, 12)), (date(2027, 4, 14), date(2027, 4, 19))],
)
def test_after_a_recovery_block_the_generated_maintenance_plan_passes_approval(
    client: TestClient, migrated_engine: Engine, today: date, starts_on: date
) -> None:
    event_plan = _build(client)
    client.post(f"/api/plans/{event_plan}/approve")
    plans = SqlPlanStore(migrated_engine)
    first = block_start(HALF.run_on)
    proposal = recovery_block(first, 2, TEMPLATE, ZONES, 64_000, today=first)
    block = plans.add_recovery(event_plan, proposal, first, 64_000, NOW)
    assert block is not None
    manager = _manager(migrated_engine, GeneratedProposer(), today)

    build = manager.start_after_recovery(block)
    manager.run(build.id)

    done = SqlPlanBuildStore(migrated_engine).get(build.id)
    assert done is not None
    assert (done.state, done.base_plan_id) == (BuildState.READY, block.id)
    assert done.plan_id is not None
    active = manager.approve(done.plan_id)
    assert (active.kind, active.starts_on) == (PlanKind.MAINTENANCE, starts_on)
    assert plans.get(block.id) == replace(block, state=PlanState.REPLACED)


def test_a_rebuild_is_stored_with_the_started_weeks_as_they_are(
    client: TestClient, migrated_engine: Engine
) -> None:
    del client
    manager = _manager(migrated_engine, GeneratedProposer())
    manager.run(manager.start_maintenance(24 * MILE_M).id)
    plan = manager.plans().pending
    assert plan is not None
    manager.approve(plan.id)
    store = SqlPlanStore(migrated_engine)
    store.save_lift(replace(plan.lifts[0], state=SessionState.COMPLETED, mark=HandMark(40, NOW)))
    # On Wednesday of week 2, the runner lowers the target.
    later = _manager(migrated_engine, GeneratedProposer(), date(2026, 12, 16))

    change = later.change_target(20 * MILE_M)

    assert change.build is not None
    later.run(change.build.id)
    old, new = store.get(plan.id), later.plans().pending
    assert old is not None
    assert new is not None
    assert new.weekly_target_m == 20 * MILE_M

    def started(plan: Plan, weeks: int = 2) -> tuple[object, ...]:
        """The first weeks, their runs and lifts with their states, marks and profiles."""
        return (
            [(w.number, w.volume_m, w.long_run_m, w.lift_sets) for w in plan.weeks[:weeks]],
            [replace(s, id=None) for s in plan.sessions if s.on < day(weeks + 1, 0)],
            [replace(lift, id=None) for lift in plan.lifts if lift.on < day(weeks + 1, 0)],
        )

    assert started(new) == started(old)
    assert new.lifts[0].mark == HandMark(40, NOW)
    assert all(w.volume_m < 21 * MILE_M for w in new.weeks[2:])
    # The runner marks a lift of week 2 on the active plan, and approves on Wednesday of week 3.
    lift = next(lift for lift in old.lifts if day(2, 0) <= lift.on < day(3, 0))
    marked = store.save_lift(replace(lift, state=SessionState.COMPLETED, mark=HandMark(30, NOW)))
    _manager(migrated_engine, GeneratedProposer(), date(2026, 12, 23)).approve(new.id)
    active, old = store.active(), store.get(plan.id)
    assert active is not None
    assert old is not None
    assert started(active, 3) == started(old, 3)
    assert marked.mark in [lift.mark for lift in active.lifts]
    assert replace(active.weeks[3], id=None) == replace(new.weeks[3], id=None)
    assert [replace(s, id=None) for s in active.sessions if s.on >= day(4, 0)] == [
        replace(s, id=None) for s in new.sessions if s.on >= day(4, 0)
    ]


@pytest.mark.parametrize(
    "edited",
    [
        pytest.param(replace(HALF, goal_s=6120), id="goal"),
        pytest.param(replace(HALF, goal_s=6000, run_on=date(2027, 4, 25)), id="later"),
        pytest.param(replace(HALF, run_on=date(2027, 2, 28)), id="earlier"),
    ],
)
def test_an_edited_event_keeps_the_started_weeks_with_their_links_and_marks(
    client: TestClient, migrated_engine: Engine, edited: Event
) -> None:
    """The generated event plan, linked and marked in week 1, and edited on Wednesday of week 2."""
    del client
    manager = _manager(migrated_engine, GeneratedProposer())
    manager.run(manager.start(HALF).id)
    plan = manager.plans().pending
    assert plan is not None
    manager.approve(plan.id)
    store = SqlPlanStore(migrated_engine)
    plan = store.active()
    assert plan is not None
    run, missed, lift = plan.sessions[0], plan.sessions[1], plan.lifts[0]
    strength = a_strength(32, lift.on, 40)
    SqlActivityStore(migrated_engine).upsert([a_run(31, 8), strength])
    store.save_links(
        plan.id,
        [
            replace(run, state=SessionState.PARTIAL, activity=a_run(31, 8), manual_link=True),
            replace(missed, state=SessionState.MISSED),
        ],
        [replace(lift, activity=strength)],
    )
    marked = store.save_lift(replace(lift, state=SessionState.COMPLETED, mark=HandMark(40, NOW)))
    later = _manager(migrated_engine, GeneratedProposer(), date(2026, 12, 16))

    later.run(later.change_event(edited).id)
    pending = later.plans().pending
    assert pending is not None
    active = later.approve(pending.id)

    old = store.get(plan.id)
    assert old is not None
    assert (old.state, old.event, active.event) == (PlanState.REPLACED, HALF, edited)
    weeks = date(2026, 12, 21)
    assert [replace(s, id=None) for s in active.sessions if s.on < weeks] == [
        replace(s, id=None) for s in old.sessions if s.on < weeks
    ]
    assert [replace(lift, id=None) for lift in active.lifts if lift.on < weeks] == [
        replace(lift, id=None) for lift in old.lifts if lift.on < weeks
    ]
    first = active.sessions[0]
    assert (first.state, first.activity, first.manual_link) == (
        SessionState.PARTIAL,
        a_run(31, 8),
        True,
    )
    assert (active.lifts[0].mark, active.lifts[0].activity) == (marked.mark, strength)
    assert (missed.on, active.sessions[1].state) == (active.sessions[1].on, SessionState.MISSED)
    assert (first.id, active.lifts[0].id) != (run.id, lift.id)
    assert active.weeks[-1].starts_on == edited.run_on - timedelta(days=6)


def _target(miles: float) -> dict[str, float]:
    return {"weekly_target_m": miles * MILE_M}


def _approve_maintenance(client: TestClient, miles: float) -> dict[str, object]:
    client.post("/api/plan-builds/maintenance", json=_target(miles))
    plan_id = client.get("/api/plan-builds/latest").json()["plan_id"]
    active: dict[str, object] = client.post(f"/api/plans/{plan_id}/approve").json()["active"]
    return active


def test_a_maintenance_build_runs_in_the_background_and_its_plan_has_4_full_weeks(
    generated: TestClient, migrated_engine: Engine
) -> None:
    assert generated.get("/api/maintenance-target").json() == {"weekly_target_m": None}

    started = generated.post("/api/plan-builds/maintenance", json=_target(20))

    assert started.status_code == 202
    body = started.json()
    assert (body["kind"], body["event"], body["state"]) == ("maintenance", None, "running")
    assert body["weekly_target_m"] == pytest.approx(20 * MILE_M)
    latest = generated.get("/api/plan-builds/latest").json()
    assert (latest["kind"], latest["state"], latest["event"]) == ("maintenance", "ready", None)
    assert generated.get("/api/maintenance-target").json() == _target(20)
    approved = generated.post(f"/api/plans/{latest['plan_id']}/approve")
    assert approved.status_code == 200
    active = approved.json()["active"]
    assert (active["kind"], active["event"], active["state"]) == ("maintenance", None, "active")
    assert active["weekly_target_m"] == pytest.approx(20 * MILE_M)
    assert [w["number"] for w in active["weeks"]] == [1, 2, 3, 4]
    starts_on = date.fromisoformat(active["starts_on"])
    for kind in ("sessions", "lifts"):
        weeks = {week_of(starts_on, date.fromisoformat(s["on"])) for s in active[kind]}
        assert weeks == {1, 2, 3, 4}
    # An event plan added during maintenance waits, and the maintenance plan stays active.
    assert generated.post("/api/plan-builds", json=HALF_BODY).status_code == 202
    plans = generated.get("/api/plans").json()
    assert plans["active"] == active
    assert (plans["pending"]["kind"], plans["pending"]["state"]) == ("event", "pending")
    approved = generated.post(f"/api/plans/{plans['pending']['id']}/approve").json()
    # After approval, only the event plan is active.
    assert (approved["active"]["id"], approved["active"]["kind"]) == (
        plans["pending"]["id"],
        "event",
    )
    assert approved["pending"] is None
    maintenance = SqlPlanStore(migrated_engine).get(active["id"])
    assert maintenance is not None
    assert maintenance.state is PlanState.REPLACED


@pytest.mark.parametrize("miles", [4, 100])
def test_a_target_out_of_its_limits_is_rejected(generated: TestClient, miles: float) -> None:
    detail = "Enter a weekly volume target from 5 to 99 mi."

    started = generated.post("/api/plan-builds/maintenance", json=_target(miles))
    changed = generated.put("/api/maintenance-target", json=_target(miles))

    assert (started.status_code, started.json()["detail"]) == (422, detail)
    assert (changed.status_code, changed.json()["detail"]) == (422, detail)
    assert generated.get("/api/plan-builds/latest").json() is None


def test_one_maintenance_build_at_a_time(generated: TestClient, migrated_engine: Engine) -> None:
    SqlPlanBuildStore(migrated_engine).start(HALF, NOW)

    running = generated.post("/api/plan-builds/maintenance", json=_target(20))

    assert (running.status_code, running.json()["detail"]) == (
        409,
        "A plan build is already running.",
    )
    assert generated.get("/api/maintenance-target").json() == {"weekly_target_m": None}


def test_a_target_change_rebuilds_the_active_maintenance_plan_or_says_why_not(
    generated: TestClient, migrated_engine: Engine
) -> None:
    def change(miles: float) -> dict[str, object]:
        response = generated.put("/api/maintenance-target", json=_target(miles))
        assert response.status_code == 200
        body: dict[str, object] = response.json()
        assert body["weekly_target_m"] == pytest.approx(miles * MILE_M)
        return body

    assert change(22) == {**_target(22), "rebuild": "no_maintenance_plan", "build": None}
    assert change(22) == {**_target(22), "rebuild": "unchanged", "build": None}
    active = _approve_maintenance(generated, 20)

    started = change(22)

    assert started["rebuild"] == "started"
    build = started["build"]
    assert isinstance(build, dict)
    assert (build["kind"], build["state"]) == ("maintenance", "running")
    latest = generated.get("/api/plan-builds/latest").json()
    assert (latest["id"], latest["state"]) == (build["id"], "ready")
    plans = generated.get("/api/plans").json()
    assert (plans["active"]["id"], plans["pending"]["kind"]) == (active["id"], "maintenance")
    assert plans["pending"]["weekly_target_m"] == pytest.approx(22 * MILE_M)
    assert change(23)["rebuild"] == "plan_pending"
    generated.post(f"/api/plans/{plans['pending']['id']}/reject")
    SqlPlanBuildStore(migrated_engine).start(HALF, NOW)
    assert change(24) == {**_target(24), "rebuild": "build_running", "build": None}


TEMPLATE_JSON = {
    "run_days": ["tuesday", "thursday", "sunday"],
    "long_run_day": "sunday",
    "lifting_days": ["monday"],
    "max_session_min": 45,
    "max_long_run_min": 120,
    "long_run_share_max": 0.45,
    "long_run_max_m": 20 * MILE_M,
}
"""Another weekly template than `TEMPLATE`, which the clients start with, with long run limits."""


def _template(client: TestClient, body: Mapping[str, object]) -> dict[str, object]:
    response = client.put("/api/settings/weekly-template", json=body)
    assert response.status_code == 200
    saved: dict[str, object] = response.json()
    return saved


def test_the_api_saves_the_weekly_template_from_monday_to_sunday(client: TestClient) -> None:
    body = {**TEMPLATE_JSON, "run_days": ["sunday", "tuesday", "thursday"]}

    assert _template(client, body) == {
        "template": TEMPLATE_JSON,
        "rebuild": "no_plan",
        "build": None,
    }
    assert _template(client, body)["rebuild"] == "unchanged"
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


def test_the_runners_long_run_limits_let_a_marathon_plan_build_to_20_mi(
    generated: TestClient,
) -> None:
    limits = {
        **SATURDAY_LONG_RUN,
        "long_run_day": "sunday",
        "max_long_run_min": 240,
        "long_run_share_max": 0.5,
        "long_run_max_m": 20 * MILE_M,
    }
    assert _template(generated, limits)["rebuild"] == "no_plan"
    marathon = {"name": "Spring Marathon", "distance_m": 42_195, "run_on": "2027-04-11"}

    assert generated.post("/api/plan-builds", json={**marathon, "goal_s": 14_400}).status_code == (
        202
    )

    latest = generated.get("/api/plan-builds/latest").json()
    assert (latest["state"], latest["tries"]) == ("ready", [])
    weeks = generated.get("/api/plans").json()["pending"]["weeks"][:-1]
    assert max(w["long_run_m"] for w in weeks) == pytest.approx(20 * MILE_M)
    assert all(w["long_run_m"] <= 0.5 * w["volume_m"] * 1.005 for w in weeks)


def test_a_plan_type_shapes_a_marathon_plan_to_its_20_mi_long_runs(generated: TestClient) -> None:
    _template(generated, {**SATURDAY_LONG_RUN, "long_run_day": "sunday", "max_long_run_min": 240})
    query = {"distance_m": 42_195, "run_on": "2027-04-11"}
    options = generated.get("/api/plan-types", params=query).json()
    higdon = next(
        t for t in options["plan_types"] if t["plan_type"] == "higdon_marathon_intermediate_1"
    )
    assert (options["weeks"], higdon["min_weeks"], higdon["taper_weeks"]) == (18, 7, 3)
    assert higdon["reachable_long_run_m"] == pytest.approx(20 * MILE_M)
    assert {t["plan_type"] for t in options["plan_types"]} == {
        t.value for t, spec in PLAN_TYPES.items() if spec.distance_m == 42_195
    }
    marathon = {"name": "Spring Marathon", "distance_m": 42_195, "run_on": "2027-04-11"}
    body = {**marathon, "goal_s": 14_400, "plan_type": "higdon_marathon_intermediate_1"}

    assert generated.post("/api/plan-builds", json=body).status_code == 202

    latest = generated.get("/api/plan-builds/latest").json()
    assert (latest["state"], latest["tries"]) == ("ready", [])
    pending = generated.get("/api/plans").json()["pending"]
    assert (pending["plan_type"], pending["plan_type_name"]) == (
        "higdon_marathon_intermediate_1",
        "Hal Higdon Intermediate 1",
    )
    # 15 build weeks, the 3 peak weeks of the 20 mi runs and the 3 taper weeks.
    phases = [w["phase"] for w in pending["weeks"]]
    assert phases == ["build"] * 12 + ["peak"] * 3 + ["taper"] * 3
    weeks = pending["weeks"][:-1]
    assert max(w["long_run_m"] for w in weeks) == pytest.approx(20 * MILE_M)
    assert all(w["long_run_m"] <= 0.47 * w["volume_m"] * 1.005 for w in weeks)


SATURDAY_LONG_RUN = {
    "run_days": ["tuesday", "wednesday", "thursday", "saturday", "sunday"],
    "long_run_day": "saturday",
    "lifting_days": ["monday", "friday"],
    "max_session_min": 75,
    "max_long_run_min": 180,
}
"""`TEMPLATE` with the long run on Saturday."""


def test_a_new_weekly_template_replans_the_active_plan_and_the_runner_can_start_it_again(
    generated: TestClient,
) -> None:
    assert generated.post("/api/plan-builds/replan").status_code == 409
    generated.post("/api/plan-builds", json=HALF_BODY)
    _approve_latest(generated)
    active = generated.get("/api/plans").json()["active"]

    started = _template(generated, SATURDAY_LONG_RUN)

    assert started["rebuild"] == "started"
    build = started["build"]
    assert isinstance(build, dict)
    assert (build["state"], build["reason"]) == ("running", "template")
    assert build["replan_from"] == max(TODAY, STARTS_ON).isoformat()
    plans = generated.get("/api/plans").json()
    assert (plans["active"]["id"], plans["pending"]["state"]) == (active["id"], "pending")
    assert _template(generated, {**SATURDAY_LONG_RUN, "max_session_min": 70})["rebuild"] == (
        "plan_pending"
    )
    assert generated.post("/api/plan-builds/replan").status_code == 409
    generated.post(f"/api/plans/{plans['pending']['id']}/reject")

    again = generated.post("/api/plan-builds/replan")

    assert again.status_code == 202
    assert (again.json()["reason"], again.json()["replan_from"]) == (
        "template",
        build["replan_from"],
    )
    latest = generated.get("/api/plan-builds/latest").json()
    assert (latest["id"], latest["state"]) == (again.json()["id"], "ready")
    approved = generated.post(f"/api/plans/{latest['plan_id']}/approve").json()["active"]
    longs = [s["on"] for s in approved["sessions"] if s["run_type"] == "long"]
    assert longs
    assert {date.fromisoformat(on).weekday() for on in longs} == {5}


def test_a_plan_change_replans_the_event_plan_with_its_plan_type(generated: TestClient) -> None:
    change = {
        "plan_type": "higdon_half_intermediate_1",
        "long_run_share_max": 0.4,
        "long_run_max_m": 14 * MILE_M,
    }
    assert generated.post("/api/plan-builds/plan-change", json=change).status_code == 409
    generated.post("/api/plan-builds", json=HALF_BODY)
    _approve_latest(generated)

    marathon = {**change, "plan_type": "higdon_marathon_intermediate_1"}
    response = generated.post("/api/plan-builds/plan-change", json=marathon)
    assert response.status_code == 422
    assert response.json()["detail"] == "Hal Higdon Intermediate 1 is a plan for another distance."
    too_long = {**change, "long_run_max_m": 100 * MILE_M}
    assert generated.post("/api/plan-builds/plan-change", json=too_long).status_code == 422
    started = generated.post("/api/plan-builds/plan-change", json=change)

    assert started.status_code == 202
    assert (started.json()["reason"], started.json()["plan_type"]) == (
        "plan_change",
        "higdon_half_intermediate_1",
    )
    template = generated.get("/api/settings/weekly-template").json()
    assert (template["long_run_share_max"], template["long_run_max_m"]) == (0.4, 14 * MILE_M)
    latest = generated.get("/api/plan-builds/latest").json()
    assert (latest["id"], latest["state"]) == (started.json()["id"], "ready")
    approved = generated.post(f"/api/plans/{latest['plan_id']}/approve").json()["active"]
    assert approved["plan_type_name"] == "Hal Higdon Intermediate 1"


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


def test_each_session_has_its_linked_activity(client: TestClient, migrated_engine: Engine) -> None:
    run, strength = a_run(31, 8), a_strength(32, STARTS_ON, 40)
    SqlActivityStore(migrated_engine).upsert([run, strength])
    build = SqlPlanBuildStore(migrated_engine).start(HALF, NOW)
    plans = SqlPlanStore(migrated_engine)
    pending = plans.add_pending(build.id, design_plan(), STARTS_ON, 0, NOW, detail_through=4)
    plan = plans.approve(pending.id, NOW)
    session, lift = plan.sessions[0], plan.lifts[0]
    plans.save_links(
        plan.id,
        [replace(session, activity=run, state=SessionState.PARTIAL)],
        [replace(lift, activity=strength, state=SessionState.COMPLETED)],
    )

    active = client.get("/api/plans").json()["active"]

    first_run, *runs = active["sessions"]
    first_lift, *lifts = active["lifts"]
    # The plan sends the window it stores, not the default of its kind.
    assert active["detail_through"] == 4
    assert (first_run["state"], first_run["activity"]) == (
        "partial",
        {"garmin_id": 31, "name": "Easy run", "distance_m": 6470.0, "duration_s": 2227.0},
    )
    assert (first_lift["state"], first_lift["activity"]) == (
        "completed",
        {"garmin_id": 32, "name": "Strength", "distance_m": None, "duration_s": 2400.0},
    )
    assert {s["activity"] is None for s in (*runs, *lifts)} == {True}


def test_the_app_links_at_startup_so_past_sessions_are_missed(
    migrated_engine: Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A plan five weeks before the real today: every session is past, with no activity."""
    early = STARTS_ON - timedelta(weeks=5)
    plan = design_plan()
    past = Proposal(
        tuple(replace(w, starts_on=w.starts_on - timedelta(weeks=5)) for w in plan.weeks),
        tuple(replace(s, on=s.on - timedelta(weeks=5)) for s in plan.sessions),
        tuple(replace(s, on=s.on - timedelta(weeks=5)) for s in plan.lifts),
    )
    build = SqlPlanBuildStore(migrated_engine).start(HALF, NOW)
    plans = SqlPlanStore(migrated_engine)
    plans.approve(plans.add_pending(build.id, past, early, 24 * MILE_M, NOW).id, NOW)

    def states() -> set[str]:
        with TestClient(build_app()) as client:
            active = client.get("/api/plans").json()["active"]
        return {s["state"] for s in (*active["sessions"], *active["lifts"])}

    # Tests turn the link job off.
    assert states() == {"planned"}
    monkeypatch.setenv("RUN_LINK_JOB", "1")
    assert states() == {"missed"}


@pytest.mark.parametrize("tick", ["startup", "each minute", "hevy read", "garmin sync"])
def test_the_app_skips_the_days_of_an_open_sick_entry_at_startup_before_it_links(
    migrated_engine: Engine, monkeypatch: pytest.MonkeyPatch, tick: str
) -> None:
    """A plan from the Monday a week before the real today's, and a sick entry from 2 days
    ago with no skip yet, as after downtime. Otherwise the startup link does nothing, and the
    test runs the tick of the job a minute later, of the Hevy read, or the Garmin sync's skip."""
    today = date.today()  # noqa: DTZ011 - the app's local today
    monday = today - timedelta(days=today.weekday() + 7)
    shift = monday - STARTS_ON
    plan = design_plan()
    started = Proposal(
        tuple(replace(w, starts_on=w.starts_on + shift) for w in plan.weeks),
        tuple(replace(s, on=s.on + shift) for s in plan.sessions),
        tuple(replace(s, on=s.on + shift) for s in plan.lifts),
    )
    build = SqlPlanBuildStore(migrated_engine).start(HALF, NOW)
    plans = SqlPlanStore(migrated_engine)
    plans.approve(plans.add_pending(build.id, started, monday, 24 * MILE_M, NOW).id, NOW)
    entry = Disruption(today - timedelta(days=2), None, DisruptionMode.SICK)
    SqlSickStore(migrated_engine).start_sick(entry, None, (), "", today=today, at=NOW)
    monkeypatch.setenv("RUN_LINK_JOB", "1")
    ticks: list[Callable[[], object]] = []

    def no_link(link: Callable[[], None]) -> None:
        del link

    async def first_tick(link: Callable[[], None]) -> None:
        if tick == "each minute":
            ticks.append(link)

    class HevyReadTick(TickLinker):
        def __init__(self, skip: Callable[[], None], link: Callable[[], None]) -> None:
            super().__init__(skip, link)
            ticks.append(self.link)

    def garmin_sync[**P](make: Callable[P, SyncManager]) -> Callable[P, SyncManager]:
        def made(*args: P.args, **kwargs: P.kwargs) -> SyncManager:
            skip = kwargs["skip"]
            assert callable(skip)
            ticks.append(skip)
            return make(*args, **kwargs)

        return made

    sync = garmin_sync(SyncManager)
    if tick != "startup":
        monkeypatch.setattr("run_app.app.link_once", no_link)
        monkeypatch.setattr("run_app.app.link_sessions", first_tick)
    jobs = {"hevy read": ("TickLinker", HevyReadTick), "garmin sync": ("SyncManager", sync)}
    if tick in jobs:
        monkeypatch.setattr(f"run_app.app.{jobs[tick][0]}", jobs[tick][1])

    app = build_app()
    with TestClient(app) as client:
        for later in (*ticks, app.state.link_manager.link):  # then a link alone
            later()
        active = client.get("/api/plans").json()["active"]

    sessions = (*active["sessions"], *active["lifts"])
    states = {s["state"] for s in sessions if entry.starts_on.isoformat() <= s["on"]}
    sick = {s["state"] for s in sessions if entry.starts_on.isoformat() <= s["on"] <= str(today)}
    # The sick days are skipped, never missed, and the later days, if any, stay planned.
    assert sick == {"skipped"}
    assert states - sick <= {"planned"}
    # The daily skip wrote them, by rule, with the log's row; the link alone writes no row.
    [row] = SqlAdjustmentStore(migrated_engine).list()
    assert (row.status, row.disruption_id) == (AdjustmentStatus.APPLIED, 1)
    assert row.reason.startswith("Sick disruption")


def test_the_app_fails_an_adjustment_that_a_restart_stopped_and_starts_none_itself(
    migrated_engine: Engine,
) -> None:
    build = SqlPlanBuildStore(migrated_engine).start(HALF, NOW)
    plans = SqlPlanStore(migrated_engine)
    plan = plans.approve(plans.add_pending(build.id, design_plan(), STARTS_ON, 0, NOW).id, NOW)
    store = SqlAdjustmentStore(migrated_engine)
    trigger = Trigger(TriggerKind.MISSED, "missed:2026-12-09:threshold", plan.sessions[1])
    store.start(trigger, plan.id, NOW)

    # Tests turn the adjustment job off.
    with TestClient(build_app()):
        pass

    [row] = store.list()
    assert (row.status, row.reason) == (AdjustmentStatus.FAILED, RESTARTED)


def test_the_app_reviews_the_latest_week_at_startup_one_time_when_the_job_is_on(
    migrated_engine: Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The plan starts on the Monday of the latest Sunday 20:00 of the real clock."""
    monday = reviewed_monday(datetime.now())  # noqa: DTZ005 - the review's local time
    shift = monday - STARTS_ON
    plan = design_plan()
    started = Proposal(
        tuple(replace(w, starts_on=w.starts_on + shift) for w in plan.weeks),
        tuple(replace(s, on=s.on + shift) for s in plan.sessions),
        tuple(replace(s, on=s.on + shift) for s in plan.lifts),
    )
    build = SqlPlanBuildStore(migrated_engine).start(HALF, NOW)
    plans = SqlPlanStore(migrated_engine)
    plans.approve(plans.add_pending(build.id, started, monday, 24 * MILE_M, NOW).id, NOW)
    SqlResultStore(migrated_engine).save(RESULT, NOW)
    store = SqlAdjustmentStore(migrated_engine)

    def reviews() -> list[date | None]:
        """The week of each finished review."""
        rows = [a for a in store.list() if a.trigger is TriggerKind.WEEKLY_REVIEW]
        return [a.trigger_on for a in rows if a.status is not AdjustmentStatus.RUNNING]

    # Tests turn the weekly review job off, so the page names no next review.
    with TestClient(build_app()) as client:
        assert client.get("/api/weekly-review").json()["next_at"] is None
    assert reviews() == []
    monkeypatch.setenv("RUN_WEEKLY_REVIEW_JOB", "1")
    for _ in range(2):
        with TestClient(build_app()):
            for _ in range(100):
                if reviews():
                    break
                time.sleep(0.05)

    assert reviews() == [monday + timedelta(days=6)]


def test_current_fitness_comes_from_the_runs_or_needs_a_baseline(
    migrated_engine: Engine, tmp_path: Path
) -> None:
    with _client(migrated_engine, tmp_path) as client:
        no_zones = client.get("/api/fitness")
        SqlResultStore(migrated_engine).save(RESULT, NOW)
        missing = client.get("/api/fitness")
        SqlSettingsStore(migrated_engine).save_baseline(CORRECTIONS)
        # 5 runs of 6470 m from Monday, November 2: one in each of the 4 full weeks, and 2 in one.
        runs = [a_run(day, day) for day in (3, 10, 17, 24, 25)]
        SqlActivityStore(migrated_engine).upsert(runs)
        fitness = client.get("/api/fitness")

    assert (no_zones.status_code, no_zones.json()["detail"]) == (
        409,
        "Log a race or time trial first. Your pace zones come from it.",
    )
    assert (missing.status_code, missing.json()["detail"]) == (409, "Enter your baseline first.")
    assert fitness.status_code == 200
    threshold = next(z for z in ZONES.zones if z.name == "threshold")
    assert fitness.json() == {
        "weekly_distance_m": pytest.approx(6470 * 5 / 4),
        "longest_run_m": 6470,
        "threshold_s_per_km": pytest.approx(
            (threshold.fast_s_per_km + threshold.slow_s_per_km) / 2
        ),
        "source": "runs",
    }


def test_the_guardrail_values_with_the_runners_long_run_limits(
    client: TestClient, migrated_engine: Engine
) -> None:
    limits = client.get("/api/guardrails").json()

    assert (limits["weekly_increase_max"], limits["start_volume_min"]) == (0.1, 0.75)
    assert (limits["heavy_leg_sets"], limits["lifting_drop_max"]) == (6, 0.75)
    assert (limits["minutes_per_set"], limits["tune_up_easy_days"]) == (2.5, 1)
    assert (limits["long_run_share_max"], limits["long_run_max_m"]) == (pytest.approx(1 / 3), None)
    SqlSettingsStore(migrated_engine).save_weekly_template(
        replace(TEMPLATE, long_run_share_max=0.45, long_run_max_m=20 * MILE_M)
    )
    mine = client.get("/api/guardrails").json()
    assert (mine["long_run_share_max"], mine["long_run_max_m"]) == (0.45, 20 * MILE_M)
    assert limits["taper_weeks"][1] == {"max_distance_m": 21_100, "weeks": 3}
    assert (limits["weekly_target_match"], limits["light_quality_share_max"]) == (0.1, 0.2)
    assert (limits["disruption_max_days"], limits["disruption_proposal_min_days"]) == (28, 4)
    assert (limits["sick_ramp_days"], limits["sick_ramp_share"]) == (7, 0.7)
    assert (
        limits["niggle_hard_severity"],
        limits["niggle_long_run_max_min"],
        limits["niggle_severe_run_max_min"],
    ) == (6, 75, 45)
    assert limits["maintenance_lifts"] == MAINTENANCE_LIFTS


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
    "shape",
    [
        (5000, 4, 24, None, 1, None),
        (HALF.distance_m, 16, 24, None, 1, None),
        (HALF.distance_m, 16, 18, None, 1, None),
        (42_195, 30, 24, None, 1, None),
        (42_195, 4, 24, None, 1, None),
        (HALF.distance_m, 4, 24, None, 1, None),
        # The template caps week 1 at 40 mi: 89% of the baseline, above the start volume.
        (5000, 16, 45, None, 1, None),
        # A 10K in week 2 on Friday, the day after the threshold run and a lifting day; on
        # Saturday; and on Sunday, the long run day.
        (HALF.distance_m, 16, 24, Weekday.FRIDAY, 1, None),
        (HALF.distance_m, 16, 24, Weekday.SATURDAY, 1, None),
        (HALF.distance_m, 16, 24, Weekday.SUNDAY, 1, None),
        # A rebuild from week 3 keeps weeks 1 and 2, the race of week 2 included.
        (HALF.distance_m, 16, 24, Weekday.SATURDAY, 3, None),
        # The same rebuild of a plan whose detail window ends at week 4.
        (HALF.distance_m, 16, 24, Weekday.SATURDAY, 3, 4),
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
    shape: tuple[float, int, float, Weekday | None, int, int | None],
    lifting_days: frozenset[Weekday],
    gear: frozenset[GearKey] | None,
) -> None:
    """`shape` is the event distance, the weeks, the baseline in miles, the day of a 10K
    tune-up race in week 2, if one, the first week of a rebuild and the end of the detail window
    that the plan stores, if one."""
    distance_m, weeks, weekly_mi, race_day, first_week, detail_through = shape
    on = STARTS_ON + timedelta(weeks=1, days=list(Weekday).index(race_day or Weekday.MONDAY))
    races = () if race_day is None else (TuneUpRace("10K", 10_000, on),)
    event = Event(
        "Race", distance_m, STARTS_ON + timedelta(weeks=weeks - 1, days=6), 3600 * 4, races
    )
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
        detail_through=detail_through,
    )
    context = GuardrailContext(
        event,
        STARTS_ON,
        template,
        baseline.weekly_distance_m,
        ZONES,
        frozenset(e.key for e in exercises),
        gym_exercises=frozenset(e.key for e in suggest(FULL_GYM)),
        first_week=first_week,
        detail_through=detail_through,
    )
    whole = with_tune_ups(GeneratedProposer().propose(request), event, STARTS_ON, 1)
    kept = Proposal(
        tuple(w for w in whole.weeks if w.number < first_week),
        tuple(s for s in whole.sessions if week_of(STARTS_ON, s.on) < first_week),
        tuple(lift for lift in whole.lifts if week_of(STARTS_ON, lift.on) < first_week),
    )
    request = replace(request, first_week=first_week, kept=kept)

    def proposed(proposer: GeneratedProposer) -> Proposal:
        """The kept weeks, then the weeks that the proposer gives with their tune-up races."""
        later = with_tune_ups(proposer.propose(request), event, STARTS_ON, first_week)
        return Proposal(
            (*kept.weeks, *later.weeks),
            (*kept.sessions, *later.sessions),
            (*kept.lifts, *later.lifts),
        )

    proposal = proposed(GeneratedProposer())

    # A rebuild gives the same weeks as the new plan.
    assert proposal == whole

    assert check(proposal, context) == []
    assert len(proposal.weeks) == weeks
    # The race day has no lift, and the day before has no hard run.
    race_lifts = int(race_day in lifting_days)
    window = detail_through or DETAIL_WEEKS
    assert len(proposal.lifts) == (len(lifting_days) * window - race_lifts) * bool(exercises)
    hard_days = {s.on for s in proposal.sessions if s.run_type in HARD_RUNS}
    assert on - timedelta(days=1) not in hard_days
    broken = proposed(GeneratedProposer(retry=True))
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


SUNDAY_HARD = replace(
    TEMPLATE,
    run_days=frozenset({Weekday.WEDNESDAY, Weekday.SATURDAY, Weekday.SUNDAY}),
    long_run_day=Weekday.SATURDAY,
)
"""A template whose threshold run falls on Sunday, the day before a Monday event."""


@pytest.mark.parametrize("weekday", [0, 3, 6])
@pytest.mark.parametrize("week", [1, 2])
def test_a_generated_replan_keeps_the_days_before_its_first_day(week: int, weekday: int) -> None:
    first_day = STARTS_ON + timedelta(weeks=week - 1, days=weekday)
    event = replace(HALF, tune_ups=())
    baseline = BaselineValues(24 * MILE_M, 5, 10 * MILE_M, 372.8)
    exercises = tuple(suggest(GEAR))
    request = ProposalRequest(
        event, STARTS_ON, 16, DistanceUnit.MILES, baseline, ZONES, TEMPLATE, exercises=exercises
    )
    whole = GeneratedProposer().propose(request)
    kept, _ = split_on(stored_plan(whole), first_day)
    replan = replace(request, first_week=week, first_day=first_day, kept=kept)
    later = GeneratedProposer().propose(replan)
    context = GuardrailContext(
        event,
        STARTS_ON,
        TEMPLATE,
        baseline.weekly_distance_m,
        ZONES,
        frozenset(e.key for e in exercises),
        first_week=week,
        first_day=first_day,
    )

    assert min(s.on for s in (*later.sessions, *later.lifts)) >= first_day
    assert check(merged(kept, later), context) == []


@pytest.mark.parametrize("retry", [False, True], ids=["fake", "fake-retry"])
@pytest.mark.parametrize(
    "weekday", [Weekday.SUNDAY, Weekday.SATURDAY, Weekday.TUESDAY, Weekday.MONDAY]
)
@pytest.mark.parametrize("distance_m", [5000, HALF.distance_m])
@pytest.mark.parametrize("template", [TEMPLATE, SUNDAY_HARD], ids=["template", "sunday-hard"])
def test_the_generated_event_week_in_the_detail_window_passes(
    distance_m: float, weekday: Weekday, template: WeeklyTemplate, *, retry: bool
) -> None:
    """A 4-week plan whose detail window runs to the event week: easy runs before the event
    day only, with one run day before it on Wednesday, or none on Monday or Tuesday. No long run
    in the event week, and no hard run on the day before the event."""
    run_on = STARTS_ON + timedelta(weeks=3, days=list(Weekday).index(weekday))
    event = Event("Race", distance_m, run_on, 3600)
    baseline = BaselineValues(24 * MILE_M, 5, 10 * MILE_M, 372.8)
    exercises = tuple(suggest(GEAR))
    request = ProposalRequest(
        event,
        STARTS_ON,
        4,
        DistanceUnit.MILES,
        baseline,
        ZONES,
        template,
        exercises=exercises,
        detail_through=4,
    )
    context = GuardrailContext(
        event,
        STARTS_ON,
        template,
        baseline.weekly_distance_m,
        ZONES,
        frozenset(e.key for e in exercises),
        detail_through=4,
    )

    proposal = GeneratedProposer(retry=retry).propose(request)

    assert check(proposal, context) == []
    week_4 = [s for s in (*proposal.sessions, *proposal.lifts) if week_of(STARTS_ON, s.on) == 4]
    assert all(s.on < run_on for s in week_4)
    assert {s.run_type for s in proposal.sessions if week_of(STARTS_ON, s.on) == 4} <= {
        RunType.EASY
    }
    assert not [
        s for s in proposal.sessions if s.run_type in HARD_RUNS and (run_on - s.on).days == 1
    ]


def _check_edited(request: ProposalRequest) -> None:
    """The kept weeks and the weeks that the proposer gives pass, and a first `retry` try breaks
    one long run in an open week."""
    kept = request.kept
    assert kept is not None
    context = GuardrailContext(
        request.event,
        STARTS_ON,
        request.template,
        request.baseline.weekly_distance_m,
        request.zones,
        frozenset(e.key for e in request.exercises),
        gym_exercises=frozenset(e.key for e in suggest(FULL_GYM)),
        first_week=request.first_week,
    )

    def proposed(proposer: GeneratedProposer) -> Proposal:
        later = proposer.propose(request)
        return Proposal(
            (*kept.weeks, *later.weeks),
            (*kept.sessions, *later.sessions),
            (*kept.lifts, *later.lifts),
        )

    proposal = proposed(GeneratedProposer())
    assert check(proposal, context) == []
    assert len(proposal.weeks) == request.weeks
    last = window_end(request.event, request.detail_through)
    assert max(last, request.weeks // 2) + 1 >= request.first_week
    broken = proposed(GeneratedProposer(retry=True))
    assert [f.guardrail for f in check(broken, context)] == [Guardrail.LONG_RUN_SHARE]


@pytest.mark.parametrize(
    ("first_week", "distance_m", "weeks", "goal_s"),
    [
        pytest.param(3, HALF.distance_m, 12, HALF.goal_s, id="earlier date"),
        pytest.param(3, HALF.distance_m, 20, HALF.goal_s, id="later date"),
        pytest.param(5, 10_000, 16, HALF.goal_s, id="10K"),
        pytest.param(5, 42_195, 16, HALF.goal_s, id="marathon"),
        pytest.param(3, HALF.distance_m, 16, 6120, id="goal only"),
    ],
)
def test_the_generated_rebuild_of_an_edited_event_passes(
    first_week: int, distance_m: float, weeks: int, goal_s: float
) -> None:
    """The base is the generated plan of the half marathon in 16 weeks from 24 mi. The edited
    event keeps its start, and the rebuild keeps the weeks before `first_week`."""
    baseline = BaselineValues(24 * MILE_M, 5, 10 * MILE_M, 372.8)
    exercises = tuple(suggest(GEAR))
    base = ProposalRequest(
        HALF, STARTS_ON, 16, DistanceUnit.MILES, baseline, ZONES, TEMPLATE, exercises=exercises
    )
    whole = GeneratedProposer().propose(base)
    kept = Proposal(
        whole.weeks[: first_week - 1],
        tuple(s for s in whole.sessions if week_of(STARTS_ON, s.on) < first_week),
        tuple(lift for lift in whole.lifts if week_of(STARTS_ON, lift.on) < first_week),
    )
    run_on = STARTS_ON + timedelta(weeks=weeks - 1, days=6)
    event = Event("Race", distance_m, run_on, goal_s)
    request = replace(base, event=event, weeks=weeks, first_week=first_week, kept=kept)

    _check_edited(request)


def test_the_generated_rebuild_of_the_links_plan_passes() -> None:
    """The plan of `web/e2e/seed_links.py`: 12 weeks of 30 km from a 29 km baseline, on its
    template, rebuilt from week 3 for a new goal. Week 3 grows from the kept 30 km."""
    template = WeeklyTemplate(
        frozenset({Weekday.TUESDAY, Weekday.THURSDAY, Weekday.FRIDAY, Weekday.SATURDAY}),
        Weekday.SATURDAY,
        frozenset({Weekday.TUESDAY}),
        75,
        150,
    )
    zones = pace_zones(Result(5000, 1200, TODAY, "Park 5K"))
    weeks = tuple(
        SkeletonWeek(n, STARTS_ON + timedelta(weeks=n - 1), Phase.BASE, 30_000, 16_000)
        for n in (1, 2)
    )
    event = Event("Spring Half", 21_097.5, STARTS_ON + timedelta(weeks=12, days=-1), 6600)
    request = ProposalRequest(
        event,
        STARTS_ON,
        12,
        DistanceUnit.MILES,
        BaselineValues(29_000, 4, 16_000, 372.8),
        zones,
        template,
        exercises=tuple(suggest(frozenset())),
        first_week=3,
        kept=Proposal(weeks, (), ()),
    )

    _check_edited(request)


def _capacity_m(template: WeeklyTemplate) -> float:
    """The most volume that a week of the template holds by the guardrails, with one run a day:
    a long run of a third at most, a threshold run of 20% at most, each run within its length.
    The threshold run's steps run half easy and half at threshold."""

    def limit_m(minutes: int, zone: PaceZoneName) -> float:
        slow = next(z.slow_s_per_km for z in ZONES.zones if z.name == zone)
        return minutes * 60 / slow * 1000

    longest = limit_m(template.max_long_run_min, PaceZoneName.EASY)
    session = limit_m(template.max_session_min, PaceZoneName.EASY)
    quality = 2 / (1 / session + 1 / limit_m(template.max_session_min, PaceZoneName.THRESHOLD))
    easy_runs = len(template.run_days) - 2
    low, high = 0.0, 1e6
    for _ in range(100):
        volume = (low + high) / 2
        rest = volume - min(volume * LONG_RUN_SHARE_MAX, longest)
        rest -= min(volume * LIGHT_QUALITY_SHARE_MAX, quality)
        low, high = (volume, high) if rest <= easy_runs * session else (low, volume)
    return low


_RUN_DAYS = (
    Weekday.TUESDAY,
    Weekday.THURSDAY,
    Weekday.SATURDAY,
    Weekday.WEDNESDAY,
    Weekday.FRIDAY,
    Weekday.MONDAY,
)
"""The run days besides Sunday, the long run day, in the order that the templates add them. The
threshold run falls on Thursday."""


@pytest.mark.parametrize("run_days", range(3, 8))
@pytest.mark.parametrize(
    "lifting_days",
    [
        (),
        (Weekday.WEDNESDAY,),
        # The days before the threshold run and the long run.
        (Weekday.WEDNESDAY, Weekday.SATURDAY),
        (Weekday.MONDAY, Weekday.WEDNESDAY, Weekday.SATURDAY),
    ],
)
@pytest.mark.parametrize("gear", [None, frozenset[GearKey](), GEAR])
@pytest.mark.parametrize(("session_min", "long_run_min"), [(45, 120), (75, 180)])
def test_the_generated_maintenance_plan_passes_where_the_template_holds_it(
    run_days: int,
    lifting_days: tuple[Weekday, ...],
    gear: frozenset[GearKey] | None,
    session_min: int,
    long_run_min: int,
) -> None:
    template = WeeklyTemplate(
        frozenset({Weekday.SUNDAY, *_RUN_DAYS[: run_days - 1]}),
        Weekday.SUNDAY,
        frozenset(lifting_days),
        session_min,
        long_run_min,
    )
    exercises = () if gear is None else tuple(suggest(gear))
    capacity = _capacity_m(template)
    for baseline_mi, share in product((10, 18, 25, 50), (0.7, 1, 1.1, 1.4, 3)):
        baseline = BaselineValues(baseline_mi * MILE_M, 5, 10 * MILE_M, 372.8)
        target = min(max(baseline.weekly_distance_m * share, MIN_TARGET_M), MAX_TARGET_M)
        request = ProposalRequest(
            None,
            STARTS_ON,
            MAINTENANCE_WEEKS,
            DistanceUnit.MILES,
            baseline,
            ZONES,
            template,
            exercises=exercises,
            weekly_target_m=target,
        )
        context = GuardrailContext(
            None,
            STARTS_ON,
            template,
            baseline.weekly_distance_m,
            ZONES,
            frozenset(e.key for e in exercises),
            gym_exercises=frozenset(e.key for e in suggest(FULL_GYM)),
            weekly_target_m=target,
        )

        proposal = GeneratedProposer().propose(request)

        failures = {f.guardrail for f in check(proposal, context)}
        broken = check(GeneratedProposer(retry=True).propose(request), context)
        # Week 4 has the highest aim: the ramp from the baseline, up to the target.
        aim = min(target, baseline.weekly_distance_m * (1 + WEEKLY_INCREASE_MAX) ** 4)
        if capacity * (1 + TOLERANCE) < aim * (1 - WEEKLY_TARGET_MATCH):
            assert failures == {Guardrail.WEEKLY_TARGET}, (baseline_mi, share)
            continue
        assert failures == set(), (baseline_mi, share)
        assert [(f.guardrail, f.week) for f in broken] == [(Guardrail.WEEKLY_TARGET, 4)]
        lifts = Counter(week_of(STARTS_ON, lift.on) for lift in proposal.lifts)
        expected = min(MAINTENANCE_LIFTS, len(lifting_days)) if exercises else 0
        assert [lifts[n] for n in range(1, 5)] == [expected] * 4
        runs = Counter((week_of(STARTS_ON, s.on), s.run_type) for s in proposal.sessions)
        assert {runs[n, RunType.LONG] + runs[n, RunType.THRESHOLD] for n in range(1, 5)} == {2}


def test_a_recovery_block_has_no_event_and_its_mobility_sessions(
    client: TestClient, migrated_engine: Engine
) -> None:
    event_plan = _build(client)
    client.post(f"/api/plans/{event_plan}/approve")
    # A rebuild of the event plan waits for approval when the block starts.
    builds, plans = SqlPlanBuildStore(migrated_engine), SqlPlanStore(migrated_engine)
    rebuild = builds.start(HALF, NOW, base_plan_id=event_plan)
    stale = plans.add_pending(rebuild.id, design_plan(), STARTS_ON, 0, NOW)
    builds.finish(rebuild.id, BuildState.READY, NOW, plan_id=stale.id)
    first = block_start(HALF.run_on)
    proposal = recovery_block(first, 1, TEMPLATE, ZONES, 64_000, today=first)
    block = plans.add_recovery(event_plan, proposal, first, 64_000, NOW)
    assert block is not None

    refused = client.post(f"/api/plans/{stale.id}/approve")
    active = client.get("/api/plans").json()["active"]

    # The rebuild was rejected with the switch, so it can never replace the block.
    assert refused.status_code == 409
    assert refused.json() == {"detail": "This plan is not waiting for approval."}

    assert (active["kind"], active["event"], active["weekly_target_m"]) == ("recovery", None, None)
    assert active["detail_through"] == 1
    assert {s["run_type"] for s in active["sessions"]} == {"easy"}
    assert active["lifts"] == []
    assert active["mobility"] == [
        {
            "id": m.id,
            "on": m.on.isoformat(),
            "minutes": 20,
            "description": "Mobility: hips, calves and ankles",
            "state": "planned",
            "marked_at": None,
        }
        for m in block.mobility
    ]
    assert len(active["mobility"]) == len(TEMPLATE.lifting_days)
