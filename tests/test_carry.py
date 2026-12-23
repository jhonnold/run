from collections.abc import Callable
from dataclasses import replace
from datetime import date, datetime, time

import pytest

from run_app.errors import DisruptionRefusedError
from run_app.managers.adjustments import AdjustmentManager
from run_app.managers.carry import (
    CarryManager,
)
from run_app.managers.pace_zones import PaceZoneManager
from run_app.managers.plans import HardInputs
from run_app.managers.settings import SettingsManager
from run_app.models import (
    Adjustment,
    AdjustmentKind,
    AdjustmentStatus,
    Disruption,
    DisruptionMode,
    DistanceUnit,
    MajorRule,
    Plan,
    PlanState,
    RunSession,
    TriggerKind,
    Units,
    WeightUnit,
)
from tests.fakes import (
    FakeActivityLookup,
    FakeAdjustmentProposer,
    FakeSettingsStore,
    FakeSyncHistory,
)
from tests.plans import TEMPLATE, active, day, design_plan
from tests.test_disruptions import AT, TODAY, WEEK_1, Disrupt

SUNDAY, TUESDAY = day(1, 6), day(2, 1)
"""The long run that `WEEK_1` takes, and the first easy run after it, in the next week."""
MIDWEEK = Disruption(day(1, 1), day(1, 2), DisruptionMode.REDUCED, reason="Travel")
"""Tuesday and Wednesday of week 1: it takes the threshold run, and Thursday is easy."""
OFF = DisruptionMode.OFF


class Carry(Disrupt):
    """The design plan on Friday before week 1 with a disruption, its carry and its log."""

    def __init__(self, *plans: Plan, disruption: Disruption | None = WEEK_1) -> None:
        super().__init__(*(plans or (active(design_plan()),)))
        settings = FakeSettingsStore()
        settings.template = TEMPLATE
        settings.units = Units(DistanceUnit.MILES, WeightUnit.POUNDS)
        zones = PaceZoneManager(self.results, FakeActivityLookup(), lambda: TODAY, lambda: AT)
        inputs = HardInputs(self.store, lambda: self.today, self.niggles)
        self.carry = CarryManager(
            self.store,
            self.plans,
            builds=self.builds,
            zones=zones,
            settings=SettingsManager(settings),
            today=lambda: self.today,
            now=lambda: AT,
            niggles=inputs,
        )
        self.adjust = AdjustmentManager(
            FakeAdjustmentProposer(),
            self.log,
            self.plans,
            builds=self.builds,
            syncs=FakeSyncHistory(),
            zones=zones,
            settings=SettingsManager(settings),
            calls=self.log,
            local_now=lambda: datetime.combine(self.today, time(12)),
            now=lambda: AT,
            disruptions=inputs,
        )
        self.before = self.active()
        if disruption is not None:
            self.manager.add(disruption)

    def run(self, on: date) -> RunSession:
        return next(s for s in self.active().sessions if s.on == on)

    def was(self, on: date) -> RunSession:
        """The run of the day before the disruption."""
        return next(s for s in self.before.sessions if s.on == on)

    def to(self, target: date = TUESDAY, lost: date = SUNDAY) -> Adjustment:
        """Carry the run of the day `lost` to the run of `target`, and give its log row."""
        return self.log.rows[self.carry.carry(1, lost, self.run(target).id or 0)]

    def refusal(self, target: date = TUESDAY, lost: date = SUNDAY) -> str:
        """The sentence of a refused carry, which changes nothing. Its preview gives it too."""
        plans, rows = list(self.plans.plans), dict(self.log.rows)
        with pytest.raises(DisruptionRefusedError) as raised:
            self.to(target, lost)
        assert (self.plans.plans, self.log.rows) == (plans, rows)
        with pytest.raises(DisruptionRefusedError) as previewed:
            self.carry.preview(1, lost, self.run(target).id or 0)
        assert str(previewed.value) == str(raised.value)
        return str(raised.value)

    def set(self, on: date, change: Callable[[RunSession], RunSession]) -> None:
        """Change the run of the day in the active plan."""
        plan = self.active()
        runs = tuple(change(s) if s.on == on else s for s in plan.sessions)
        self.plans.plans[self.plans.plans.index(plan)] = replace(plan, sessions=runs)

    def roll(self) -> None:
        """A weekly review rolls the plan: the same sessions, with new ids."""
        old = self.active()
        runs = tuple(replace(s, id=(s.id or 0) + 100) for s in old.sessions)
        lifts = tuple(replace(s, id=(s.id or 0) + 100) for s in old.lifts)
        new = replace(old, id=old.id + 1, sessions=runs, lifts=lifts, rolled_from_id=old.id)
        self.plans.plans = [replace(old, state=PlanState.REPLACED), new]

    def rebuild(self) -> None:
        """A rebuild that keeps the weeks of the carry: as a roll, but the plan is no roll."""
        self.roll()
        self.plans.plans[-1] = replace(self.plans.plans[-1], rolled_from_id=None)


@pytest.mark.parametrize("mode", [DisruptionMode.REDUCED, OFF])
def test_a_long_run_goes_to_an_easy_day_of_the_next_week_at_once(mode: DisruptionMode) -> None:
    carry = Carry(disruption=replace(WEEK_1, mode=mode))
    ruled, easy, long = carry.active(), carry.run(TUESDAY), carry.was(SUNDAY)

    options = carry.carry.options(1)
    preview = carry.carry.preview(1, SUNDAY, easy.id or 0)
    row = carry.to()

    assert [(o.run.on, [t.on for t in o.targets]) for o in options.runs] == [
        (day(1, 2), []),
        (SUNDAY, [TUESDAY]),
    ]
    carried = replace(long, id=easy.id, on=TUESDAY, carried_from=SUNDAY)
    # Only the easy run changes: the short run of Sunday and the skeleton stay.
    assert carry.active() == replace(
        ruled, sessions=tuple(carried if s == easy else s for s in ruled.sessions)
    )
    assert (row.changes, row.disruption_id, row.status) == (
        (preview.change,),
        1,
        AdjustmentStatus.APPLIED,
    )
    assert (preview.change.before, preview.change.after) == (easy, carried)
    assert (row.trigger, row.kind) == (TriggerKind.HAND_MOVE, AdjustmentKind.MAJOR)
    assert row.rules == {MajorRule.VOLUME, MajorRule.LONG_RUN}
    assert row.reason == (
        "You carried the long run of Sun Dec 13 to Tue Dec 15, in place of the easy run there."
    )
    [summary] = carry.manager.summaries()
    assert (summary.carried, summary.can_carry) == (row, False)
    # The carried run is not a rule change: the counts and the originals stay.
    shortened: set[date] = set() if mode is OFF else {day(1, d) for d in (1, 2, 3, 5, 6)}
    assert set(carry.originals()) == shortened
