from collections.abc import Callable, Collection, Sequence
from dataclasses import replace
from datetime import UTC, date, datetime, time, timedelta
from itertools import product

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine

from run_app.adapters.claude_fake import GeneratedProposer
from run_app.adapters.db import SqlPlanBuildStore, SqlPlanStore, SqlWeeklyReviewStore
from run_app.adjustments import added_failures, hand_move
from run_app.api.weekly_review import weekly_review_manager
from run_app.app import build_app
from run_app.carry import KEY_RUNS, carry_change, lost_runs
from run_app.disruptions import REDUCED_RUN, apply_rules, inside, originals, restore_changes
from run_app.errors import (
    ClaudeNotLoggedInError,
    ClaudeUnavailableError,
    InvalidProposalError,
    NextWeekNotFoundError,
    NextWeekNotWaitingError,
    PlanChangedError,
)
from run_app.guardrail_limits import weekly_aims
from run_app.guardrails import HARD_RUNS, check, session_minutes
from run_app.lifting import FULL_GYM, suggest
from run_app.managers.baseline import BaselineManager
from run_app.managers.pace_zones import PaceZoneManager
from run_app.managers.plans import NOT_LOGGED_IN, HardInputs, PlanManager
from run_app.managers.settings import SettingsManager
from run_app.managers.weekly_review import (
    CHANGED_SINCE,
    EXPIRED,
    FIRST_WEEK,
    KEPT,
    NO_BASELINE,
    NO_VALID_WEEK,
    NO_VALID_WINDOW,
    NOTHING_ENTERS,
    PLAN_CHANGED,
    RAN_OUT,
    ROLLED,
    ROLLED_BY_CLAUDE,
    TREND_ONLY,
    UNEXPECTED,
    WeeklyReviewManager,
)
from run_app.models import (
    Activity,
    ActivityType,
    AdjustedSession,
    Adjustment,
    AdjustmentKind,
    AdjustmentStatus,
    BaselineCorrections,
    BaselineValues,
    BodyPart,
    BuildState,
    Disruption,
    DisruptionMode,
    DistanceUnit,
    Event,
    FitnessTrend,
    Guardrail,
    GuardrailContext,
    HandMark,
    HomeGym,
    NextWeek,
    NextWeekChange,
    NextWeekStatus,
    Niggle,
    PaceZones,
    Plan,
    PlanKind,
    PlanState,
    Proposal,
    ProposalRequest,
    Result,
    RunSession,
    RunType,
    SessionState,
    Side,
    TrendWeek,
    TriggerFacts,
    TriggerKind,
    Weekday,
    WeeklyTemplate,
)
from run_app.niggles import apply_niggles, breaks, from_today
from run_app.pace_zones import pace_zones
from run_app.plan import (
    MAINTENANCE_WEEKS,
    MAX_TRIES,
    maintenance_weeks,
    merged,
    split_at,
    week_count,
    week_of,
    with_tune_ups,
)
from run_app.steps import scale_steps
from run_app.weekly_review import (
    RolledPlan,
    WeekScore,
    WindowProposal,
    WindowRequest,
    entering_weeks,
    next_review,
    review_key,
    reviewed_monday,
    roll_by,
    roll_failures,
    rolled,
    week_score,
)
from tests.fakes import (
    FakeActivityLookup,
    FakeAnsweringProposer,
    FakeDisruptions,
    FakeDuringWindowProposer,
    FakeNiggles,
    FakePlanBuildStore,
    FakePlanStore,
    FakeProposer,
    FakeResultStore,
    FakeSettingsStore,
    FakeStaleWeeklyReviewStore,
    FakeWeeklyReviewStore,
    FakeWindowProposer,
)
from tests.plans import (
    GEAR,
    HALF,
    MAINTENANCE_TEMPLATE,
    MILE_M,
    RACE_A,
    RACE_B,
    STARTS_ON,
    TEMPLATE,
    ZONES,
    active,
    allowed,
    day,
    design_plan,
    maintenance_context,
    maintenance_plan,
    run,
)


def _at(on: date, hour: int, minute: int = 0) -> datetime:
    return datetime.combine(on, time(hour, minute))


@pytest.mark.parametrize(
    ("local_now", "monday"),
    [
        # Sunday of week 2: 19:59 reviews week 1, and 20:00 week 2.
        (_at(day(2, 6), 19, 59), day(1, 0)),
        (_at(day(2, 6), 20), day(2, 0)),
        # Monday 00:00 and Saturday 23:59 of week 3 still review week 2.
        (_at(day(3, 0), 0), day(2, 0)),
        (_at(day(3, 5), 23, 59), day(2, 0)),
        # After downtime, on Tuesday of week 6: the latest Sunday only.
        (_at(day(6, 1), 9), day(5, 0)),
        # Sunday 2027-03-14, the day that clocks change in the US: local time has no offset.
        (_at(date(2027, 3, 14), 20), date(2027, 3, 8)),
        (_at(date(2027, 3, 15), 1, 30), date(2027, 3, 8)),
    ],
)
def test_the_review_is_of_the_week_of_the_latest_sunday_at_8_pm(
    local_now: datetime, monday: date
) -> None:
    assert reviewed_monday(local_now) == monday


def test_the_next_review_is_the_next_sunday_at_8_pm() -> None:
    assert next_review(_at(day(2, 6), 19, 59)) == _at(day(2, 6), 20)
    assert next_review(_at(day(2, 6), 20)) == _at(day(3, 6), 20)
    assert next_review(_at(day(3, 0), 0)) == _at(day(3, 6), 20)


def test_the_key_of_a_review_is_its_week_s_monday() -> None:
    assert review_key(day(2, 0)) == "review:2026-12-14"


def _event_plan(detail_through: int | None) -> Plan:
    """The design plan of 16 weeks, active, with its detail window to `detail_through`."""
    return replace(active(design_plan()), detail_through=detail_through)


@pytest.mark.parametrize(
    ("detail_through", "week", "weeks"),
    [
        # A new plan's window ends at week 2. The review of week 1 enters week 3.
        (None, 1, [3]),
        (3, 2, [4]),
        # After a failed review, two weeks enter.
        (3, 3, [4, 5]),
        # After downtime, the weeks after the reviewed week, never weeks that have passed.
        (2, 6, [7, 8]),
        # Near the event, only the event week enters, and then none.
        (15, 15, [16]),
        (16, 15, []),
        (16, 16, []),
        # The plan has not started: week 0 of a plan that starts next Monday.
        (None, 0, []),
    ],
)
def test_the_weeks_after_the_window_enter_it_up_to_2_weeks_after_the_review(
    detail_through: int | None, week: int, weeks: list[int]
) -> None:
    assert list(entering_weeks(_event_plan(detail_through), week)) == weeks


def test_a_plan_that_starts_next_monday_has_no_week_to_review_yet() -> None:
    plan = replace(_event_plan(None), starts_on=day(3, 0))
    monday = reviewed_monday(_at(day(2, 6), 20, 5))

    assert week_of(plan.starts_on, monday) == 0
    assert list(entering_weeks(plan, week_of(plan.starts_on, monday))) == []
    # The manager skips a plan that has not started before it rolls one.
    assert roll_by(plan, monday) == -1


def test_no_week_enters_the_window_of_a_maintenance_plan() -> None:
    plan = replace(active(maintenance_plan()), event=None)

    assert list(entering_weeks(plan, 1)) == []
    assert list(entering_weeks(plan, 3)) == []


def _run(garmin_id: int, at: datetime, miles: float | None) -> Activity:
    meters = None if miles is None else miles * MILE_M
    return Activity(garmin_id, ActivityType.RUN, "Run", at, at.replace(tzinfo=UTC), 1800, meters)


def test_the_score_counts_the_sessions_completed_and_every_run_of_the_week() -> None:
    plan = active(design_plan())
    states = {
        day(1, 1): SessionState.COMPLETED,
        day(1, 2): SessionState.PARTIAL,
        day(1, 3): SessionState.MISSED,
    }
    plan = replace(
        plan,
        sessions=tuple(replace(s, state=states.get(s.on, s.state)) for s in plan.sessions),
        lifts=(replace(plan.lifts[0], state=SessionState.COMPLETED), *plan.lifts[1:]),
    )
    # A skipped run and lift, of a sick day for example, count neither as planned nor as missed.
    skipped = SessionState.SKIPPED
    plan = replace(
        plan,
        sessions=(*plan.sessions, replace(plan.sessions[0], on=day(1, 4), state=skipped, id=90)),
        lifts=(*plan.lifts, replace(plan.lifts[1], on=day(1, 2), state=skipped, id=91)),
    )
    activities = [
        _run(1, _at(day(1, 1), 7), 5),
        _run(2, _at(day(1, 2), 7), 3),
        # An unplanned run on Friday, and a late run on Sunday night.
        _run(3, _at(day(1, 4), 7), 2),
        _run(4, _at(day(1, 6), 23, 30), 1.5),
        # A run with no distance, a strength activity, and runs of other weeks.
        _run(5, _at(day(1, 5), 7), None),
        replace(_run(6, _at(day(1, 0), 18), 4), type=ActivityType.STRENGTH),
        _run(7, _at(day(2, 0), 0, 10), 6),
        _run(8, _at(day(0, 6), 21), 6),
    ]

    score = week_score(plan, day(1, 0), activities)

    # Week 1 has 5 runs of 26 mi and 2 lifts. A partial run is not completed.
    assert replace(score, planned_m=0, done_m=0) == WeekScore(1, day(1, 0), 7, 2, 0, 0)
    assert score.planned_m == pytest.approx(26 * MILE_M)
    assert score.done_m == pytest.approx(11.5 * MILE_M)
    # A carried run counts in the week in which it is run, not in the week that it comes from.
    carried = replace(plan.sessions[0], distance_m=12 * MILE_M, carried_from=day(0, 6))
    with_carried = replace(plan, sessions=(carried, *plan.sessions[1:]))
    more = week_score(with_carried, day(1, 0), activities)
    assert more.planned_m - score.planned_m == pytest.approx(
        carried.distance_m - plan.sessions[0].distance_m
    )
    # Week 3 has only its skeleton row.
    assert week_score(plan, day(3, 0), activities) == WeekScore(3, day(3, 0), 0, 0, 0, 0)
    # The event has no session, but its run counts as done, so it counts as planned too.
    assert week_score(plan, day(16, 0), []).planned_m == pytest.approx(21_097.5)


def test_a_maintenance_plan_rolls_by_the_weeks_before_the_reviewed_week() -> None:
    plan = replace(active(maintenance_plan()), event=None)

    assert [roll_by(plan, day(n, 0)) for n in (1, 2, 3, 5)] == [0, 1, 2, 4]
    assert roll_by(plan, STARTS_ON) == 0


def _maintenance(proposal: Proposal, target_mi: float = 24, baseline_mi: float = 24) -> Plan:
    """The proposal as the active maintenance plan, with session ids."""
    plan = active(proposal)
    return replace(
        plan,
        kind=PlanKind.MAINTENANCE,
        event=None,
        baseline_weekly_m=baseline_mi * MILE_M,
        weekly_target_m=target_mi * MILE_M,
    )


def test_a_roll_by_one_week_keeps_3_weeks_and_copies_the_last_at_its_aim() -> None:
    plan = _maintenance(maintenance_plan(), target_mi=26)
    # Week 4 has a manual link, a completed lift with a hand mark, and a missed run.
    run = _run(9, _at(day(4, 1), 7), 5)
    mark = HandMark(40, datetime(2027, 1, 1, 12, tzinfo=UTC))
    done = {day(4, 1): (SessionState.COMPLETED, run), day(4, 2): (SessionState.MISSED, None)}
    plan = replace(
        plan,
        sessions=tuple(
            replace(s, state=done[s.on][0], activity=done[s.on][1], manual_link=True)
            if s.on in done
            else s
            for s in plan.sessions
        ),
        lifts=tuple(
            replace(lift, state=SessionState.COMPLETED, mark=mark) if lift.on == day(4, 1) else lift
            for lift in plan.lifts
        ),
    )

    roll = rolled(plan, 1, MAINTENANCE_TEMPLATE, ZONES)

    assert roll is not None
    assert roll.starts_on == day(2, 0)
    assert roll.baseline_m == 24 * MILE_M
    assert [w.number for w in (*roll.kept.weeks, *roll.added.weeks)] == [1, 2, 3, 4]
    # Weeks 1 to 3 are old weeks 2 to 4, with their dates, distances, states, links and ids.
    old = [s for s in plan.sessions if s.on >= day(2, 0)]
    assert roll.kept.sessions == tuple(old)
    assert roll.kept.lifts == tuple(lift for lift in plan.lifts if lift.on >= day(2, 0))
    assert [w.volume_m for w in roll.kept.weeks] == [w.volume_m for w in plan.weeks[1:]]
    # The new week 4 is old week 4, 7 days later, at its aim: 24 mi + 10%, up to the 26 mi target.
    aim = weekly_aims(24 * MILE_M, 26 * MILE_M, [(n, 24 * MILE_M) for n in (1, 2, 3)] + [(4, 0)], 4)
    assert aim[4] == pytest.approx(26 * MILE_M)
    source = [s for s in plan.sessions if week_of(STARTS_ON, s.on) == 4]
    assert [(s.on, s.run_type, s.description) for s in roll.added.sessions] == [
        (s.on + timedelta(weeks=1), s.run_type, s.description) for s in source
    ]
    assert [s.distance_m for s in roll.added.sessions] == pytest.approx(
        [s.distance_m * 26 / 24 for s in source]
    )
    (week,) = roll.added.weeks
    assert (week.number, week.starts_on, week.volume_m) == (4, day(5, 0), pytest.approx(aim[4]))
    assert week.long_run_m / week.volume_m == pytest.approx(7.5 / 24)
    # Nothing of the old week's links, states, marks or ids is copied.
    assert {(s.id, s.state, s.activity, s.manual_link) for s in roll.added.sessions} == {
        (None, SessionState.PLANNED, None, False)
    }
    assert [(lift.on, lift.exercises) for lift in roll.added.lifts] == [
        (lift.on + timedelta(weeks=1), lift.exercises)
        for lift in plan.lifts
        if week_of(STARTS_ON, lift.on) == 4
    ]
    assert {(lift.id, lift.state, lift.mark) for lift in roll.added.lifts} == {
        (None, SessionState.PLANNED, None)
    }
    assert roll_failures(roll, maintenance_context(target_mi=26)) == ()


@pytest.mark.parametrize("by", [2, 3])
def test_a_roll_by_more_weeks_adds_as_many_and_each_passes(by: int) -> None:
    roll = rolled(_maintenance(maintenance_plan(), target_mi=30), by, MAINTENANCE_TEMPLATE, ZONES)

    assert roll is not None
    assert roll.starts_on == day(1 + by, 0)
    assert [w.number for w in roll.added.weeks] == list(range(5 - by, 5))
    # Each added week grows 10% on the week before, toward the 30 mi target.
    volumes = [w.volume_m / MILE_M for w in roll.added.weeks]
    assert volumes == pytest.approx([min(24 * 1.1**n, 30) for n in range(1, by + 1)])
    assert roll_failures(roll, maintenance_context(target_mi=30)) == ()


def test_a_roll_folds_the_dropped_weeks_into_the_baseline() -> None:
    plan = _maintenance(maintenance_plan((26, 24, 24, 24)), target_mi=26, baseline_mi=20)

    roll = rolled(plan, 2, MAINTENANCE_TEMPLATE, ZONES)

    assert roll is not None
    assert roll.baseline_m == pytest.approx(26 * MILE_M)
    # Week 1 of the rolled plan, old week 3, would be 18% above a baseline of 20 mi.
    assert roll_failures(roll, maintenance_context(target_mi=26)) == ()


def test_a_long_run_at_its_session_length_stays_at_it() -> None:
    # The 7.5 mi long run takes 80 min at the slow end of the easy zone: the most for it.
    slow = next(z.slow_s_per_km for z in ZONES.zones if z.name == "easy")
    template = replace(
        MAINTENANCE_TEMPLATE, max_long_run_min=round(7.5 * MILE_M / 1000 * slow / 60)
    )
    plan = _maintenance(maintenance_plan(), target_mi=26)

    roll = rolled(plan, 1, template, ZONES)

    assert roll is not None
    longest = template.max_long_run_min * 60 / slow * 1000
    (long_run,) = [s for s in roll.added.sessions if s.run_type is RunType.LONG]
    assert long_run.distance_m == pytest.approx(longest)


def test_a_copy_that_another_template_no_longer_allows_breaks_a_guardrail() -> None:
    plan = _maintenance(maintenance_plan())
    run_days = (MAINTENANCE_TEMPLATE.run_days - {Weekday.TUESDAY}) | {Weekday.MONDAY}
    context = replace(
        maintenance_context(), template=replace(MAINTENANCE_TEMPLATE, run_days=run_days)
    )

    roll = rolled(plan, 1, context.template, ZONES)

    assert roll is not None
    # Code copies Tuesday's run, so Claude must give the week.
    assert [(f.guardrail, f.week) for f in roll_failures(roll, context)] == [
        (Guardrail.RUN_DAYS, 4)
    ]


@pytest.mark.parametrize("forced", [False, True], ids=["week 2 is plain", "no other week"])
def test_a_roll_never_repeats_a_carried_run(*, forced: bool) -> None:
    """The long run of week 3 is run on Tuesday of week 4, in place of its easy run."""
    plan = _maintenance(maintenance_plan())
    lost, target = day(3, 6), day(4, 1)
    long_run = next(s for s in plan.sessions if s.on == lost)
    easy = next(s for s in plan.sessions if s.on == target)
    carried = replace(long_run, id=easy.id, on=target, carried_from=lost)
    plan = replace(plan, sessions=tuple(carried if s == easy else s for s in plan.sessions))
    range_ = Disruption(day(2, 0) if forced else lost, lost, DisruptionMode.OFF)

    roll = rolled(
        plan, 1, MAINTENANCE_TEMPLATE, ZONES, disruptions=(range_,), easy={easy.id or 0: easy}
    )

    assert roll is not None
    # The new week has the easy run on its Tuesday, and one long run, on Sunday.
    assert [(s.on, s.run_type) for s in roll.added.sessions if s.on == day(5, 1)] == [
        (day(5, 1), RunType.EASY)
    ]
    assert [s.on for s in roll.added.sessions if s.run_type is RunType.LONG] == [day(5, 6)]
    assert {s.carried_from for s in roll.added.sessions} == {None}
    # The week that is kept still has the carried run.
    assert carried in roll.kept.sessions


def _moved(plan: Plan, moves: dict[date, date]) -> Plan:
    """The plan with the sessions of the days in `moves` on their new days, as by hand."""
    return replace(
        plan,
        sessions=tuple(replace(s, on=moves.get(s.on, s.on)) for s in plan.sessions),
        lifts=tuple(replace(s, on=moves.get(s.on, s.on)) for s in plan.lifts),
    )


def _ids(plan: Plan, days: Collection[date]) -> frozenset[int]:
    return frozenset(s.id for s in (*plan.sessions, *plan.lifts) if s.on in days and s.id)


@pytest.mark.parametrize(
    ("moved_from", "moved_to", "guardrail"),
    [
        pytest.param(day(4, 3), day(4, 4), Guardrail.RUN_DAYS, id="easy run to Friday"),
        pytest.param(day(4, 6), day(4, 0), Guardrail.RUN_DAYS, id="long run to Monday"),
        pytest.param(day(4, 1), day(4, 0), Guardrail.LIFTING_DAYS, id="lift to Monday"),
    ],
)
def test_a_roll_puts_the_copy_of_a_session_moved_by_hand_back_on_the_template(
    moved_from: date, moved_to: date, guardrail: Guardrail
) -> None:
    plan = _moved(_maintenance(maintenance_plan()), {moved_from: moved_to})
    moved = _ids(plan, {moved_to})
    week3 = _maintenance(maintenance_plan())

    roll = rolled(plan, 1, MAINTENANCE_TEMPLATE, ZONES, moved)

    assert roll is not None
    # The added week sits on the days of the template, as week 3 does.
    assert [(s.on.weekday(), s.run_type) for s in roll.added.sessions] == [
        (s.on.weekday(), s.run_type) for s in week3.sessions if week_of(STARTS_ON, s.on) == 3
    ]
    assert [lift.on.weekday() for lift in roll.added.lifts] == [
        lift.on.weekday() for lift in week3.lifts if week_of(STARTS_ON, lift.on) == 3
    ]
    assert roll_failures(roll, maintenance_context()) == ()
    # A session that the log does not hold as moved by hand is copied as it is.
    copy = rolled(plan, 1, MAINTENANCE_TEMPLATE, ZONES)
    assert copy is not None
    assert {f.guardrail for f in roll_failures(copy, maintenance_context())} >= {guardrail}


def test_a_copy_moved_by_hand_stays_when_no_day_of_the_template_is_free() -> None:
    # Thursday's run went to Friday, and another run took Thursday: no run day is free.
    plan = _moved(_maintenance(maintenance_plan()), {day(4, 3): day(4, 4)})
    plan = replace(plan, sessions=(*plan.sessions, run(day(4, 3), RunType.EASY, 2)))

    roll = rolled(plan, 1, MAINTENANCE_TEMPLATE, ZONES, _ids(plan, {day(4, 4)}))

    assert roll is not None
    assert day(5, 4) in {s.on for s in roll.added.sessions}
    assert Guardrail.RUN_DAYS in {f.guardrail for f in roll_failures(roll, maintenance_context())}


def test_a_plan_rolls_by_0_to_3_weeks_and_not_once_every_week_has_passed() -> None:
    plan = _maintenance(maintenance_plan())

    none = rolled(plan, 0, MAINTENANCE_TEMPLATE, ZONES)
    assert none is not None
    assert (none.kept.weeks, none.added) == (plan.weeks, Proposal((), ()))
    assert rolled(plan, MAINTENANCE_WEEKS, MAINTENANCE_TEMPLATE, ZONES) is None
    assert rolled(replace(plan, weekly_target_m=None), 1, MAINTENANCE_TEMPLATE, ZONES) is None


SEED_TEMPLATE = WeeklyTemplate(
    run_days=frozenset({Weekday.MONDAY, Weekday.WEDNESDAY, Weekday.FRIDAY, Weekday.SATURDAY}),
    long_run_day=Weekday.SATURDAY,
    lifting_days=frozenset(),
    max_session_min=75,
    max_long_run_min=150,
)
"""The weekly template of the end-to-end seeds."""
SEED_ZONES = pace_zones(Result(5000, 1200, date(2026, 11, 1), "Park 5K"))
"""The pace zones of a 5K in 20:00, as the end-to-end seeds save it."""


def _built(
    template: WeeklyTemplate, zones: PaceZones, baseline_mi: float, target_mi: float
) -> tuple[Plan, GuardrailContext]:
    """The fake's maintenance plan, active, and its context."""
    exercises = tuple(suggest(GEAR))
    baseline = BaselineValues(baseline_mi * MILE_M, 5, 10 * MILE_M, 372.8)
    request = ProposalRequest(
        None,
        STARTS_ON,
        MAINTENANCE_WEEKS,
        DistanceUnit.MILES,
        baseline,
        zones,
        template,
        exercises=exercises,
        weekly_target_m=target_mi * MILE_M,
    )
    context = GuardrailContext(
        None,
        STARTS_ON,
        template,
        baseline_mi * MILE_M,
        zones,
        allowed(GEAR),
        gym_exercises=allowed(FULL_GYM),
        weekly_target_m=target_mi * MILE_M,
    )
    plan = _maintenance(GeneratedProposer().propose(request), target_mi, baseline_mi)
    return plan, context


@pytest.mark.parametrize(
    ("template", "zones"), [(MAINTENANCE_TEMPLATE, ZONES), (SEED_TEMPLATE, SEED_ZONES)]
)
def test_every_roll_of_a_plan_that_passes_adds_no_failure(
    template: WeeklyTemplate, zones: PaceZones
) -> None:
    rolls = 0
    # Targets below, at and above the volume, and a low baseline as after a recovery block.
    for baseline_mi, share in product((10, 18, 25, 35), (0.8, 1, 1.3, 2.5)):
        plan, context = _built(template, zones, baseline_mi, baseline_mi * share)
        if check(Proposal(plan.weeks, plan.sessions, plan.lifts), context):
            continue
        for by in (1, 2, 3):
            roll = rolled(plan, by, template, zones)
            assert roll is not None
            assert roll_failures(roll, context) == (), (baseline_mi, share, by)
            rolls += 1
    assert rolls >= 39


def test_a_plan_at_the_template_s_capacity_rolls_every_week() -> None:
    """A 62.5 mi target that the template cannot hold: the weeks stop at what it holds, and the
    aim of a new week comes from the volumes, so each roll passes with no call."""
    plan, context = _built(MAINTENANCE_TEMPLATE, ZONES, 25, 62.5)
    for _ in range(6):
        roll = rolled(plan, 1, MAINTENANCE_TEMPLATE, ZONES)
        assert roll is not None
        assert roll_failures(roll, context) == ()
        whole = merged(roll.kept, roll.added)
        plan = replace(
            plan,
            starts_on=roll.starts_on,
            baseline_weekly_m=roll.baseline_m,
            weeks=whole.weeks,
            sessions=whole.sessions,
            lifts=whole.lifts,
        )


def test_the_e2e_seed_s_plan_rolls_with_no_call() -> None:
    """The end-to-end maintenance seed: the fake's plan for a 25 mi target from last Monday."""
    plan, context = _built(SEED_TEMPLATE, SEED_ZONES, 20, 25)
    assert check(Proposal(plan.weeks, plan.sessions, plan.lifts), context) == []

    roll = rolled(plan, 1, SEED_TEMPLATE, SEED_ZONES)

    assert roll is not None
    assert roll_failures(roll, context) == ()


def test_a_kept_week_below_its_aim_still_rolls() -> None:
    """Week 4 of a ramp toward 30 mi holds 92% of its aim. The new week's aim comes from the
    volumes, so it is no more than 10% above the highest week."""
    plan, context = _built(MAINTENANCE_TEMPLATE, ZONES, 18, 30)
    low = tuple(
        replace(s, distance_m=s.distance_m * 0.92, steps=scale_steps(s.steps, 0.92))
        if week_of(STARTS_ON, s.on) == 4
        else s
        for s in plan.sessions
    )
    weeks = maintenance_weeks(STARTS_ON, range(1, 5), low, plan.lifts)
    plan = replace(plan, weeks=weeks, sessions=low)
    assert check(Proposal(weeks, low, plan.lifts), context) == []

    roll = rolled(plan, 1, MAINTENANCE_TEMPLATE, ZONES)

    assert roll is not None
    assert roll_failures(roll, context) == ()


def _event_plan_built(
    event: Event, template: WeeklyTemplate, zones: PaceZones
) -> tuple[Plan, ProposalRequest, GuardrailContext]:
    """The fake's plan for the event from `STARTS_ON`, approved with its tune-up races, the
    request of its runner, and its context."""
    exercises = tuple(suggest(GEAR)) if template.lifting_days else ()
    runner = ProposalRequest(
        event,
        STARTS_ON,
        week_count(STARTS_ON, event.run_on),
        DistanceUnit.MILES,
        BaselineValues(24 * MILE_M, 5, 10 * MILE_M, 372.8),
        zones,
        template,
        exercises=exercises,
    )
    proposal = with_tune_ups(GeneratedProposer().propose(runner), event, STARTS_ON, 1)
    context = GuardrailContext(
        event,
        STARTS_ON,
        template,
        24 * MILE_M,
        zones,
        frozenset(e.key for e in exercises),
        gym_exercises=allowed(FULL_GYM),
    )
    assert check(proposal, context) == []
    return replace(active(proposal), event=event), runner, context


def _entered(plan: Plan, answer: WindowProposal, weeks: tuple[int, ...]) -> Proposal:
    """The plan with the answer in the entering weeks: the tune-up races of those weeks stay."""
    kept, rest = split_at(plan, weeks[0])
    sessions = tuple(sorted((*rest.sessions, *answer.sessions), key=lambda s: s.on))
    return merged(kept, Proposal(rest.weeks, sessions, (*rest.lifts, *answer.lifts)))


def _window(
    plan: Plan, weeks: tuple[int, ...], context: GuardrailContext
) -> tuple[GuardrailContext, Proposal]:
    """The context of the review that enters `weeks`, from the week before them, and the plan."""
    review = replace(context, detail_through=weeks[-1], first_week=weeks[0] - 1)
    return review, Proposal(plan.weeks, plan.sessions, plan.lifts)


def _score(week: int) -> WeekScore:
    return WeekScore(week, day(week, 0), 0, 0, 0, 0)


@pytest.mark.parametrize(
    ("event", "template", "zones"),
    [
        pytest.param(HALF, TEMPLATE, ZONES, id="half on Sunday"),
        pytest.param(
            Event("Fall 10K", 10_000, day(10, 5), 2700), TEMPLATE, ZONES, id="10K on Saturday"
        ),
        pytest.param(Event("Monday 5K", 5000, day(8, 0), 1200), TEMPLATE, ZONES, id="5K on Monday"),
        pytest.param(replace(HALF, tune_ups=(RACE_A, RACE_B)), TEMPLATE, ZONES, id="tune-up races"),
        # Lifts on the days before the threshold run and the long run are light.
        pytest.param(
            HALF,
            replace(TEMPLATE, lifting_days=frozenset({Weekday.WEDNESDAY, Weekday.SATURDAY})),
            ZONES,
            id="light lifts",
        ),
        pytest.param(replace(HALF, run_on=day(10, 6)), SEED_TEMPLATE, SEED_ZONES, id="e2e seed"),
    ],
)
def test_each_review_of_the_fake_s_plan_fills_its_entering_weeks_with_no_failure(
    event: Event, template: WeeklyTemplate, zones: PaceZones
) -> None:
    """Review after review, the fake fills the weeks that enter the window up to the event week,
    taper weeks and race weeks included, as the skeleton says."""
    plan, runner, context = _event_plan_built(event, template, zones)
    last = week_count(STARTS_ON, event.run_on)

    for week in range(1, last):
        weeks = tuple(entering_weeks(plan, week))
        if not weeks:
            continue
        request = WindowRequest(runner, plan, weeks, _score(week))
        answer = GeneratedProposer().propose_window(request)

        assert {week_of(STARTS_ON, s.on) for s in (*answer.sessions, *answer.lifts)} <= set(weeks)
        after = _entered(plan, answer, weeks)
        review, before = _window(plan, weeks, context)
        assert added_failures(before, after, review) == (), (week, weeks)
        plan = replace(plan, sessions=after.sessions, lifts=after.lifts, detail_through=weeks[-1])

    assert plan.detail_through == last
    assert (
        check(
            Proposal(plan.weeks, plan.sessions, plan.lifts), replace(context, detail_through=last)
        )
        == []
    )
    # The event week: easy runs before the event day only, and no lift on or after it.
    event_week = [s for s in (*plan.sessions, *plan.lifts) if week_of(STARTS_ON, s.on) == last]
    assert all(s.on < event.run_on for s in event_week)


def test_the_fake_s_first_retry_try_breaks_only_the_run_days() -> None:
    plan, runner, context = _event_plan_built(HALF, TEMPLATE, ZONES)
    request = WindowRequest(runner, plan, (3,), _score(1))
    proposer = GeneratedProposer(retry=True)

    first = proposer.propose_window(request)

    review, before = _window(plan, (3,), context)
    failures = added_failures(before, _entered(plan, first, (3,)), review)
    assert [(f.guardrail, f.week) for f in failures] == [(Guardrail.RUN_DAYS, 3)]
    second = proposer.propose_window(replace(request, previous=first, failures=failures))
    assert added_failures(before, _entered(plan, second, (3,)), review) == ()
    assert second.reason == "Added the sessions of week 3: 5 runs and 2 lifting sessions."


def test_the_review_refuses_a_long_run_or_a_hard_run_the_day_before_the_event() -> None:
    """The event week of the half on Sunday: a long run on Thursday, or intervals on Saturday,
    is a failed try."""
    plan, runner, context = _event_plan_built(HALF, TEMPLATE, ZONES)
    plan = replace(plan, detail_through=15)
    answer = GeneratedProposer().propose_window(WindowRequest(runner, plan, (16,), _score(14)))
    review, before = _window(plan, (16,), context)
    assert added_failures(before, _entered(plan, answer, (16,)), review) == ()

    for run_type, weekday, guardrail in [
        (RunType.LONG, 3, Guardrail.LONG_RUN_DAY),
        (RunType.INTERVAL, 5, Guardrail.HARD_DAYS),
    ]:
        broken = replace(
            answer,
            sessions=tuple(
                replace(s, run_type=run_type) if s.on == day(16, weekday) else s
                for s in answer.sessions
            ),
        )
        failures = added_failures(before, _entered(plan, broken, (16,)), review)
        assert [f.guardrail for f in failures] == [guardrail]


# The manager: when the review runs.

NOW = datetime(2026, 12, 20, 20, 5, tzinfo=UTC)
HALF_RESULT = Result(21_097.5, 6300, date(2026, 11, 1), "Half")
SUNDAY_2 = _at(date(2026, 12, 20), 20, 5)
"""Sunday 20:05 of week 2, local time."""
Stores = tuple[
    SqlPlanBuildStore | FakePlanBuildStore,
    SqlPlanStore | FakePlanStore,
    SqlWeeklyReviewStore | FakeWeeklyReviewStore,
]


def _stores(engine: Engine | None) -> Stores:
    """The database's stores on `engine`, else the fakes."""
    if engine is not None:
        return SqlPlanBuildStore(engine), SqlPlanStore(engine), SqlWeeklyReviewStore(engine)
    builds = FakePlanBuildStore()
    plans = FakePlanStore(builds)
    return builds, plans, FakeWeeklyReviewStore(plans)


def _stored(stores: Stores, plan: Plan) -> Plan:
    """The plan, built and approved in the stores, as the active plan."""
    builds, plans, _ = stores
    if plan.event is not None:
        build = builds.start(plan.event, NOW)
    else:
        build = builds.start_maintenance(plan.weekly_target_m or 0, None, NOW)
    builds.finish(build.id, BuildState.READY, NOW)
    proposal = Proposal(plan.weeks, plan.sessions, plan.lifts)
    pending = plans.add_pending(
        build.id,
        proposal,
        plan.starts_on,
        plan.baseline_weekly_m,
        NOW,
        detail_through=plan.detail_through,
    )
    return plans.approve(pending.id, NOW, proposal)


class Weekly:
    """A weekly review over the stores, with the runner's settings of the plan's build: the
    template, the home gym, the baseline and the result of the pace zones."""

    def __init__(  # noqa: PLR0913 - the stores, then the runner and the answers by keyword
        self,
        stores: Stores,
        *,
        template: WeeklyTemplate = TEMPLATE,
        result: Result | None = HALF_RESULT,
        windows: Sequence[WindowProposal | Exception] = (),
        proposals: Sequence[Proposal | Exception] = (),
        activities: Sequence[Activity] = (),
        local_now: datetime = SUNDAY_2,
    ) -> None:
        self.builds, self.plans, self.store = stores
        self.window = FakeWindowProposer(*windows)
        self.proposer = FakeProposer(*proposals)
        self.settings = FakeSettingsStore()
        self.settings.template = template
        self.settings.home_gym = HomeGym(GEAR, ())
        self.settings.baseline = BaselineCorrections(24 * MILE_M, 5, 10 * MILE_M, 372.8)
        self.results = FakeResultStore(*([] if result is None else [result]))
        self.activities = FakeActivityLookup(*activities)
        self.local_now = local_now
        self.disruptions = FakeDisruptions()
        self.niggles = FakeNiggles()
        self.trend: FakeTrend = FakeTrend()
        self.manager = self.restart()

    def restart(self) -> WeeklyReviewManager:
        """A new manager on the same stores, as after a restart of the app."""

        def today() -> date:
            return self.local_now.date()

        baseline = BaselineManager(FakeActivityLookup(), self.settings, today)
        zones = PaceZoneManager(self.results, FakeActivityLookup(), today, lambda: NOW, self.store)
        self.zones = zones
        settings = SettingsManager(self.settings)
        plans = PlanManager(
            GeneratedProposer(),
            self.plans,
            self.builds,
            baseline=baseline,
            zones=zones,
            settings=settings,
            today=today,
            now=lambda: NOW,
        )
        return WeeklyReviewManager(
            self.window,
            self.proposer,
            self.store,
            self.plans,
            builds=self.builds,
            activities=self.activities,
            baseline=baseline,
            zones=zones,
            settings=settings,
            restart=plans,
            local_now=lambda: self.local_now,
            now=lambda: NOW,
            disruptions=HardInputs(self.disruptions, today, self.niggles),
            trend=self.trend,
        )

    def review(self) -> None:
        """Review, and approve the next week proposal that the review makes."""
        self.manager.review()
        waiting = self.manager.waiting()
        if waiting is not None:
            self.manager.approve(waiting.adjustment_id)


def _half_plan() -> Plan:
    return _event_plan_built(HALF, TEMPLATE, ZONES)[0]


class FakeTrend:
    """The fitness trend that each review reads, None by default."""

    def __init__(self, trend: FitnessTrend | None = None) -> None:
        self.value = trend
        self.sundays: list[date] = []

    def trend(self, sunday: date) -> FitnessTrend | None:
        self.sundays.append(sunday)
        return self.value


class _Unread(FakeActivityLookup):
    def list(self, since: date | None = None) -> list[Activity]:
        raise AssertionError(since)


@pytest.mark.parametrize("sql", [True, False], ids=["sql", "fake"])
def test_the_review_runs_one_time_each_week_also_after_a_restart(
    migrated_engine: Engine, *, sql: bool
) -> None:
    stores = _stores(migrated_engine if sql else None)
    plan = _stored(stores, _half_plan())
    weekly = Weekly(stores, local_now=_at(day(2, 6), 20))

    weekly.review()
    weekly.review()

    (row,) = weekly.store.list()
    assert (row.trigger, row.trigger_on, row.plan_id) == (
        TriggerKind.WEEKLY_REVIEW,
        day(2, 6),
        plan.id,
    )
    # A new manager on the same database, up to the next Sunday 19:59: the week has its row,
    # so the review reads nothing more.
    weekly.local_now = _at(day(3, 6), 19, 59)
    weekly.activities = _Unread()
    weekly.restart().review()
    assert weekly.store.list() == (row,)
    weekly.activities = FakeActivityLookup()
    weekly.local_now = _at(day(3, 6), 20)
    weekly.restart().review()
    assert [r.trigger_on for r in weekly.store.list()] == [day(3, 6), day(2, 6)]


def test_of_two_reviews_of_one_week_only_the_one_that_stores_its_row_runs() -> None:
    builds = FakePlanBuildStore()
    plans = FakePlanStore(builds)
    stores = (builds, plans, FakeStaleWeeklyReviewStore(plans))
    _stored(stores, _half_plan())
    weekly = Weekly(stores)
    weekly.review()
    after = (weekly.store.list(), plans.active(), len(weekly.window.requests))

    weekly.restart().review()

    assert (weekly.store.list(), plans.active(), len(weekly.window.requests)) == after


@pytest.mark.parametrize(
    ("local_now", "sunday"),
    [
        # Down on Sunday evening: Wednesday's start reviews the week that ended.
        (_at(day(3, 2), 9), day(2, 6)),
        # Down for 3 weeks: one review, of the latest week.
        (_at(day(6, 1), 9), day(5, 6)),
    ],
)
def test_after_downtime_the_next_start_reviews_the_latest_week_once(
    local_now: datetime, sunday: date
) -> None:
    stores = _stores(None)
    _stored(stores, _half_plan())
    weekly = Weekly(stores, local_now=local_now)

    weekly.review()
    weekly.restart().review()

    assert [row.trigger_on for row in weekly.store.list()] == [sunday]


def _no_plan(_: Weekly, plans: FakePlanStore) -> None:
    plans.plans.clear()


def _recovery_block(_: Weekly, plans: FakePlanStore) -> None:
    plans.plans[0] = replace(plans.plans[0], kind=PlanKind.RECOVERY, event=None)


def _starts_next_monday(_: Weekly, plans: FakePlanStore) -> None:
    plans.plans[0] = replace(plans.plans[0], starts_on=day(3, 0))


def _no_zones(weekly: Weekly, _: FakePlanStore) -> None:
    weekly.results.results.clear()


def _building(weekly: Weekly, _: FakePlanStore) -> None:
    weekly.builds.start_maintenance(24 * MILE_M, None, NOW)


@pytest.mark.parametrize(
    "cause", [_no_plan, _recovery_block, _starts_next_monday, _no_zones, _building]
)
def test_the_review_waits_with_no_row_and_no_call(
    cause: Callable[[Weekly, FakePlanStore], None],
) -> None:
    builds = FakePlanBuildStore()
    plans = FakePlanStore(builds)
    stores = (builds, plans, FakeWeeklyReviewStore(plans))
    _stored(stores, _half_plan())
    weekly = Weekly(stores)
    cause(weekly, plans)

    weekly.review()

    assert (weekly.store.list(), weekly.window.requests, weekly.proposer.requests) == ((), [], [])
    # Only a plan that waits or a build that runs makes the review wait.
    assert weekly.manager.waiting_for_plan() is (cause is _building)
    # No review will run with no plan or with a recovery block, so there is no next one.
    no_review = cause in {_no_plan, _recovery_block}
    assert (weekly.manager.next_review_at() is None) is no_review


def test_a_review_that_waits_for_a_plan_runs_once_the_runner_decides() -> None:
    weekly = Weekly(_stores(None), local_now=_at(day(2, 6), 21))
    plan = _stored((weekly.builds, weekly.plans, weekly.store), _half_plan())
    build = weekly.builds.start(HALF, NOW)
    weekly.builds.finish(build.id, BuildState.READY, NOW)
    proposal = Proposal(plan.weeks, plan.sessions, plan.lifts)
    pending = weekly.plans.add_pending(build.id, proposal, STARTS_ON, plan.baseline_weekly_m, NOW)
    assert weekly.manager.next_review_at() == _at(day(3, 6), 20)

    weekly.review()

    assert weekly.store.list() == ()
    assert weekly.manager.waiting_for_plan()
    # Still waiting after the next Sunday, then rejected: one review, of the latest week.
    weekly.local_now = _at(day(3, 6), 21)
    weekly.review()
    weekly.plans.reject(pending.id)
    weekly.review()
    assert [row.trigger_on for row in weekly.store.list()] == [day(3, 6)]
    # A new plan that waits after the review does not hold it: the week has its review.
    weekly.plans.add_pending(build.id, proposal, STARTS_ON, plan.baseline_weekly_m, NOW)
    assert not weekly.manager.waiting_for_plan()


def test_the_row_holds_the_score_of_the_week() -> None:
    plan = _half_plan()
    runs = [
        _run(1, _at(day(2, 1), 7), 5),
        _run(2, _at(day(2, 3), 7), 3),
        _run(3, _at(day(3, 0), 7), 4),
    ]
    weekly = Weekly(_stores(None), activities=runs)
    _stored((weekly.builds, weekly.plans, weekly.store), plan)

    weekly.review()

    score = week_score(plan, day(2, 0), runs)
    (row,) = weekly.store.list()
    assert row.facts == TriggerFacts(
        score.planned_m, 8 * MILE_M, None, None, score.sessions, score.completed
    )
    assert score.done_m == pytest.approx(8 * MILE_M)


def test_a_review_running_at_a_restart_fails_and_its_week_is_not_reviewed_again() -> None:
    weekly = Weekly(_stores(None))
    plan = _stored((weekly.builds, weekly.plans, weekly.store), _half_plan())
    key = review_key(day(2, 0))
    assert weekly.store.open(TriggerKind.WEEKLY_REVIEW, key, plan.id, NOW) is not None

    weekly.store.abandon_running("The app restarted during the adjustment.")
    weekly.restart().review()

    (row,) = weekly.store.list()
    assert row.status is AdjustmentStatus.FAILED
    assert (weekly.window.requests, weekly.proposer.requests) == ([], [])


# The manager: an event plan's detail window.


def _answer(weeks: tuple[int, ...], plan: Plan | None = None) -> WindowProposal:
    """The fake's sessions for the weeks of the half marathon plan."""
    built, runner, _ = _event_plan_built(HALF, TEMPLATE, ZONES)
    request = WindowRequest(runner, plan or built, weeks, _score(weeks[0] - 2))
    return GeneratedProposer().propose_window(request)


def _new(active: Plan, plan: Plan) -> list[RunSession]:
    """The runs of the active plan that the plan before did not hold, with no id."""
    old = {s.id for s in plan.sessions}
    return [replace(s, id=None) for s in active.sessions if s.id not in old]


def _by_day(answer: WindowProposal) -> list[RunSession]:
    return sorted(answer.sessions, key=lambda s: s.on)


@pytest.mark.parametrize("sql", [True, False], ids=["sql", "fake"])
def test_the_review_proposes_the_2_weeks_that_follow_and_approval_adds_them(
    migrated_engine: Engine, *, sql: bool
) -> None:
    stores = _stores(migrated_engine if sql else None)
    plan = _stored(stores, _half_plan())
    answer = _answer((3, 4))
    weekly = Weekly(stores)
    logs: list[tuple[AdjustmentStatus, ...]] = []
    weekly.window = FakeDuringWindowProposer(
        lambda: logs.append(tuple(row.status for row in weekly.store.list())), answer
    )
    weekly.manager = weekly.restart()

    weekly.manager.review()

    # The row with the week's key was stored before the call.
    assert logs == [(AdjustmentStatus.RUNNING,)]
    assert [request.weeks for request in weekly.window.requests] == [(3, 4)]
    # Nothing changes until the runner approves.
    assert weekly.plans.active() == plan
    assert weekly.store.list()[0].status is AdjustmentStatus.PROPOSED
    waiting = weekly.manager.waiting()
    assert waiting is not None
    assert (waiting.starts_on, waiting.plan_id, waiting.reason) == (
        day(3, 0),
        plan.id,
        answer.reason,
    )
    assert waiting.change.detail_through == 4

    approved = weekly.manager.approve(waiting.adjustment_id)

    assert approved.status is NextWeekStatus.APPROVED
    assert weekly.manager.waiting() is None
    active = weekly.plans.active()
    assert active is not None
    assert (active.id, active.detail_through, weekly.plans.pending()) == (plan.id, 4, None)
    assert [s for s in active.sessions if s.on < day(3, 0)] == list(plan.sessions)
    assert _new(active, plan) == _by_day(answer)
    (row,) = weekly.store.list()
    assert (row.status, row.kind, row.tries, row.reason) == (
        AdjustmentStatus.APPLIED,
        AdjustmentKind.MINOR,
        1,
        answer.reason,
    )
    if sql:
        # The review's call counts with the plan builds' calls.
        assert SqlPlanBuildStore(migrated_engine).calls_since(NOW - timedelta(days=7)) == 1


def test_after_downtime_one_review_adds_the_2_weeks_after_the_latest_week() -> None:
    stores = _stores(None)
    plan = _stored(stores, _half_plan())
    answer = _answer((7, 8))
    weekly = Weekly(stores, windows=[answer], local_now=_at(day(7, 2), 9))

    weekly.review()

    assert [request.weeks for request in weekly.window.requests] == [(7, 8)]
    active = weekly.plans.active()
    assert active is not None
    assert active.detail_through == 8
    assert _new(active, plan) == _by_day(answer)
    assert [row.trigger_on for row in weekly.store.list()] == [day(6, 6)]


@pytest.mark.parametrize("sql", [True, False], ids=["sql", "fake"])
def test_a_week_that_a_rebuild_kept_does_not_stop_the_review(
    migrated_engine: Engine, *, sql: bool
) -> None:
    """Approved in week 3, a rebuild with the window of week 2 keeps week 3's sessions from the
    active plan. The next review adds weeks 4 and 5."""
    stores = _stores(migrated_engine if sql else None)
    week_3 = _answer((3,))
    plan = _half_plan()
    plan = _stored(stores, replace(plan, sessions=(*plan.sessions, *week_3.sessions)))
    answer = _answer((4, 5), replace(plan, detail_through=3))
    weekly = Weekly(stores, windows=[answer], local_now=_at(day(3, 6), 20))

    weekly.review()

    active = weekly.plans.active()
    assert active is not None
    assert (active.detail_through, weekly.store.list()[0].status) == (5, AdjustmentStatus.APPLIED)
    assert _new(active, plan) == _by_day(answer)


def _broken(answer: WindowProposal) -> WindowProposal:
    """The answer with its first run 3 times as long."""
    first, *rest = answer.sessions
    return replace(answer, sessions=(replace(first, distance_m=first.distance_m * 3), *rest))


@pytest.mark.parametrize("sql", [True, False], ids=["sql", "fake"])
@pytest.mark.parametrize(
    ("answers", "reason", "tries"),
    [
        (
            [
                InvalidProposalError("No reason."),
                _broken(_answer((3, 4))),
                _broken(_answer((3, 4))),
            ],
            NO_VALID_WINDOW,
            3,
        ),
        ([ClaudeUnavailableError("Claude is busy.")], "Claude is busy.", 1),
        ([ClaudeNotLoggedInError()], NOT_LOGGED_IN, 1),
        ([], UNEXPECTED, 0),
    ],
    ids=["3 invalid tries", "unavailable", "not logged in", "unexpected"],
)
def test_a_failed_review_leaves_the_plan_as_it_was_and_is_not_tried_again(
    migrated_engine: Engine,
    answers: list[WindowProposal | Exception],
    reason: str,
    tries: int,
    *,
    sql: bool,
) -> None:
    stores = _stores(migrated_engine if sql else None)
    plan = _stored(stores, _half_plan())
    weekly = Weekly(stores, windows=answers)

    weekly.review()
    weekly.restart().review()

    assert weekly.plans.active() == plan
    (row,) = weekly.store.list()
    assert (row.status, row.kind, row.reason, row.tries) == (
        AdjustmentStatus.FAILED,
        None,
        reason,
        tries,
    )
    # One call at most, also before an unexpected error, and none at the second review.
    assert len(weekly.window.requests) == max(tries, 1)
    if tries == MAX_TRIES:
        assert [t.number for t in row.failures] == [1, 2, 3]
        assert row.failures[0].failures[0].guardrail is Guardrail.PROPOSAL_SHAPE


def test_a_hard_day_across_the_first_entering_week_is_a_failed_try() -> None:
    """A threshold run on Sunday of week 2, the reviewed week, then Claude's threshold run on
    Monday of week 3: hard days in a row. The second answer passes."""
    plan = _half_plan()
    sunday = next(s for s in plan.sessions if s.on == day(2, 6))
    hard = replace(sunday, run_type=RunType.THRESHOLD)
    plan = replace(plan, sessions=tuple(hard if s is sunday else s for s in plan.sessions))
    answer = _answer((3, 4))
    first, *rest = _by_day(answer)
    monday = replace(first, on=day(3, 0), run_type=RunType.THRESHOLD)
    weekly = Weekly(_stores(None), windows=[replace(answer, sessions=(monday, *rest)), answer])
    _stored((weekly.builds, weekly.plans, weekly.store), plan)

    weekly.review()

    (row,) = weekly.store.list()
    assert (row.status, row.tries) == (AdjustmentStatus.APPLIED, 2)
    assert Guardrail.HARD_DAYS in {f.guardrail for f in row.failures[0].failures}


def test_the_review_after_a_failed_one_adds_every_week_that_has_not_entered() -> None:
    stores = _stores(None)
    _stored(stores, _half_plan())
    answer = _answer((4, 5))
    weekly = Weekly(stores, windows=[ClaudeUnavailableError("Claude is busy."), answer])
    weekly.review()

    weekly.local_now = _at(day(3, 6), 20)
    weekly.review()

    assert [request.weeks for request in weekly.window.requests] == [(3, 4), (4, 5)]
    active = weekly.plans.active()
    assert active is not None
    assert active.detail_through == 5


@pytest.mark.parametrize("sql", [True, False], ids=["sql", "fake"])
def test_a_plan_that_changed_while_claude_answered_stays_as_it_changed(
    migrated_engine: Engine, *, sql: bool
) -> None:
    stores = _stores(migrated_engine if sql else None)
    plan = _stored(stores, _half_plan())
    weekly = Weekly(stores)
    changed: list[Plan] = []
    weekly.window = FakeDuringWindowProposer(
        lambda: changed.append(_stored(stores, plan)), _answer((3, 4))
    )
    weekly.manager = weekly.restart()

    weekly.review()

    assert weekly.plans.active() == changed[0]
    (row,) = weekly.store.list()
    assert (row.status, row.reason, row.tries) == (AdjustmentStatus.FAILED, PLAN_CHANGED, 1)


def _window_to_the_event(weekly: Weekly) -> None:
    _stored((weekly.builds, weekly.plans, weekly.store), replace(_half_plan(), detail_through=16))


def _no_baseline(weekly: Weekly) -> None:
    weekly.settings.baseline = None
    _stored((weekly.builds, weekly.plans, weekly.store), _half_plan())


@pytest.mark.parametrize(
    ("given", "status", "reason"),
    [
        (_window_to_the_event, AdjustmentStatus.SKIPPED, NOTHING_ENTERS),
        (_no_baseline, AdjustmentStatus.FAILED, NO_BASELINE),
    ],
)
def test_a_review_with_nothing_to_ask_makes_no_call(
    given: Callable[[Weekly], None], status: AdjustmentStatus, reason: str
) -> None:
    weekly = Weekly(_stores(None), local_now=_at(day(15, 6), 20))
    given(weekly)

    weekly.review()

    (row,) = weekly.store.list()
    assert (row.status, row.reason, row.tries, weekly.window.requests) == (status, reason, 0, [])
    assert row.facts is not None


# The manager: the next week proposal waits for the runner.


def _fakes(weekly: Weekly) -> FakePlanStore:
    assert isinstance(weekly.plans, FakePlanStore)
    return weekly.plans


def _proposed() -> tuple[Weekly, Plan, NextWeek]:
    """The half marathon plan, reviewed after week 2: weeks 3 and 4 wait for approval."""
    stores = _stores(None)
    plan = _stored(stores, _half_plan())
    weekly = Weekly(stores, windows=[_answer((3, 4))])
    weekly.manager.review()
    waiting = weekly.manager.waiting()
    assert waiting is not None
    return weekly, plan, waiting


def test_keep_current_plan_changes_nothing_and_the_next_review_adds_the_weeks() -> None:
    weekly, plan, waiting = _proposed()

    declined = weekly.manager.decline(waiting.adjustment_id)

    assert (declined.status, declined.reason) == (NextWeekStatus.DECLINED, KEPT)
    assert weekly.store.list()[0].status is AdjustmentStatus.REJECTED
    assert weekly.plans.active() == plan
    with pytest.raises(NextWeekNotWaitingError):
        weekly.manager.approve(waiting.adjustment_id)
    # The next review adds the weeks after it that have not entered.
    weekly.window = FakeWindowProposer(_answer((4, 5)))
    weekly.manager = weekly.restart()
    weekly.local_now = _at(day(3, 6), 20)
    weekly.manager.review()
    assert [r.weeks for r in weekly.window.requests] == [(4, 5)]


def _complete_first(weekly: Weekly) -> None:
    """Week 3 is in the plan, as when the window already held it: its first session is done."""
    active = weekly.plans.active()
    assert active is not None
    week_3 = _answer((3,))
    first_on = min(s.on for s in (*week_3.sessions, *week_3.lifts))
    done = replace(week_3.sessions[0], on=first_on, id=999, state=SessionState.COMPLETED)
    _fakes(weekly).plans[0] = replace(active, sessions=(*active.sessions, done))


def _first_day_passed(weekly: Weekly) -> None:
    first = min(s.on for s in _answer((3, 4)).sessions)
    weekly.local_now = _at(first + timedelta(days=1), 6)


@pytest.mark.parametrize("started", [_complete_first, _first_day_passed])
def test_a_proposal_expires_once_the_next_week_starts(started: Callable[[Weekly], None]) -> None:
    weekly, plan, waiting = _proposed()
    started(weekly)

    assert weekly.manager.waiting() is None
    (expired,) = weekly.store.next_weeks()
    assert (expired.status, expired.reason) == (NextWeekStatus.EXPIRED, EXPIRED)
    assert weekly.store.list()[0].status is AdjustmentStatus.FAILED
    with pytest.raises(NextWeekNotWaitingError):
        weekly.manager.approve(waiting.adjustment_id)
    active = weekly.plans.active()
    assert active is not None
    assert active.detail_through == plan.detail_through


def test_a_proposal_of_a_plan_that_changed_since_expires_on_approval() -> None:
    weekly, plan, waiting = _proposed()
    # Another review moved the window meanwhile, as a rebuild would.
    _fakes(weekly).plans[0] = replace(plan, detail_through=3)

    with pytest.raises(PlanChangedError):
        weekly.manager.approve(waiting.adjustment_id)

    (expired,) = weekly.store.next_weeks()
    assert (expired.status, expired.reason) == (NextWeekStatus.EXPIRED, CHANGED_SINCE)
    with pytest.raises(NextWeekNotFoundError):
        weekly.manager.approve(waiting.adjustment_id + 1)


def test_the_review_runs_on_sunday_once_its_runs_are_completed() -> None:
    stores = _stores(None)
    plan = _stored(stores, _half_plan())
    weekly = Weekly(stores, windows=[_answer((3, 4))], local_now=_at(day(2, 6), 10))
    # Week 1 had its review.
    assert weekly.store.open(TriggerKind.WEEKLY_REVIEW, review_key(day(1, 0)), plan.id, NOW)
    weekly.manager.review()
    assert len(weekly.store.list()) == 1
    sunday = [s for s in plan.sessions if s.on == day(2, 6)]
    assert sunday
    _fakes(weekly).plans[0] = replace(
        plan,
        sessions=tuple(
            replace(s, state=SessionState.COMPLETED) if s in sunday else s for s in plan.sessions
        ),
    )

    weekly.manager.review()

    row = weekly.store.list()[0]
    assert (row.trigger_on, row.status) == (day(2, 6), AdjustmentStatus.PROPOSED)
    assert weekly.manager.next_review_at() == _at(day(2, 6), 20)


TREND = FitnessTrend(
    48.0, 49.2, 0.6, 12, (TrendWeek(day(2, 0), 49.0, 2),), easy_faster_s_per_km=5.0
)


def test_a_review_with_no_week_to_add_proposes_the_trend_step() -> None:
    weekly = Weekly(_stores(None), local_now=_at(day(15, 6), 20))
    _window_to_the_event(weekly)
    weekly.trend = FakeTrend(TREND)
    weekly.manager = weekly.restart()
    before = weekly.zones.current()
    assert before is not None

    weekly.manager.review()

    waiting = weekly.manager.waiting()
    assert waiting is not None
    assert (waiting.reason, waiting.trend, waiting.result) == (TREND_ONLY, TREND, HALF_RESULT)
    assert waiting.change == NextWeekChange()
    assert weekly.trend.sundays == [day(15, 6)]
    assert weekly.zones.current() == before
    weekly.manager.approve(waiting.adjustment_id)
    after = weekly.zones.current()
    assert after is not None
    assert after.vdot == pytest.approx(before.vdot + 0.6)
    assert weekly.store.list()[0].status is AdjustmentStatus.APPLIED


# The manager: a maintenance plan rolls forward.

SEED_RESULT = Result(5000, 1200, date(2026, 11, 1), "Park 5K")
OTHER_DAYS = replace(
    SEED_TEMPLATE,
    run_days=frozenset({Weekday.TUESDAY, Weekday.WEDNESDAY, Weekday.FRIDAY, Weekday.SATURDAY}),
)
"""The e2e seed's template with Tuesday in place of Monday, as after an edit."""


def _maintenance_weekly(
    engine: Engine | None, template: WeeklyTemplate = SEED_TEMPLATE, local_now: datetime = SUNDAY_2
) -> tuple[Weekly, Plan]:
    """The e2e seed's maintenance plan for 25 mi from 20 mi, active, and its weekly review."""
    stores = _stores(engine)
    plan = _stored(stores, _built(SEED_TEMPLATE, SEED_ZONES, 20, 25)[0])
    weekly = Weekly(stores, template=template, result=SEED_RESULT, local_now=local_now)
    return weekly, plan


def _rolled_plan(plan: Plan, by: int) -> RolledPlan:
    roll = rolled(plan, by, SEED_TEMPLATE, SEED_ZONES)
    assert roll is not None
    return roll


@pytest.mark.parametrize("sql", [True, False], ids=["sql", "fake"])
def test_a_maintenance_plan_drops_the_week_that_passed_and_adds_one_with_no_call(
    migrated_engine: Engine, *, sql: bool
) -> None:
    weekly, plan = _maintenance_weekly(migrated_engine if sql else None)
    roll = _rolled_plan(plan, 1)

    weekly.review()

    active = weekly.plans.active()
    assert active is not None
    assert (active.starts_on, [w.number for w in active.weeks]) == (day(2, 0), [1, 2, 3, 4])
    assert [replace(s, id=None) for s in active.sessions] == [
        replace(s, id=None) for s in (*roll.kept.sessions, *roll.added.sessions)
    ]
    assert weekly.plans.get(plan.id) == replace(plan, state=PlanState.REPLACED)
    assert weekly.proposer.requests == []
    (row,) = weekly.store.list()
    assert (row.status, row.kind, row.reason, row.tries) == (
        AdjustmentStatus.APPLIED,
        AdjustmentKind.MINOR,
        ROLLED,
        0,
    )
    assert len(row.changes) == len(roll.added.sessions)


@pytest.mark.parametrize("off", [False, True], ids=["", "off"])
@pytest.mark.parametrize("sql", [True, False], ids=["sql", "fake"])
def test_a_last_week_with_a_run_moved_by_hand_rolls_with_no_call_on_the_template(
    migrated_engine: Engine, *, sql: bool, off: bool
) -> None:
    weekly, plan = _maintenance_weekly(migrated_engine if sql else None)
    # An off day on the added week's Wednesday, the day that the copy goes back to.
    if off:
        weekly.disruptions.rows.append(Disruption(day(5, 2), day(5, 2), DisruptionMode.OFF))
    # The runner moves week 4's Wednesday run to Thursday, which is not a run day.
    wednesday = next(s for s in plan.sessions if s.on == day(4, 2))
    change = hand_move(plan, wednesday.id or 0, day(4, 3), day(2, 0))
    at = datetime.combine(day(2, 5), time(9), tzinfo=UTC)
    weekly.store.move(plan.id, change, "Wednesday to Thursday.", at)

    weekly.review()

    active = weekly.plans.active()
    assert active is not None
    assert active.starts_on == day(2, 0)
    # The moved run stays in its week; its copy in the added week is back on Wednesday.
    assert day(4, 3) in {s.on for s in active.sessions}
    assert {s.on.weekday() for s in active.sessions if s.on >= day(5, 0)} == {0, 2, 4, 5}
    # The copy goes back to the template's day first; the rules of the disruption then apply.
    [copy] = [s for s in active.sessions if s.on == day(5, 2)]
    assert copy.state is (SessionState.SKIPPED if off else SessionState.PLANNED)
    assert weekly.proposer.requests == []
    rows = [row for row in weekly.store.list() if row.trigger is TriggerKind.WEEKLY_REVIEW]
    assert [(row.status, row.reason, row.tries) for row in rows] == [
        (AdjustmentStatus.APPLIED, ROLLED, 0)
    ]


def test_after_downtime_one_review_rolls_the_plan_to_the_latest_week() -> None:
    weekly, plan = _maintenance_weekly(None, local_now=_at(day(4, 2), 9))
    roll = _rolled_plan(plan, 2)

    weekly.review()

    active = weekly.plans.active()
    assert active is not None
    assert (active.starts_on, [w.number for w in active.weeks]) == (day(3, 0), [1, 2, 3, 4])
    assert [replace(s, id=None) for s in active.sessions[-len(roll.added.sessions) :]] == list(
        roll.added.sessions
    )
    assert [row.trigger_on for row in weekly.store.list()] == [day(3, 6)]


def test_the_review_of_week_1_keeps_the_plan() -> None:
    weekly, plan = _maintenance_weekly(None, local_now=_at(day(1, 6), 20))

    weekly.review()

    assert weekly.plans.active() == plan
    (row,) = weekly.store.list()
    assert (row.status, row.reason) == (AdjustmentStatus.SKIPPED, FIRST_WEEK)


def test_claude_gives_the_week_that_code_s_copy_cannot() -> None:
    weekly, plan = _maintenance_weekly(None, OTHER_DAYS)
    weekly.proposer = FakeAnsweringProposer(GeneratedProposer().propose)
    weekly.manager = weekly.restart()
    off = Disruption(day(5, 1), day(5, 2), DisruptionMode.OFF, 1, "Travel")
    weekly.disruptions.rows.append(off)

    weekly.review()

    (request,) = weekly.proposer.requests
    roll = _rolled_plan(plan, 1)
    assert (request.first_week, request.kept, request.starts_on) == (4, roll.kept, day(2, 0))
    active = weekly.plans.active()
    assert active is not None
    assert (active.starts_on, len(active.weeks)) == (day(2, 0), 4)
    assert {s.on.weekday() for s in active.sessions if s.on >= day(5, 0)} == {1, 2, 4, 5}
    rules, row = weekly.store.list()
    assert (row.status, row.reason, row.tries) == (
        AdjustmentStatus.APPLIED,
        ROLLED_BY_CLAUDE,
        1,
    )
    # Code applies the rules of the disruption to Claude's week, and logs what they took.
    skipped = [s for s in (*active.sessions, *active.lifts) if inside(off, s.on)]
    assert {s.state for s in skipped} == {SessionState.SKIPPED}
    assert (rules.plan_id, rules.disruption_id) == (active.id, 1)
    assert {c.after for c in rules.changes} == set(skipped)
    assert {c.before for c in rules.changes} == {
        replace(s, state=SessionState.PLANNED) for s in skipped
    }


@pytest.mark.parametrize("sql", [True, False], ids=["sql", "fake"])
def test_a_failed_roll_keeps_the_plan_and_is_not_tried_again(
    migrated_engine: Engine, *, sql: bool
) -> None:
    weekly, plan = _maintenance_weekly(migrated_engine if sql else None, OTHER_DAYS)
    copy = rolled(plan, 1, OTHER_DAYS, SEED_ZONES)
    assert copy is not None
    weekly.proposer = FakeProposer(copy.added, copy.added, copy.added)
    weekly.manager = weekly.restart()

    weekly.review()
    weekly.restart().review()

    assert weekly.plans.active() == plan
    assert len(weekly.proposer.requests) == MAX_TRIES
    (row,) = weekly.store.list()
    assert (row.status, row.reason, row.tries) == (AdjustmentStatus.FAILED, NO_VALID_WEEK, 3)
    assert {f.guardrail for t in row.failures for f in t.failures} == {Guardrail.RUN_DAYS}


def test_a_plan_that_ran_out_while_the_app_was_off_is_built_again_and_approved() -> None:
    weekly, plan = _maintenance_weekly(None, local_now=_at(day(5, 6), 20))

    weekly.review()

    (row,) = weekly.store.list()
    assert (row.status, row.reason) == (AdjustmentStatus.SKIPPED, RAN_OUT)
    active = weekly.plans.active()
    assert active is not None
    assert (active.kind, active.starts_on, active.weekly_target_m) == (
        PlanKind.MAINTENANCE,
        day(6, 0),
        plan.weekly_target_m,
    )
    assert weekly.plans.get(plan.id) == replace(plan, state=PlanState.REPLACED)


def test_a_plan_that_ran_out_with_no_build_that_can_start_fails_the_review() -> None:
    two_days = replace(SEED_TEMPLATE, run_days=frozenset({Weekday.MONDAY, Weekday.SATURDAY}))
    weekly, plan = _maintenance_weekly(None, two_days, local_now=_at(day(5, 6), 20))
    build = weekly.builds.latest()

    weekly.review()

    (row,) = weekly.store.list()
    assert (row.status, row.reason) == (
        AdjustmentStatus.FAILED,
        "A maintenance plan needs at least 3 run days.",
    )
    assert (weekly.plans.active(), weekly.builds.latest()) == (plan, build)


@pytest.mark.parametrize(
    ("error", "reason"),
    [
        (ClaudeUnavailableError("Claude is busy."), "Claude is busy."),
        (ClaudeNotLoggedInError(), NOT_LOGGED_IN),
    ],
    ids=["unavailable", "not logged in"],
)
def test_a_roll_that_claude_cannot_answer_keeps_the_plan(error: Exception, reason: str) -> None:
    weekly, plan = _maintenance_weekly(None, OTHER_DAYS)
    weekly.proposer = FakeProposer(error)
    weekly.manager = weekly.restart()

    weekly.review()

    assert weekly.plans.active() == plan
    (row,) = weekly.store.list()
    assert (row.status, row.reason, row.tries) == (AdjustmentStatus.FAILED, reason, 1)


def test_a_roll_of_a_plan_that_changed_while_claude_answered_writes_nothing() -> None:
    weekly, plan = _maintenance_weekly(None, OTHER_DAYS)
    changed: list[Plan] = []

    def answer(request: ProposalRequest) -> Proposal:
        changed.append(_stored((weekly.builds, weekly.plans, weekly.store), plan))
        return GeneratedProposer().propose(request)

    weekly.proposer = FakeAnsweringProposer(answer)
    weekly.manager = weekly.restart()

    weekly.review()

    assert weekly.plans.active() == changed[0]
    (row,) = weekly.store.list()
    assert (row.status, row.reason, row.tries) == (AdjustmentStatus.FAILED, PLAN_CHANGED, 1)


@pytest.mark.parametrize("sql", [True, False], ids=["sql", "fake"])
def test_the_weeks_that_enter_the_window_get_the_rules_of_a_disruption(
    migrated_engine: Engine, *, sql: bool
) -> None:
    stores = _stores(migrated_engine if sql else None)
    plan = _stored(stores, _half_plan())
    answer = _answer((3, 4))
    weekly = Weekly(stores, windows=[answer])
    off = Disruption(day(3, 1), day(3, 3), DisruptionMode.OFF, 1, "Travel")
    weekly.disruptions.rows.append(off)

    weekly.review()

    active = weekly.plans.active()
    assert active is not None
    added = [s for s in (*active.sessions, *active.lifts) if s.on >= day(3, 0)]
    assert [s.state for s in added if inside(off, s.on)] == [SessionState.SKIPPED] * 3
    assert all(s.state is SessionState.PLANNED for s in added if not inside(off, s.on))
    assert active.id == plan.id
    rules, row = weekly.store.list()
    assert (row.status, row.tries) == (AdjustmentStatus.APPLIED, 1)
    assert (rules.trigger, rules.disruption_id) == (TriggerKind.DISRUPTION, 1)


@pytest.mark.parametrize("sql", [True, False], ids=["sql", "fake"])
def test_a_run_that_a_review_adds_short_for_a_disruption_keeps_its_original(
    migrated_engine: Engine, *, sql: bool
) -> None:
    """The disruption came first, so no run was there for its rules to change."""
    stores = _stores(migrated_engine if sql else None)
    _stored(stores, _half_plan())
    answer = _answer((3, 4))
    weekly = Weekly(stores, windows=[answer])
    reduced = Disruption(day(3, 0), day(3, 6), DisruptionMode.REDUCED, 1, "Travel")
    weekly.disruptions.rows.append(reduced)

    weekly.review()

    active = weekly.plans.active()
    assert active is not None
    rules, _ = weekly.store.list()
    planned = {s.on: s for s in answer.sessions if inside(reduced, s.on)}
    keys = [s for s in planned.values() if s.run_type in KEY_RUNS]
    assert {s.run_type for s in keys} >= {RunType.LONG}
    assert [replace(s, id=None) for s in lost_runs([rules])] == sorted(keys, key=lambda s: s.on)
    found = originals(active, [rules], rolled_from=())
    short = {s.id: s.on for s in active.sessions if s.description == REDUCED_RUN}
    assert {short[i]: replace(s, id=None) for i, s in found.items()} == {
        on: planned[on] for on in short.values()
    }
    # A delete of the disruption puts each run back.
    back, kept = restore_changes(active, [rules], reduced, day(3, 0), rolled_from=())
    assert kept == 0
    assert {c.after for c in back} == {c.before for c in rules.changes}


@pytest.mark.parametrize("moved", [True, False], ids=["moved", "deleted"])
def test_a_disruption_that_changed_before_the_approval_gets_no_rule_row(*, moved: bool) -> None:
    stores = _stores(None)
    _stored(stores, _half_plan())
    weekly = Weekly(stores, windows=[_answer((3, 4))])
    reduced = Disruption(day(3, 0), day(3, 6), DisruptionMode.REDUCED, 1, "Travel")
    weekly.disruptions.rows.append(reduced)
    weekly.manager.review()
    weekly.disruptions.rows[:] = [replace(reduced, ends_on=day(3, 2))] if moved else []

    waiting = weekly.manager.waiting()
    assert waiting is not None
    weekly.manager.approve(waiting.adjustment_id)

    (row,) = weekly.store.list()
    assert (row.trigger, row.status) == (TriggerKind.WEEKLY_REVIEW, AdjustmentStatus.APPLIED)


def test_while_sick_the_weeks_that_enter_the_window_stay_planned_and_the_sick_days_skipped() -> (
    None
):
    stores = _stores(None)
    sick_days = {day(2, 4), day(2, 5), day(2, 6)}
    half = _half_plan()
    # Sick since Friday of week 2 and still open on Sunday: its sessions so far are skipped.
    skipped = replace(
        half,
        sessions=tuple(
            replace(s, state=SessionState.SKIPPED) if s.on in sick_days else s
            for s in half.sessions
        ),
    )
    _stored(stores, skipped)
    weekly = Weekly(stores, windows=[_answer((3, 4))])
    weekly.disruptions.rows.append(Disruption(day(2, 4), None, DisruptionMode.SICK, 1))

    weekly.review()

    active = weekly.plans.active()
    assert active is not None
    (row,) = weekly.store.list()
    assert (row.status, weekly.proposer.requests) == (AdjustmentStatus.APPLIED, [])
    # Read up to today, the open entry neither skips nor rules the weeks that enter.
    added = [s for s in (*active.sessions, *active.lifts) if s.on >= day(3, 0)]
    assert added
    assert {s.state for s in added} == {SessionState.PLANNED}
    sick = [s for s in active.sessions if s.on in sick_days]
    assert sick
    assert {s.state for s in sick} == {SessionState.SKIPPED}


def test_a_roll_after_a_reduced_week_copies_the_week_before_it_with_no_call() -> None:
    """Week 4 is reduced, and so are the first 2 days of the week that the roll adds."""
    stores = _stores(None)
    reduced = Disruption(day(4, 0), day(5, 1), DisruptionMode.REDUCED, 1, "Travel")
    built = _built(SEED_TEMPLATE, SEED_ZONES, 20, 25)[0]
    ruled = apply_rules(
        Proposal(built.weeks, built.sessions), (reduced,), SEED_ZONES, DistanceUnit.MILES
    )
    _stored(stores, replace(built, sessions=ruled.sessions))
    weekly = Weekly(stores, template=SEED_TEMPLATE, result=SEED_RESULT)
    weekly.disruptions.rows.append(reduced)
    weekly.manager = weekly.restart()

    weekly.review()

    assert weekly.proposer.requests == []
    _, row = weekly.store.list()
    assert (row.status, row.reason) == (AdjustmentStatus.APPLIED, ROLLED)
    active = weekly.plans.active()
    assert active is not None
    week_5 = [s for s in active.sessions if s.on >= day(5, 0)]
    # Week 3's shape: its threshold run and long run, after the range.
    assert {s.run_type for s in week_5 if not inside(reduced, s.on)} >= {
        RunType.THRESHOLD,
        RunType.LONG,
    }
    assert {s.run_type for s in week_5 if inside(reduced, s.on)} == {RunType.EASY}
    assert all((session_minutes(s, SEED_ZONES) or 0) <= 30 for s in week_5 if inside(reduced, s.on))


def test_a_roll_that_must_copy_the_week_of_a_carried_run_reads_its_easy_run_from_the_log() -> None:
    """Weeks 2 and 3 are off, and week 3's long run is run in week 4, the one week to copy."""
    stores = _stores(None)
    off = Disruption(day(2, 0), day(3, 6), DisruptionMode.OFF, 1, "Travel")
    built = _built(SEED_TEMPLATE, SEED_ZONES, 20, 25)[0]
    ruled = apply_rules(
        Proposal(built.weeks, built.sessions), (off,), SEED_ZONES, DistanceUnit.MILES
    )
    plan = _stored(stores, replace(built, sessions=ruled.sessions))
    long_run = next(
        s for s in plan.sessions if s.run_type is RunType.LONG and week_of(STARTS_ON, s.on) == 3
    )
    easy = next(s for s in plan.sessions if s.run_type is RunType.EASY and s.on >= day(4, 0))
    change = carry_change(replace(long_run, state=SessionState.PLANNED), easy)
    weekly = Weekly(stores, template=SEED_TEMPLATE, result=SEED_RESULT)
    plans = _fakes(weekly)
    plans.plans = [
        replace(
            plan,
            sessions=tuple(
                change.after if s == easy and isinstance(change.after, RunSession) else s
                for s in plan.sessions
            ),
        )
    ]
    weekly.store = _logged(plans, plan.id, change)
    weekly.disruptions.rows.append(off)
    weekly.manager = weekly.restart()

    weekly.review()

    active = weekly.plans.active()
    assert active is not None
    week_5 = [s for s in active.sessions if s.on >= day(5, 0)]
    copy = next(s for s in week_5 if s.on == easy.on + timedelta(weeks=1))
    assert (copy.run_type, copy.carried_from) == (RunType.EASY, None)
    assert sum(s.run_type is RunType.LONG for s in week_5) == 1
    assert weekly.proposer.requests == []


def _logged(plans: FakePlanStore, plan_id: int, change: AdjustedSession) -> FakeWeeklyReviewStore:
    """A log with the row of a carry."""
    store = FakeWeeklyReviewStore(plans)
    store.rows[1] = Adjustment(
        1,
        NOW,
        plan_id,
        TriggerKind.HAND_MOVE,
        None,
        None,
        AdjustmentKind.MAJOR,
        AdjustmentStatus.APPLIED,
        "Carried.",
        0,
        (),
        (change,),
        disruption_id=1,
    )
    return store


def _niggled(plan: Plan, niggle: Niggle, zones: PaceZones) -> Plan:
    """The plan as saving the niggle left it: its limits from today, Sunday of week 2, on."""
    ruled = apply_niggles(
        Proposal(plan.weeks, plan.sessions, plan.lifts),
        from_today((niggle,), SUNDAY_2.date()),
        zones,
        DistanceUnit.MILES,
    )
    return replace(plan, sessions=ruled.sessions, lifts=ruled.lifts)


ACHILLES_7 = Niggle(date(2026, 12, 14), BodyPart.ACHILLES, Side.LEFT, 7, 1)


@pytest.mark.parametrize("path", ["extend", "roll"])
def test_the_weeks_that_a_review_adds_get_the_limits_of_an_open_niggle(path: str) -> None:
    """A roll copies a week that the niggle eased, at its aim: the copy breaks the light quality
    share, and Claude's week follows, ruled as the code's copy would be."""
    stores = _stores(None)
    if path == "extend":
        _stored(stores, _niggled(_half_plan(), ACHILLES_7, ZONES))
        weekly = Weekly(stores, windows=[_answer((3, 4))])
    else:
        built = _built(SEED_TEMPLATE, SEED_ZONES, 20, 25)[0]
        _stored(stores, _niggled(built, ACHILLES_7, SEED_ZONES))
        weekly = Weekly(stores, template=SEED_TEMPLATE, result=SEED_RESULT)
        weekly.proposer = FakeAnsweringProposer(GeneratedProposer().propose)
    weekly.niggles.rows.append(ACHILLES_7)
    weekly.manager = weekly.restart()

    weekly.review()

    active = weekly.plans.active()
    assert active is not None
    (row,) = weekly.store.list()
    assert (row.status, row.tries) == (AdjustmentStatus.APPLIED, 1)
    added = [s for s in active.sessions if s.on >= day(3, 0)]
    zones = ZONES if path == "extend" else SEED_ZONES
    assert added
    assert not [s for s in added if s.run_type in HARD_RUNS]
    assert not [s for s in added if breaks(s, from_today((ACHILLES_7,), day(2, 6)), zones)]


def _disrupted_meanwhile(weekly: Weekly, off: Disruption, *, niggle: bool = False) -> None:
    if niggle:
        weekly.niggles.rows.append(ACHILLES_7)
    else:
        weekly.disruptions.rows.append(off)


@pytest.mark.parametrize("niggle", [False, True], ids=["disruption", "niggle"])
@pytest.mark.parametrize("path", ["extend", "roll"])
def test_a_disruption_saved_while_claude_answers_fails_the_review_and_writes_nothing(
    path: str, *, niggle: bool
) -> None:
    if path == "extend":
        stores = _stores(None)
        plan = _stored(stores, _half_plan())
        weekly = Weekly(stores)
        off = Disruption(day(3, 1), day(3, 3), DisruptionMode.OFF, 1, "Travel")
        weekly.window = FakeDuringWindowProposer(
            lambda: _disrupted_meanwhile(weekly, off, niggle=niggle), _answer((3, 4))
        )
    else:
        weekly, plan = _maintenance_weekly(None, OTHER_DAYS)
        off = Disruption(day(5, 1), day(5, 2), DisruptionMode.OFF, 1, "Travel")

        def answer(request: ProposalRequest) -> Proposal:
            _disrupted_meanwhile(weekly, off, niggle=niggle)
            return GeneratedProposer().propose(request)

        weekly.proposer = FakeAnsweringProposer(answer)
    weekly.manager = weekly.restart()

    weekly.review()

    assert weekly.plans.active() == plan
    (row,) = weekly.store.list()
    assert (row.status, row.reason, row.tries) == (AdjustmentStatus.FAILED, PLAN_CHANGED, 1)


# The API: the next week proposal.


def _client(weekly: Weekly) -> TestClient:
    app = build_app()
    app.dependency_overrides[weekly_review_manager] = lambda: weekly.manager
    return TestClient(app)


@pytest.mark.usefixtures("migrated_engine")
def test_the_api_shows_the_proposal_and_approves_it() -> None:
    weekly = Weekly(_stores(None), local_now=_at(day(15, 6), 20))
    _window_to_the_event(weekly)
    weekly.trend = FakeTrend(TREND)
    weekly.manager = weekly.restart()
    weekly.manager.review()

    with _client(weekly) as client:
        body = client.get("/api/next-week").json()
        approved = client.post(f"/api/next-week/{body['id']}/approve")
        again = client.post(f"/api/next-week/{body['id']}/approve")
        missing = client.post("/api/next-week/99/decline")
        after = client.get("/api/next-week").json()

    assert (body["status"], body["starts_on"], body["reason"]) == (
        "waiting",
        "2027-03-22",
        TREND_ONLY,
    )
    assert (body["sessions"], body["weeks"]) == (0, [])
    assert body["next_vdot"] == pytest.approx(body["vdot"] + 0.6)
    assert body["trend"]["step"] == 0.6
    assert body["trend"]["run_weeks"] == 1
    easy = body["zones"][0]
    assert easy["name"] == "easy"
    assert easy["next_fast_s_per_km"] < easy["fast_s_per_km"]
    # The plan's event, a half marathon, then 5K, 10K and the marathon.
    assert [p["distance_m"] for p in body["predictions"]] == [21_097.5, 5000, 10_000, 42_195]
    assert all(p["next_time_s"] < p["time_s"] for p in body["predictions"])
    assert (approved.status_code, approved.json()["status"]) == (200, "approved")
    assert again.status_code == 409
    assert missing.status_code == 404
    assert after is None


@pytest.mark.usefixtures("migrated_engine")
def test_the_api_keeps_the_current_plan() -> None:
    weekly, plan, waiting = _proposed()

    with _client(weekly) as client:
        body = client.get("/api/next-week").json()
        declined = client.post(f"/api/next-week/{waiting.adjustment_id}/decline").json()

    assert (body["sessions"], body["weeks"], body["trend"]) == (14, [3, 4], None)
    # The week from Monday holds the added sessions of week 3, with the score of week 2.
    week_3 = sorted((*_answer((3,)).sessions, *_answer((3,)).lifts), key=lambda s: s.on)
    assert [(s["on"], s["kind"]) for s in body["week"]] == [
        (s.on.isoformat(), "run" if isinstance(s, RunSession) else "lift") for s in week_3
    ]
    facts = weekly.store.list()[0].facts
    assert facts is not None
    assert body["last_week"]["sessions"] == facts.sessions
    assert body["next_vdot"] == body["vdot"]
    assert (declined["status"], declined["reason"]) == ("declined", KEPT)
    assert weekly.plans.active() == plan
