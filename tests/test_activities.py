from datetime import date, timedelta

from fastapi.testclient import TestClient
from sqlalchemy import Engine, text

from run_app.adapters.db import SqlActivityStore, SqlSyncLog
from run_app.api.activities import sync_manager
from run_app.app import build_app
from run_app.errors import GarminUnavailableError
from run_app.managers.sync import SyncManager
from run_app.models import StoredGarminKey
from tests.fakes import FakeActivitySource, FakeClock, FakeGarminKeyStore, a_run

KEY = StoredGarminKey(api_key="key", expires_on=date(2027, 10, 3))


def client_with(
    engine: Engine,
    source: FakeActivitySource,
    clock: FakeClock,
    key: StoredGarminKey | None = KEY,
) -> TestClient:
    manager = SyncManager(
        source,
        FakeGarminKeyStore(key),
        SqlActivityStore(engine),
        SqlSyncLog(engine),
        now=clock.now,
        interval=timedelta(minutes=30),
    )
    app = build_app()
    app.dependency_overrides[sync_manager] = lambda: manager
    return TestClient(app)


def test_sync_now_stores_each_raw_response_and_sets_the_last_sync_time(
    migrated_engine: Engine,
) -> None:
    clock = FakeClock()
    with client_with(migrated_engine, FakeActivitySource((a_run(1, 25),)), clock) as client:
        assert client.get("/api/garmin/sync").json()["last_synced_at"] is None

        response = client.post("/api/garmin/sync")

        assert response.status_code == 200
        assert response.json() == {
            "last_synced_at": "2026-11-29T16:12:00Z",
            "last_attempt_at": "2026-11-29T16:12:00Z",
            "failed": False,
            "error": None,
            "next_sync_at": "2026-11-29T16:42:00Z",
        }
        clock.advance(minutes=5)
        later = client.post("/api/garmin/sync").json()
        assert later["last_synced_at"] == "2026-11-29T16:17:00Z"

    with migrated_engine.connect() as connection:
        rows = connection.execute(text("SELECT endpoint, fetched_at FROM garmin_response")).all()
    assert [tuple(row) for row in rows] == [("/search", "2026-11-29 16:12:00.000000")] * 2


def test_the_activities_show_once_after_two_syncs(migrated_engine: Engine) -> None:
    source = FakeActivitySource((a_run(1, 24), a_run(2, 25)))
    with client_with(migrated_engine, source, FakeClock()) as client:
        client.post("/api/garmin/sync")
        client.post("/api/garmin/sync")

        everything = client.get("/api/activities").json()["activities"]
        recent = client.get("/api/activities", params={"since": "2026-11-25"}).json()

    assert [a["garmin_id"] for a in everything] == [2, 1]
    assert everything[0] == {
        "garmin_id": 2,
        "type": "run",
        "name": "Easy run",
        "started_at": "2026-11-25T06:30:00",
        "duration_s": 2227.0,
        "distance_m": 6470.0,
        "average_hr": 138,
    }
    assert [a["garmin_id"] for a in recent["activities"]] == [2]


def test_a_garmin_error_shows_the_failure_and_keeps_the_old_data(migrated_engine: Engine) -> None:
    source = FakeActivitySource((a_run(1, 24),))
    with client_with(migrated_engine, source, FakeClock()) as client:
        client.post("/api/garmin/sync")
        source.error = GarminUnavailableError()

        response = client.post("/api/garmin/sync")

        assert response.status_code == 200
        assert response.json()["failed"] is True
        assert response.json()["error"] == "Garmin is not reachable."
        assert client.get("/api/garmin/sync").json()["failed"] is True
        assert len(client.get("/api/activities").json()["activities"]) == 1


def test_sync_now_with_no_key_is_a_conflict(migrated_engine: Engine) -> None:
    with client_with(migrated_engine, FakeActivitySource(), FakeClock(), key=None) as client:
        response = client.post("/api/garmin/sync")

    assert response.status_code == 409
    assert response.json() == {"detail": "Connect Garmin first."}
