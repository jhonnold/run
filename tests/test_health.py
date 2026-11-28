from pathlib import Path

import pytest
from alembic.script import ScriptDirectory
from fastapi.testclient import TestClient

from run_app.adapters.db import migration_config
from run_app.api.health import health_manager
from run_app.app import build_app
from run_app.errors import DatabaseUnavailableError
from run_app.managers.health import HealthManager


class UnavailableProbe:
    def schema_revision(self) -> str:
        raise DatabaseUnavailableError


def test_health_reports_schema_revision(database_path: Path) -> None:
    with TestClient(build_app()) as client:
        response = client.get("/api/health")

    assert database_path.exists()
    assert response.status_code == 200
    head = ScriptDirectory.from_config(migration_config()).get_current_head()
    assert response.json() == {"status": "ok", "schema_revision": head}


@pytest.mark.usefixtures("database_path")
def test_health_fails_when_database_is_unavailable() -> None:
    app = build_app()
    app.dependency_overrides[health_manager] = lambda: HealthManager(UnavailableProbe())

    with TestClient(app) as client:
        response = client.get("/api/health")

    assert response.status_code == 503
    assert response.json() == {"detail": "Database unavailable"}
