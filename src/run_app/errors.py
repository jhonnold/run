from collections.abc import Sequence

from run_app.models import GuardrailFailure, MoveProblem, UndoProblem


class DatabaseUnavailableError(Exception):
    """The database could not be read."""


class GarminKeyRejectedError(Exception):
    """Garmin did not accept the Personal API key."""

    def __init__(self, status_code: int) -> None:
        super().__init__(f"Garmin rejected the key with status {status_code}")
        self.status_code = status_code


class GarminUnavailableError(Exception):
    """Garmin could not be reached or did not answer as expected."""


class GarminRequestRefusedError(GarminUnavailableError):
    """Garmin refused a request for another reason than the key, for example its date range."""

    def __init__(self, status_code: int) -> None:
        super().__init__(f"Garmin refused the request with status {status_code}")
        self.status_code = status_code


class ExpiryDateInPastError(Exception):
    """The expiry date of a key is before today."""


class GarminNotConnectedError(Exception):
    """No Garmin key is stored."""


class SyncInProgressError(Exception):
    """A Garmin sync is already running."""


class ActivityNotFoundError(Exception):
    """No activity has the Garmin id."""


class BestEffortNotFoundError(Exception):
    """The run has no best effort over the distance."""


class LapMatchingError(Exception):
    """The laps of the activity cannot be matched by hand: it has no steps to match, or the
    matching does not give each lap a step in order."""


class InvalidWeeklyTemplateError(Exception):
    """A weekly template breaks a rule. The message says which one, for the runner."""


class InvalidHomeGymError(Exception):
    """The home gym breaks a rule. The message says which one, for the runner."""


class InvalidBaselineError(Exception):
    """The baseline breaks a rule. The message says which one, for the runner."""


class InvalidTargetError(Exception):
    """A weekly volume target is out of its limits. The message says which, for the runner."""


class InvalidResultError(Exception):
    """A result breaks a rule. The message says which one, for the runner."""


class InvalidProposalError(Exception):
    """Claude's answer does not fit the proposal schema. The message says why."""


class ClaudeUnavailableError(Exception):
    """The Claude CLI could not be run or did not answer. The message says why."""


class ClaudeNotLoggedInError(Exception):
    """The Claude CLI on the host has no login."""


class InvalidEventError(Exception):
    """A goal event breaks a rule. The message says which one, for the runner."""


class MissingPlanInputError(Exception):
    """A plan build needs an input that the runner has not given. The message says which one."""


class BuildInProgressError(Exception):
    """A plan build is already running."""


class PlanNotFoundError(Exception):
    """No plan has the id."""


class SessionNotFoundError(Exception):
    """No session of the plan, run or lift, has the id."""


class LiftNotChangeableError(Exception):
    """The lifting session cannot change now. The message says why, for the runner."""


class InvalidHandMarkError(Exception):
    """A hand mark breaks a rule. The message says which one, for the runner."""


class PlanNotPendingError(Exception):
    """The plan is not waiting for approval: it is active, replaced or rejected."""


class PlanPendingError(Exception):
    """A new plan waits for approval, so no other plan can be built."""


class GuardrailsFailedError(Exception):
    """The plan breaks the guardrails. The message gives each failure, for the runner."""

    def __init__(self, failures: Sequence[GuardrailFailure]) -> None:
        details = " ".join(failure.detail for failure in failures)
        super().__init__(f"The plan breaks the guardrails now. {details}")
        self.failures = tuple(failures)


class LiftRebuildFailedError(Exception):
    """No rebuilt lifting session passed. The message gives the failures of the last try."""

    def __init__(self, tries: int, failures: Sequence[GuardrailFailure]) -> None:
        details = " ".join(failure.detail for failure in failures)
        super().__init__(
            f"No valid lifting session after {tries} tries. The exercises stay as they were. "
            f"{details}"
        )
        self.failures = tuple(failures)


class LinkNotChangeableError(Exception):
    """The link of the activity cannot change as asked. The message says why, for the runner."""


class HevyKeyRejectedError(Exception):
    """Hevy did not accept the API key."""

    def __init__(self, status_code: int) -> None:
        super().__init__(f"Hevy rejected the key with status {status_code}")
        self.status_code = status_code


class HevyNotProError(Exception):
    """The Hevy account of the key has no Hevy Pro, which the API needs."""


class HevyRateLimitedError(Exception):
    """Hevy refused a request because a rate limit was reached (429)."""


class HevyRequestRejectedError(Exception):
    """Hevy refused a request, for example a routine it cannot read or over a limit."""

    def __init__(self, status_code: int) -> None:
        super().__init__(f"Hevy refused the request with status {status_code}")
        self.status_code = status_code


class HevyNotFoundError(Exception):
    """Hevy has no such record for the account, for example a routine deleted in Hevy."""


class HevyUnavailableError(Exception):
    """Hevy could not be reached or did not answer as expected."""


class HevyUnknownEventError(HevyUnavailableError):
    """Hevy sent a workout event of a type the app does not know. A read fails on it, so a wrong
    name never reads as no workouts."""

    def __init__(self, event_type: str) -> None:
        super().__init__(f"Hevy sent a workout event of the type {event_type!r}")
        self.event_type = event_type


class PlanChangedError(Exception):
    """The plan changed while Claude answered: it is no longer the active plan, or a session to
    move is linked, marked, not planned or on another date now. Nothing was written."""


class AdjustmentNotFoundError(Exception):
    """No adjustment has the id."""


class NextWeekNotFoundError(Exception):
    """No next week proposal has the id."""


class NextWeekNotWaitingError(Exception):
    """The next week proposal was approved, declined or expired."""


class AdjustmentNotWaitingError(Exception):
    """The adjustment does not wait for approval any more: it was approved, rejected or ended."""

    def __init__(self) -> None:
        super().__init__("This proposal no longer waits.")


class ProposalNotAppliedError(Exception):
    """Approve applied nothing. The message is the plain sentence for the runner."""


class InvalidNoteError(Exception):
    """The runner's note with a reject is longer than the limit."""


class InvalidUndoError(Exception):
    """The undo puts nothing back. `problem` says why."""

    def __init__(self, problem: UndoProblem) -> None:
        super().__init__(problem.value)
        self.problem = problem


class AdjustmentNotUndoableError(Exception):
    """The adjustment cannot be undone: it is not applied or approved, it is an undo, or it does
    not keep each session before and after."""

    def __init__(self) -> None:
        super().__init__("This adjustment cannot be undone.")


class UndoRefusedError(Exception):
    """The undo changed nothing. The message is the plain sentence for the runner."""


class RequestRunningError(Exception):
    """A request of the runner already runs: one runs at a time."""


class AdjustmentNotRunningError(Exception):
    """The adjustment does not run any more, for example a request that the runner cancelled.
    Nothing was written."""


class InvalidRequestError(Exception):
    """The runner's request is blank or longer than the limit. It never holds the text."""


class RequestRefusedError(Exception):
    """The app refuses the runner's request now, with no row and no call to Claude. The message
    is the plain sentence for the runner, and never holds the request."""


class InvalidMoveError(Exception):
    """The session cannot move by hand to the day. `problem` says why."""

    def __init__(self, problem: MoveProblem) -> None:
        super().__init__(problem.value)
        self.problem = problem


class HandMoveRefusedError(Exception):
    """The move by hand changed nothing. The message is the plain sentence for the runner."""


class MoveBreaksGuardrailError(HandMoveRefusedError):
    """The move by hand only breaks guardrails, so the runner can confirm it and force it."""


class InvalidDisruptionError(Exception):
    """The disruption cannot be saved. The message is the plain sentence for the runner."""


class DisruptionNotFoundError(Exception):
    """No disruption has the id."""


class DisruptionRefusedError(Exception):
    """The app refuses to save the disruption now, and nothing changed. The message is the plain
    sentence for the runner."""


class DisruptionOverlapError(InvalidDisruptionError):
    """The range overlaps another disruption: a conflict with a stored one, not a bad draft."""


class HevyBusyError(Exception):
    """A Hevy send or read held the Hevy lock longer than a request waits for it."""


class HevyUnreachableError(HevyUnavailableError):
    """Hevy did not answer in time, or the connection failed. A send run ends at it; a server
    error or a body of another shape fails only its item."""


class HevySendRefusedError(Exception):
    """The routine of the lifting session is not sent again, and nothing changed. The message is
    the plain sentence for the runner."""


class HevyWorkoutNotFoundError(Exception):
    """No Hevy workout of the active plan has the id: it is not stored, or it is deleted."""


class InvalidNiggleError(Exception):
    """The niggle cannot be saved. The message is the plain sentence for the runner."""


class NiggleNotFoundError(Exception):
    """No niggle has the id."""


class NiggleRefusedError(Exception):
    """The app refuses to save the niggle now, and nothing changed. The message is the plain
    sentence for the runner."""
