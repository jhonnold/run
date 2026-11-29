from datetime import UTC, date, datetime, timedelta

from run_app.errors import GarminKeyRejectedError
from run_app.models import Activity, ActivityType, GarminFetch, GarminResponse, StoredGarminKey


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


class FakeActivitySource:
    """Return the given activities in one raw response, or raise the given error."""

    def __init__(
        self, activities: tuple[Activity, ...] = (), error: Exception | None = None
    ) -> None:
        self.activities = activities
        self.error = error
        self.windows: list[tuple[date, date]] = []

    def fetch(self, api_key: str, start: date, end: date) -> GarminFetch:
        self.windows.append((start, end))
        if self.error is not None:
            raise self.error
        del api_key
        response = GarminResponse("/search", FakeClock.START, "[]")
        return GarminFetch(responses=(response,), activities=self.activities)


class FakeClock:
    START = datetime(2026, 11, 29, 16, 12, tzinfo=UTC)

    def __init__(self) -> None:
        self.moment = self.START

    def now(self) -> datetime:
        return self.moment

    def advance(self, minutes: int) -> None:
        self.moment += timedelta(minutes=minutes)


def a_run(garmin_id: int, day: int, name: str = "Easy run") -> Activity:
    return Activity(
        garmin_id=garmin_id,
        type=ActivityType.RUN,
        name=name,
        started_at_local=datetime(2026, 11, day, 6, 30),  # noqa: DTZ001 - local time, no offset
        started_at_utc=datetime(2026, 11, day, 12, 30, tzinfo=UTC),
        duration_s=2227.0,
        distance_m=6470.0,
        average_hr=138,
    )
