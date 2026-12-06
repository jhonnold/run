import logging
import threading
from collections.abc import Callable, Collection, Sequence
from dataclasses import replace
from datetime import date, datetime, timedelta
from typing import Protocol

from run_app.adjustments import added_failures
from run_app.baseline import effective_values
from run_app.errors import (
    BuildInProgressError,
    ClaudeNotLoggedInError,
    ClaudeUnavailableError,
    InvalidProposalError,
    InvalidTargetError,
    MissingPlanInputError,
    PlanChangedError,
)
from run_app.managers.plans import (
    NO_DISRUPTIONS,
    NOT_LOGGED_IN,
    BaselineSource,
    DisruptionSource,
    PaceZoneSource,
    Proposer,
    SettingsSource,
    guardrail_context,
    ruled,
    runner_request,
)
from run_app.models import (
    Activity,
    Adjustment,
    AdjustmentKind,
    AdjustmentStatus,
    BuildState,
    Disruption,
    Guardrail,
    GuardrailFailure,
    Niggle,
    PaceZones,
    Plan,
    PlanBuild,
    PlanKind,
    Proposal,
    TriggerFacts,
    TriggerKind,
)
from run_app.plan import MAINTENANCE_WEEKS, MAX_TRIES, merged, split_at, week_of
from run_app.weekly_review import (
    RolledPlan,
    WeekScore,
    WindowProposal,
    WindowRequest,
    entering_weeks,
    next_review,
    review_key,
    reviewed_monday,
    roll_failures,
    rolled,
    week_score,
)

FIRST_WEEK = "The plan already starts with this week."
RAN_OUT = (
    "The maintenance plan ended while the app was off. Code builds a new one from next Monday."
)
ROLLED = "Code copied the last week forward at the weekly aim, and dropped the weeks that passed."
ROLLED_BY_CLAUDE = "Claude gave the new weeks: code's copy of the last week failed the guardrails."
NO_VALID_WEEK = f"No valid week after {MAX_TRIES} tries. The plan did not change."
NOTHING_ENTERS = "The detail window already holds every week to the event."
NO_BASELINE = "Enter your baseline first."
NO_VALID_WINDOW = f"No valid detail window after {MAX_TRIES} tries. The plan did not change."
PLAN_CHANGED = "The plan changed during the weekly review. Nothing changed."
UNEXPECTED = "Something went wrong during the weekly review. Nothing changed."

logger = logging.getLogger(__name__)


_Read = tuple[tuple[Disruption, ...], tuple[Niggle, ...]]
"""The disruptions and the open niggles, as a review read them."""


class WindowProposer(Protocol):
    def propose_window(self, request: WindowRequest) -> WindowProposal:
        """Ask Claude for the sessions of the weeks that enter the detail window.

        Raise `InvalidProposalError` when the answer does not fit the schema,
        `ClaudeNotLoggedInError` when the CLI has no login, and `ClaudeUnavailableError` when
        Claude cannot answer.
        """
        ...


class ReviewStore(Protocol):
    def taken(self, keys: Collection[str]) -> frozenset[str]: ...

    def list(self) -> tuple[Adjustment, ...]:
        """The newest adjustments first."""
        ...

    def open(  # noqa: PLR0913 - the row's trigger, key, plan and time, and its facts by keyword
        self,
        kind: TriggerKind,
        key: str,
        plan_id: int,
        at: datetime,
        *,
        on: date | None = None,
        facts: TriggerFacts | None = None,
    ) -> int | None:
        """Store a running review before any call to Claude. None when the key has a row."""
        ...

    def finish(
        self,
        adjustment_id: int,
        status: AdjustmentStatus,
        reason: str,
        kind: AdjustmentKind | None = None,
    ) -> None: ...

    def add_try(self, adjustment_id: int, failures: Sequence[GuardrailFailure]) -> None:
        """Count one more call to Claude, and keep the failures of its answer."""
        ...

    def extend(  # noqa: PLR0913 - the row, the plan, its window before and after, and the result
        self,
        adjustment_id: int,
        plan_id: int,
        detail_through_before: int | None,
        detail_through: int,
        *,
        added: Proposal,
        reason: str,
        first_week: int | None = None,
    ) -> None:
        """Add the sessions to the active event plan in place, move its window, and log the
        review as applied. Raise `PlanChangedError`, and write nothing, when the plan changed."""
        ...

    def roll(  # noqa: PLR0913 - the row, the plan, the weeks it drops, and the new plan's values
        self,
        adjustment_id: int,
        plan_id: int,
        by: int,
        *,
        added: Proposal,
        baseline_m: float,
        reason: str,
        at: datetime,
    ) -> Plan:
        """Replace the active maintenance plan with its weeks after week `by` and the added
        weeks, and log the review as applied. Raise `PlanChangedError`, and write nothing, when
        the plan changed."""
        ...


class MaintenanceRestart(Protocol):
    def start_maintenance(self, weekly_target_m: float) -> PlanBuild: ...

    def run(self, build_id: int) -> None: ...

    def approve(self, plan_id: int) -> Plan: ...


class PlanSource(Protocol):
    def active(self) -> Plan | None: ...

    def pending(self) -> Plan | None: ...


class BuildSource(Protocol):
    def latest(self) -> PlanBuild | None: ...


class ActivityList(Protocol):
    def list(self, since: date | None = None) -> list[Activity]:
        """The activities that started on or after `since`."""
        ...


class WeeklyReviewManager:
    """Review the active plan once a week, after Sunday 20:00: score the week, then extend an
    event plan's detail window or roll a maintenance plan forward.

    The review's row is stored with the week's key before any call to Claude, so a week is
    reviewed one time, also after a restart. After downtime, only the latest week is reviewed.
    """

    def __init__(  # noqa: PLR0913 - a review reads from each of them
        self,
        window: WindowProposer,
        proposer: Proposer,
        store: ReviewStore,
        plans: PlanSource,
        *,
        builds: BuildSource,
        activities: ActivityList,
        baseline: BaselineSource,
        zones: PaceZoneSource,
        settings: SettingsSource,
        restart: MaintenanceRestart,
        local_now: Callable[[], datetime],
        now: Callable[[], datetime],
        disruptions: DisruptionSource = NO_DISRUPTIONS,
    ) -> None:
        self._window = window
        self._proposer = proposer
        self._restart = restart
        self._store = store
        self._plans = plans
        self._builds = builds
        self._activities = activities
        self._baseline = baseline
        self._zones = zones
        self._settings = settings
        self._local_now = local_now
        self._now = now
        self._disruptions = disruptions
        self._lock = threading.Lock()

    def next_review_at(self) -> datetime | None:
        """The next Sunday 20:00, local time. None with no active plan or with a recovery block,
        which no review changes."""
        plan = self._plans.active()
        if plan is None or plan.kind is PlanKind.RECOVERY:
            return None
        return next_review(self._local_now())

    def waiting_for_plan(self) -> bool:
        """The review of the latest week is due, but waits until the runner approves or rejects
        the plan that waits, or until the build that runs ends."""
        monday = reviewed_monday(self._local_now())
        plan = self._plans.active()
        if not _reviewable(plan, monday) or self._store.taken([review_key(monday)]):
            return False
        build = self._builds.latest()
        running = build is not None and build.state is BuildState.RUNNING
        return self._plans.pending() is not None or running

    def review(self) -> None:
        """Review the week of the latest Sunday 20:00, unless it has a row.

        Nothing is stored, and the week stays due, while there is no active plan that has
        started, while the active plan is a recovery block, while a plan waits for approval or a
        build runs, and while there are no pace zones.
        """
        with self._lock:
            monday = reviewed_monday(self._local_now())
            key = review_key(monday)
            if self._store.taken([key]):
                return
            plan, zones = self._plans.active(), self._zones.current()
            build = self._builds.latest()
            if not _reviewable(plan, monday) or plan is None or zones is None:
                return
            if self._plans.pending() is not None:
                return
            if build is not None and build.state is BuildState.RUNNING:
                return
            score = week_score(plan, monday, self._activities.list(since=monday))
            facts = TriggerFacts(
                score.planned_m, score.done_m, None, None, score.sessions, score.completed
            )
            sunday = monday + timedelta(days=6)
            review_id = self._store.open(
                TriggerKind.WEEKLY_REVIEW, key, plan.id, self._now(), on=sunday, facts=facts
            )
            if review_id is None:
                # Another review of this week stored its row first.
                return
            try:
                self._review(review_id, plan, zones, score)
            except Exception:
                logger.exception("The weekly review %s stopped on an unexpected error", review_id)
                self._store.finish(review_id, AdjustmentStatus.FAILED, UNEXPECTED)

    def _review(self, review_id: int, plan: Plan, zones: PaceZones, score: WeekScore) -> None:
        if plan.event is None:
            self._roll(review_id, plan, zones, score.week - 1)
            return
        self._extend(review_id, plan, zones, score)

    def _roll(self, review_id: int, plan: Plan, zones: PaceZones, by: int) -> None:
        """Code adds a week for each week that passed, as a copy of the last week at its aim. When
        the copy fails the guardrails, Claude gives the new weeks, 3 tries at most."""
        if by == 0:
            self._store.finish(review_id, AdjustmentStatus.SKIPPED, FIRST_WEEK)
            return
        template = self._settings.weekly_template()
        # The copy of a session that the runner moved by hand goes back to the template's days.
        moved = {
            change.after.id
            for row in self._store.list()
            if row.plan_id == plan.id and row.trigger is TriggerKind.HAND_MOVE
            for change in row.changes
            if change.after is not None and change.after.id is not None
        }
        disruptions, niggles = self._disruptions.disruptions(), self._disruptions.niggles()
        unit = self._settings.units().distance
        roll = (
            rolled(plan, by, template, zones, moved, disruptions=disruptions)
            if by < MAINTENANCE_WEEKS
            else None
        )
        if roll is None:
            self._ran_out(review_id, plan)
            return
        # Code applies the rules of each disruption, then each open niggle, to the weeks it adds.
        roll = replace(roll, added=ruled(roll.added, disruptions, niggles, zones, unit))
        target = plan.weekly_target_m
        context = guardrail_context(
            self._settings,
            None,
            roll.starts_on,
            roll.baseline_m,
            zones,
            weekly_target_m=target,
            disruptions=disruptions,
            niggles=niggles,
        )
        if not roll_failures(roll, context):
            self._apply_roll(review_id, plan, by, roll, ROLLED, disruptions=(disruptions, niggles))
            return
        values = effective_values(self._baseline.baseline())
        if values is None:
            self._store.finish(review_id, AdjustmentStatus.FAILED, NO_BASELINE)
            return
        values = replace(values, weekly_distance_m=roll.baseline_m)
        runner = runner_request(
            self._settings, None, roll.starts_on, MAINTENANCE_WEEKS, zones, values
        )
        first = MAINTENANCE_WEEKS + 1 - by
        request = replace(runner, weekly_target_m=target, first_week=first, kept=roll.kept)
        for _ in range(MAX_TRIES):
            try:
                answer = self._proposer.propose(request)
            except InvalidProposalError as error:
                failures = (GuardrailFailure(Guardrail.PROPOSAL_SHAPE, str(error)),)
            except (ClaudeNotLoggedInError, ClaudeUnavailableError) as error:
                self._store.add_try(review_id, ())
                message = NOT_LOGGED_IN if isinstance(error, ClaudeNotLoggedInError) else str(error)
                self._store.finish(review_id, AdjustmentStatus.FAILED, message)
                return
            else:
                added = replace(roll, added=ruled(answer, disruptions, niggles, zones, unit))
                failures = roll_failures(added, context)
                if not failures:
                    self._store.add_try(review_id, ())
                    self._apply_roll(
                        review_id,
                        plan,
                        by,
                        added,
                        ROLLED_BY_CLAUDE,
                        disruptions=(disruptions, niggles),
                    )
                    return
                request = replace(request, previous=answer)
            self._store.add_try(review_id, failures)
            request = replace(request, failures=failures)
        self._store.finish(review_id, AdjustmentStatus.FAILED, NO_VALID_WEEK)

    def _apply_roll(  # noqa: PLR0913 - the review, its plan and roll, and the ranges it read
        self,
        review_id: int,
        plan: Plan,
        by: int,
        roll: RolledPlan,
        reason: str,
        *,
        disruptions: _Read,
    ) -> None:
        if self._changed(disruptions):
            self._store.finish(review_id, AdjustmentStatus.FAILED, PLAN_CHANGED)
            return
        try:
            self._store.roll(
                review_id,
                plan.id,
                by,
                added=roll.added,
                baseline_m=roll.baseline_m,
                reason=reason,
                at=self._now(),
            )
        except PlanChangedError:
            self._store.finish(review_id, AdjustmentStatus.FAILED, PLAN_CHANGED)

    def _ran_out(self, review_id: int, plan: Plan) -> None:
        """Build a new maintenance plan at the plan's target, and approve it, with no runner. A
        build that cannot start, for example with too few run days, fails the review, so the
        runner sees why no plan follows. A build that fails shows on the Plan page, where the
        runner can try again."""
        try:
            build = self._restart.start_maintenance(plan.weekly_target_m or 0)
        except (MissingPlanInputError, InvalidTargetError, BuildInProgressError) as error:
            self._store.finish(review_id, AdjustmentStatus.FAILED, str(error))
            return
        self._store.finish(review_id, AdjustmentStatus.SKIPPED, RAN_OUT)
        try:
            self._restart.run(build.id)
            built = self._builds.latest()
            ready = built is not None and built.id == build.id and built.state is BuildState.READY
            if ready and built is not None and built.plan_id is not None:
                self._restart.approve(built.plan_id)
        except Exception:
            logger.exception("No maintenance plan follows the plan %s", plan.id)

    def _extend(self, review_id: int, plan: Plan, zones: PaceZones, score: WeekScore) -> None:
        """Claude gives the sessions of the weeks that enter the detail window, 3 tries at most.
        Only the guardrail failures that they add count. A result that passes applies in place,
        with no approval."""
        weeks = tuple(entering_weeks(plan, score.week))
        values = effective_values(self._baseline.baseline())
        if not weeks:
            self._store.finish(review_id, AdjustmentStatus.SKIPPED, NOTHING_ENTERS)
            return
        if values is None:
            self._store.finish(review_id, AdjustmentStatus.FAILED, NO_BASELINE)
            return
        # The baseline weekly volume of the plan's build, as the guardrails read it.
        values = replace(values, weekly_distance_m=plan.baseline_weekly_m)
        count = len(plan.weeks)
        runner = runner_request(self._settings, plan.event, plan.starts_on, count, zones, values)
        request = WindowRequest(runner, plan, weeks, score)
        # From the week before the first entering week, so that a failure across it counts.
        disruptions, niggles = self._disruptions.disruptions(), self._disruptions.niggles()
        unit = self._settings.units().distance
        context = guardrail_context(
            self._settings,
            plan.event,
            plan.starts_on,
            plan.baseline_weekly_m,
            zones,
            first_week=weeks[0] - 1,
            detail_through=weeks[-1],
            disruptions=disruptions,
            niggles=niggles,
        )
        before = Proposal(plan.weeks, plan.sessions, plan.lifts)
        kept, rest = split_at(plan, weeks[0])
        for _ in range(MAX_TRIES):
            try:
                answer = self._window.propose_window(request)
            except InvalidProposalError as error:
                failures = (GuardrailFailure(Guardrail.PROPOSAL_SHAPE, str(error)),)
            except (ClaudeNotLoggedInError, ClaudeUnavailableError) as error:
                # No retry: the week's review is over, and the next review catches up.
                self._store.add_try(review_id, ())
                message = NOT_LOGGED_IN if isinstance(error, ClaudeNotLoggedInError) else str(error)
                self._store.finish(review_id, AdjustmentStatus.FAILED, message)
                return
            else:
                # Code applies the rules of each disruption, then each open niggle, to the
                # entering weeks.
                added = Proposal((), answer.sessions, answer.lifts)
                done = ruled(added, disruptions, niggles, zones, unit)
                sessions = tuple(sorted((*rest.sessions, *done.sessions), key=lambda s: s.on))
                lifts = (*rest.lifts, *done.lifts)
                after = merged(kept, Proposal(rest.weeks, sessions, lifts))
                failures = added_failures(before, after, context)
                if not failures:
                    self._store.add_try(review_id, ())
                    ruled_answer = replace(answer, sessions=done.sessions, lifts=done.lifts)
                    self._apply(review_id, plan, weeks, ruled_answer, (disruptions, niggles))
                    return
                request = replace(request, previous=answer)
            self._store.add_try(review_id, failures)
            request = replace(request, failures=failures)
        self._store.finish(review_id, AdjustmentStatus.FAILED, NO_VALID_WINDOW)

    def _apply(
        self,
        review_id: int,
        plan: Plan,
        weeks: tuple[int, ...],
        answer: WindowProposal,
        disruptions: _Read,
    ) -> None:
        if self._changed(disruptions):
            self._store.finish(review_id, AdjustmentStatus.FAILED, PLAN_CHANGED)
            return
        added = Proposal((), answer.sessions, answer.lifts)
        try:
            self._store.extend(
                review_id,
                plan.id,
                plan.detail_through,
                weeks[-1],
                added=added,
                reason=answer.reason,
                first_week=weeks[0],
            )
        except PlanChangedError:
            self._store.finish(review_id, AdjustmentStatus.FAILED, PLAN_CHANGED)

    def _changed(self, read: _Read) -> bool:
        """Whether a disruption or a niggle was saved, edited or deleted since the review read
        them, as while Claude answered. Its rules would then be missing from the weeks the review
        adds. The short window between this read and the store's write is accepted."""
        return (self._disruptions.disruptions(), self._disruptions.niggles()) != read


def _reviewable(plan: Plan | None, monday: date) -> bool:
    """A plan that has started by the reviewed week, and is not a recovery block."""
    return (
        plan is not None
        and plan.kind is not PlanKind.RECOVERY
        and week_of(plan.starts_on, monday) >= 1
    )
