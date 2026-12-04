from dataclasses import replace
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING

import pytest
from sqlalchemy import Engine, select
from sqlalchemy.orm import Session

from run_app.adapters.db import SqlPlanBuildStore, SqlPlanStore
from run_app.adapters.tables import PlanExerciseRow, PlanSessionRow, PlanWeekRow
from run_app.errors import BuildInProgressError, SessionNotFoundError
from run_app.models import (
    BuildState,
    BuildTry,
    EquipmentProfile,
    Guardrail,
    GuardrailFailure,
    HandMark,
    PlanKind,
    PlanState,
    Proposal,
    SessionState,
)
from run_app.plan import week_of
from tests.fakes import FakePlanBuildStore
from tests.plans import (
    HALF,
    MILE_M,
    RACE_A,
    RACE_B,
    STARTS_ON,
    design_plan,
    maintenance_plan,
)

if TYPE_CHECKING:
    from run_app.managers.plans import PlanBuildStore

AT = datetime(2026, 12, 4, 18, tzinfo=UTC)
BASELINE_M = 24 * MILE_M


def _without_ids(proposal: Proposal) -> Proposal:
    return Proposal(
        tuple(replace(week, id=None) for week in proposal.weeks),
        tuple(replace(run, id=None) for run in proposal.sessions),
        tuple(replace(lift, id=None) for lift in proposal.lifts),
    )


def _shuffled(proposal: Proposal) -> Proposal:
    return Proposal(proposal.weeks[::-1], proposal.sessions[::-1], proposal.lifts[::-1])


def _built(builds: SqlPlanBuildStore) -> int:
    build = builds.start(HALF, AT)
    builds.finish(build.id, BuildState.READY, AT)
    return build.id


def test_a_pending_plan_round_trips(migrated_engine: Engine) -> None:
    builds, plans = SqlPlanBuildStore(migrated_engine), SqlPlanStore(migrated_engine)
    build = builds.start(HALF, AT)

    plan = plans.add_pending(build.id, _shuffled(design_plan()), STARTS_ON, BASELINE_M, AT)

    assert plan == plans.get(plan.id) == plans.pending()
    assert (plan.kind, plan.state, plan.event) == (PlanKind.EVENT, PlanState.PENDING, HALF)
    assert (plan.starts_on, plan.baseline_weekly_m) == (STARTS_ON, BASELINE_M)
    assert (plan.created_at, plan.approved_at) == (AT, None)
    assert _without_ids(Proposal(plan.weeks, plan.sessions, plan.lifts)) == design_plan()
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
    second = plans.add_pending(_built(builds), design_plan(), STARTS_ON, BASELINE_M, AT)

    assert plans.pending() == second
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
        exercises=friday.exercises[:0:-1],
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


def test_a_build_keeps_its_event_tries_and_failures(migrated_engine: Engine) -> None:
    builds, plans = SqlPlanBuildStore(migrated_engine), SqlPlanStore(migrated_engine)
    base = plans.add_pending(_built(builds), design_plan(), STARTS_ON, BASELINE_M, AT)
    # The tune-up races come back in date order.
    build = builds.start(replace(HALF, tune_ups=(RACE_B, RACE_A)), AT, base_plan_id=base.id)
    half = replace(HALF, tune_ups=(RACE_A, RACE_B))
    assert builds.latest() == build
    assert (build.event, build.state, build.tries, build.started_at) == (
        half,
        BuildState.RUNNING,
        (),
        AT,
    )
    assert build.base_plan_id == base.id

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


def test_a_maintenance_build_makes_a_maintenance_plan(migrated_engine: Engine) -> None:
    builds, plans = SqlPlanBuildStore(migrated_engine), SqlPlanStore(migrated_engine)
    build = builds.start_maintenance(BASELINE_M, None, AT)
    assert builds.get(build.id) == build
    assert (build.kind, build.event, build.weekly_target_m, build.base_plan_id) == (
        PlanKind.MAINTENANCE,
        None,
        BASELINE_M,
        None,
    )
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
