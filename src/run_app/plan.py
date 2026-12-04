"""The calendar of an event plan, and the pace zone of each run type."""

from datetime import date, timedelta

from run_app.models import PaceZoneName, RunType

DETAIL_WEEKS = 2
"""The weeks of the detail window, from week 1."""
MAX_TRIES = 3
"""The most proposals that one plan build asks Claude for."""
MIN_PLAN_WEEKS = 4
MAX_PLAN_WEEKS = 30
MIN_EVENT_M = 5000
MAX_EVENT_M = 42_195
EVENT_DISTANCE = "Enter a distance from 5K to the marathon."
"""The message for an event distance out of the limits."""

ZONE_OF: dict[RunType, PaceZoneName] = {
    RunType.EASY: PaceZoneName.EASY,
    RunType.LONG: PaceZoneName.EASY,
    RunType.THRESHOLD: PaceZoneName.THRESHOLD,
    RunType.INTERVAL: PaceZoneName.INTERVAL,
    RunType.REPETITION: PaceZoneName.REPETITION,
}
"""The pace zone of each run type. Code sets it, Claude does not."""


def plan_start(today: date) -> date:
    """The first Monday after today. A plan starts on a full week."""
    return today + timedelta(days=7 - today.weekday())


def week_count(starts_on: date, event_on: date) -> int:
    """The weeks from the Monday `starts_on` to the week of the event, both included."""
    event_monday = event_on - timedelta(days=event_on.weekday())
    return (event_monday - starts_on).days // 7 + 1


def week_of(starts_on: date, on: date) -> int:
    """The number of the plan week that holds `on`. Week 1 starts on `starts_on`."""
    return (on - starts_on).days // 7 + 1
