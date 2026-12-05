"""The weekly review in code: the week that it reviews, the score of that week, and the weeks that
enter the detail window of an event plan.

Times are naive local time, as `datetime.now()` gives them.
"""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta

from run_app.models import Activity, ActivityType, Plan, SessionState
from run_app.plan import DETAIL_WEEKS, plan_weeks, week_of, window_end

REVIEW_HOUR = 20
"""The weekly review runs each Sunday at 20:00 local time."""
_SUNDAY = 6


@dataclass(frozen=True)
class WeekScore:
    """The score of one plan week, as plain counts.

    `sessions` counts its run sessions, tune-up races included, and its lifting sessions, and
    `completed` those that are completed. `planned_m` is the distance of its run sessions, and
    `done_m` the distance of every run activity of the week, unplanned runs included.
    """

    week: int
    monday: date
    sessions: int
    completed: int
    planned_m: float
    done_m: float


def _review_on(monday: date) -> datetime:
    return datetime.combine(monday + timedelta(days=_SUNDAY), time(REVIEW_HOUR))


def reviewed_monday(local_now: datetime) -> date:
    """The Monday of the week whose Sunday 20:00 is the latest at or before `local_now`. After
    downtime, it is the latest week only."""
    monday = local_now.date() - timedelta(days=local_now.weekday())
    return monday if local_now >= _review_on(monday) else monday - timedelta(weeks=1)


def next_review(local_now: datetime) -> datetime:
    """The first Sunday 20:00 after `local_now`."""
    review = _review_on(local_now.date() - timedelta(days=local_now.weekday()))
    return review if review > local_now else review + timedelta(weeks=1)


def review_key(monday: date) -> str:
    """The key of the review of the week from `monday`: one review a week, by its date, never by
    a plan id."""
    return f"review:{monday.isoformat()}"


def entering_weeks(plan: Plan, week: int) -> range:
    """The weeks that enter the detail window at the review of plan week `week`: those after the
    window, up to `DETAIL_WEEKS` after the reviewed week and to the event week. Weeks that have
    passed never enter. Empty before the plan starts and when the window holds every week."""
    first = max(window_end(plan.event, plan.detail_through), week) + 1
    return range(first, min(week + DETAIL_WEEKS, plan_weeks(plan.starts_on, plan.event)) + 1)


def week_score(plan: Plan, monday: date, activities: Sequence[Activity]) -> WeekScore:
    """The score of the plan week from `monday`. An activity counts on its local date."""
    week = week_of(plan.starts_on, monday)
    runs = [s for s in plan.sessions if week_of(plan.starts_on, s.on) == week]
    lifts = [lift for lift in plan.lifts if week_of(plan.starts_on, lift.on) == week]
    done = (
        a.distance_m or 0.0
        for a in activities
        if a.type is ActivityType.RUN
        and monday <= a.started_at_local.date() < monday + timedelta(weeks=1)
    )
    event = plan.event
    in_week = event is not None and monday <= event.run_on < monday + timedelta(weeks=1)
    return WeekScore(
        week,
        monday,
        len(runs) + len(lifts),
        sum(s.state is SessionState.COMPLETED for s in (*runs, *lifts)),
        sum(s.distance_m for s in runs) + (event.distance_m if event and in_week else 0.0),
        sum(done),
    )


def roll_by(plan: Plan, monday: date) -> int:
    """The weeks that a maintenance plan drops at the review of the week from `monday`: every
    week before it."""
    return week_of(plan.starts_on, monday) - 1
