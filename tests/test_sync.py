import asyncio
from collections.abc import Awaitable, Callable, Coroutine
from dataclasses import replace
from datetime import date, timedelta

import pytest
from sqlalchemy import Engine, func, select
from sqlalchemy.orm import Session

from run_app import config
from run_app.adapters.db import (
    SqlActivityRouteStore,
    SqlActivityStore,
    SqlHeartRateZoneStore,
    SqlSyncLog,
)
from run_app.adapters.tables import GarminResponseRow
from run_app.disruptions import WAITING_ENDED
from run_app.errors import (
    DatabaseUnavailableError,
    GarminKeyRejectedError,
    GarminNotConnectedError,
    GarminUnavailableError,
    SyncInProgressError,
)
from run_app.managers.poller import (
    ADJUST_SECONDS,
    CHECK_SECONDS,
    LINK_SECONDS,
    REVIEW_SECONDS,
    TickLinker,
    adjust_each,
    adjust_plan,
    advance_plans,
    link_sessions,
    link_tick,
    poll_each,
    poll_garmin,
    poll_hevy,
    review_weekly,
)
from run_app.managers.sync import ROUTES_PER_POLL, SyncManager
from run_app.models import (
    AdjustedSession,
    AdjustmentStatus,
    ExerciseKey,
    GarminFetch,
    HandMark,
    HeartRateZones,
    Plan,
    PlanKind,
    PlanState,
    RunType,
    SessionState,
    StoredGarminKey,
    SyncStatus,
    Trigger,
    TriggerKind,
)
from tests.fakes import (
    FakeActivitySource,
    FakeClock,
    FakeGarminKeyStore,
    FakeHeartRateZoneSource,
    FakeLinker,
    FakePlanBuildStore,
    FakePlanStore,
    FakeRouteRecorder,
    a_run,
    a_strength,
)
from tests.plans import HALF, active, day, design_plan, lift, run
from tests.test_disruptions import AT, SICK_DAY, Sick

KEY = StoredGarminKey(api_key="key", expires_on=date(2027, 10, 3))
INTERVAL = timedelta(minutes=30)


def manager_with(  # noqa: PLR0913
    engine: Engine,
    source: FakeActivitySource,
    clock: FakeClock,
    key: StoredGarminKey | None = KEY,
    routes: FakeRouteRecorder | None = None,
    *,
    hr_zones: FakeHeartRateZoneSource | None = None,
    linker: FakeLinker | None = None,
    sessions: FakePlanStore | None = None,
    skip: Callable[[], None] = lambda: None,
) -> SyncManager:
    return SyncManager(
        source,
        FakeGarminKeyStore(key),
        SqlActivityStore(engine),
        SqlSyncLog(engine),
        routes=routes if routes is not None else FakeRouteRecorder(),
        thumbnails=SqlActivityRouteStore(engine),
        hr_zone_source=hr_zones if hr_zones is not None else FakeHeartRateZoneSource(),
        hr_zone_store=SqlHeartRateZoneStore(engine),
        now=clock.now,
        interval=INTERVAL,
        linker=linker if linker is not None else FakeLinker(),
        skip=skip,
        sessions=sessions if sessions is not None else FakePlanStore(FakePlanBuildStore()),
    )


def test_the_first_sync_reads_12_weeks_and_later_ones_a_week_before_the_last(
    migrated_engine: Engine,
) -> None:
    source = FakeActivitySource()
    clock = FakeClock()
    manager = manager_with(migrated_engine, source, clock)

    manager.sync()
    clock.advance(minutes=60 * 24 * 3)
    manager.sync()

    assert source.windows == [
        (date(2026, 9, 6), date(2026, 11, 30)),
        (date(2026, 11, 22), date(2026, 12, 3)),
    ]


def test_a_second_sync_adds_no_duplicate(migrated_engine: Engine) -> None:
    source = FakeActivitySource((a_run(1, 24), a_run(2, 25)))
    manager = manager_with(migrated_engine, source, FakeClock())

    manager.sync()
    manager.sync()

    assert [a.activity.garmin_id for a in manager.activities()] == [2, 1]
    with Session(migrated_engine) as session:
        # Each sync keeps the search response and the heart rate zones response.
        assert session.scalar(select(func.count()).select_from(GarminResponseRow)) == 4


def test_each_activity_has_its_session_or_is_unplanned_from_the_first_plan_day(
    migrated_engine: Engine,
) -> None:
    before, linked, unlinked = a_run(1, 10), a_run(2, 24), a_run(3, 25)
    first_day = a_run(5, 16)
    strength = a_strength(4, date(2026, 11, 25), 40)
    session = replace(
        run(date(2026, 11, 24), RunType.EASY, 4), id=7, activity=linked, state=SessionState.PARTIAL
    )
    # A strength activity on the day of a marked lift links to it, so it is not unplanned.
    marked = replace(
        lift(date(2026, 11, 25), "Lift A", [(ExerciseKey.GOBLET_SQUAT, 3, 8, 25)]),
        id=8,
        state=SessionState.COMPLETED,
        mark=HandMark(38, FakeClock.START),
        activity=strength,
    )
    plan = Plan(
        1,
        PlanKind.EVENT,
        PlanState.ACTIVE,
        HALF,
        date(2026, 11, 16),
        0,
        (),
        (session,),
        FakeClock.START,
    )
    plans = FakePlanStore(FakePlanBuildStore(), replace(plan, lifts=(marked,)))
    source = FakeActivitySource((before, linked, unlinked, strength, first_day))
    manager = manager_with(migrated_engine, source, FakeClock(), sessions=plans)
    manager.sync()

    listed = {a.activity.garmin_id: (a.session, a.unplanned) for a in manager.activities()}

    assert listed == {
        1: (None, False),
        2: (session, False),
        3: (None, True),
        4: (marked, False),
        5: (None, True),
    }
    # Before the first plan, no activity is unplanned.
    alone = manager_with(migrated_engine, source, FakeClock())
    assert {a.unplanned for a in alone.activities()} == {False}


def test_a_sync_keeps_the_heart_rate_zones(migrated_engine: Engine) -> None:
    running = HeartRateZones("RUNNING", (112, 130, 147, 159, 171), FakeClock.START, max_hr=189)
    hr_zones = FakeHeartRateZoneSource((running,))
    manager = manager_with(migrated_engine, FakeActivitySource(), FakeClock(), hr_zones=hr_zones)

    manager.sync()
    hr_zones.error = GarminUnavailableError()
    status = manager.sync()

    assert not status.failed
    assert SqlHeartRateZoneStore(migrated_engine).get("RUNNING") == running


def test_a_sync_sets_the_last_sync_time_and_the_next(migrated_engine: Engine) -> None:
    clock = FakeClock()
    manager = manager_with(migrated_engine, FakeActivitySource(), clock)
    assert manager.status() == SyncStatus()

    status = manager.sync()

    assert status == SyncStatus(
        last_synced_at=clock.START,
        last_attempt_at=clock.START,
        next_sync_at=clock.START + INTERVAL,
    )


@pytest.mark.parametrize(
    ("error", "text"),
    [
        (GarminUnavailableError(), "Garmin is not reachable."),
        (GarminKeyRejectedError(401), "Garmin rejected the key (401)."),
    ],
)
def test_a_failed_sync_keeps_the_old_data(
    migrated_engine: Engine,
    error: Exception,
    text: str,
) -> None:
    source = FakeActivitySource((a_run(1, 24),))
    clock = FakeClock()
    linker = FakeLinker()
    manager = manager_with(migrated_engine, source, clock, linker=linker)
    manager.sync()
    assert linker.calls == 1

    source.error = error
    clock.advance(minutes=30)
    status = manager.sync()

    assert linker.calls == 1
    assert status.failed
    assert status.error == text
    assert status.last_synced_at == clock.START
    assert status.last_attempt_at == clock.START + timedelta(minutes=30)
    assert [a.activity.garmin_id for a in manager.activities()] == [1]


def test_a_sync_succeeds_when_linking_fails(migrated_engine: Engine) -> None:
    linker = FakeLinker(RuntimeError("a bug"))
    manager = manager_with(
        migrated_engine, FakeActivitySource((a_run(1, 24),)), FakeClock(), linker=linker
    )

    status = manager.sync()

    assert (status.failed, linker.calls) == (False, 1)
    assert [a.activity.garmin_id for a in manager.activities()] == [1]


def test_a_sync_skips_the_sick_days_before_it_links(migrated_engine: Engine) -> None:
    sick = Sick(active(design_plan()))
    sick.today = day(1, 1)
    sick.manager.start(day(1, 0))
    # A new sick day, synced before the link job's first tick: a proposal waits on its run.
    sick.today = SICK_DAY
    plan = sick.plans.plans[0]
    run_today = next(s for s in plan.sessions if s.on == SICK_DAY)
    trigger = Trigger(TriggerKind.MISSED, "missed:today", run_today)
    waiting = sick.log.start(trigger, plan.id, AT)
    assert waiting is not None
    sick.log.wait(waiting, [AdjustedSession(run_today, run_today)], (), (), "")
    calls: list[str] = []

    def skip() -> None:
        calls.append("skip")
        sick.manager.skip_days()

    manager = manager_with(
        migrated_engine,
        FakeActivitySource((a_run(1, 24),)),
        FakeClock(),
        linker=FakeLinker(order=calls),
        skip=skip,
    )

    manager.sync()

    # The day's run is skipped by rule, and the proposal ends with its sentence, no Claude call.
    assert next(s for s in sick.plans.plans[0].sessions if s.on == SICK_DAY).state is (
        SessionState.SKIPPED
    )
    ended = sick.log.get(waiting)
    assert ended is not None
    assert (ended.status, ended.reason, calls) == (
        AdjustmentStatus.FAILED,
        WAITING_ENDED,
        ["skip", "link"],
    )


def test_a_sync_with_no_key_fails(migrated_engine: Engine) -> None:
    routes = FakeRouteRecorder()
    manager = manager_with(migrated_engine, FakeActivitySource(), FakeClock(), None, routes)

    with pytest.raises(GarminNotConnectedError):
        manager.sync()
    manager.poll()

    assert manager.status() == SyncStatus()
    assert routes.limits == []


class SyncNowDuringFetch(FakeActivitySource):
    """Press Sync now while the fetch of another sync runs."""

    manager: SyncManager | None = None
    refused = False

    def fetch(self, api_key: str, start: date, end: date) -> GarminFetch:
        assert self.manager is not None
        try:
            self.manager.sync()
        except SyncInProgressError:
            self.refused = True
        return super().fetch(api_key, start, end)


def test_a_sync_while_one_runs_is_refused(migrated_engine: Engine) -> None:
    source = SyncNowDuringFetch()
    source.manager = manager_with(migrated_engine, source, FakeClock())

    source.manager.sync()

    assert source.refused
    assert len(source.windows) == 1


def test_the_poll_syncs_only_when_due_and_fetches_routes_each_time(
    migrated_engine: Engine,
) -> None:
    source = FakeActivitySource()
    clock = FakeClock()
    routes = FakeRouteRecorder()
    manager = manager_with(migrated_engine, source, clock, routes=routes)

    manager.poll()
    clock.advance(minutes=29)
    manager.poll()
    clock.advance(minutes=1)
    manager.poll()
    manager.sync()

    assert len(source.windows) == 3
    assert routes.limits == [ROUTES_PER_POLL] * 3


def test_the_poll_fetches_no_routes_after_a_failed_sync(migrated_engine: Engine) -> None:
    source = FakeActivitySource(error=GarminUnavailableError())
    routes = FakeRouteRecorder()
    manager = manager_with(migrated_engine, source, FakeClock(), routes=routes)

    manager.poll()

    assert manager.status().failed
    assert routes.limits == []


def test_the_poller_keeps_polling_after_a_database_error() -> None:
    calls: list[str] = []
    waits: list[float] = []

    def poll() -> None:
        calls.append("poll")
        if len(calls) == 1:
            raise DatabaseUnavailableError

    async def sleep(seconds: float) -> None:
        waits.append(seconds)
        if len(waits) == 2:
            raise asyncio.CancelledError

    with pytest.raises(asyncio.CancelledError):
        asyncio.run(poll_garmin(poll, sleep))

    assert calls == ["poll", "poll"]
    assert waits == [CHECK_SECONDS, CHECK_SECONDS]


def test_the_link_job_keeps_linking_after_any_error() -> None:
    linker = FakeLinker(RuntimeError("a bug"))
    waits: list[float] = []

    async def sleep(seconds: float) -> None:
        waits.append(seconds)
        if len(waits) == 3:
            raise asyncio.CancelledError

    with pytest.raises(asyncio.CancelledError):
        asyncio.run(link_sessions(linker.link, sleep))

    assert linker.calls == 2
    assert waits == [LINK_SECONDS] * 3


def test_each_link_tick_skips_the_sick_days_first_and_links_after_any_error(
    caplog: pytest.LogCaptureFixture,
) -> None:
    calls: list[str] = []

    def skip() -> None:
        calls.append("skip")
        raise KeyError

    tick = link_tick(skip, lambda: calls.append("link"))
    tick()
    tick()
    TickLinker(skip, lambda: calls.append("link")).link()  # the Hevy read links as a tick

    assert calls == ["skip", "link", "skip", "link", "skip", "link"]
    assert "Skipping the sick days failed" in caplog.text


def test_each_adjustment_tick_checks_the_triggers_then_the_suggestions_after_any_error(
    caplog: pytest.LogCaptureFixture,
) -> None:
    calls: list[str] = []

    def check() -> None:
        calls.append("check")
        raise KeyError

    def suggest() -> None:
        calls.append("suggest")
        raise ValueError

    tick = adjust_each(check, suggest)
    tick()
    tick()

    assert calls == ["check", "suggest"] * 2
    failed = ["Checking the triggers failed", "Checking the suggestions failed"]
    assert caplog.messages == failed * 2


@pytest.mark.parametrize("value", ["0", "0.5", "-1", "nan"])
@pytest.mark.parametrize(
    ("name", "seconds"),
    [
        ("RUN_HEVY_SEND_SECONDS", config.hevy_send_seconds),
        ("RUN_HEVY_READ_SECONDS", config.hevy_read_seconds),
    ],
)
def test_a_hevy_send_or_read_interval_below_one_second_is_refused(
    monkeypatch: pytest.MonkeyPatch, value: str, name: str, seconds: Callable[[], float]
) -> None:
    monkeypatch.setenv(name, value)

    with pytest.raises(ValueError, match=f"{name} must be at least 1"):
        seconds()


@pytest.mark.parametrize("name", ["send", "read"])
def test_the_hevy_send_and_read_keep_running_after_any_error(
    caplog: pytest.LogCaptureFixture, name: str
) -> None:
    calls: list[str] = []
    waits: list[float] = []

    def send() -> None:
        calls.append("send")
        if len(calls) == 1:
            raise KeyError

    async def sleep(seconds: float) -> None:
        waits.append(seconds)
        if len(waits) == 2:
            raise asyncio.CancelledError

    with pytest.raises(asyncio.CancelledError):
        asyncio.run(poll_hevy(send, sleep, seconds=5, name=name))

    assert calls == ["send", "send"]
    assert waits == [5, 5]
    assert f"The Hevy {name} failed" in caplog.text


@pytest.mark.parametrize(
    ("job", "seconds", "message"),
    [
        (adjust_plan, ADJUST_SECONDS, "Checking the triggers failed"),
        (review_weekly, REVIEW_SECONDS, "The weekly review failed"),
    ],
    ids=["adjustment", "weekly review"],
)
def test_the_adjustment_job_checks_first_and_keeps_checking_after_any_error(
    caplog: pytest.LogCaptureFixture,
    job: Callable[
        [Callable[[], None], Callable[[float], Awaitable[None]]], Coroutine[None, None, None]
    ],
    seconds: int,
    message: str,
) -> None:
    """The weekly review job runs the same way: first at startup, then every minute."""
    checker = FakeLinker(RuntimeError("a bug"))
    waits: list[float] = []

    async def sleep(seconds: float) -> None:
        waits.append(seconds)
        if len(waits) == 2:
            raise asyncio.CancelledError

    with pytest.raises(asyncio.CancelledError):
        asyncio.run(job(checker.link, sleep))

    assert checker.calls == 2
    assert waits == [seconds] * 2
    assert caplog.messages == [message] * 2


def test_the_poller_marks_the_end_of_each_poll_even_one_that_fails() -> None:
    polled = asyncio.Event()

    def poll() -> None:
        raise KeyError

    with pytest.raises(KeyError):
        asyncio.run(poll_garmin(poll, polled=polled))

    assert polled.is_set()


@pytest.mark.parametrize(
    ("job", "message"),
    [
        (advance_plans, "Advancing the plans failed"),
        (review_weekly, "The weekly review failed"),
    ],
    ids=["recovery", "weekly review"],
)
def test_the_recovery_job_waits_for_the_first_poll_then_advances_every_minute_after_any_error(
    caplog: pytest.LogCaptureFixture,
    job: Callable[
        [Callable[[], None], Callable[[float], Awaitable[None]], asyncio.Event],
        Coroutine[None, None, None],
    ],
    message: str,
) -> None:
    """The weekly review waits too, so that its score counts the runs synced at startup."""
    ready = asyncio.Event()
    calls: list[bool] = []
    waits: list[float] = []

    def advance() -> None:
        calls.append(ready.is_set())
        if len(calls) == 1:
            raise KeyError

    async def sleep(seconds: float) -> None:
        waits.append(seconds)
        if len(waits) == 2:
            raise asyncio.CancelledError

    async def poll_then_advance() -> None:
        task = asyncio.create_task(job(advance, sleep, ready))
        await asyncio.sleep(0.05)
        ready.set()
        await task

    with pytest.raises(asyncio.CancelledError):
        asyncio.run(poll_then_advance())

    assert calls == [True, True]
    assert waits == [60, 60]
    assert message in caplog.text


def test_with_no_garmin_poll_the_recovery_job_advances_at_once() -> None:
    calls: list[str] = []

    async def sleep(seconds: float) -> None:
        del seconds
        raise asyncio.CancelledError

    with pytest.raises(asyncio.CancelledError):
        asyncio.run(advance_plans(lambda: calls.append("advance"), sleep))

    assert calls == ["advance"]


@pytest.mark.parametrize(
    ("name", "switch"),
    [
        ("RUN_RECOVERY_JOB", config.recovery_job),
        ("RUN_WEEKLY_REVIEW_JOB", config.weekly_review_job),
    ],
)
@pytest.mark.parametrize(("value", "on"), [(None, True), ("1", True), ("0", False)])
def test_the_recovery_job_is_on_unless_turned_off(
    monkeypatch: pytest.MonkeyPatch,
    name: str,
    switch: Callable[[], bool],
    value: str | None,
    *,
    on: bool,
) -> None:
    """Tests turn it off, and the weekly review job too."""
    assert not switch()
    monkeypatch.delenv(name)
    if value is not None:
        monkeypatch.setenv(name, value)

    assert switch() is on


@pytest.mark.parametrize("failing", ["activities", "health"])
def test_a_failed_poll_does_not_stop_the_other_one(failing: str) -> None:
    calls: list[str] = []

    def poll_of(name: str) -> Callable[[], None]:
        def poll() -> None:
            calls.append(name)
            if name == failing:
                raise RuntimeError

        return poll

    async def sleep(_seconds: float) -> None:
        if len(calls) == 4:
            raise asyncio.CancelledError

    activities, health = poll_each(poll_of("activities")), poll_each(poll_of("health"))
    with pytest.raises(asyncio.CancelledError):
        asyncio.run(poll_garmin(activities, sleep, then=health))

    assert calls == ["activities", "health", "activities", "health"]


def test_the_end_of_the_activity_poll_is_marked_before_the_health_read_starts() -> None:
    polled = asyncio.Event()
    marked: list[bool] = []

    async def sleep(_seconds: float) -> None:
        raise asyncio.CancelledError

    with pytest.raises(asyncio.CancelledError):
        asyncio.run(
            poll_garmin(lambda: None, sleep, polled, then=lambda: marked.append(polled.is_set()))
        )

    assert marked == [True]
