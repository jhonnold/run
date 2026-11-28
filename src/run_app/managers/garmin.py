from collections.abc import Callable
from datetime import date
from typing import Protocol

from run_app.errors import ExpiryDateInPastError
from run_app.models import GarminConnection, StoredGarminKey

EXPIRY_WARNING_DAYS = 14


class GarminKeyCheck(Protocol):
    def check(self, api_key: str) -> None:
        """Raise GarminKeyRejectedError or GarminUnavailableError unless Garmin accepts the key."""
        ...


class GarminKeyStore(Protocol):
    def load(self) -> StoredGarminKey | None:
        """Return the stored key, or None when there is none."""
        ...

    def save(self, key: StoredGarminKey) -> None:
        """Store the key in place of any earlier one."""
        ...


class GarminConnectionManager:
    def __init__(
        self,
        checker: GarminKeyCheck,
        store: GarminKeyStore,
        today: Callable[[], date],
    ) -> None:
        self._checker = checker
        self._store = store
        self._today = today

    def status(self) -> GarminConnection:
        stored = self._store.load()
        if stored is None:
            return GarminConnection(connected=False)
        days_left = (stored.expires_on - self._today()).days
        return GarminConnection(
            connected=True,
            expires_on=stored.expires_on,
            days_left=days_left,
            expires_soon=days_left <= EXPIRY_WARNING_DAYS,
        )

    def connect(self, api_key: str, expires_on: date) -> GarminConnection:
        """Test the key against Garmin, and store it only when Garmin accepts it."""
        if expires_on < self._today():
            raise ExpiryDateInPastError
        self._checker.check(api_key)
        self._store.save(StoredGarminKey(api_key=api_key, expires_on=expires_on))
        return self.status()
