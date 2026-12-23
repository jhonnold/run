"""A carried run: a long run or hard session that a disruption took, which the runner puts in
place of an easy run just after it. It is pure."""

from collections.abc import Sequence

from run_app.guardrails import HARD_RUNS
from run_app.models import Adjustment, RunSession, RunType

KEY_RUNS = HARD_RUNS | {RunType.LONG}
"""The run types that a runner can carry: a long run and a hard session."""


def lost_runs(rule_rows: Sequence[Adjustment]) -> tuple[RunSession, ...]:
    """The long runs and hard sessions that the rule changes of a disruption skipped or made
    easy, as they were before the rules, by date."""
    runs = (
        c.before
        for row in rule_rows
        for c in row.changes
        if isinstance(c.before, RunSession) and c.before.run_type in KEY_RUNS
    )
    return tuple(sorted(runs, key=lambda s: s.on))
