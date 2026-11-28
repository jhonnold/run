from collections.abc import Iterator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from run_app.app import build_app

INDEX = "<!doctype html><title>run</title>"


@pytest.fixture
def client(
    database_path: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> Iterator[TestClient]:
    web_dir = tmp_path / "dist"
    (web_dir / "assets").mkdir(parents=True)
    (web_dir / "index.html").write_text(INDEX)
    (web_dir / "assets" / "app.js").write_text("console.log('run')")
    monkeypatch.setenv("RUN_WEB_DIR", str(web_dir))
    with TestClient(build_app()) as client:
        yield client
    assert database_path.exists()


@pytest.mark.parametrize("path", ["/", "/plan", "/settings", "/no/such/page"])
def test_app_routes_serve_the_index(client: TestClient, path: str) -> None:
    response = client.get(path)

    assert response.status_code == 200
    assert response.text == INDEX


def test_files_are_served(client: TestClient) -> None:
    response = client.get("/assets/app.js")

    assert response.status_code == 200
    assert response.text == "console.log('run')"


def test_a_missing_file_is_not_found(client: TestClient) -> None:
    response = client.get("/assets/missing.js")

    assert response.status_code == 404


@pytest.mark.parametrize("path", ["/api", "/api/nope"])
def test_an_unknown_api_path_is_not_found(client: TestClient, path: str) -> None:
    response = client.get(path)

    assert response.status_code == 404
    assert response.json() == {"detail": "Not Found"}


def test_the_api_still_answers(client: TestClient) -> None:
    response = client.get("/api/health")

    assert response.status_code == 200
    assert response.json()["status"] == "ok"
