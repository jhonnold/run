import json
import logging
import threading
from collections.abc import Generator, Sequence
from contextlib import contextmanager
from dataclasses import replace
from datetime import UTC, date, datetime, timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine, text

from run_app.adapters.db import SqlActivityStore, SqlPlanStore
from run_app.adapters.hevy import parse_workout
from run_app.adapters.hevy_db import SqlHevyStore
from run_app.api.hevy import hevy_manager
from run_app.api.links import link_manager
from run_app.app import build_app
from run_app.errors import (
    HevyKeyRejectedError,
    HevyNotProError,
    HevyRateLimitedError,
    HevyUnavailableError,
)
from run_app.hevy import (
    HevyFolder,
    HevyTemplate,
    RoutineRecord,
    RoutineSlot,
    RoutineState,
    StoredHevyKey,
    WorkoutRead,
    routine_draft,
)
from run_app.managers.hevy import HevyManager
from run_app.managers.links import LinkManager
from run_app.models import (
    AdjustedSession,
    ExerciseKey,
    HandMark,
    LiftingSession,
    RunSession,
    SessionState,
)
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
    assert response.json() == {
        "connected": False,
        "connected_at": None,
        "workouts_read_at": None,
        "workouts_error": None,
    }


def test_a_key_that_hevy_accepts_is_stored_and_never_sent_back(migrated_engine: Engine) -> None:
    hevy = FakeHevyClient()
    with _client(migrated_engine, hevy) as client:
        response = client.put("/api/hevy/connection", json={"api_key": f" {KEY} "})
        again = client.get("/api/hevy/connection")

    assert response.status_code == 200
    assert response.json() == {
        "connected": True,
        "connected_at": "2026-12-04T18:00:00Z",
        "workouts_read_at": None,
        "workouts_error": None,
    }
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


def _workout_body(workout_id: str, start: str, reps: list[int]) -> str:
    """A Hevy workout of goblet squats, as the adapter keeps it (ASSUMED names)."""
    sets = [{"type": "warmup", "reps": 10, "weight_kg": 9}] + [
        {"type": "normal", "reps": n, "weight_kg": 11.34} for n in reps
    ]
    exercise = {"exercise_template_id": "h-goblet", "title": "Goblet Squat", "sets": sets}
    return json.dumps(
        {
            "id": workout_id,
            "title": "RUN · Legs + core",
            "start_time": start,
            "end_time": start.replace("18:00", "18:40"),
            "updated_at": start,
            "exercises": [exercise],
        }
    )


def test_a_lifting_session_shows_its_planned_and_done_sets_and_the_unlinked_workouts(
    migrated_engine: Engine,
) -> None:
    store = SqlHevyStore(migrated_engine)
    store.save_key(StoredHevyKey(KEY, "u1"), NOW)
    store.save_template(ExerciseKey.GOBLET_SQUAT, HevyTemplate("h-goblet", "Goblet", custom=False))
    store.save_workouts(
        [
            parse_workout(_workout_body("w1", "2026-12-07T18:00:00Z", [8, 8, 8])),
            parse_workout(_workout_body("w2", "2026-12-09T18:00:00Z", [8])),
            parse_workout(_workout_body("w3", "2026-12-15T18:00:00Z", [8])),
        ],
        NOW,
    )
    store.save_read(WorkoutRead(NOW, NOW, "Hevy is not reachable."))
    plan = approved(migrated_engine)
    lift = replace(plan.lifts[0], state=SessionState.COMPLETED, hevy_workout_id="w1")
    SqlPlanStore(migrated_engine).save_links(plan.id, [], [lift])
    with _client(migrated_engine, FakeHevyClient()) as client:
        response = client.get(f"/api/hevy/lifts/{lift.id}")
        unknown = client.get("/api/hevy/lifts/9999")
        connection = client.get("/api/hevy/connection")

    assert response.status_code == 200
    unlinked = {
        "id": "w2",
        "title": "RUN · Legs + core",
        "started_at": "2026-12-09T18:00:00Z",
        "ended_at": "2026-12-09T18:40:00Z",
    }
    assert response.json() == {
        "session_id": lift.id,
        "on": "2026-12-07",
        "description": "Legs + core",
        "state": "completed",
        "profile": "home",
        "workout": unlinked
        | {"id": "w1", "started_at": "2026-12-07T18:00:00Z", "ended_at": "2026-12-07T18:40:00Z"},
        "garmin_id": None,
        "garmin_duration_s": None,
        "marked_at": None,
        "exercises": [
            {
                "title": "Goblet squat",
                "exercise": "goblet_squat",
                "timed": False,
                "planned": {"sets": 3, "reps": 8, "load_kg": lift.exercises[0].load_kg},
                "done": [{"kind": "normal", "reps": 8, "duration_s": None, "weight_kg": 11.34}] * 3,
                "outcome": "in_full",
            }
        ],
        "unlinked": [unlinked],
    }
    assert (unknown.status_code, unknown.json()["detail"]) == (
        404,
        "This lifting session is not in the plan any more.",
    )
    assert connection.json()["workouts_error"] == "Hevy is not reachable."
    assert connection.json()["workouts_read_at"] == "2026-12-04T18:00:00Z"


def test_a_hevy_workout_is_linked_by_hand_to_a_lift_of_its_week_and_its_link_removed(
    migrated_engine: Engine,
) -> None:
    store = SqlHevyStore(migrated_engine)
    store.save_key(StoredHevyKey(KEY, "u1"), NOW)
    store.save_workouts([parse_workout(_workout_body("w1", "2026-12-07T18:00:00Z", [8]))], NOW)
    plan = approved(migrated_engine)
    monday, friday, next_monday = plan.lifts[:3]
    manager = LinkManager(
        SqlPlanStore(migrated_engine),
        SqlActivityStore(migrated_engine),
        today=lambda: TODAY,
        now=lambda: NOW,
        workouts=store,
        tz=UTC,
    )
    app = build_app()
    app.dependency_overrides[link_manager] = lambda: manager
    with TestClient(app) as client:
        choices = client.get("/api/hevy/workouts/w1/link")
        preview = client.get(f"/api/hevy/workouts/w1/link/preview?session_id={friday.id}")
        saved = client.put("/api/hevy/workouts/w1/link", json={"session_id": friday.id})
        removed = client.put("/api/hevy/workouts/w1/link", json={"session_id": None})
        refused = [
            client.get("/api/hevy/workouts/w9/link"),
            client.put("/api/hevy/workouts/w1/link", json={"session_id": next_monday.id}),
            client.put("/api/hevy/workouts/w1/link", json={"session_id": 9999}),
        ]

    assert choices.json()["week_starts_on"] == "2026-12-07"
    assert [c["session"]["id"] for c in choices.json()["sessions"]] == [monday.id, friday.id]
    assert preview.status_code == 200
    assert preview.json() == saved.json()
    moved = saved.json()["workouts"][0]
    assert (moved["id"], moved["title"], moved["session"]["id"]) == (
        "w1",
        "RUN · Legs + core",
        friday.id,
    )
    assert [(c["before"], c["session"]["state"]) for c in saved.json()["sessions"]] == [
        ("planned", "completed")
    ]
    assert removed.json()["workouts"] == [
        {"id": "w1", "title": "RUN · Legs + core", "session": None}
    ]
    assert store.unplanned_workouts() == {"w1"}
    assert [(r.status_code, r.json()["detail"]) for r in refused] == [
        (404, "No such Hevy workout."),
        (409, "Pick a session in the week of the activity."),
        (404, "This session is not in the active plan."),
    ]


class _Refusing(SqlPlanStore):
    """A plan store whose save of a Hevy link change is refused, as after a change meanwhile."""

    def save_workout_change(  # noqa: PLR0913 - as the store's
        self,
        plan_id: int,
        workout_id: str,
        runs: Sequence[RunSession],
        lifts: Sequence[LiftingSession],
        *,
        removed_at: datetime | None,
        ruled: Sequence[AdjustedSession] = (),
    ) -> bool:
        del plan_id, workout_id, runs, lifts, removed_at, ruled
        return False


def test_a_hevy_link_change_that_the_store_refuses_is_a_conflict(migrated_engine: Engine) -> None:
    store = SqlHevyStore(migrated_engine)
    store.save_key(StoredHevyKey(KEY, "u1"), NOW)
    store.save_workouts([parse_workout(_workout_body("w1", "2026-12-07T18:00:00Z", [8]))], NOW)
    friday = approved(migrated_engine).lifts[1]
    manager = LinkManager(
        _Refusing(migrated_engine),
        SqlActivityStore(migrated_engine),
        today=lambda: TODAY,
        now=lambda: NOW,
        workouts=store,
        tz=UTC,
    )
    app = build_app()
    app.dependency_overrides[link_manager] = lambda: manager
    with TestClient(app) as client:
        saved = client.put("/api/hevy/workouts/w1/link", json={"session_id": friday.id})

    assert (saved.status_code, saved.json()["detail"]) == (
        409,
        "The plan changed. Open the link again.",
    )


def test_send_again_sends_the_routine_of_a_planned_lift_now(migrated_engine: Engine) -> None:
    """AC5: the second send is an update of the same routine, with the send job off."""
    SqlHevyStore(migrated_engine).save_key(StoredHevyKey(KEY, "u1"), NOW)
    plan = approved(migrated_engine)
    hevy = FakeHevyClient()
    hevy.known_folders = [HevyFolder(9, "RUN")]
    with _client(migrated_engine, hevy) as client:
        first = client.post(f"/api/hevy/routines/{plan.lifts[1].id}/send")
        created = [args[1] for name, args in hevy.calls if name == "create_routine"]
        hevy.calls.clear()
        again = client.post(f"/api/hevy/routines/{plan.lifts[1].id}/send")

    assert (first.status_code, again.status_code) == (202, 202)
    assert len(created) == len(plan.lifts)
    assert [(name, args[1]) for name, args in hevy.calls] == [("update_routine", "r2")]
    assert KEY not in again.text


def test_send_again_is_refused_for_an_unknown_or_done_lift_with_no_key_or_while_busy(
    migrated_engine: Engine,
) -> None:
    plan = approved(migrated_engine)
    done = replace(plan.lifts[1], state=SessionState.COMPLETED, mark=HandMark(40, NOW))
    SqlPlanStore(migrated_engine).save_lift(done)
    lock = threading.Lock()
    hevy = FakeHevyClient()
    with _client(migrated_engine, hevy, lock) as client:
        no_key = client.post(f"/api/hevy/routines/{plan.lifts[2].id}/send")
        SqlHevyStore(migrated_engine).save_key(StoredHevyKey(KEY, "u1"), NOW)
        unknown = client.post("/api/hevy/routines/9999/send")
        not_planned = client.post(f"/api/hevy/routines/{done.id}/send")
        lock.acquire()
        busy = client.post(f"/api/hevy/routines/{plan.lifts[2].id}/send")
        lock.release()

    assert [(r.status_code, r.json()["detail"]) for r in (no_key, unknown, not_planned, busy)] == [
        (409, "Connect Hevy first."),
        (404, "This lifting session is not in the plan from today on."),
        (409, "Only a planned lifting session is sent to Hevy."),
        (503, "Hevy is busy sending. Try again in a minute."),
    ]
    assert hevy.calls == []
