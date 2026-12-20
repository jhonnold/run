from collections.abc import Generator
from contextlib import contextmanager
from datetime import UTC, date, datetime

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine

from run_app.adapters.claude_fake import GeneratedProposer
from run_app.adapters.db import (
    SqlActivityStore,
    SqlPlanBuildStore,
    SqlPlanStore,
    SqlResultStore,
    SqlSettingsStore,
)
from run_app.api.lifts import lift_manager
from run_app.app import build_app
from run_app.errors import ClaudeNotLoggedInError, ClaudeUnavailableError, InvalidProposalError
from run_app.managers.lifts import LiftManager, LiftProposer
from run_app.managers.pace_zones import PaceZoneManager
from run_app.managers.plans import NOT_LOGGED_IN
from run_app.managers.settings import SettingsManager
from run_app.models import HomeGym, Plan, Result
from run_app.recovery import block_start, recovery_block
from tests.fakes import FakeLiftProposer
from tests.plans import GEAR, HALF, MILE_M, STARTS_ON, TEMPLATE, ZONES, design_plan

TODAY = date(2026, 12, 4)
NOW = datetime(2026, 12, 4, 18, tzinfo=UTC)


@pytest.fixture
def plan(migrated_engine: Engine) -> Plan:
    """The design plan, active, with the result, template and home gym that it was built for."""
    SqlResultStore(migrated_engine).save(Result(21_097.5, 6300, date(2026, 11, 1), "Half"), NOW)
    SqlSettingsStore(migrated_engine).save_weekly_template(TEMPLATE)
    SqlSettingsStore(migrated_engine).save_home_gym(HomeGym(GEAR))
    build = SqlPlanBuildStore(migrated_engine).start(HALF, NOW)
    store = SqlPlanStore(migrated_engine)
    pending = store.add_pending(build.id, design_plan(), STARTS_ON, 24 * MILE_M, NOW)
    return store.approve(pending.id, NOW)


@contextmanager
def _client(engine: Engine, proposer: LiftProposer) -> Generator[TestClient]:
    zones = PaceZoneManager(
        SqlResultStore(engine), SqlActivityStore(engine), lambda: TODAY, lambda: NOW
    )
    manager = LiftManager(
        proposer,
        SqlPlanStore(engine),
        zones=zones,
        settings=SettingsManager(SqlSettingsStore(engine)),
        today=lambda: TODAY,
        now=lambda: NOW,
    )
    app = build_app()
    app.dependency_overrides[lift_manager] = lambda: manager
    with TestClient(app) as client:
        yield client


def _id(plan: Plan, index: int) -> int:
    session_id = plan.lifts[index].id
    assert session_id is not None
    return session_id


def test_a_switch_to_gym_returns_the_plans_with_that_session_rebuilt(
    plan: Plan, migrated_engine: Engine
) -> None:
    monday = _id(plan, 0)
    with _client(migrated_engine, GeneratedProposer()) as client:
        before = client.get("/api/plans").json()["active"]

        response = client.put(f"/api/lifting-sessions/{monday}/profile", json={"profile": "gym"})
        again = client.put(f"/api/lifting-sessions/{monday}/profile", json={"profile": "gym"})

    assert response.status_code == 200
    active = response.json()["active"]
    switched = active["lifts"][0]
    assert (switched["id"], switched["on"], switched["profile"]) == (monday, "2026-12-07", "gym")
    assert "Leg press" in [e["name"] for e in switched["exercises"]]
    assert active["lifts"][1] == before["lifts"][1]
    assert (active["weeks"], active["sessions"]) == (before["weeks"], before["sessions"])
    assert again.json() == response.json()
    assert SqlPlanBuildStore(migrated_engine).calls_since(NOW) == 1


def test_a_failed_switch_is_a_conflict_and_keeps_the_exercises(
    plan: Plan, migrated_engine: Engine
) -> None:
    bad = InvalidProposalError("exercises: Field required")
    with _client(migrated_engine, FakeLiftProposer(bad, bad)) as client:
        before = client.get("/api/plans").json()["active"]["lifts"][0]

        response = client.put(
            f"/api/lifting-sessions/{_id(plan, 0)}/profile", json={"profile": "gym"}
        )

        after = client.get("/api/plans").json()["active"]["lifts"][0]
    assert response.status_code == 409
    detail = response.json()["detail"]
    assert detail.startswith("No valid lifting session after 2 tries. The exercises stay as they")
    assert "exercises: Field required" in detail
    assert after == before


@pytest.mark.parametrize(
    ("error", "detail"),
    [(ClaudeNotLoggedInError(), NOT_LOGGED_IN), (ClaudeUnavailableError("timeout"), "timeout")],
)
def test_a_claude_error_is_unavailable(
    plan: Plan, migrated_engine: Engine, error: Exception, detail: str
) -> None:
    with _client(migrated_engine, FakeLiftProposer(error)) as client:
        response = client.put(
            f"/api/lifting-sessions/{_id(plan, 0)}/profile", json={"profile": "gym"}
        )

    assert (response.status_code, response.json()["detail"]) == (503, detail)


def test_a_session_that_is_not_a_lifting_session_is_not_found(
    plan: Plan, migrated_engine: Engine
) -> None:
    run = plan.sessions[0].id
    with _client(migrated_engine, FakeLiftProposer()) as client:
        for session_id in (999, run):
            url = f"/api/lifting-sessions/{session_id}"
            assert client.put(f"{url}/profile", json={"profile": "gym"}).status_code == 404
            assert client.post(f"{url}/mark", json={"minutes": 38}).status_code == 404
            assert client.delete(f"{url}/mark").status_code == 404


def test_the_runner_marks_a_session_and_undoes_the_mark(
    plan: Plan, migrated_engine: Engine
) -> None:
    url = f"/api/lifting-sessions/{_id(plan, 1)}"
    # A fixed today before the plan, so the unmarked session is planned and not missed.
    with _client(migrated_engine, FakeLiftProposer()) as client:
        for minutes in (0, 301):
            assert client.post(f"{url}/mark", json={"minutes": minutes}).status_code == 422

        marked = client.post(f"{url}/mark", json={"minutes": 38})
        switch = client.put(f"{url}/profile", json={"profile": "gym"})
        undone = client.delete(f"{url}/mark")
        again = client.delete(f"{url}/mark")

    lift = marked.json()["active"]["lifts"][1]
    assert (lift["state"], lift["marked_min"]) == ("completed", 38)
    assert lift["marked_at"] is not None
    assert switch.status_code == 409
    assert "completed" in switch.json()["detail"]
    lift = undone.json()["active"]["lifts"][1]
    assert (lift["state"], lift["marked_at"], lift["marked_min"]) == ("planned", None, None)
    assert (again.status_code, again.json()["detail"]) == (
        409,
        "This lifting session has no hand mark.",
    )


def test_the_runner_marks_a_mobility_session_done_and_undoes_the_mark(
    plan: Plan, migrated_engine: Engine
) -> None:
    first = block_start(HALF.run_on)
    proposal = recovery_block(first, 2, TEMPLATE, ZONES, 64_000, today=first)
    block = SqlPlanStore(migrated_engine).add_recovery(plan.id, proposal, first, 64_000, NOW)
    assert block is not None
    mobility = block.mobility[0].id
    url = f"/api/mobility-sessions/{mobility}/mark"
    with _client(migrated_engine, FakeLiftProposer()) as client:
        marked = client.post(url)
        again = client.post(url)
        undone = client.delete(url)
        unmarked = client.delete(url)
        not_found = [
            client.post(f"/api/mobility-sessions/{session_id}/mark")
            for session_id in (999, block.sessions[0].id, plan.lifts[0].id)
        ]

    done = marked.json()["active"]["mobility"][0]
    assert (marked.status_code, done["id"], done["state"]) == (200, mobility, "completed")
    assert done["marked_at"] is not None
    assert (again.status_code, again.json()["detail"]) == (
        409,
        "This mobility session is already done.",
    )
    planned = undone.json()["active"]["mobility"][0]
    assert (planned["state"], planned["marked_at"]) == ("planned", None)
    assert (unmarked.status_code, unmarked.json()["detail"]) == (
        409,
        "This mobility session has no hand mark.",
    )
    assert [(r.status_code, r.json()["detail"]) for r in not_found] == [
        (404, "No mobility session has this id.")
    ] * 3
