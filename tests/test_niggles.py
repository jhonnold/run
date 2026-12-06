from collections.abc import Callable
from dataclasses import replace
from datetime import UTC, date, datetime

import pytest

from run_app.disruptions import apply_rules, easy_m
from run_app.errors import InvalidNiggleError, NiggleRefusedError
from run_app.managers.disruptions import BUILDING, NO_ZONES, PENDING
from run_app.managers.niggles import NiggleManager
from run_app.managers.pace_zones import PaceZoneManager
from run_app.managers.settings import SettingsManager
from run_app.models import (
    Activity,
    ActivityType,
    AdjustedSession,
    BodyPart,
    Disruption,
    DisruptionMode,
    DistanceUnit,
    ExerciseKey,
    HandMark,
    LiftingSession,
    MobilitySession,
    Niggle,
    PaceZoneName,
    Plan,
    PlanKind,
    PlanState,
    Proposal,
    Result,
    RunSession,
    RunType,
    SessionState,
    Side,
    Units,
    WeightUnit,
)
from run_app.niggles import (
    FUTURE_START,
    NIGGLE_RUN,
    OLD_START,
    RESOLVED,
    SEVERITY,
    apply_niggles,
    breaks,
    check_niggle,
    from_today,
    kept_niggled,
    limit_lines,
    name,
    niggle_changes,
    niggle_reason,
    niggled,
    niggled_week,
)
from run_app.plan import ZONE_OF
from tests.fakes import (
    FakeActivityLookup,
    FakeAdjustmentStore,
    FakeNiggleStore,
    FakePlanBuildStore,
    FakePlanStore,
    FakeResultStore,
    FakeSettingsStore,
)
from tests.plans import HALF, MILE_M, STARTS_ON, ZONES, active, day, lift, maintenance_plan, run

TODAY = date(2026, 12, 9)
ACHILLES = Niggle(TODAY, BodyPart.ACHILLES, Side.LEFT, 3)


@pytest.mark.parametrize(
    ("draft", "editing", "sentence"),
    [
        (Niggle(TODAY, BodyPart.KNEE, Side.LEFT, 0), None, SEVERITY),
        (Niggle(TODAY, BodyPart.KNEE, Side.LEFT, 11), None, SEVERITY),
        (Niggle(date(2026, 12, 10), BodyPart.KNEE, Side.LEFT, 3), None, FUTURE_START),
        (Niggle(date(2026, 11, 10), BodyPart.KNEE, Side.LEFT, 3), None, OLD_START),
        # The same body part and side as an open niggle: update it instead.
        (
            Niggle(TODAY, BodyPart.ACHILLES, Side.LEFT, 5),
            None,
            "Your left Achilles niggle is open since Dec 2. Update its severity instead.",
        ),
        # Severity first, then whether the stored niggle can change.
        (Niggle(TODAY, BodyPart.ACHILLES, Side.LEFT, 0), None, SEVERITY),
        (
            Niggle(TODAY, BodyPart.KNEE, Side.LEFT, 4),
            Niggle(date(2026, 11, 1), BodyPart.KNEE, Side.LEFT, 3, 2, TODAY),
            RESOLVED,
        ),
    ],
)
def test_a_niggle_with_a_problem_is_refused_with_its_sentence(
    draft: Niggle, editing: Niggle | None, sentence: str
) -> None:
    others = [Niggle(date(2026, 12, 2), BodyPart.ACHILLES, Side.LEFT, 3, 1)]

    with pytest.raises(InvalidNiggleError) as raised:
        check_niggle(draft, others, TODAY, editing=editing)

    assert str(raised.value) == sentence


def test_a_niggle_may_start_up_to_28_days_back_and_one_per_body_part_and_side_is_open() -> None:
    open_left = Niggle(date(2026, 12, 2), BodyPart.ACHILLES, Side.LEFT, 3, 1)
    resolved_right = Niggle(date(2026, 12, 2), BodyPart.ACHILLES, Side.RIGHT, 3, 2, TODAY)
    others = [open_left, resolved_right]
    right = Niggle(date(2026, 11, 11), BodyPart.ACHILLES, Side.RIGHT, 7)

    assert check_niggle(right, others, TODAY) == right
    both = Niggle(TODAY, BodyPart.ACHILLES, Side.BOTH, 1)
    assert check_niggle(both, others, TODAY) == both
    # An update keeps the start date, even one older than 28 days now.
    old = Niggle(date(2026, 10, 1), BodyPart.KNEE, Side.LEFT, 3, 3)
    assert check_niggle(Niggle(TODAY, BodyPart.HIP, Side.RIGHT, 8), others, TODAY, editing=old) == (
        Niggle(date(2026, 10, 1), BodyPart.KNEE, Side.LEFT, 8, 3)
    )


def test_a_niggle_is_named_by_its_side_and_body_part() -> None:
    assert name(ACHILLES) == "Left Achilles"
    assert name(Niggle(TODAY, BodyPart.KNEE, Side.RIGHT, 3)) == "Right knee"
    assert name(Niggle(TODAY, BodyPart.BACK, Side.BOTH, 3)) == "Back (both sides)"


def test_the_limits_grow_with_the_severity_and_combine_across_niggles() -> None:
    assert limit_lines([]) == ()
    assert limit_lines([ACHILLES]) == (
        "No hills and no strides",
        "Long run at most 75 min",
        "No Bulgarian split squat, Reverse lunge, Step-up, Single-leg calf raise, Box jump",
    )
    knee = Niggle(TODAY, BodyPart.KNEE, Side.RIGHT, 7)
    # The highest severity sets the caps, and the exercises of both body parts are out.
    assert limit_lines([ACHILLES, knee]) == (
        "No hills and no strides",
        "No hard session",
        "Each run at most 45 min",
        (
            "No Goblet squat, Bulgarian split squat, Reverse lunge, Step-up, Single-leg calf "
            "raise, Box jump, Back squat, Leg press"
        ),
    )


MILES = DistanceUnit.MILES
X = ExerciseKey


def _described(proposal: Proposal) -> Proposal:
    """The maintenance plan with strides on each Tuesday run and hill reps as the threshold run."""
    words = {1: "Easy with 6 strides", 2: "Hill reps"}
    sessions = tuple(
        replace(s, description=words.get(s.on.weekday(), s.description)) for s in proposal.sessions
    )
    return replace(proposal, sessions=sessions)


def _plan() -> Plan:
    return active(_described(maintenance_plan()))


def _after(plan: Plan, changes: tuple[AdjustedSession, ...]) -> Plan:
    after = {c.after.id: c.after for c in changes if c.after is not None}
    runs = tuple(a if isinstance(a := after.get(s.id), RunSession) else s for s in plan.sessions)
    lifts = tuple(a if isinstance(a := after.get(s.id), LiftingSession) else s for s in plan.lifts)
    return replace(plan, sessions=runs, lifts=lifts)


def test_the_demo_niggle_removes_hills_strides_and_its_exercises_from_today_on() -> None:
    # A left Achilles niggle at 3 since Thursday of week 1; today is Monday of week 2.
    niggle = Niggle(day(1, 3), BodyPart.ACHILLES, Side.LEFT, 3, 1)
    plan, today = _plan(), day(2, 0)

    changes = niggle_changes(plan, [niggle], ZONES, MILES, today)
    ruled = _after(plan, changes)

    assert min(c.before.on for c in changes if c.before) == day(2, 1)
    for s in ruled.sessions:
        if s.on < today:
            assert s == next(p for p in plan.sessions if p.id == s.id)
            continue
        assert "stride" not in s.description.lower()
        assert "hill" not in s.description.lower()
    wednesday = next(s for s in ruled.sessions if s.on == day(2, 2))
    assert (wednesday.run_type, wednesday.description) == (RunType.THRESHOLD, NIGGLE_RUN)
    # The 7.5 mi long run takes 80 min at the slow easy end: 7 mi is 75 min.
    sunday = next(s for s in ruled.sessions if s.on == day(2, 6))
    assert (sunday.run_type, round(sunday.distance_m / MILE_M, 1)) == (RunType.LONG, 7.0)
    tuesday = next(s for s in ruled.lifts if s.on == day(2, 1))
    assert [e.exercise for e in tuesday.exercises] == [X.SIDE_PLANK, X.DUMBBELL_ROW]
    assert niggle_reason(niggle, changes, 0) == (
        "Left Achilles niggle at 3 of 10: 6 run(s) without hills or strides, 3 run(s) shorter, "
        "3 lifting session(s) with fewer exercises, by rule with no approval."
    )
    clipped = from_today([niggle], today)
    assert all(breaks(s, clipped, ZONES) is None for s in (*ruled.sessions, *ruled.lifts))


def test_at_7_no_hard_session_stays_and_each_run_is_at_most_45_min() -> None:
    niggle = Niggle(day(1, 3), BodyPart.KNEE, Side.RIGHT, 7, 1)
    plan, today = _plan(), day(2, 0)

    ruled = _after(plan, niggle_changes(plan, [niggle], ZONES, MILES, today))

    later = [s for s in ruled.sessions if s.on >= today]
    assert not [s for s in later if s.run_type in {RunType.THRESHOLD, RunType.INTERVAL}]
    assert max(s.distance_m for s in later) <= easy_m(45, ZONES, MILES)
    assert {s.run_type for s in later if s.on.weekday() == 6} == {RunType.LONG}
    # A capped run keeps its distance before the cap, and a second cap keeps the first one's.
    planned = {s.id: s.distance_m for s in plan.sessions}
    zones = {s.id: s.pace_zone for s in plan.sessions}
    for s in later:
        capped = s.distance_m != planned[s.id]
        assert s.uncapped_m == (planned[s.id] if capped else None)
        assert s.uncapped_zone == (zones[s.id] if capped else None)
    sunday = next(s for s in plan.sessions if s.on == day(2, 6))
    at_3 = niggled(sunday, [replace(niggle, severity=3)], ZONES, MILES)
    at_7 = niggled(at_3, [niggle], ZONES, MILES)
    assert at_7.distance_m < at_3.distance_m < sunday.distance_m
    assert (sunday.uncapped_m, at_3.uncapped_m, at_7.uncapped_m) == (None, *[sunday.distance_m] * 2)
    eased = next(s for s in ruled.sessions if s.on == day(2, 2))
    assert (eased.pace_zone, eased.description) == (PaceZoneName.EASY, NIGGLE_RUN)
    # Week 1 had its threshold run before today, and keeps it.
    assert next(s for s in ruled.sessions if s.on == day(1, 2)).run_type is RunType.THRESHOLD


def test_races_done_linked_marked_and_mobility_sessions_stay_and_an_empty_lift_is_skipped() -> None:
    niggle = Niggle(day(2, 0), BodyPart.ACHILLES, Side.LEFT, 7, 1)
    at = datetime(2026, 12, 14, 18, tzinfo=UTC)
    linked = Activity(9, ActivityType.RUN, "Run", at, at, 1800, 5000)
    race = RunSession(day(2, 5), RunType.RACE, 21_097.5, ZONE_OF[RunType.RACE], "Hill Half")
    done = replace(run(day(2, 1), RunType.EASY, 5, "Strides"), state=SessionState.COMPLETED)
    ran = replace(run(day(2, 3), RunType.INTERVAL, 4), activity=linked)
    calf = (X.SINGLE_LEG_CALF_RAISE, 3, 12, 0)
    marked = replace(lift(day(2, 1), "Calves", [calf]), mark=HandMark(30, at))
    empty = lift(day(2, 3), "Calves", [calf])
    mobility = MobilitySession(day(2, 2), 20, "Hips and calves")
    plan = active(Proposal((), (race, done, ran), (marked, empty), (mobility,)))

    changes = niggle_changes(plan, [niggle], ZONES, MILES, day(2, 0))

    assert [(c.before, c.after) for c in changes] == [
        (plan.lifts[1], replace(plan.lifts[1], state=SessionState.SKIPPED))
    ]
    # The skipped lift keeps its exercises, and breaks the niggle no more.
    assert breaks(replace(plan.lifts[1], state=SessionState.SKIPPED), [niggle], ZONES) is None
    assert kept_niggled(plan, [niggle], ZONES, day(2, 0)) == (
        plan.sessions[1],
        plan.lifts[0],
        plan.sessions[2],
        plan.sessions[0],
    )
    proposal = Proposal((), plan.sessions, plan.lifts, plan.mobility)
    assert apply_niggles(proposal, [niggle], ZONES, MILES).mobility == plan.mobility


def test_apply_niggles_makes_the_same_changes_and_every_ruled_session_passes() -> None:
    niggles = [
        Niggle(day(2, 0), BodyPart.ACHILLES, Side.LEFT, 3, 1),
        Niggle(day(3, 0), BodyPart.BACK, Side.BOTH, 6, 2),
    ]
    plan = _plan()
    proposal = Proposal(plan.weeks, plan.sessions, plan.lifts)

    applied = apply_niggles(proposal, niggles, ZONES, MILES)

    written = _after(plan, niggle_changes(plan, niggles, ZONES, MILES, day(1, 0)))
    assert (applied.sessions, applied.lifts) == (written.sessions, written.lifts)
    for s in (*plan.sessions, *plan.lifts):
        after = niggled(s, niggles, ZONES, MILES)
        assert breaks(after, niggles, ZONES) is None
        assert (after == s) is (breaks(s, niggles, ZONES) is None)
    # The back niggle at 6 starts in week 3: week 2 keeps its threshold run.
    assert next(s for s in applied.sessions if s.on == day(2, 2)).run_type is RunType.THRESHOLD
    assert next(s for s in applied.sessions if s.on == day(3, 2)).run_type is RunType.EASY


def test_hills_and_strides_are_read_as_words_of_the_description() -> None:
    niggle = Niggle(day(1, 0), BodyPart.HIP, Side.LEFT, 1, 1)

    def broken(description: str) -> bool:
        easy = run(day(1, 1), RunType.EASY, 3, description)
        return breaks(easy, [niggle], ZONES) is not None

    # A word counts with its stem and an up or down before it, never inside another word.
    assert all(
        map(broken, ["Uphill strides", "6 x 1 min hills", "Downhill repeats", "Hilly route"])
    )
    assert all(map(broken, ["Downhill and STRIDE", "Striding drills"]))
    assert not any(map(broken, ["Easy, chill pace", "Phillips loop", "Hill-free", NIGGLE_RUN]))


def test_a_niggle_eases_no_session_that_a_disruption_or_the_ramp_eased_already() -> None:
    niggle = Niggle(day(1, 0), BodyPart.ACHILLES, Side.LEFT, 7, 1)
    reduced = Disruption(day(2, 0), day(2, 6), DisruptionMode.REDUCED)
    off = Disruption(day(3, 0), day(3, 6), DisruptionMode.OFF)
    plan = _plan()
    proposal = Proposal(plan.weeks, plan.sessions, plan.lifts)

    ruled = apply_rules(proposal, [reduced, off], ZONES, MILES)
    both = apply_niggles(ruled, [niggle], ZONES, MILES)

    # Short easy runs and skipped sessions stay as the disruptions left them.
    for before, after in zip(ruled.sessions, both.sessions, strict=True):
        if before.on >= day(2, 0) and before.on < day(4, 0):
            assert after == before
    # A ramp run is easy and short already: only its strides go.
    ramp = run(day(4, 1), RunType.EASY, 3, "Easy with strides")
    assert niggled(ramp, [niggle], ZONES, MILES) == replace(ramp, description=NIGGLE_RUN)


def test_an_open_niggle_limits_from_today_and_eases_its_weeks() -> None:
    old = Niggle(day(1, 2), BodyPart.CALF, Side.LEFT, 4, 1)
    resolved = Niggle(day(1, 2), BodyPart.KNEE, Side.LEFT, 4, 2, day(2, 0))
    later = Niggle(day(3, 4), BodyPart.HIP, Side.LEFT, 4, 3)

    assert from_today([old, resolved, later], day(2, 3)) == (
        replace(old, starts_on=day(2, 3)),
        later,
    )
    clipped = from_today([old], day(2, 3))
    assert [niggled_week(STARTS_ON, clipped, n) for n in (1, 2, 3)] == [False, True, True]
    assert not niggled_week(STARTS_ON, [resolved], 4)


AT = datetime(2026, 12, 4, 18, tzinfo=UTC)
HALF_RESULT = Result(21_097.5, 6300, date(2026, 11, 1), "Half")


class Niggles:
    """The maintenance plan with strides and hill reps, active, on Monday of week 2 (`today`)."""

    def __init__(self, plan: Plan | None = None) -> None:
        self.today = day(2, 0)
        self.builds = FakePlanBuildStore()
        self.plans = FakePlanStore(self.builds, plan or _plan())
        self.log = FakeAdjustmentStore(self.plans)
        self.store = FakeNiggleStore(self.plans, self.log)
        self.results = FakeResultStore(HALF_RESULT)
        settings = FakeSettingsStore()
        settings.units = Units(DistanceUnit.MILES, WeightUnit.POUNDS)
        zones = PaceZoneManager(self.results, FakeActivityLookup(), AT.date, lambda: AT)
        self.manager = NiggleManager(
            self.store,
            self.plans,
            builds=self.builds,
            zones=zones,
            settings=SettingsManager(settings),
            today=lambda: self.today,
            now=lambda: AT,
        )

    def state(self) -> object:
        return list(self.plans.plans), dict(self.store.rows), self.log.list()


def test_at_7_the_niggle_leaves_no_hard_session_as_the_preview_showed_and_logs_one_row() -> None:
    niggles = Niggles()
    draft = Niggle(day(1, 4), BodyPart.ACHILLES, Side.LEFT, 7)
    before = niggles.state()

    preview = niggles.manager.preview(draft)

    assert niggles.state() == before
    assert preview.limits[:3] == (
        "No hills and no strides",
        "No hard session",
        "Each run at most 45 min",
    )
    saved = niggles.manager.add(draft)
    (row,) = niggles.log.list()
    assert (saved.rule_row_id, row.changes, row.niggle_id) == (row.id, preview.changes, 1)
    assert row.reason.startswith("Left Achilles niggle at 7 of 10: 3 hard session(s) made easy")
    later = [s for s in niggles.plans.plans[0].sessions if s.on >= niggles.today]
    assert {s.run_type for s in later} == {RunType.EASY, RunType.LONG}
    assert max(s.distance_m for s in later) <= easy_m(45, ZONES, MILES)


def test_a_raise_rules_more_a_lower_severity_restores_nothing_and_resolve_lifts_the_limits() -> (
    None
):
    niggles = Niggles()
    planned = {s.id: s.distance_m for s in niggles.plans.plans[0].sessions}
    saved = niggles.manager.add(Niggle(day(2, 0), BodyPart.KNEE, Side.RIGHT, 3)).niggle
    plan = niggles.plans.plans[0]
    assert next(s for s in plan.sessions if s.on == day(2, 2)).run_type is RunType.THRESHOLD
    at_3 = {s.id: s.uncapped_m for s in plan.sessions if s.uncapped_m is not None}

    raised = niggles.manager.update(saved.id or 0, 7)

    assert raised.niggle == replace(saved, severity=7)
    assert raised.rule_row_id == 2
    hard = {RunType.THRESHOLD, RunType.INTERVAL}
    assert not [
        s for s in niggles.plans.plans[0].sessions if s.on >= day(2, 0) and s.run_type in hard
    ]
    # Each capped run keeps its planned distance, a long run capped at 3 and again at 7 too.
    at_7 = {s.id: s.uncapped_m for s in niggles.plans.plans[0].sessions if s.uncapped_m}
    assert at_3
    assert at_3.items() < at_7.items()
    assert at_7 == {i: planned[i] for i in at_7}
    # A lower severity changes no session back, and logs no row.
    before = list(niggles.plans.plans)
    assert niggles.manager.update(saved.id or 0, 2).rule_row_id is None
    assert (niggles.plans.plans, len(niggles.log.list())) == (before, 2)
    # Resolved, the niggle is open no more, and no session changes.
    resolved = niggles.manager.resolve(saved.id or 0)
    assert (resolved.resolved_on, niggles.store.open()) == (day(2, 0), ())
    assert niggles.manager.list() == (resolved,)
    assert (niggles.plans.plans, len(niggles.log.list())) == (before, 2)
    with pytest.raises(InvalidNiggleError, match="resolved"):
        niggles.manager.update(saved.id or 0, 5)


def test_a_raise_rules_and_checks_with_every_open_niggle() -> None:
    # The Achilles niggle is stored alone, so its limits wait for the next change.
    niggles = Niggles()
    niggles.store.save(Niggle(day(2, 0), BodyPart.ACHILLES, Side.LEFT, 2), at=AT)
    knee = niggles.store.save(Niggle(day(2, 0), BodyPart.KNEE, Side.RIGHT, 3), at=AT).niggle

    niggles.manager.update(knee.id or 0, 7)

    later = [s for s in niggles.plans.plans[0].lifts if s.on >= niggles.today]
    assert {e.exercise for s in later for e in s.ruled_out} >= {
        ExerciseKey.SINGLE_LEG_CALF_RAISE,
        ExerciseKey.GOBLET_SQUAT,
    }


def test_with_no_active_plan_the_niggle_is_stored_alone() -> None:
    niggles = Niggles()
    niggles.plans.plans.clear()

    saved = niggles.manager.add(Niggle(day(2, 0), BodyPart.HIP, Side.BOTH, 8))

    assert (saved.rule_row_id, niggles.store.open(), niggles.log.list()) == (
        None,
        (saved.niggle,),
        (),
    )


def _pending(niggles: Niggles) -> None:
    niggles.plans.plans.append(replace(_plan(), id=2, state=PlanState.PENDING))


def _building(niggles: Niggles) -> None:
    niggles.builds.start(HALF, AT)


def _no_zones(niggles: Niggles) -> None:
    niggles.results.results.clear()


def _heavy(niggles: Niggles) -> None:
    """A maintenance week 7 mi over its skeleton: its 5.5 mi threshold run is 18% of it. The
    long run capped at 75 min, the week counts from its skeleton, and the run is 23% of it."""
    plan = replace(active(maintenance_plan()), event=None, kind=PlanKind.MAINTENANCE)
    miles = {day(1, 2): 5.5, day(1, 6): 13.5}
    sessions = tuple(
        replace(s, distance_m=miles[s.on] * MILE_M) if s.on in miles else s for s in plan.sessions
    )
    niggles.plans.plans[0] = replace(plan, sessions=sessions)
    niggles.today = day(1, 0)


@pytest.mark.parametrize(
    ("change", "sentence"),
    [
        (_pending, PENDING),
        (_building, BUILDING),
        (_no_zones, NO_ZONES),
        (_heavy, "The niggle would break light quality in week 1. Nothing changed."),
    ],
)
def test_a_niggle_that_cannot_save_stores_and_changes_nothing(
    change: Callable[[Niggles], None], sentence: str
) -> None:
    niggles = Niggles()
    change(niggles)
    before = niggles.state()
    draft = Niggle(niggles.today, BodyPart.CALF, Side.LEFT, 3)

    for attempt in (niggles.manager.preview, niggles.manager.add):
        with pytest.raises(NiggleRefusedError) as refused:
            attempt(draft)
        assert str(refused.value) == sentence

    assert niggles.state() == before
