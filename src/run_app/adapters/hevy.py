"""The Hevy API client. Every Hevy request and response shape is in this file.

The shapes come from Hevy's OpenAPI document (https://developers.hevy.com/openapi.json), read on
2026-12-04. No response has been recorded yet. ASSUMED, until checked with a real key:
- a wrong key gets a 4xx other than 429 (the document lists no 401).
"""

import logging

import requests
from pydantic import BaseModel, ValidationError

from run_app.errors import (
    HevyKeyRejectedError,
    HevyNotFoundError,
    HevyNotProError,
    HevyRateLimitedError,
    HevyRequestRejectedError,
    HevyUnavailableError,
)
from run_app.hevy import HevyUser

logger = logging.getLogger(__name__)

BASE_URL = "https://api.hevyapp.com"
TIMEOUT_S = 30
_REDIRECT = 300
_BAD_REQUEST = 400
_TOO_MANY = 429
_NOT_FOUND = 404
_FORBIDDEN = 403
_UNAUTHORIZED = 401
_SERVER_ERROR = 500


class _User(BaseModel):
    id: int | str
    is_pro: bool


class _UserInfo(BaseModel):
    data: _User


class _Error(BaseModel):
    error: str


def _error_text(response: requests.Response) -> str:
    try:
        return _Error.model_validate_json(response.content).error[:200]
    except ValidationError:
        return ""


def _domain_error(response: requests.Response) -> Exception:
    """Translate a failed response into a domain error. It never holds the key or the body."""
    status = response.status_code
    if status == _TOO_MANY:
        return HevyRateLimitedError()
    if not _BAD_REQUEST <= status < _SERVER_ERROR:
        return HevyUnavailableError()  # a redirect or a server error
    error = _error_text(response)
    logger.warning("Hevy answered %s: %s", status, error)
    if status == _NOT_FOUND:
        return HevyNotFoundError()
    if status in {_UNAUTHORIZED, _FORBIDDEN}:
        return HevyKeyRejectedError(status)
    return HevyRequestRejectedError(status)


def _parse[T: BaseModel](model: type[T], response: requests.Response) -> T:
    """Read the body, or fail closed: a body of another shape means Hevy is not usable now."""
    try:
        return model.model_validate_json(response.content)
    except ValidationError as error:
        raise HevyUnavailableError from error


class HevyApi:
    """Call Hevy with the runner's API key, which goes only in the `api-key` header."""

    def __init__(self, session: requests.Session | None = None) -> None:
        self._session = session or requests.Session()

    def _send(self, method: str, path: str, api_key: str) -> requests.Response:
        try:
            response = self._session.request(
                method,
                f"{BASE_URL}{path}",
                headers={"api-key": api_key, "content-type": "application/json"},
                timeout=TIMEOUT_S,
                allow_redirects=False,
            )
        except (requests.exceptions.InvalidHeader, UnicodeError):
            raise HevyUnavailableError from None  # their message holds the key
        except requests.RequestException as error:
            raise HevyUnavailableError from error
        if response.status_code >= _REDIRECT:
            raise _domain_error(response)
        return response

    def user(self, api_key: str) -> HevyUser:
        """The user of the key. A key of an account with no Hevy Pro raises HevyNotProError."""
        try:
            info = _parse(_UserInfo, self._send("GET", "/v1/user/info", api_key))
        except HevyNotFoundError as error:
            raise HevyKeyRejectedError(_NOT_FOUND) from error
        except HevyRequestRejectedError as error:
            raise HevyKeyRejectedError(error.status_code) from error
        if not info.data.is_pro:
            raise HevyNotProError
        return HevyUser(str(info.data.id), is_pro=True)
