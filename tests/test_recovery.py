import logging
from collections.abc import Callable, Sequence
from dataclasses import replace
from datetime import UTC, date, datetime, time, timedelta

import pytest

from run_app.disruptions import inside
from run_app.errors import ClaudeUnavailableError
from run_app.guardrails import check, session_minutes
from run_app.managers.baseline import BaselineManager
from run_app.managers.pace_zones import PaceZoneManager
from run_app.managers.plans import RESTARTED, HardInputs, PlanManager
from run_app.managers.recovery import RecoveryManager
from run_app.managers.settings import SettingsManager
from run_app.models import (
    Activity,
    ActivityType,
    BaselineCorrections,
    BodyPart,
    BuildState,
    Disruption,
    DisruptionMode,
    EventResult,
    Guardrail,
    GuardrailContext,
    GuardrailFailure,
    HandMark,
    HomeGym,
    Niggle,
    PaceZoneName,
    Plan,
    PlanKind,
    PlanState,
    Proposal,
    RecoveryLength,
    Result,
    RunType,
    SessionState,
    Side,
    Weekday,
    WeeklyTemplate,
)
from run_app.pace_zones import pace_zones
from run_app.recovery import (
    MOBILITY_MIN,
    RESULT_SHARE,
    WEEK_SHARES,
    block_end,
    block_start,
    block_weeks,
    event_activity,
    optional_through,
    recovery_block,
)
from tests.fakes import (
    FakeActivityLookup,
    FakeAdjustmentStore,
    FakeDisruptionStore,
    FakeNiggles,
    FakePlanBuildStore,
    FakePlanStore,
    FakeProposer,
    FakeResultLog,
    FakeSettingsStore,
    FakeStoredActivities,
)
from tests.plans import (
    GEAR,
    HALF,
    MAINTENANCE_TEMPLATE,
    MILE_M,
    RACE_A,
    STARTS_ON,
    TEMPLATE,
    ZONES,
    day,
    design_plan,
    lift,
    maintenance_plan,
    run,
)

W = Weekday
DISTANCES = {5000: 30_000, 10_000: 40_000, 21_097.5: 55_000, 42_195: 90_000}
"""Each event distance, and the event plan's highest skeleton week in meters."""
TEMPLATES = {
    "links": WeeklyTemplate(
        frozenset({W.TUESDAY, W.THURSDAY, W.FRIDAY, W.SATURDAY}),
        W.SATURDAY,
        frozenset({W.TUESDAY}),
        75,
        150,
    ),
    "tue-sun": replace(MAINTENANCE_TEMPLATE, run_days=frozenset(list(W)[1:])),
    "mon-wed-fri": WeeklyTemplate(
        frozenset({W.MONDAY, W.WEDNESDAY, W.FRIDAY}),
        W.FRIDAY,
        frozenset({W.TUESDAY, W.THURSDAY}),
        60,
        120,
    ),
    "mon-tue": WeeklyTemplate(frozenset({W.MONDAY, W.TUESDAY}), W.TUESDAY, frozenset(), 45, 90),
}
EASY_SLOW = next(zone.slow_s_per_km for zone in ZONES.zones if zone.name == "easy")


def _block_plan(weeks: int, kind: PlanKind = PlanKind.RECOVERY) -> Plan:
    block = recovery_block(STARTS_ON, weeks, TEMPLATE, ZONES, 40_000, today=STARTS_ON)
    return Plan(
        1,
        kind,
        PlanState.ACTIVE,
        None,
        STARTS_ON,
        40_000,
        block.weeks,
        block.sessions,
        datetime(2026, 12, 7, tzinfo=UTC),
        mobility=block.mobility,
    )


@pytest.mark.parametrize("template", TEMPLATES.values(), ids=list(TEMPLATES))
@pytest.mark.parametrize("length", list(RecoveryLength))
@pytest.mark.parametrize("distance_m", list(DISTANCES))
def test_a_block_has_easy_runs_mobility_in_week_1_and_passes_the_guardrails(
    distance_m: float, length: RecoveryLength, template: WeeklyTemplate
) -> None:
    peak = DISTANCES[distance_m]
    weeks = block_weeks(length, distance_m)
    block = recovery_block(STARTS_ON, weeks, template, ZONES, peak, today=STARTS_ON)
    context = GuardrailContext(None, STARTS_ON, template, peak, ZONES, recovery_weeks=weeks)

    assert check(block, context) == []
    assert block == recovery_block(STARTS_ON, weeks, template, ZONES, peak, today=STARTS_ON)
    assert {s.run_type for s in block.sessions} == {RunType.EASY}
    assert {s.pace_zone for s in block.sessions} == {PaceZoneName.EASY}
    assert block.lifts == ()
    assert [m.on for m in block.mobility] == [
        day(1, list(W).index(d)) for d in W if d in template.lifting_days
    ]
    assert all(m.minutes == MOBILITY_MIN for m in block.mobility)
    cap = template.max_session_min * 60 / EASY_SLOW * 1000
    for week, share in zip(block.weeks, WEEK_SHARES[weeks], strict=True):
        runs = [
            s for s in block.sessions if s.on in {week.starts_on + timedelta(d) for d in range(7)}
        ]
        expected = min(share * peak / len(runs), cap) // 100 * 100
        assert [s.distance_m for s in runs] == [expected] * len(runs)
        assert week.volume_m == sum(s.distance_m for s in runs)
        assert (week.long_run_m, week.lift_sets) == (0, 0)


def test_some_runs_reach_the_longest_session_and_others_do_not() -> None:
    # 75 min at 10:42 per mile is 11.2 km: week 2 of a marathon at 63 km in 4 runs reaches it.
    marathon = recovery_block(STARTS_ON, 2, TEMPLATES["tue-sun"], ZONES, 90_000, today=STARTS_ON)
    assert [s.distance_m for s in marathon.sessions] == [11_200] * 7
    five_k = recovery_block(STARTS_ON, 1, TEMPLATES["tue-sun"], ZONES, 30_000, today=STARTS_ON)
    assert [s.distance_m for s in five_k.sessions] == [6000] * 3


def test_by_distance_a_half_marathon_gives_a_longer_block_than_a_5k() -> None:
    assert block_weeks(RecoveryLength.BY_DISTANCE, 21_097.5) == 2
    assert block_weeks(RecoveryLength.BY_DISTANCE, 5000) == 1
    assert block_weeks(RecoveryLength.BY_DISTANCE, 10_000) == 1
    assert block_weeks(RecoveryLength.BY_DISTANCE, 10_001) == 2
    assert block_weeks(RecoveryLength.ONE_WEEK, 42_195) == 1
    assert block_weeks(RecoveryLength.TWO_WEEKS, 5000) == 2


def test_week_1_runs_from_wednesday_and_spreads_its_runs() -> None:
    block = recovery_block(STARTS_ON, 2, TEMPLATES["tue-sun"], ZONES, 40_000, today=STARTS_ON)

    assert [s.on.strftime("%a") for s in block.sessions] == [
        *["Wed", "Fri", "Sat"],
        *["Tue", "Thu", "Fri", "Sun"],
    ]
    assert {s.description for s in block.sessions if s.on < day(2, 0)} == {
        "Optional · easy, by feel"
    }
    # With no run day from Wednesday on, every run day counts.
    mon_tue = recovery_block(STARTS_ON, 1, TEMPLATES["mon-tue"], ZONES, 30_000, today=STARTS_ON)
    assert [s.on for s in mon_tue.sessions] == [day(1, 0), day(1, 1)]


def test_after_downtime_the_sessions_before_today_are_skipped() -> None:
    today = day(2, 2)
    block = recovery_block(STARTS_ON, 2, MAINTENANCE_TEMPLATE, ZONES, 40_000, today=today)

    states = [(s.on, s.state) for s in (*block.sessions, *block.mobility)]
    assert states == [
        (on, SessionState.SKIPPED if on < today else SessionState.PLANNED) for on, _ in states
    ]
    assert {state for _, state in states} == {SessionState.SKIPPED, SessionState.PLANNED}
    assert {m.state for m in block.mobility} == {SessionState.SKIPPED}


@pytest.mark.parametrize(
    "run_on", [date(2027, 3, 27), date(2027, 3, 28), date(2027, 3, 24), date(2027, 3, 22)]
)
def test_the_block_starts_on_the_monday_after_the_event_week(run_on: date) -> None:
    """An event on a Monday is followed by six days with nothing."""
    assert block_start(run_on) == date(2027, 3, 29)


def test_week_1_of_a_recovery_block_is_optional() -> None:
    assert block_end(_block_plan(2)) == day(2, 6)
    assert block_end(_block_plan(1)) == day(1, 6)
    assert optional_through(_block_plan(2)) == day(1, 6)
    assert optional_through(_block_plan(2, PlanKind.MAINTENANCE)) is None


def _run(
    garmin_id: int, distance_m: float | None, on: date = HALF.run_on, hour: int = 8
) -> Activity:
    start = datetime(on.year, on.month, on.day, hour)  # noqa: DTZ001 - local time, no offset
    return Activity(
        garmin_id, ActivityType.RUN, "Race", start, start.replace(tzinfo=UTC), 5922, distance_m
    )


def test_the_run_nearest_the_event_distance_on_its_date_finishes_it() -> None:
    low, high = (share * HALF.distance_m for share in RESULT_SHARE)

    assert event_activity([_run(1, 21_300), _run(2, 21_000)], HALF) == _run(2, 21_000)
    assert event_activity([_run(1, low), _run(2, high)], HALF) == _run(1, low)
    assert event_activity([_run(2, high)], HALF) == _run(2, high)
    assert event_activity([_run(1, 0.94 * HALF.distance_m), _run(2, 1.11 * 21_097.5)], HALF) is None
    strength = replace(_run(1, 21_097.5), type=ActivityType.STRENGTH)
    other_day = _run(2, 21_097.5, HALF.run_on - timedelta(days=1))
    assert event_activity([strength, other_day, _run(3, None)], HALF) is None
    # A tie goes to the earlier start, then the lower Garmin id.
    assert event_activity([_run(5, 21_000, hour=9), _run(6, 21_195, hour=8)], HALF) == _run(
        6, 21_195, hour=8
    )
    assert event_activity([_run(8, 21_000), _run(7, 21_000)], HALF) == _run(7, 21_000)


def test_an_event_result_is_met_at_the_goal_or_faster() -> None:
    event = replace(HALF, goal_s=5940)

    assert EventResult(1, event, replace(_run(1, 21_300), duration_s=5940)).met is True
    assert EventResult(1, event, replace(_run(1, 21_300), duration_s=6000)).met is False
    assert EventResult(1, event, None).met is None


AFTER = HALF.run_on + timedelta(days=1)
"""The Monday after the Sunday event: the day after it, and the first day of the block."""
AT = datetime(2027, 3, 29, 5, tzinfo=UTC)
EVENT = replace(HALF, goal_s=5940)
"""The board's goal, 1:39:00."""
PEAK = max(w.volume_m for w in design_plan().weeks)


def _event_plan() -> Plan:
    proposal = design_plan()
    return Plan(
        1,
        PlanKind.EVENT,
        PlanState.ACTIVE,
        EVENT,
        STARTS_ON,
        20 * MILE_M,
        proposal.weeks,
        proposal.sessions,
        AT,
        AT,
        proposal.lifts,
    )


class Recovery:
    """An active event plan, the runner's result and weekly template, and the race uploads."""

    def __init__(
        self,
        *plans: Plan,
        today: date = AFTER,
        zones: bool = True,
        checker: Callable[[Proposal, GuardrailContext], list[GuardrailFailure]] = check,
        answers: Sequence[Proposal | Exception] = (),
    ) -> None:
        self.builds = FakePlanBuildStore()
        self.plans = FakePlanStore(self.builds, *(plans or (_event_plan(),)))
        self.settings = FakeSettingsStore()
        self.settings.template = TEMPLATE
        self.results = FakeResultLog(*([Result(21_097.5, 6300, date(2026, 11, 1), "Half")] * zones))
        self.settings.baseline = BaselineCorrections(24 * MILE_M, 5, 10 * MILE_M, 372.8)
        self.today = today
        self.now = AT
        self.zones = PaceZoneManager(
            self.results, FakeActivityLookup(), lambda: self.today, lambda: AT
        )
        self.proposer = FakeProposer(*answers)
        self.disruptions = FakeDisruptionStore(self.plans, FakeAdjustmentStore(self.plans))
        self.niggles = FakeNiggles()
        planner = PlanManager(
            self.proposer,
            self.plans,
            self.builds,
            baseline=BaselineManager(FakeActivityLookup(), self.settings, lambda: self.today),
            zones=self.zones,
            settings=SettingsManager(self.settings),
            today=lambda: self.today,
            now=lambda: self.now,
        )
        self.manager = RecoveryManager(
            self.plans,
            self.builds,
            results=self.zones,
            settings=SettingsManager(self.settings),
            activities=FakeStoredActivities(self.plans),
            maintenance=planner,
            today=lambda: self.today,
            now=lambda: self.now,
            checker=checker,
            disruptions=HardInputs(self.disruptions, lambda: self.today, self.niggles),
        )

    def upload(self, *activities: Activity) -> None:
        for activity in activities:
            self.plans.activities[activity.garmin_id] = activity

    def block(self) -> Plan:
        block = self.plans.active()
        assert block is not None
        assert block.kind is PlanKind.RECOVERY
        return block


def _without_ids(plan: Plan) -> Proposal:
    return Proposal(
        plan.weeks,
        tuple(replace(s, id=None) for s in plan.sessions),
        mobility=tuple(replace(m, id=None) for m in plan.mobility),
    )


@pytest.mark.parametrize(
    ("length", "weeks"), [(RecoveryLength.BY_DISTANCE, 2), (RecoveryLength.ONE_WEEK, 1)]
)
def test_the_day_after_the_goal_event_a_recovery_block_replaces_the_event_plan(
    length: RecoveryLength, weeks: int
) -> None:
    setup = Recovery(today=HALF.run_on)
    setup.settings.recovery_length = length
    event_plan = setup.plans.plans[0]

    setup.manager.advance()

    assert setup.plans.plans == [event_plan]

    setup.today = AFTER
    setup.manager.advance()

    block = setup.block()
    assert (block.event, block.starts_on, block.baseline_weekly_m) == (None, AFTER, PEAK)
    assert _without_ids(block) == recovery_block(AFTER, weeks, TEMPLATE, ZONES, PEAK, today=AFTER)
    assert len(block.weeks) == weeks
    assert setup.plans.plans[0] == replace(event_plan, state=PlanState.REPLACED)
    assert setup.manager.event_result() == EventResult(block.id, EVENT, None)
    plans = list(setup.plans.plans)

    setup.manager.advance()

    assert setup.plans.plans == plans


def test_a_block_over_a_reduced_disruption_has_only_short_easy_runs_there() -> None:
    setup = Recovery()
    week_2 = AFTER + timedelta(days=7)
    reduced = Disruption(week_2, week_2 + timedelta(days=6), DisruptionMode.REDUCED, 1, "Travel")
    setup.disruptions.rows[1] = reduced

    setup.manager.advance()

    plain = recovery_block(AFTER, 2, TEMPLATE, ZONES, PEAK, today=AFTER).sessions
    ruled = _without_ids(setup.block()).sessions
    assert any((session_minutes(s, ZONES) or 0) > 30 for s in plain if inside(reduced, s.on))
    in_range = [s for s in ruled if inside(reduced, s.on)]
    assert in_range
    assert all((session_minutes(s, ZONES) or 0) <= 30 for s in in_range)
    assert [s for s in ruled if s.on < week_2] == [s for s in plain if s.on < week_2]


def test_a_block_holds_the_limits_of_an_open_niggle() -> None:
    setup = Recovery()
    setup.niggles.rows.append(Niggle(AFTER, BodyPart.ACHILLES, Side.LEFT, 7, 1))

    setup.manager.advance()

    plain = recovery_block(AFTER, 2, TEMPLATE, ZONES, PEAK, today=AFTER).sessions
    ruled = _without_ids(setup.block()).sessions
    assert any((session_minutes(s, ZONES) or 0) > 46 for s in plain)
    assert all((session_minutes(s, ZONES) or 0) <= 46 for s in ruled)
    assert [s.on for s in ruled] == [s.on for s in plain]


def test_the_block_is_checked_from_the_peak_week_not_from_the_taper() -> None:
    taper_m = design_plan().weeks[-1].volume_m
    setup = Recovery(replace(_event_plan(), baseline_weekly_m=taper_m))

    setup.manager.advance()

    block = setup.block()
    assert block.baseline_weekly_m == PEAK
    # From the taper week, or from fitness as low as it, week 2 breaks the weekly increase.
    low = GuardrailContext(None, AFTER, TEMPLATE, taper_m, ZONES, recovery_weeks=2)
    assert [f.guardrail for f in check(_without_ids(block), low)] == [Guardrail.WEEKLY_INCREASE]


def test_after_downtime_the_block_keeps_its_dates_and_skips_the_days_before_today() -> None:
    today = AFTER + timedelta(days=9)
    setup = Recovery(today=today)

    setup.manager.advance()

    block = setup.block()
    assert block.starts_on == AFTER
    assert _without_ids(block) == recovery_block(AFTER, 2, TEMPLATE, ZONES, PEAK, today=today)
    states = {s.state for s in (*block.sessions, *block.mobility) if s.on < today}
    assert states == {SessionState.SKIPPED}


def _records(caplog: pytest.LogCaptureFixture) -> list[logging.LogRecord]:
    return [r for r in caplog.records if r.name == "run_app.managers.recovery"]


@pytest.mark.parametrize("wait", ["running build", "no pace zones"])
def test_the_block_waits_for_a_running_build_and_for_pace_zones(
    wait: str, caplog: pytest.LogCaptureFixture
) -> None:
    setup = Recovery(zones=wait != "no pace zones")
    running = setup.builds.start(EVENT, AT, base_plan_id=1) if wait == "running build" else None
    plans = list(setup.plans.plans)

    setup.manager.advance()
    setup.manager.advance()

    assert setup.plans.plans == plans
    assert len(_records(caplog)) == (wait == "no pace zones")
    if running is not None:
        setup.builds.finish(running.id, BuildState.FAILED, AT)
        setup.manager.advance()
        setup.block()


@pytest.mark.parametrize(
    "plans", ["maintenance", "pending event plan", "event moved later", "tune-up race passed"]
)
def test_no_block_starts_for_another_plan_or_an_event_that_has_not_passed(plans: str) -> None:
    today = AFTER
    plan = _event_plan()
    if plans == "maintenance":
        plan = replace(plan, kind=PlanKind.MAINTENANCE, event=None)
    elif plans == "pending event plan":
        plan = replace(plan, state=PlanState.PENDING)
    elif plans == "event moved later":
        plan = replace(plan, event=replace(EVENT, run_on=date(2027, 4, 25)))
    else:
        plan = replace(plan, event=replace(EVENT, tune_ups=(RACE_A,)))
        today = RACE_A.run_on + timedelta(days=1)
    setup = Recovery(plan, today=today)

    setup.manager.advance()

    assert setup.plans.plans == [plan]
    assert setup.manager.event_result() is None


@pytest.mark.parametrize(
    ("rebuild", "state"), [(True, PlanState.REJECTED), (False, PlanState.PENDING)]
)
def test_a_pending_rebuild_of_the_event_plan_is_rejected_and_another_plan_stays(
    *, rebuild: bool, state: PlanState
) -> None:
    setup = Recovery()
    build = (
        setup.builds.start(EVENT, AT, base_plan_id=1)
        if rebuild
        else setup.builds.start_maintenance(24 * MILE_M, None, AT)
    )
    pending = setup.plans.add_pending(build.id, design_plan(), STARTS_ON, 0, AT)
    setup.builds.finish(build.id, BuildState.READY, AT, plan_id=pending.id)

    setup.manager.advance()

    setup.block()
    assert setup.plans.get(pending.id) == replace(pending, state=state)


def test_the_sessions_of_the_event_plan_after_the_event_day_that_were_not_done_are_skipped() -> (
    None
):
    saturday, sunday = HALF.run_on - timedelta(days=1), HALF.run_on
    race = _race(3001, 21_300, on=saturday)
    marked = HandMark(30, AT)
    after = (
        replace(run(sunday, RunType.EASY, 3), id=901),
        replace(run(sunday, RunType.EASY, 3), id=902, state=SessionState.MISSED),
        replace(run(sunday, RunType.EASY, 3), id=903, state=SessionState.COMPLETED, activity=race),
    )
    lifts = (
        replace(lift(sunday, "Lift", ()), id=904),
        replace(lift(sunday, "Lift", ()), id=905, state=SessionState.COMPLETED, mark=marked),
    )
    on_the_day = replace(run(saturday, RunType.EASY, 3), id=906, state=SessionState.MISSED)
    plan = _event_plan()
    plan = replace(
        plan,
        event=replace(EVENT, run_on=saturday),
        sessions=(*plan.sessions, on_the_day, *after),
        lifts=(*plan.lifts, *lifts),
    )
    setup = Recovery(plan)

    setup.manager.advance()

    setup.block()
    replaced = setup.plans.get(plan.id)
    assert replaced is not None
    states = {s.id: s.state for s in (*replaced.sessions, *replaced.lifts) if s.id is not None}
    assert states == {
        901: SessionState.SKIPPED,
        902: SessionState.SKIPPED,
        903: SessionState.COMPLETED,
        904: SessionState.SKIPPED,
        905: SessionState.COMPLETED,
        906: SessionState.MISSED,
    }
    assert replaced.sessions[:-4] == plan.sessions[:-4]


def _failing(proposal: Proposal, context: GuardrailContext) -> list[GuardrailFailure]:
    del proposal, context
    return [GuardrailFailure(Guardrail.RECOVERY, "x")]


def test_a_block_that_fails_its_check_is_not_stored_and_is_logged_once(
    caplog: pytest.LogCaptureFixture,
) -> None:
    setup = Recovery(checker=_failing)
    plans = list(setup.plans.plans)

    setup.manager.advance()
    setup.manager.advance()

    assert setup.plans.plans == plans
    assert [r.levelname for r in _records(caplog)] == ["ERROR"]


def _race(
    garmin_id: int, distance_m: float, duration_s: float = 5922, on: date = HALF.run_on
) -> Activity:
    start = datetime.combine(on, time(8))
    return Activity(
        garmin_id,
        ActivityType.RUN,
        "Spring Half",
        start,
        start.replace(tzinfo=UTC),
        duration_s,
        distance_m,
        168,
    )


@pytest.mark.parametrize(("duration_s", "met"), [(5922, True), (6000, False)])
def test_the_race_is_a_result_at_the_event_distance_and_sets_the_pace_zones(
    duration_s: float, *, met: bool
) -> None:
    setup = Recovery()
    race = _race(3001, 21_300, duration_s)
    setup.upload(race, _race(3002, 15_000), _race(3003, 5000))

    setup.manager.advance()

    result = Result(21_097.5, duration_s, HALF.run_on, "Spring Half", 3001)
    assert setup.results.saved == [result]
    assert setup.zones.current() == pace_zones(result)
    found = setup.manager.event_result()
    assert found == EventResult(setup.block().id, EVENT, race)
    assert found is not None
    assert found.met is met

    setup.manager.advance()

    assert setup.results.saved == [result]


def test_with_no_finish_the_block_starts_and_a_late_upload_becomes_the_result() -> None:
    setup = Recovery()
    setup.upload(_race(3002, 15_000))

    setup.manager.advance()

    block = setup.block()
    assert setup.manager.event_result() == EventResult(block.id, EVENT, None)
    assert (setup.results.saved, setup.zones.current()) == ([], ZONES)

    setup.today = AFTER + timedelta(days=2)
    setup.upload(_race(3001, 21_300, on=HALF.run_on))
    setup.manager.advance()

    assert setup.results.saved == [Result(21_097.5, 5922, HALF.run_on, "Spring Half", 3001)]
    assert setup.block() == block


TARGET_M = 24 * MILE_M
BLOCK_END = STARTS_ON - timedelta(days=1)


def _ended(*answers: Proposal | Exception) -> Recovery:
    """A block of 2 weeks from Monday, November 23, after a half on the Sunday before. Today is
    its last day, and the runner saved a target."""
    event_plan = replace(_event_plan(), event=replace(EVENT, run_on=date(2026, 11, 22)))
    setup = Recovery(event_plan, today=date(2026, 11, 23), answers=answers)
    setup.manager.advance()
    assert block_end(setup.block()) == BLOCK_END
    setup.settings.template = MAINTENANCE_TEMPLATE
    setup.settings.maintenance_target = TARGET_M
    setup.settings.home_gym = HomeGym(GEAR)
    setup.today = BLOCK_END
    return setup


def test_on_the_day_after_the_block_code_starts_and_approves_the_maintenance_plan() -> None:
    setup = _ended(maintenance_plan())
    block = setup.block()

    setup.manager.advance()

    assert (setup.plans.active(), setup.builds.builds) == (block, {})

    setup.today = STARTS_ON
    setup.manager.advance()

    active = setup.plans.active()
    assert active is not None
    assert (active.kind, active.starts_on, active.approved_at) == (
        PlanKind.MAINTENANCE,
        STARTS_ON,
        AT,
    )
    assert (active.weekly_target_m, setup.plans.pending()) == (TARGET_M, None)
    assert setup.plans.get(block.id) == replace(block, state=PlanState.REPLACED)
    [build] = setup.builds.builds.values()
    assert (build.base_plan_id, build.plan_id, build.state) == (
        block.id,
        active.id,
        BuildState.READY,
    )
    [request] = setup.proposer.requests
    assert (request.starts_on, request.first_week, request.kept) == (STARTS_ON, 1, None)

    setup.manager.advance()

    assert len(setup.builds.builds) == 1


@pytest.mark.parametrize("waiting", ["runner's event plan", "running build"])
def test_the_runners_pending_plan_or_a_running_build_waits(
    caplog: pytest.LogCaptureFixture, waiting: str
) -> None:
    setup = _ended(maintenance_plan())
    setup.today = STARTS_ON
    if waiting == "running build":
        setup.builds.start_maintenance(TARGET_M, None, AT)
    else:
        build = setup.builds.start(HALF, AT)
        pending = setup.plans.add_pending(build.id, design_plan(), STARTS_ON, 0, AT)
        setup.builds.finish(build.id, BuildState.READY, AT, plan_id=pending.id)
    builds, plans = dict(setup.builds.builds), list(setup.plans.plans)

    setup.manager.advance()
    setup.manager.advance()

    assert (setup.builds.builds, setup.plans.plans) == (builds, plans)
    assert _records(caplog) == []


@pytest.mark.parametrize("restarted", [False, True])
def test_a_failed_build_is_tried_again_once_a_day(*, restarted: bool) -> None:
    answers = () if restarted else (ClaudeUnavailableError("down"),)
    setup = _ended(*answers, maintenance_plan())
    setup.today = STARTS_ON
    block = setup.block()
    if restarted:
        build = setup.builds.start_maintenance(TARGET_M, block.id, AT)
        setup.builds.finish(build.id, BuildState.FAILED, AT, error=RESTARTED)
    else:
        setup.manager.advance()

    setup.now = AT + timedelta(hours=24) - timedelta(minutes=1)
    setup.manager.advance()

    assert (len(setup.builds.builds), setup.plans.active()) == (1, block)

    setup.now = AT + timedelta(hours=24)
    setup.manager.advance()

    assert len(setup.builds.builds) == 2
    assert setup.manager.event_result() is not None
    active = setup.plans.active()
    assert active is not None
    assert active.kind is PlanKind.MAINTENANCE


@pytest.mark.parametrize("valid", [True, False])
def test_a_pending_plan_of_the_block_after_a_restart_is_approved_once(
    caplog: pytest.LogCaptureFixture, *, valid: bool
) -> None:
    setup = _ended()
    setup.today = STARTS_ON
    block = setup.block()
    build = setup.builds.start_maintenance(TARGET_M, block.id, AT)
    proposal = maintenance_plan() if valid else maintenance_plan((24, 24, 24, 40))
    pending = setup.plans.add_pending(build.id, proposal, STARTS_ON, TARGET_M, AT)
    setup.builds.finish(build.id, BuildState.READY, AT, plan_id=pending.id)

    setup.manager.advance()
    setup.manager.advance()

    active = setup.plans.active()
    assert active is not None
    assert active.id == (pending.id if valid else block.id)
    assert len(setup.builds.builds) == 1
    assert [r.levelname for r in _records(caplog)] == ([] if valid else ["WARNING"])
    if valid:
        return

    # The runner rejects it: code builds no other, and the runner can try again.
    setup.plans.reject(pending.id)
    setup.now = AT + timedelta(days=2)
    setup.manager.advance()

    assert (len(setup.builds.builds), setup.plans.active()) == (1, block)


def test_with_a_missing_input_no_build_starts_and_it_is_logged_once(
    caplog: pytest.LogCaptureFixture,
) -> None:
    setup = _ended()
    setup.today = STARTS_ON
    setup.settings.baseline = None

    setup.manager.advance()
    setup.manager.advance()

    assert setup.builds.builds == {}
    assert [r.levelname for r in _records(caplog)] == ["ERROR"]


@pytest.mark.parametrize(("days", "logged"), [(28, True), (29, False)])
def test_a_late_race_becomes_the_result_after_the_block_is_replaced_for_4_weeks(
    days: int, *, logged: bool
) -> None:
    setup = _ended(maintenance_plan())
    block = setup.block()
    setup.today = STARTS_ON
    setup.manager.advance()
    active = setup.plans.active()
    assert active is not None
    assert active.kind is PlanKind.MAINTENANCE
    run_on = date(2026, 11, 22)
    race = _race(3001, 21_300, on=run_on)
    setup.upload(race)
    setup.today = run_on + timedelta(days=days)

    setup.manager.advance()
    setup.manager.advance()

    result = Result(21_097.5, 5922, run_on, "Spring Half", 3001)
    assert setup.results.saved == ([result] if logged else [])
    assert setup.zones.current() == (pace_zones(result) if logged else ZONES)
    event = replace(EVENT, run_on=run_on)
    assert setup.manager.event_result() == EventResult(block.id, event, race if logged else None)
    assert setup.plans.active() == active
