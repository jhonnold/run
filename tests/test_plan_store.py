import sqlite3
import threading
from collections.abc import Callable
from dataclasses import replace
from datetime import UTC, date, datetime, time, timedelta
from time import sleep
from typing import TYPE_CHECKING

import pytest
from sqlalchemy import Engine, select, text
from sqlalchemy.orm import Session

from run_app.adapters.db import (
    SqlActivityStore,
    SqlAdjustmentStore,
    SqlDisruptionStore,
    SqlNiggleStore,
    SqlPlanBuildStore,
    SqlPlanStore,
    SqlSickStore,
    SqlWeeklyReviewStore,
)
from run_app.adapters.hevy_db import SqlHevyStore
from run_app.adapters.tables import AdjustmentRow, PlanExerciseRow, PlanSessionRow, PlanWeekRow
from run_app.adjustments import (
    apply_moves,
    apply_proposal,
    changed_sessions,
    changed_weeks,
    hand_move,
    major_rules,
    movable_sessions,
    undo_of,
    undoable,
)
from run_app.carry import carry_change
from run_app.disruptions import PROPOSAL_ENDED, REMOVED, WAITING_ENDED, rule_changes
from run_app.errors import (
    AdjustmentNotFoundError,
    AdjustmentNotRunningError,
    AdjustmentNotUndoableError,
    AdjustmentNotWaitingError,
    BuildInProgressError,
    DatabaseUnavailableError,
    DisruptionNotFoundError,
    InvalidDisruptionError,
    InvalidNiggleError,
    NiggleNotFoundError,
    PlanChangedError,
    RequestRunningError,
    SessionNotFoundError,
)
from run_app.hevy import DeletedWorkout, StoredHevyKey
from run_app.managers.adjustments import BUSY
from run_app.managers.disruptions import DisruptionManager
from run_app.managers.links import LinkManager
from run_app.managers.pace_zones import PaceZoneManager
from run_app.managers.plans import HardInputs
from run_app.managers.settings import SettingsManager
from run_app.models import (
    Activity,
    ActivityType,
    AdjustedSession,
    Adjustment,
    AdjustmentKind,
    AdjustmentProposal,
    AdjustmentStatus,
    BodyPart,
    BuildReason,
    BuildState,
    BuildTry,
    Disruption,
    DisruptionMode,
    DistanceUnit,
    EquipmentProfile,
    EventResult,
    ExerciseKey,
    FitnessTrend,
    Guardrail,
    GuardrailFailure,
    HandMark,
    HeartRateCheck,
    LiftExercise,
    MajorRule,
    NextWeek,
    NextWeekChange,
    NextWeekStatus,
    Niggle,
    PaceCheck,
    PaceZoneName,
    Plan,
    PlanKind,
    PlanState,
    PlanType,
    Proposal,
    RepVerdict,
    Result,
    RunSession,
    RunType,
    SavedDisruption,
    SessionCheck,
    SessionEdit,
    SessionMove,
    SessionState,
    Side,
    TrendWeek,
    Trigger,
    TriggerFacts,
    TriggerKind,
    Undo,
    Units,
    WeekChange,
    Weekday,
    WeekRules,
    WeightUnit,
)
from run_app.niggles import niggle_changes, niggled
from run_app.plan import ZONE_OF, merged, week_of
from run_app.recovery import block_start, recovery_block
from run_app.sick import ramp_changes, sick_changes
from run_app.weekly_review import RolledPlan, review_key, rolled
from tests.fakes import (
    FakeActivityLookup,
    FakeAdjustmentStore,
    FakeDisruptions,
    FakeDisruptionStore,
    FakeNiggles,
    FakeNiggleStore,
    FakePlanBuildStore,
    FakePlanStore,
    FakeResultStore,
    FakeSettingsStore,
    FakeSickStore,
    FakeWeeklyReviewStore,
    a_run,
    a_strength,
    a_workout,
)
from tests.plans import (
    HALF,
    MAINTENANCE_TEMPLATE,
    MILE_M,
    RACE_A,
    RACE_B,
    STARTS_ON,
    TEMPLATE,
    ZONES,
    day,
    design_plan,
    maintenance_plan,
    race,
)
from tests.test_disruptions import HALF_RESULT

if TYPE_CHECKING:
    from run_app.managers.plans import PlanBuildStore

AT = datetime(2026, 12, 4, 18, tzinfo=UTC)
MARK = HandMark(38, AT)
MISSED = Trigger(TriggerKind.MISSED, "missed:2026-12-09:threshold", design_plan().sessions[1])
BASELINE_M = 24 * MILE_M


def _without_ids(proposal: Proposal) -> Proposal:
    return Proposal(
        tuple(replace(week, id=None) for week in proposal.weeks),
        tuple(replace(run, id=None) for run in proposal.sessions),
        tuple(replace(lift, id=None) for lift in proposal.lifts),
    )


def _shuffled(proposal: Proposal) -> Proposal:
    return Proposal(proposal.weeks[::-1], proposal.sessions[::-1], proposal.lifts[::-1])


def _built(builds: SqlPlanBuildStore | FakePlanBuildStore, kind: PlanKind = PlanKind.EVENT) -> int:
    if kind is PlanKind.EVENT:
        build = builds.start(HALF, AT)
    else:
        build = builds.start_maintenance(BASELINE_M, None, AT)
    builds.finish(build.id, BuildState.READY, AT)
    return build.id


def _ran(garmin_id: int, on: date, meters: float) -> Activity:
    start = datetime.combine(on, time(6))
    return Activity(
        garmin_id, ActivityType.RUN, "Run", start, start.replace(tzinfo=UTC), 1800, meters
    )


def test_a_pending_plan_round_trips(migrated_engine: Engine) -> None:
    builds, plans = SqlPlanBuildStore(migrated_engine), SqlPlanStore(migrated_engine)
    build = builds.start(HALF, AT)
    # A linked run that was well short of the plan.
    linked = _ran(1, day(1, 1), 6000)
    SqlActivityStore(migrated_engine).upsert([linked])
    short = replace(design_plan().sessions[0], state=SessionState.PARTIAL, activity=linked)
    proposal = replace(design_plan(), sessions=(short, *design_plan().sessions[1:]))

    plan = plans.add_pending(build.id, _shuffled(proposal), STARTS_ON, BASELINE_M, AT)

    assert plan == plans.get(plan.id) == plans.pending()
    assert (plan.kind, plan.state, plan.event) == (PlanKind.EVENT, PlanState.PENDING, HALF)
    assert (plan.starts_on, plan.baseline_weekly_m) == (STARTS_ON, BASELINE_M)
    assert (plan.created_at, plan.approved_at) == (AT, None)
    assert _without_ids(Proposal(plan.weeks, plan.sessions, plan.lifts)) == proposal
    assert all(item.id is not None for item in (*plan.weeks, *plan.sessions, *plan.lifts))
    with Session(migrated_engine) as session:
        query = select(
            PlanSessionRow.on_date, PlanSessionRow.plan_id, PlanWeekRow.number, PlanWeekRow.plan_id
        ).join(PlanWeekRow, PlanSessionRow.week_id == PlanWeekRow.id)
        # Each session is in the week of its date, and the plan of the session is the week's.
        rows = session.execute(query).all()
    assert len(rows) == len(plan.sessions) + len(plan.lifts)
    assert all(n == week_of(STARTS_ON, on) and p == wp == plan.id for on, p, n, wp in rows)
    assert plans.active() is None
    assert plans.get(plan.id + 1) is None


def test_one_plan_is_pending_and_one_is_active(migrated_engine: Engine) -> None:
    builds, plans = SqlPlanBuildStore(migrated_engine), SqlPlanStore(migrated_engine)
    first = plans.add_pending(_built(builds), design_plan(), STARTS_ON, BASELINE_M, AT)
    second = plans.add_pending(
        _built(builds), design_plan(), STARTS_ON, BASELINE_M, AT, detail_through=4
    )

    assert plans.pending() == second
    assert (first.detail_through, second.detail_through) == (None, 4)
    assert plans.get(first.id) == replace(first, state=PlanState.REJECTED)

    later = AT + timedelta(hours=1)
    active = plans.approve(second.id, later)
    assert active == replace(second, state=PlanState.ACTIVE, approved_at=later)
    assert (plans.active(), plans.pending()) == (active, None)

    third = plans.add_pending(_built(builds), design_plan(), STARTS_ON, BASELINE_M, AT)
    plans.approve(third.id, later)
    assert plans.get(second.id) == replace(active, state=PlanState.REPLACED)
    assert plans.active() == replace(third, state=PlanState.ACTIVE, approved_at=later)

    plans.reject(third.id)
    assert plans.active() is None


def test_a_saved_lift_replaces_its_exercises_and_keeps_its_place(migrated_engine: Engine) -> None:
    builds, plans = SqlPlanBuildStore(migrated_engine), SqlPlanStore(migrated_engine)
    gym = replace(design_plan().lifts[0], profile=EquipmentProfile.GYM)
    proposal = replace(design_plan(), lifts=(gym, design_plan().lifts[1]))
    plan = plans.add_pending(_built(builds), proposal, STARTS_ON, BASELINE_M, AT)
    monday, friday = plan.lifts
    assert monday.profile is EquipmentProfile.GYM
    assert (friday.profile, friday.mark) == (EquipmentProfile.HOME, None)
    # The exercises come back in their new order, and the date of the lift stays.
    marked = replace(
        friday,
        on=STARTS_ON,
        exercises=tuple(replace(e, rest_s=90) for e in friday.exercises[:0:-1]),
        description="Done",
        state=SessionState.COMPLETED,
        mark=HandMark(38, AT),
    )

    saved = plans.save_lift(marked)

    assert saved == replace(marked, on=friday.on)
    assert plans.plan_of_session(friday.id or 0) == replace(plan, lifts=(monday, saved))
    with Session(migrated_engine) as session:
        rows = session.scalars(
            select(PlanExerciseRow).where(PlanExerciseRow.session_id == saved.id)
        )
        assert [row.position for row in rows] == [0, 1, 2]
    assert plans.plan_of_session(plan.sessions[0].id or 0) == plans.get(plan.id)
    assert plans.plan_of_session(10_000) is None
    for missing in (replace(saved, id=None), replace(saved, id=plan.sessions[0].id)):
        with pytest.raises(SessionNotFoundError):
            plans.save_lift(missing)


def test_a_ruled_out_exercise_stored_before_rest_timers_loads_with_60_seconds(
    migrated_engine: Engine,
) -> None:
    builds, plans = SqlPlanBuildStore(migrated_engine), SqlPlanStore(migrated_engine)
    squat = LiftExercise(ExerciseKey.GOBLET_SQUAT, 3, 8, 11.34, rest_s=90)
    monday = replace(design_plan().lifts[0], ruled_out=(squat,))
    proposal = replace(design_plan(), lifts=(monday, design_plan().lifts[1]))
    plan = plans.add_pending(_built(builds), proposal, STARTS_ON, BASELINE_M, AT)
    assert plan.lifts[0].ruled_out == (squat,)
    with migrated_engine.begin() as connection:
        connection.execute(
            text("UPDATE plan_session SET ruled_out = json_remove(ruled_out, '$[0].rest_s')")
        )

    loaded = plans.get(plan.id)

    assert loaded is not None
    assert loaded.lifts[0].ruled_out == (replace(squat, rest_s=60),)


def test_a_build_keeps_its_event_tries_and_failures(migrated_engine: Engine) -> None:
    builds, plans = SqlPlanBuildStore(migrated_engine), SqlPlanStore(migrated_engine)
    base = plans.add_pending(_built(builds), design_plan(), STARTS_ON, BASELINE_M, AT)
    # The tune-up races come back in date order.
    build = builds.start(
        replace(HALF, tune_ups=(RACE_B, RACE_A)),
        AT,
        base_plan_id=base.id,
        reason=BuildReason.TEMPLATE,
        replan_from=STARTS_ON,
        plan_type=PlanType.HANSONS_HALF_BEGINNER,
    )
    half = replace(HALF, tune_ups=(RACE_A, RACE_B))
    assert builds.latest() == build
    assert (build.event, build.state, build.tries, build.started_at) == (
        half,
        BuildState.RUNNING,
        (),
        AT,
    )
    assert (build.base_plan_id, build.reason, build.replan_from, build.plan_type) == (
        base.id,
        BuildReason.TEMPLATE,
        STARTS_ON,
        PlanType.HANSONS_HALF_BEGINNER,
    )
    # The build's plan takes its plan type. A plan before plan types has none.
    pending = plans.add_pending(build.id, design_plan(), STARTS_ON, BASELINE_M, AT)
    assert (base.plan_type, pending.plan_type) == (None, PlanType.HANSONS_HALF_BEGINNER)

    share = GuardrailFailure(Guardrail.LONG_RUN_SHARE, "The long run is 36%.", 7)
    shape = GuardrailFailure(Guardrail.PROPOSAL_SHAPE, "weeks: Field required")
    builds.add_try(build.id, [share, share])
    builds.add_try(build.id, [shape])
    builds.add_try(build.id, [])
    builds.finish(build.id, BuildState.READY, AT, plan_id=None)

    assert builds.get(build.id) == replace(
        build,
        state=BuildState.READY,
        tries=(BuildTry(1, (share, share)), BuildTry(2, (shape,))),
        finished_at=AT,
    )
    assert builds.calls_since(AT) == 3
    assert builds.calls_since(AT + timedelta(seconds=1)) == 0
    # The calls of the adjustments count too, from their time.
    adjustments = SqlAdjustmentStore(migrated_engine)
    for key, at in (("a", AT), ("b", AT - timedelta(days=8))):
        adjustment = adjustments.start(replace(MISSED, key=key), base.id, at)
        assert adjustment is not None
        adjustments.add_try(adjustment, [])
        adjustments.add_try(adjustment, [share])
    assert builds.calls_since(AT) == 5
    assert builds.calls_since(AT - timedelta(days=8)) == 7
    plan = plans.add_pending(build.id, design_plan(), STARTS_ON, BASELINE_M, AT)
    assert plan.event == half


def test_a_restart_fails_the_running_build(migrated_engine: Engine) -> None:
    builds = SqlPlanBuildStore(migrated_engine)
    done = builds.start(HALF, AT)
    builds.finish(done.id, BuildState.FAILED, AT, error="Not logged in.")
    running = builds.start(HALF, AT)
    with pytest.raises(BuildInProgressError):
        builds.start(HALF, AT)

    builds.abandon_running(AT, "The app restarted during the build.")

    assert builds.get(done.id) == replace(
        done, state=BuildState.FAILED, error="Not logged in.", finished_at=AT
    )
    assert builds.latest() == replace(
        running,
        state=BuildState.FAILED,
        error="The app restarted during the build.",
        finished_at=AT,
    )


def test_an_adjustment_keeps_its_trigger_tries_and_failures(migrated_engine: Engine) -> None:
    builds, plans = SqlPlanBuildStore(migrated_engine), SqlPlanStore(migrated_engine)
    adjustments = SqlAdjustmentStore(migrated_engine)
    plan = plans.add_pending(_built(builds), design_plan(), STARTS_ON, BASELINE_M, AT)
    days = GuardrailFailure(Guardrail.HARD_DAYS, "Hard days on 2026-12-09 and 2026-12-10.", 1)
    shape = GuardrailFailure(Guardrail.PROPOSAL_SHAPE, "Session 9 is not a number from the list.")

    first = adjustments.start(MISSED, plan.id, AT)
    assert first is not None
    adjustments.add_try(first, [days, days])
    adjustments.add_try(first, [shape])
    adjustments.finish(first, AdjustmentStatus.FAILED, "No valid adjustment after 3 tries.")
    # The facts keep what the trigger measured, in SI units.
    pace = PaceCheck("average", PaceZoneName.EASY, 290.5, 16.5, RepVerdict.FAST, 15, fired=True)
    check = SessionCheck(
        partial=False, pace=pace, heart_rate=HeartRateCheck(150, 151, -1, 5, fired=False)
    )
    ran = replace(MISSED.session, activity=a_run(7, 30))
    fast = Trigger(TriggerKind.PACE, "activity:7", ran, check)
    later = adjustments.start(fast, plan.id, AT + timedelta(hours=1))
    assert later is not None

    # The same cause never starts again, whatever the status of its adjustment.
    assert adjustments.start(MISSED, plan.id, AT + timedelta(days=1)) is None
    assert adjustments.taken([MISSED.key, "activity:7", "activity:8"]) == {
        MISSED.key,
        "activity:7",
    }
    assert adjustments.by_key("activity:8") is None
    assert adjustments.by_key("activity:7") == adjustments.list()[0]
    assert adjustments.list() == (
        Adjustment(
            later,
            AT + timedelta(hours=1),
            plan.id,
            TriggerKind.PACE,
            day(1, 2),
            RunType.THRESHOLD,
            None,
            AdjustmentStatus.RUNNING,
            "",
            0,
            (),
            (),
            TriggerFacts(MISSED.session.distance_m, 6470.0, pace, check.heart_rate),
        ),
        Adjustment(
            first,
            AT,
            plan.id,
            TriggerKind.MISSED,
            day(1, 2),
            RunType.THRESHOLD,
            None,
            AdjustmentStatus.FAILED,
            "No valid adjustment after 3 tries.",
            2,
            (BuildTry(1, (days, days)), BuildTry(2, (shape,))),
            (),
            TriggerFacts(MISSED.session.distance_m, None, None, None),
        ),
    )

    # A restart fails the running adjustment.
    adjustments.abandon_running("The app restarted during the adjustment.")

    assert [(a.status, a.reason) for a in adjustments.list()] == [
        (AdjustmentStatus.FAILED, "The app restarted during the adjustment."),
        (AdjustmentStatus.FAILED, "No valid adjustment after 3 tries."),
    ]


def test_a_maintenance_build_makes_a_maintenance_plan(migrated_engine: Engine) -> None:
    builds, plans = SqlPlanBuildStore(migrated_engine), SqlPlanStore(migrated_engine)
    build = builds.start_maintenance(BASELINE_M, None, AT, reason=BuildReason.MAINTENANCE)
    assert builds.get(build.id) == build
    assert (build.kind, build.event, build.weekly_target_m, build.base_plan_id) == (
        PlanKind.MAINTENANCE,
        None,
        BASELINE_M,
        None,
    )
    assert (build.reason, build.replan_from) == (BuildReason.MAINTENANCE, None)
    # A kept lift of a rebuild keeps its state and its hand mark.
    kept = replace(maintenance_plan().lifts[0], state=SessionState.COMPLETED, mark=HandMark(38, AT))
    proposal = replace(maintenance_plan(), lifts=(kept, *maintenance_plan().lifts[1:]))

    plan = plans.add_pending(build.id, proposal, STARTS_ON, BASELINE_M, AT)

    assert plan == plans.get(plan.id) == plans.pending()
    assert (plan.kind, plan.event, plan.weekly_target_m) == (
        PlanKind.MAINTENANCE,
        None,
        BASELINE_M,
    )
    assert _without_ids(Proposal(plan.weeks, plan.sessions, plan.lifts)) == proposal
    builds.finish(build.id, BuildState.READY, AT, plan_id=plan.id)
    assert builds.of_plan(plan.id) == builds.get(build.id)
    assert builds.of_plan(plan.id + 1) is None
    rebuild = builds.start_maintenance(30 * MILE_M, plan.id, AT)
    assert builds.latest() == rebuild
    assert (rebuild.weekly_target_m, rebuild.base_plan_id) == (30 * MILE_M, plan.id)
    # Approval with a proposal puts its weeks in place of the plan's, in the same transaction.
    lower = maintenance_plan([20] * 4)
    active = plans.approve(plan.id, AT, lower)
    assert active == plans.active()
    assert _without_ids(Proposal(active.weeks, active.sessions, active.lifts)) == lower
    with Session(migrated_engine) as session:
        assert len(session.scalars(select(PlanWeekRow)).all()) == len(lower.weeks)
        exercises = session.scalars(select(PlanExerciseRow)).all()
    assert len(exercises) == sum(len(lift.exercises) for lift in lower.lifts)


@pytest.mark.parametrize("sql", [True, False], ids=["sql", "fake"])
def test_one_build_of_any_kind_runs_at_a_time(migrated_engine: Engine, *, sql: bool) -> None:
    builds: PlanBuildStore = SqlPlanBuildStore(migrated_engine) if sql else FakePlanBuildStore()
    event = builds.start(HALF, AT)
    with pytest.raises(BuildInProgressError):
        builds.start_maintenance(BASELINE_M, None, AT)
    builds.finish(event.id, BuildState.FAILED, AT)
    maintenance = builds.start_maintenance(BASELINE_M, None, AT)

    with pytest.raises(BuildInProgressError):
        builds.start(HALF, AT)

    assert builds.get(maintenance.id) == maintenance
    assert maintenance.kind is PlanKind.MAINTENANCE
    assert builds.get(event.id) == replace(
        event, state=BuildState.FAILED, finished_at=AT, kind=PlanKind.EVENT
    )


@pytest.mark.parametrize("kind", [PlanKind.EVENT, PlanKind.MAINTENANCE])
def test_links_states_and_marks_survive_a_rebuild_under_new_ids(
    migrated_engine: Engine, kind: PlanKind
) -> None:
    """The plan manager passes the kept weeks of the active plan, as they are, to `add_pending`
    and `approve`. The store writes them as new rows, links and states too. The recompute after
    the approve keeps the manual links and the removals."""
    builds, plans = SqlPlanBuildStore(migrated_engine), SqlPlanStore(migrated_engine)
    proposal = design_plan() if kind is PlanKind.EVENT else maintenance_plan()
    first, third = proposal.sessions[0], proposal.sessions[2]
    run, strength = _ran(1, first.on, 6000), a_strength(2, proposal.lifts[0].on, 40)
    # A nearer run on the day of the manual link, and a run whose link the runner removed.
    near, removed = _ran(3, first.on, first.distance_m), _ran(4, third.on, third.distance_m)
    SqlActivityStore(migrated_engine).upsert([run, strength, near, removed])
    pending = plans.add_pending(_built(builds, kind), proposal, STARTS_ON, BASELINE_M, AT)
    base = plans.approve(pending.id, AT)
    marked = plans.save_lift(replace(base.lifts[0], state=SessionState.COMPLETED, mark=MARK))
    plans.save_links(
        base.id,
        [
            replace(base.sessions[0], state=SessionState.PARTIAL, activity=run, manual_link=True),
            replace(base.sessions[1], state=SessionState.MISSED),
        ],
        [replace(marked, activity=strength, manual_link=True)],
    )
    assert plans.save_change(base.id, 4, [], [], removed_at=AT)
    # A profile switch saves the lift and never drops its link, manual or not.
    gym = replace(marked, profile=EquipmentProfile.GYM, activity=None)
    switched = plans.save_lift(gym)
    assert (switched.activity, switched.manual_link) == (strength, True)
    linked = plans.get(base.id)
    assert linked is not None
    assert (linked.sessions[0].activity, linked.lifts[0].activity) == (run, strength)
    assert (linked.sessions[0].manual_link, linked.sessions[1].manual_link) == (True, False)
    # The rebuild keeps every week. The pending plan holds the same links, as a copy.
    kept = Proposal(linked.weeks, linked.sessions, linked.lifts)
    rebuild = plans.add_pending(
        _built(builds, kind), kept, STARTS_ON, BASELINE_M, AT, detail_through=4
    )

    active = plans.approve(rebuild.id, AT, kept)

    assert active.detail_through == 4

    assert _without_ids(Proposal(active.weeks, active.sessions, active.lifts)) == _without_ids(kept)
    assert not {s.id for s in (*active.sessions, *active.lifts)} & {
        s.id for s in (*linked.sessions, *linked.lifts)
    }
    assert [(s.state, s.activity, s.manual_link) for s in active.sessions[:2]] == [
        (SessionState.PARTIAL, run, True),
        (SessionState.MISSED, None, False),
    ]
    lift = active.lifts[0]
    assert (lift.state, lift.mark, lift.activity, lift.manual_link) == (
        SessionState.COMPLETED,
        MARK,
        strength,
        True,
    )
    assert plans.get(base.id) == replace(linked, state=PlanState.REPLACED)
    activities = SqlActivityStore(migrated_engine)
    later = STARTS_ON + timedelta(weeks=8)
    LinkManager(plans, activities, today=lambda: later, now=lambda: AT).link()
    relinked = _active(plans)
    assert [(s.activity, s.manual_link) for s in relinked.sessions[:3]] == [
        (run, True),
        (None, False),
        (None, False),
    ]
    assert (relinked.lifts[0].activity, relinked.lifts[0].manual_link) == (strength, True)
    assert plans.unplanned_by_hand() == {4}


@pytest.mark.parametrize("sql", [True, False], ids=["sql", "fake"])
def test_save_links_moves_a_link_and_skips_a_plan_that_is_not_active(
    migrated_engine: Engine, *, sql: bool
) -> None:
    fakes = FakePlanBuildStore()
    builds = SqlPlanBuildStore(migrated_engine) if sql else fakes
    plans = SqlPlanStore(migrated_engine) if sql else FakePlanStore(fakes)
    run = _ran(1, day(1, 1), 8000)
    SqlActivityStore(migrated_engine).upsert([run])
    pending = plans.add_pending(_built(builds), design_plan(), STARTS_ON, BASELINE_M, AT)
    plan = plans.approve(pending.id, AT, design_plan())
    a, b = plan.sessions[:2]
    marked = plans.save_lift(replace(plan.lifts[0], state=SessionState.COMPLETED, mark=MARK))
    plans.save_links(
        plan.id, [replace(b, state=SessionState.COMPLETED, activity=run, manual_link=True)], []
    )
    assert _active(plans).sessions[1].manual_link

    # The link moves from b to a in one call. An unknown id is skipped, and the marked lift
    # stays completed.
    plans.save_links(
        plan.id,
        [
            replace(a, state=SessionState.COMPLETED, activity=run, manual_link=True),
            replace(b, state=SessionState.MISSED),
            replace(a, id=9999, activity=run),
        ],
        [replace(marked, state=SessionState.MISSED)],
    )

    moved = _active(plans)
    assert [(s.state, s.activity, s.manual_link) for s in moved.sessions[:2]] == [
        (SessionState.COMPLETED, run, True),
        (SessionState.MISSED, None, False),
    ]
    assert moved.lifts[0] == marked
    new = plans.approve(
        plans.add_pending(_built(builds), design_plan(), STARTS_ON, BASELINE_M, AT).id, AT
    )
    plans.save_links(plan.id, [replace(a, state=SessionState.MISSED)], [])
    # A session of another plan is skipped, even with the id of the active plan.
    plans.save_links(new.id, [replace(a, state=SessionState.MISSED)], [])
    assert plans.get(plan.id) == replace(moved, state=PlanState.REPLACED)
    assert plans.get(new.id) == new


def test_hevy_links_round_trip_and_survive_an_approve_while_their_workouts_hold(
    migrated_engine: Engine,
) -> None:
    builds, plans = SqlPlanBuildStore(migrated_engine), SqlPlanStore(migrated_engine)
    hevy = SqlHevyStore(migrated_engine)
    hevy.save_key(StoredHevyKey("key-1", "u1"), AT)
    start = datetime.combine(day(1, 0), time(18), tzinfo=UTC)
    hevy.save_workouts([a_workout("w1", start, 40), a_workout("w2", start, 30)], AT)
    pending = plans.add_pending(_built(builds), design_plan(), STARTS_ON, BASELINE_M, AT)
    base = plans.approve(pending.id, AT)
    a, b = base.lifts[:2]
    done = SessionState.COMPLETED
    manual = replace(a, state=done, hevy_workout_id="w1", hevy_manual_link=True)
    plans.save_links(base.id, [], [manual, replace(b, state=done, hevy_workout_id="w2")])
    assert _active(plans).lifts[0] == manual
    assert _active(plans).lifts[1].hevy_workout_id == "w2"
    # The workouts swap lifts in one call: every Hevy link goes to NULL first.
    plans.save_links(
        base.id,
        [],
        [
            replace(a, state=done, hevy_workout_id="w2"),
            replace(b, state=done, hevy_workout_id="w1"),
        ],
    )

    linked = _active(plans)
    hevy_links = [(s.hevy_workout_id, s.hevy_manual_link, s.state) for s in linked.lifts[:2]]
    assert hevy_links == [("w2", False, done), ("w1", False, done)]
    kept = Proposal(linked.weeks, linked.sessions, linked.lifts)
    rebuild = plans.add_pending(_built(builds), kept, STARTS_ON, BASELINE_M, AT)
    active = plans.approve(rebuild.id, AT, kept)
    assert [(s.hevy_workout_id, s.hevy_manual_link) for s in active.lifts[:2]] == [
        ("w2", False),
        ("w1", False),
    ]
    # A link that read the workouts before a delete, or before the key of another Hevy user,
    # writes nothing.
    first, second = active.lifts[:2]
    stale = [replace(first, hevy_workout_id="w1"), replace(second, hevy_workout_id="w2")]
    hevy.save_workouts([DeletedWorkout("w1", None)], AT)
    plans.save_links(active.id, [], stale)
    assert _active(plans) == active
    # Nor does an automatic link to a workout that the runner unplanned meanwhile.
    with migrated_engine.begin() as connection:
        connection.execute(text("UPDATE hevy_workout SET unplanned_at = '2026-12-08 19:00:00'"))
    plans.save_links(active.id, [], stale[1:])
    assert _active(plans) == active
    hevy.save_key(StoredHevyKey("key-2", "u2"), AT)
    plans.save_links(active.id, [], stale[1:])
    assert [s.hevy_workout_id for s in _active(plans).lifts] == [None] * len(active.lifts)


def test_a_hevy_link_by_hand_stores_its_links_and_removal_together_or_nothing(
    migrated_engine: Engine,
) -> None:
    builds, plans = SqlPlanBuildStore(migrated_engine), SqlPlanStore(migrated_engine)
    hevy = SqlHevyStore(migrated_engine)
    hevy.save_key(StoredHevyKey("key-1", "u1"), AT)
    start = datetime.combine(day(1, 0), time(18), tzinfo=UTC)
    hevy.save_workouts([a_workout("w1", start, 40)], AT)
    pending = plans.add_pending(_built(builds), design_plan(), STARTS_ON, BASELINE_M, AT)
    plan = plans.approve(pending.id, AT)
    a, b = plan.lifts[:2]
    done = SessionState.COMPLETED
    linked = replace(a, state=done, hevy_workout_id="w1", hevy_manual_link=True)
    assert plans.save_workout_change(plan.id, "w1", [], [linked], removed_at=None)
    assert _active(plans).lifts[0] == linked

    # The runner removes the link: the lift lets it go, and the workout is unplanned by hand.
    assert plans.save_workout_change(plan.id, "w1", [], [a], removed_at=AT)
    removed = _active(plans)
    assert (removed.lifts[0], hevy.unplanned_workouts()) == (a, {"w1"})
    # A refused change writes nothing: an unknown workout, or a plan that is not active.
    relink = [replace(b, state=done, hevy_workout_id="w1", hevy_manual_link=True)]
    assert not plans.save_workout_change(plan.id, "w9", [], relink, removed_at=None)
    assert not plans.save_workout_change(plan.id + 99, "w1", [], relink, removed_at=None)
    assert (_active(plans), hevy.unplanned_workouts()) == (removed, {"w1"})
    # A read again of the workout keeps the removal, and a manual link through the next reads.
    hevy.save_workouts([a_workout("w1", start, 40, updated_at=start + timedelta(hours=2))], AT)
    assert hevy.unplanned_workouts() == {"w1"}
    assert plans.save_workout_change(plan.id, "w1", [], relink, removed_at=None)
    hevy.save_workouts([a_workout("w1", start, 45, updated_at=start + timedelta(hours=3))], AT)
    assert hevy.unplanned_workouts() == frozenset()
    assert _active(plans).lifts[1] == relink[0]
    # A deleted workout takes no link by hand, and a removal read before its delete writes nothing.
    hevy.save_workouts([DeletedWorkout("w1", None)], AT)
    assert not plans.save_workout_change(plan.id, "w1", [], [linked], removed_at=None)
    assert not plans.save_workout_change(plan.id, "w1", [], [b], removed_at=AT)
    assert (_active(plans).lifts[:2], hevy.unplanned_workouts()) == ((a, relink[0]), frozenset())


def test_save_links_raises_only_the_loads_of_planned_lifts_of_the_active_plan_never_lower(
    migrated_engine: Engine,
) -> None:
    builds, plans = SqlPlanBuildStore(migrated_engine), SqlPlanStore(migrated_engine)
    pending = plans.add_pending(_built(builds), design_plan(), STARTS_ON, BASELINE_M, AT)
    base = plans.approve(pending.id, AT)
    a, b = base.lifts[:2]
    squat, rdl = a.exercises[:2]
    heavier = replace(squat, load_kg=squat.load_kg + 5)
    raised = replace(a, exercises=(heavier, replace(rdl, load_kg=1), *a.exercises[2:]))
    plans.save_links(base.id, [], [replace(b, state=SessionState.COMPLETED)])
    done = _active(plans)

    plans.save_links(base.id, [], [], loads=[raised, replace(b, exercises=())])
    lunge = replace(b.exercises[0], load_kg=10)
    plans.save_links(base.id, [], [], loads=[replace(done.lifts[1], exercises=(lunge,))])
    # A load read for another exercise at the same position (a profile switch) is not raised.
    plans.save_links(base.id, [], [], loads=[replace(a, exercises=(replace(rdl, load_kg=99),))])

    assert _active(plans) == replace(
        done, lifts=(replace(a, exercises=(heavier, *a.exercises[1:])), *done.lifts[1:])
    )


@pytest.mark.parametrize("sql", [True, False], ids=["sql", "fake"])
def test_save_change_records_an_activity_unplanned_by_hand(
    migrated_engine: Engine, *, sql: bool
) -> None:
    fakes = FakePlanBuildStore()
    builds = SqlPlanBuildStore(migrated_engine) if sql else fakes
    plans = SqlPlanStore(migrated_engine) if sql else FakePlanStore(fakes)
    run = _ran(1, day(1, 1), 8000)
    SqlActivityStore(migrated_engine).upsert([run])
    pending = plans.add_pending(_built(builds), design_plan(), STARTS_ON, BASELINE_M, AT)
    assert plans.active_weeks() is None
    plan = plans.approve(pending.id, AT, design_plan())
    assert plans.active_weeks() == (STARTS_ON, STARTS_ON + timedelta(weeks=16))
    a = plan.sessions[0]
    plans.save_links(plan.id, [replace(a, state=SessionState.COMPLETED, activity=run)], [])

    # A removal writes the links and adds the activity once, even with no session to write.
    missed = replace(a, state=SessionState.MISSED)
    assert plans.save_change(plan.id, 1, [missed], [], removed_at=AT)
    assert plans.save_change(plan.id, 1, [], [], removed_at=AT + timedelta(hours=1))
    assert plans.unplanned_by_hand() == {1}
    assert _active(plans).sessions[0] == missed

    # A manual link takes the activity out again.
    linked = replace(a, state=SessionState.COMPLETED, activity=run, manual_link=True)
    assert plans.save_change(plan.id, 1, [linked], [], removed_at=None)
    assert (plans.unplanned_by_hand(), _active(plans).sessions[0]) == (frozenset(), linked)

    # Nothing changes on a replaced plan.
    plans.approve(
        plans.add_pending(_built(builds), design_plan(), STARTS_ON, BASELINE_M, AT).id, AT
    )
    assert not plans.save_change(plan.id, 1, [missed], [], removed_at=AT)
    assert plans.unplanned_by_hand() == frozenset()
    assert plans.get(plan.id) == replace(_plan_with(plan, linked), state=PlanState.REPLACED)


def _plan_with(plan: Plan, run: RunSession) -> Plan:
    return replace(plan, sessions=tuple(run if s.id == run.id else s for s in plan.sessions))


@pytest.mark.parametrize("sql", [True, False], ids=["sql", "fake"])
def test_an_activity_shows_its_session_of_the_active_plan_else_of_the_last_replaced(
    migrated_engine: Engine, *, sql: bool
) -> None:
    fakes = FakePlanBuildStore()
    builds = SqlPlanBuildStore(migrated_engine) if sql else fakes
    plans = SqlPlanStore(migrated_engine) if sql else FakePlanStore(fakes)
    x, y, strength = (
        _ran(1, day(1, 1), 8000),
        _ran(2, day(1, 2), 8000),
        a_strength(3, day(1, 0), 30),
    )
    z = _ran(4, day(1, 3), 8000)
    # Two runs on the day of a session of week 2: the replaced plan links both, the active
    # plan links only the second.
    far, near = _ran(5, day(2, 1), 8000), _ran(6, day(2, 1), 8000)
    SqlActivityStore(migrated_engine).upsert([x, y, strength, z, far, near])
    early = STARTS_ON - timedelta(weeks=1)
    pending = plans.add_pending(_built(builds), design_plan(), early, BASELINE_M, AT)
    assert (plans.first_plan_day(), plans.sessions_of([1, 2, 3])) == (None, {})
    first = plans.approve(pending.id, AT, design_plan())  # The fake gives ids this way.
    a, b = first.sessions[:2]
    plans.save_links(
        first.id,
        [replace(a, activity=x), replace(b, activity=y)],
        [replace(first.lifts[0], activity=strength)],
    )
    first = plans.get(first.id)
    assert first is not None
    # A pending plan holds the links the other way round, and one more, and is never read.
    swapped = design_plan()
    sessions = (
        replace(swapped.sessions[0], activity=y),
        replace(swapped.sessions[1], activity=x),
        replace(swapped.sessions[2], activity=z),
        *swapped.sessions[3:5],
        replace(swapped.sessions[5], activity=far),
        replace(swapped.sessions[6], activity=near),
    )
    swapped = replace(swapped, sessions=sessions + swapped.sessions[7:])
    second = plans.add_pending(_built(builds), swapped, STARTS_ON, BASELINE_M, AT)

    assert plans.sessions_of([1, 2, 3, 4]) == {
        1: first.sessions[0],
        2: first.sessions[1],
        3: first.lifts[0],
    }

    second = plans.approve(second.id, AT + timedelta(hours=1))
    # The active plan starts with week 2, where the near run takes the session of the far one.
    later = design_plan()
    weeks = tuple(replace(w, number=w.number - 1) for w in later.weeks[1:])
    runs = later.sessions[5:]
    runs = (replace(runs[0], activity=near), *runs[1:])
    third = plans.add_pending(_built(builds), Proposal(weeks, runs), day(2, 0), BASELINE_M, AT)
    third = plans.approve(third.id, AT + timedelta(hours=2))
    # Two replaced plans link x: the one approved last shows. Only the first links the lift.
    # From the first day of the active plan, only the active plan shows: the far run is unlinked.
    assert plans.sessions_of([1, 2, 3, 5, 6]) == {
        1: second.sessions[1],
        2: second.sessions[0],
        3: first.lifts[0],
        6: third.sessions[0],
    }
    assert plans.first_plan_day() == early


def _active(plans: SqlPlanStore | FakePlanStore) -> Plan:
    plan = plans.active()
    assert plan is not None
    return plan


def test_an_adjustment_whose_changes_cannot_be_read_is_a_database_error(
    migrated_engine: Engine,
) -> None:
    builds, plans = SqlPlanBuildStore(migrated_engine), SqlPlanStore(migrated_engine)
    adjustments = SqlAdjustmentStore(migrated_engine)
    plan = plans.add_pending(_built(builds), design_plan(), STARTS_ON, BASELINE_M, AT)
    adjustment = adjustments.start(MISSED, plan.id, AT)
    with Session(migrated_engine) as session, session.begin():
        row = session.get_one(AdjustmentRow, adjustment)
        row.changes = [{"before": {"kind": "run"}, "after": None}]

    with pytest.raises(DatabaseUnavailableError):
        adjustments.list()


TODAY = day(1, 2)
"""Wednesday of week 1."""
REASON = "Moved Thursday's easy run to Friday."
Stores = tuple[
    SqlPlanBuildStore | FakePlanBuildStore,
    SqlPlanStore | FakePlanStore,
    SqlAdjustmentStore | FakeAdjustmentStore,
]


def _stores(engine: Engine, *, sql: bool) -> Stores:
    if sql:
        return SqlPlanBuildStore(engine), SqlPlanStore(engine), SqlAdjustmentStore(engine)
    builds = FakePlanBuildStore()
    plans = FakePlanStore(builds)
    return builds, plans, FakeAdjustmentStore(plans)


def _moves(
    plan: Plan, moves: dict[int, Weekday], trigger: Trigger = MISSED
) -> tuple[AdjustedSession, ...]:
    """The changes of moving the sessions with the ids to the days, as Claude would number them."""
    movable = movable_sessions(plan, TODAY, trigger)
    numbered = {s.id: n for n, s in enumerate(movable, start=1)}
    proposal = AdjustmentProposal(tuple(SessionMove(numbered[i], d) for i, d in moves.items()), "")
    return changed_sessions(plan, apply_moves(plan, movable, proposal, TODAY))


def _shorter_long_run(
    plan: Plan, *moves: SessionMove, edits: tuple[SessionEdit, ...] = ()
) -> tuple[tuple[AdjustedSession, ...], tuple[WeekChange, ...], frozenset[MajorRule]]:
    """The changes of Sunday's long run of week 1 cut from 8 to 7 mi, and the moves and edits,
    as Claude would number them, with the week that follows and the rules. Number 2 is
    Thursday's run, 3 Friday's lift and 7 the interval run of week 2."""
    movable = movable_sessions(plan, TODAY, MISSED)
    edit = AdjustmentProposal(moves, "", (SessionEdit(5, 7 * MILE_M), *edits))
    after = apply_proposal(plan, movable, edit, TODAY, DistanceUnit.MILES)
    return changed_sessions(plan, after), changed_weeks(plan, after), major_rules(plan, after)


def _linked_and_marked(engine: Engine, stores: Stores) -> tuple[Plan, Plan]:
    """The active design plan with Tuesday's easy run linked by hand and Monday's lift marked,
    and a pending copy of it. Sunday's long run keeps a distance from before a niggle's cap: an
    undo puts it back with the run."""
    builds, plans, _ = stores
    run = _ran(1, day(1, 1), 8000)
    SqlActivityStore(engine).upsert([run])
    proposal = design_plan()
    sessions = [
        replace(s, uncapped_m=10 * MILE_M, uncapped_zone=PaceZoneName.EASY)
        if s.on == day(1, 6)
        else s
        for s in proposal.sessions
    ]
    proposal = replace(proposal, sessions=tuple(sessions))
    pending = plans.add_pending(_built(builds), proposal, STARTS_ON, BASELINE_M, AT)
    plan = plans.approve(pending.id, AT, proposal)
    tuesday = replace(plan.sessions[0], state=SessionState.COMPLETED, activity=run)
    plans.save_links(plan.id, [replace(tuesday, manual_link=True)], [])
    plans.save_lift(replace(plan.lifts[0], state=SessionState.COMPLETED, mark=MARK))
    active = _active(plans)
    kept = Proposal(active.weeks, active.sessions, active.lifts)
    return active, plans.add_pending(_built(builds), kept, STARTS_ON, BASELINE_M, AT)


@pytest.mark.parametrize("sql", [True, False], ids=["sql", "fake"])
def test_an_applied_adjustment_moves_sessions_in_place_and_keeps_links_and_marks(
    migrated_engine: Engine, *, sql: bool
) -> None:
    stores = _stores(migrated_engine, sql=sql)
    _, plans, adjustments = stores
    plan, copy = _linked_and_marked(migrated_engine, stores)
    thursday = plan.sessions[2]
    adjustment = adjustments.start(MISSED, plan.id, AT)
    assert adjustment is not None

    changes = _moves(plan, {thursday.id or 0: Weekday.FRIDAY})
    adjustments.apply(adjustment, plan.id, changes, AdjustmentKind.MINOR, REASON)

    # Only the date changes: the id, and every link, manual flag, state and mark stay.
    moved = replace(thursday, on=day(1, 4))
    active = _active(plans)
    assert active == replace(plan, sessions=(*plan.sessions[:2], moved, *plan.sessions[3:]))
    assert plans.get(copy.id) == copy
    (row,) = adjustments.list()
    assert (row.status, row.kind, row.reason, row.trigger) == (
        AdjustmentStatus.APPLIED,
        AdjustmentKind.MINOR,
        REASON,
        TriggerKind.MISSED,
    )
    assert row.changes == (AdjustedSession(thursday, moved),)
    # The next link recompute changes nothing: the moved run has no activity on its new day.
    activities = SqlActivityStore(migrated_engine)
    LinkManager(plans, activities, today=lambda: TODAY, now=lambda: AT).link()
    assert _active(plans) == active
    if sql:
        # A move into another week, which #26 allows, takes that week.
        later = adjustments.start(replace(MISSED, key="activity:7"), plan.id, AT)
        assert later is not None
        week_2 = AdjustedSession(moved, replace(moved, on=day(2, 4)))
        adjustments.apply(later, plan.id, [week_2], AdjustmentKind.MAJOR, "")
        with Session(migrated_engine) as session:
            query = select(PlanWeekRow.number).join(
                PlanSessionRow, PlanSessionRow.week_id == PlanWeekRow.id
            )
            assert session.scalar(query.where(PlanSessionRow.id == thursday.id)) == 2


@pytest.mark.parametrize("sql", [True, False], ids=["sql", "fake"])
def test_a_waiting_adjustment_keeps_its_full_change_and_leaves_the_plan(
    migrated_engine: Engine, *, sql: bool
) -> None:
    stores = _stores(migrated_engine, sql=sql)
    _, plans, adjustments = stores
    plan, copy = _linked_and_marked(migrated_engine, stores)
    adjustment = adjustments.start(MISSED, plan.id, AT)
    running = adjustments.start(replace(MISSED, key="activity:7"), plan.id, AT)
    assert adjustment is not None
    assert running is not None
    changes, weeks, rules = _shorter_long_run(plan)

    adjustments.wait(adjustment, changes, weeks, rules, REASON)

    # The plan stays as it was.
    assert (_active(plans), plans.get(copy.id)) == (plan, copy)
    (row,) = adjustments.waiting()
    assert (row.id, row.status, row.kind, row.reason) == (
        adjustment,
        AdjustmentStatus.WAITING,
        AdjustmentKind.MAJOR,
        REASON,
    )
    # Each session before and after, with its id and state, and the week, before and after.
    sunday, week = plan.sessions[4], plan.weeks[0]
    assert row.changes == (AdjustedSession(sunday, replace(sunday, distance_m=7 * MILE_M)),)
    assert row.weeks == (
        WeekChange(1, week.volume_m, row.weeks[0].volume_after_m, week.long_run_m, 7 * MILE_M),
    )
    assert row.weeks[0].volume_after_m == pytest.approx(25 * MILE_M)
    assert row.rules == {MajorRule.VOLUME, MajorRule.LONG_RUN}
    assert adjustments.get(adjustment) == row
    assert adjustments.get(999) is None
    # A row from before, or with no major change, has no weeks, rules, note or follow-up.
    other = adjustments.get(running)
    assert other is not None
    assert (other.weeks, other.rules, other.note, other.follows_id, other.reject_note) == (
        (),
        set(),
        None,
        None,
        None,
    )
    # Only a waiting row of the active plan counts for the badge.
    assert adjustments.active_waiting() == (row,)
    plans.approve(copy.id, AT)
    assert (adjustments.active_waiting(), adjustments.waiting()) == ((), (row,))


@pytest.mark.parametrize("sql", [True, False], ids=["sql", "fake"])
def test_a_missed_session_is_rescheduled_as_planned_unless_linked_meanwhile(
    migrated_engine: Engine, *, sql: bool
) -> None:
    stores = _stores(migrated_engine, sql=sql)
    _, plans, adjustments = stores
    active = _linked_and_marked(migrated_engine, stores)[0]
    plans.save_links(active.id, [replace(active.sessions[1], state=SessionState.MISSED)], [])
    plan = _active(plans)
    wednesday = plan.sessions[1]
    trigger = replace(MISSED, session=wednesday)
    adjustment = adjustments.start(trigger, plan.id, AT)
    assert adjustment is not None
    changes = _moves(plan, {wednesday.id or 0: Weekday.FRIDAY}, trigger)

    plans.save_links(plan.id, [replace(wednesday, activity=_ran(2, day(1, 2), 6000))], [])
    with pytest.raises(PlanChangedError):
        adjustments.apply(adjustment, plan.id, changes, AdjustmentKind.MINOR, REASON)
    plans.save_links(plan.id, [wednesday], [])
    adjustments.apply(adjustment, plan.id, changes, AdjustmentKind.MINOR, REASON)

    # Only its date and state change; the other sessions keep their links, marks and ids.
    friday = replace(wednesday, on=day(1, 4), state=SessionState.PLANNED)
    assert sorted(_active(plans).sessions, key=lambda s: s.id or 0) == [
        plan.sessions[0],
        friday,
        *plan.sessions[2:],
    ]
    assert replace(_active(plans), sessions=plan.sessions) == plan
    # An undo puts it back on its own day, missed.
    (row,) = adjustments.list()
    adjustments.undo(row.id, undo_of(_active(plans), row, TODAY), "-", AT, TODAY)
    assert _active(plans) == plan


def _linked_since(stores: Stores, plan: Plan, _: Plan) -> None:
    """Linked, even with a state that the link job has not set yet."""
    stores[1].save_links(
        plan.id, [replace(plan.sessions[2], activity=_ran(2, day(1, 3), 6000))], []
    )


def _marked_since(stores: Stores, plan: Plan, _: Plan) -> None:
    """Marked, even with a state that is still planned."""
    stores[1].save_lift(replace(plan.lifts[1], mark=MARK))


def _missed_since(stores: Stores, plan: Plan, _: Plan) -> None:
    stores[1].save_links(plan.id, [replace(plan.sessions[2], state=SessionState.MISSED)], [])


def _moved_since(stores: Stores, plan: Plan, _: Plan) -> None:
    adjustments = stores[2]
    other = adjustments.start(replace(MISSED, key="activity:7"), plan.id, AT)
    assert other is not None
    friday = _moves(plan, {plan.sessions[2].id or 0: Weekday.FRIDAY})
    adjustments.apply(other, plan.id, friday, AdjustmentKind.MINOR, "")


def _replaced_since(stores: Stores, _: Plan, copy: Plan) -> None:
    stores[1].approve(copy.id, AT)


@pytest.mark.parametrize("sql", [True, False], ids=["sql", "fake"])
@pytest.mark.parametrize(
    "meanwhile",
    [_linked_since, _marked_since, _missed_since, _moved_since, _replaced_since],
    ids=["linked", "marked", "missed", "moved", "replaced"],
)
def test_an_adjustment_of_a_plan_that_changed_meanwhile_writes_nothing(
    migrated_engine: Engine,
    meanwhile: Callable[[Stores, Plan, Plan], None],
    *,
    sql: bool,
) -> None:
    stores = _stores(migrated_engine, sql=sql)
    _, plans, adjustments = stores
    plan, copy = _linked_and_marked(migrated_engine, stores)
    adjustment = adjustments.start(MISSED, plan.id, AT)
    assert adjustment is not None
    # Thursday's easy run to Friday, and Friday's lift to Saturday.
    changes = _moves(
        plan, {plan.sessions[2].id or 0: Weekday.FRIDAY, plan.lifts[1].id or 0: Weekday.SATURDAY}
    )
    meanwhile(stores, plan, copy)
    before, log = plans.get(plan.id), adjustments.list()

    with pytest.raises(PlanChangedError):
        adjustments.apply(adjustment, plan.id, changes, AdjustmentKind.MINOR, REASON)

    assert (plans.get(plan.id), adjustments.list()) == (before, log)


def test_an_adjustment_cannot_move_a_session_of_another_plan(migrated_engine: Engine) -> None:
    """In SQL each plan has its own session ids."""
    _, plans, adjustments = stores = _stores(migrated_engine, sql=True)
    plan, copy = _linked_and_marked(migrated_engine, stores)
    adjustment = adjustments.start(MISSED, plan.id, AT)
    assert adjustment is not None
    changes = _moves(copy, {copy.sessions[2].id or 0: Weekday.FRIDAY})

    with pytest.raises(PlanChangedError):
        adjustments.apply(adjustment, plan.id, changes, AdjustmentKind.MINOR, REASON)

    assert (plans.get(plan.id), plans.get(copy.id)) == (plan, copy)
    assert adjustments.list()[0].status is AdjustmentStatus.RUNNING


@pytest.mark.parametrize("sql", [True, False], ids=["sql", "fake"])
def test_a_move_by_hand_changes_one_session_and_logs_its_own_applied_row(
    migrated_engine: Engine, *, sql: bool
) -> None:
    stores = _stores(migrated_engine, sql=sql)
    _, plans, adjustments = stores
    plan, copy = _linked_and_marked(migrated_engine, stores)
    thursday, lift = plan.sessions[2], plan.lifts[1]
    run_move = hand_move(plan, thursday.id or 0, day(1, 4), TODAY)
    lift_move = hand_move(plan, lift.id or 0, day(1, 5), TODAY)

    first = adjustments.move(plan.id, run_move, "Thursday to Friday.", AT)
    second = adjustments.move(plan.id, lift_move, "Friday to Saturday.", AT)

    # Only the dates change: the ids, links, marks and every other session stay.
    friday, saturday = replace(thursday, on=day(1, 4)), replace(lift, on=day(1, 5))
    sessions = (*plan.sessions[:2], friday, *plan.sessions[3:])
    assert _active(plans) == replace(plan, sessions=sessions, lifts=(plan.lifts[0], saturday))
    assert plans.get(copy.id) == copy
    # Two rows with no key: each move is its own row, with no call to Claude.
    rows = {row.id: row for row in adjustments.list()}
    sick: SqlSickStore | FakeSickStore = SqlSickStore(migrated_engine)
    if isinstance(plans, FakePlanStore) and isinstance(adjustments, FakeAdjustmentStore):
        sick = FakeSickStore(plans, adjustments)
    assert sick.hand_moves(plan.id) == (rows[first], rows[second])
    assert sick.hand_moves(copy.id) == ()
    assert [
        (r.trigger, r.status, r.kind, r.trigger_on, r.trigger_run_type, r.tries, r.facts)
        for r in (rows[first], rows[second])
    ] == [
        (
            TriggerKind.HAND_MOVE,
            AdjustmentStatus.APPLIED,
            AdjustmentKind.MINOR,
            day(1, 3),
            RunType.EASY,
            0,
            None,
        ),
        (
            TriggerKind.HAND_MOVE,
            AdjustmentStatus.APPLIED,
            AdjustmentKind.MINOR,
            day(1, 4),
            None,
            0,
            None,
        ),
    ]
    assert (rows[first].changes, rows[second].changes) == ((run_move,), (lift_move,))
    assert (rows[first].reason, undoable(rows[first]), undoable(rows[second])) == (
        "Thursday to Friday.",
        True,
        True,
    )


def _held_since(stores: Stores, plan: Plan, _: Plan) -> None:
    adjustments = stores[2]
    held = adjustments.start(replace(MISSED, key="activity:7"), plan.id, AT)
    assert held is not None
    thursday = plan.sessions[2]
    adjustments.wait(held, [AdjustedSession(thursday, thursday)], (), (), "")


def _run_on_friday_since(stores: Stores, plan: Plan, _: Plan) -> None:
    adjustments = stores[2]
    other = adjustments.start(replace(MISSED, key="activity:7"), plan.id, AT)
    assert other is not None
    friday = _moves(plan, {plan.sessions[3].id or 0: Weekday.FRIDAY})
    adjustments.apply(other, plan.id, friday, AdjustmentKind.MINOR, "")


@pytest.mark.parametrize("sql", [True, False], ids=["sql", "fake"])
@pytest.mark.parametrize(
    ("meanwhile", "lift"),
    [
        (_linked_since, False),
        (_marked_since, True),
        (_missed_since, False),
        (_moved_since, False),
        (_replaced_since, False),
        (_held_since, False),
        (_run_on_friday_since, False),
    ],
    ids=["linked", "marked", "missed", "moved", "replaced", "held", "run on the day"],
)
def test_a_move_by_hand_of_a_plan_that_changed_meanwhile_writes_nothing(
    migrated_engine: Engine,
    meanwhile: Callable[[Stores, Plan, Plan], None],
    *,
    lift: bool,
    sql: bool,
) -> None:
    stores = _stores(migrated_engine, sql=sql)
    adjustments = stores[2]
    plan, copy = _linked_and_marked(migrated_engine, stores)
    session = plan.lifts[1] if lift else plan.sessions[2]
    change = hand_move(plan, session.id or 0, day(1, 5 if lift else 4), TODAY)
    meanwhile(stores, plan, copy)
    before, log = _rows(migrated_engine, stores), adjustments.list()

    with pytest.raises(PlanChangedError):
        adjustments.move(plan.id, change, REASON, AT)

    assert (_rows(migrated_engine, stores), adjustments.list()) == (before, log)


@pytest.mark.parametrize("rebuild", [True, False], ids=["rebuild", "removal"])
@pytest.mark.parametrize("sql", [True, False], ids=["sql", "fake"])
def test_a_recovery_block_replaces_the_active_event_plan_and_keeps_its_result(
    migrated_engine: Engine, *, sql: bool, rebuild: bool
) -> None:
    fakes = FakePlanBuildStore()
    builds = SqlPlanBuildStore(migrated_engine) if sql else fakes
    plans = SqlPlanStore(migrated_engine) if sql else FakePlanStore(fakes)
    pending = plans.add_pending(_built(builds), design_plan(), STARTS_ON, BASELINE_M, AT)
    event_plan = plans.approve(pending.id, AT)
    starts_on = block_start(HALF.run_on)
    block = recovery_block(starts_on, 2, MAINTENANCE_TEMPLATE, ZONES, 64_000, today=starts_on)
    assert plans.event_result() is None
    # A rebuild of the event plan, or a removal with no base plan, waits for approval.
    build = (
        builds.start(HALF, AT, base_plan_id=event_plan.id)
        if rebuild
        else builds.start_maintenance(BASELINE_M, None, AT)
    )
    waiting = plans.add_pending(build.id, design_plan(), STARTS_ON, BASELINE_M, AT)
    builds.finish(build.id, BuildState.READY, AT, plan_id=waiting.id)

    added = plans.add_recovery(event_plan.id, block, starts_on, 64_000, AT)

    assert added is not None
    assert added == plans.active()
    assert (added.kind, added.event, added.starts_on) == (PlanKind.RECOVERY, None, starts_on)
    assert _without_ids(Proposal(added.weeks, added.sessions)) == Proposal(
        block.weeks, block.sessions
    )
    assert [replace(m, id=None) for m in added.mobility] == list(block.mobility)
    assert plans.get(event_plan.id) == replace(event_plan, state=PlanState.REPLACED)
    # The rebuild is rejected, so it can never replace the block. The removal stays.
    state = PlanState.REJECTED if rebuild else PlanState.PENDING
    assert plans.get(waiting.id) == replace(waiting, state=state)
    # A second start finds the event plan replaced, and writes nothing.
    assert plans.add_recovery(event_plan.id, block, starts_on, 64_000, AT) is None
    assert plans.active() == added
    assert plans.event_result() == EventResult(added.id, HALF, None)
    race = _ran(3001, HALF.run_on, 21_300)
    SqlActivityStore(migrated_engine).upsert([race])
    if isinstance(plans, FakePlanStore):
        plans.activities[3001] = race
    plans.save_event_activity(added.id, 3001)
    assert plans.event_result() == EventResult(added.id, HALF, race)
    # A maintenance plan replaces the block, which keeps its result. It starts no block.
    maintenance = plans.add_pending(
        _built(builds, PlanKind.MAINTENANCE), maintenance_plan(), STARTS_ON, BASELINE_M, AT
    )
    maintenance = plans.approve(maintenance.id, AT + timedelta(days=14))
    assert plans.event_result() == EventResult(added.id, HALF, race)
    assert plans.add_recovery(maintenance.id, block, starts_on, 64_000, AT) is None
    assert plans.active() == maintenance


@pytest.mark.parametrize("sql", [True, False], ids=["sql", "fake"])
def test_a_mobility_session_keeps_its_mark_and_its_state(
    migrated_engine: Engine, *, sql: bool
) -> None:
    fakes = FakePlanBuildStore()
    builds = SqlPlanBuildStore(migrated_engine) if sql else fakes
    plans = SqlPlanStore(migrated_engine) if sql else FakePlanStore(fakes)
    event_plan = plans.approve(
        plans.add_pending(_built(builds), design_plan(), STARTS_ON, BASELINE_M, AT).id, AT
    )
    starts_on = block_start(HALF.run_on)
    block = recovery_block(starts_on, 1, MAINTENANCE_TEMPLATE, ZONES, 64_000, today=starts_on)
    plan = plans.add_recovery(event_plan.id, block, starts_on, 64_000, AT)
    assert plan is not None
    tuesday, thursday = plan.mobility

    marked = plans.save_mobility(replace(tuesday, state=SessionState.COMPLETED, mark=MARK))
    # The marked session stays completed. The other one takes its new state.
    plans.save_links(
        plan.id,
        [],
        [],
        mobility=[
            replace(marked, state=SessionState.SKIPPED),
            replace(thursday, state=SessionState.SKIPPED),
            # The id of a run: it is no mobility session, so it is skipped.
            replace(thursday, id=plan.sessions[0].id, state=SessionState.SKIPPED),
        ],
    )

    assert _active(plans).mobility == (marked, replace(thursday, state=SessionState.SKIPPED))
    assert marked.mark == MARK
    # A tick that read the session while it was marked writes after the undo: it stays open.
    undone = plans.save_mobility(replace(marked, state=SessionState.PLANNED, mark=None))
    plans.save_links(plan.id, [], [], mobility=[marked])
    assert _active(plans).mobility[0] == undone
    assert _active(plans).sessions == plan.sessions
    with pytest.raises(SessionNotFoundError):
        plans.save_mobility(replace(tuesday, id=plan.sessions[0].id))


@pytest.mark.parametrize("sql", [True, False], ids=["sql", "fake"])
def test_the_latest_build_on_a_plan(migrated_engine: Engine, *, sql: bool) -> None:
    sql_builds = SqlPlanBuildStore(migrated_engine)
    plan_id = (
        SqlPlanStore(migrated_engine)
        .add_pending(_built(sql_builds), maintenance_plan(), STARTS_ON, BASELINE_M, AT)
        .id
    )
    builds = sql_builds if sql else FakePlanBuildStore()
    assert builds.latest_on(plan_id) is None
    ids: list[int] = []
    for _ in range(2):
        build = builds.start_maintenance(BASELINE_M, plan_id, AT)
        builds.finish(build.id, BuildState.FAILED, AT)
        ids.append(build.id)
    builds.start_maintenance(BASELINE_M, None, AT)

    latest = builds.latest_on(plan_id)
    assert latest is not None
    assert (latest.id, latest.state) == (ids[-1], BuildState.FAILED)


def _waiting(engine: Engine, *, sql: bool) -> tuple[Stores, Plan, Plan, int]:
    """The linked and marked plan, its pending copy, and a waiting adjustment that moves
    Thursday's easy run to Friday and Friday's lift to Saturday, cuts Sunday's long run to 7 mi
    and makes week 2's interval run easy."""
    stores = _stores(engine, sql=sql)
    plan, copy = _linked_and_marked(engine, stores)
    adjustments = stores[2]
    adjustment = adjustments.start(MISSED, plan.id, AT)
    assert adjustment is not None
    changes, weeks, rules = _shorter_long_run(
        plan,
        SessionMove(2, Weekday.FRIDAY),
        SessionMove(3, Weekday.SATURDAY),
        edits=(SessionEdit(7, 6 * MILE_M, easy=True),),
    )
    adjustments.wait(adjustment, changes, weeks, rules, REASON)
    return stores, plan, copy, adjustment


def _rows(engine: Engine, stores: Stores) -> object:
    """Every stored row of the plans, or the fake's plans."""
    if isinstance(stores[1], FakePlanStore):
        return stores[1].plans
    with engine.connect() as connection:
        # A step's id changes when its session's steps are written again: its place stays.
        steps = text(
            "SELECT session_id, position, kind, distance_m, reps, recovery_m FROM plan_step "
            "ORDER BY session_id, position"
        )
        return [
            *(
                connection.execute(text(f"SELECT * FROM {table} ORDER BY id")).all()  # noqa: S608
                for table in ("plan", "plan_week", "plan_session", "plan_exercise")
            ),
            connection.execute(steps).all(),
        ]


@pytest.mark.parametrize("sql", [True, False], ids=["sql", "fake"])
def test_an_approved_adjustment_writes_exactly_its_stored_change_in_place(
    migrated_engine: Engine, *, sql: bool
) -> None:
    (_, plans, adjustments), plan, copy, adjustment = _waiting(migrated_engine, sql=sql)
    (waiting,) = adjustments.waiting()

    adjustments.approve(adjustment)

    # Only the stored after changes: the ids, the link and the mark stay.
    thursday, sunday, week = plan.sessions[2], plan.sessions[4], plan.weeks[0]
    friday = replace(thursday, on=day(1, 4))
    saturday = replace(plan.lifts[1], on=day(1, 5))
    shorter = replace(sunday, distance_m=7 * MILE_M)
    interval = plan.sessions[6]
    assert interval.run_type is RunType.INTERVAL
    assert interval.description
    easy = replace(
        interval,
        run_type=RunType.EASY,
        pace_zone=ZONE_OF[RunType.EASY],
        description="",
        steps=(),
    )
    assert tuple(change.after for change in waiting.changes) == (friday, saturday, shorter, easy)
    assert _active(plans) == replace(
        plan,
        weeks=(
            replace(week, volume_m=waiting.weeks[0].volume_after_m, long_run_m=7 * MILE_M),
            *plan.weeks[1:],
        ),
        sessions=(
            *plan.sessions[:2],
            friday,
            plan.sessions[3],
            shorter,
            plan.sessions[5],
            easy,
            *plan.sessions[7:],
        ),
        lifts=(plan.lifts[0], saturday, *plan.lifts[2:]),
    )
    assert plans.get(copy.id) == copy
    assert adjustments.get(adjustment) == replace(waiting, status=AdjustmentStatus.APPROVED)
    with pytest.raises(AdjustmentNotWaitingError):
        adjustments.approve(adjustment)
    with pytest.raises(AdjustmentNotWaitingError):
        adjustments.reject(adjustment, None, AT, BUSY)
    with pytest.raises(AdjustmentNotFoundError):
        adjustments.approve(999)


@pytest.mark.parametrize("sql", [True, False], ids=["sql", "fake"])
def test_an_approval_leaves_the_mobility_sessions_of_the_plan(
    migrated_engine: Engine, *, sql: bool
) -> None:
    builds, plans, adjustments = _stores(migrated_engine, sql=sql)
    event_plan = plans.approve(
        plans.add_pending(_built(builds), design_plan(), STARTS_ON, BASELINE_M, AT).id, AT
    )
    starts_on = block_start(HALF.run_on)
    block = recovery_block(starts_on, 1, MAINTENANCE_TEMPLATE, ZONES, 64_000, today=starts_on)
    plan = plans.add_recovery(event_plan.id, block, starts_on, 64_000, AT)
    assert plan is not None
    assert plan.mobility
    run = plan.sessions[-1]
    adjustment = adjustments.start(replace(MISSED, session=run), plan.id, AT)
    assert adjustment is not None
    shorter = replace(run, distance_m=run.distance_m - 1000)
    adjustments.wait(adjustment, [AdjustedSession(run, shorter)], (), frozenset(), REASON)

    adjustments.approve(adjustment)

    active = _active(plans)
    assert active.mobility == plan.mobility
    assert active == replace(plan, sessions=(*plan.sessions[:-1], shorter))


def _week_changed_since(engine: Engine, stores: Stores, plan: Plan, _: Plan) -> None:
    if isinstance(plans := stores[1], FakePlanStore):
        week = replace(plan.weeks[0], volume_m=plan.weeks[0].volume_m - 1000)
        plans.plans[plans.plans.index(plan)] = replace(plan, weeks=(week, *plan.weeks[1:]))
        return
    with Session(engine) as session, session.begin():
        row = session.get_one(PlanWeekRow, plan.weeks[0].id)
        row.volume_m -= 1000


def _week_long_run_changed_since(engine: Engine, stores: Stores, plan: Plan, _: Plan) -> None:
    """Only the skeleton long run of the week changes."""
    if isinstance(plans := stores[1], FakePlanStore):
        week = replace(plan.weeks[0], long_run_m=plan.weeks[0].long_run_m - 1000)
        plans.plans[plans.plans.index(plan)] = replace(plan, weeks=(week, *plan.weeks[1:]))
        return
    with Session(engine) as session, session.begin():
        row = session.get_one(PlanWeekRow, plan.weeks[0].id)
        row.long_run_m -= 1000


def _shorter_since(engine: Engine, stores: Stores, plan: Plan, _: Plan) -> None:
    sunday = plan.sessions[4]
    if isinstance(plans := stores[1], FakePlanStore):
        shorter = replace(sunday, distance_m=1000)
        plans.plans[plans.plans.index(plan)] = replace(
            plan, sessions=(*plan.sessions[:4], shorter, *plan.sessions[5:])
        )
        return
    with Session(engine) as session, session.begin():
        session.get_one(PlanSessionRow, sunday.id).distance_m = 1000


def _long_run_linked_since(_: Engine, stores: Stores, plan: Plan, __: Plan) -> None:
    stores[1].save_links(
        plan.id, [replace(plan.sessions[4], activity=_ran(2, day(1, 6), 6000))], []
    )


def _any_engine(
    meanwhile: Callable[[Stores, Plan, Plan], None],
) -> Callable[[Engine, Stores, Plan, Plan], None]:
    return lambda _, stores, plan, copy: meanwhile(stores, plan, copy)


@pytest.mark.parametrize("sql", [True, False], ids=["sql", "fake"])
@pytest.mark.parametrize(
    "meanwhile",
    [
        _long_run_linked_since,
        _shorter_since,
        _week_changed_since,
        _week_long_run_changed_since,
        _any_engine(_moved_since),
        _any_engine(_missed_since),
        _any_engine(_marked_since),
        _any_engine(_replaced_since),
    ],
    ids=[
        "linked",
        "distance",
        "week volume",
        "week long run",
        "moved",
        "missed",
        "marked",
        "replaced",
    ],
)
def test_an_approval_of_a_plan_that_changed_meanwhile_writes_nothing(
    migrated_engine: Engine,
    meanwhile: Callable[[Engine, Stores, Plan, Plan], None],
    *,
    sql: bool,
) -> None:
    stores, plan, copy, adjustment = _waiting(migrated_engine, sql=sql)
    adjustments = stores[2]
    meanwhile(migrated_engine, stores, plan, copy)
    rows, log = _rows(migrated_engine, stores), adjustments.list()

    with pytest.raises(PlanChangedError):
        adjustments.approve(adjustment)

    assert (_rows(migrated_engine, stores), adjustments.list()) == (rows, log)
    row = adjustments.get(adjustment)
    assert row is not None
    assert row.status is AdjustmentStatus.WAITING


def _approved(engine: Engine, *, sql: bool) -> tuple[Stores, object, Plan, Adjustment, Undo]:
    """`_waiting` approved: the stored rows before the approval, the pending copy, the approved
    row and its undo on Wednesday of week 1."""
    stores, _, copy, adjustment = _waiting(engine, sql=sql)
    rows = _rows(engine, stores)
    stores[2].approve(adjustment)
    row = stores[2].get(adjustment)
    assert row is not None
    return stores, rows, copy, row, undo_of(_active(stores[1]), row, TODAY)


@pytest.mark.parametrize("sql", [True, False], ids=["sql", "fake"])
def test_an_undo_puts_back_the_plan_before_the_approval_and_logs_its_own_row(
    migrated_engine: Engine, *, sql: bool
) -> None:
    stores, rows, _, row, undo = _approved(migrated_engine, sql=sql)
    adjustments, later = stores[2], AT + timedelta(minutes=5)

    undo_id = adjustments.undo(row.id, undo, "Put back.", later, TODAY)

    # The same ids, dates, states, contents, weeks, links and marks as before the approval.
    assert _rows(migrated_engine, stores) == rows
    assert adjustments.get(row.id) == replace(row, status=AdjustmentStatus.UNDONE)
    assert adjustments.get(undo_id) == replace(
        row,
        id=undo_id,
        at=later,
        status=AdjustmentStatus.APPLIED,
        reason="Put back.",
        facts=None,
        changes=undo.changes,
        weeks=undo.weeks,
        rules=frozenset(),
        undoes_id=row.id,
    )
    assert [r.id for r in adjustments.list()] == [undo_id, row.id]
    if sql:
        with Session(migrated_engine) as session:
            assert session.get_one(AdjustmentRow, undo_id).trigger_key is None


@pytest.mark.parametrize("sql", [True, False], ids=["sql", "fake"])
def test_an_undo_leaves_a_session_linked_since_as_it_is(
    migrated_engine: Engine, *, sql: bool
) -> None:
    stores, _, _, row, _ = _approved(migrated_engine, sql=sql)
    plans, adjustments = stores[1], stores[2]
    sunday = _active(plans).sessions[4]
    done = _ran(2, sunday.on, 6000)
    SqlActivityStore(migrated_engine).upsert([done])
    plans.save_links(row.plan_id, [replace(sunday, state=SessionState.PARTIAL, activity=done)], [])
    approved = _active(plans)
    undo = undo_of(approved, row, TODAY)

    adjustments.undo(row.id, undo, "-", AT, TODAY)

    sunday = approved.sessions[4]
    assert (undo.kept, sunday.distance_m, sunday.activity) == (1, 7 * MILE_M, done)
    assert _active(plans).sessions[4] == sunday
    assert _active(plans).sessions[2].on == day(1, 3)


Meanwhile = Callable[[Engine, Stores, Plan, Adjustment, Undo], tuple[int, date]]
"""Changes the store after the undo was worked out, and gives the adjustment to undo and today."""


def _undone_before(
    _: Engine, stores: Stores, __: Plan, row: Adjustment, undo: Undo
) -> tuple[int, date]:
    stores[2].undo(row.id, undo, "-", AT, TODAY)
    return row.id, TODAY


def _undo_of_an_undo(
    _: Engine, stores: Stores, __: Plan, row: Adjustment, undo: Undo
) -> tuple[int, date]:
    return stores[2].undo(row.id, undo, "-", AT, TODAY), TODAY


def _later_since(
    _: Engine, stores: Stores, __: Plan, row: Adjustment, ___: Undo
) -> tuple[int, date]:
    """A later adjustment moves Thursday's run, now on Friday, to Saturday."""
    plan = _active(stores[1])
    later = stores[2].start(replace(MISSED, key="activity:8"), plan.id, AT)
    assert later is not None
    friday = plan.sessions[2]
    saturday = AdjustedSession(friday, replace(friday, on=day(1, 5)))
    stores[2].apply(later, plan.id, [saturday], AdjustmentKind.MINOR, "")
    return row.id, TODAY


def _waiting_since(
    _: Engine, stores: Stores, __: Plan, row: Adjustment, ___: Undo
) -> tuple[int, date]:
    plan = _active(stores[1])
    waiting = stores[2].start(replace(MISSED, key="activity:8"), plan.id, AT)
    assert waiting is not None
    sunday = plan.sessions[4]
    stores[2].wait(waiting, [AdjustedSession(sunday, sunday)], (), (), "")
    return row.id, TODAY


def _on_friday(_: Engine, __: Stores, ___: Plan, row: Adjustment, ____: Undo) -> tuple[int, date]:
    """Thursday's run would go back to a day that has passed."""
    return row.id, day(1, 4)


def _then(meanwhile: Callable[[Engine, Stores, Plan, Plan], None]) -> Meanwhile:
    def run(
        engine: Engine, stores: Stores, copy: Plan, row: Adjustment, _: Undo
    ) -> tuple[int, date]:
        meanwhile(engine, stores, _active(stores[1]), copy)
        return row.id, TODAY

    return run


@pytest.mark.parametrize("sql", [True, False], ids=["sql", "fake"])
@pytest.mark.parametrize(
    ("meanwhile", "error"),
    [
        pytest.param(_undone_before, AdjustmentNotUndoableError, id="twice"),
        pytest.param(_undo_of_an_undo, AdjustmentNotUndoableError, id="an undo"),
        pytest.param(_later_since, PlanChangedError, id="later adjustment"),
        pytest.param(_waiting_since, PlanChangedError, id="waiting proposal"),
        pytest.param(_on_friday, PlanChangedError, id="past day"),
        pytest.param(_then(_long_run_linked_since), PlanChangedError, id="linked"),
        pytest.param(_then(_week_changed_since), PlanChangedError, id="week volume"),
        pytest.param(_then(_any_engine(_replaced_since)), PlanChangedError, id="replaced"),
    ],
)
def test_a_refused_undo_writes_nothing(
    migrated_engine: Engine, meanwhile: Meanwhile, error: type[Exception], *, sql: bool
) -> None:
    """Each check runs again in the store's transaction, after the undo was worked out."""
    stores, _, copy, row, undo = _approved(migrated_engine, sql=sql)
    adjustments = stores[2]
    target, today = meanwhile(migrated_engine, stores, copy, row, undo)
    rows, log = _rows(migrated_engine, stores), adjustments.list()

    with pytest.raises(error):
        adjustments.undo(target, undo, "-", AT, today)

    assert (_rows(migrated_engine, stores), adjustments.list()) == (rows, log)
    with pytest.raises(AdjustmentNotFoundError):
        adjustments.undo(999, undo, "-", AT, TODAY)


def test_two_undos_at_once_log_one_undo_and_refuse_the_other(migrated_engine: Engine) -> None:
    """The write lock comes before the read of the row, so the undo that waited reads the
    adjustment as undone, and no undo checks a row that the other one is about to change."""
    stores, _, _, row, undo = _approved(migrated_engine, sql=True)
    outcomes: list[object] = []

    def attempt() -> None:
        try:
            outcomes.append(stores[2].undo(row.id, undo, "-", AT, TODAY))
        except (AdjustmentNotUndoableError, PlanChangedError, DatabaseUnavailableError) as error:
            outcomes.append(type(error))

    writer = sqlite3.connect(str(migrated_engine.url.database), isolation_level=None)
    writer.execute("BEGIN IMMEDIATE")
    threads = [threading.Thread(target=attempt) for _ in range(2)]
    for thread in threads:
        thread.start()
    sleep(0.5)  # Both undos read what they can, then wait for the write lock.
    writer.execute("ROLLBACK")
    writer.close()
    for thread in threads:
        thread.join(timeout=10)

    undos = [r.id for r in stores[2].list() if r.undoes_id == row.id]
    assert len(undos) == 1
    assert sorted(outcomes, key=str) == sorted([undos[0], AdjustmentNotUndoableError], key=str)


@pytest.mark.parametrize("sql", [True, False], ids=["sql", "fake"])
def test_a_rejected_adjustment_leaves_the_plan_and_a_note_starts_one_more(
    migrated_engine: Engine, *, sql: bool
) -> None:
    stores, _, _, adjustment = _waiting(migrated_engine, sql=sql)
    adjustments = stores[2]
    rows = _rows(migrated_engine, stores)
    (waiting,) = adjustments.waiting()
    second = adjustments.start(replace(MISSED, key="activity:7"), waiting.plan_id, AT)
    assert second is not None
    adjustments.wait(second, waiting.changes, waiting.weeks, waiting.rules, REASON)

    # A reject with no note starts nothing, and writes no session or week.
    assert adjustments.reject(adjustment, None, AT, BUSY) is None
    assert _rows(migrated_engine, stores) == rows
    assert adjustments.get(adjustment) == replace(waiting, status=AdjustmentStatus.REJECTED)
    with pytest.raises(AdjustmentNotWaitingError):
        adjustments.approve(adjustment)

    # A reject with a note starts one running adjustment of the same trigger, with no key.
    later = AT + timedelta(minutes=5)
    follow_up = adjustments.reject(second, "Keep the long run", later, BUSY)
    assert follow_up is not None
    rejected = adjustments.get(second)
    assert rejected is not None
    assert (rejected.status, rejected.note, rejected.reject_note) == (
        AdjustmentStatus.REJECTED,
        None,
        "Keep the long run",
    )
    assert adjustments.get(follow_up) == replace(
        waiting,
        id=follow_up,
        at=later,
        kind=None,
        status=AdjustmentStatus.RUNNING,
        reason="",
        changes=(),
        weeks=(),
        rules=frozenset(),
        note="Keep the long run",
        follows_id=second,
    )
    assert _rows(migrated_engine, stores) == rows
    with pytest.raises(AdjustmentNotWaitingError):
        adjustments.reject(second, "Again", later, BUSY)
    # A follow-up keeps the note that it answers when it is rejected, with another note or none.
    adjustments.wait(follow_up, waiting.changes, waiting.weeks, waiting.rules, REASON)
    third = adjustments.reject(follow_up, "Not Saturday", later, BUSY)
    assert third is not None
    adjustments.wait(third, waiting.changes, waiting.weeks, waiting.rules, REASON)
    assert adjustments.reject(third, None, later, BUSY) is None
    answered, latest = adjustments.get(follow_up), adjustments.get(third)
    assert answered is not None
    assert latest is not None
    assert (answered.note, answered.reject_note) == ("Keep the long run", "Not Saturday")
    assert (latest.note, latest.reject_note, latest.follows_id) == ("Not Saturday", None, follow_up)
    assert len(adjustments.list()) == 4
    assert adjustments.taken([MISSED.key, "activity:7"]) == {MISSED.key, "activity:7"}
    if sql:
        with Session(migrated_engine) as session:
            assert session.get_one(AdjustmentRow, follow_up).trigger_key is None


@pytest.mark.parametrize("sql", [True, False], ids=["sql", "fake"])
def test_one_request_runs_at_a_time_and_a_cancelled_one_stays_cancelled(
    migrated_engine: Engine, *, sql: bool
) -> None:
    stores = _stores(migrated_engine, sql=sql)
    plan, _ = _linked_and_marked(migrated_engine, stores)
    adjustments = stores[2]
    text = "Swap Thursday and Friday"

    first = adjustments.start_request(plan.id, TODAY, text, AT)

    running = AdjustmentStatus.RUNNING
    request = Adjustment(
        first,
        AT,
        plan.id,
        TriggerKind.REQUEST,
        TODAY,
        None,
        None,
        running,
        "",
        0,
        (),
        (),
        note=text,
    )
    assert adjustments.get(first) == request
    with pytest.raises(RequestRunningError):
        adjustments.start_request(plan.id, TODAY, "Less load", AT)
    assert adjustments.list() == (request,)
    # A trigger is not held back by a running request.
    assert adjustments.start(MISSED, plan.id, AT) is not None

    cancelled = AdjustmentStatus.CANCELLED
    assert adjustments.end_running(first, cancelled, "You cancelled the request.")
    assert not adjustments.end_running(first, AdjustmentStatus.FAILED, "Again.")
    assert not adjustments.end_running(999, AdjustmentStatus.FAILED, "None.")
    rows = _rows(migrated_engine, stores)

    # A call that was in flight still counts, and nothing writes over the cancel.
    adjustments.add_try(first, ())
    thursday = plan.sessions[2].id or 0
    with pytest.raises(AdjustmentNotRunningError):
        adjustments.apply(
            first, plan.id, _moves(plan, {thursday: Weekday.FRIDAY}), AdjustmentKind.MINOR, REASON
        )
    changes, weeks, rules = _shorter_long_run(plan)
    with pytest.raises(AdjustmentNotRunningError):
        adjustments.wait(first, changes, weeks, rules, REASON)
    adjustments.finish(first, AdjustmentStatus.FAILED, "Too late.")

    assert _rows(migrated_engine, stores) == rows
    assert adjustments.get(first) == replace(
        request, status=cancelled, reason="You cancelled the request.", tries=1
    )
    calls = (
        adjustments.calls_since(AT)
        if isinstance(adjustments, FakeAdjustmentStore)
        else SqlPlanBuildStore(migrated_engine).calls_since(AT)
    )
    assert calls == 1
    # Once it ended, a new request starts.
    second = adjustments.start_request(plan.id, TODAY, "Less load", AT)
    assert second not in {first, None}
    # Its proposal waits, the runner asks again, then rejects it with a note: no second request
    # runs. The follow-up is skipped at once.
    adjustments.wait(second, changes, weeks, rules, REASON)
    third = adjustments.start_request(plan.id, TODAY, "Swap Thursday and Friday", AT)
    follow_up = adjustments.reject(second, "Keep Sunday", AT, BUSY)
    assert follow_up is not None
    held = adjustments.get(follow_up)
    assert held is not None
    assert (held.status, held.reason, held.follows_id) == (AdjustmentStatus.SKIPPED, BUSY, second)
    requests = [a for a in adjustments.list() if a.trigger is TriggerKind.REQUEST]
    assert [a.id for a in requests if a.status is AdjustmentStatus.RUNNING] == [third]


def test_requests_sent_at_once_store_one(migrated_engine: Engine) -> None:
    """Two tabs or a double click: the write lock lets one request through and refuses the rest."""
    stores = _stores(migrated_engine, sql=True)
    plan, _ = _linked_and_marked(migrated_engine, stores)
    adjustments, tabs = stores[2], 8
    barrier = threading.Barrier(tabs, timeout=5)
    ids: list[int] = []
    errors: list[Exception] = []

    def send() -> None:
        barrier.wait()
        try:
            ids.append(adjustments.start_request(plan.id, TODAY, "Less load", AT))
        except Exception as error:  # noqa: BLE001 - the test counts each refusal
            errors.append(error)

    threads = [threading.Thread(target=send) for _ in range(tabs)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()

    assert len(ids) == 1
    assert [type(error) for error in errors] == [RequestRunningError] * (tabs - 1)
    assert [row.id for row in adjustments.list()] == ids


@pytest.mark.parametrize("sql", [True, False], ids=["sql", "fake"])
def test_a_waiting_adjustment_ends_once(migrated_engine: Engine, *, sql: bool) -> None:
    stores, _, _, adjustment = _waiting(migrated_engine, sql=sql)
    adjustments = stores[2]
    rows = _rows(migrated_engine, stores)

    assert adjustments.end_waiting(adjustment, AdjustmentStatus.FAILED, "Expired.")
    ended = adjustments.get(adjustment)
    assert not adjustments.end_waiting(adjustment, AdjustmentStatus.FAILED, "Replaced.")
    assert not adjustments.end_waiting(999, AdjustmentStatus.FAILED, "Replaced.")

    assert ended is not None
    assert (ended.status, ended.reason) == (AdjustmentStatus.FAILED, "Expired.")
    assert adjustments.get(adjustment) == ended
    assert _rows(migrated_engine, stores) == rows


ReviewStores = tuple[
    SqlPlanBuildStore | FakePlanBuildStore,
    SqlPlanStore | FakePlanStore,
    SqlWeeklyReviewStore | FakeWeeklyReviewStore,
]
WEEK_3_RACE = replace(RACE_A, run_on=day(3, 5))
"""A tune-up race on Saturday of week 3, a week that has only its skeleton row."""


def _review_stores(engine: Engine, *, sql: bool) -> ReviewStores:
    if sql:
        return SqlPlanBuildStore(engine), SqlPlanStore(engine), SqlWeeklyReviewStore(engine)
    builds = FakePlanBuildStore()
    plans = FakePlanStore(builds)
    return builds, plans, FakeWeeklyReviewStore(plans)


def _reviewed(engine: Engine, stores: ReviewStores) -> tuple[Plan, int]:
    """The active design plan with a tune-up race in week 3, Tuesday's easy run linked by hand
    and Monday's lift marked, and the running review of week 2."""
    builds, plans, reviews = stores
    run = _ran(1, day(1, 1), 8000)
    SqlActivityStore(engine).upsert([run])
    proposal = design_plan()
    proposal = replace(proposal, sessions=(*proposal.sessions, race(WEEK_3_RACE)))
    pending = plans.add_pending(_built(builds), proposal, STARTS_ON, BASELINE_M, AT)
    plan = plans.approve(pending.id, AT, proposal)
    tuesday = replace(plan.sessions[0], state=SessionState.COMPLETED, activity=run)
    plans.save_links(plan.id, [replace(tuesday, manual_link=True)], [])
    plans.save_lift(replace(plan.lifts[0], state=SessionState.COMPLETED, mark=MARK))
    facts = TriggerFacts(26 * MILE_M, 20 * MILE_M, None, None, sessions=7, completed=2)
    review = reviews.open(
        TriggerKind.WEEKLY_REVIEW, review_key(day(2, 0)), plan.id, AT, on=day(2, 6), facts=facts
    )
    assert review is not None
    return _active(plans), review


def _week_3_and_4() -> Proposal:
    """The runs of week 2 in weeks 3 and 4, and its lifts in week 4."""
    plan = design_plan()
    runs = [s for s in plan.sessions if week_of(STARTS_ON, s.on) == 2]
    return Proposal(
        (),
        tuple(replace(s, on=s.on + timedelta(weeks=n)) for n in (1, 2) for s in runs),
        tuple(replace(lift, on=lift.on + timedelta(weeks=3)) for lift in plan.lifts),
    )


@pytest.mark.parametrize("sql", [True, False], ids=["sql", "fake"])
def test_a_weekly_review_adds_the_entering_weeks_to_the_active_plan_in_place(
    migrated_engine: Engine, *, sql: bool
) -> None:
    stores = _review_stores(migrated_engine, sql=sql)
    _, plans, reviews = stores
    plan, review = _reviewed(migrated_engine, stores)
    added = _week_3_and_4()

    reviews.extend(review, plan.id, None, 4, added=added, reason="Weeks 3 and 4.")

    active = _active(plans)
    assert (active.id, active.detail_through) == (plan.id, 4)
    # Every session of weeks 1 and 2, and the race of week 3, stay with their ids, links,
    # manual flags, states and marks.
    old = {s.id for s in (*plan.sessions, *plan.lifts)}
    assert [s for s in active.sessions if s.id in old] == list(plan.sessions)
    assert [lift for lift in active.lifts if lift.id in old] == list(plan.lifts)
    new = [s for s in active.sessions if s.id not in old]
    new_lifts = [lift for lift in active.lifts if lift.id not in old]
    assert [replace(s, id=None) for s in new] == list(added.sessions)
    assert [replace(lift, id=None) for lift in new_lifts] == list(added.lifts)
    assert len({s.id for s in (*new, *new_lifts)} | old) == len(old) + 12
    if sql:
        with Session(migrated_engine) as session:
            query = select(PlanSessionRow.on_date, PlanWeekRow.number).join(
                PlanWeekRow, PlanSessionRow.week_id == PlanWeekRow.id
            )
            ids = [s.id for s in (*new, *new_lifts)]
            weeks = session.execute(query.where(PlanSessionRow.id.in_(ids))).all()
            assert {(on, week_of(STARTS_ON, on)) for on, _ in weeks} == set(weeks)
    (row,) = reviews.list()
    assert (row.status, row.kind, row.reason, row.trigger, row.trigger_on) == (
        AdjustmentStatus.APPLIED,
        AdjustmentKind.MINOR,
        "Weeks 3 and 4.",
        TriggerKind.WEEKLY_REVIEW,
        day(2, 6),
    )
    assert row.changes == tuple(AdjustedSession(None, s) for s in (*added.sessions, *added.lifts))
    assert row.facts is not None
    assert (row.facts.sessions, row.facts.completed) == (7, 2)
    # The next link recompute changes nothing: the new sessions are in the future.
    activities = SqlActivityStore(migrated_engine)
    LinkManager(plans, activities, today=lambda: TODAY, now=lambda: AT).link()
    assert _active(plans) == active
    # The week is reviewed once: its key is taken, and the window has moved.
    assert reviews.open(TriggerKind.WEEKLY_REVIEW, review_key(day(2, 0)), plan.id, AT) is None
    with pytest.raises(PlanChangedError):
        reviews.extend(review, plan.id, None, 4, added=added, reason="Again.")
    assert _active(plans) == active


_TREND = FitnessTrend(
    46.0,
    47.2,
    0.6,
    12,
    (TrendWeek(day(1, 0), 46.8, 3), TrendWeek(day(2, 0), 47.3, 2)),
    easy_faster_s_per_km=4.2,
)
_RESULT = Result(10_000, 2700, day(1, 5), "10K")


def _proposed(stores: ReviewStores, plan: Plan, review: int, change: NextWeekChange) -> NextWeek:
    proposal = NextWeek(
        review, plan.id, day(3, 0), change, "Next week.", trend=_TREND, result=_RESULT
    )
    stores[2].stage(proposal)
    return proposal


@pytest.mark.parametrize("sql", [True, False], ids=["sql", "fake"])
def test_a_next_week_proposal_waits_and_its_approval_extends_the_plan(
    migrated_engine: Engine, *, sql: bool
) -> None:
    stores = _review_stores(migrated_engine, sql=sql)
    _, plans, reviews = stores
    plan, review = _reviewed(migrated_engine, stores)
    added = _week_3_and_4()
    was, short = added.sessions[0], replace(added.sessions[0], distance_m=2 * MILE_M)
    added = replace(added, sessions=(short, *added.sessions[1:]))
    travel = Disruption(short.on, short.on, DisruptionMode.REDUCED, 7, "Travel")
    rules = (WeekRules(travel, (AdjustedSession(was, short),), "1 run short."),)
    change = NextWeekChange(added, None, 4, rules=rules)
    proposal = _proposed(stores, plan, review, change)

    (row,) = reviews.list()
    assert (row.status, row.reason) == (AdjustmentStatus.PROPOSED, "Next week.")
    assert row.changes == tuple(AdjustedSession(None, s) for s in (*added.sessions, *added.lifts))
    assert reviews.next_weeks() == (proposal,)
    assert _active(plans) == plan
    assert reviews.approved_step(_RESULT) == 0

    reviews.extend(review, plan.id, None, 4, added=added, reason="Next week.", at=AT, rules=rules)

    assert _active(plans).detail_through == 4
    logged, applied = reviews.list()
    assert applied.status is AdjustmentStatus.APPLIED
    run_id = next(s.id for s in _active(plans).sessions if s.on == short.on)
    assert run_id is not None
    assert logged.changes == (AdjustedSession(replace(was, id=run_id), replace(short, id=run_id)),)
    assert (logged.disruption_id, logged.reason, logged.at) == (7, "1 run short.", AT)
    assert reviews.next_weeks() == (replace(proposal, status=NextWeekStatus.APPROVED),)
    assert reviews.approved_step(_RESULT) == pytest.approx(0.6)
    assert reviews.approved_step(replace(_RESULT, duration_s=2600)) == 0
    with pytest.raises(PlanChangedError):
        reviews.approve_step(review, AT)


@pytest.mark.parametrize("sql", [True, False], ids=["sql", "fake"])
@pytest.mark.parametrize("status", [NextWeekStatus.DECLINED, NextWeekStatus.EXPIRED])
def test_a_next_week_proposal_that_ends_changes_nothing(
    migrated_engine: Engine, status: NextWeekStatus, *, sql: bool
) -> None:
    stores = _review_stores(migrated_engine, sql=sql)
    _, plans, reviews = stores
    plan, review = _reviewed(migrated_engine, stores)
    added = _week_3_and_4()
    proposal = _proposed(stores, plan, review, NextWeekChange(added, None, 4))

    assert reviews.end_next_week(review, status, "Kept.", AT)
    assert not reviews.end_next_week(review, status, "Again.", AT)

    (row,) = reviews.list()
    ended = (
        AdjustmentStatus.REJECTED if status is NextWeekStatus.DECLINED else AdjustmentStatus.FAILED
    )
    assert (row.status, row.reason) == (ended, "Kept.")
    assert reviews.next_weeks() == (replace(proposal, status=status, reason="Kept."),)
    with pytest.raises(PlanChangedError):
        reviews.extend(review, plan.id, None, 4, added=added, reason="", at=AT)
    assert _active(plans) == plan
    assert reviews.approved_step(_RESULT) == 0


@pytest.mark.parametrize("sql", [True, False], ids=["sql", "fake"])
def test_a_next_week_proposal_with_only_a_step_applies_the_step(
    migrated_engine: Engine, *, sql: bool
) -> None:
    stores = _review_stores(migrated_engine, sql=sql)
    _, plans, reviews = stores
    plan, review = _reviewed(migrated_engine, stores)
    _proposed(stores, plan, review, NextWeekChange())

    reviews.approve_step(review, AT)

    assert reviews.list()[0].status is AdjustmentStatus.APPLIED
    assert reviews.next_weeks()[0].status is NextWeekStatus.APPROVED
    assert reviews.approved_step(_RESULT) == pytest.approx(0.6)
    assert _active(plans) == plan
    assert not reviews.end_next_week(review, NextWeekStatus.DECLINED, "", AT)


def _replaced(stores: ReviewStores, plan: Plan, _: int) -> None:
    builds, plans = stores[0], stores[1]
    copy = Proposal(plan.weeks, plan.sessions, plan.lifts)
    plans.approve(plans.add_pending(_built(builds), copy, STARTS_ON, BASELINE_M, AT).id, AT)


def _window_moved(stores: ReviewStores, plan: Plan, _: int) -> None:
    other = stores[2].open(TriggerKind.WEEKLY_REVIEW, "review:other", plan.id, AT)
    assert other is not None
    week_3 = Proposal((), _week_3_and_4().sessions[:5])
    stores[2].extend(other, plan.id, None, 3, added=week_3, reason="")


def _finished(stores: ReviewStores, _: Plan, review: int) -> None:
    stores[2].finish(review, AdjustmentStatus.FAILED, "Restarted.")


@pytest.mark.parametrize("sql", [True, False], ids=["sql", "fake"])
@pytest.mark.parametrize(
    ("meanwhile", "added"),
    [
        (_replaced, _week_3_and_4()),
        (_window_moved, _week_3_and_4()),
        (_finished, _week_3_and_4()),
        # A race, a run in week 5, and a lift in week 2 are not Claude's to add.
        (None, Proposal((), (race(replace(WEEK_3_RACE, run_on=day(4, 5))),))),
        (None, Proposal((), (replace(design_plan().sessions[0], on=day(5, 1)),))),
        (None, Proposal((), (), (replace(design_plan().lifts[0], on=day(2, 0)),))),
        # Week 4 alone after another review moved the window to week 3.
        (_window_moved, Proposal((), _week_3_and_4().sessions[5:], _week_3_and_4().lifts)),
    ],
    ids=["replaced", "window moved", "not running", "race", "week 5", "week 2", "week 4 only"],
)
def test_a_weekly_review_of_a_plan_that_changed_writes_nothing(
    migrated_engine: Engine,
    meanwhile: Callable[[ReviewStores, Plan, int], None] | None,
    added: Proposal,
    *,
    sql: bool,
) -> None:
    stores = _review_stores(migrated_engine, sql=sql)
    _, plans, reviews = stores
    plan, review = _reviewed(migrated_engine, stores)
    if meanwhile is not None:
        meanwhile(stores, plan, review)
    before, log = _active(plans), reviews.list()

    with pytest.raises(PlanChangedError):
        reviews.extend(review, plan.id, None, 4, added=added, reason="Weeks 3 and 4.")

    assert (_active(plans), reviews.list()) == (before, log)


@pytest.mark.parametrize("sql", [True, False], ids=["sql", "fake"])
def test_a_weekly_review_adds_no_session_to_a_week_that_has_one(
    migrated_engine: Engine, *, sql: bool
) -> None:
    """A week 3 run in a plan whose window ends at week 2, as after a rebuild: the review
    stops. A window stored as 2 is the default window."""
    stores = _review_stores(migrated_engine, sql=sql)
    builds, plans, reviews = stores
    proposal = design_plan()
    proposal = replace(proposal, sessions=(*proposal.sessions, _week_3_and_4().sessions[0]))
    pending = plans.add_pending(
        _built(builds), proposal, STARTS_ON, BASELINE_M, AT, detail_through=2
    )
    plan = plans.approve(pending.id, AT, proposal)
    review = reviews.open(TriggerKind.WEEKLY_REVIEW, "review:week-2", plan.id, AT)
    assert review is not None

    with pytest.raises(PlanChangedError):
        reviews.extend(review, plan.id, None, 4, added=_week_3_and_4(), reason="")

    assert _active(plans) == plan
    assert reviews.list()[0].status is AdjustmentStatus.RUNNING


@pytest.mark.parametrize("sql", [True, False], ids=["sql", "fake"])
def test_a_weekly_review_extends_a_window_stored_as_2_as_the_default_window(
    migrated_engine: Engine, *, sql: bool
) -> None:
    """A migrated event plan stores 2, a new one None: both are weeks 1 to 2."""
    builds, plans, reviews = _review_stores(migrated_engine, sql=sql)
    proposal = design_plan()
    pending = plans.add_pending(
        _built(builds), proposal, STARTS_ON, BASELINE_M, AT, detail_through=2
    )
    plan = plans.approve(pending.id, AT, proposal)
    review = reviews.open(TriggerKind.WEEKLY_REVIEW, "review:week-2", plan.id, AT)
    assert review is not None

    reviews.extend(review, plan.id, None, 4, added=_week_3_and_4(), reason="")

    assert _active(plans).detail_through == 4


@pytest.mark.parametrize("sql", [True, False], ids=["sql", "fake"])
def test_a_weekly_review_leaves_a_waiting_proposal_and_its_sessions_as_they_were(
    migrated_engine: Engine, *, sql: bool
) -> None:
    stores = _review_stores(migrated_engine, sql=sql)
    plan, review = _reviewed(migrated_engine, stores)
    reviews = stores[2]
    adjustment = reviews.start(MISSED, plan.id, AT)
    assert adjustment is not None
    reviews.wait(adjustment, *_shorter_long_run(plan, SessionMove(2, Weekday.FRIDAY)), REASON)
    waiting = reviews.waiting()

    reviews.extend(review, plan.id, None, 4, added=_week_3_and_4(), reason="Weeks 3 and 4.")

    assert reviews.waiting() == waiting
    held = {s.id for c in waiting[0].changes for s in (c.before, c.after) if s is not None}
    after = _active(stores[1])
    assert [s for s in after.sessions if s.id in held] == [s for s in plan.sessions if s.id in held]
    # The window moved to week 4, and the proposal still applies.
    reviews.approve(adjustment)
    approved = reviews.get(adjustment)
    assert approved is not None
    assert approved.status is AdjustmentStatus.APPROVED


@pytest.mark.parametrize("sql", [True, False], ids=["sql", "fake"])
def test_a_weekly_review_extends_no_maintenance_plan(migrated_engine: Engine, *, sql: bool) -> None:
    """A maintenance plan with empty weeks 3 and 4: only an event plan has a window that slides."""
    builds, plans, reviews = _review_stores(migrated_engine, sql=sql)
    proposal = design_plan()
    pending = plans.add_pending(
        _built(builds, PlanKind.MAINTENANCE), proposal, STARTS_ON, BASELINE_M, AT
    )
    plan = plans.approve(pending.id, AT, proposal)
    review = reviews.open(TriggerKind.WEEKLY_REVIEW, "review:week-2", plan.id, AT)
    assert review is not None

    with pytest.raises(PlanChangedError):
        reviews.extend(review, plan.id, None, 4, added=_week_3_and_4(), reason="")

    assert _active(plans) == plan


def test_a_weekly_review_extends_no_plan_while_a_build_runs(migrated_engine: Engine) -> None:
    """A rebuild that started during the review's call would land against the old window."""
    stores = _review_stores(migrated_engine, sql=True)
    builds, plans, reviews = stores
    plan, review = _reviewed(migrated_engine, stores)
    builds.start(HALF, AT, base_plan_id=plan.id)

    with pytest.raises(PlanChangedError):
        reviews.extend(review, plan.id, None, 4, added=_week_3_and_4(), reason="")

    assert _active(plans) == plan


def test_a_weekly_review_that_the_database_refuses_is_not_a_reviewed_week(
    migrated_engine: Engine,
) -> None:
    """Only the unique key means that the week has its review: a row that breaks another rule,
    such as a NOT NULL column, is a fault."""
    reviews = SqlWeeklyReviewStore(migrated_engine)
    with migrated_engine.begin() as connection:
        connection.execute(
            text(
                "CREATE TRIGGER refuse BEFORE INSERT ON adjustment BEGIN "
                "SELECT RAISE(ABORT, 'NOT NULL constraint failed: adjustment.note'); END"
            )
        )

    with pytest.raises(DatabaseUnavailableError):
        reviews.open(TriggerKind.WEEKLY_REVIEW, "review:week-2", 1, AT)


def _rolling(engine: Engine, stores: ReviewStores) -> tuple[Plan, int]:
    """The active maintenance plan with a linked run in week 1, and in week 2 a run linked by
    code, a run linked by hand, a missed run and a marked lift; and the running review of
    week 2."""
    builds, plans, reviews = stores
    proposal = maintenance_plan()
    # A run of week 3 that a niggle capped: the copy keeps its distance from before the cap.
    sessions = [
        replace(s, uncapped_m=6 * MILE_M, uncapped_zone=PaceZoneName.THRESHOLD)
        if s.on == day(3, 1)
        else s
        for s in proposal.sessions
    ]
    proposal = replace(proposal, sessions=tuple(sessions))
    pending = plans.add_pending(
        _built(builds, PlanKind.MAINTENANCE), proposal, STARTS_ON, BASELINE_M, AT
    )
    plan = plans.approve(pending.id, AT, proposal)
    first, linked, by_hand, missed = (
        plan.sessions[0],
        *(s for s in plan.sessions if week_of(STARTS_ON, s.on) == 2),
    )[:4]
    runs = [_ran(n, s.on, s.distance_m) for n, s in enumerate((first, linked, by_hand), start=1)]
    SqlActivityStore(engine).upsert(runs)
    done = SessionState.COMPLETED
    plans.save_links(
        plan.id,
        [
            replace(first, state=done, activity=runs[0]),
            replace(linked, state=done, activity=runs[1]),
            replace(by_hand, state=done, activity=runs[2], manual_link=True),
            replace(missed, state=SessionState.MISSED),
        ],
        [],
    )
    week_2_lift = next(lift for lift in plan.lifts if week_of(STARTS_ON, lift.on) == 2)
    plans.save_lift(replace(week_2_lift, state=done, mark=MARK))
    review = reviews.open(
        TriggerKind.WEEKLY_REVIEW, review_key(day(2, 0)), plan.id, AT, on=day(2, 6)
    )
    assert review is not None
    return _active(plans), review


def _rolled_by_1(plan: Plan) -> RolledPlan:
    roll = rolled(plan, 1, MAINTENANCE_TEMPLATE, ZONES)
    assert roll is not None
    return roll


@pytest.mark.parametrize("sql", [True, False], ids=["sql", "fake"])
def test_a_roll_replaces_the_maintenance_plan_with_its_next_4_weeks(
    migrated_engine: Engine, *, sql: bool
) -> None:
    stores = _review_stores(migrated_engine, sql=sql)
    _, plans, reviews = stores
    read, review = _rolling(migrated_engine, stores)
    roll = _rolled_by_1(read)
    # A run of week 3 links after the review read the plan: the copy holds it.
    late = _ran(9, read.sessions[10].on, 8000)
    SqlActivityStore(migrated_engine).upsert([late])
    plans.save_links(read.id, [replace(read.sessions[10], activity=late)], [])
    old = _active(plans)

    new = reviews.roll(
        review, read.id, 1, added=roll.added, baseline_m=roll.baseline_m, reason="Rolled.", at=AT
    )

    assert new == _active(plans)
    assert new.id != old.id
    assert (new.kind, new.starts_on, new.baseline_weekly_m, new.weekly_target_m) == (
        PlanKind.MAINTENANCE,
        day(2, 0),
        roll.baseline_m,
        old.weekly_target_m,
    )
    assert (new.rolled_from_id, old.rolled_from_id) == (old.id, None)
    assert [w.number for w in new.weeks] == [1, 2, 3, 4]
    # Weeks 1 to 3 are old weeks 2 to 4 with every link, manual flag, state and mark, the late
    # link too; week 4 is the added week.
    kept = Proposal(
        tuple(replace(w, number=w.number - 1) for w in old.weeks[1:]),
        tuple(s for s in old.sessions if s.on >= day(2, 0)),
        tuple(lift for lift in old.lifts if lift.on >= day(2, 0)),
    )
    assert _without_ids(Proposal(new.weeks, new.sessions, new.lifts)) == _without_ids(
        merged(kept, roll.added)
    )
    assert new.sessions[5].activity == late
    assert [(s.uncapped_m, s.uncapped_zone) for s in new.sessions if s.on == day(3, 1)] == [
        (6 * MILE_M, PaceZoneName.THRESHOLD)
    ]
    assert [(s.state, s.manual_link) for s in new.sessions[:3]] == [
        (SessionState.COMPLETED, False),
        (SessionState.COMPLETED, True),
        (SessionState.MISSED, False),
    ]
    assert (new.lifts[0].state, new.lifts[0].mark) == (SessionState.COMPLETED, MARK)
    # The dropped week stays on the replaced plan, and its run still shows its session.
    assert plans.get(old.id) == replace(old, state=PlanState.REPLACED)
    assert plans.sessions_of([1, 2]) == {1: old.sessions[0], 2: new.sessions[0]}
    (row,) = reviews.list()
    assert (row.status, row.kind, row.reason) == (
        AdjustmentStatus.APPLIED,
        AdjustmentKind.MINOR,
        "Rolled.",
    )
    assert row.changes == tuple(
        AdjustedSession(None, s) for s in (*roll.added.sessions, *roll.added.lifts)
    )


def _pending(stores: ReviewStores, plan: Plan, _: int) -> None:
    copy = Proposal(plan.weeks, plan.sessions, plan.lifts)
    builds = stores[0]
    stores[1].add_pending(_built(builds, PlanKind.MAINTENANCE), copy, STARTS_ON, BASELINE_M, AT)


def _replaced_by_copy(stores: ReviewStores, plan: Plan, _: int) -> None:
    _pending(stores, plan, 0)
    pending = stores[1].pending()
    assert pending is not None
    stores[1].approve(pending.id, AT)


@pytest.mark.parametrize("sql", [True, False], ids=["sql", "fake"])
@pytest.mark.parametrize(
    ("meanwhile", "week"),
    [(_pending, 4), (_replaced_by_copy, 4), (_finished, 4), (None, 5)],
    ids=["pending", "replaced", "not running", "outside the added weeks"],
)
def test_a_roll_of_a_plan_that_changed_writes_nothing(
    migrated_engine: Engine,
    meanwhile: Callable[[ReviewStores, Plan, int], None] | None,
    week: int,
    *,
    sql: bool,
) -> None:
    stores = _review_stores(migrated_engine, sql=sql)
    _, plans, reviews = stores
    plan, review = _rolling(migrated_engine, stores)
    roll = _rolled_by_1(plan)
    added = replace(roll.added, weeks=tuple(replace(w, number=week) for w in roll.added.weeks))
    if meanwhile is not None:
        meanwhile(stores, plan, review)
    before, active, log = plans.get(plan.id), _active(plans), reviews.list()

    with pytest.raises(PlanChangedError):
        reviews.roll(review, plan.id, 1, added=added, baseline_m=0, reason="", at=AT)

    assert (plans.get(plan.id), _active(plans), reviews.list()) == (before, active, log)


def test_a_roll_waits_for_a_running_build_and_a_restart_fails_the_review(
    migrated_engine: Engine,
) -> None:
    stores = _review_stores(migrated_engine, sql=True)
    builds, plans, reviews = stores
    plan, review = _rolling(migrated_engine, stores)
    roll = _rolled_by_1(plan)
    builds.start_maintenance(BASELINE_M, plan.id, AT)
    reviews.add_try(review, ())

    with pytest.raises(PlanChangedError):
        reviews.roll(review, plan.id, 1, added=roll.added, baseline_m=0, reason="", at=AT)

    assert _active(plans) == plan
    # The review's call counts with the builds' calls, and a restart fails the review for good.
    assert SqlPlanBuildStore(migrated_engine).calls_since(AT - timedelta(days=1)) == 1
    SqlAdjustmentStore(migrated_engine).abandon_running("Restarted.")
    assert (reviews.list()[0].status, reviews.list()[0].reason) == (
        AdjustmentStatus.FAILED,
        "Restarted.",
    )
    assert reviews.open(TriggerKind.WEEKLY_REVIEW, review_key(day(2, 0)), plan.id, AT) is None


def _disruptions(
    engine: Engine,
    plans: SqlPlanStore | FakePlanStore,
    adjustments: SqlAdjustmentStore | FakeAdjustmentStore,
) -> SqlDisruptionStore | FakeDisruptionStore:
    if isinstance(plans, FakePlanStore) and isinstance(adjustments, FakeAdjustmentStore):
        return FakeDisruptionStore(plans, adjustments)
    return SqlDisruptionStore(engine)


@pytest.mark.parametrize("sql", [True, False], ids=["sql", "fake"])
def test_a_disruption_round_trips_and_a_date_change_takes_the_next_revision(
    migrated_engine: Engine, *, sql: bool
) -> None:
    _, plans, adjustments = _stores(migrated_engine, sql=sql)
    store = _disruptions(migrated_engine, plans, adjustments)
    later = store.save_row(Disruption(day(3, 0), day(3, 4), reason="Work"), AT)
    first = store.save_row(Disruption(day(1, 0), day(1, 4), DisruptionMode.OFF, None, "Ski"), AT)

    assert store.disruptions() == (first, later)
    assert (first.id, first.revision, first.mode) == (2, 1, DisruptionMode.OFF)
    # A new reason keeps the revision; new dates or a new mode take the next one.
    assert store.save_row(replace(first, reason="Skiing"), AT).revision == 1
    moved = store.save_row(replace(first, ends_on=day(1, 6), reason="Skiing"), AT)
    assert (moved.revision, store.get(2)) == (2, moved)
    reduced = store.save_row(replace(moved, mode=DisruptionMode.REDUCED), AT)
    assert reduced.revision == 3
    # An overlap is refused and writes nothing; so is an unknown id.
    with pytest.raises(InvalidDisruptionError, match="Dec 21 to Dec 25"):
        store.save_row(Disruption(day(2, 6), day(3, 0), reason="Overlap"), AT)
    with pytest.raises(DisruptionNotFoundError):
        store.save_row(Disruption(day(5, 0), day(5, 1), id=9, reason="Gone"), AT)
    assert store.disruptions() == (reduced, later)
    assert store.get(9) is None


WEEK_1 = Disruption(day(1, 0), day(1, 6), reason="Travel")
"""Lifts on Monday and Friday, the threshold run on Wednesday, the long run on Sunday."""
BEFORE_WEEK_1 = date(2026, 12, 4)


def _disrupted(
    engine: Engine, *, sql: bool
) -> tuple[Stores, SqlDisruptionStore | FakeDisruptionStore, Plan]:
    """The active design plan, and its disruption store."""
    stores = _stores(engine, sql=sql)
    builds, plans, adjustments = stores
    pending = plans.add_pending(_built(builds), design_plan(), STARTS_ON, BASELINE_M, AT)
    plan = plans.approve(pending.id, AT, design_plan())
    return stores, _disruptions(engine, plans, adjustments), plan


TABLES = (
    "plan",
    "plan_week",
    "plan_session",
    "plan_exercise",
    "adjustment",
    "disruption",
    "niggle",
)


def _all_rows(engine: Engine, stores: Stores, store: object) -> object:
    """Every stored row of the plans, the log and the disruptions, or those of the fakes."""
    _, plans, adjustments = stores
    if isinstance(plans, FakePlanStore) and isinstance(adjustments, FakeAdjustmentStore):
        assert isinstance(store, FakeDisruptionStore | FakeNiggleStore)
        return list(plans.plans), dict(adjustments.rows), dict(store.rows)
    with engine.connect() as connection:
        return [
            connection.execute(text(f"SELECT * FROM {table} ORDER BY id")).all()  # noqa: S608
            for table in TABLES
        ]


@pytest.mark.parametrize("mode", [DisruptionMode.REDUCED, DisruptionMode.OFF])
@pytest.mark.parametrize("sql", [True, False], ids=["sql", "fake"])
def test_a_saved_disruption_writes_its_rule_changes_in_place_and_logs_them(
    migrated_engine: Engine, *, sql: bool, mode: DisruptionMode
) -> None:
    (_, plans, adjustments), store, plan = _disrupted(migrated_engine, sql=sql)
    d = replace(WEEK_1, mode=mode)
    writes = rule_changes(plan, d, ZONES, DistanceUnit.MILES, BEFORE_WEEK_1)

    saved = store.save(d, plan.id, writes, "By rule.", propose=False, at=AT)

    after = {c.after.id: c.after for c in writes if c.after}
    active = _active(plans)
    assert len(after) == 7
    assert [*active.sessions, *active.lifts] == [
        after.get(s.id, s) for s in (*plan.sessions, *plan.lifts)
    ]
    (row,) = adjustments.list()
    assert (row.id, row.trigger, row.trigger_on, row.status, row.kind) == (
        saved.rule_row_id,
        TriggerKind.DISRUPTION,
        day(1, 0),
        AdjustmentStatus.APPLIED,
        AdjustmentKind.MAJOR,
    )
    assert (row.reason, row.disruption_id, row.changes) == ("By rule.", saved.disruption.id, writes)
    assert not undoable(row)
    assert (saved.proposal_row_id, store.disruptions()) == (None, (saved.disruption,))
    # The link job after the range leaves each skipped session skipped: never missed.
    activities = SqlActivityStore(migrated_engine)
    LinkManager(plans, activities, today=lambda: day(2, 2), now=lambda: AT).link()
    skipped = {s.id for s in after.values() if s.state is SessionState.SKIPPED}
    ruled = _active(plans)
    assert skipped == {
        s.id for s in (*ruled.sessions, *ruled.lifts) if s.state is SessionState.SKIPPED
    }


def _linked(engine: Engine, stores: Stores, plan: Plan, _: object) -> None:
    run = _ran(1, day(1, 2), 8000)
    SqlActivityStore(engine).upsert([run])
    linked = replace(plan.sessions[1], state=SessionState.COMPLETED, activity=run)
    stores[1].save_links(plan.id, [linked], [])


def _marked(_: Engine, stores: Stores, plan: Plan, __: object) -> None:
    stores[1].save_lift(replace(plan.lifts[1], state=SessionState.COMPLETED, mark=MARK))


def _shortened(_: Engine, stores: Stores, plan: Plan, __: object) -> None:
    run = plan.sessions[1]
    adjustment = stores[2].start(replace(MISSED, session=run), plan.id, AT)
    assert adjustment is not None
    shorter = replace(run, distance_m=run.distance_m - 1000)
    stores[2].wait(adjustment, [AdjustedSession(run, shorter)], (), frozenset(), REASON)
    stores[2].approve(adjustment)


def _overlapped(_: Engine, __: Stores, ___: Plan, store: object) -> None:
    assert isinstance(store, SqlDisruptionStore | FakeDisruptionStore)
    store.save_row(Disruption(day(1, 6), day(2, 0), reason="Ski"), AT)


def _another_plan(_: Engine, stores: Stores, plan: Plan, __: object) -> None:
    pending = stores[1].add_pending(_built(stores[0]), design_plan(), STARTS_ON, BASELINE_M, AT)
    stores[1].approve(pending.id, AT)
    assert _active(stores[1]).id != plan.id


@pytest.mark.parametrize("sql", [True, False], ids=["sql", "fake"])
@pytest.mark.parametrize("meanwhile", [_linked, _marked, _shortened, _overlapped, _another_plan])
def test_a_refused_disruption_save_writes_nothing(
    migrated_engine: Engine,
    *,
    sql: bool,
    meanwhile: Callable[[Engine, Stores, Plan, object], None],
) -> None:
    stores, store, plan = _disrupted(migrated_engine, sql=sql)
    writes = rule_changes(plan, WEEK_1, ZONES, DistanceUnit.MILES, BEFORE_WEEK_1)
    meanwhile(migrated_engine, stores, plan, store)
    before = _all_rows(migrated_engine, stores, store)

    with pytest.raises((PlanChangedError, InvalidDisruptionError)):
        store.save(WEEK_1, plan.id, writes, "By rule.", propose=True, at=AT)

    assert _all_rows(migrated_engine, stores, store) == before


@pytest.mark.parametrize("sql", [True, False], ids=["sql", "fake"])
def test_a_saved_disruption_ends_a_waiting_proposal_in_its_range_and_starts_one_proposal(
    migrated_engine: Engine, *, sql: bool
) -> None:
    # The waiting proposal makes the interval run of week 2 easy.
    stores, plan, _, waiting = _waiting(migrated_engine, sql=sql)
    store = _disruptions(migrated_engine, stores[1], stores[2])
    elsewhere = Disruption(day(3, 0), day(3, 2), reason="Work")
    store.save(elsewhere, plan.id, (), "", propose=False, at=AT)
    kept = stores[2].get(waiting)
    assert kept is not None
    assert kept.status is AdjustmentStatus.WAITING
    # Moved away from week 2, the disruption ends the proposal: its old range held the days.
    stored = store.save_row(Disruption(day(2, 0), day(2, 6), reason="Travel"), AT)
    moved = replace(stored, starts_on=day(4, 0), ends_on=day(4, 6))
    writes = rule_changes(plan, moved, ZONES, DistanceUnit.MILES, TODAY)

    saved = store.save(moved, plan.id, writes, "By rule.", propose=True, at=AT)
    again = store.save(
        replace(saved.disruption, reason="Trip"),
        plan.id,
        (),
        "",
        propose=True,
        at=AT,
    )

    ended = stores[2].get(waiting)
    assert ended is not None
    assert (ended.status, ended.reason) == (AdjustmentStatus.FAILED, WAITING_ENDED)
    assert (again.rule_row_id, again.proposal_row_id) == (None, None)
    proposal = stores[2].by_key("disruption:2:2")
    assert proposal is not None
    assert (proposal.id, proposal.status, proposal.trigger, proposal.disruption_id) == (
        saved.proposal_row_id,
        AdjustmentStatus.RUNNING,
        TriggerKind.DISRUPTION,
        saved.disruption.id,
    )
    # The follow-up of a reject with a note keeps the disruption.
    last = plan.sessions[-1]
    stores[2].wait(proposal.id, [AdjustedSession(last, last)], (), (), "Ramp back.")
    follow_up = stores[2].reject(proposal.id, "Less", AT, "busy")
    assert follow_up is not None
    row = stores[2].get(follow_up)
    assert row is not None
    assert (row.status, row.disruption_id) == (AdjustmentStatus.RUNNING, saved.disruption.id)


def _ruled_week_1(
    stores: Stores, store: SqlDisruptionStore | FakeDisruptionStore, plan: Plan
) -> SavedDisruption:
    """Week 1 saved reduced, and Claude's proposal for week 2 waits."""
    writes = rule_changes(plan, WEEK_1, ZONES, DistanceUnit.MILES, BEFORE_WEEK_1)
    saved = store.save(WEEK_1, plan.id, writes, "By rule.", propose=True, at=AT)
    last = plan.sessions[-1]
    stores[2].wait(saved.proposal_row_id or 0, [AdjustedSession(last, last)], (), (), "Ramp.")
    return saved


def _row(stores: Stores, adjustment_id: int | None) -> Adjustment:
    row = stores[2].get(adjustment_id or 0)
    assert row is not None
    return row


@pytest.mark.parametrize("sql", [True, False], ids=["sql", "fake"])
def test_a_deleted_disruption_puts_its_sessions_back_and_ends_its_rows(
    migrated_engine: Engine, *, sql: bool
) -> None:
    stores, store, plan = _disrupted(migrated_engine, sql=sql)
    saved = _ruled_week_1(stores, store, plan)
    (rule,) = store.rule_rows(saved.disruption.id or 0)
    back = [AdjustedSession(c.after, c.before) for c in rule.changes]
    _linked(migrated_engine, stores, plan, store)
    before = _all_rows(migrated_engine, stores, store)

    # A session linked since: nothing is written.
    with pytest.raises(PlanChangedError):
        store.delete(1, plan.id, back)
    assert _all_rows(migrated_engine, stores, store) == before
    with pytest.raises(DisruptionNotFoundError):
        store.delete(9, None, ())
    store.delete(1, plan.id, [c for c in back if c.before and c.before.id != plan.sessions[1].id])

    active = _active(stores[1])
    assert [*active.sessions[2:], *active.lifts] == [*plan.sessions[2:], *plan.lifts]
    assert (store.disruptions(), store.rule_rows(1)) == ((), ())
    assert _row(stores, rule.id).status is AdjustmentStatus.UNDONE
    proposal = _row(stores, saved.proposal_row_id)
    assert (proposal.status, proposal.reason) == (AdjustmentStatus.FAILED, REMOVED)


CARRY_REASON = "You carried the long run."


def _carry(
    engine: Engine, *, sql: bool
) -> tuple[Stores, SqlDisruptionStore | FakeDisruptionStore, Disruption, AdjustedSession]:
    """Week 1 off, and the carry of its long run to Tuesday of week 2, not written yet."""
    stores, store, plan = _disrupted(engine, sql=sql)
    off = replace(WEEK_1, mode=DisruptionMode.OFF)
    writes = rule_changes(plan, off, ZONES, DistanceUnit.MILES, BEFORE_WEEK_1)
    saved = store.save(off, plan.id, writes, "By rule.", propose=False, at=AT)
    long_run = next(s for s in plan.sessions if s.on == day(1, 6))
    easy = next(s for s in _active(stores[1]).sessions if s.on == day(2, 1))
    return stores, store, saved.disruption, carry_change(long_run, easy)


def _write_carry(
    store: SqlDisruptionStore | FakeDisruptionStore, d: Disruption, plan: Plan, c: AdjustedSession
) -> int:
    rules = frozenset({MajorRule.LONG_RUN})
    return store.carry(d, plan.id, c, rules=rules, reason=CARRY_REASON, at=AT)


@pytest.mark.parametrize("sql", [True, False], ids=["sql", "fake"])
def test_a_carried_run_round_trips_and_its_undo_frees_the_carry(
    migrated_engine: Engine, *, sql: bool
) -> None:
    stores, store, disruption, change = _carry(migrated_engine, sql=sql)
    _, plans, adjustments = stores
    ruled = _active(plans)
    assert change.after is not None

    row_id = _write_carry(store, disruption, ruled, change)

    (carried,) = [s for s in _active(plans).sessions if s.on == day(2, 1)]
    assert (carried, carried.carried_from) == (change.after, day(1, 6))
    row = _row(stores, row_id)
    assert (row.changes, row.weeks, row.disruption_id) == ((change,), (), disruption.id)
    assert (row.trigger, row.trigger_on, row.kind, row.status, row.reason) == (
        TriggerKind.HAND_MOVE,
        day(2, 1),
        AdjustmentKind.MAJOR,
        AdjustmentStatus.APPLIED,
        CARRY_REASON,
    )
    # The carry is no rule row: it is the disruption's own, and the log's newest.
    (rule,) = store.rule_rows(disruption.id or 0)
    assert (store.carry_of(disruption.id or 0), store.later(rule.id)) == (row, (row,))
    # A second carry writes nothing, and so does one of a run that is no longer as before.
    rows = _all_rows(migrated_engine, stores, store)
    other = next(s for s in ruled.sessions if s.on == day(2, 3))
    for again in (change, replace(change, before=other)):
        with pytest.raises(PlanChangedError):
            _write_carry(store, disruption, ruled, again)
    assert _all_rows(migrated_engine, stores, store) == rows

    adjustments.undo(row_id, undo_of(_active(plans), row, BEFORE_WEEK_1), "-", AT, BEFORE_WEEK_1)

    assert _active(plans) == ruled
    assert store.carry_of(disruption.id or 0) is None
    assert _write_carry(store, disruption, ruled, change) > row_id


@pytest.mark.parametrize("sql", [True, False], ids=["sql", "fake"])
def test_a_deleted_disruption_ends_its_carry_too(migrated_engine: Engine, *, sql: bool) -> None:
    stores, store, disruption, change = _carry(migrated_engine, sql=sql)
    plan = _active(stores[1])
    row_id = _write_carry(store, disruption, plan, change)

    store.delete(disruption.id or 0, plan.id, [AdjustedSession(change.after, change.before)])

    assert _active(stores[1]) == plan
    assert _row(stores, row_id).status is AdjustmentStatus.UNDONE


def test_a_run_logged_before_carried_runs_says_no_day_that_it_comes_from(
    migrated_engine: Engine,
) -> None:
    stores, store, disruption, change = _carry(migrated_engine, sql=True)
    row_id = _write_carry(store, disruption, _active(stores[1]), change)
    with migrated_engine.begin() as connection:
        connection.execute(
            text(
                "UPDATE adjustment SET changes = json_remove(changes, '$[0].before.carried_from', "
                "'$[0].after.carried_from') WHERE id = :id"
            ),
            {"id": row_id},
        )

    (stored,) = _row(stores, row_id).changes

    assert isinstance(change.after, RunSession)
    assert stored == replace(change, after=replace(change.after, carried_from=None))


def _run_onto(engine: Engine, stores: Stores, run: RunSession, on: date) -> None:
    """Put a run on another day directly, as no move by hand can onto a ruled run's day."""
    plans = stores[1]
    if isinstance(plans, FakePlanStore):
        plan = plans.plans[0]
        sessions = tuple(replace(s, on=on) if s.id == run.id else s for s in plan.sessions)
        plans.plans[0] = replace(plan, sessions=sessions)
        return
    with engine.begin() as connection:
        connection.execute(
            text("UPDATE plan_session SET on_date = :on WHERE id = :id"),
            {"on": on.isoformat(), "id": run.id},
        )


@pytest.mark.parametrize("sql", [True, False], ids=["sql", "fake"])
def test_a_restore_that_puts_a_run_back_on_a_day_with_another_run_writes_nothing(
    migrated_engine: Engine, *, sql: bool
) -> None:
    stores, store, plan = _disrupted(migrated_engine, sql=sql)
    off = replace(WEEK_1, mode=DisruptionMode.OFF)
    writes = rule_changes(plan, off, ZONES, DistanceUnit.MILES, BEFORE_WEEK_1)
    saved = store.save(off, plan.id, writes, "-", propose=False, at=AT).disruption
    back = [AdjustedSession(c.after, c.before) for c in writes]
    # A run of week 2 now sits on the day of week 1's skipped threshold run.
    week_2 = next(s for s in plan.sessions if s.on >= day(2, 0))
    _run_onto(migrated_engine, stores, week_2, day(1, 2))
    before = _all_rows(migrated_engine, stores, store)

    # A delete, and an edit to reduced that puts the threshold run back as it was.
    with pytest.raises(PlanChangedError):
        store.delete(1, plan.id, back)
    threshold = [c for c in back if c.after and c.after.on == day(1, 2)]
    reduced = replace(saved, mode=DisruptionMode.REDUCED)
    with pytest.raises(PlanChangedError):
        store.save(reduced, plan.id, threshold, "-", logged=(), propose=False, at=AT)

    assert _all_rows(migrated_engine, stores, store) == before


@pytest.mark.parametrize("sql", [True, False], ids=["sql", "fake"])
def test_an_edit_of_the_mode_writes_from_now_logs_from_before_and_ends_the_old_rows(
    migrated_engine: Engine, *, sql: bool
) -> None:
    stores, store, plan = _disrupted(migrated_engine, sql=sql)
    saved = _ruled_week_1(stores, store, plan)
    off = replace(saved.disruption, mode=DisruptionMode.OFF)
    reduced = rule_changes(plan, WEEK_1, ZONES, DistanceUnit.MILES, BEFORE_WEEK_1)
    logged = rule_changes(plan, off, ZONES, DistanceUnit.MILES, BEFORE_WEEK_1)
    writes = [
        AdjustedSession(r.after, o.after)
        for r, o in zip(reduced, logged, strict=True)
        if r.after != o.after
    ]

    edited = store.save(off, plan.id, writes, "Off.", logged=logged, propose=True, at=AT)

    active = _active(stores[1])
    assert all(s.state is SessionState.SKIPPED for s in (*active.sessions[:5], *active.lifts))
    assert (len(writes), edited.disruption.revision) == (5, 2)
    assert _row(stores, saved.rule_row_id).status is AdjustmentStatus.UNDONE
    proposal = _row(stores, saved.proposal_row_id)
    assert (proposal.status, proposal.reason) == (AdjustmentStatus.FAILED, PROPOSAL_ENDED)
    (rule,) = store.rule_rows(1)
    assert (rule.id, rule.changes) == (edited.rule_row_id, logged)
    assert _row(stores, edited.proposal_row_id).status is AdjustmentStatus.RUNNING


@pytest.mark.parametrize("sql", [True, False], ids=["sql", "fake"])
def test_a_refused_edit_writes_nothing(migrated_engine: Engine, *, sql: bool) -> None:
    stores, store, plan = _disrupted(migrated_engine, sql=sql)
    saved = _ruled_week_1(stores, store, plan)
    off = replace(saved.disruption, mode=DisruptionMode.OFF)
    reduced = rule_changes(plan, WEEK_1, ZONES, DistanceUnit.MILES, BEFORE_WEEK_1)
    logged = rule_changes(plan, off, ZONES, DistanceUnit.MILES, BEFORE_WEEK_1)
    writes = [AdjustedSession(r.after, o.after) for r, o in zip(reduced, logged, strict=True)]
    # Tuesday's threshold run is linked since the rules: the revision, the rows and the
    # proposals all stay.
    _linked(migrated_engine, stores, plan, store)
    before = _all_rows(migrated_engine, stores, store)

    with pytest.raises(PlanChangedError):
        store.save(off, plan.id, writes, "Off.", logged=logged, propose=True, at=AT)

    assert _all_rows(migrated_engine, stores, store) == before


@pytest.mark.parametrize("sql", [True, False], ids=["sql", "fake"])
def test_a_stale_snapshot_never_plans_a_skipped_session_again_and_a_link_completes_it(
    migrated_engine: Engine, *, sql: bool
) -> None:
    (_, plans, _), store, plan = _disrupted(migrated_engine, sql=sql)
    off = replace(WEEK_1, mode=DisruptionMode.OFF)
    store.save(
        off,
        plan.id,
        rule_changes(plan, off, ZONES, DistanceUnit.MILES, BEFORE_WEEK_1),
        "-",
        propose=False,
        at=AT,
    )
    run = _ran(1, day(1, 2), 8000)
    SqlActivityStore(migrated_engine).upsert([run])

    plans.save_links(
        plan.id, [plan.sessions[0]], [replace(plan.lifts[0], state=SessionState.MISSED)]
    )
    linked = replace(plan.sessions[1], state=SessionState.COMPLETED, activity=run)
    plans.save_links(plan.id, [linked], [])

    active = _active(plans)
    assert [s.state for s in (*active.sessions[:2], active.lifts[0])] == [
        SessionState.SKIPPED,
        SessionState.COMPLETED,
        SessionState.SKIPPED,
    ]
    # When it loses its link, by hand or because the job no longer finds the activity, the
    # disruption still excuses it: skipped, never missed.
    links = LinkManager(
        plans,
        SqlActivityStore(migrated_engine),
        today=lambda: day(1, 4),
        now=lambda: AT,
        disruptions=store,
    )
    links.change(1, None)
    assert _active(plans).sessions[1].state is SessionState.SKIPPED
    plans.save_links(plan.id, [linked], [])
    LinkManager(
        plans, FakeActivityLookup(), today=lambda: day(1, 4), now=lambda: AT, disruptions=store
    ).link()
    assert _active(plans).sessions[1].state is SessionState.SKIPPED


@pytest.mark.parametrize("sql", [True, False], ids=["sql", "fake"])
def test_while_sick_the_link_skips_up_to_today_and_a_run_on_a_sick_day_completes_its_session(
    migrated_engine: Engine, *, sql: bool
) -> None:
    (_, plans, _), store, _ = _sick(migrated_engine, sql=sql)
    # The entry alone, as after downtime; the runner ran anyway on Tuesday.
    store.start_sick(SICK, None, (), "", today=TODAY, at=AT)
    SqlActivityStore(migrated_engine).upsert([_ran(1, day(1, 1), 8000)])
    links = LinkManager(
        plans,
        SqlActivityStore(migrated_engine),
        today=lambda: TODAY,
        now=lambda: AT,
        disruptions=HardInputs(store, lambda: TODAY, FakeNiggles()),
    )

    links.link()

    active = _active(plans)
    skipped, done, planned = SessionState.SKIPPED, SessionState.COMPLETED, SessionState.PLANNED
    assert [s.state for s in (active.lifts[0], *active.sessions[:2])] == [skipped, done, skipped]
    # AC2: read up to today, the open entry leaves every later session planned.
    assert {s.state for s in (*active.sessions[2:], *active.lifts[1:])} == {planned}
    # When the run loses its link, the sick day still excuses it: skipped, never missed.
    links.change(1, None)
    assert _active(plans).sessions[0].state is skipped


@pytest.mark.parametrize("by", ["hand", "job"])
@pytest.mark.parametrize("sql", [True, False], ids=["sql", "fake"])
def test_a_hard_run_planned_again_inside_an_open_niggle_comes_back_ruled(
    migrated_engine: Engine, *, sql: bool, by: str
) -> None:
    """Today's threshold run, done, loses its link by hand or because the job no longer finds
    the activity. In the same write, the open knee niggle at 7 makes it easy, as a build would.
    A rule change whose session changed meanwhile writes nothing."""
    fakes = FakePlanBuildStore()
    builds = SqlPlanBuildStore(migrated_engine) if sql else fakes
    plans = SqlPlanStore(migrated_engine) if sql else FakePlanStore(fakes)
    today, activities = day(1, 2), SqlActivityStore(migrated_engine)
    activities.upsert([_ran(1, today, 8000)])
    pending = plans.add_pending(_built(builds), design_plan(), STARTS_ON, BASELINE_M, AT)
    plan = plans.approve(pending.id, AT, design_plan())
    knee = Niggle(STARTS_ON, BodyPart.KNEE, Side.LEFT, 7, 1)
    zones = PaceZoneManager(
        FakeResultStore(HALF_RESULT), FakeActivityLookup(), lambda: today, lambda: AT
    )
    settings = SettingsManager(FakeSettingsStore())

    def links(found: SqlActivityStore | FakeActivityLookup) -> LinkManager:
        niggles = HardInputs(FakeDisruptions(), lambda: today, FakeNiggles(knee))
        return LinkManager(
            plans,
            found,
            today=lambda: today,
            now=lambda: AT,
            niggles=niggles,
            zones=zones,
            settings=settings,
        )

    links(activities).link()
    linked, threshold = _active(plans).sessions[1], plan.sessions[1]
    assert (threshold.run_type, linked.activity is not None) == (RunType.THRESHOLD, True)
    current = zones.current()
    assert current is not None
    ruled = niggled(threshold, (knee,), current, settings.units().distance)
    assert ruled.run_type is RunType.EASY
    stale = AdjustedSession(replace(threshold, distance_m=1.0), ruled)
    assert not plans.save_change(plan.id, 1, [threshold], [], removed_at=AT, ruled=[stale])
    assert _active(plans).sessions[1] == linked

    if by == "hand":
        links(activities).change(1, None)
    else:
        links(FakeActivityLookup()).link()

    assert _active(plans).sessions[1] == ruled


def test_an_edit_of_a_started_disruption_never_writes_its_past_days(
    migrated_engine: Engine,
) -> None:
    (builds, plans, _), store, plan = _disrupted(migrated_engine, sql=True)
    settings = FakeSettingsStore()
    settings.template, settings.units = TEMPLATE, Units(DistanceUnit.MILES, WeightUnit.POUNDS)
    today = [BEFORE_WEEK_1]
    manager = DisruptionManager(
        store,
        plans,
        builds=builds,
        zones=PaceZoneManager(
            FakeResultStore(HALF_RESULT), FakeActivityLookup(), lambda: BEFORE_WEEK_1, lambda: AT
        ),
        settings=SettingsManager(settings),
        today=lambda: today[0],
        now=lambda: AT,
    )
    saved = manager.add(WEEK_1)
    # On Thursday: Tuesday's reduced run is linked, Wednesday's was missed.
    today[0] = day(1, 3)
    run = _ran(1, day(1, 1), 7000)
    SqlActivityStore(migrated_engine).upsert([run])
    tuesday, wednesday = _active(plans).sessions[:2]
    ran = replace(tuesday, state=SessionState.COMPLETED, activity=run)
    plans.save_links(plan.id, [ran, replace(wednesday, state=SessionState.MISSED)], [])
    past = "SELECT * FROM plan_session WHERE on_date < '2026-12-10' ORDER BY id"
    with migrated_engine.connect() as connection:
        before = connection.execute(text(past)).all()

    manager.edit(1, replace(saved.disruption, ends_on=day(1, 3)))
    manager.edit(1, replace(saved.disruption, ends_on=day(1, 3), mode=DisruptionMode.OFF))

    with migrated_engine.connect() as connection:
        assert connection.execute(text(past)).all() == before
    assert [s.state for s in _active(plans).sessions[:3]] == [
        SessionState.COMPLETED,
        SessionState.MISSED,
        SessionState.SKIPPED,
    ]


SICK = Disruption(day(1, 0), None, DisruptionMode.SICK)
"""Sick since Monday of week 1: Monday's lift, and Tuesday's and Wednesday's runs by today."""


def _sick(engine: Engine, *, sql: bool) -> tuple[Stores, SqlSickStore | FakeSickStore, Plan]:
    """The active design plan, and its sick store."""
    stores = _stores(engine, sql=sql)
    builds, plans, adjustments = stores
    pending = plans.add_pending(_built(builds), design_plan(), STARTS_ON, BASELINE_M, AT)
    plan = plans.approve(pending.id, AT, design_plan())
    if isinstance(plans, FakePlanStore) and isinstance(adjustments, FakeAdjustmentStore):
        return stores, FakeSickStore(plans, adjustments), plan
    return stores, SqlSickStore(engine), plan


def _waits(stores: Stores, plan: Plan, session: RunSession, key: str) -> int:
    """A waiting proposal that holds the session."""
    row = stores[2].start(replace(MISSED, key=key), plan.id, AT)
    assert row is not None
    stores[2].wait(row, [AdjustedSession(session, session)], (), (), "")
    return row


def _status(stores: Stores, adjustment_id: int) -> AdjustmentStatus:
    row = stores[2].get(adjustment_id)
    assert row is not None
    return row.status


@pytest.mark.parametrize("sql", [True, False], ids=["sql", "fake"])
def test_a_sick_entry_skips_its_days_and_ends_with_its_ramp_in_one_write_each(
    migrated_engine: Engine, *, sql: bool
) -> None:
    stores, store, plan = _sick(migrated_engine, sql=sql)
    _, plans, adjustments = stores
    sick_day = _waits(stores, plan, plan.sessions[0], "missed:a")
    ramp_day = _waits(stores, plan, plan.sessions[5], "missed:b")
    skips = sick_changes(plan, SICK, TODAY)

    started = store.start_sick(SICK, plan.id, skips, "Sick.", today=TODAY, at=AT)

    entry = replace(SICK, id=1)
    assert (started.disruption, store.open_sick()) == (entry, entry)
    skipped = {
        s.id
        for s in (*_active(plans).sessions, *_active(plans).lifts)
        if s.state is SessionState.SKIPPED
    }
    assert skipped == {1, 2, 11}
    (row,) = [r for r in adjustments.list() if r.id == started.rule_row_id]
    assert (row.reason, row.disruption_id, row.changes, undoable(row)) == ("Sick.", 1, skips, False)
    # A waiting proposal with a sick day ends; one of next week waits on.
    assert (_status(stores, sick_day), _status(stores, ramp_day)) == (
        AdjustmentStatus.FAILED,
        AdjustmentStatus.WAITING,
    )
    # AC5: a second open entry is refused, and writes nothing.
    before = _all_rows(migrated_engine, stores, store)
    with pytest.raises(InvalidDisruptionError, match="Dec 7 on"):
        store.start_sick(replace(SICK, starts_on=TODAY), None, (), "", today=TODAY, at=AT)
    assert _all_rows(migrated_engine, stores, store) == before

    # Thursday comes: its run is skipped, and a link snapshot read before keeps it skipped.
    plan = _active(plans)
    thursday = sick_changes(plan, entry, day(1, 3))
    assert store.skip_sick(1, plan.id, thursday, "Sick.", today=day(1, 3), at=AT) is not None
    plans.save_links(plan.id, [plan.sessions[2]], [])
    assert _active(plans).sessions[2].state is SessionState.SKIPPED

    # Well again on Thursday: the ramp eases the next 7 days, and the waiting proposal ends.
    plan = _active(plans)
    ramp = ramp_changes(plan, replace(entry, ends_on=day(1, 3)), (), DistanceUnit.MILES, day(1, 3))
    ended = store.end_sick(1, plan.id, ramp.changes, "Well.", today=day(1, 3), at=AT)

    assert ended.disruption == replace(entry, ends_on=day(1, 3), revision=2)
    assert (store.open_sick(), _status(stores, ramp_day)) == (None, AdjustmentStatus.FAILED)
    after = {c.after.id: c.after for c in ramp.changes if c.after}
    assert [s for s in _active(plans).sessions if s.id in after] == list(after.values())
    # An ended entry is never skipped or ended again: nothing is written.
    before = _all_rows(migrated_engine, stores, store)
    with pytest.raises(PlanChangedError):
        store.skip_sick(1, plan.id, (), "", today=day(1, 4), at=AT)
    with pytest.raises(PlanChangedError):
        store.end_sick(1, None, (), "", today=day(1, 4), at=AT)
    assert _all_rows(migrated_engine, stores, store) == before


def _sick_meanwhile(_: Engine, __: Stores, ___: Plan, store: object) -> None:
    assert isinstance(store, SqlSickStore | FakeSickStore)
    store.start_sick(replace(SICK, starts_on=TODAY), None, (), "", today=TODAY, at=AT)


@pytest.mark.parametrize("sql", [True, False], ids=["sql", "fake"])
@pytest.mark.parametrize("meanwhile", [_linked, _another_plan, _sick_meanwhile])
def test_a_refused_sick_entry_writes_nothing(
    migrated_engine: Engine,
    *,
    sql: bool,
    meanwhile: Callable[[Engine, Stores, Plan, object], None],
) -> None:
    stores, store, plan = _sick(migrated_engine, sql=sql)
    skips = sick_changes(plan, SICK, TODAY)
    meanwhile(migrated_engine, stores, plan, store)
    before = _all_rows(migrated_engine, stores, store)

    with pytest.raises((PlanChangedError, InvalidDisruptionError)):
        store.start_sick(SICK, plan.id, skips, "Sick.", today=TODAY, at=AT)

    assert _all_rows(migrated_engine, stores, store) == before


def _niggles(engine: Engine, *, sql: bool) -> tuple[Stores, SqlNiggleStore | FakeNiggleStore]:
    stores = _stores(engine, sql=sql)
    _, plans, adjustments = stores
    if isinstance(plans, FakePlanStore) and isinstance(adjustments, FakeAdjustmentStore):
        return stores, FakeNiggleStore(plans, adjustments)
    return stores, SqlNiggleStore(engine)


@pytest.mark.parametrize("sql", [True, False], ids=["sql", "fake"])
def test_one_niggle_is_open_for_each_body_part_and_side_and_a_resolved_one_stays(
    migrated_engine: Engine, *, sql: bool
) -> None:
    stores, store = _niggles(migrated_engine, sql=sql)
    achilles = Niggle(day(1, 0), BodyPart.ACHILLES, Side.LEFT, 3)

    saved = store.save(achilles, at=AT).niggle
    right = store.save(replace(achilles, side=Side.RIGHT, starts_on=day(1, 1)), at=AT).niggle

    assert saved == replace(achilles, id=1)
    assert store.open() == store.niggles() == (right, saved)
    # A second open left Achilles is refused, and writes nothing.
    before = _all_rows(migrated_engine, stores, store)
    with pytest.raises(InvalidNiggleError, match="left Achilles niggle is open since Dec 7"):
        store.save(replace(achilles, severity=5), at=AT)
    assert _all_rows(migrated_engine, stores, store) == before

    assert store.save(replace(saved, severity=7), at=AT).niggle == replace(saved, severity=7)
    resolved = store.resolve(1, day(1, 2), AT)
    assert resolved == replace(saved, severity=7, resolved_on=day(1, 2))
    assert (store.open(), store.get(1)) == ((right,), resolved)
    # A resolved niggle can no longer change; a new one of its body part and side can start.
    before = _all_rows(migrated_engine, stores, store)
    with pytest.raises(InvalidNiggleError, match="resolved"):
        store.save(replace(resolved, severity=2), at=AT)
    with pytest.raises(InvalidNiggleError, match="resolved"):
        store.resolve(1, day(1, 3), AT)
    with pytest.raises(NiggleNotFoundError):
        store.resolve(9, day(1, 3), AT)
    assert _all_rows(migrated_engine, stores, store) == before
    assert store.save(achilles, at=AT).niggle.id == 3


ACHILLES = Niggle(day(1, 0), BodyPart.ACHILLES, Side.LEFT, 7)
"""A left Achilles niggle at 7 since Monday of week 1: from today, Wednesday, no hard session,
every run at most 45 min and Friday's lift without its reverse lunge and calf raise."""


def _niggled(engine: Engine, *, sql: bool) -> tuple[Stores, SqlNiggleStore | FakeNiggleStore, Plan]:
    stores, store = _niggles(engine, sql=sql)
    builds, plans, _ = stores
    pending = plans.add_pending(_built(builds), design_plan(), STARTS_ON, BASELINE_M, AT)
    return stores, store, plans.approve(pending.id, AT, design_plan())


@pytest.mark.parametrize("sql", [True, False], ids=["sql", "fake"])
def test_a_saved_niggle_writes_its_rule_changes_in_place_and_logs_them(
    migrated_engine: Engine, *, sql: bool
) -> None:
    stores, store, plan = _niggled(migrated_engine, sql=sql)
    _, plans, adjustments = stores
    held = _waits(stores, plan, plan.sessions[1], "missed:a")
    other = _waits(stores, plan, plan.sessions[0], "missed:b")
    changes = niggle_changes(plan, [ACHILLES], ZONES, DistanceUnit.MILES, TODAY)

    saved = store.save(ACHILLES, plan.id, changes, "By rule.", at=AT)

    assert saved.niggle == replace(ACHILLES, id=1)
    after = {c.after.id: c.after for c in changes if c.after}
    now = _active(plans)
    assert {s.id: s for s in (*now.sessions, *now.lifts) if s.id in after} == after
    friday = next(s for s in now.lifts if s.on == day(1, 4))
    assert [e.exercise for e in friday.exercises] == [
        ExerciseKey.SIDE_PLANK,
        ExerciseKey.DUMBBELL_ROW,
    ]
    (row,) = [r for r in adjustments.list() if r.id == saved.rule_row_id]
    assert (row.trigger, row.trigger_on, row.niggle_id, row.disruption_id) == (
        TriggerKind.NIGGLE,
        TODAY,
        1,
        None,
    )
    assert (row.reason, row.changes, undoable(row)) == ("By rule.", changes, False)
    # The waiting proposal that holds a changed session ends; the other waits on.
    assert (_status(stores, held), _status(stores, other)) == (
        AdjustmentStatus.FAILED,
        AdjustmentStatus.WAITING,
    )
    held_row = adjustments.get(held)
    assert held_row is not None
    assert held_row.reason == "A niggle changed these sessions. Nothing changed."
    # With no plan, only the row is stored.
    knee = replace(ACHILLES, body_part=BodyPart.KNEE)
    assert store.save(knee, at=AT).rule_row_id is None


@pytest.mark.parametrize("sql", [True, False], ids=["sql", "fake"])
@pytest.mark.parametrize("meanwhile", [_linked, _marked, _another_plan])
def test_a_refused_niggle_save_writes_nothing(
    migrated_engine: Engine,
    *,
    sql: bool,
    meanwhile: Callable[[Engine, Stores, Plan, object], None],
) -> None:
    stores, store, plan = _niggled(migrated_engine, sql=sql)
    changes = niggle_changes(plan, [ACHILLES], ZONES, DistanceUnit.MILES, TODAY)
    meanwhile(migrated_engine, stores, plan, store)
    before = _all_rows(migrated_engine, stores, store)

    with pytest.raises(PlanChangedError):
        store.save(ACHILLES, plan.id, changes, "By rule.", at=AT)

    assert _all_rows(migrated_engine, stores, store) == before
