from pathlib import Path

import requests
from garmin_personal_api import GarminPersonalApiError, HttpError, PersonalApiAuthenticator

from run_app.errors import GarminKeyRejectedError, GarminUnavailableError


class GarminKeyChecker:
    """Test a Personal API key by exchanging it for a new bearer token."""

    def __init__(self, token_cache_file: Path, session: requests.Session | None = None) -> None:
        self._token_cache_file = token_cache_file
        self._session = session

    def check(self, api_key: str) -> None:
        with PersonalApiAuthenticator(
            session=self._session,
            bearer_token_cache_file=self._token_cache_file,
        ) as authenticator:
            try:
                authenticator.obtain_token(api_key, force_refresh=True)
            except HttpError as error:
                rejected = 400 <= error.status_code < 500 and error.status_code != 429  # noqa: PLR2004
                if rejected:
                    raise GarminKeyRejectedError(error.status_code) from error
                raise GarminUnavailableError from error
            except (GarminPersonalApiError, requests.RequestException) as error:
                raise GarminUnavailableError from error
