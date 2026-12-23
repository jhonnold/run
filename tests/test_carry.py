from collections.abc import Callable
from dataclasses import replace
from datetime import date, datetime, time

import pytest

from run_app.carry import (
    CARRIED_BEFORE,
    NOT_A_TARGET,
    TARGET_DISRUPTED,
    TARGET_GOAL,
    TARGET_HELD,
    TARGET_SICK,
)
from run_app.disruptions import REDUCED_RUN
from run_app.errors import DisruptionNotFoundError, DisruptionRefusedError
from run_app.managers.adjustments import AdjustmentManager
from run_app.managers.carry import (
    CARRIED,
    NO_PLAN,
    NOT_LOST,
    NOTHING_LOST,
    RECOVERY,
    TOO_LATE,
    CarryManager,
)
from run_app.managers.disruptions import (
    BUILDING,
    CARRY_DONE,
    NO_ZONES,
    PENDING,
    SICK_ENTRY,
)
from run_app.managers.pace_zones import PaceZoneManager
from run_app.managers.plans import HardInputs
from run_app.managers.settings import SettingsManager
from run_app.models import (
    Adjustment,
    AdjustmentKind,
    AdjustmentStatus,
    BodyPart,
    Disruption,
    DisruptionMode,
    DistanceUnit,
    MajorRule,
    Niggle,
    Phase,
    Plan,
    PlanKind,
    PlanState,
    RunSession,
    RunType,
    SessionState,
    Side,
    TriggerKind,
    Units,
    WeightUnit,
)
from tests.fakes import (
    FakeActivityLookup,
    FakeAdjustmentProposer,
    FakeSettingsStore,
    FakeSyncHistory,
    a_run,
)
from tests.plans import HALF, MILE_M, TEMPLATE, active, day, design_plan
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


def test_the_preview_warns_and_blocks_nothing() -> None:
    carry = Carry()

    preview = carry.carry.preview(1, SUNDAY, carry.run(TUESDAY).id or 0)

    assert preview.warnings == (
        (
            "A hard session is on Wed Dec 16, the day after the carried long run. Move it, or "
            "take care."
        ),
        "The week of Mon Dec 14 then has two long runs.",
        "The week of Mon Dec 14 then has 31.0 mi, 11% more than its planned 28.0 mi.",
    )
    assert preview.week_starts_on == day(2, 0)
    assert (round(preview.before_m / MILE_M, 1), round(preview.after_m / MILE_M, 1)) == (28, 31)


def test_a_hard_session_goes_to_an_easy_day_of_its_own_week_with_its_steps() -> None:
    carry = Carry(disruption=MIDWEEK)
    threshold = carry.was(day(1, 2))

    preview = carry.carry.preview(1, day(1, 2), carry.run(day(1, 3)).id or 0)
    carry.to(day(1, 3), day(1, 2))

    after = carry.run(day(1, 3))
    assert (after.run_type, after.steps) == (RunType.THRESHOLD, threshold.steps)
    assert (len(after.steps), after.carried_from) == (3, day(1, 2))
    assert carry.run(day(1, 2)).description == REDUCED_RUN
    assert preview.warnings == ()


def test_a_carry_that_breaks_a_guardrail_names_it_and_the_day_is_no_option() -> None:
    carry = Carry()

    threshold = carry.carry.options(1).runs[0]

    # The interval run of week 2 is on Wednesday.
    detail = (
        "The carried run breaks hard days in week 2: Hard sessions on consecutive days up to "
        "Wednesday 2026-12-16."
    )
    assert carry.refusal(lost=day(1, 2)) == detail
    assert threshold.targets == ()
    assert threshold.reason is not None
    assert f"Tue Dec 15: {detail}" in threshold.reason


def _other(mode: DisruptionMode, starts_on: date, ends_on: date | None) -> Callable[[Carry], None]:
    def add(carry: Carry) -> None:
        carry.store.save_row(Disruption(starts_on, ends_on, mode, reason="Work"), AT)

    return add


def _held(carry: Carry) -> None:
    easy = carry.run(TUESDAY)
    change = carry.carry.preview(1, SUNDAY, easy.id or 0).change
    carry.log.add(
        WEEK_1,
        1,
        at=AT,
        status=AdjustmentStatus.WAITING,
        reason="",
        changes=(change,),
        key="near",
    )


def _taper(carry: Carry) -> None:
    plan = carry.active()
    weeks = tuple(replace(w, phase=Phase.TAPER) if w.number == 2 else w for w in plan.weeks)
    carry.plans.plans = [replace(plan, weeks=weeks)]


def _event(carry: Carry) -> None:
    plan = carry.active()
    assert plan.event is not None
    carry.plans.plans = [replace(plan, event=replace(plan.event, run_on=day(2, 6)))]


def _covered(meters: float) -> Callable[[Carry], None]:
    def link(carry: Carry) -> None:
        activity = replace(a_run(1, 13), distance_m=meters)
        carry.set(SUNDAY, lambda s: replace(s, state=SessionState.COMPLETED, activity=activity))

    return link


def _linked(carry: Carry) -> None:
    carry.set(TUESDAY, lambda s: replace(s, state=SessionState.COMPLETED, activity=a_run(1, 15)))


def _recovery(carry: Carry) -> None:
    carry.plans.plans = [replace(carry.active(), kind=PlanKind.RECOVERY)]


def _pending(carry: Carry) -> None:
    carry.plans.plans.append(replace(carry.active(), id=9, state=PlanState.PENDING))


def _building(carry: Carry) -> None:
    carry.builds.start(HALF, AT)


def _no_zones(carry: Carry) -> None:
    carry.results.results.clear()


def _too_late(carry: Carry) -> None:
    carry.today = day(2, 3)


def _rebuilt(carry: Carry) -> None:
    carry.plans.plans = [replace(carry.active(), id=9)]


def _niggle(carry: Carry) -> None:
    carry.niggles.rows = [Niggle(TODAY, BodyPart.KNEE, Side.LEFT, 4, 1)]


@pytest.mark.parametrize(
    ("set_up", "sentence"),
    [
        (_other(OFF, TUESDAY, TUESDAY), TARGET_DISRUPTED),
        (_other(DisruptionMode.SICK, day(1, 4), day(1, 5)), TARGET_SICK),
        (_other(DisruptionMode.SICK, day(1, 4), None), TARGET_SICK),
        (_held, TARGET_HELD),
        (_taper, TARGET_GOAL),
        (_event, TARGET_GOAL),
        (_covered(6.4 * MILE_M), "Your run on Sun Dec 13 covered it."),
        (_linked, NOT_A_TARGET),
        (_recovery, RECOVERY),
        (_pending, PENDING),
        (_building, BUILDING),
        (_no_zones, NO_ZONES),
        (_too_late, TOO_LATE),
        (_rebuilt, NOTHING_LOST),
        (Carry.to, CARRIED),
    ],
)
def test_a_refused_carry_names_its_reason_and_changes_nothing(
    set_up: Callable[[Carry], object], sentence: str
) -> None:
    carry = Carry()
    set_up(carry)

    assert carry.refusal() == sentence


def test_a_short_run_does_not_cover_the_lost_run_and_a_wrong_day_is_refused() -> None:
    carry = Carry()
    _covered(6.3 * MILE_M)(carry)
    assert carry.refusal(lost=day(1, 3)) == NOT_LOST
    assert carry.refusal(target=day(2, 3)) == NOT_A_TARGET
    with pytest.raises(DisruptionNotFoundError):
        carry.carry.options(9)

    carry.to()

    # A disruption with a carried run, of a sick entry or with no plan says why it has no option.
    assert carry.carry.options(1).reason == CARRIED
    carry.store.save_row(Disruption(day(5, 0), day(5, 1), DisruptionMode.SICK), AT)
    assert carry.carry.options(2).reason == SICK_ENTRY
    carry.plans.plans.clear()
    carry.store.save_row(replace(WEEK_1, starts_on=day(3, 0), ends_on=day(3, 1)), AT)
    assert carry.carry.options(3).reason == NO_PLAN


def test_an_open_niggle_refuses_a_run_over_its_cap() -> None:
    carry = Carry()
    _niggle(carry)

    assert "disruptions in week 2" in carry.refusal()


def test_an_undo_brings_the_easy_run_back_and_frees_the_carry() -> None:
    carry = Carry()
    ruled = carry.active()
    row = carry.to()

    undone = carry.adjust.undo(row.id)

    assert carry.active() == ruled
    assert (undone.undoes_id, undone.weeks) == (row.id, ())
    [summary] = carry.manager.summaries()
    assert (summary.carried, summary.can_carry) == (None, True)
    carry.to()
    assert carry.run(TUESDAY).run_type is RunType.LONG


def _delete(carry: Carry) -> None:
    carry.manager.delete(1)


def _edit(draft: Disruption) -> Callable[[Carry], None]:
    def edit(carry: Carry) -> None:
        carry.manager.edit(1, draft)

    return edit


LONGER = replace(WEEK_1, ends_on=day(2, 1))


@pytest.mark.parametrize("copied", [None, Carry.roll, Carry.rebuild])
@pytest.mark.parametrize("change", [_delete, _edit(replace(WEEK_1, mode=OFF)), _edit(LONGER)])
def test_a_changed_or_deleted_disruption_first_ends_its_carry(
    change: Callable[[Carry], None], copied: Callable[[Carry], None] | None
) -> None:
    carry, never = Carry(), Carry()
    row = carry.to()
    if copied is not None:
        copied(carry)
        copied(never)

    change(carry)
    change(never)

    # The plan is as if the run was never carried, and the log says that the carry ended.
    assert carry.active() == never.active()
    assert carry.log.rows[row.id].status is AdjustmentStatus.UNDONE
    assert carry.store.carry_of(1) is None


def test_the_preview_of_an_edit_shows_the_easy_run_and_a_new_reason_keeps_the_carry() -> None:
    carry = Carry()
    row = carry.to()
    easy, carried = carry.was(TUESDAY), carry.run(TUESDAY)

    preview = carry.manager.preview(replace(WEEK_1, mode=OFF), 1)
    carry.manager.edit(1, replace(WEEK_1, reason="Family"))

    assert [(c.before, c.after) for c in preview.changes if c.after and c.after.on == TUESDAY] == [
        (carried, easy)
    ]
    assert (carry.run(TUESDAY), carry.store.carry_of(1)) == (carried, row)


def _moved(carry: Carry) -> None:
    carry.adjust.move(carry.run(TUESDAY).id or 0, TUESDAY, day(2, 4))


def _shortened(carry: Carry) -> None:
    carry.manager.add(Disruption(TUESDAY, TUESDAY, DisruptionMode.REDUCED, reason="Work"))


def _done(carry: Carry) -> None:
    carry.set(TUESDAY, lambda s: replace(s, state=SessionState.COMPLETED, activity=a_run(1, 15)))


@pytest.mark.parametrize("change", [_delete, _edit(replace(WEEK_1, mode=OFF))])
@pytest.mark.parametrize(
    ("later", "sentence"),
    [
        (_moved, "A later adjustment of Dec 4 changed the same sessions. Undo it first."),
        (_shortened, "A disruption changed the same sessions. Edit or delete it first."),
        (_done, CARRY_DONE),
    ],
)
def test_a_carried_run_changed_since_refuses_an_edit_and_a_delete_and_names_the_change(
    later: Callable[[Carry], None], sentence: str, change: Callable[[Carry], None]
) -> None:
    carry = Carry()
    carry.to()
    later(carry)
    plans, rows = list(carry.plans.plans), dict(carry.log.rows)

    with pytest.raises(DisruptionRefusedError) as raised:
        change(carry)

    assert sentence in str(raised.value)
    assert (carry.plans.plans, carry.log.rows) == (plans, rows)


def test_the_runner_moves_a_carried_run_in_its_week_and_cannot_carry_it_again() -> None:
    carry = Carry()
    carry.to()

    _moved(carry)
    carry.manager.add(Disruption(day(2, 4), day(2, 4), DisruptionMode.REDUCED, reason="Work"))

    assert carry.run(day(2, 4)).carried_from == SUNDAY
    [option] = carry.carry.options(2).runs
    assert (option.targets, option.reason) == ((), CARRIED_BEFORE)
