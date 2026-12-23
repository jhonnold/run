from collections.abc import Mapping
from dataclasses import replace
from typing import Protocol

from run_app.disruptions import inside, originals
from run_app.models import Adjustment, Disruption, DisruptionMode, Plan, Plans, RunSession


class RuleRowSource(Protocol):
    def disruptions(self) -> tuple[Disruption, ...]:
        """Every disruption, by start date."""
        ...

    def rule_rows(self, disruption_id: int) -> tuple[Adjustment, ...]:
        """The applied log rows of its rule changes."""
        ...


class PlanGetter(Protocol):
    def get(self, plan_id: int) -> Plan | None: ...


class OriginalSource(Protocol):
    def of(self, plan: Plan) -> Mapping[int, RunSession]:
        """The original of each run of the plan that a disruption changed, by the run's id."""
        ...


class _NoOriginals:
    def of(self, plan: Plan) -> Mapping[int, RunSession]:
        del plan
        return {}


NO_ORIGINALS: OriginalSource = _NoOriginals()
"""The source of a manager that is given no originals."""

BY_HAND = frozenset({DisruptionMode.REDUCED, DisruptionMode.OFF})
"""The modes that the runner adds, edits and deletes on the Disruptions page."""


class OriginalRuns:
    """The runs of a plan as they were before a disruption, from the rule rows of the log. A sick
    entry skips a run, which keeps its content, and its ramp has no original."""

    def __init__(self, rows: RuleRowSource, plans: PlanGetter) -> None:
        self._rows = rows
        self._plans = plans

    def of(self, plan: Plan) -> Mapping[int, RunSession]:
        days = [s.on for s in plan.sessions]
        rows = [
            row
            for d in self._rows.disruptions()
            if d.mode in BY_HAND and any(inside(d, on) for on in days)
            for row in self._rows.rule_rows(d.id or 0)
        ]
        if not rows:
            return {}
        return originals(plan, rows, rolled_from={p.id for p in rolled_chain(plan, self._plans)})


def rolled_chain(plan: Plan, plans: PlanGetter) -> tuple[Plan, ...]:
    """The plans that the plan rolled from, one weekly roll after another, the newest first. A
    rebuild or a recovery block ends the chain: its sessions are new."""
    chain: list[Plan] = []
    at = plan.rolled_from_id
    while at is not None and at not in {p.id for p in chain}:
        older = plans.get(at)
        if older is None:
            break
        chain.append(older)
        at = older.rolled_from_id
    return tuple(chain)


def with_originals(plans: Plans, source: OriginalSource) -> Plans:
    """The plans with the originals of the active one. A new plan that waits has none: its build
    applied the rules, so no log row holds its runs from before."""
    return plans if plans.active is None else replace(plans, originals=source.of(plans.active))
