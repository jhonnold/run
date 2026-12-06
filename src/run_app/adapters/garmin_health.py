"""Read the health signals from the Garmin Personal API.

The private models below follow responses that the runner recorded with the same client library.
Each recorded day had every value, so the shape of a day with no measurement is NOT verified: a
null or empty block and a missing key all give no value. The lists and their date keys are
required, so a body of another shape fails the read.
"""

import json
import logging
from collections.abc import Callable, Iterable, Iterator
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from pathlib import Path
from urllib.parse import urlencode

import requests
from garmin_personal_api import GarminPersonalApiClient, GarminPersonalApiError, HttpError
from pydantic import BaseModel, Field, TypeAdapter, ValidationError

from run_app.adapters.garmin import bearer_token, domain_error
from run_app.errors import GarminUnavailableError
from run_app.health_signals import HealthFetch, HealthSignal, HealthValue
from run_app.models import GarminResponse

_LOG = logging.getLogger(__name__)

CHUNK_DAYS = 28
"""The most days that one call of a range endpoint asks for. Garmin's limits are unknown."""
GRAMS_PER_KG = 1000

type _Reading = tuple[date, HealthSignal, float | None]


class _HeartRate(BaseModel):
    resting_value: float | None = Field(None, alias="restingValue")


class _BodyBattery(BaseModel):
    """Garmin sends no body battery at wake time, so the app keeps the day's highest level."""

    max_value: float | None = Field(None, alias="maxValue")


class _Stress(BaseModel):
    avg_level: float | None = Field(None, alias="avgLevel")


class _Count(BaseModel):
    value: float | None = None


class _Movement(BaseModel):
    steps: _Count | None = None


class _DailySummary(BaseModel):
    calendar_date: date = Field(alias="calendarDate")
    heart_rate: _HeartRate | None = Field(None, alias="heartRate")
    body_battery: _BodyBattery | None = Field(None, alias="bodyBattery")
    stress: _Stress | None = None
    movement: _Movement | None = None


class _DailySummaries(BaseModel):
    data: list[_DailySummary]


class _HrvSummary(BaseModel):
    calendar_date: date = Field(alias="calendarDate")
    last_night_avg: float | None = Field(None, alias="lastNightAvg")


class _HrvSummaries(BaseModel):
    hrv_summaries: list[_HrvSummary] = Field(alias="hrvSummaries")


class _SleepSummary(BaseModel):
    """The calendar date is the day of waking. The sleep time is deep, light and REM sleep: no
    awake time and no naps. A night with no sleep record comes with every value null, the date
    too, and gives no reading; the key itself must still be there."""

    calendar_date: date | None = Field(alias="calendarDate")
    sleep_time_seconds: float | None = Field(None, alias="sleepTimeSeconds")


class _Vo2Generic(BaseModel):
    """The whole number that Garmin shows, not `vo2MaxPreciseValue`."""

    calendar_date: date = Field(alias="calendarDate")
    vo2_max_value: float | None = Field(None, alias="vo2MaxValue")


class _Vo2Entry(BaseModel):
    """`generic` is the running VO2 max. A null or missing one is read as no value; the recording
    had none, so that case is NOT verified."""

    generic: _Vo2Generic | None = None


class _Weight(BaseModel):
    weight_g: float | None = Field(None, alias="weight")
    bmi: float | None = None


class _WeightSummary(BaseModel):
    summary_date: date = Field(alias="summaryDate")
    latest_weight: _Weight | None = Field(None, alias="latestWeight")


class _WeightSummaries(BaseModel):
    daily_weight_summaries: list[_WeightSummary] = Field(alias="dailyWeightSummaries")


_SLEEP = TypeAdapter(list[_SleepSummary])
_VO2 = TypeAdapter(list[_Vo2Entry])


def _daily_summaries(body: object) -> Iterator[_Reading]:
    for entry in _DailySummaries.model_validate(body).data:
        day, steps = entry.calendar_date, entry.movement and entry.movement.steps
        yield day, HealthSignal.RESTING_HR, entry.heart_rate and entry.heart_rate.resting_value
        yield day, HealthSignal.BODY_BATTERY, entry.body_battery and entry.body_battery.max_value
        yield day, HealthSignal.STRESS, entry.stress and entry.stress.avg_level
        yield day, HealthSignal.STEPS, steps and steps.value


def _hrv_summaries(body: object) -> Iterator[_Reading]:
    for entry in _HrvSummaries.model_validate(body).hrv_summaries:
        yield entry.calendar_date, HealthSignal.HRV, entry.last_night_avg


def _sleep_summaries(body: object) -> Iterator[_Reading]:
    for entry in _SLEEP.validate_python(body):
        if entry.calendar_date is not None:
            yield entry.calendar_date, HealthSignal.SLEEP, entry.sleep_time_seconds


def _vo2_max(body: object) -> Iterator[_Reading]:
    for entry in _VO2.validate_python(body):
        if entry.generic is not None:
            yield entry.generic.calendar_date, HealthSignal.VO2_MAX, entry.generic.vo2_max_value


def _weight(body: object) -> Iterator[_Reading]:
    for entry in _WeightSummaries.model_validate(body).daily_weight_summaries:
        if (latest := entry.latest_weight) is not None:
            kg = latest.weight_g / GRAMS_PER_KG if latest.weight_g is not None else None
            yield entry.summary_date, HealthSignal.WEIGHT, kg
            yield entry.summary_date, HealthSignal.BMI, latest.bmi


def _values(readings: Iterable[_Reading]) -> Iterator[HealthValue]:
    """Drop a null and a value of 0 or less: Garmin sends those for a day with no value."""
    for day, signal, value in readings:
        if value is not None and value > 0:
            yield HealthValue(day, signal, value)


@dataclass(frozen=True)
class _Call:
    path: str
    params: dict[str, str] = field(default_factory=dict[str, str])

    @property
    def endpoint(self) -> str:
        return f"{self.path}?{urlencode(self.params)}" if self.params else self.path


def _dates(start: date, end: date) -> dict[str, str]:
    return {"startDate": start.isoformat(), "endDate": end.isoformat()}


type _Modeled = tuple[Callable[[date, date], _Call], Callable[[object], Iterator[_Reading]]]

_MODELED: tuple[_Modeled, ...] = (
    (lambda s, e: _Call("/usersummary-service/v2/dailysummaries", _dates(s, e)), _daily_summaries),
    (lambda s, e: _Call(f"/hrv-service/hrv/daily/{s}/{e}"), _hrv_summaries),
    (
        lambda s, e: _Call("/sleep-service/sleep/dailySleepSummariesByDate", _dates(s, e)),
        _sleep_summaries,
    ),
    (lambda s, e: _Call(f"/metrics-service/metrics/maxmet/daily/{s}/{e}"), _vo2_max),
    (
        lambda s, e: _Call(f"/weight-service/weight/range/{s}/{e}", {"includeAll": "true"}),
        _weight,
    ),
)
"""The range endpoints that give the health signals, each with its parser."""


_RAW_RANGE: tuple[Callable[[date, date], _Call], ...] = (
    lambda s, e: _Call(f"/usersummary-service/stats/stress/daily/{s}/{e}"),
    lambda s, e: _Call(f"/usersummary-service/stats/steps/daily/{s}/{e}"),
    lambda s, e: _Call(f"/usersummary-service/stats/hydration/daily/{s}/{e}"),
    lambda s, e: _Call(f"/goal-service/goal/user/effective/weightgoal/{s}/{e}"),
    lambda s, e: _Call("/wellness-service/wellness/bodyBattery/reports/daily", _dates(s, e)),
    lambda s, e: _Call(f"/wellnessactivity-service/activity/summary/range/{s}/{e}"),
)
"""The range endpoints that are kept raw only, called once for the last `CHUNK_DAYS` days."""

_RAW_DAY: tuple[Callable[[date, date], _Call], ...] = (
    lambda d, _: _Call("/sleep-service/sleep/dailySleep", {"date": d.isoformat()}),
    lambda d, _: _Call("/wellness-service/wellness/dailyHeartRate", {"date": d.isoformat()}),
    lambda d, _: _Call(f"/hrv-service/hrv/{d}"),
    lambda d, _: _Call(f"/nutrition-service/food/logs/{d}"),
    lambda d, _: _Call(f"/fitnessage-service/fitnessage/v2/{d}"),
    lambda d, _: _Call(f"/wellness-service/wellness/daily/spo2acclimation/{d}"),
    lambda d, _: _Call(f"/periodichealth-service/menstrualcycle/summary/{d}"),
    lambda d, today: _Call(
        f"/periodichealth-service/menstrualcycle/dayview/{d}", {"todayDate": today.isoformat()}
    ),
)
"""The endpoints of one day that are kept raw only, each called with the day and the last day of
the window."""

_PROFILE_SETTINGS = _Call("/userprofile-service/userprofile/settings")


def _raw_calls(start: date, end: date) -> list[_Call]:
    """The calls of the endpoints that are kept raw only: the range ones over the last
    `CHUNK_DAYS` days of the window, the day ones for its last 2 days, and the profile settings."""
    first = max(start, end - timedelta(days=CHUNK_DAYS - 1))
    days = (end, end - timedelta(days=1))
    return [
        *(call_for(first, end) for call_for in _RAW_RANGE),
        *(call_for(day, end) for day in days for call_for in _RAW_DAY),
        _PROFILE_SETTINGS,
    ]


def _chunks(start: date, end: date) -> Iterator[tuple[date, date]]:
    """Windows of at most `CHUNK_DAYS` days from `start` to `end`, inclusive."""
    while start <= end:
        last = min(start + timedelta(days=CHUNK_DAYS - 1), end)
        yield start, last
        start = last + timedelta(days=1)


class GarminHealthSignalSource:
    """Read the daily health signals and keep each raw response."""

    def __init__(
        self,
        token_cache_file: Path,
        now: Callable[[], datetime],
        session: requests.Session | None = None,
    ) -> None:
        self._token_cache_file = token_cache_file
        self._now = now
        self._session = session

    def fetch(self, api_key: str, start: date, end: date) -> HealthFetch:
        """Read the health signals from `start` to `end`, inclusive, and keep the raw response
        of every other health endpoint.

        Any failure of a modeled endpoint, including a body that the models cannot read, raises a
        domain error. An error answer from an endpoint that is kept raw only is logged and
        skipped; no answer at all ends the raw reads.
        """
        try:
            token = bearer_token(api_key, self._token_cache_file, self._session)
            with GarminPersonalApiClient(token, session=self._session) as client:
                return self._read(client, start, end)
        except (GarminPersonalApiError, requests.RequestException) as error:
            raise domain_error(error) from error

    def _read(self, client: GarminPersonalApiClient, start: date, end: date) -> HealthFetch:
        responses: list[GarminResponse] = []
        values: list[HealthValue] = []
        read: dict[HealthSignal, str] = {}
        for call_for, parse in _MODELED:
            for first, last in _chunks(start, end):
                call = call_for(first, last)
                body = client.get(call.path, params=call.params or None)
                responses.append(GarminResponse(call.endpoint, self._now(), json.dumps(body)))
                try:
                    readings = list(parse(body))
                except ValidationError as error:
                    # Where and what, never the values: no input in the errors.
                    _LOG.warning(
                        "Garmin sent health data of another shape: %s %s",
                        call.endpoint,
                        [
                            (e["loc"], e["type"])
                            for e in error.errors(include_input=False, include_url=False)[:5]
                        ],
                    )
                    raise GarminUnavailableError from error
                for _, signal, _ in readings:
                    read.setdefault(signal, call.endpoint)
                values.extend(_values(readings))
        for call in _raw_calls(start, end):
            try:
                body = client.get(call.path, params=call.params or None)
            except HttpError as error:
                # Food logs, hydration, SpO2 and the menstrual cycle may not be open to the key.
                _LOG.warning(
                    "Skipped the Garmin health endpoint %s: HTTP %s",
                    call.endpoint,
                    error.status_code,
                )
                continue
            except (GarminPersonalApiError, requests.RequestException):
                # No answer, maybe after a timeout: do not hold the poller for every other call.
                _LOG.warning("Stopped the raw Garmin health reads at %s", call.endpoint)
                break
            responses.append(GarminResponse(call.endpoint, self._now(), json.dumps(body)))
        unread = tuple((s, e) for s, e in read.items() if s not in {v.signal for v in values})
        return HealthFetch(tuple(responses), tuple(values), unread)
