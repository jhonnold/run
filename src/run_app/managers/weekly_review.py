import logging
import threading
from collections.abc import Callable, Collection
from datetime import date, datetime, timedelta
from typing import Protocol

from run_app.managers.plans import PaceZoneSource
from run_app.models import (
    Activity,
    AdjustmentKind,
    AdjustmentStatus,
    BuildState,
    PaceZones,
    Plan,
    PlanBuild,
    PlanKind,
    TriggerFacts,
    TriggerKind,
)
from run_app.plan import week_of
from run_app.weekly_review import (
    WeekScore,
    review_key,
    reviewed_monday,
    week_score,
)

SCORED = "The weekly review scored the week."
UNEXPECTED = "Something went wrong during the weekly review. Nothing changed."

logger = logging.getLogger(__name__)


class ReviewStore(Protocol):
    def taken(self, keys: Collection[str]) -> frozenset[str]: ...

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
        store: ReviewStore,
        plans: PlanSource,
        *,
        builds: BuildSource,
        activities: ActivityList,
        zones: PaceZoneSource,
        local_now: Callable[[], datetime],
        now: Callable[[], datetime],
    ) -> None:
        self._store = store
        self._plans = plans
        self._builds = builds
        self._activities = activities
        self._zones = zones
        self._local_now = local_now
        self._now = now
        self._lock = threading.Lock()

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
        del plan, zones, score
        self._store.finish(review_id, AdjustmentStatus.SKIPPED, SCORED)


def _reviewable(plan: Plan | None, monday: date) -> bool:
    """A plan that has started by the reviewed week, and is not a recovery block."""
    return (
        plan is not None
        and plan.kind is not PlanKind.RECOVERY
        and week_of(plan.starts_on, monday) >= 1
    )
