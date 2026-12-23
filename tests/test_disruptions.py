from collections.abc import Callable, Sequence
from dataclasses import replace
from datetime import UTC, date, datetime, timedelta

import pytest

from run_app.adapters.db import PROPOSAL_ENDED, REMOVED
from run_app.disruptions import (
    END_BEFORE_START,
    ENDED,
    NO_END,
    PAST_END,
    PAST_START,
    REASON,
    REDUCED_RUN,
    SICK,
    TOO_FAR,
    TOO_LONG,
    apply_rules,
    as_of,
    check_draft,
    disrupted_week,
    inside,
    kept_in_range,
    overlap,
    restore_changes,
    rule_changes,
)
from run_app.errors import (
    DisruptionNotFoundError,
    DisruptionOverlapError,
    DisruptionRefusedError,
    InvalidDisruptionError,
)
from run_app.guardrails import HARD_RUNS, check, session_minutes
from run_app.managers.disruptions import (
    BUILDING,
    CHANGED,
    HAS_STARTED,
    NO_ZONES,
    PENDING,
    SICK_ENTRY,
    DisruptionManager,
    written,
)
from run_app.managers.originals import OriginalRuns
from run_app.managers.pace_zones import PaceZoneManager
from run_app.managers.plans import HardInputs
from run_app.managers.settings import SettingsManager
from run_app.managers.sick import RAMP_NO_ZONES, RAMP_RECOVERY, SickManager
from run_app.models import (
    AdjustedSession,
    Adjustment,
    AdjustmentKind,
    AdjustmentStatus,
    BodyPart,
    DeletedDisruption,
    Disruption,
    DisruptionMode,
    DistanceUnit,
    ExerciseKey,
    Guardrail,
    HandMark,
    LiftExercise,
    LiftingSession,
    MobilitySession,
    Niggle,
    Plan,
    PlanKind,
    PlanSession,
    PlanState,
    Proposal,
    Result,
    RunSession,
    RunType,
    SavedDisruption,
    SessionState,
    Side,
    TriggerKind,
    Units,
    WeightUnit,
)
from run_app.niggles import NIGGLE_RUN, breaks, niggle_changes
from run_app.plan import ZONE_OF, maintenance_weeks
from run_app.recovery import recovery_block
from run_app.sick import (
    FUTURE_START,
    OLD_START,
    RAMP_RUN,
    WELL_TODAY,
    check_sick,
    ramp_changes,
    ramp_reason,
    sick_changes,
)
from tests.fakes import (
    FakeActivityLookup,
    FakeAdjustmentStore,
    FakeChangedDisruptionStore,
    FakeDisruptionStore,
    FakeNiggles,
    FakePlanBuildStore,
    FakePlanStore,
    FakeResultStore,
    FakeSettingsStore,
    FakeSickStore,
    a_run,
)
from tests.plans import (
    HALF,
    MILE_M,
    RACE_A,
    STARTS_ON,
    TEMPLATE,
    ZONES,
    active,
    context,
    day,
    design_plan,
    maintenance_context,
    maintenance_plan,
    race,
    tune_up_plan,
)

TODAY = date(2026, 12, 4)
"""Friday before week 1."""
OFF, REDUCED, SICK_MODE = DisruptionMode.OFF, DisruptionMode.REDUCED, DisruptionMode.SICK
WEEK_1 = Disruption(day(1, 0), day(1, 6), REDUCED, reason="Travel")
"""Week 1 of the design plan: lifts on Monday and Friday, the threshold run on Wednesday, the
long run on Sunday."""
STARTED = Disruption(date(2026, 12, 2), date(2026, 12, 8), REDUCED, 1, "Travel")
OTHER = Disruption(day(2, 0), day(2, 4), OFF, 2, "Holiday")


def _d(starts_on: date, ends_on: date | None, mode: DisruptionMode = REDUCED) -> Disruption:
    return Disruption(starts_on, ends_on, mode, reason="Travel")


@pytest.mark.parametrize(
    ("draft", "editing", "sentence"),
    [
        (_d(day(1, 0), None), None, NO_END),
        (_d(day(1, 3), day(1, 2)), None, END_BEFORE_START),
        (_d(day(1, 0), day(1, 2), SICK_MODE), None, SICK),
        (replace(WEEK_1, reason=" \n "), None, REASON),
        (replace(WEEK_1, reason="x" * 61), None, REASON),
        (_d(date(2026, 12, 3), day(1, 2)), None, PAST_START),
        (replace(STARTED, starts_on=date(2026, 12, 3)), STARTED, "Its start date stays Dec 2."),
        (replace(STARTED, ends_on=date(2026, 12, 9)), replace(STARTED, ends_on=TODAY), None),
        (
            _d(date(2026, 11, 20), date(2026, 11, 28)),
            _d(date(2026, 11, 20), date(2026, 11, 25)),
            ENDED,
        ),
        (replace(STARTED, ends_on=date(2026, 12, 2)), STARTED, PAST_END),
        (replace(_d(day(1, 0), day(1, 2)), reason="x" * 60), None, None),
        (_d(day(1, 0), date(2027, 1, 4)), None, TOO_LONG),
        (_d(date(2027, 12, 4), date(2027, 12, 5)), None, None),
        (_d(date(2027, 12, 5), date(2027, 12, 6)), None, TOO_FAR),
        (_d(day(1, 6), day(2, 0)), None, "overlaps the disruption of Dec 14 to Dec 18."),
        (replace(OTHER, ends_on=day(2, 6)), OTHER, None),
        (_d(day(1, 5), day(1, 6)), None, "The tune-up race City 10K is on Dec 13."),
        (_d(date(2027, 3, 27), date(2027, 3, 28)), None, "The goal event is on Mar 28."),
    ],
)
def test_a_draft_that_breaks_a_limit_names_the_first_problem(
    draft: Disruption, editing: Disruption | None, sentence: str | None
) -> None:
    event = replace(HALF, tune_ups=(RACE_A,))

    if sentence is None:
        assert check_draft(draft, (OTHER,), event, TODAY, editing=editing) == draft
        return
    with pytest.raises(InvalidDisruptionError) as raised:
        check_draft(draft, (OTHER,), event, TODAY, editing=editing)
    assert sentence in str(raised.value)


def test_a_valid_draft_gets_a_one_line_reason_and_may_last_28_days() -> None:
    draft = _d(day(1, 0), date(2027, 1, 3))
    sick = Disruption(date(2026, 11, 1), None, SICK_MODE, 3)

    cleaned = check_draft(replace(draft, reason=" Work\ttrip\n to Ohio "), (), None, TODAY)

    assert cleaned == replace(draft, reason="Work trip to Ohio")
    # Ending a started disruption yesterday ends it now. A sick entry may overlap a disruption.
    yesterday = replace(STARTED, ends_on=date(2026, 12, 3))
    assert check_draft(yesterday, (), None, TODAY, editing=STARTED) == yesterday
    assert check_draft(draft, (sick,), None, TODAY) == draft


def _plan() -> Plan:
    return active(design_plan())


def _changed(plan: Plan, d: Disruption, today: date = TODAY) -> dict[int, PlanSession]:
    pairs = rule_changes(plan, d, ZONES, DistanceUnit.MILES, today)
    assert all(c.before is not None and c.before.id == c.after.id for c in pairs if c.after)
    return {c.before.id or 0: c.after for c in pairs if c.before is not None and c.after}


def _after(plan: Plan, d: Disruption, today: date = TODAY) -> list[PlanSession]:
    changed = _changed(plan, d, today)
    return [changed.get(s.id or 0, s) for s in (*plan.sessions, *plan.lifts)]


def test_reduced_mode_leaves_short_easy_runs_and_no_lifting_session() -> None:
    plan = _plan()

    after = _after(plan, WEEK_1)

    in_range = [s for s in after if s.on <= day(1, 6)]
    runs = [s for s in in_range if isinstance(s, RunSession)]
    lifts = [s for s in in_range if isinstance(s, LiftingSession)]
    assert [s.state for s in lifts] == [SessionState.SKIPPED] * 2
    assert all(s.run_type is RunType.EASY and s.run_type not in HARD_RUNS for s in runs)
    # 30 min at 10:42 per mile is 2.8 mi: the 5 mi threshold run and the 8 mi long run shrink.
    assert [round(s.distance_m / MILE_M, 2) for s in runs] == [2.8, 2.8, 2.8, 2.8, 2.8]
    assert all((session_minutes(s, ZONES) or 0) <= 30 for s in runs)
    assert all(s.description == REDUCED_RUN for s in runs)
    # Lifts keep their content; nothing outside the range changes.
    old = {s.id: s for s in (*plan.sessions, *plan.lifts)}
    assert all(replace(s, state=SessionState.PLANNED) == old[s.id] for s in lifts)
    assert [s for s in after if s.on > day(1, 6)] == [
        s for s in (*plan.sessions, *plan.lifts) if s.on > day(1, 6)
    ]


def test_a_short_easy_run_stays_as_it_is_in_reduced_mode() -> None:
    plan = _plan()
    # Saturday of week 2 holds a 2.5 mi easy run, inside 30 min.
    saturday = next(s for s in plan.sessions if s.on == day(2, 5))

    assert saturday.id not in _changed(plan, _d(day(2, 5), day(2, 5)))
    # A short threshold run becomes easy and keeps its own distance, below the cap.
    short = replace(saturday, run_type=RunType.THRESHOLD, distance_m=2 * MILE_M)
    plan = replace(plan, sessions=tuple(short if s == saturday else s for s in plan.sessions))
    eased = _changed(plan, _d(day(2, 5), day(2, 5)))[saturday.id or 0]
    assert isinstance(eased, RunSession)
    assert (eased.run_type, eased.distance_m) == (RunType.EASY, 2 * MILE_M)


def test_off_mode_skips_each_session_in_the_range_and_keeps_its_content() -> None:
    plan = _plan()

    after = _after(plan, replace(WEEK_1, mode=OFF))

    old = {s.id: s for s in (*plan.sessions, *plan.lifts)}
    in_range = [s for s in after if s.on <= day(1, 6)]
    assert len(in_range) == 7
    assert all(s.state is SessionState.SKIPPED for s in in_range)
    assert all(replace(s, state=SessionState.PLANNED) == old[s.id] for s in in_range)


def test_done_linked_marked_and_race_sessions_and_past_days_stay() -> None:
    plan = _plan()
    linked = replace(plan.sessions[0], state=SessionState.COMPLETED, activity=a_run(1, 8))
    missed = replace(plan.sessions[1], state=SessionState.MISSED)
    marked = replace(
        plan.lifts[0],
        state=SessionState.COMPLETED,
        mark=HandMark(30, datetime(2026, 12, 7, 18, tzinfo=UTC)),
    )
    sunday = replace(race(RACE_A), id=99)
    skipped = replace(plan.lifts[1], state=SessionState.SKIPPED)
    plan = replace(
        plan,
        sessions=(linked, missed, *plan.sessions[2:4], sunday, *plan.sessions[5:]),
        lifts=(marked, skipped),
        mobility=(MobilitySession(day(1, 2), 20, id=100),),
    )

    changed = _changed(plan, replace(WEEK_1, mode=OFF))
    kept = kept_in_range(plan, replace(WEEK_1, mode=OFF), TODAY)

    # Thursday's and Saturday's easy runs are the open sessions.
    assert sorted(changed) == [plan.sessions[2].id, plan.sessions[3].id]
    assert kept == (marked, linked, missed, sunday)
    # From Thursday on, Tuesday and Wednesday have passed: only their open runs would change.
    assert sorted(_changed(_plan(), WEEK_1, day(1, 3))) == [3, 4, 5, 12]


def test_the_rules_of_a_build_output_match_those_of_the_stored_plan() -> None:
    plan = _plan()
    d = replace(WEEK_1, starts_on=day(1, 3))
    proposal = Proposal(plan.weeks, plan.sessions, plan.lifts)

    ruled = apply_rules(proposal, (OTHER, d), ZONES, DistanceUnit.MILES)

    other = _changed(plan, OTHER)
    expected = [other.get(s.id or 0, s) for s in _after(plan, d)]
    assert [*ruled.sessions, *ruled.lifts] == expected
    # The skeleton never changes.
    assert ruled.weeks == plan.weeks


def _rule_row(*changes: AdjustedSession) -> Adjustment:
    applied, major = AdjustmentStatus.APPLIED, AdjustmentKind.MAJOR
    at, trigger = datetime(2026, 12, 4, tzinfo=UTC), TriggerKind.DISRUPTION
    return Adjustment(1, at, 1, trigger, day(1, 0), None, major, applied, "", 0, (), changes)


def _applied(plan: Plan, changes: Sequence[AdjustedSession]) -> Plan:
    after = {c.after.id: c.after for c in changes if c.after is not None}
    runs = tuple(a if isinstance(a := after.get(s.id), RunSession) else s for s in plan.sessions)
    lifts = tuple(a if isinstance(a := after.get(s.id), LiftingSession) else s for s in plan.lifts)
    return replace(plan, sessions=runs, lifts=lifts)


@pytest.mark.parametrize("mode", [REDUCED, OFF])
def test_restore_puts_each_ruled_session_back_as_it_was(mode: DisruptionMode) -> None:
    plan, d = _plan(), replace(WEEK_1, mode=mode)
    rules = rule_changes(plan, d, ZONES, DistanceUnit.MILES, TODAY)
    ruled = _applied(plan, rules)

    pairs, kept = restore_changes(ruled, [_rule_row(*rules)], d, TODAY, rolled_from=())

    assert (_applied(ruled, pairs), kept, len(pairs)) == (plan, 0, 7)
    # From Thursday on, Monday to Wednesday stay as the rules left them.
    later, _ = restore_changes(ruled, [_rule_row(*rules)], d, day(1, 3), rolled_from=())
    assert [c.before.id for c in later if c.before] == [3, 12, 4, 5]


def test_a_session_changed_since_the_rules_stays_and_counts() -> None:
    plan, d = _plan(), replace(WEEK_1, mode=OFF)
    rules = rule_changes(plan, d, ZONES, DistanceUnit.MILES, TODAY)
    ruled = _applied(plan, rules)
    linked = replace(ruled.sessions[0], state=SessionState.COMPLETED, activity=a_run(1, 8))
    moved = replace(ruled.sessions[1], on=day(2, 1), state=SessionState.PLANNED)
    planned = replace(ruled.lifts[0], state=SessionState.PLANNED)
    # Linked before the link job set its state: it is done, and stays.
    unset = replace(ruled.sessions[2], activity=a_run(2, 10))
    changed = replace(
        ruled,
        sessions=(linked, moved, unset, *ruled.sessions[3:]),
        lifts=(planned, ruled.lifts[1]),
    )

    pairs, kept = restore_changes(changed, [_rule_row(*rules)], d, TODAY, rolled_from=())

    assert kept == 4
    assert [c.before.id for c in pairs if c.before] == [12, 4, 5]
    assert _applied(changed, pairs).sessions[3:] == plan.sessions[3:]


@pytest.mark.parametrize("mode", [OFF, REDUCED])
def test_after_a_roll_restore_finds_a_session_by_date_and_content(mode: DisruptionMode) -> None:
    plan, d = _plan(), _d(day(1, 1), day(1, 6), mode)
    rules = rule_changes(plan, d, ZONES, DistanceUnit.MILES, TODAY)

    def rolled(p: Plan) -> Plan:
        return replace(
            p,
            id=2,
            sessions=tuple(replace(s, id=(s.id or 0) + 100) for s in p.sessions),
            lifts=tuple(replace(s, id=(s.id or 0) + 100) for s in p.lifts),
        )

    # The roll gave new ids. Monday's lift is outside the range: skipped by a recovery block, it
    # stays skipped. The rule row holds only the runs: Friday's lift was skipped with no change.
    ruled = rolled(_applied(plan, rules))
    ruled = replace(
        ruled, lifts=(replace(ruled.lifts[0], state=SessionState.SKIPPED), ruled.lifts[1])
    )
    runs = [c for c in rules if isinstance(c.after, RunSession)]

    pairs, kept = restore_changes(ruled, [_rule_row(*runs)], d, TODAY, rolled_from={1})

    expected = rolled(plan)
    skipped = replace(expected.lifts[0], state=SessionState.SKIPPED)
    assert (_applied(ruled, pairs), kept) == (
        replace(expected, lifts=(skipped, expected.lifts[1])),
        0,
    )
    # Before `from_day`, a skipped session stays skipped too.
    later, _ = restore_changes(ruled, [_rule_row(*runs)], d, day(1, 5), rolled_from={1})
    assert [c.before.id for c in later if c.before] == [104, 105]


def _rebuilt(proposal: Proposal, d: Disruption, first_id: int) -> Plan:
    """A new plan, id 2, with the rules of `d` applied by its build."""
    ruled = apply_rules(proposal, (d,), ZONES, DistanceUnit.MILES)
    return replace(active(ruled, first_id), id=2)


def _long_runs(proposal: Proposal) -> Proposal:
    """Every run of week 1 a 14 km long run."""
    runs = tuple(
        replace(s, run_type=RunType.LONG, distance_m=14_000.0) if s.on <= day(1, 6) else s
        for s in proposal.sessions
    )
    return replace(proposal, sessions=runs)


@pytest.mark.parametrize(
    ("proposal", "first_id"),
    [
        (_long_runs(design_plan()), 1),
        (_long_runs(design_plan()), 101),
        (recovery_block(STARTS_ON, 2, TEMPLATE, ZONES, 40 * MILE_M, today=TODAY), 101),
    ],
    ids=["a rebuild with the same ids", "a rebuild with new ids", "a recovery block"],
)
def test_after_a_rebuild_or_a_block_restore_writes_nothing_of_the_old_plan(
    proposal: Proposal, first_id: int
) -> None:
    plan = _plan()
    rules = rule_changes(plan, WEEK_1, ZONES, DistanceUnit.MILES, TODAY)
    new = _rebuilt(proposal, WEEK_1, first_id)

    pairs, kept = restore_changes(new, [_rule_row(*rules)], WEEK_1, TODAY, rolled_from=())

    # Only the new plan's own skipped lifts come back; its reduced runs cannot, and stay.
    lifts = [s for s in new.lifts if inside(WEEK_1, s.on)]
    assert [c.before for c in pairs] == lifts
    assert (kept, len(rules)) == (len(rules) - len(lifts), 7)


def test_a_week_is_disrupted_when_one_of_its_days_is_in_a_range() -> None:
    weekend = _d(day(1, 6), day(2, 0))
    sick = Disruption(day(3, 6), None, SICK_MODE)

    assert [disrupted_week(STARTS_ON, (weekend,), n) for n in (1, 2, 3)] == [True, True, False]
    assert [disrupted_week(STARTS_ON, (sick,), n) for n in (2, 3, 30)] == [False, True, True]
    # An ended sick entry eases the 7 days of its ramp too.
    ended = replace(sick, ends_on=day(3, 6))
    assert [disrupted_week(STARTS_ON, (ended,), n) for n in (3, 4, 5)] == [True, True, False]


AT = datetime(2026, 12, 4, 18, tzinfo=UTC)
HALF_RESULT = Result(21_097.5, 6300, date(2026, 11, 1), "Half")


class Disrupt:
    """The design plan active on Friday before week 1 (`today`), with the runner's settings in
    miles."""

    def __init__(self, *plans: Plan, changed: bool = False) -> None:
        self.today = TODAY
        self.builds = FakePlanBuildStore()
        self.plans = FakePlanStore(self.builds, *plans)
        self.log = FakeAdjustmentStore(self.plans)
        store = FakeChangedDisruptionStore if changed else FakeDisruptionStore
        self.store = store(self.plans, self.log)
        self.results = FakeResultStore(HALF_RESULT)
        settings = FakeSettingsStore()
        settings.template = TEMPLATE
        settings.units = Units(DistanceUnit.MILES, WeightUnit.POUNDS)
        zones = PaceZoneManager(self.results, FakeActivityLookup(), lambda: TODAY, lambda: AT)
        self.niggles = FakeNiggles()
        self.manager = DisruptionManager(
            self.store,
            self.plans,
            builds=self.builds,
            zones=zones,
            settings=SettingsManager(settings),
            today=lambda: self.today,
            now=lambda: AT,
            niggles=HardInputs(self.store, lambda: self.today, self.niggles),
        )

    def active(self) -> Plan:
        plan = self.plans.active()
        assert plan is not None
        return plan

    def originals(self) -> dict[date, tuple[RunType, float, str]]:
        """The original of each run of the active plan that has one, by day."""
        plan = self.active()
        found = OriginalRuns(self.store, self.plans).of(plan)
        days = {s.id: s.on for s in plan.sessions}
        return {
            days[i]: (s.run_type, round(s.distance_m / MILE_M, 1), s.description)
            for i, s in found.items()
        }


@pytest.mark.parametrize("mode", [REDUCED, OFF])
def test_a_saved_disruption_rules_its_range_at_once_as_the_preview_showed(
    mode: DisruptionMode,
) -> None:
    disrupt = Disrupt(_plan())
    draft = replace(WEEK_1, mode=mode, reason=" Travel ")

    preview = disrupt.manager.preview(draft)
    assert (disrupt.plans.plans, disrupt.store.rows) == ([_plan()], {})
    saved = disrupt.manager.add(draft)

    [plan] = disrupt.plans.plans
    in_range = [s for s in (*plan.sessions, *plan.lifts) if s.on <= day(1, 6)]
    planned = [s for s in in_range if s.state is SessionState.PLANNED]
    if mode is REDUCED:
        # AC1: no lifting session and no hard session is left in the range.
        assert not [s for s in planned if isinstance(s, LiftingSession)]
        assert all(isinstance(s, RunSession) and s.run_type not in HARD_RUNS for s in planned)
        reason = "5 run(s) made short and easy, 2 lifting session(s) skipped"
    else:
        # AC2: off leaves no session in the range, and each is skipped.
        assert (planned, len(in_range)) == ([], 7)
        reason = "5 run(s) skipped, 2 lifting session(s) skipped"
    assert saved.disruption == replace(draft, id=1, reason="Travel")
    # 7 days with sessions to change in week 2: Claude proposes the weeks near it.
    proposal, row = disrupt.log.list()
    assert (proposal.id, proposal.status) == (saved.proposal_row_id, AdjustmentStatus.RUNNING)
    assert (row.id, row.trigger, row.status, row.kind, row.disruption_id) == (
        saved.rule_row_id,
        TriggerKind.DISRUPTION,
        AdjustmentStatus.APPLIED,
        AdjustmentKind.MAJOR,
        1,
    )
    assert row.reason == (
        f"{mode.value.capitalize()} disruption Dec 7 to Dec 13: {reason}, by rule with no approval."
    )
    assert row.changes == preview.changes
    assert (len(preview.changes), preview.kept, preview.empty, preview.proposes) == (
        7,
        (),
        False,
        True,
    )


def _pending(disrupt: Disrupt) -> None:
    disrupt.plans.plans.append(replace(_plan(), id=2, state=PlanState.PENDING))


def _building(disrupt: Disrupt) -> None:
    disrupt.builds.start(HALF, AT)


def _no_zones(disrupt: Disrupt) -> None:
    disrupt.results.results.clear()


def _stored(disrupt: Disrupt) -> None:
    disrupt.store.rows[2] = OTHER


def _heavy(disrupt: Disrupt) -> None:
    """A maintenance week 7 mi over its skeleton: its 5.5 mi threshold run is 18% of it. Reduced
    from Thursday, the week counts from its skeleton, and the run is 23% of it."""
    plan = replace(active(maintenance_plan()), event=None, kind=PlanKind.MAINTENANCE)
    miles = {day(1, 2): 5.5, day(1, 6): 13.5}
    sessions = tuple(
        replace(s, distance_m=miles[s.on] * MILE_M) if s.on in miles else s for s in plan.sessions
    )
    disrupt.plans.plans[0] = replace(plan, sessions=sessions)


@pytest.mark.parametrize(
    ("draft", "change", "error", "sentence"),
    [
        (_d(day(1, 3), day(1, 2)), None, InvalidDisruptionError, END_BEFORE_START),
        (_d(day(1, 6), day(2, 0)), _stored, InvalidDisruptionError, "overlaps .* Dec 14 to"),
        (_d(date(2027, 3, 27), date(2027, 3, 28)), None, InvalidDisruptionError, "Mar 28"),
        (WEEK_1, _pending, DisruptionRefusedError, PENDING),
        (WEEK_1, _building, DisruptionRefusedError, BUILDING),
        (WEEK_1, _no_zones, DisruptionRefusedError, NO_ZONES),
        (_d(day(1, 3), day(1, 6)), _heavy, DisruptionRefusedError, "light quality in week 1"),
    ],
)
def test_a_disruption_that_cannot_save_stores_and_changes_nothing(
    draft: Disruption,
    change: Callable[[Disrupt], None] | None,
    error: type[Exception],
    sentence: str,
) -> None:
    disrupt = Disrupt(_plan())
    if change is not None:
        change(disrupt)
    before, rows = list(disrupt.plans.plans), dict(disrupt.store.rows)

    for attempt in (disrupt.manager.preview, disrupt.manager.add):
        with pytest.raises(error, match=sentence):
            attempt(draft)

    assert (disrupt.plans.plans, disrupt.store.rows, disrupt.log.list()) == (before, rows, ())


def test_a_plan_that_changed_before_the_save_refuses_the_disruption() -> None:
    disrupt = Disrupt(_plan(), changed=True)

    with pytest.raises(DisruptionRefusedError, match=CHANGED):
        disrupt.manager.add(WEEK_1)
    disrupt.store.rows[1] = replace(WEEK_1, id=1)
    with pytest.raises(DisruptionRefusedError, match=CHANGED):
        disrupt.manager.delete(1)


def test_with_no_active_plan_a_disruption_is_stored_and_changes_nothing() -> None:
    disrupt = Disrupt()

    preview = disrupt.manager.preview(WEEK_1)
    saved = disrupt.manager.add(WEEK_1)

    assert preview.empty
    assert (saved.disruption.id, saved.rule_row_id, saved.proposal_row_id) == (1, None, None)
    assert disrupt.manager.list() == (saved.disruption,)
    assert disrupt.log.list() == ()


def test_a_range_with_no_session_yet_previews_empty_and_logs_no_row() -> None:
    disrupt = Disrupt(_plan())
    # Week 4, and the weeks near it, hold no session yet: no change, and no proposal.
    week_4 = _d(day(4, 0), day(4, 6))

    assert disrupt.manager.preview(week_4).empty
    saved = disrupt.manager.add(week_4)

    assert saved.rule_row_id is None
    assert (disrupt.plans.plans, disrupt.log.list()) == ([_plan()], ())


def _waits(disrupt: Disrupt, adjustment_id: int | None) -> None:
    """Claude's proposal waits, with a change to week 2: outside the range of week 1."""
    week_2 = _plan().sessions[5]
    disrupt.log.wait(adjustment_id or 0, [AdjustedSession(week_2, week_2)], (), (), "Ramp.")


def _status(disrupt: Disrupt, adjustment_id: int | None) -> tuple[AdjustmentStatus, str]:
    row = disrupt.log.get(adjustment_id or 0)
    assert row is not None
    return row.status, row.reason


@pytest.mark.parametrize("mode", [REDUCED, OFF])
def test_a_deleted_disruption_that_has_not_started_puts_the_sessions_back(
    mode: DisruptionMode,
) -> None:
    disrupt = Disrupt(_plan())
    saved = disrupt.manager.add(replace(WEEK_1, mode=mode))
    _waits(disrupt, saved.proposal_row_id)

    deleted = disrupt.manager.delete(saved.disruption.id or 0)

    # AC5: the plan is the plan from before, with its ids, contents and states.
    assert (deleted, disrupt.plans.plans, disrupt.store.rows) == (
        DeletedDisruption(7, 0),
        [_plan()],
        {},
    )
    assert _status(disrupt, saved.rule_row_id)[0] is AdjustmentStatus.UNDONE
    assert _status(disrupt, saved.proposal_row_id) == (AdjustmentStatus.FAILED, REMOVED)
    with pytest.raises(DisruptionNotFoundError):
        disrupt.manager.delete(saved.disruption.id or 0)


ACHILLES_7 = Niggle(TODAY, BodyPart.ACHILLES, Side.LEFT, 7, 1)


@pytest.mark.parametrize("change", ["delete", "edit"])
def test_the_sessions_that_come_back_hold_the_limits_of_an_open_niggle(change: str) -> None:
    # Monday's lift holds only exercises that the niggle rules out, with the same sets: it stays
    # skipped.
    plan = _plan()
    sets = sum(e.sets for e in plan.lifts[0].exercises)
    out = (
        LiftExercise(ExerciseKey.REVERSE_LUNGE, sets - 3, 8, 0),
        LiftExercise(ExerciseKey.SINGLE_LEG_CALF_RAISE, 3, 12, 0),
    )
    monday = replace(plan.lifts[0], exercises=out)
    disrupt = Disrupt(replace(plan, lifts=(monday, *plan.lifts[1:])))
    saved = disrupt.manager.add(replace(WEEK_1, mode=OFF))
    # The niggle is saved after the disruption: its rules leave the skipped sessions as they are.
    [plan] = disrupt.plans.plans
    disrupt.plans.plans[0] = ruled = written(
        plan, niggle_changes(plan, (ACHILLES_7,), ZONES, DistanceUnit.MILES, TODAY)
    )
    disrupt.niggles.rows.append(ACHILLES_7)

    if change == "delete":
        # The lift that the niggle keeps skipped counts as one that stays as it is.
        assert disrupt.manager.delete(saved.disruption.id or 0) == DeletedDisruption(6, 1)
    else:
        disrupt.manager.edit(saved.disruption.id or 0, WEEK_1)

    [plan] = disrupt.plans.plans
    week_1 = [s for s in (*plan.sessions, *plan.lifts) if inside(WEEK_1, s.on)]
    assert [s.state for s in plan.lifts if s.on == day(1, 0)] == [SessionState.SKIPPED]
    # The threshold run of Wednesday comes back an easy run, not the hard session it was.
    assert [s.run_type for s in plan.sessions if s.on == day(1, 2)] == [RunType.EASY]
    assert not [s for s in week_1 if breaks(s, (ACHILLES_7,), ZONES)]
    # Nothing outside the restored sessions changes, and the plan passes.
    others = [s for s in (*plan.sessions, *plan.lifts) if not inside(WEEK_1, s.on)]
    assert others == [s for s in (*ruled.sessions, *ruled.lifts) if not inside(WEEK_1, s.on)]
    kept = () if change == "delete" else (replace(WEEK_1, id=1, revision=2),)
    limited = replace(context(), disruptions=kept, niggles=(ACHILLES_7,))
    assert check(Proposal(plan.weeks, plan.sessions, plan.lifts), limited) == []


def test_a_session_linked_since_the_rules_stays_when_the_disruption_goes() -> None:
    disrupt = Disrupt(_plan())
    saved = disrupt.manager.add(replace(WEEK_1, mode=OFF))
    [plan] = disrupt.plans.plans
    linked = replace(plan.sessions[0], state=SessionState.COMPLETED, activity=a_run(1, 8))
    disrupt.plans.plans[0] = replace(plan, sessions=(linked, *plan.sessions[1:]))

    deleted = disrupt.manager.delete(saved.disruption.id or 0)

    assert deleted == DeletedDisruption(6, 1)
    [plan] = disrupt.plans.plans
    assert plan.sessions == (linked, *_plan().sessions[1:])


def _seed() -> Plan:
    """The e2e seed: a maintenance plan whose weeks 1, 3 and 4 hold an easy run on Monday, an
    8 km threshold run on Wednesday and a long run on Saturday, and weeks 3 and 4 lifts on
    Tuesday and Thursday. The threshold run is 28% of its week: the plan breaks light quality
    before any disruption."""
    week = [(0, RunType.EASY, 5_000.0), (2, RunType.THRESHOLD, 8_000.0), (5, RunType.LONG, 16e3)]
    runs = tuple(RunSession(day(w, d), t, m, ZONE_OF[t]) for w in (1, 3, 4) for d, t, m in week)
    lifts = tuple(s for s in maintenance_plan().lifts if s.on >= day(3, 0))
    plan = active(Proposal(maintenance_weeks(STARTS_ON, range(1, 5), runs, lifts), runs, lifts))
    return replace(plan, kind=PlanKind.MAINTENANCE, event=None, weekly_target_m=29_000)


SEED_WEEK_3 = Disruption(day(3, 0), day(3, 4), REDUCED, reason="Travel")


def test_a_plan_that_broke_a_rule_before_can_switch_its_disruption_to_off_or_delete_it() -> None:
    off = Disrupt(_seed())
    saved = off.manager.add(SEED_WEEK_3)
    edited = off.manager.edit(1, replace(saved.disruption, mode=OFF))
    assert edited.disruption.mode is OFF
    # The skipped threshold run will not be run: light quality leaves it out of week 3.
    [ruled] = off.plans.plans
    context = replace(maintenance_context(), disruptions=(edited.disruption,))
    failures = check(Proposal(ruled.weeks, ruled.sessions, ruled.lifts), context)
    assert (Guardrail.LIGHT_QUALITY, 3) not in {(f.guardrail, f.week) for f in failures}
    gone = Disrupt(_seed())
    gone.manager.add(SEED_WEEK_3)

    deleted = gone.manager.delete(1)

    assert (deleted, gone.plans.plans) == (DeletedDisruption(4, 0), [_seed()])


@pytest.mark.parametrize(
    ("mode", "on", "run_type", "sentence"),
    [
        (REDUCED, day(3, 3), RunType.INTERVAL, "break hard days in week 3"),
        (OFF, day(3, 2), RunType.EASY, "A run would go back to Wed Dec 23, which has another run"),
    ],
    ids=["hard days", "run on run"],
)
def test_a_delete_or_edit_that_meets_a_session_moved_since_is_refused(
    mode: DisruptionMode, on: date, run_type: RunType, sentence: str
) -> None:
    disrupt = Disrupt(_seed())
    disrupt.manager.add(_d(day(3, 2), day(3, 2), mode))
    # Since the rules, Monday's easy run became an interval run on Thursday, next to Wednesday,
    # or an easy run on Wednesday itself, beside the skipped threshold run.
    [plan] = disrupt.plans.plans
    moved = replace(plan.sessions[3], on=on, run_type=run_type)
    disrupt.plans.plans[0] = replace(plan, sessions=(*plan.sessions[:3], moved, *plan.sessions[4:]))
    before = (list(disrupt.plans.plans), dict(disrupt.store.rows), disrupt.log.list())

    with pytest.raises(DisruptionRefusedError, match=sentence):
        disrupt.manager.delete(1)
    if mode is OFF:
        with pytest.raises(DisruptionRefusedError, match=sentence):
            disrupt.manager.edit(1, _d(day(3, 2), day(3, 2)))

    assert (disrupt.plans.plans, disrupt.store.rows, disrupt.log.list()) == before


def _new_ids(plan: Plan, rolls: int = 1) -> Plan:
    """The plan as `rolls` weekly rolls copy it, one after another: new plan and session ids."""
    for _ in range(rolls):
        plan_id = plan.id
        plan = replace(
            plan,
            id=plan_id + 1,
            sessions=tuple(replace(s, id=(s.id or 0) + 100) for s in plan.sessions),
            lifts=tuple(replace(s, id=(s.id or 0) + 100) for s in plan.lifts),
            rolled_from_id=plan_id,
        )
    return plan


@pytest.mark.parametrize("rolls", [0, 1, 2], ids=["a rebuild", "a roll", "two rolls"])
def test_after_a_rebuild_a_delete_writes_nothing_of_the_old_plan_and_after_a_roll_it_does(
    *, rolls: int
) -> None:
    disrupt = Disrupt(_plan())
    saved = disrupt.manager.add(WEEK_1)
    [old] = disrupt.plans.plans
    new = _new_ids(old, rolls) if rolls else _rebuilt(_long_runs(design_plan()), WEEK_1, 101)
    # The rule rows stay on the first plan; each roll replaces the plan before it.
    between = [replace(_new_ids(old, n), state=PlanState.REPLACED) for n in range(rolls)]
    disrupt.plans.plans = (
        [*between, new] if rolls else [replace(old, state=PlanState.REPLACED), new]
    )

    deleted = disrupt.manager.delete(saved.disruption.id or 0)

    active = disrupt.plans.active()
    if rolls:
        assert (deleted, active) == (DeletedDisruption(7, 0), _new_ids(_plan(), rolls))
        return
    # Only the rebuilt plan's own skipped lifts come back; its 5 reduced runs stay.
    assert deleted == DeletedDisruption(2, 5)
    assert active is not None
    assert active.sessions == new.sessions
    assert all(s.state is SessionState.PLANNED for s in active.lifts)


WEEK_1_ORIGINALS = {
    day(1, 1): (RunType.EASY, 5, ""),
    day(1, 2): (RunType.THRESHOLD, 5, "2 x 2 mi at threshold"),
    day(1, 3): (RunType.EASY, 4, ""),
    day(1, 5): (RunType.EASY, 4, ""),
    day(1, 6): (RunType.LONG, 8, ""),
}


def test_a_run_that_a_disruption_changed_keeps_its_original() -> None:
    disrupt = Disrupt(_plan())
    disrupt.manager.add(WEEK_1)

    assert disrupt.originals() == WEEK_1_ORIGINALS
    # The steps of the hard session come with it.
    plan = disrupt.active()
    found = OriginalRuns(disrupt.store, disrupt.plans).of(plan)
    assert found[plan.sessions[1].id or 0].steps == _plan().sessions[1].steps
    # The original stays when the short run is done, or its day passes.
    ran = replace(plan.sessions[0], state=SessionState.COMPLETED, activity=a_run(1, 8))
    missed = replace(plan.sessions[1], state=SessionState.MISSED)
    disrupt.plans.plans[0] = replace(plan, sessions=(ran, missed, *plan.sessions[2:]))
    assert disrupt.originals() == WEEK_1_ORIGINALS
    # After an edit it is still the run from before any rule: Sunday's run came back.
    disrupt.manager.edit(1, replace(WEEK_1, ends_on=day(1, 5)))
    del (left := dict(WEEK_1_ORIGINALS))[day(1, 6)]
    assert disrupt.originals() == left


@pytest.mark.parametrize("rolls", [0, 1])
def test_an_edit_keeps_the_original_of_a_run_done_today_and_of_the_past_days(*, rolls: int) -> None:
    disrupt = Disrupt(_plan())
    disrupt.manager.add(WEEK_1)
    old = disrupt.active()
    plan = _new_ids(old, rolls)
    # On Wednesday, Tuesday's run was missed and today's is done.
    disrupt.today = day(1, 2)
    missed = replace(plan.sessions[0], state=SessionState.MISSED)
    ran = replace(plan.sessions[1], state=SessionState.COMPLETED, activity=a_run(1, 9))
    plan = replace(plan, sessions=(missed, ran, *plan.sessions[2:]))
    disrupt.plans.plans = [*([replace(old, state=PlanState.REPLACED)] if rolls else []), plan]

    disrupt.manager.edit(1, replace(WEEK_1, ends_on=day(1, 2)))

    assert disrupt.originals() == {on: WEEK_1_ORIGINALS[on] for on in (day(1, 1), day(1, 2))}


def test_a_skipped_run_or_one_that_no_rule_changed_has_no_original() -> None:
    disrupt = Disrupt(_plan())
    assert disrupt.originals() == {}
    # Off keeps the content of each run that it skips.
    disrupt.manager.add(replace(WEEK_1, mode=OFF))
    assert disrupt.originals() == {}


@pytest.mark.parametrize("rolls", [0, 1, 2], ids=["a rebuild", "a roll", "two rolls"])
def test_the_original_stays_after_a_roll_and_is_unknown_after_a_rebuild(*, rolls: int) -> None:
    disrupt = Disrupt(_plan())
    disrupt.manager.add(WEEK_1)
    old = disrupt.active()
    new = _new_ids(old, rolls) if rolls else _rebuilt(_long_runs(design_plan()), WEEK_1, 1)
    between = [replace(_new_ids(old, n), state=PlanState.REPLACED) for n in range(max(rolls, 1))]
    ran = replace(new.sessions[4], state=SessionState.COMPLETED, activity=a_run(1, 13))
    disrupt.plans.plans = [*between, replace(new, sessions=(*new.sessions[:4], ran))]

    assert disrupt.originals() == (WEEK_1_ORIGINALS if rolls else {})


def test_a_disruption_lists_the_long_runs_and_hard_sessions_that_it_took() -> None:
    disrupt = Disrupt(_plan())
    for mode in (REDUCED, OFF):
        if disrupt.store.rows:
            disrupt.manager.edit(1, replace(WEEK_1, mode=mode))
        else:
            disrupt.manager.add(WEEK_1)
        [summary] = disrupt.manager.summaries()
        lost = [(s.on, s.run_type, round(s.distance_m / MILE_M, 1)) for s in summary.lost]
        assert lost == [(day(1, 2), RunType.THRESHOLD, 5), (day(1, 6), RunType.LONG, 8)]


def test_an_edit_from_reduced_to_off_puts_the_runs_back_then_skips_them() -> None:
    disrupt = Disrupt(_plan())
    saved = disrupt.manager.add(WEEK_1)
    _waits(disrupt, saved.proposal_row_id)
    off = replace(WEEK_1, mode=OFF)

    preview = disrupt.manager.preview(off, saved.disruption.id)
    edited = disrupt.manager.edit(saved.disruption.id or 0, off)

    [plan] = disrupt.plans.plans
    assert [*plan.sessions, *plan.lifts] == _after(_plan(), off)
    assert edited.disruption == replace(off, id=1, revision=2)
    # The dialog shows the reduced runs as they are now, then skipped.
    assert [c.before for c in preview.changes] == [
        s for s in _after(_plan(), WEEK_1) if s.on <= day(1, 6) and isinstance(s, RunSession)
    ]
    assert (_status(disrupt, saved.rule_row_id)[0], _status(disrupt, saved.proposal_row_id)) == (
        AdjustmentStatus.UNDONE,
        (AdjustmentStatus.FAILED, PROPOSAL_ENDED),
    )
    rule = disrupt.log.get(edited.rule_row_id or 0)
    assert rule is not None
    assert rule.changes == rule_changes(_plan(), off, ZONES, DistanceUnit.MILES, TODAY)
    proposal = disrupt.log.by_key("disruption:1:2")
    assert proposal is not None
    assert (proposal.id, proposal.status) == (edited.proposal_row_id, AdjustmentStatus.RUNNING)
    assert preview.proposes


def test_a_started_disruption_ends_early_and_its_past_days_stay() -> None:
    thursday = day(1, 3)
    disrupt = Disrupt(_plan())
    saved = disrupt.manager.add(WEEK_1)
    disrupt.today = WEEK_1.starts_on
    with pytest.raises(DisruptionRefusedError, match=HAS_STARTED):
        disrupt.manager.delete(1)
    disrupt.today = thursday
    early = replace(saved.disruption, ends_on=thursday)
    # The runner ran Tuesday's reduced run, and Wednesday's was missed.
    [plan] = disrupt.plans.plans
    ran = replace(plan.sessions[0], state=SessionState.COMPLETED, activity=a_run(1, 8))
    missed = replace(plan.sessions[1], state=SessionState.MISSED)
    disrupt.plans.plans[0] = replace(plan, sessions=(ran, missed, *plan.sessions[2:]))

    edited = disrupt.manager.edit(1, early)

    # The new rule row logs the changes of Monday to Wednesday again: they still hold.
    old_row, new_row = (
        disrupt.log.get(saved.rule_row_id or 0),
        disrupt.log.get(edited.rule_row_id or 0),
    )
    assert old_row is not None
    assert new_row is not None
    past = [c for c in old_row.changes if c.after is not None and c.after.on < thursday]
    assert len(past) == 3
    assert [c for c in new_row.changes if c.after is not None and c.after.on < thursday] == past
    # Monday to Wednesday stay as they are; Thursday stays in the range; the weekend comes back.
    [plan] = disrupt.plans.plans
    reduced = {s.id: s for s in _after(_plan(), WEEK_1)} | {1: ran, 2: missed}
    expected = [
        reduced[s.id] if s.on <= thursday else s for s in (*_plan().sessions, *_plan().lifts)
    ]
    assert [*plan.sessions, *plan.lifts] == expected
    with pytest.raises(DisruptionRefusedError, match=HAS_STARTED):
        disrupt.manager.delete(1)
    # A delete is refused once it has started; a second edit puts back from today on only.
    off = disrupt.manager.edit(1, replace(early, mode=OFF))
    [plan] = disrupt.plans.plans
    assert [*plan.sessions, *plan.lifts] == [
        s if s.on < thursday else _after(_plan(), off.disruption, thursday)[i]
        for i, s in enumerate(expected)
    ]


def test_a_new_reason_changes_no_session_and_starts_no_proposal() -> None:
    disrupt = Disrupt(_plan())
    saved = disrupt.manager.add(WEEK_1)
    before = (list(disrupt.plans.plans), disrupt.log.list())

    edited = disrupt.manager.edit(1, replace(saved.disruption, reason="Work trip"))

    assert edited == SavedDisruption(replace(saved.disruption, reason="Work trip"), None, None)
    assert (list(disrupt.plans.plans), disrupt.log.list()) == before


@pytest.mark.parametrize("change", [_pending, _building, _no_zones])
def test_a_refused_edit_or_delete_changes_nothing(change: Callable[[Disrupt], None]) -> None:
    disrupt = Disrupt(_plan())
    disrupt.manager.add(WEEK_1)
    change(disrupt)
    before = (list(disrupt.plans.plans), dict(disrupt.store.rows), disrupt.log.list())

    with pytest.raises(DisruptionRefusedError):
        disrupt.manager.edit(1, replace(WEEK_1, mode=OFF))
    with pytest.raises(DisruptionRefusedError):
        disrupt.manager.delete(1)
    with pytest.raises(DisruptionNotFoundError):
        disrupt.manager.edit(9, WEEK_1)
    # A sick entry changes from its own entry, never here.
    disrupt.store.rows[2] = replace(OTHER, mode=SICK_MODE)
    with pytest.raises(DisruptionRefusedError, match=SICK_ENTRY):
        disrupt.manager.delete(2)
    del disrupt.store.rows[2]

    assert (disrupt.plans.plans, disrupt.store.rows, disrupt.log.list()) == before


SICK_DAY = day(1, 2)
"""Wednesday of week 1, the third day of a sick entry from Monday."""
OPEN = Disruption(day(1, 0), None, SICK_MODE, 3)


@pytest.mark.parametrize(
    ("starts_on", "others", "sentence"),
    [
        (day(1, 3), (), FUTURE_START),
        (day(0, 1), (), OLD_START),
        (day(0, 2), (OPEN,), "You are sick since Dec 7. Mark well again first."),
        (day(1, 1), (replace(OPEN, starts_on=day(0, 4), ends_on=day(1, 1)),), "Dec 4 to Dec 8."),
        # Well again by mistake: the entry that ended today cannot open again.
        (day(1, 1), (replace(OPEN, ends_on=SICK_DAY),), WELL_TODAY),
        (day(0, 2), (replace(OPEN, starts_on=day(0, 1), ends_on=day(0, 1)),), None),
        (SICK_DAY, (STARTED, WEEK_1, OTHER), None),
    ],
)
def test_a_sick_entry_starts_up_to_7_days_back_and_one_is_open_at_most(
    starts_on: date, others: tuple[Disruption, ...], sentence: str | None
) -> None:
    if sentence is None:
        # It may overlap a disruption of another mode, started or not.
        assert check_sick(starts_on, others, SICK_DAY) == Disruption(starts_on, None, SICK_MODE)
        return
    with pytest.raises(InvalidDisruptionError, match=sentence) as raised:
        check_sick(starts_on, others, SICK_DAY)
    # An overlap with an ended sick entry is an overlap, as the store says it.
    overlaps = sentence.endswith("Dec 8.") or sentence == WELL_TODAY
    assert isinstance(raised.value, DisruptionOverlapError) == overlaps


def test_two_open_sick_entries_overlap_and_an_open_one_ends_today_as_of_today() -> None:
    later = replace(OPEN, id=4, starts_on=day(3, 0))
    ended = replace(OPEN, id=5, starts_on=day(0, 0), ends_on=day(0, 2))

    # AC5: the store checks the overlap again when it saves.
    assert overlap(later, (OPEN,)) == "This range overlaps the disruption of Dec 7 on."
    # It is marked still open: no ramp follows it yet.
    up_to_today = replace(OPEN, ends_on=SICK_DAY, still_open=True)
    assert as_of((ended, OPEN, OTHER), SICK_DAY) == (ended, up_to_today, OTHER)


def test_a_sick_entry_wins_over_a_reduced_range_on_its_days() -> None:
    plan = _plan()
    proposal = Proposal(plan.weeks, plan.sessions, plan.lifts)
    sick = replace(OPEN, ends_on=SICK_DAY)

    ruled = apply_rules(proposal, (WEEK_1, sick), ZONES, DistanceUnit.MILES)

    states = {s.on: s.state for s in ruled.sessions if s.on <= day(1, 3)}
    assert states == {
        day(1, 1): SessionState.SKIPPED,
        day(1, 2): SessionState.SKIPPED,
        day(1, 3): SessionState.PLANNED,
    }
    # From Thursday on, the reduced range rules: the run is short and easy.
    assert ruled.sessions[2].description == REDUCED_RUN


def test_each_sick_day_skips_its_open_sessions_and_later_days_stay_planned() -> None:
    plan = _plan()
    # Tuesday's run is missed since, Monday's lift has a hand mark, and Wednesday holds a linked
    # run and a race besides the threshold run of today.
    missed = replace(plan.sessions[0], state=SessionState.MISSED)
    marked = replace(
        plan.lifts[0],
        state=SessionState.COMPLETED,
        mark=HandMark(30, datetime(2026, 12, 7, 18, tzinfo=UTC)),
    )
    linked = replace(plan.sessions[2], id=98, on=SICK_DAY, activity=a_run(1, 8))
    on_race = replace(race(RACE_A), on=SICK_DAY, id=99)
    plan = replace(
        plan,
        sessions=(missed, plan.sessions[1], linked, on_race, *plan.sessions[2:]),
        lifts=(marked, plan.lifts[1]),
        mobility=(MobilitySession(SICK_DAY, 20, id=100),),
    )

    pairs = sick_changes(plan, OPEN, SICK_DAY)

    # AC1 and AC3: Tuesday's missed run and today's threshold run are skipped, as they are.
    skipped = SessionState.SKIPPED
    assert pairs == tuple(
        AdjustedSession(s, replace(s, state=skipped)) for s in (missed, plan.sessions[1])
    )
    # AC2: Thursday stays planned until its day; an ended entry skips no later day.
    assert [c.before.id for c in sick_changes(plan, OPEN, day(1, 3)) if c.before] == [1, 2, 3]
    ended = replace(OPEN, ends_on=day(1, 1))
    assert [c.before.id for c in sick_changes(plan, ended, day(1, 3)) if c.before] == [1]


def _ramped(plan: Plan, ended: Disruption, *others: Disruption) -> tuple[Plan, float]:
    """The plan after the ramp from the end day of `ended`, and the volume of the week before."""
    ramp = ramp_changes(plan, ended, others, DistanceUnit.MILES, ended.ends_on or TODAY)
    after = _applied(plan, ramp.changes)
    last = (ended.ends_on or TODAY) + timedelta(days=7)
    days = [s for s in after.sessions if (ended.ends_on or TODAY) < s.on <= last]
    planned = sum(s.distance_m for s in days if s.state is SessionState.PLANNED)
    assert ramp.ramp_m == pytest.approx(planned)
    return after, ramp.level_m


@pytest.mark.parametrize(
    ("plan", "ended", "level_mi", "ramp_mi"),
    [
        # Sick in week 1: the week before is the baseline, 24 mi, and the 7 days hold 26 mi.
        pytest.param(_plan(), _d(day(1, 0), day(1, 1), SICK_MODE), 24, 16.5, id="event"),
        pytest.param(
            active(maintenance_plan()),
            _d(day(2, 1), day(2, 1), SICK_MODE),
            24,
            16.6,
            id="maintenance",
        ),
        # A light week before: 12 mi for 24 mi in the 7 days, so each run is 35% of its own.
        pytest.param(
            active(maintenance_plan((12, 24, 24, 24))),
            _d(day(2, 0), day(2, 1), SICK_MODE),
            12,
            8.1,
            id="light week before",
        ),
    ],
)
def test_the_ramp_after_sick_holds_less_than_the_week_before(
    plan: Plan, ended: Disruption, level_mi: float, ramp_mi: float
) -> None:
    after, level = _ramped(plan, ended)

    last = (ended.ends_on or TODAY) + timedelta(days=7)
    runs = [s for s in after.sessions if (ended.ends_on or TODAY) < s.on <= last]
    # AC4: the first week after the sick entry has less volume than the week before it.
    assert level == pytest.approx(level_mi * MILE_M)
    assert sum(s.distance_m for s in runs) == pytest.approx(ramp_mi * MILE_M)
    assert sum(s.distance_m for s in runs) <= 0.7 * level
    assert all(s.run_type not in HARD_RUNS for s in runs)
    assert [s.run_type for s in runs if s.run_type is RunType.LONG] == [RunType.LONG]
    # Every other session stays as it was, and so does the skeleton.
    old = {s.id: s for s in plan.sessions}
    assert [s for s in after.sessions if s not in runs] == [
        old[s.id] for s in after.sessions if s not in runs
    ]
    assert after.weeks == plan.weeks


def test_a_hard_session_ramps_to_an_easy_run_and_a_tiny_run_is_skipped() -> None:
    plan = active(maintenance_plan((12, 24, 24, 24)))
    tiny = replace(plan.sessions[7], distance_m=0.2 * MILE_M)
    plan = replace(plan, sessions=(*plan.sessions[:7], tiny, *plan.sessions[8:]))
    ended = _d(day(2, 0), day(2, 1), SICK_MODE)
    # Saturday is in an off range: it stays as it is.
    off = _d(day(2, 5), day(2, 5), OFF)

    ramp = ramp_changes(plan, ended, (off,), DistanceUnit.MILES, day(2, 1))

    by_day = {c.before.on: c.after for c in ramp.changes if c.before}
    threshold = by_day[day(2, 2)]
    assert isinstance(threshold, RunSession)
    assert (threshold.run_type, threshold.pace_zone, threshold.description) == (
        RunType.EASY,
        ZONE_OF[RunType.EASY],
        RAMP_RUN,
    )
    assert day(2, 5) not in by_day
    # Thursday's 0.2 mi at 49% floors to 0: the run is skipped as it was.
    assert by_day[tiny.on] == replace(tiny, state=SessionState.SKIPPED)
    assert ramp_reason(ended, ramp) == (
        "Well again after 2 day(s) sick: 4 run(s) easier and shorter for the next 7 days, at "
        "most 70% of the week before, by rule with no approval."
    )


def test_a_race_on_a_ramp_day_stays_and_takes_its_part_of_the_ramp() -> None:
    plan = active(tune_up_plan())
    ended = _d(day(1, 0), day(1, 1), SICK_MODE)

    ramp = ramp_changes(plan, ended, (), DistanceUnit.MILES, day(1, 1))

    # Race A, 10K on Sunday, stays as it is, and the eased runs fit in what is left of 70%.
    assert RACE_A.run_on not in {c.before.on for c in ramp.changes if c.before}
    assert ramp.ramp_m > 0
    assert ramp.ramp_m + RACE_A.distance_m <= 0.7 * ramp.level_m


def test_a_second_ramp_never_eases_a_run_that_the_first_ramp_eased() -> None:
    first = _d(day(1, 0), day(1, 1), SICK_MODE)
    eased, _ = _ramped(_plan(), first)
    # Sick again on Friday, in the first ramp, and well again the same day.
    second = _d(day(1, 4), day(1, 4), SICK_MODE)
    sick = _applied(eased, sick_changes(eased, second, day(1, 4)))

    ramp = ramp_changes(sick, second, (first,), DistanceUnit.MILES, day(1, 4))

    # The days left of the first ramp keep its runs; the runs after it are eased once.
    changed = sorted(c.before.on for c in ramp.changes if c.before)
    assert changed[0] > day(1, 8)
    after = _applied(sick, ramp.changes)
    runs = [s for s in after.sessions if day(1, 4) < s.on <= day(1, 11)]
    planned = sum(s.distance_m for s in runs if s.state is SessionState.PLANNED)
    assert ramp.ramp_m == pytest.approx(planned)
    assert planned <= 0.7 * ramp.level_m


def test_with_no_open_run_or_no_week_before_the_ramp_is_plain() -> None:
    plan = _plan()
    ended = _d(day(2, 6), day(2, 6), SICK_MODE)

    # The design plan holds no session after week 2.
    empty = ramp_changes(plan, ended, (), DistanceUnit.MILES, day(2, 6))
    assert (empty.changes, empty.ramp_m) == ((), 0.0)
    # With no baseline, sick in week 1 ramps at 70%: AC4 cannot hold with no earlier volume.
    none = replace(plan, baseline_weekly_m=0)
    ramp = ramp_changes(
        none, _d(day(1, 0), day(1, 1), SICK_MODE), (), DistanceUnit.MILES, day(1, 1)
    )
    assert (ramp.level_m, round(ramp.ramp_m / MILE_M, 1)) == (0, 18.2)


class Sick:
    """The given plans, and the runner's settings in miles, on Wednesday of week 1 (`today`)."""

    def __init__(self, *plans: Plan) -> None:
        self.today = SICK_DAY
        builds = FakePlanBuildStore()
        self.plans = FakePlanStore(builds, *plans)
        self.log = FakeAdjustmentStore(self.plans)
        self.store = FakeSickStore(self.plans, self.log)
        self.settings = FakeSettingsStore()
        self.settings.template = TEMPLATE
        self.settings.units = Units(DistanceUnit.MILES, WeightUnit.POUNDS)
        self.results = FakeResultStore(HALF_RESULT)
        zones = PaceZoneManager(self.results, FakeActivityLookup(), lambda: TODAY, lambda: AT)
        self.niggles = FakeNiggles()
        self.manager = SickManager(
            self.store,
            self.plans,
            zones=zones,
            settings=SettingsManager(self.settings),
            today=lambda: self.today,
            now=lambda: AT,
            niggles=HardInputs(self.store, lambda: self.today, self.niggles),
        )
        self.disruptions = DisruptionManager(
            self.store,
            self.plans,
            builds=builds,
            zones=zones,
            settings=SettingsManager(self.settings),
            today=lambda: self.today,
            now=lambda: AT,
        )

    def states(self) -> dict[date, set[SessionState]]:
        plan = self.plans.plans[0]
        states: dict[date, set[SessionState]] = {}
        for s in (*plan.sessions, *plan.lifts):
            states.setdefault(s.on, set()).add(s.state)
        return states


def test_logging_sick_skips_the_days_so_far_and_each_later_day_when_it_comes() -> None:
    plan = _plan()
    # Tuesday's run was missed while the app was down.
    sick = Sick(
        replace(
            plan,
            sessions=(replace(plan.sessions[0], state=SessionState.MISSED), *plan.sessions[1:]),
        )
    )

    saved = sick.manager.start(day(1, 0))

    skipped, planned = {SessionState.SKIPPED}, {SessionState.PLANNED}
    # AC1 and AC3: Monday's lift, Tuesday's missed run and today's run are skipped; AC2: Thursday
    # stays planned.
    states = sick.states()
    assert [states[day(1, n)] for n in range(4)] == [skipped, skipped, skipped, planned]
    assert (saved.disruption, sick.manager.current()) == (
        replace(OPEN, id=1, revision=1),
        saved.disruption,
    )
    (row,) = sick.log.list()
    assert (row.id, row.status, row.disruption_id) == (
        saved.rule_row_id,
        AdjustmentStatus.APPLIED,
        1,
    )
    assert row.reason == (
        "Sick disruption Dec 7 on: 2 run(s) skipped, 1 lifting session(s) skipped, by rule with "
        "no approval."
    )
    # AC5: one sick entry is open at most.
    with pytest.raises(InvalidDisruptionError, match="You are sick since Dec 7"):
        sick.manager.start(SICK_DAY)
    # The job writes nothing more today. After two days down, it skips both in one row, once.
    sick.manager.skip_days()
    sick.today = day(1, 4)
    sick.manager.skip_days()
    sick.manager.skip_days()
    states = sick.states()
    assert [states[day(1, n)] for n in (3, 4, 5)] == [skipped, skipped, planned]
    assert len(sick.log.list()) == 2


def test_well_again_ends_the_entry_today_and_ramps_back_as_the_preview_showed() -> None:
    sick = Sick(_plan())
    sick.manager.start(day(1, 0))
    before = (list(sick.plans.plans), sick.log.list(), dict(sick.store.rows))

    preview = sick.manager.ramp()
    assert (list(sick.plans.plans), sick.log.list(), dict(sick.store.rows)) == before
    well = sick.manager.well()

    assert (well.ramp, well.entry.ends_on, sick.manager.current()) == (preview, SICK_DAY, None)
    # AC4: the 7 days after hold easy runs only, less than the 24 mi week before.
    runs = [s for s in sick.plans.plans[0].sessions if SICK_DAY < s.on <= day(2, 2)]
    planned = [s for s in runs if s.state is SessionState.PLANNED]
    assert sum(s.distance_m for s in planned) == pytest.approx(well.ramp.ramp_m)
    assert well.ramp.ramp_m < well.ramp.level_m == pytest.approx(24 * MILE_M)
    assert not [s for s in runs if s.run_type in HARD_RUNS]
    row = sick.log.list()[0]
    assert row.changes == preview.changes
    assert row.reason == (
        "Well again after 3 day(s) sick: 5 run(s) easier and shorter for the next 7 days, at "
        "most 70% of the week before, by rule with no approval."
    )
    # An ended entry skips nothing more, and cannot end again.
    sick.today = day(1, 3)
    sick.manager.skip_days()
    assert len(sick.log.list()) == 2
    with pytest.raises(DisruptionNotFoundError):
        sick.manager.well()


def test_the_ramp_keeps_nothing_that_an_open_niggle_rules_out() -> None:
    plan = _plan()
    strides = tuple(
        replace(s, description="Easy with 6 strides") if s.on == day(1, 3) else s
        for s in plan.sessions
    )
    sick = Sick(replace(plan, sessions=strides))
    sick.manager.start(day(1, 0))
    niggle = replace(ACHILLES_7, severity=3, starts_on=SICK_DAY)
    sick.niggles.rows.append(niggle)

    well = sick.manager.well()

    eased = {c.after.on: c.after for c in well.ramp.changes if isinstance(c.after, RunSession)}
    assert eased[day(1, 3)].description == NIGGLE_RUN
    assert not [s for s in eased.values() if breaks(s, (niggle,), ZONES)]


def test_a_ramp_that_would_break_a_guardrail_ends_the_entry_with_no_ramp() -> None:
    plan = _plan()
    # 10 mi of repetitions take 67 min; 7 mi at an easy pace would take 75, over the 70 min limit.
    rep = RunType.REPETITION
    sessions = tuple(
        replace(s, run_type=rep, pace_zone=ZONE_OF[rep], distance_m=10 * MILE_M)
        if s.on == day(2, 2)
        else s
        for s in plan.sessions
    )
    sick = Sick(replace(plan, sessions=sessions, baseline_weekly_m=40 * MILE_M))
    sick.settings.template = replace(TEMPLATE, max_session_min=70)
    sick.manager.start(day(1, 0))
    before = sick.plans.plans[0].sessions

    preview = sick.manager.ramp()
    well = sick.manager.well()

    # The runner can still mark well again: the entry ends, and the next days stay as they were.
    assert (well.ramp, well.entry.ends_on, sick.manager.current()) == (preview, SICK_DAY, None)
    assert (well.ramp.changes, well.ramp.refused) == (
        (),
        "The ramp would break session length in week 2, so well again eases no run.",
    )
    assert [s for s in sick.plans.plans[0].sessions if s.on > SICK_DAY] == [
        s for s in before if s.on > SICK_DAY
    ]
    assert len(sick.log.list()) == 1


@pytest.mark.parametrize(
    "plans", [(replace(_plan(), kind=PlanKind.RECOVERY),), ()], ids=["recovery block", "no plan"]
)
def test_a_recovery_block_or_no_plan_has_no_ramp(plans: tuple[Plan, ...]) -> None:
    sick = Sick(*plans)
    sick.manager.start(day(1, 0))

    well = sick.manager.well()

    # A recovery block's sick days are skipped too; with no plan only the entry is stored.
    assert (well.ramp.changes, well.entry.ends_on) == ((), SICK_DAY)
    assert len(sick.log.list()) == len(plans)
    # The dialog says why a recovery block has no ramp; with no plan there is nothing to ease.
    assert well.ramp.refused == (RAMP_RECOVERY if plans else "")
    # With no pace zones there is no ramp either, and the dialog says why.
    if plans:
        no_zones = Sick(_plan())
        no_zones.results.results.clear()
        no_zones.manager.start(day(1, 0))
        assert no_zones.manager.well().ramp.refused == RAMP_NO_ZONES


def test_a_disruption_added_while_sick_reads_the_sick_entry_up_to_today() -> None:
    disrupt = Disrupt(_plan())
    # Sick since Wednesday before week 1, and still open.
    disrupt.store.rows[9] = Disruption(date(2026, 12, 2), None, SICK_MODE, 9)

    preview = disrupt.manager.preview(WEEK_1)

    # Read raw, the open entry would hold every later day: nothing near would be movable.
    assert (len(preview.changes), preview.proposes) == (7, True)


def test_an_edit_while_sick_keeps_today_skipped() -> None:
    disrupt = Disrupt(_plan())
    off = replace(WEEK_1, starts_on=day(1, 1), mode=OFF)
    disrupt.manager.add(off)
    disrupt.today = day(1, 3)
    # Sick since today, Thursday: its run, skipped by the off range, stays skipped.
    disrupt.store.rows[9] = Disruption(day(1, 3), None, SICK_MODE, 9)

    disrupt.manager.edit(1, replace(off, id=1, mode=REDUCED))

    states = {s.on: s.state for s in disrupt.plans.plans[0].sessions if s.on <= day(1, 6)}
    assert [states[day(1, n)] for n in (3, 5)] == [SessionState.SKIPPED, SessionState.PLANNED]
