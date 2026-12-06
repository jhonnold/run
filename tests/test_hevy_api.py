import logging
import threading
from collections.abc import Generator
from contextlib import contextmanager
from dataclasses import replace
from datetime import UTC, date, datetime, timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine, text

from run_app.adapters.db import SqlPlanStore
from run_app.adapters.hevy_db import SqlHevyStore
from run_app.api.hevy import hevy_manager
from run_app.app import build_app
from run_app.errors import (
    HevyKeyRejectedError,
    HevyNotProError,
    HevyRateLimitedError,
    HevyUnavailableError,
)
from run_app.hevy import (
    HevyTemplate,
    RoutineRecord,
    RoutineSlot,
    RoutineState,
    StoredHevyKey,
    routine_draft,
)
from run_app.managers.hevy import HevyManager
from run_app.models import HandMark, SessionState
from tests.fakes import FakeHevyClient
from tests.test_hevy_send import LIFTS, approved

TODAY = date(2026, 12, 4)
NOW = datetime(2026, 12, 4, 18, tzinfo=UTC)
KEY = "secret-hevy-key"


@contextmanager
def _client(
    engine: Engine, hevy: FakeHevyClient, lock: threading.Lock | None = None
) -> Generator[TestClient]:
    manager = HevyManager(
        hevy,
        SqlHevyStore(engine),
        SqlPlanStore(engine),
        today=lambda: TODAY,
        now=lambda: NOW,
        lock=lock,
        wait_s=0.05,
    )
    app = build_app()
    app.dependency_overrides[hevy_manager] = lambda: manager
    with TestClient(app) as client:
        yield client


def test_with_no_key_the_app_is_not_connected() -> None:
    with TestClient(build_app()) as client:
        response = client.get("/api/hevy/connection")

    assert response.status_code == 200
    assert response.json() == {"connected": False, "connected_at": None}


def test_a_key_that_hevy_accepts_is_stored_and_never_sent_back(migrated_engine: Engine) -> None:
    hevy = FakeHevyClient()
    with _client(migrated_engine, hevy) as client:
        response = client.put("/api/hevy/connection", json={"api_key": f" {KEY} "})
        again = client.get("/api/hevy/connection")

    assert response.status_code == 200
    assert response.json() == {"connected": True, "connected_at": "2026-12-04T18:00:00Z"}
    assert again.json() == response.json()
    assert KEY not in response.text
    assert hevy.calls == [("user", (KEY,))]
    assert SqlHevyStore(migrated_engine).load_key() == StoredHevyKey(KEY, "u1")


@pytest.mark.parametrize(
    ("error", "status", "detail"),
    [
        (
            HevyKeyRejectedError(401),
            422,
            "Hevy rejected this key (401). Check that you copied all of it.",
        ),
        (HevyNotProError(), 422, "This Hevy account has no Hevy Pro. The API key needs it."),
        (HevyUnavailableError(), 502, "Hevy is not reachable. Try again later."),
        (HevyRateLimitedError(), 502, "Hevy is not reachable. Try again later."),
    ],
)
@pytest.mark.parametrize("stored", [None, StoredHevyKey("good-key", "u1")])
def test_a_key_that_hevy_does_not_accept_is_not_stored(
    migrated_engine: Engine,
    error: Exception,
    status: int,
    detail: str,
    stored: StoredHevyKey | None,
) -> None:
    store = SqlHevyStore(migrated_engine)
    if stored is not None:
        store.save_key(stored, datetime(2026, 12, 1, tzinfo=UTC))
    before = store.connection()
    hevy = FakeHevyClient()
    hevy.fail["user"] = error
    with _client(migrated_engine, hevy) as client:
        response = client.put("/api/hevy/connection", json={"api_key": KEY})

    assert (response.status_code, response.json()["detail"]) == (status, detail)
    assert KEY not in response.text
    assert (store.load_key(), store.connection()) == (stored, before)


@pytest.mark.parametrize(
    ("api_key", "detail"),
    [
        ("  ", "Paste the Hevy API key."),
        ("secret\nhevy-key", "That does not look like a Hevy API key."),
        ("secret hevy-key", "That does not look like a Hevy API key."),
        ("secret\x00hevy-key", "That does not look like a Hevy API key."),
        ("secret-hévy-key", "That does not look like a Hevy API key."),
    ],
)
def test_a_blank_or_malformed_key_is_not_sent_to_hevy(
    migrated_engine: Engine, api_key: str, detail: str, caplog: pytest.LogCaptureFixture
) -> None:
    hevy = FakeHevyClient()
    with caplog.at_level(logging.DEBUG), _client(migrated_engine, hevy) as client:
        response = client.put("/api/hevy/connection", json={"api_key": api_key})

    assert (response.status_code, response.json()["detail"]) == (422, detail)
    assert "secret" not in response.text
    assert "secret" not in caplog.text
    assert hevy.calls == []


def test_a_key_sent_while_hevy_is_busy_sending_is_refused_and_not_stored(
    migrated_engine: Engine,
) -> None:
    lock = threading.Lock()
    lock.acquire()
    with _client(migrated_engine, FakeHevyClient(), lock) as client:
        response = client.put("/api/hevy/connection", json={"api_key": KEY})
    lock.release()

    assert (response.status_code, response.json()["detail"]) == (
        503,
        "Hevy is busy sending. Try again in a minute.",
    )
    assert SqlHevyStore(migrated_engine).load_key() is None


def test_a_database_failure_is_unavailable(migrated_engine: Engine) -> None:
    with migrated_engine.begin() as connection:
        connection.execute(text("DROP TABLE hevy_connection"))
    with _client(migrated_engine, FakeHevyClient()) as client:
        read = client.get("/api/hevy/connection")
        write = client.put("/api/hevy/connection", json={"api_key": KEY})

    assert (read.status_code, write.status_code) == (503, 503)
    assert read.json()["detail"] == write.json()["detail"] == "Database unavailable"


def test_with_no_key_no_routine_is_shown() -> None:
    with TestClient(build_app()) as client:
        response = client.get("/api/hevy/routines")

    assert response.json() == {"connected": False, "routines": []}


def test_the_routines_show_which_lifts_are_in_hevy_as_they_are(migrated_engine: Engine) -> None:
    store = SqlHevyStore(migrated_engine)
    store.save_key(StoredHevyKey(KEY, "u1"), NOW)
    store.save_folder_id(9)
    for one in LIFTS:
        for planned in one.exercises:
            store.save_template(planned.exercise, HevyTemplate("h1", "Title", custom=False))
    plan = approved(migrated_engine)
    marked, stale, failing, waiting = plan.lifts
    SqlPlanStore(migrated_engine).save_lift(
        replace(marked, state=SessionState.COMPLETED, mark=HandMark(40, NOW))
    )
    retry_at = NOW + timedelta(minutes=5)

    def record(one: int, state: RoutineState, **fields: object) -> RoutineRecord:
        lift = plan.lifts[one]
        draft = routine_draft(lift, 0, store.templates(), 9)
        found = RoutineRecord(RoutineSlot(lift.on, 0), f"r{one}", "Title", state, draft, NOW)
        return replace(found, **fields)

    store.save_routine(record(0, RoutineState.SENT, draft=None))
    store.save_routine(record(1, RoutineState.SENT, draft=None))
    store.save_routine(
        record(2, RoutineState.FAILED, error="Hevy refused the routine (400).", retry_at=retry_at)
    )
    gone = RoutineSlot(date(2026, 12, 21), 0)
    store.save_routine(RoutineRecord(gone, "r9", "Title", RoutineState.REMOVED, None))
    hevy = FakeHevyClient()
    with _client(migrated_engine, hevy) as client:
        response = client.get("/api/hevy/routines")

    assert response.status_code == 200
    sent_at = "2026-12-04T18:00:00Z"
    assert response.json() == {
        "connected": True,
        "routines": [
            {
                "session_id": marked.id,
                "state": "sent",
                "sent_at": sent_at,
                "error": None,
                "retry_at": None,
            },
            {
                "session_id": stale.id,
                "state": "waiting",
                "sent_at": None,
                "error": None,
                "retry_at": None,
            },
            {
                "session_id": failing.id,
                "state": "failed",
                "sent_at": None,
                "error": "Hevy refused the routine (400).",
                "retry_at": "2026-12-04T18:05:00Z",
            },
            {
                "session_id": waiting.id,
                "state": "waiting",
                "sent_at": None,
                "error": None,
                "retry_at": None,
            },
        ],
    }
    assert KEY not in response.text
    assert hevy.calls == []
