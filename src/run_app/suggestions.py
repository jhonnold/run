"""A suggestion: an easier session in place of tomorrow's hard session, which code offers when
health signals are poor. It is pure. Code makes the change, never Claude, and no health value
leaves the app."""

from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import date, timedelta
from math import floor
from typing import Literal

from run_app.disruptions import eased_until, inside
from run_app.guardrails import HARD_RUNS
from run_app.health_signals import HealthSignal, HealthValue, NormalRange, normal_range
from run_app.models import (
    Disruption,
    DistanceUnit,
    Niggle,
    Plan,
    RunSession,
    SessionEdit,
    SessionState,
)
from run_app.niggles import NIGGLE_RUN, severe
from run_app.trigger_limits import SUGGESTION_DAYS, SUGGESTION_SHORTER_SHARE
from run_app.units import meters_per

OFF_SIDE: Mapping[HealthSignal, Literal["low", "high"]] = {
    HealthSignal.HRV: "low",
    HealthSignal.RESTING_HR: "high",
}
"""The signals that cause a suggestion, and the side of the normal range that is poor."""
_NAMES = {HealthSignal.HRV: ("HRV", "ms"), HealthSignal.RESTING_HR: ("Resting heart rate", "bpm")}


@dataclass(frozen=True)
class HealthCause:
    """A signal that was off its normal range, on its poor side, on each of the days, oldest
    first."""

    signal: HealthSignal
    values: tuple[HealthValue, ...]
    normal_range: NormalRange


def _off(value: float, bounds: NormalRange, side: Literal["low", "high"]) -> bool:
    """Strictly outside the range on the poor side: a value on a bound is in it."""
    return value < bounds.low if side == "low" else value > bounds.high


def causes(values: Sequence[HealthValue], today: date) -> tuple[HealthCause, ...]:
    """The signals of `OFF_SIDE` that were off their normal range on each of the
    `SUGGESTION_DAYS` days that end today. A day with no value, or a signal with no normal range,
    causes nothing."""
    days = [today - timedelta(days=n) for n in reversed(range(SUGGESTION_DAYS))]
    found: list[HealthCause] = []
    for signal, side in OFF_SIDE.items():
        by_day = {v.day: v.value for v in values if v.signal is signal}
        bounds = normal_range(by_day, today)
        if bounds is None or any(day not in by_day for day in days):
            continue
        if all(_off(by_day[day], bounds, side) for day in days):
            off = tuple(HealthValue(day, signal, by_day[day]) for day in days)
            found.append(HealthCause(signal, off, bounds))
    return tuple(found)


def target(
    plan: Plan,
    today: date,
    held: Collection[int],
    disruptions: Sequence[Disruption],
    niggles: Sequence[Niggle] = (),
) -> RunSession | None:
    """Tomorrow's hard session, planned, with no link and held by no waiting row. None on a day
    that a disruption rules or that a sick entry or its ramp eases, in the week of the goal
    event, and when an open niggle rules out each hard session or already eased this one.
    `disruptions` and `niggles` are as the plan's readers see them: an open sick entry ends
    today, and each open niggle starts today at the latest."""
    tomorrow = today + timedelta(days=1)
    if any(inside(replace(d, ends_on=eased_until(d)), tomorrow) for d in disruptions):
        return None
    if severe(niggles):
        return None
    event = plan.event
    if event is not None and _monday(event.run_on) == _monday(tomorrow):
        return None
    return next(
        (
            s
            for s in plan.sessions
            if s.on == tomorrow
            and s.run_type in HARD_RUNS
            and s.state is SessionState.PLANNED
            and s.activity is None
            and s.id is not None
            and s.id not in held
            and not (niggles and s.description == NIGGLE_RUN)
        ),
        None,
    )


def _monday(on: date) -> date:
    return on - timedelta(days=on.weekday())


def candidates(session: RunSession, unit: DistanceUnit) -> tuple[SessionEdit, ...]:
    """The changes to try, in order, for the session as session 1: an easy run of the same
    distance, then the same run `SUGGESTION_SHORTER_SHARE` of its distance, down to the tenth
    of the unit, when that is at least 1 unit."""
    per = meters_per(unit)
    easy = SessionEdit(1, session.distance_m, easy=True)
    tenths = floor(round(session.distance_m / per * SUGGESTION_SHORTER_SHARE * 10, 6))
    if tenths < 10:  # noqa: PLR2004 - 1 unit, in tenths
        return (easy,)
    return (easy, SessionEdit(1, tenths / 10 * per))


def suggestion_key(session: RunSession) -> str:
    """The key of the one suggestion of a session, by its id: a dismissed, accepted or expired
    suggestion never comes again for it, after a move by hand too."""
    return f"health:session:{session.id}"


def _listed(items: Sequence[str]) -> str:
    return items[0] if len(items) == 1 else f"{', '.join(items[:-1])} and {items[-1]}"


def _cause_text(cause: HealthCause) -> str:
    name, unit = _NAMES[cause.signal]
    values = _listed([f"{v.value:.0f}" for v in cause.values])
    days = _listed([f"{v.day:%b} {v.day.day}" for v in cause.values])
    side = "under" if OFF_SIDE[cause.signal] == "low" else "over"
    bounds = cause.normal_range
    return (
        f"{name} was {values} {unit} on {days}, {side} its normal range of "
        f"{bounds.low:.0f} to {bounds.high:.0f} {unit}."
    )


def suggestion_reason(found: Sequence[HealthCause], session: RunSession, *, easy: bool) -> str:
    """The reason of a suggestion: each signal with its values, days and normal range, then the
    change. It is the only place that keeps the values of a suggestion."""
    run = f"the {session.run_type.value} run"
    share = round((1 - SUGGESTION_SHORTER_SHARE) * 100)
    change = f"an easy run in place of {run}" if easy else f"{run} {share}% shorter"
    return " ".join([*(_cause_text(c) for c in found), f"Suggested: {change}."])
