from datetime import UTC, datetime, timedelta
from pathlib import Path

from fastapi.testclient import TestClient
from sqlalchemy import Engine

from run_app.adapters.db import SqlPlanBuildStore, SqlPlanStore
from run_app.api.claude import claude_manager
from run_app.app import build_app
from run_app.errors import ClaudeUnavailableError
from run_app.managers.claude import ClaudeManager
from run_app.models import BuildState, ClaudeLogin
from tests.fakes import StubLoginProbe
from tests.plans import HALF, STARTS_ON, design_plan

NOW = datetime(2026, 12, 4, 18, tzinfo=UTC)
EXPIRES = datetime(2026, 12, 18, 9, tzinfo=UTC)


def _get(manager: ClaudeManager) -> TestClient:
    app = build_app()
    app.dependency_overrides[claude_manager] = lambda: manager
    return TestClient(app)


def test_tests_read_a_fake_login_and_never_run_the_cli(database_path: Path) -> None:
    with TestClient(build_app()) as client:
        response = client.get("/api/claude")

    assert database_path.exists()
    assert response.json() == {
        "logged_in": True,
        "method": "fake",
        "expires_at": None,
        "calls_7_days": 0,
    }


def test_the_login_and_the_calls_of_the_last_7_days(migrated_engine: Engine) -> None:
    builds = SqlPlanBuildStore(migrated_engine)
    for days_ago, calls in [(8, 3), (2, 2)]:
        build = builds.start(HALF, NOW - timedelta(days=days_ago))
        for _ in range(calls):
            builds.add_try(build.id, ())
        builds.finish(build.id, BuildState.FAILED, NOW - timedelta(days=days_ago))
    # The rebuilds of a lifting session count too.
    plans = SqlPlanStore(migrated_engine)
    lift = plans.add_pending(build.id, design_plan(), STARTS_ON, 0, NOW).lifts[0]
    for days_ago, tries in [(8, 2), (1, 2), (0, 1)]:
        plans.add_rebuild(lift.id or 0, tries, NOW - timedelta(days=days_ago))
    probe = StubLoginProbe(ClaudeLogin(logged_in=True, method="claude.ai", expires_at=EXPIRES))

    with _get(ClaudeManager(probe, builds, lambda: NOW)) as client:
        response = client.get("/api/claude")

    assert response.json() == {
        "logged_in": True,
        "method": "claude.ai",
        "expires_at": "2026-12-18T09:00:00Z",
        "calls_7_days": 5,
    }


def test_a_cli_that_cannot_run_is_unavailable(migrated_engine: Engine) -> None:
    probe = StubLoginProbe(ClaudeUnavailableError("The Claude CLI at claude could not be run."))
    manager = ClaudeManager(probe, SqlPlanBuildStore(migrated_engine), lambda: NOW)

    with _get(manager) as client:
        response = client.get("/api/claude")

    assert response.status_code == 503
    assert response.json() == {"detail": "The Claude CLI at claude could not be run."}
