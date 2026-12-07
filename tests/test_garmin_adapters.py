import base64
import io
import json
from collections.abc import Mapping, Sequence
from dataclasses import replace
from datetime import UTC, date, datetime
from pathlib import Path
from urllib.parse import urlsplit

import pytest
import requests
from requests.adapters import BaseAdapter
from sqlalchemy import Engine, text

from run_app.adapters.db import (
    SqlActivityFileStore,
    SqlActivityRouteStore,
    SqlActivityStore,
    SqlGarminKeyStore,
    SqlHeartRateZoneStore,
    SqlSyncLog,
)
from run_app.adapters.garmin import (
    PAGE_SIZE,
    GarminActivityFileSource,
    GarminActivitySource,
    GarminHeartRateZoneSource,
    GarminKeyChecker,
)
from run_app.adapters.garmin_health import GarminHealthSignalSource
from run_app.adapters.health_signals_db import SqlHealthSignalStore
from run_app.errors import GarminKeyRejectedError, GarminRequestRefusedError, GarminUnavailableError
from run_app.health_signals import HealthSignal, HealthSyncAttempt, HealthSyncHistory, HealthValue
from run_app.models import (
    Activity,
    ActivityFile,
    ActivityRoute,
    ActivityType,
    GarminResponse,
    HeartRateZones,
    LatLon,
    StoredGarminKey,
    SyncAttempt,
    SyncHistory,
)
from tests.fakes import a_run

KEY_EXCHANGE_URL = (
    "https://personal.connectapi.garmin.com"
    "/personalapitoken-service/personal-api/personal-api-key/token"
)


def jwt_with_exp(exp: int) -> str:
    payload = base64.urlsafe_b64encode(json.dumps({"exp": exp}).encode()).decode().rstrip("=")
    return f"header.{payload}.signature"


type Reply = tuple[int, str | bytes] | Exception


class ReplayTransport(BaseAdapter):
    """Answer the first request with one recorded response, or raise one error.

    Answer the requests after it with the replies in `then`, in order.
    """

    def __init__(
        self,
        status: int = 200,
        body: str | bytes = "",
        error: Exception | None = None,
        then: Sequence[Reply] = (),
    ) -> None:
        super().__init__()
        self._replies: list[Reply] = [error or (status, body), *then]
        self.requests: list[requests.PreparedRequest] = []

    def send(
        self,
        request: requests.PreparedRequest,
        *_args: object,
        **_kwargs: object,
    ) -> requests.Response:
        reply = self._replies[min(len(self.requests), len(self._replies) - 1)]
        self.requests.append(request)
        if isinstance(reply, Exception):
            raise reply
        response = requests.Response()
        response.status_code, body = reply
        response.raw = io.BytesIO(body.encode() if isinstance(body, str) else body)
        response.url = str(request.url)
        response.request = request
        return response

    def close(self) -> None:
        pass


def checker_with(transport: ReplayTransport, tmp_path: Path) -> GarminKeyChecker:
    session = requests.Session()
    session.mount("https://", transport)
    return GarminKeyChecker(tmp_path / "token.json", session=session)


def source_with(transport: ReplayTransport, tmp_path: Path) -> GarminActivitySource:
    session = requests.Session()
    session.mount("https://", transport)
    return GarminActivitySource(tmp_path / "token.json", lambda: FETCHED_AT, session=session)


def files_with(transport: ReplayTransport, tmp_path: Path) -> GarminActivityFileSource:
    session = requests.Session()
    session.mount("https://", transport)
    return GarminActivityFileSource(tmp_path / "token.json", session=session)


def hr_zones_with(transport: ReplayTransport, tmp_path: Path) -> GarminHeartRateZoneSource:
    session = requests.Session()
    session.mount("https://", transport)
    return GarminHeartRateZoneSource(tmp_path / "token.json", lambda: FETCHED_AT, session=session)


FETCHED_AT = datetime(2026, 11, 29, 16, 12, tzinfo=UTC)
TOKEN = (200, jwt_with_exp(4_000_000_000))


def search_entry(activity_id: int, type_key: str = "running") -> dict[str, object]:
    return {
        "activityId": activity_id,
        "activityName": "Easy run",
        "startTimeLocal": "2026-11-25 06:30:00",
        "startTimeGMT": "2026-11-25 12:30:00",
        "activityType": {"typeKey": type_key},
        "distance": 6470.0,
        "duration": 2227.0,
        "averageHR": 138.0,
    }


def test_the_source_reads_pages_until_a_short_one(tmp_path: Path) -> None:
    full = [search_entry(n) for n in range(PAGE_SIZE)]
    # A long name comes through whole: the app cuts no name.
    long_name = "Saturday long run along the river trail with the club, then the hills " * 2
    full[0]["activityName"] = long_name
    short = [
        search_entry(PAGE_SIZE, "strength_training"),
        {"activityId": PAGE_SIZE + 1, "activityType": {"typeKey": "walking"}},
    ]
    transport = ReplayTransport(*TOKEN, then=[(200, json.dumps(full)), (200, json.dumps(short))])

    fetched = source_with(transport, tmp_path).fetch("key", date(2026, 9, 6), date(2026, 11, 29))

    assert len(transport.requests) == 3
    assert [r.endpoint for r in fetched.responses] == [
        f"/activitylist-service/activities/search/activities?start={start}&limit=100"
        "&startDate=2026-09-06&endDate=2026-11-29"
        for start in (0, 100)
    ]
    assert fetched.responses[1] == GarminResponse(
        fetched.responses[1].endpoint, FETCHED_AT, json.dumps(short)
    )
    assert len(fetched.activities) == PAGE_SIZE + 1
    assert fetched.activities[-1].type == ActivityType.STRENGTH
    assert fetched.activities[0].name == long_name


@pytest.mark.parametrize(
    ("reply", "expected"),
    [
        ((401, "Unauthorized"), GarminKeyRejectedError),
        ((500, "Server error"), GarminUnavailableError),
        ((200, '{"not": "a list"}'), GarminUnavailableError),
        (requests.ConnectionError("no route"), GarminUnavailableError),
    ],
    ids=["rejected", "server error", "unexpected body", "connection error"],
)
def test_a_failed_search_raises_a_domain_error(
    tmp_path: Path,
    reply: Reply,
    expected: type[Exception],
) -> None:
    transport = ReplayTransport(*TOKEN, then=[reply])

    with pytest.raises(expected):
        source_with(transport, tmp_path).fetch("key", date(2026, 11, 22), date(2026, 11, 29))


def test_the_file_source_downloads_the_zip(tmp_path: Path) -> None:
    transport = ReplayTransport(*TOKEN, then=[(200, b"PK\x03\x04 zip")])

    content = files_with(transport, tmp_path).download("key", 24951635703)

    assert content == b"PK\x03\x04 zip"
    assert transport.requests[1].url == (
        "https://personal.connectapi.garmin.com/download-service/files/activity/24951635703"
    )


@pytest.mark.parametrize(
    "reply",
    [(404, '{"message":"Activity not found"}'), (200, b"")],
    ids=["not found", "empty"],
)
def test_the_file_source_returns_none_when_garmin_has_no_file(
    tmp_path: Path,
    reply: Reply,
) -> None:
    transport = ReplayTransport(*TOKEN, then=[reply])

    assert files_with(transport, tmp_path).download("key", 1) is None


@pytest.mark.parametrize(
    ("reply", "expected"),
    [
        ((401, "Unauthorized"), GarminKeyRejectedError),
        ((500, "Server error"), GarminUnavailableError),
        ((429, "Too many requests"), GarminUnavailableError),
        ((400, "Bad request"), GarminRequestRefusedError),
        (requests.ConnectionError("no route"), GarminUnavailableError),
    ],
    ids=["rejected", "server error", "rate limited", "refused", "connection error"],
)
def test_a_failed_download_raises_a_domain_error(
    tmp_path: Path,
    reply: Reply,
    expected: type[Exception],
) -> None:
    transport = ReplayTransport(*TOKEN, then=[reply])

    with pytest.raises(expected):
        files_with(transport, tmp_path).download("key", 1)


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


def test_the_store_saves_loads_and_replaces_the_key(migrated_engine: Engine) -> None:
    store = SqlGarminKeyStore(migrated_engine)

    assert store.load() is None

    store.save(StoredGarminKey(api_key="first", expires_on=date(2027, 10, 3)))
    store.save(StoredGarminKey(api_key="second", expires_on=date(2027, 11, 1)))

    assert store.load() == StoredGarminKey(api_key="second", expires_on=date(2027, 11, 1))


def test_a_second_upsert_updates_and_adds_no_duplicate(migrated_engine: Engine) -> None:
    store = SqlActivityStore(migrated_engine)
    lift = Activity(
        garmin_id=3,
        type=ActivityType.STRENGTH,
        name="Lift A",
        started_at_local=datetime(2026, 11, 24, 18, 0),  # noqa: DTZ001
        started_at_utc=datetime(2026, 11, 25, 0, 0, tzinfo=UTC),
        duration_s=2472.0,
    )

    store.upsert([a_run(1, 24), lift])
    store.upsert([a_run(1, 24, name="Easy run, renamed"), a_run(2, 25), a_run(2, 25)])

    assert store.list() == [a_run(2, 25), lift, a_run(1, 24, name="Easy run, renamed")]


def test_the_list_starts_on_the_since_date(migrated_engine: Engine) -> None:
    store = SqlActivityStore(migrated_engine)
    store.upsert([a_run(1, 23), a_run(2, 24), a_run(3, 25)])

    assert [a.garmin_id for a in store.list(since=date(2026, 11, 24))] == [3, 2]
    assert store.get(2) == a_run(2, 24)
    assert store.get(4) is None


def test_the_file_store_keeps_a_file_and_the_lack_of_one(migrated_engine: Engine) -> None:
    store = SqlActivityFileStore(migrated_engine)
    fetched_at = datetime(2026, 11, 29, 16, 12, tzinfo=UTC)
    file = ActivityFile(garmin_id=1, fetched_at=fetched_at, content=b"PK\x03\x04 zip")
    no_file = ActivityFile(garmin_id=2, fetched_at=fetched_at)

    store.add(file)
    store.add(no_file)

    assert store.get(1) == file
    assert store.get(2) == no_file
    assert store.get(3) is None


def test_the_route_store_keeps_a_thumbnail_and_the_lack_of_one(migrated_engine: Engine) -> None:
    store = SqlActivityRouteStore(migrated_engine)
    computed_at = datetime(2026, 11, 29, 16, 12, tzinfo=UTC)
    route = ActivityRoute(1, computed_at, (LatLon(40.0, -74.0), LatLon(40.001, -74.0)))

    store.upsert(ActivityRoute(1, computed_at, None))
    store.upsert(route)
    store.upsert(ActivityRoute(2, computed_at, None))

    assert store.get(1) == route
    assert store.get(2) == ActivityRoute(2, computed_at, None)
    assert store.get(3) is None
    assert store.get_many([1, 2, 3]) == {1: route.thumbnail}


def test_the_missing_routes_are_runs_with_none_stored_newest_first(
    migrated_engine: Engine,
) -> None:
    lift = replace(a_run(9, 28), type=ActivityType.STRENGTH)
    SqlActivityStore(migrated_engine).upsert([a_run(1, 23), a_run(2, 24), a_run(3, 25), lift])
    store = SqlActivityRouteStore(migrated_engine)
    store.upsert(ActivityRoute(2, datetime(2026, 11, 29, tzinfo=UTC), None))

    assert store.missing_runs(5) == [3, 1]
    assert store.missing_runs(1) == [3]


def test_the_heart_rate_zone_store_keeps_the_latest_zones_of_each_sport(
    migrated_engine: Engine,
) -> None:
    store = SqlHeartRateZoneStore(migrated_engine)
    old = HeartRateZones("RUNNING", (110, 128, 146, 158, 170), FETCHED_AT)
    new = HeartRateZones("RUNNING", (112, 130, 147, 159, 171), FETCHED_AT, max_hr=189)
    default = HeartRateZones("DEFAULT", (110, 128, 146, 158, 170), FETCHED_AT, max_hr=189)

    store.upsert([old])
    store.upsert([new, default])

    assert store.get("RUNNING") == new
    assert store.get("DEFAULT") == default
    assert store.get("CYCLING") is None


def test_the_sync_log_keeps_each_raw_response(migrated_engine: Engine) -> None:
    log = SqlSyncLog(migrated_engine)
    fetched_at = datetime(2026, 11, 29, 16, 12, tzinfo=UTC)

    log.add_responses([GarminResponse("/activities?start=0", fetched_at, "[]")])
    log.add_responses([GarminResponse("/activities?start=0", fetched_at, "[{}]")])

    with migrated_engine.connect() as connection:
        rows = connection.execute(
            text("SELECT endpoint, fetched_at, body FROM garmin_response ORDER BY id"),
        ).all()
    assert [tuple(row) for row in rows] == [
        ("/activities?start=0", "2026-11-29 16:12:00.000000", "[]"),
        ("/activities?start=0", "2026-11-29 16:12:00.000000", "[{}]"),
    ]


def test_the_sync_history_has_the_last_attempt_and_the_last_success(
    migrated_engine: Engine,
) -> None:
    log = SqlSyncLog(migrated_engine)
    assert log.history() == SyncHistory()

    ok = SyncAttempt(
        started_at=datetime(2026, 11, 29, 16, 0, tzinfo=UTC),
        finished_at=datetime(2026, 11, 29, 16, 1, tzinfo=UTC),
    )
    failed = SyncAttempt(
        started_at=datetime(2026, 11, 29, 16, 30, tzinfo=UTC),
        finished_at=datetime(2026, 11, 29, 16, 30, tzinfo=UTC),
        error="Garmin is not reachable.",
    )
    log.record(ok)
    log.record(failed)

    assert log.history() == SyncHistory(last_attempt=failed, last_success=ok)


def test_a_recorded_search_keeps_runs_and_strength_only(tmp_path: Path) -> None:
    recorded = (Path(__file__).parent / "fixtures" / "garmin" / "activity_search.json").read_text()
    transport = ReplayTransport(*TOKEN, then=[(200, recorded)])

    fetched = source_with(transport, tmp_path).fetch("key", date(2026, 9, 6), date(2026, 11, 30))

    assert json.loads(fetched.responses[0].body) == json.loads(recorded)
    assert [(a.garmin_id, a.type, a.name) for a in fetched.activities] == [
        (20_000_000_001, ActivityType.RUN, "Easy run"),
        (20_000_000_002, ActivityType.RUN, "Long run"),
        (20_000_000_003, ActivityType.STRENGTH, "Strength"),
    ]
    easy, _, strength = fetched.activities
    assert easy.started_at_local == datetime(2026, 11, 27, 8, 3, 56)  # noqa: DTZ001
    assert easy.started_at_utc == datetime(2026, 11, 27, 13, 3, 56, tzinfo=UTC)
    assert (easy.distance_m, easy.duration_s, easy.average_hr) == pytest.approx(
        (8206.46, 2614.31, 161),
        abs=0.01,
    )
    assert strength.distance_m is None


def test_the_heart_rate_zones_keep_each_sport_with_rising_floors(tmp_path: Path) -> None:
    # The shape of this response is assumed until a real one is recorded.
    recorded = (Path(__file__).parent / "fixtures" / "garmin" / "heart_rate_zones.json").read_text()
    transport = ReplayTransport(*TOKEN, then=[(200, recorded)])

    fetched = hr_zones_with(transport, tmp_path).fetch("key")

    assert transport.requests[1].url == (
        "https://personal.connectapi.garmin.com/biometric-service/heartRateZones/v2"
    )
    assert fetched.response.endpoint == "/biometric-service/heartRateZones/v2"
    assert json.loads(fetched.response.body) == json.loads(recorded)
    assert fetched.zones == (
        HeartRateZones("DEFAULT", (110, 128, 146, 158, 170), FETCHED_AT, max_hr=189),
        HeartRateZones("RUNNING", (112, 130, 147, 159, 171), FETCHED_AT, max_hr=189),
    )


@pytest.mark.parametrize(
    ("reply", "expected"),
    [
        ((401, "Unauthorized"), GarminKeyRejectedError),
        ((500, "Server error"), GarminUnavailableError),
        (requests.ConnectionError("no route"), GarminUnavailableError),
    ],
    ids=["rejected", "server error", "connection error"],
)
def test_a_failed_heart_rate_zone_fetch_raises_a_domain_error(
    tmp_path: Path,
    reply: Reply,
    expected: type[Exception],
) -> None:
    transport = ReplayTransport(*TOKEN, then=[reply])

    with pytest.raises(expected):
        hr_zones_with(transport, tmp_path).fetch("key")


def test_a_heart_rate_zone_body_of_another_shape_is_kept_with_no_zones(tmp_path: Path) -> None:
    transport = ReplayTransport(*TOKEN, then=[(200, '{"not": "a list"}')])

    fetched = hr_zones_with(transport, tmp_path).fetch("key")

    assert fetched.zones == ()
    assert json.loads(fetched.response.body) == {"not": "a list"}


def test_a_second_health_upsert_updates_and_adds_no_duplicate(migrated_engine: Engine) -> None:
    store = SqlHealthSignalStore(migrated_engine)
    day = date(2026, 12, 3)

    store.upsert([HealthValue(day, HealthSignal.HRV, 50.0)], FETCHED_AT)
    store.upsert(
        [
            HealthValue(day, HealthSignal.HRV, 52.0),
            HealthValue(day, HealthSignal.STEPS, 6210.0),
            HealthValue(day, HealthSignal.STEPS, 6300.0),
        ],
        FETCHED_AT,
    )

    assert store.values(day, day) == [
        HealthValue(day, HealthSignal.HRV, 52.0),
        HealthValue(day, HealthSignal.STEPS, 6300.0),
    ]


def test_the_health_values_keep_the_window_edges_and_an_empty_upsert_deletes_nothing(
    migrated_engine: Engine,
) -> None:
    store = SqlHealthSignalStore(migrated_engine)
    weights = [HealthValue(date(2026, 12, d), HealthSignal.WEIGHT, 78.0 + d) for d in range(1, 6)]
    store.upsert(weights, FETCHED_AT)

    store.upsert([], FETCHED_AT)

    assert store.values(date(2026, 12, 2), date(2026, 12, 4)) == weights[1:4]


def test_the_health_history_has_the_last_attempt_and_the_last_success(
    migrated_engine: Engine,
) -> None:
    store = SqlHealthSignalStore(migrated_engine)
    assert store.history() == HealthSyncHistory()

    ok = HealthSyncAttempt(FETCHED_AT, datetime(2026, 11, 29, 16, 13, tzinfo=UTC))
    failed = HealthSyncAttempt(FETCHED_AT, FETCHED_AT, error="Garmin rejected the key (401).")
    store.record(ok)
    store.record(failed)

    assert store.history() == HealthSyncHistory(last_attempt=failed, last_success=ok)


HEALTH_FIXTURES = Path(__file__).parent / "fixtures" / "garmin" / "health"
API_URL = "https://personal.connectapi.garmin.com"
HEALTH_PATHS = {
    "/usersummary-service/v2/dailysummaries": "daily_summaries.json",
    "/hrv-service/hrv/daily/": "hrv_summaries.json",
    "/sleep-service/sleep/dailySleepSummariesByDate": "sleep_summaries.json",
    "/metrics-service/metrics/maxmet/daily/": "vo2_max.json",
    "/weight-service/weight/range/": "weight.json",
}
"""The modeled health paths, by prefix, and the fixture that answers each."""
HEALTH_PATHS_BY_NAME = {name.removesuffix(".json"): prefix for prefix, name in HEALTH_PATHS.items()}


class PathTransport(BaseAdapter):
    """Answer the key exchange with a token, and each other request by the longest prefix of its
    path.

    A path with no reply fails the test.
    """

    def __init__(self, replies: Mapping[str, Reply]) -> None:
        super().__init__()
        self._replies = replies
        self.requests: list[requests.PreparedRequest] = []

    def send(
        self,
        request: requests.PreparedRequest,
        *_args: object,
        **_kwargs: object,
    ) -> requests.Response:
        self.requests.append(request)
        path = urlsplit(str(request.url)).path
        if KEY_EXCHANGE_URL.endswith(path):
            return ReplayTransport(*TOKEN).send(request)
        prefixes = [prefix for prefix in self._replies if path.startswith(prefix)]
        assert prefixes, f"no reply for {path}"
        reply = self._replies[max(prefixes, key=len)]
        if isinstance(reply, Exception):
            return ReplayTransport(error=reply).send(request)
        return ReplayTransport(*reply).send(request)

    def close(self) -> None:
        pass

    def calls(self) -> list[str]:
        """The path and query of each request after the key exchange."""
        return [str(r.url).removeprefix(API_URL) for r in self.requests[1:]]


def health_with(transport: PathTransport, tmp_path: Path) -> GarminHealthSignalSource:
    session = requests.Session()
    session.mount("https://", transport)
    return GarminHealthSignalSource(tmp_path / "token.json", lambda: FETCHED_AT, session=session)


def recorded_health(**changes: Reply) -> dict[str, Reply]:
    replies: dict[str, Reply] = {
        prefix: (200, (HEALTH_FIXTURES / name).read_text()) for prefix, name in HEALTH_PATHS.items()
    }
    replies["/"] = (200, "{}")  # Each endpoint that is kept raw only.
    return replies | {HEALTH_PATHS_BY_NAME[name]: reply for name, reply in changes.items()}


def test_the_health_source_reads_each_signal_and_keeps_each_response(tmp_path: Path) -> None:
    transport = PathTransport(recorded_health())

    fetched = health_with(transport, tmp_path).fetch("key", date(2026, 12, 1), date(2026, 12, 3))

    def on(day: int, signal: HealthSignal, value: float) -> HealthValue:
        return HealthValue(date(2026, 12, day), signal, value)

    assert set(fetched.values) == {
        on(1, HealthSignal.RESTING_HR, 44),
        on(1, HealthSignal.BODY_BATTERY, 86),  # The day's highest, not its latest or lowest.
        on(1, HealthSignal.STRESS, 22),
        on(1, HealthSignal.STEPS, 6210),
        on(3, HealthSignal.RESTING_HR, 43),
        on(3, HealthSignal.BODY_BATTERY, 91),
        on(3, HealthSignal.STRESS, 25),
        on(3, HealthSignal.STEPS, 11050),
        on(1, HealthSignal.HRV, 51),
        on(3, HealthSignal.HRV, 55),
        on(1, HealthSignal.SLEEP, 25920),  # Deep, light and REM sleep, without the nap.
        on(3, HealthSignal.SLEEP, 27000),
        on(1, HealthSignal.VO2_MAX, 52),  # Not the precise value.
        on(1, HealthSignal.WEIGHT, 78.2),  # From grams.
        on(1, HealthSignal.BMI, 24.1),
        on(3, HealthSignal.WEIGHT, 78.0),
    }
    assert [r.endpoint for r in fetched.responses] == transport.calls()
    assert (
        transport.calls()[4] == "/weight-service/weight/range/2026-12-01/2026-12-03?includeAll=true"
    )
    assert [json.loads(r.body) for r in fetched.responses[:5]] == [
        json.loads((HEALTH_FIXTURES / name).read_text()) for name in HEALTH_PATHS.values()
    ]
    assert {r.fetched_at for r in fetched.responses} == {FETCHED_AT}
    assert fetched.unread == ()


@pytest.mark.parametrize(
    ("bodies", "unread"),
    [
        (
            {
                "daily_summaries": '{"data": [{"calendarDate": "2026-12-01", "heartRate": null, '
                '"bodyBattery": {}, "movement": {"pushes": {}, "steps": null}}, '
                '{"calendarDate": "2026-12-02", "stress": {"avgLevel": -1}, '
                '"movement": {"steps": {"value": 0}}}]}',
                "hrv_summaries": '{"hrvSummaries": [{"calendarDate": "2026-12-01"}]}',
                # The second night has no sleep record: Garmin sends every value null.
                "sleep_summaries": '[{"calendarDate": "2026-12-01", "sleepTimeSeconds": null}, '
                '{"calendarDate": null, "sleepTimeSeconds": null}]',
                "vo2_max": '[{"cycling": null}]',
                "weight": '{"dailyWeightSummaries": [{"summaryDate": "2026-12-01", '
                '"latestWeight": null}, {"summaryDate": "2026-12-02"}]}',
            },
            {
                HealthSignal.RESTING_HR: "daily_summaries",
                HealthSignal.BODY_BATTERY: "daily_summaries",
                HealthSignal.STRESS: "daily_summaries",
                HealthSignal.STEPS: "daily_summaries",
                HealthSignal.HRV: "hrv_summaries",
                HealthSignal.SLEEP: "sleep_summaries",
            },
        ),
        (
            {
                "daily_summaries": '{"data": []}',
                "hrv_summaries": '{"hrvSummaries": []}',
                "sleep_summaries": "[]",
                "vo2_max": "[]",
                "weight": '{"dailyWeightSummaries": []}',
            },
            {},
        ),
    ],
    ids=["no measurement", "no days"],
)
def test_a_day_with_no_measurement_gives_no_value(
    tmp_path: Path,
    bodies: dict[str, str],
    unread: dict[HealthSignal, str],
) -> None:
    replies = {name: (200, body) for name, body in bodies.items()}
    transport = PathTransport(recorded_health(**replies))

    fetched = health_with(transport, tmp_path).fetch("key", date(2026, 12, 1), date(2026, 12, 3))

    assert fetched.values == ()
    assert [json.loads(r.body) for r in fetched.responses[:5]] == [
        json.loads(body) for body in bodies.values()
    ]
    assert {signal for signal, _ in fetched.unread} == unread.keys()
    assert all(e.startswith(HEALTH_PATHS_BY_NAME[unread[s]]) for s, e in fetched.unread)


def test_the_health_source_asks_for_at_most_28_days_at_a_time(tmp_path: Path) -> None:
    transport = PathTransport(recorded_health())

    health_with(transport, tmp_path).fetch("key", date(2026, 10, 5), date(2026, 12, 3))

    windows = ["2026-10-05/2026-11-01", "2026-11-02/2026-11-29", "2026-11-30/2026-12-03"]
    assert [c for c in transport.calls() if c.startswith("/hrv-service/hrv/daily")] == [
        f"/hrv-service/hrv/daily/{window}" for window in windows
    ]
    assert [c for c in transport.calls() if c.startswith("/usersummary-service/v2")] == [
        "/usersummary-service/v2/dailysummaries?startDate={}&endDate={}".format(*w.split("/"))
        for w in windows
    ]
    assert len(transport.calls()) == 5 * 3 + len(RAW_ENDPOINTS)


REQUIRED_KEYS = [
    ("daily_summaries", "data"),
    ("daily_summaries", "calendarDate"),
    ("hrv_summaries", "hrvSummaries"),
    ("hrv_summaries", "calendarDate"),
    ("sleep_summaries", "calendarDate"),
    ("vo2_max", "calendarDate"),
    ("weight", "dailyWeightSummaries"),
    ("weight", "summaryDate"),
]
"""The list key and the date key of each fixture. A value key may be missing on a day with no
measurement, but a renamed list or date key must fail the read, not give no values."""


def renamed(name: str, key: str) -> Reply:
    body = (HEALTH_FIXTURES / f"{name}.json").read_text()
    return (200, body.replace(f'"{key}"', f'"{key}Renamed"'))


@pytest.mark.parametrize(
    ("changes", "expected"),
    [
        ({"hrv_summaries": (401, "Unauthorized")}, GarminKeyRejectedError),
        ({"weight": (503, "Unavailable")}, GarminUnavailableError),
        ({"sleep_summaries": requests.ConnectionError("no route")}, GarminUnavailableError),
        *(({name: renamed(name, key)}, GarminUnavailableError) for name, key in REQUIRED_KEYS),
        ({"vo2_max": (200, '{"not": "a list"}')}, GarminUnavailableError),
        ({"hrv_summaries": (200, "")}, GarminUnavailableError),
    ],
    ids=[
        "rejected",
        "unavailable",
        "connection error",
        *(f"renamed {key} in {name}" for name, key in REQUIRED_KEYS),
        "other shape",
        "empty",
    ],
)
def test_a_failed_health_read_raises_a_domain_error(
    tmp_path: Path,
    changes: dict[str, Reply],
    expected: type[Exception],
) -> None:
    transport = PathTransport(recorded_health(**changes))

    with pytest.raises(expected):
        health_with(transport, tmp_path).fetch("key", date(2026, 12, 1), date(2026, 12, 3))


RAW_ENDPOINTS = [
    "/usersummary-service/stats/stress/daily/2026-11-06/2026-12-03",
    "/usersummary-service/stats/steps/daily/2026-11-06/2026-12-03",
    "/usersummary-service/stats/hydration/daily/2026-11-06/2026-12-03",
    "/goal-service/goal/user/effective/weightgoal/2026-11-06/2026-12-03",
    "/wellness-service/wellness/bodyBattery/reports/daily?startDate=2026-11-06&endDate=2026-12-03",
    "/wellnessactivity-service/activity/summary/range/2026-11-06/2026-12-03",
    *(
        call
        for day in ("2026-12-03", "2026-12-02")
        for call in (
            f"/sleep-service/sleep/dailySleep?date={day}",
            f"/wellness-service/wellness/dailyHeartRate?date={day}",
            f"/hrv-service/hrv/{day}",
            f"/nutrition-service/food/logs/{day}",
            f"/fitnessage-service/fitnessage/v2/{day}",
            f"/wellness-service/wellness/daily/spo2acclimation/{day}",
            f"/periodichealth-service/menstrualcycle/summary/{day}",
            f"/periodichealth-service/menstrualcycle/dayview/{day}?todayDate=2026-12-03",
        )
    ),
    "/userprofile-service/userprofile/settings",
]
"""The endpoints that are kept raw only, for a window from 2026-10-05 to 2026-12-03."""


def test_the_health_source_keeps_the_raw_response_of_every_other_endpoint(tmp_path: Path) -> None:
    transport = PathTransport(recorded_health())

    fetched = health_with(transport, tmp_path).fetch("key", date(2026, 10, 5), date(2026, 12, 3))

    assert transport.calls()[15:] == RAW_ENDPOINTS
    assert [r.endpoint for r in fetched.responses[15:]] == RAW_ENDPOINTS
    assert {r.body for r in fetched.responses[15:]} == {"{}"}


@pytest.mark.parametrize(
    "reply",
    [(404, "Not found"), (401, "Unauthorized"), (503, "Unavailable")],
    ids=["not found", "rejected", "unavailable"],
)
def test_a_failed_raw_only_endpoint_is_skipped(
    tmp_path: Path, reply: tuple[int, str], caplog: pytest.LogCaptureFixture
) -> None:
    replies = recorded_health() | {"/periodichealth-service/": reply, "/nutrition-service/": reply}
    transport = PathTransport(replies)

    fetched = health_with(transport, tmp_path).fetch("key", date(2026, 12, 1), date(2026, 12, 3))

    assert len(fetched.values) == 16
    skipped = ("/periodichealth-service/", "/nutrition-service/")
    kept = [call for call in transport.calls() if not call.startswith(skipped)]
    assert [r.endpoint for r in fetched.responses] == kept
    assert len(kept) == 5 + len(RAW_ENDPOINTS) - 6
    assert f"HTTP {reply[0]}" in caplog.text
    assert reply[1] not in caplog.text


def test_a_raw_only_endpoint_with_no_answer_stops_the_raw_reads(tmp_path: Path) -> None:
    replies = recorded_health() | {"/usersummary-service/stats/steps/": requests.Timeout("slow")}
    transport = PathTransport(replies)

    fetched = health_with(transport, tmp_path).fetch("key", date(2026, 10, 5), date(2026, 12, 3))

    assert len(fetched.values) == 3 * 16  # Each window answers with the same fixture.
    assert transport.calls()[15:] == RAW_ENDPOINTS[:2]
    assert [r.endpoint for r in fetched.responses[15:]] == RAW_ENDPOINTS[:1]
