from datetime import date, timedelta
from typing import Protocol

from run_app.fitness_trend import easy_runs, fitness_trend, threshold_run
from run_app.guardrails import HARD_RUNS
from run_app.models import (
    Activity,
    FitnessTrend,
    HeartRateZones,
    PaceZoneName,
    PaceZones,
    Plan,
    Rep,
    RunSession,
    RunType,
    TrendRun,
)
from run_app.trigger_limits import TREND_WEEKS


class ActivityList(Protocol):
    def list(self, since: date | None = None) -> list[Activity]:
        """The activities that started on or after `since`."""
        ...


class PlanSource(Protocol):
    def active(self) -> Plan | None: ...


class PaceZoneSource(Protocol):
    def current(self) -> PaceZones | None: ...


class RepSource(Protocol):
    def trend_reps(self, session: RunSession) -> tuple[Rep, ...] | None:
        """The reps of the session's stored activity file, None when it has none."""
        ...

    def run_hr_zones(self) -> HeartRateZones | None: ...


class FitnessTrendManager:
    """Read the fitness trend from the runs of the weeks before a weekly review: the activities,
    and the reps of the threshold sessions of the active plan from their stored files."""

    def __init__(
        self,
        activities: ActivityList,
        plans: PlanSource,
        zones: PaceZoneSource,
        reps: RepSource,
    ) -> None:
        self._activities = activities
        self._plans = plans
        self._zones = zones
        self._reps = reps

    def trend(self, sunday: date) -> FitnessTrend | None:
        """The fitness trend of the weeks up to `sunday`. None with no pace zones or no heart
        rate zones."""
        zones, hr_zones = self._zones.current(), self._reps.run_hr_zones()
        if zones is None or hr_zones is None:
            return None
        result = zones.result
        since = min(result.run_on, sunday) - timedelta(weeks=TREND_WEEKS)
        plan = self._plans.active()
        sessions = () if plan is None else plan.sessions
        hard = [
            s
            for s in sessions
            if s.activity is not None and (s.run_type in HARD_RUNS or s.run_type is RunType.RACE)
        ]
        activities = [
            a for a in self._activities.list(since=since) if a.started_at_local.date() <= sunday
        ]
        runs: list[TrendRun] = list(
            easy_runs(activities, {s.activity.garmin_id for s in hard if s.activity}, hr_zones)
        )
        for session in hard:
            if session.pace_zone is not PaceZoneName.THRESHOLD or not since <= session.on <= sunday:
                continue
            reps = self._reps.trend_reps(session)
            run = None if reps is None else threshold_run(session.on, reps, hr_zones)
            if run is not None:
                runs.append(run)
        return fitness_trend(runs, result, zones.vdot, sunday)
