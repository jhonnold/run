from collections.abc import Iterator
from datetime import date, timedelta
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine

from run_app.adapters.db import SqlGarminKeyStore, create_db_engine
from run_app.api.garmin import garmin_manager
from run_app.app import build_app
from run_app.errors import GarminUnavailableError
from run_app.managers.garmin import GarminConnectionManager
from run_app.models import GarminConnection, StoredGarminKey
from tests.fakes import FakeGarminKeyChecker, FakeGarminKeyStore

TODAY = date(2026, 11, 28)
VALID_KEY = "valid-key-6f1c"
INVALID_KEY = "invalid-key-93ab"
REJECTED_TEXT = (
    "Garmin rejected this key (401). Check that you copied all of it and that it is not expired."
)


def manager_with(
    store: FakeGarminKeyStore,
    checker: FakeGarminKeyChecker | None = None,
) -> GarminConnectionManager:
    return GarminConnectionManager(
        checker or FakeGarminKeyChecker({VALID_KEY}),
        store,
        lambda: TODAY,
    )


@pytest.mark.parametrize(
    ("days", "expires_soon"),
    [(15, False), (14, True), (1, True), (0, True), (-3, True)],
)
def test_the_status_warns_from_14_days_before_expiry(days: int, *, expires_soon: bool) -> None:
    expires_on = TODAY + timedelta(days=days)
    store = FakeGarminKeyStore(StoredGarminKey(api_key=VALID_KEY, expires_on=expires_on))

    assert manager_with(store).status() == GarminConnection(
        connected=True,
        expires_on=expires_on,
        days_left=days,
        expires_soon=expires_soon,
    )


def test_the_status_with_no_key_is_not_connected() -> None:
    assert manager_with(FakeGarminKeyStore()).status() == GarminConnection(connected=False)


@pytest.fixture
def engine(database_path: Path) -> Iterator[Engine]:
    engine = create_db_engine(f"sqlite:///{database_path}")
    yield engine
    engine.dispose()


def client_with(engine: Engine, checker: FakeGarminKeyChecker) -> TestClient:
    app = build_app()
    manager = GarminConnectionManager(checker, SqlGarminKeyStore(engine), lambda: TODAY)
    app.dependency_overrides[garmin_manager] = lambda: manager
    return TestClient(app)


def put_key(client: TestClient, api_key: str, expires_on: str = "2027-10-03") -> dict[str, str]:
    response = client.put(
        "/api/garmin/connection",
        json={"api_key": api_key, "expires_on": expires_on},
    )
    assert api_key not in response.text
    return {"status": str(response.status_code), "body": response.text}


def test_a_valid_key_connects_and_shows_the_expiry_date(engine: Engine) -> None:
    with client_with(engine, FakeGarminKeyChecker({VALID_KEY})) as client:
        response = client.put(
            "/api/garmin/connection",
            json={"api_key": f"  {VALID_KEY}\n", "expires_on": "2027-10-03"},
        )
        status = client.get("/api/garmin/connection")

    expected = {
        "connected": True,
        "expires_on": "2027-10-03",
        "days_left": 309,
        "expires_soon": False,
    }
    assert response.status_code == 200
    assert response.json() == expected
    assert status.json() == expected
    assert VALID_KEY not in response.text
    assert VALID_KEY not in status.text
    assert SqlGarminKeyStore(engine).load() == StoredGarminKey(
        api_key=VALID_KEY,
        expires_on=date(2027, 10, 3),
    )


def test_with_no_key_the_api_is_not_connected(engine: Engine) -> None:
    with client_with(engine, FakeGarminKeyChecker({VALID_KEY})) as client:
        response = client.get("/api/garmin/connection")

    assert response.json() == {
        "connected": False,
        "expires_on": None,
        "days_left": None,
        "expires_soon": False,
    }


def test_an_invalid_key_shows_the_error_and_stores_nothing(engine: Engine) -> None:
    with client_with(engine, FakeGarminKeyChecker({VALID_KEY})) as client:
        result = put_key(client, INVALID_KEY)

    assert result["status"] == "422"
    assert REJECTED_TEXT in result["body"]
    assert SqlGarminKeyStore(engine).load() is None


def test_an_invalid_replacement_keeps_the_old_key(engine: Engine) -> None:
    with client_with(engine, FakeGarminKeyChecker({VALID_KEY})) as client:
        put_key(client, VALID_KEY)
        result = put_key(client, INVALID_KEY, "2027-12-01")

    assert result["status"] == "422"
    assert SqlGarminKeyStore(engine).load() == StoredGarminKey(
        api_key=VALID_KEY,
        expires_on=date(2027, 10, 3),
    )


def test_garmin_down_is_a_bad_gateway_and_stores_nothing(engine: Engine) -> None:
    checker = FakeGarminKeyChecker({VALID_KEY}, error=GarminUnavailableError())
    with client_with(engine, checker) as client:
        result = put_key(client, VALID_KEY)

    assert result["status"] == "502"
    assert "Garmin is not reachable" in result["body"]
    assert SqlGarminKeyStore(engine).load() is None


def test_a_past_expiry_date_is_refused_without_a_call_to_garmin(engine: Engine) -> None:
    checker = FakeGarminKeyChecker({VALID_KEY})
    with client_with(engine, checker) as client:
        result = put_key(client, VALID_KEY, "2026-11-27")

    assert result["status"] == "422"
    assert "The expiry date is in the past." in result["body"]
    assert checker.checked == []


@pytest.mark.parametrize(
    "body",
    [{"api_key": VALID_KEY}, {"api_key": VALID_KEY, "expires_on": "soon"}, {"api_key": "  "}],
    ids=["no date", "bad date", "blank key"],
)
def test_a_bad_request_does_not_echo_the_key(engine: Engine, body: dict[str, str]) -> None:
    with client_with(engine, FakeGarminKeyChecker({VALID_KEY})) as client:
        response = client.put("/api/garmin/connection", json=body)

    assert response.status_code == 422
    assert VALID_KEY not in response.text
    assert SqlGarminKeyStore(engine).load() is None
