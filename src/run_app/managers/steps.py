"""Give steps to the planned hard sessions of the active plan that have none: the sessions of a
plan from before steps. It runs once at startup and does nothing when every one has steps."""

import logging
from collections.abc import Callable, Sequence
from datetime import date
from typing import Protocol

from run_app.errors import ClaudeNotLoggedInError, ClaudeUnavailableError, InvalidProposalError
from run_app.managers.plans import SettingsSource
from run_app.models import Plan, RunSession, SessionState, StepsRequest
from run_app.steps import STEP_RUNS, step_problem

logger = logging.getLogger(__name__)

MAX_STEPS_TRIES = 2
"""The most calls to Claude for the steps of the sessions (ADR 2)."""


class StepsProposer(Protocol):
    def propose_steps(self, request: StepsRequest) -> tuple[RunSession, ...]:
        """Ask Claude for the steps of the request's sessions, in order.

        Raise `InvalidProposalError` when the answer does not fit the schema,
        `ClaudeNotLoggedInError` when the CLI has no login, and `ClaudeUnavailableError` when
        Claude cannot answer.
        """
        ...


class StepsStore(Protocol):
    def active(self) -> Plan | None: ...

    def save_steps(self, plan_id: int, sessions: Sequence[RunSession]) -> int:
        """Store the steps of each run that is still as it was with no steps. Return how many
        runs took steps."""
        ...


class StepsManager:
    """Ask Claude, at most `MAX_STEPS_TRIES` times, for the steps of the planned hard sessions
    from today on that have none. Code checks the steps; a run whose steps fail keeps none."""

    def __init__(
        self,
        proposer: StepsProposer,
        plans: StepsStore,
        *,
        settings: SettingsSource,
        today: Callable[[], date],
    ) -> None:
        self._proposer = proposer
        self._plans = plans
        self._settings = settings
        self._today = today

    def fill(self) -> int:
        """Give steps to the sessions that need them. Return how many runs took steps."""
        plan = self._plans.active()
        if plan is None:
            return 0
        today = self._today()
        missing = tuple(
            s
            for s in plan.sessions
            if s.run_type in STEP_RUNS
            and not s.steps
            and s.state is SessionState.PLANNED
            and s.on >= today
            and s.id is not None
        )
        if not missing:
            return 0
        request = StepsRequest(missing, self._settings.units().distance)
        for _ in range(MAX_STEPS_TRIES):
            try:
                answer = self._proposer.propose_steps(request)
            except InvalidProposalError as error:
                request = StepsRequest(missing, request.unit, (str(error),))
                continue
            except (ClaudeNotLoggedInError, ClaudeUnavailableError):
                logger.exception("Claude could not give the steps of the hard sessions")
                return 0
            problems = tuple(
                f"Run {number}: {problem}"
                for number, s in enumerate(answer, start=1)
                if (problem := step_problem(s)) is not None
            )
            if not problems:
                return self._plans.save_steps(plan.id, answer)
            request = StepsRequest(missing, request.unit, problems)
        logger.warning("No steps for the hard sessions: %s", "; ".join(request.failures))
        return 0
