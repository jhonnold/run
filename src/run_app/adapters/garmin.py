import json
from collections.abc import Callable
from datetime import UTC, date, datetime
from itertools import pairwise
from pathlib import Path
from urllib.parse import urlencode

import requests
from garmin_personal_api import (
    GarminPersonalApiClient,
    GarminPersonalApiError,
    HttpError,
    PersonalApiAuthenticator,
)
from pydantic import BaseModel, Field, TypeAdapter, ValidationError

from run_app.errors import GarminKeyRejectedError, GarminRequestRefusedError, GarminUnavailableError
from run_app.models import (
    Activity,
    ActivityType,
    GarminFetch,
    GarminResponse,
    HeartRateZoneFetch,
    HeartRateZones,
)

SEARCH_PATH = "/activitylist-service/activities/search/activities"
HR_ZONES_PATH = "/biometric-service/heartRateZones/v2"
DEFAULT_SPORT = "DEFAULT"
PAGE_SIZE = 100
MAX_PAGES = 50
NOT_FOUND = 404
KEY_REJECTED = frozenset({401, 403})
TOO_MANY_REQUESTS = 429

# Garmin activity types: "running" and its child types, and "strength_training".
RUN_TYPE_KEYS = frozenset(
    {
        "running",
        "indoor_running",
        "obstacle_run",
        "street_running",
        "track_running",
        "trail_running",
        "treadmill_running",
        "ultra_run",
        "virtual_run",
    },
)
STRENGTH_TYPE_KEYS = frozenset({"strength_training"})


def domain_error(error: Exception) -> Exception:
    """Translate a library or HTTP error into a domain error."""
    if isinstance(error, HttpError):
        if error.status_code in KEY_REJECTED:
            return GarminKeyRejectedError(error.status_code)
        if 400 <= error.status_code < 500 and error.status_code != TOO_MANY_REQUESTS:  # noqa: PLR2004
            return GarminRequestRefusedError(error.status_code)
    return GarminUnavailableError()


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
            except (GarminPersonalApiError, requests.RequestException) as error:
                raise domain_error(error) from error


class _GarminActivityType(BaseModel):
    type_key: str = Field(alias="typeKey")


class _GarminEntry(BaseModel):
    """Only the type of an entry, so that types we do not model are never validated further."""

    activity_type: _GarminActivityType = Field(alias="activityType")


class _GarminActivity(BaseModel):
    """One entry of the activity search response. Other fields are ignored."""

    activity_id: int = Field(alias="activityId")
    activity_name: str | None = Field(default=None, alias="activityName")
    start_time_local: datetime = Field(alias="startTimeLocal")
    start_time_gmt: datetime = Field(alias="startTimeGMT")
    activity_type: _GarminActivityType = Field(alias="activityType")
    distance: float | None = None
    duration: float
    average_hr: float | None = Field(default=None, alias="averageHR")


_SEARCH_PAGE = TypeAdapter(list[dict[str, object]])


def _activity(raw: dict[str, object]) -> Activity | None:
    type_key = _GarminEntry.model_validate(raw).activity_type.type_key
    if type_key in RUN_TYPE_KEYS:
        activity_type = ActivityType.RUN
    elif type_key in STRENGTH_TYPE_KEYS:
        activity_type = ActivityType.STRENGTH
    else:
        return None
    entry = _GarminActivity.model_validate(raw)
    return Activity(
        garmin_id=entry.activity_id,
        type=activity_type,
        name=entry.activity_name or activity_type.value.capitalize(),
        started_at_local=entry.start_time_local,
        started_at_utc=entry.start_time_gmt.replace(tzinfo=UTC),
        duration_s=entry.duration,
        distance_m=entry.distance or None,
        average_hr=round(entry.average_hr) if entry.average_hr is not None else None,
    )


def bearer_token(api_key: str, token_cache_file: Path, session: requests.Session | None) -> str:
    """Exchange the key for a bearer token, or reuse the cached one."""
    with PersonalApiAuthenticator(
        session=session,
        bearer_token_cache_file=token_cache_file,
    ) as authenticator:
        return authenticator.obtain_token(api_key).access_token


class GarminActivitySource:
    """Read run and strength activities from the Garmin activity search."""

    def __init__(
        self,
        token_cache_file: Path,
        now: Callable[[], datetime],
        session: requests.Session | None = None,
    ) -> None:
        self._token_cache_file = token_cache_file
        self._now = now
        self._session = session

    def fetch(self, api_key: str, start: date, end: date) -> GarminFetch:
        """Read every activity from `start` to `end`, inclusive, one page at a time."""
        try:
            token = bearer_token(api_key, self._token_cache_file, self._session)
            with GarminPersonalApiClient(token, session=self._session) as client:
                return self._read_pages(client, start, end)
        except (GarminPersonalApiError, requests.RequestException) as error:
            raise domain_error(error) from error
        except ValidationError as error:
            raise GarminUnavailableError from error

    def _read_pages(self, client: GarminPersonalApiClient, start: date, end: date) -> GarminFetch:
        responses: list[GarminResponse] = []
        activities: list[Activity] = []
        for page in range(MAX_PAGES):
            offset = page * PAGE_SIZE
            body = client.search_activities(
                start=offset,
                limit=PAGE_SIZE,
                start_date=start,
                end_date=end,
            )
            query = {
                "start": offset,
                "limit": PAGE_SIZE,
                "startDate": start.isoformat(),
                "endDate": end.isoformat(),
            }
            responses.append(
                GarminResponse(
                    endpoint=f"{SEARCH_PATH}?{urlencode(query)}",
                    fetched_at=self._now(),
                    body=json.dumps(body),
                ),
            )
            entries = _SEARCH_PAGE.validate_python(body)
            activities.extend(a for a in map(_activity, entries) if a is not None)
            if len(entries) < PAGE_SIZE:
                break
        return GarminFetch(responses=tuple(responses), activities=tuple(activities))


class GarminActivityFileSource:
    """Download the original activity file of one activity, as ZIP bytes."""

    def __init__(self, token_cache_file: Path, session: requests.Session | None = None) -> None:
        self._token_cache_file = token_cache_file
        self._session = session

    def download(self, api_key: str, garmin_id: int) -> bytes | None:
        """Return None when Garmin has no file for the activity."""
        try:
            token = bearer_token(api_key, self._token_cache_file, self._session)
            with GarminPersonalApiClient(token, session=self._session) as client:
                try:
                    return client.download_activity(garmin_id)
                except HttpError as error:
                    if error.status_code != NOT_FOUND:
                        raise
                    return None
                except GarminPersonalApiError:
                    # The library raises its base error when the file is empty.
                    return None
        except (GarminPersonalApiError, requests.RequestException) as error:
            raise domain_error(error) from error


class _GarminHeartRateZones(BaseModel):
    """One sport's entry of the heart rate zones response. Other fields are ignored."""

    sport: str | None = None
    zone1_floor: int = Field(alias="zone1Floor")
    zone2_floor: int = Field(alias="zone2Floor")
    zone3_floor: int = Field(alias="zone3Floor")
    zone4_floor: int = Field(alias="zone4Floor")
    zone5_floor: int = Field(alias="zone5Floor")
    max_heart_rate_used: int | None = Field(default=None, alias="maxHeartRateUsed")


_HR_ZONES = TypeAdapter(list[_GarminHeartRateZones])


def _hr_zones(entry: _GarminHeartRateZones, fetched_at: datetime) -> HeartRateZones | None:
    """The zones of one sport, or None when the floors do not rise from zone 1 to zone 5."""
    floors = (
        entry.zone1_floor,
        entry.zone2_floor,
        entry.zone3_floor,
        entry.zone4_floor,
        entry.zone5_floor,
    )
    if any(low >= high for low, high in pairwise(floors)):
        return None
    return HeartRateZones(
        sport=entry.sport or DEFAULT_SPORT,
        floors_bpm=floors,
        fetched_at=fetched_at,
        max_hr=entry.max_heart_rate_used,
    )


class GarminHeartRateZoneSource:
    """Read the heart rate zones that Garmin holds for each sport."""

    def __init__(
        self,
        token_cache_file: Path,
        now: Callable[[], datetime],
        session: requests.Session | None = None,
    ) -> None:
        self._token_cache_file = token_cache_file
        self._now = now
        self._session = session

    def fetch(self, api_key: str) -> HeartRateZoneFetch:
        """A body of an unknown shape gives no zones, but its raw response is still kept."""
        try:
            token = bearer_token(api_key, self._token_cache_file, self._session)
            with GarminPersonalApiClient(token, session=self._session) as client:
                body = client.get_heart_rate_zones()
        except (GarminPersonalApiError, requests.RequestException) as error:
            raise domain_error(error) from error
        fetched_at = self._now()
        response = GarminResponse(HR_ZONES_PATH, fetched_at, json.dumps(body))
        try:
            entries = _HR_ZONES.validate_python(body)
        except ValidationError:
            return HeartRateZoneFetch(response=response, zones=())
        zones = (_hr_zones(entry, fetched_at) for entry in entries)
        return HeartRateZoneFetch(response=response, zones=tuple(z for z in zones if z is not None))
