from pathlib import Path

import pytest


@pytest.fixture
def database_path(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    path = tmp_path / "data" / "run.db"
    monkeypatch.setenv("RUN_DATABASE_URL", f"sqlite:///{path}")
    return path
