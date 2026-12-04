import io
import logging
import traceback
from pathlib import Path
from urllib.parse import urlsplit

import pytest
import requests
from requests.adapters import BaseAdapter

from run_app.adapters.hevy import HevyApi
from run_app.errors import (
    HevyKeyRejectedError,
    HevyNotProError,
    HevyRateLimitedError,
    HevyUnavailableError,
)
from run_app.hevy import HevyUser

FIXTURES = Path(__file__).parent / "fixtures" / "hevy"
KEY = "secret-hevy-key"

type Reply = tuple[int, str] | Exception


def fixture(name: str) -> str:
    return (FIXTURES / f"{name}.openapi.json").read_text()


class RouteTransport(BaseAdapter):
    """Answer each request by its method and path, and record it."""

    def __init__(self, routes: dict[tuple[str, str], Reply]) -> None:
        super().__init__()
        self._routes = routes
        self.requests: list[requests.PreparedRequest] = []
        self.timeouts: list[object] = []

    def send(
        self, request: requests.PreparedRequest, *_args: object, **kwargs: object
    ) -> requests.Response:
        self.requests.append(request)
        self.timeouts.append(kwargs.get("timeout"))
        reply = self._routes[(str(request.method), urlsplit(str(request.url)).path)]
        if isinstance(reply, Exception):
            raise reply
        response = requests.Response()
        response.status_code, body = reply
        response.raw = io.BytesIO(body.encode())
        if 300 <= response.status_code < 400:
            response.headers["location"] = "https://elsewhere.example/v1/user/info"
        response.url = str(request.url)
        response.request = request
        return response

    def close(self) -> None:
        pass


def api_with(transport: RouteTransport) -> HevyApi:
    session = requests.Session()
    session.mount("https://", transport)
    return HevyApi(session)


def test_the_key_check_sends_the_key_in_the_header_and_reads_the_user() -> None:
    transport = RouteTransport({("GET", "/v1/user/info"): (200, fixture("user_info"))})

    user = api_with(transport).user(KEY)

    assert user == HevyUser("b459cba5-cd6d-463c-abd6-54f8eafcadcb", is_pro=True)
    (request,) = transport.requests
    assert request.url == "https://api.hevyapp.com/v1/user/info"
    assert request.headers["api-key"] == KEY
    assert transport.timeouts == [30]


@pytest.mark.parametrize(
    ("reply", "error"),
    [
        ((401, '{"error": "Unauthorized"}'), HevyKeyRejectedError),
        ((403, '{"error": "Forbidden"}'), HevyKeyRejectedError),
        ((404, '{"error": "User not found"}'), HevyKeyRejectedError),
        ((400, '{"error": "Bad request"}'), HevyKeyRejectedError),
        ((429, ""), HevyRateLimitedError),
        ((503, "Service unavailable"), HevyUnavailableError),
        (requests.ConnectionError("no route"), HevyUnavailableError),
        (requests.Timeout("too slow"), HevyUnavailableError),
        ((200, '{"user": "other shape"}'), HevyUnavailableError),
        ((200, '{"data": {"id": "u1", "is_pro": false}}'), HevyNotProError),
    ],
)
def test_a_key_check_that_fails_raises_a_domain_error(
    reply: Reply, error: type[Exception], caplog: pytest.LogCaptureFixture
) -> None:
    transport = RouteTransport({("GET", "/v1/user/info"): reply})

    with caplog.at_level(logging.DEBUG), pytest.raises(error) as raised:
        api_with(transport).user(KEY)

    assert KEY not in str(raised.value)
    assert KEY not in caplog.text


def test_a_key_hevy_cannot_take_in_a_header_is_not_in_the_error() -> None:
    key = "secret\nhevy-key"
    transport = RouteTransport({("GET", "/v1/user/info"): (200, fixture("user_info"))})

    with pytest.raises(HevyUnavailableError) as raised:
        api_with(transport).user(key)

    assert raised.value.__cause__ is None
    assert "secret" not in repr(raised.value)
    assert "secret" not in "".join(traceback.format_exception(raised.value))


def test_a_redirect_is_not_followed_so_the_key_stays_with_hevy() -> None:
    transport = RouteTransport({("GET", "/v1/user/info"): (302, fixture("user_info"))})

    with pytest.raises(HevyUnavailableError):
        api_with(transport).user(KEY)

    assert len(transport.requests) == 1


def test_a_rejected_key_carries_its_status_and_logs_hevys_error(
    caplog: pytest.LogCaptureFixture,
) -> None:
    transport = RouteTransport({("GET", "/v1/user/info"): (401, '{"error": "bad key"}')})

    with pytest.raises(HevyKeyRejectedError) as raised:
        api_with(transport).user(KEY)

    assert raised.value.status_code == 401
    assert "Hevy answered 401: bad key" in caplog.text
