from dataclasses import replace
from datetime import UTC, date, datetime

import pytest

from run_app.errors import BuildInProgressError, InvalidEventError, MissingPlanInputError
from run_app.managers.baseline import BaselineManager
from run_app.managers.pace_zones import PaceZoneManager
from run_app.managers.plans import RESTARTED, PlanManager
from run_app.managers.settings import SettingsManager
from run_app.models import BaselineCorrections, BuildState, Event, Result
from tests.fakes import FakeActivityLookup, FakePlanBuildStore, FakeResultStore, FakeSettingsStore
from tests.plans import HALF, MILE_M, TEMPLATE

TODAY = date(2026, 12, 4)
NOW = datetime(2026, 12, 4, 18, tzinfo=UTC)


class Setup:
    """A runner with a result, a baseline and a weekly template."""

    def __init__(self, *, result: bool = True, baseline: bool = True) -> None:
        self.builds = FakePlanBuildStore()
        settings = FakeSettingsStore()
        settings.template = TEMPLATE
        settings.baseline = (
            BaselineCorrections(24 * MILE_M, 5, 10 * MILE_M, 372.8) if baseline else None
        )
        results = [Result(21_097.5, 6300, date(2026, 11, 1), "Half")] if result else []
        self.manager = PlanManager(
            self.builds,
            baseline=BaselineManager(FakeActivityLookup(), settings, lambda: TODAY),
            zones=PaceZoneManager(
                FakeResultStore(*results), FakeActivityLookup(), lambda: TODAY, lambda: NOW
            ),
            settings=SettingsManager(settings),
            today=lambda: TODAY,
            now=lambda: NOW,
        )


def test_one_build_at_a_time_and_a_restart_ends_it() -> None:
    setup = Setup()
    build = setup.manager.start(replace(HALF, name=" Spring Half "))
    assert (build.event, build.state, build.started_at) == (HALF, BuildState.RUNNING, NOW)
    assert setup.manager.latest_build() == build

    with pytest.raises(BuildInProgressError):
        setup.manager.start(HALF)
    setup.manager.abandon_running()

    assert setup.manager.latest_build() == replace(
        build, state=BuildState.FAILED, error=RESTARTED, finished_at=NOW
    )
    setup.manager.start(HALF)


@pytest.mark.parametrize(("result", "baseline"), [(False, True), (True, False)])
def test_a_build_needs_pace_zones_and_a_baseline(*, result: bool, baseline: bool) -> None:
    setup = Setup(result=result, baseline=baseline)

    with pytest.raises(MissingPlanInputError):
        setup.manager.start(HALF)
    assert setup.builds.builds == {}


@pytest.mark.parametrize(
    "event",
    [
        replace(HALF, name=" "),
        replace(HALF, name="x" * 61),
        replace(HALF, distance_m=4999),
        replace(HALF, distance_m=42_196),
        replace(HALF, goal_s=0),
        replace(HALF, run_on=date(2026, 12, 27)),
        replace(HALF, run_on=date(2027, 7, 5)),
    ],
)
def test_an_event_out_of_range_is_invalid(event: Event) -> None:
    setup = Setup()

    with pytest.raises(InvalidEventError):
        setup.manager.start(event)
    assert setup.builds.builds == {}
