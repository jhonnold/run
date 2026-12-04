"""Read the health signals from the Garmin Personal API.

The shapes of these responses are ASSUMED: no response was recorded when this was written. Every
assumed field name is an alias of a private model below. When real responses are recorded, fix
the aliases here and the fixtures in tests/fixtures/garmin/health; nothing else reads them.

A value key is required, but may be null, so that a renamed field fails the read instead of
giving no values.
"""

import json
import logging
from collections.abc import Callable, Iterable, Iterator
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from pathlib import Path
from urllib.parse import urlencode

import requests
from garmin_personal_api import GarminPersonalApiClient, GarminPersonalApiError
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


class _DailySummary(BaseModel):
    calendar_date: date = Field(alias="calendarDate")
    resting_heart_rate: float | None = Field(alias="restingHeartRate")
    body_battery_at_wake: float | None = Field(alias="bodyBatteryAtWakeTime")
    average_stress_level: float | None = Field(alias="averageStressLevel")
    total_steps: float | None = Field(alias="totalSteps")


class _DailySummaries(BaseModel):
    data: list[_DailySummary]


class _HrvSummary(BaseModel):
    calendar_date: date = Field(alias="calendarDate")
    last_night_avg: float | None = Field(alias="lastNightAvg")


class _HrvSummaries(BaseModel):
    hrv_summaries: list[_HrvSummary] = Field(alias="hrvSummaries")


class _SleepSummary(BaseModel):
    """The calendar date is the day of waking."""

    calendar_date: date = Field(alias="calendarDate")
    sleep_time_seconds: float | None = Field(alias="sleepTimeSeconds")


class _Vo2Generic(BaseModel):
    calendar_date: date = Field(alias="calendarDate")
    vo2_max_value: float | None = Field(alias="vo2MaxValue")


class _Vo2Entry(BaseModel):
    """Null on a day with no running VO2 max."""

    generic: _Vo2Generic | None


class _Weight(BaseModel):
    weight_g: float | None = Field(alias="weight")
    bmi: float | None


class _WeightSummary(BaseModel):
    summary_date: date = Field(alias="summaryDate")
    latest_weight: _Weight = Field(alias="latestWeight")


class _WeightSummaries(BaseModel):
    daily_weight_summaries: list[_WeightSummary] = Field(alias="dailyWeightSummaries")


_SLEEP = TypeAdapter(list[_SleepSummary])
_VO2 = TypeAdapter(list[_Vo2Entry])


def _daily_summaries(body: object) -> Iterator[_Reading]:
    for entry in _DailySummaries.model_validate(body).data:
        day = entry.calendar_date
        yield day, HealthSignal.RESTING_HR, entry.resting_heart_rate
        yield day, HealthSignal.BODY_BATTERY, entry.body_battery_at_wake
        yield day, HealthSignal.STRESS, entry.average_stress_level
        yield day, HealthSignal.STEPS, entry.total_steps


def _hrv_summaries(body: object) -> Iterator[_Reading]:
    for entry in _HrvSummaries.model_validate(body).hrv_summaries:
        yield entry.calendar_date, HealthSignal.HRV, entry.last_night_avg


def _sleep_summaries(body: object) -> Iterator[_Reading]:
    for entry in _SLEEP.validate_python(body):
        yield entry.calendar_date, HealthSignal.SLEEP, entry.sleep_time_seconds


def _vo2_max(body: object) -> Iterator[_Reading]:
    for entry in _VO2.validate_python(body):
        if entry.generic is not None:
            yield entry.generic.calendar_date, HealthSignal.VO2_MAX, entry.generic.vo2_max_value


def _weight(body: object) -> Iterator[_Reading]:
    for entry in _WeightSummaries.model_validate(body).daily_weight_summaries:
        grams = entry.latest_weight.weight_g
        kg = grams / GRAMS_PER_KG if grams is not None else None
        yield entry.summary_date, HealthSignal.WEIGHT, kg
        yield entry.summary_date, HealthSignal.BMI, entry.latest_weight.bmi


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
        """Read the health signals from `start` to `end`, inclusive.

        Any failure, including a body that the models cannot read, raises a domain error.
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
        for call_for, parse in _MODELED:
            for first, last in _chunks(start, end):
                call = call_for(first, last)
                body = client.get(call.path, params=call.params or None)
                responses.append(GarminResponse(call.endpoint, self._now(), json.dumps(body)))
                try:
                    values.extend(_values(parse(body)))
                except ValidationError as error:
                    _LOG.warning("Garmin sent health data of another shape: %s", call.endpoint)
                    raise GarminUnavailableError from error
        return HealthFetch(responses=tuple(responses), values=tuple(values))
