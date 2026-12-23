from collections.abc import Callable
from dataclasses import dataclass
from datetime import date, datetime
from typing import Protocol

from run_app.adjustments import added_failures, hand_context, held_ids, major_rules
from run_app.carry import (
    NOT_A_TARGET,
    carry_change,
    carry_preview,
    carry_reason,
    day_name,
    day_problem,
    easy_runs,
    last_carry_day,
    lost_runs,
    run_problem,
)
from run_app.disruptions import as_of
from run_app.errors import DisruptionNotFoundError, DisruptionRefusedError, PlanChangedError
from run_app.managers.disruptions import CHANGED, SICK_ENTRY, by_hand, ready, written
from run_app.managers.originals import rolled_chain
from run_app.managers.plans import (
    NO_DISRUPTIONS,
    NiggleSource,
    PaceZoneSource,
    SettingsSource,
    stored_context,
)
from run_app.models import (
    AdjustedSession,
    Adjustment,
    CarryOption,
    CarryOptions,
    CarryPreview,
    Disruption,
    GuardrailContext,
    MajorRule,
    Plan,
    PlanBuild,
    PlanKind,
    Proposal,
    RunSession,
)

CARRIED = "This disruption has a carried run. Undo it in the adjustment log to carry another."
TOO_LATE = "The days after this disruption have passed."
NO_PLAN = "There is no active plan."
RECOVERY = "A recovery block takes no carried run."
NOTHING_LOST = "This disruption took no long run or hard session of the current plan."
NOT_LOST = "This disruption took no long run or hard session on that day."
NO_EASY_RUN = "No easy run is planned in the days after this disruption."
NO_DAY = "No day can take it. {problems}"
CARRY_BREAKS = "The carried run breaks {rule}{week}: {detail}"


class CarryStore(Protocol):
    def disruptions(self) -> tuple[Disruption, ...]:
        """Every disruption, by start date."""
        ...

    def get(self, disruption_id: int) -> Disruption | None: ...

    def rule_rows(self, disruption_id: int) -> tuple[Adjustment, ...]:
        """The applied log rows of its rule changes."""
        ...

    def carry_of(self, disruption_id: int) -> Adjustment | None:
        """The applied log row of its carried run. None with none, or once it is undone."""
        ...

    def waiting(self, plan_id: int) -> tuple[Adjustment, ...]:
        """The proposals of the plan that wait for approval."""
        ...

    def carry(  # noqa: PLR0913 - the disruption, the change, and the values of its log row
        self,
        disruption: Disruption,
        plan_id: int,
        change: AdjustedSession,
        *,
        rules: frozenset[MajorRule],
        reason: str,
        at: datetime,
    ) -> int:
        """Write the carried run in place and log it as an applied row of the disruption, in one
        transaction, and give the row's id. Raise `PlanChangedError`, and write nothing, when the
        plan is not active, the disruption changed or has a carried run, the easy run is not as
        before and planned, or a waiting proposal holds it."""
        ...


class PlanSource(Protocol):
    def active(self) -> Plan | None: ...

    def pending(self) -> Plan | None: ...

    def get(self, plan_id: int) -> Plan | None: ...


class BuildSource(Protocol):
    def latest(self) -> PlanBuild | None: ...


@dataclass(frozen=True)
class _Ready:
    """A disruption whose runs can be carried now: the plan, the plans that it rolled from, the
    lost runs, the easy runs just after it, and what each check reads."""

    disruption: Disruption
    plan: Plan
    chain: tuple[Plan, ...]
    lost: tuple[RunSession, ...]
    easy: tuple[RunSession, ...]
    others: tuple[Disruption, ...]
    held: frozenset[int]
    context: GuardrailContext


class CarryManager:
    """Carry one long run or hard session that a disruption took over to an easy day just after
    it. Only the runner does this. It applies at once, with no Claude call, and the undo of the
    adjustment log puts the easy run back."""

    def __init__(  # noqa: PLR0913 - a carry reads from each of them
        self,
        store: CarryStore,
        plans: PlanSource,
        *,
        builds: BuildSource,
        zones: PaceZoneSource,
        settings: SettingsSource,
        today: Callable[[], date],
        now: Callable[[], datetime],
        niggles: NiggleSource = NO_DISRUPTIONS,
    ) -> None:
        self._store = store
        self._plans = plans
        self._builds = builds
        self._zones = zones
        self._settings = settings
        self._today = today
        self._now = now
        self._niggles = niggles

    def options(self, disruption_id: int) -> CarryOptions:
        """Each run that the disruption took, with the easy runs that it can take the place of
        now. A run with none, and a disruption with nothing to carry, say why.

        Raise `DisruptionNotFoundError`."""
        try:
            r = self._ready(disruption_id)
        except DisruptionRefusedError as refused:
            return CarryOptions((), str(refused))
        return CarryOptions(tuple(self._option(r, run) for run in r.lost))

    def preview(self, disruption_id: int, lost_on: date, session_id: int) -> CarryPreview:
        """What carrying the run of the day `lost_on` to the easy run `session_id` would do. It
        never writes. Raise as `carry`."""
        r = self._ready(disruption_id)
        change = self._change(r, lost_on, session_id)
        unit = self._settings.units().distance
        return carry_preview(r.plan, _after(r.plan, change), change, unit)

    def carry(self, disruption_id: int, lost_on: date, session_id: int) -> int:
        """Put the run that the disruption took on the day `lost_on` in the place of the easy run
        `session_id`, and give the id of its row in the adjustment log. Its warnings block
        nothing.

        Raise `DisruptionNotFoundError`, or `DisruptionRefusedError` with the sentence of the
        first problem. Then nothing changes."""
        r = self._ready(disruption_id)
        change = self._change(r, lost_on, session_id)
        rules = major_rules(r.plan, _after(r.plan, change))
        try:
            return self._store.carry(
                r.disruption,
                r.plan.id,
                change,
                rules=rules,
                reason=carry_reason(change),
                at=self._now(),
            )
        except PlanChangedError:
            raise DisruptionRefusedError(CHANGED) from None

    def _ready(self, disruption_id: int) -> _Ready:
        """The disruption and what a carry reads, after every check that needs no run and no day."""
        disruption, today = self._store.get(disruption_id), self._today()
        if disruption is None:
            raise DisruptionNotFoundError
        if not by_hand(disruption):
            raise DisruptionRefusedError(SICK_ENTRY)
        if self._store.carry_of(disruption_id) is not None:
            raise DisruptionRefusedError(CARRIED)
        if last_carry_day(disruption) < today:
            raise DisruptionRefusedError(TOO_LATE)
        plan, zones = ready(self._plans, self._builds, self._zones)
        if plan is None or zones is None:
            raise DisruptionRefusedError(NO_PLAN)
        if plan.kind is PlanKind.RECOVERY:
            raise DisruptionRefusedError(RECOVERY)
        chain = rolled_chain(plan, self._plans)
        known = {p.id for p in (plan, *chain)}
        rows = [r for r in self._store.rule_rows(disruption_id) if r.plan_id in known]
        lost = lost_runs(rows)
        if not lost:
            raise DisruptionRefusedError(NOTHING_LOST)
        disruptions = self._store.disruptions()
        return _Ready(
            disruption,
            plan,
            chain,
            lost,
            easy_runs(plan, disruption, today),
            tuple(d for d in disruptions if d.id != disruption_id),
            held_ids(self._store.waiting(plan.id), plan.id),
            stored_context(
                self._settings,
                plan,
                zones,
                disruptions=as_of(disruptions, today),
                niggles=self._niggles.niggles(),
            ),
        )

    def _option(self, r: _Ready, run: RunSession) -> CarryOption:
        problem = run_problem(run, (r.plan, *r.chain))
        if problem is None and not r.easy:
            problem = NO_EASY_RUN
        if problem is not None:
            return CarryOption(run, (), problem)
        problems = {t.on: _problem(r, run, t) for t in r.easy}
        targets = tuple(t for t in r.easy if problems[t.on] is None)
        if targets:
            return CarryOption(run, targets)
        texts = " ".join(f"{day_name(on)}: {text}" for on, text in problems.items())
        return CarryOption(run, (), NO_DAY.format(problems=texts))

    def _change(self, r: _Ready, lost_on: date, session_id: int) -> AdjustedSession:
        """The carry of the run of `lost_on` to the easy run `session_id`, after every check."""
        run = next((s for s in r.lost if s.on == lost_on), None)
        if run is None:
            raise DisruptionRefusedError(NOT_LOST)
        target = next((s for s in r.easy if s.id == session_id), None)
        problem = run_problem(run, (r.plan, *r.chain))
        if problem is None:
            problem = NOT_A_TARGET if target is None else _problem(r, run, target)
        if problem is not None or target is None:
            raise DisruptionRefusedError(problem or NOT_A_TARGET)
        return carry_change(run, target)


def _after(plan: Plan, change: AdjustedSession) -> Proposal:
    return written(Proposal(plan.weeks, plan.sessions, plan.lifts), (change,))


def _problem(r: _Ready, run: RunSession, target: RunSession) -> str | None:
    """Why the lost run cannot take the place of the easy run `target`: its day, or a guardrail
    failure that the carry adds. The plan held the run on its own day before the disruption, so
    the weekly template does not block that day, as for a move by hand."""
    problem = day_problem(r.plan, target, r.others, r.held)
    if problem is not None:
        return problem
    before = Proposal(r.plan.weeks, r.plan.sessions, r.plan.lifts)
    context = hand_context(r.context, (AdjustedSession(None, run),))
    failures = added_failures(before, _after(r.plan, carry_change(run, target)), context)
    if not failures:
        return None
    first = failures[0]
    week = "" if first.week is None else f" in week {first.week}"
    rule = first.guardrail.replace("_", " ")
    return CARRY_BREAKS.format(rule=rule, week=week, detail=first.detail)
