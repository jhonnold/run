"""The baseline that code proposes from the runs of about the last 12 weeks."""

import math
import statistics
from collections.abc import Sequence
from datetime import date, timedelta

from run_app.models import (
    Activity,
    ActivityType,
    Baseline,
    BaselineProposal,
    BaselineValues,
    ProposedBaseline,
    WeekDistance,
)

CHART_WEEKS = 12
"""The weeks in the chart, this week last. The Activities page shows the same weeks."""
MIN_HISTORY_WEEKS = 4
"""With fewer full weeks of runs, the runner enters the baseline by hand."""


def week_start(day: date) -> date:
    """The Monday of the week of `day`."""
    return day - timedelta(days=day.weekday())


def first_chart_day(today: date) -> date:
    """The Monday of the first week in the chart."""
    return week_start(today) - timedelta(weeks=CHART_WEEKS - 1)


def propose_baseline(activities: Sequence[Activity], today: date) -> ProposedBaseline:
    """Propose the baseline from the full weeks of the chart, which leave out this week.

    A week of a run is the week of its local start, as on the Activities page. Only runs with a
    distance count.
    """
    this_week = week_start(today)
    first = first_chart_day(today)
    runs = [
        run
        for run in activities
        if run.type is ActivityType.RUN
        and run.distance_m
        and first <= run.started_at_local.date() < this_week + timedelta(weeks=1)
    ]
    totals: dict[date, float] = {}
    longest: dict[date, float] = {}
    for run in runs:
        start = week_start(run.started_at_local.date())
        totals[start] = totals.get(start, 0) + (run.distance_m or 0)
        longest[start] = max(longest.get(start, 0), run.distance_m or 0)
    weeks = tuple(
        WeekDistance(start, totals.get(start, 0), longest.get(start, 0))
        for start in (first + timedelta(weeks=index) for index in range(CHART_WEEKS))
    )

    full = [run for run in runs if run.started_at_local.date() < this_week]
    if not full:
        return ProposedBaseline(weeks, history_weeks=0, proposal=None)
    earliest = min(week_start(run.started_at_local.date()) for run in full)
    history_weeks = (this_week - earliest).days // 7
    if history_weeks < MIN_HISTORY_WEEKS:
        return ProposedBaseline(weeks, history_weeks, proposal=None)
    return ProposedBaseline(weeks, history_weeks, _proposal(full, history_weeks))


def _proposal(runs: Sequence[Activity], history_weeks: int) -> BaselineProposal:
    distances = [run.distance_m or 0 for run in runs]
    # Of runs with the same distance, the latest.
    longest = max(runs, key=lambda run: (run.distance_m or 0, run.started_at_local))
    paces = sorted(
        (run.duration_s / (run.distance_m or 1) * 1000 for run in runs),
        reverse=True,
    )
    slower = paces[: math.ceil(len(paces) / 2)]
    values = BaselineValues(
        weekly_distance_m=sum(distances) / history_weeks,
        runs_per_week=len(runs) / history_weeks,
        longest_run_m=longest.distance_m or 0,
        easy_pace_s_per_km=statistics.median(slower),
    )
    return BaselineProposal(
        values,
        longest_run_on=longest.started_at_local.date(),
        easy_runs=len(slower),
    )


def effective_values(baseline: Baseline) -> BaselineValues | None:
    """The proposed values, with the runner's corrections in their place. None if one is missing."""
    proposed = baseline.proposed.proposal
    values = None if proposed is None else proposed.values
    corrections = baseline.corrections
    weekly = _pick(corrections.weekly_distance_m, values and values.weekly_distance_m)
    runs = _pick(corrections.runs_per_week, values and values.runs_per_week)
    longest = _pick(corrections.longest_run_m, values and values.longest_run_m)
    pace = _pick(corrections.easy_pace_s_per_km, values and values.easy_pace_s_per_km)
    if weekly is None or runs is None or longest is None or pace is None:
        return None
    return BaselineValues(weekly, runs, longest, pace)


def _pick(correction: float | None, proposed: float | None) -> float | None:
    return proposed if correction is None else correction
