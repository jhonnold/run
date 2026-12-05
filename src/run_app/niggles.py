"""What an open niggle does to the sessions from today on, by rule with no approval and no Claude
call, and whether a niggle can be saved. The skeleton, races, done sessions and mobility stay."""

from collections.abc import Sequence
from dataclasses import replace
from datetime import date, timedelta

from run_app.errors import InvalidNiggleError
from run_app.guardrail_limits import (
    NIGGLE_BACKDATE_DAYS,
    NIGGLE_EXERCISES,
    NIGGLE_HARD_SEVERITY,
    NIGGLE_LONG_RUN_MAX_MIN,
    NIGGLE_SEVERE_RUN_MAX_MIN,
    NIGGLE_SEVERITY_MAX,
)
from run_app.lifting import exercise_name
from run_app.models import BodyPart, ExerciseKey, Niggle, Side

SEVERITY = f"Pick a severity from 1 to {NIGGLE_SEVERITY_MAX}."
FUTURE_START = "Pick a start date up to today."
OLD_START = f"Pick a start date in the last {NIGGLE_BACKDATE_DAYS} days."
OPEN = "Your {name} niggle is open since {on}. Update its severity instead."
RESOLVED = "This niggle is resolved. It can no longer change."

_PARTS = {BodyPart.ACHILLES: "Achilles"}


def name(niggle: Niggle) -> str:
    """ "Left Achilles", "Right knee" or "Back (both sides)"."""
    text = _name(niggle)
    return text[0].upper() + text[1:]


def _name(niggle: Niggle) -> str:
    part = _PARTS.get(niggle.body_part, niggle.body_part.value)
    return f"{part} (both sides)" if niggle.side is Side.BOTH else f"{niggle.side} {part}"


def check_niggle(
    draft: Niggle, others: Sequence[Niggle], today: date, *, editing: Niggle | None = None
) -> Niggle:
    """The draft, checked. `others` holds the stored niggles, and `editing` the stored niggle
    whose severity the draft changes: its start date stays. Raise `InvalidNiggleError` with the
    sentence of the first problem."""
    if editing is not None and editing.resolved_on is not None:
        raise InvalidNiggleError(RESOLVED)
    if not 1 <= draft.severity <= NIGGLE_SEVERITY_MAX:
        raise InvalidNiggleError(SEVERITY)
    if editing is not None:
        return replace(editing, severity=draft.severity)
    if draft.starts_on > today:
        raise InvalidNiggleError(FUTURE_START)
    if draft.starts_on < today - timedelta(days=NIGGLE_BACKDATE_DAYS):
        raise InvalidNiggleError(OLD_START)
    same = next(
        (
            o
            for o in others
            if o.resolved_on is None and (o.body_part, o.side) == (draft.body_part, draft.side)
        ),
        None,
    )
    if same is not None:
        on = f"{same.starts_on:%b} {same.starts_on.day}"
        raise InvalidNiggleError(OPEN.format(name=_name(same), on=on))
    return replace(draft, id=None, resolved_on=None)


def banned(niggles: Sequence[Niggle]) -> frozenset[ExerciseKey]:
    """The lifting exercises that the niggles rule out: those that load each body part."""
    return frozenset(e for n in niggles for e in NIGGLE_EXERCISES[n.body_part])


def severe(niggles: Sequence[Niggle]) -> bool:
    """Whether a niggle is at `NIGGLE_HARD_SEVERITY` or more: no hard session, and short runs."""
    return any(n.severity >= NIGGLE_HARD_SEVERITY for n in niggles)


def limit_lines(niggles: Sequence[Niggle]) -> tuple[str, ...]:
    """The limits of the niggles together, one line each, for the form, the page and the log.
    None with no niggle."""
    if not niggles:
        return ()
    lines = ["No hills and no strides"]
    if severe(niggles):
        lines += ["No hard session", f"Each run at most {NIGGLE_SEVERE_RUN_MAX_MIN} min"]
    else:
        lines.append(f"Long run at most {NIGGLE_LONG_RUN_MAX_MIN} min")
    out = sorted(banned(niggles), key=list(ExerciseKey).index)
    if out:
        lines.append("No " + ", ".join(exercise_name(e) for e in out))
    return tuple(lines)
