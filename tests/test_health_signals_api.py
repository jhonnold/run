from collections.abc import Generator
from contextlib import contextmanager
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

from fastapi.testclient import TestClient
from sqlalchemy import Engine

from run_app.adapters.db import SqlSyncLog, create_db_engine
from run_app.adapters.health_signals_db import SqlHealthSignalStore
from run_app.api.health_signals import health_signals_manager
from run_app.app import build_app
from run_app.health_signals import HealthSignal, HealthSyncAttempt, HealthValue
from run_app.managers.health_signals import HealthSignalsManager
from tests.fakes import FakeGarminKeyStore, FakeHealthSignalSource

TODAY = date(2026, 12, 4)
NOW = datetime(2026, 12, 4, 18, tzinfo=UTC)


@contextmanager
def _client(engine: Engine) -> Generator[TestClient]:
    manager = HealthSignalsManager(
        FakeHealthSignalSource(),
        FakeGarminKeyStore(),
        SqlHealthSignalStore(engine),
        SqlSyncLog(engine),
        today=lambda: TODAY,
        now=lambda: NOW,
    )
    app = build_app()
    app.dependency_overrides[health_signals_manager] = lambda: manager
    with TestClient(app) as client:
        yield client


def test_every_signal_has_one_point_a_day_and_a_missing_day_is_null(
    migrated_engine: Engine,
) -> None:
    store = SqlHealthSignalStore(migrated_engine)
    store.upsert(
        [
            HealthValue(TODAY, HealthSignal.HRV, 51.0),
            HealthValue(TODAY - timedelta(days=2), HealthSignal.HRV, 55.0),
        ],
        NOW,
    )
    with _client(migrated_engine) as client:
        never = client.get("/api/health-signals").json()
        store.record(HealthSyncAttempt(NOW, NOW))
        body = client.get("/api/health-signals").json()
        store.record(HealthSyncAttempt(NOW, NOW + timedelta(hours=6), "Garmin is down."))
        failed = client.get("/api/health-signals").json()

    assert never["sync"] == {"state": "never", "last_synced_at": None, "error": None}
    assert body["sync"] == {"state": "ok", "last_synced_at": "2026-12-04T18:00:00Z", "error": None}
    assert failed["sync"] == {
        "state": "failed",
        "last_synced_at": "2026-12-04T18:00:00Z",
        "error": "Garmin is down.",
    }
    assert (body["today"], body["days"]) == ("2026-12-04", 90)
    assert [s["signal"] for s in body["signals"]] == [signal.value for signal in HealthSignal]
    assert all(len(s["points"]) == 90 for s in body["signals"])
    hrv = body["signals"][1]
    assert hrv["latest"] == {"day": "2026-12-04", "value": 51.0}
    assert hrv["normal_range"] is None
    assert hrv["points"][0]["day"] == "2026-09-06"
    assert hrv["points"][-3:] == [
        {"day": "2026-12-02", "value": 55.0, "average": None},
        {"day": "2026-12-03", "value": None, "average": None},
        {"day": "2026-12-04", "value": 51.0, "average": None},
    ]


def test_the_range_is_one_of_the_page_ranges(migrated_engine: Engine) -> None:
    with _client(migrated_engine) as client:
        fortnight = client.get("/api/health-signals", params={"days": 14})
        ten = client.get("/api/health-signals", params={"days": 10})

    assert fortnight.status_code == 200
    assert fortnight.json()["days"] == 14
    assert all(len(s["points"]) == 14 for s in fortnight.json()["signals"])
    assert ten.status_code == 422


def test_an_unreadable_database_is_503(tmp_path: Path) -> None:
    engine = create_db_engine(f"sqlite:///{tmp_path / 'empty.db'}")
    with _client(engine) as client:
        response = client.get("/api/health-signals")
    engine.dispose()

    assert response.status_code == 503
