from collections.abc import Callable, Sequence
from dataclasses import replace
from datetime import date, datetime
from typing import Protocol

from run_app.baseline import effective_values
from run_app.errors import InvalidEventError, MissingPlanInputError
from run_app.models import (
    Baseline,
    BuildState,
    Event,
    GuardrailFailure,
    PaceZones,
    PlanBuild,
    Proposal,
    ProposalRequest,
    Units,
    WeeklyTemplate,
)
from run_app.plan import MAX_PLAN_WEEKS, MIN_PLAN_WEEKS, plan_start, week_count

MAX_EVENT_NAME = 60
MIN_EVENT_M = 5000
MAX_EVENT_M = 42_195
RESTARTED = "The app restarted during the build."


class Proposer(Protocol):
    def propose(self, request: ProposalRequest) -> Proposal:
        """Ask Claude for a proposal.

        Raise `InvalidProposalError` when the answer does not fit the proposal schema.
        """
        ...


class PlanBuildStore(Protocol):
    def start(self, event: Event, at: datetime) -> PlanBuild:
        """Store a running build. Raise `BuildInProgressError` when one is running."""
        ...

    def add_try(self, build_id: int, failures: Sequence[GuardrailFailure]) -> None:
        """Count one more call to Claude, and keep the failures of its proposal."""
        ...

    def finish(
        self,
        build_id: int,
        state: BuildState,
        at: datetime,
        plan_id: int | None = None,
        error: str | None = None,
    ) -> None: ...

    def get(self, build_id: int) -> PlanBuild | None: ...

    def latest(self) -> PlanBuild | None: ...

    def abandon_running(self, at: datetime, error: str) -> None: ...


class BaselineSource(Protocol):
    def baseline(self) -> Baseline: ...


class PaceZoneSource(Protocol):
    def current(self) -> PaceZones | None: ...


class SettingsSource(Protocol):
    def units(self) -> Units: ...

    def weekly_template(self) -> WeeklyTemplate: ...


class PlanManager:
    """Build an event plan. A build starts when its event and the runner's inputs are valid."""

    def __init__(  # noqa: PLR0913 - the plan build reads from each of them
        self,
        builds: PlanBuildStore,
        *,
        baseline: BaselineSource,
        zones: PaceZoneSource,
        settings: SettingsSource,
        today: Callable[[], date],
        now: Callable[[], datetime],
    ) -> None:
        self._builds = builds
        self._baseline = baseline
        self._zones = zones
        self._settings = settings
        self._today = today
        self._now = now

    def start(self, event: Event) -> PlanBuild:
        """Store the event and a running build."""
        event = replace(event, name=event.name.strip())
        self._request(event)
        return self._builds.start(event, self._now())

    def latest_build(self) -> PlanBuild | None:
        return self._builds.latest()

    def abandon_running(self) -> None:
        """Fail a build that was running when the app stopped."""
        self._builds.abandon_running(self._now(), RESTARTED)

    def _request(self, event: Event) -> ProposalRequest:
        starts_on = plan_start(self._today())
        weeks = week_count(starts_on, event.run_on)
        _check_event(event, starts_on, weeks)
        zones = self._zones.current()
        if zones is None:
            msg = "Log a race or time trial first. Your pace zones come from it."
            raise MissingPlanInputError(msg)
        baseline = effective_values(self._baseline.baseline())
        if baseline is None:
            msg = "Enter your baseline first."
            raise MissingPlanInputError(msg)
        settings = self._settings
        return ProposalRequest(
            event,
            starts_on,
            weeks,
            settings.units().distance,
            baseline,
            zones,
            settings.weekly_template(),
        )


def _check_event(event: Event, starts_on: date, weeks: int) -> None:
    if not 1 <= len(event.name.strip()) <= MAX_EVENT_NAME:
        msg = f"Enter a name of 1 to {MAX_EVENT_NAME} characters."
        raise InvalidEventError(msg)
    if not MIN_EVENT_M <= event.distance_m <= MAX_EVENT_M:
        msg = "Enter a distance from 5K to the marathon."
        raise InvalidEventError(msg)
    if event.goal_s <= 0:
        msg = "Enter a goal time above zero."
        raise InvalidEventError(msg)
    if not MIN_PLAN_WEEKS <= weeks <= MAX_PLAN_WEEKS:
        msg = (
            f"Pick a date in week {MIN_PLAN_WEEKS} to {MAX_PLAN_WEEKS} of a plan that starts on "
            f"Monday {starts_on:%B} {starts_on.day}."
        )
        raise InvalidEventError(msg)
