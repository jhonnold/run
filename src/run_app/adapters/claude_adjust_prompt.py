"""The schema and the prompts that ask Claude for an adjustment after a trigger.

Claude may only move the numbered sessions to another day of their own week, after today. It
names each session by its number, never by a database id, and gives a reason for the runner.
Code sets the dates, keeps the type, distance and exercises of each session, and checks the
result against the guardrails (ADR 3).
"""

from datetime import date, timedelta

from pydantic import BaseModel, ConfigDict, Field, JsonValue, ValidationError

from run_app.adapters.claude_prompt import distance_text, pace_text
from run_app.errors import InvalidProposalError
from run_app.guardrail_limits import HEAVY_LEG_SETS, MAX_HARD_DAYS_IN_A_ROW, TUNE_UP_EASY_DAYS
from run_app.models import (
    AdjustmentProposal,
    AdjustmentRequest,
    DistanceUnit,
    PlanSession,
    RepVerdict,
    RunSession,
    RunType,
    SessionCheck,
    SessionMove,
    TriggerKind,
    Weekday,
)
from run_app.plan import week_of
from run_app.units import METERS_PER_KM, meters_per

REASON_MAX = 300


def adjustment_schema(count: int) -> dict[str, JsonValue]:
    """The JSON schema of Claude's answer for `count` sessions that may move."""
    return {
        "type": "object",
        "additionalProperties": False,
        "required": ["moves", "reason"],
        "properties": {
            "moves": {
                "type": "array",
                "minItems": 1,
                "maxItems": count,
                "items": {
                    "type": "object",
                    "additionalProperties": False,
                    "required": ["session", "day"],
                    "properties": {
                        "session": {"type": "integer", "minimum": 1, "maximum": count},
                        "day": {"enum": [day.value for day in Weekday]},
                    },
                },
            },
            "reason": {"type": "string", "minLength": 1, "maxLength": REASON_MAX},
        },
    }


class MoveBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    session: int = Field(ge=1)
    day: Weekday


class AdjustmentBody(BaseModel):
    """Claude's answer, as `adjustment_schema` describes it."""

    model_config = ConfigDict(extra="forbid")

    moves: list[MoveBody] = Field(min_length=1)
    reason: str = Field(min_length=1, max_length=REASON_MAX)


def parse_adjustment(data: object, count: int) -> AdjustmentProposal:
    """Turn Claude's answer into the moves and the reason. Raise `InvalidProposalError` when it
    does not fit the schema for `count` sessions."""
    try:
        body = AdjustmentBody.model_validate(data)
    except ValidationError as error:
        raise InvalidProposalError(str(error)) from error
    for move in body.moves:
        if move.session > count:
            msg = f"Session {move.session} is not a number from the list."
            raise InvalidProposalError(msg)
    moves = tuple(SessionMove(move.session, move.day) for move in body.moves)
    return AdjustmentProposal(moves, body.reason)


def adjust_system_prompt() -> str:
    """The coach's instructions for an adjustment, with the rules that a move can break."""
    return f"""You are a running coach. A trigger fired on a runner's active plan: a missed or \
partial session, or a run far from its target. You adjust the plan by moving sessions.

Answer only with JSON that fits the schema: the moves and a reason. A move names a session by \
its number [n] from the list, and the weekday that it moves to.

You may move a session only to another day of its own week that is after today. Today is not \
allowed. A run may not land on a day that has another run, unless that run moves too. A session \
with no number stays where it is. The trigger's missed session may have a number: moving it to a \
later day of its week reschedules it. Move as few sessions as you need. Never change a session's \
type, distance, description or exercises, and never touch the skeleton of the plan: code keeps \
them. Do not set paces or dates: code sets the date from the week and the weekday, and the paces \
from the pace zones.

The plan after the moves must break no rule that it did not break before:
- Hard days: hard sessions on at most {MAX_HARD_DAYS_IN_A_ROW} day in a row. Threshold, interval \
and repetition runs are hard sessions. A long run is not.
- Tune-up race: no hard run in the {TUNE_UP_EASY_DAYS} day before a tune-up race.
- Heavy legs: no heavy legs lifting ({HEAVY_LEG_SETS} or more sets of legs exercises under load) \
on the day before a hard session or a long run.
- Run days: runs only on the run days of the weekly template.
- Lifting days: lifting sessions only on the lifting days of the weekly template, one a day at \
most.
- Long run day: the long run stays on the long run day.

Give a reason of 1 or 2 sentences for the runner."""


def _day(on: date) -> str:
    return f"{on.strftime('%A')} {on}"


def _name(session: RunSession) -> str:
    return "tune-up race" if session.run_type is RunType.RACE else f"{session.run_type} run"


def _seconds(s_per_km: float, unit: DistanceUnit) -> str:
    return f"{round(s_per_km * meters_per(unit) / METERS_PER_KM)} s/{unit}"


_SIDE = {RepVerdict.FAST: "faster than", RepVerdict.SLOW: "slower than", RepVerdict.IN_ZONE: "in"}


def _check_facts(session: RunSession, check: SessionCheck, unit: DistanceUnit) -> list[str]:
    """What code measured on the activity of the session, in the runner's unit."""
    facts: list[str] = []
    name = _name(session).capitalize()
    if check.partial and session.activity is not None:
        done = distance_text(session.activity.distance_m or 0, unit)
        facts.append(
            f"Partial {_name(session)}: {done} of {distance_text(session.distance_m, unit)}."
        )
    pace = check.pace
    if pace is not None:
        what = name if pace.basis == "average" else f"The reps of the {_name(session)}"
        off = (
            f"in the {pace.zone} zone"
            if pace.off_s_per_km == 0
            else f"{_seconds(pace.off_s_per_km, unit)} {_SIDE[pace.direction]} the {pace.zone} zone"
        )
        facts.append(
            f"{what} averaged {pace_text(pace.pace_s_per_km, unit)}, {off} "
            f"(limit {_seconds(pace.limit_s_per_km, unit)})."
        )
    heart = check.heart_rate
    if heart is not None:
        facts.append(
            f"Average heart rate {heart.average_bpm} bpm, {heart.over_bpm} over the top of heart "
            f"rate zone 2 ({heart.ceiling_bpm}; limit {heart.limit_bpm})."
        )
    return facts


def _trigger(request: AdjustmentRequest) -> str:
    trigger, unit = request.trigger, request.unit
    session = trigger.session
    if trigger.kind is TriggerKind.MISSED or trigger.check is None:
        what = f"Missed {_name(session)}, {distance_text(session.distance_m, unit)}"
        return f"Trigger: {what}, on {_day(session.on)}."
    facts = " ".join(_check_facts(session, trigger.check, unit))
    return f"Trigger: {_name(session)} on {_day(session.on)}. {facts}"


def _line(session: PlanSession, number: int | None, request: AdjustmentRequest) -> str:
    """One session, with no database id: its number when it may move, date, week, type,
    distance, description and state."""
    mark = "" if number is None else f"[{number}] "
    week = week_of(request.plan.starts_on, session.on)
    if isinstance(session, RunSession):
        what = f"{_name(session)}, {distance_text(session.distance_m, request.unit)}"
    else:
        what = "lifting session"
    text = f' "{session.description}"' if session.description else ""
    return f"- {mark}{_day(session.on)} (week {week}): {what}{text}, {session.state}"


def _sessions(request: AdjustmentRequest) -> str:
    """The sessions from the week of the trigger's session to the last week, by date."""
    trigger_on = request.trigger.session.on
    since = trigger_on - timedelta(days=trigger_on.weekday())
    sessions: list[PlanSession] = [*request.plan.sessions, *request.plan.lifts]
    shown = sorted((s for s in sessions if s.on >= since), key=lambda s: s.on)

    def number(session: PlanSession) -> int | None:
        return next((n for n, m in enumerate(request.movable, 1) if m == session), None)

    return "\n".join(_line(s, number(s), request) for s in shown)


def _days(days: frozenset[Weekday]) -> str:
    return ", ".join(day.capitalize() for day in Weekday if day in days) or "none"


def _answer(proposal: AdjustmentProposal) -> str:
    """The proposal as Claude would return it."""
    moves = [MoveBody(session=m.index, day=m.day) for m in proposal.moves]
    return AdjustmentBody(moves=moves, reason=proposal.reason).model_dump_json()


def adjust_user_prompt(request: AdjustmentRequest) -> str:
    """Today, the trigger's facts, the weekly template and the sessions, with a number on each
    session that may move. A retry adds the previous moves and their failures."""
    template = request.template
    unit = "miles" if request.unit == DistanceUnit.MILES else "kilometers"
    prompt = f"""Today: {_day(request.today)}.
{_trigger(request)}
Weekly template: run days {_days(template.run_days)}; long run on \
{template.long_run_day.capitalize()}; lifting days {_days(template.lifting_days)}.
Distances are in {unit}.
Sessions by date; [n] marks a session that may move:
{_sessions(request)}"""
    if request.previous is None and not request.failures:
        return prompt
    previous = (
        "" if request.previous is None else f"\n\nYour previous moves:\n{_answer(request.previous)}"
    )
    failures = "".join(
        f"\n- {f.guardrail}{'' if f.week is None else f' (week {f.week})'}: {f.detail}"
        for f in request.failures
    )
    return f"""{prompt}{previous}
Your previous answer failed these rules:{failures}
Return corrected moves."""
