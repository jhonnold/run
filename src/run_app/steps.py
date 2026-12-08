"""The steps of a hard session: their pace zones, their checks, and their fit to a new distance."""

from run_app.models import RunType

STEP_RUNS = frozenset({RunType.THRESHOLD, RunType.INTERVAL, RunType.REPETITION})
"""The run types that have steps: the hard sessions."""
