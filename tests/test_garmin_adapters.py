import base64
import io
import json
from datetime import date
from pathlib import Path

import pytest
import requests
from requests.adapters import BaseAdapter

from run_app.adapters.db import SqlGarminKeyStore, create_db_engine, upgrade_to_head
from run_app.adapters.garmin import GarminKeyChecker
from run_app.errors import GarminKeyRejectedError, GarminUnavailableError
from run_app.models import StoredGarminKey

KEY_EXCHANGE_URL = (
    "https://personal.connectapi.garmin.com"
    "/personalapitoken-service/personal-api/personal-api-key/token"
)


def jwt_with_exp(exp: int) -> str:
    payload = base64.urlsafe_b64encode(json.dumps({"exp": exp}).encode()).decode().rstrip("=")
    return f"header.{payload}.signature"


class ReplayTransport(BaseAdapter):
    """Answer every request with one recorded response, or raise one error."""

    def __init__(self, status: int = 200, body: str = "", error: Exception | None = None) -> None:
        super().__init__()
        self._status = status
        self._body = body
        self._error = error
        self.requests: list[requests.PreparedRequest] = []

    def send(
        self,
        request: requests.PreparedRequest,
        *_args: object,
        **_kwargs: object,
    ) -> requests.Response:
        self.requests.append(request)
        if self._error is not None:
            raise self._error
        response = requests.Response()
        response.status_code = self._status
        response.raw = io.BytesIO(self._body.encode())
        response.url = str(request.url)
        response.request = request
        return response

    def close(self) -> None:
        pass


def checker_with(transport: ReplayTransport, tmp_path: Path) -> GarminKeyChecker:
    session = requests.Session()
    session.mount("https://", transport)
    return GarminKeyChecker(tmp_path / "token.json", session=session)


def test_a_valid_key_passes_and_caches_the_token(tmp_path: Path) -> None:
    transport = ReplayTransport(body=jwt_with_exp(4_000_000_000))

    checker_with(transport, tmp_path).check("good-key")

    assert transport.requests[0].url == KEY_EXCHANGE_URL
    assert transport.requests[0].headers["Authorization"] == "ApiKey good-key"
    assert (tmp_path / "token.json").exists()


@pytest.mark.parametrize("status", [401, 403])
def test_a_rejected_key_raises_with_its_status(tmp_path: Path, status: int) -> None:
    transport = ReplayTransport(status=status, body="Unauthorized")

    with pytest.raises(GarminKeyRejectedError) as raised:
        checker_with(transport, tmp_path).check("bad-key")

    assert raised.value.status_code == status


@pytest.mark.parametrize(
    "transport",
    [
        ReplayTransport(status=500, body="Server error"),
        ReplayTransport(status=429, body="Too many requests"),
        ReplayTransport(body="not a token"),
        ReplayTransport(error=requests.ConnectionError("no route")),
        ReplayTransport(error=requests.Timeout("too slow")),
    ],
    ids=["server error", "rate limited", "not a token", "connection error", "timeout"],
)
def test_a_garmin_failure_raises_unavailable(tmp_path: Path, transport: ReplayTransport) -> None:
    with pytest.raises(GarminUnavailableError):
        checker_with(transport, tmp_path).check("good-key")


def test_the_store_saves_loads_and_replaces_the_key(database_path: Path) -> None:
    engine = create_db_engine(f"sqlite:///{database_path}")
    upgrade_to_head(engine)
    store = SqlGarminKeyStore(engine)

    assert store.load() is None

    store.save(StoredGarminKey(api_key="first", expires_on=date(2027, 10, 3)))
    store.save(StoredGarminKey(api_key="second", expires_on=date(2027, 11, 1)))

    assert store.load() == StoredGarminKey(api_key="second", expires_on=date(2027, 11, 1))
    engine.dispose()
