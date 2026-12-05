from collections.abc import Iterator
from pathlib import Path

import pytest
from sqlalchemy import Engine

from run_app.adapters.db import create_db_engine, upgrade_to_head


@pytest.fixture(autouse=True)
def database_path(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Give every test its own database, so that no test opens the developer's data/run.db."""
    path = tmp_path / "data" / "run.db"
    monkeypatch.setenv("RUN_DATABASE_URL", f"sqlite:///{path}")
    return path


@pytest.fixture(autouse=True)
def no_garmin_poller(monkeypatch: pytest.MonkeyPatch) -> None:
    """Keep the poller off, so that no test calls Garmin."""
    monkeypatch.setenv("RUN_GARMIN_SYNC_MINUTES", "0")


@pytest.fixture(autouse=True)
def no_link_job(monkeypatch: pytest.MonkeyPatch) -> None:
    """Keep the link job off, so that no fixture plan links against the real date."""
    monkeypatch.setenv("RUN_LINK_JOB", "0")


@pytest.fixture(autouse=True)
def no_hevy_send(monkeypatch: pytest.MonkeyPatch) -> None:
    """Keep the Hevy send off, so that no test calls Hevy."""
    monkeypatch.setenv("RUN_HEVY_SEND", "off")


@pytest.fixture(autouse=True)
def no_hevy_read(monkeypatch: pytest.MonkeyPatch) -> None:
    """Keep the Hevy workout read off, so that no test calls Hevy."""
    monkeypatch.setenv("RUN_HEVY_READ", "off")


@pytest.fixture(autouse=True)
def no_adjust_job(monkeypatch: pytest.MonkeyPatch) -> None:
    """Keep the adjustment job off, so that no fixture plan is adjusted against the real date."""
    monkeypatch.setenv("RUN_ADJUST_JOB", "0")


@pytest.fixture(autouse=True)
def no_claude(monkeypatch: pytest.MonkeyPatch) -> None:
    """Build plans with the fake proposer and read a fake login, so that no test runs Claude."""
    monkeypatch.setenv("RUN_PROPOSER", "fake")


@pytest.fixture
def migrated_engine(database_path: Path) -> Iterator[Engine]:
    engine = create_db_engine(f"sqlite:///{database_path}")
    upgrade_to_head(engine)
    yield engine
    engine.dispose()


@pytest.fixture(autouse=True)
def no_recovery_job(monkeypatch: pytest.MonkeyPatch) -> None:
    """Keep the recovery job off, so that no fixture plan moves on against the real date."""
    monkeypatch.setenv("RUN_RECOVERY_JOB", "0")


@pytest.fixture(autouse=True)
def no_weekly_review_job(monkeypatch: pytest.MonkeyPatch) -> None:
    """Keep the weekly review job off, so that no fixture plan is reviewed against the real
    date."""
    monkeypatch.setenv("RUN_WEEKLY_REVIEW_JOB", "0")
