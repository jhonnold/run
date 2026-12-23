import logging
import threading
from collections.abc import Callable, Collection, Sequence
from dataclasses import dataclass, replace
from datetime import date, datetime, timedelta
from typing import Protocol

from run_app.adjustments import added_failures, carry_row
from run_app.baseline import effective_values
from run_app.carry import easy_runs_before
from run_app.disruptions import week_rules
from run_app.errors import (
    BuildInProgressError,
    ClaudeNotLoggedInError,
    ClaudeUnavailableError,
    InvalidProposalError,
    InvalidTargetError,
    MissingPlanInputError,
    NextWeekNotFoundError,
    NextWeekNotWaitingError,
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
    stored_context,
)
from run_app.models import (
    Activity,
    Adjustment,
    AdjustmentKind,
    AdjustmentStatus,
    BuildState,
    Disruption,
    FitnessTrend,
    Guardrail,
    GuardrailFailure,
    NextWeek,
    NextWeekChange,
    NextWeekPreview,
    NextWeekStatus,
    Niggle,
    PaceZones,
    Plan,
    PlanBuild,
    PlanKind,
    PredictionChange,
    Proposal,
    TriggerFacts,
    TriggerKind,
    WeekRules,
)
from run_app.pace_zones import pace_zones, predict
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
    sunday_done,
    week_score,
    week_started,
)

_SUNDAY = 6
RACE_DISTANCES = (5000.0, 10_000.0, 21_097.5, 42_195.0)
"""The race distances whose predicted ranges a next week proposal shows."""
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
TREND_ONLY = "Your fitness trend moves the pace zones and predicted ranges."
KEPT = "You kept the current plan."
EXPIRED = "The week started before an approval. The plan stayed as it was."
OTHER_PLAN = "Another plan became active before an approval. Nothing changed."
CHANGED_SINCE = "The plan changed since the weekly review. Nothing changed."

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
        at: datetime | None = None,
        rules: Sequence[WeekRules] = (),
    ) -> None:
        """Add the sessions to the active event plan in place, move its window, and log the
        review as applied, with its next week proposal approved. The log also gets the rule
        changes `rules` of each disruption, with the ids of the added sessions. Raise
        `PlanChangedError`, and write nothing, when the plan changed."""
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
        rules: Sequence[WeekRules] = (),
    ) -> Plan:
        """Replace the active maintenance plan with its weeks after week `by` and the added
        weeks, and log the review as applied, with its next week proposal approved, and the rule
        changes `rules` as `extend` does. Raise
        `PlanChangedError`, and write nothing, when the plan changed."""
        ...

    def stage(self, next_week: NextWeek) -> None:
        """Log the running review as proposed, and keep its next week proposal, waiting."""
        ...

    def next_weeks(self) -> tuple[NextWeek, ...]:
        """The next week proposals, the newest first."""
        ...

    def approve_step(self, adjustment_id: int, at: datetime) -> None:
        """Approve a next week proposal that changes no session. Raise `PlanChangedError` when
        it does not wait."""
        ...

    def end_next_week(
        self, adjustment_id: int, status: NextWeekStatus, reason: str, at: datetime
    ) -> bool:
        """End a waiting next week proposal as declined or expired. False when it did not
        wait."""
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


class TrendSource(Protocol):
    def trend(self, sunday: date) -> FitnessTrend | None:
        """The fitness trend of the weeks up to `sunday`, None when it cannot be read."""
        ...


class _NoTrend:
    def trend(self, sunday: date) -> FitnessTrend | None:
        del sunday


NO_TREND = _NoTrend()


class WeeklyReviewManager:
    """Review the active plan once a week, on Sunday once its runs are completed and at 20:00
    at the latest: score the week, read the fitness trend, then propose the next week: the
    weeks entering an event plan's detail window or the roll of a maintenance plan, and the
    trend step. Nothing applies until the runner approves it.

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
        trend: TrendSource = NO_TREND,
    ) -> None:
        self._trend = trend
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
        monday = self._reviewed_monday()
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
            self._expire()
            monday = self._reviewed_monday()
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
                trend = self._trend.trend(sunday)
                self._review(review_id, plan, zones, score, trend)
            except Exception:
                logger.exception("The weekly review %s stopped on an unexpected error", review_id)
                self._store.finish(review_id, AdjustmentStatus.FAILED, UNEXPECTED)

    def _reviewed_monday(self) -> date:
        """The week of the latest Sunday 20:00, or this week from Sunday once each of its runs
        is completed."""
        local_now = self._local_now()
        monday = reviewed_monday(local_now)
        today = local_now.date()
        plan = self._plans.active()
        if today.weekday() == _SUNDAY and plan is not None and sunday_done(plan, today):
            return today - timedelta(days=_SUNDAY)
        return monday

    def _review(
        self,
        review_id: int,
        plan: Plan,
        zones: PaceZones,
        score: WeekScore,
        trend: FitnessTrend | None,
    ) -> None:
        starts_on = max(score.monday + timedelta(weeks=1), self._local_now().date())
        proposed = _Proposed(review_id, plan, starts_on, zones, trend)
        if plan.event is None:
            self._roll(proposed, score.week - 1)
            return
        self._extend(proposed, score)

    def _stage(self, proposed: "_Proposed", change: NextWeekChange, reason: str) -> None:
        """Keep the next week proposal, waiting for the runner. A review whose plan is no longer
        active fails."""
        active = self._plans.active()
        if active is None or active.id != proposed.plan.id:
            self._store.finish(proposed.review_id, AdjustmentStatus.FAILED, PLAN_CHANGED)
            return
        result = None if proposed.trend is None else proposed.zones.result
        self._store.stage(
            NextWeek(
                proposed.review_id,
                proposed.plan.id,
                proposed.starts_on,
                change,
                reason,
                trend=proposed.trend,
                result=result,
            )
        )

    def _skip(self, proposed: "_Proposed", reason: str) -> None:
        """A review with no week to add proposes the trend step alone, else skips."""
        if proposed.trend is not None and proposed.trend.step != 0:
            self._stage(proposed, NextWeekChange(), TREND_ONLY)
            return
        self._store.finish(proposed.review_id, AdjustmentStatus.SKIPPED, reason)

    def _roll(self, proposed: "_Proposed", by: int) -> None:
        """Code adds a week for each week that passed, as a copy of the last week at its aim. When
        the copy fails the guardrails, Claude gives the new weeks, 3 tries at most."""
        review_id, plan, zones = proposed.review_id, proposed.plan, proposed.zones
        if by == 0:
            self._skip(proposed, FIRST_WEEK)
            return
        template = self._settings.weekly_template()
        # The copy of a session that the runner moved by hand goes back to the template's days.
        log = self._store.list()
        moved = {
            change.after.id
            for row in log
            if row.plan_id == plan.id and row.trigger is TriggerKind.HAND_MOVE
            if not carry_row(row)
            for change in row.changes
            if change.after is not None and change.after.id is not None
        }
        disruptions, niggles = self._disruptions.disruptions(), self._disruptions.niggles()
        unit = self._settings.units().distance
        roll = (
            rolled(
                plan,
                by,
                template,
                zones,
                moved,
                disruptions=disruptions,
                easy=easy_runs_before(plan, log),
            )
            if by < MAINTENANCE_WEEKS
            else None
        )
        if roll is None:
            self._ran_out(review_id, plan)
            return
        # Code applies the rules of each disruption, then each open niggle, to the weeks it adds.
        copied = roll.added
        roll = replace(roll, added=ruled(copied, disruptions, niggles, zones, unit))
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
            rules = week_rules(copied, roll.added, disruptions, zones, unit)
            read = (disruptions, niggles)
            self._apply_roll(proposed, by, roll, ROLLED, disruptions=read, rules=rules)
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
                    rules = week_rules(answer, added.added, disruptions, zones, unit)
                    read = (disruptions, niggles)
                    self._apply_roll(
                        proposed, by, added, ROLLED_BY_CLAUDE, disruptions=read, rules=rules
                    )
                    return
                request = replace(request, previous=answer)
            self._store.add_try(review_id, failures)
            request = replace(request, failures=failures)
        self._store.finish(review_id, AdjustmentStatus.FAILED, NO_VALID_WEEK)

    def _apply_roll(  # noqa: PLR0913 - the roll, its reason, and the rules that it read and made
        self,
        proposed: "_Proposed",
        by: int,
        roll: RolledPlan,
        reason: str,
        *,
        disruptions: _Read,
        rules: tuple[WeekRules, ...],
    ) -> None:
        if self._changed(disruptions):
            self._store.finish(proposed.review_id, AdjustmentStatus.FAILED, PLAN_CHANGED)
            return
        change = NextWeekChange(roll.added, roll_by=by, baseline_m=roll.baseline_m, rules=rules)
        self._stage(proposed, change, reason)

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

    def _extend(self, proposed: "_Proposed", score: WeekScore) -> None:
        """Claude gives the sessions of the weeks that enter the detail window, 3 tries at most.
        Only the guardrail failures that they add count. A result that passes waits for the
        runner's approval."""
        review_id, plan, zones = proposed.review_id, proposed.plan, proposed.zones
        weeks = tuple(entering_weeks(plan, score.week))
        values = effective_values(self._baseline.baseline())
        if not weeks:
            self._skip(proposed, NOTHING_ENTERS)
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
        context = replace(
            stored_context(self._settings, plan, zones, disruptions=disruptions, niggles=niggles),
            first_week=weeks[0] - 1,
            detail_through=weeks[-1],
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
                    rules = week_rules(added, done, disruptions, zones, unit)
                    read = (disruptions, niggles)
                    self._apply(proposed, weeks, ruled_answer, disruptions=read, rules=rules)
                    return
                request = replace(request, previous=answer)
            self._store.add_try(review_id, failures)
            request = replace(request, failures=failures)
        self._store.finish(review_id, AdjustmentStatus.FAILED, NO_VALID_WINDOW)

    def _apply(
        self,
        proposed: "_Proposed",
        weeks: tuple[int, ...],
        answer: WindowProposal,
        *,
        disruptions: _Read,
        rules: tuple[WeekRules, ...],
    ) -> None:
        if self._changed(disruptions):
            self._store.finish(proposed.review_id, AdjustmentStatus.FAILED, PLAN_CHANGED)
            return
        added = Proposal((), answer.sessions, answer.lifts)
        detail_through = proposed.plan.detail_through
        change = NextWeekChange(added, detail_through, weeks[-1], weeks[0], rules=rules)
        self._stage(proposed, change, answer.reason)

    def waiting(self) -> NextWeek | None:
        """The next week proposal that waits for the runner, after the ones whose week started
        expire."""
        with self._lock:
            self._expire()
            return next(
                (w for w in self._store.next_weeks() if w.status is NextWeekStatus.WAITING), None
            )

    def preview(self, next_week: NextWeek) -> NextWeekPreview | None:
        """The proposal with the pace zones and predicted ranges before and after its step:
        for 5K, 10K, the half marathon and the marathon, and the plan's event first when it has
        another distance. None with no pace zones."""
        before = self._zones.current()
        if before is None:
            return None
        after = pace_zones(before.result, before.vdot + next_week.step)
        values = effective_values(self._baseline.baseline())
        plan = self._plans.active()
        event = None if plan is None or plan.event is None else plan.event.distance_m
        distances = [d for d in (event, *RACE_DISTANCES) if d is not None]
        distances = [d for i, d in enumerate(distances) if d not in distances[:i]]
        predictions = (
            ()
            if values is None
            else tuple(
                PredictionChange(
                    d,
                    predict(before.result, values, d, before.vdot),
                    predict(before.result, values, d, after.vdot),
                )
                for d in distances
            )
        )
        row = next((r for r in self._store.list() if r.id == next_week.adjustment_id), None)
        start = next_week.starts_on
        end = start - timedelta(days=start.weekday()) + timedelta(weeks=1)
        added = next_week.change.added
        planned = () if plan is None else (*plan.sessions, *plan.lifts)
        sessions = tuple(
            sorted(
                (s for s in (*planned, *added.sessions, *added.lifts) if start <= s.on < end),
                key=lambda s: s.on,
            )
        )
        facts = None if row is None else row.facts
        return NextWeekPreview(next_week, before, after, predictions, facts, sessions)

    def approve(self, adjustment_id: int) -> NextWeek:
        """Write the next week proposal to the plan as the review gave it, and take its trend
        step. When the plan changed since, nothing changes, the proposal expires, and
        `PlanChangedError` is raised."""
        with self._lock:
            next_week = self._waiting(adjustment_id)
            change, now = next_week.change, self._now()
            rules = self._standing(change.rules)
            try:
                if change.detail_through is not None:
                    self._store.extend(
                        adjustment_id,
                        next_week.plan_id,
                        change.detail_through_before,
                        change.detail_through,
                        added=change.added,
                        reason=next_week.reason,
                        first_week=change.first_week,
                        at=now,
                        rules=rules,
                    )
                elif change.roll_by is not None:
                    self._store.roll(
                        adjustment_id,
                        next_week.plan_id,
                        change.roll_by,
                        added=change.added,
                        baseline_m=change.baseline_m or 0.0,
                        reason=next_week.reason,
                        at=now,
                        rules=rules,
                    )
                else:
                    self._store.approve_step(adjustment_id, now)
            except PlanChangedError:
                self._store.end_next_week(adjustment_id, NextWeekStatus.EXPIRED, CHANGED_SINCE, now)
                raise
            return self._get(adjustment_id)

    def decline(self, adjustment_id: int) -> NextWeek:
        """Keep the current plan: the proposal ends, and nothing changes."""
        with self._lock:
            self._waiting(adjustment_id)
            self._store.end_next_week(adjustment_id, NextWeekStatus.DECLINED, KEPT, self._now())
            return self._get(adjustment_id)

    def _get(self, adjustment_id: int) -> NextWeek:
        found = next(
            (w for w in self._store.next_weeks() if w.adjustment_id == adjustment_id), None
        )
        if found is None:
            raise NextWeekNotFoundError
        return found

    def _waiting(self, adjustment_id: int) -> NextWeek:
        self._expire()
        found = self._get(adjustment_id)
        if found.status is not NextWeekStatus.WAITING:
            raise NextWeekNotWaitingError
        return found

    def _expire(self) -> None:
        """End each waiting proposal whose week started, or whose plan is no longer active."""
        plan = self._plans.active()
        today = self._local_now().date()
        for next_week in self._store.next_weeks():
            if next_week.status is not NextWeekStatus.WAITING:
                continue
            if plan is None or plan.id != next_week.plan_id:
                reason = OTHER_PLAN
            elif week_started(plan, next_week.starts_on, today, next_week.change.added):
                reason = EXPIRED
            else:
                continue
            self._store.end_next_week(
                next_week.adjustment_id, NextWeekStatus.EXPIRED, reason, self._now()
            )

    def _standing(self, rules: Sequence[WeekRules]) -> tuple[WeekRules, ...]:
        """The rule changes whose disruption is still as the review read it. One deleted since,
        or with other dates or another mode, does not own them, so the log leaves them out."""
        now = {(d.id, d.starts_on, d.ends_on, d.mode) for d in self._disruptions.disruptions()}
        return tuple(
            r
            for r in rules
            if (d := r.disruption) and (d.id, d.starts_on, d.ends_on, d.mode) in now
        )

    def _changed(self, read: _Read) -> bool:
        """Whether a disruption or a niggle was saved, edited or deleted since the review read
        them, as while Claude answered. Its rules would then be missing from the weeks the review
        adds. The short window between this read and the store's write is accepted."""
        return (self._disruptions.disruptions(), self._disruptions.niggles()) != read


@dataclass(frozen=True)
class _Proposed:
    """What a review proposes for: its row, its plan, the day from which the proposal holds, the
    pace zones and the fitness trend."""

    review_id: int
    plan: Plan
    starts_on: date
    zones: PaceZones
    trend: FitnessTrend | None


def _reviewable(plan: Plan | None, monday: date) -> bool:
    """A plan that has started by the reviewed week, and is not a recovery block."""
    return (
        plan is not None
        and plan.kind is not PlanKind.RECOVERY
        and week_of(plan.starts_on, monday) >= 1
    )
