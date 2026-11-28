from run_app.errors import GarminKeyRejectedError
from run_app.models import StoredGarminKey


class FakeGarminKeyChecker:
    """Accept the given keys. Reject any other key, or raise a given error for every key."""

    def __init__(self, valid_keys: set[str], error: Exception | None = None) -> None:
        self._valid_keys = valid_keys
        self._error = error
        self.checked: list[str] = []

    def check(self, api_key: str) -> None:
        self.checked.append(api_key)
        if self._error is not None:
            raise self._error
        if api_key not in self._valid_keys:
            raise GarminKeyRejectedError(401)


class FakeGarminKeyStore:
    def __init__(self, key: StoredGarminKey | None = None) -> None:
        self.key = key

    def load(self) -> StoredGarminKey | None:
        return self.key

    def save(self, key: StoredGarminKey) -> None:
        self.key = key
