"""The schema and the prompts that ask Claude to rebuild one lifting session for an equipment
profile.

Claude returns a description and the exercises, with loads in the runner's weight unit. Code keeps
the date, converts the loads to kilograms, and decides heavy legs and the length of the session
from its exercises (ADR 3).
"""

from dataclasses import replace

from pydantic import BaseModel, ConfigDict, Field, JsonValue, ValidationError

from run_app.adapters.claude_prompt import (
    DESCRIPTION_MAX,
    LIFT_EXERCISES_SCHEMA,
    MAX_EXERCISES,
    REST_TIMER_RULE,
    LiftExerciseBody,
    lift_exercise_body,
    rest_timers_text,
)
from run_app.errors import InvalidProposalError
from run_app.guardrail_limits import HEAVY_LEG_SETS, MINUTES_PER_SET
from run_app.lifting import GEAR_NAMES
from run_app.models import EquipmentProfile, LiftExercise, LiftingSession, LiftRequest, WeightUnit
from run_app.units import kg_per

LIFT_SCHEMA: dict[str, JsonValue] = {
    "type": "object",
    "additionalProperties": False,
    "required": ["description", "exercises"],
    "properties": {
        "description": {"type": "string", "maxLength": DESCRIPTION_MAX},
        "exercises": LIFT_EXERCISES_SCHEMA,
    },
}
"""The JSON schema of Claude's answer. A guardrail checks the exercises against the profile."""

PROFILE_NAMES = {EquipmentProfile.HOME: "home gym", EquipmentProfile.GYM: "gym"}


class LiftAnswerBody(BaseModel):
    """Claude's answer, as `LIFT_SCHEMA` describes it."""

    model_config = ConfigDict(extra="forbid")

    description: str = Field(max_length=DESCRIPTION_MAX)
    exercises: list[LiftExerciseBody] = Field(min_length=1, max_length=MAX_EXERCISES)


def parse_lift(data: object, request: LiftRequest) -> LiftingSession:
    """Turn Claude's answer into the session of the request with the new exercises and profile.

    The date, id and state stay. Loads turn into kilograms.
    """
    try:
        body = LiftAnswerBody.model_validate(data)
    except ValidationError as error:
        raise InvalidProposalError(str(error)) from error
    kg = kg_per(request.weight)
    return replace(
        request.session,
        exercises=tuple(
            LiftExercise(e.exercise, e.sets, e.reps, e.load * kg, e.rest_s) for e in body.exercises
        ),
        description=body.description,
        profile=request.profile,
    )


def _answer(lift: LiftingSession, weight: WeightUnit) -> str:
    """The session as Claude would return it, in the runner's weight unit."""
    kg = kg_per(weight)
    return LiftAnswerBody(
        description=lift.description,
        exercises=[lift_exercise_body(e, kg) for e in lift.exercises],
    ).model_dump_json()


def lift_system_prompt() -> str:
    """The coach's instructions for one lifting session, with the values from code."""
    return f"""You are a running coach. You rebuild one lifting session of a runner's plan for \
the gear of an equipment profile.

Answer only with JSON that fits the schema: a short description and the exercises in order. Do \
not set the date: it stays.

Use only exercises of the exercise list: legs and core first, a small amount of upper body (at \
most a third of the sets). Give exactly the number of working sets that the runner asks for. The \
repetitions of a timed exercise are seconds. The load is per dumbbell, kettlebell or bar in the \
runner's weight unit, and 0 for body weight. Do not give minutes or heavy legs: code takes \
{MINUTES_PER_SET} min a set, and counts a lifting session with {HEAVY_LEG_SETS} or more sets of \
legs exercises under load as heavy legs. {REST_TIMER_RULE}"""


def lift_user_prompt(request: LiftRequest) -> str:
    """The session, the profile with its gear and exercises, and the limits. A retry adds the
    previous session and its failures."""
    lift = request.session
    gear = (
        f"a full commercial gym: {', '.join(GEAR_NAMES.values())}"
        if request.profile == EquipmentProfile.GYM
        else ", ".join(request.gear) or "none"
    )
    exercises = "; ".join(
        f"{e.key}: {e.name} ({e.group}{', timed' if e.timed else ''})" for e in request.exercises
    )
    heavy = (
        ""
        if request.heavy_legs
        else f"\nIt must not be heavy legs: fewer than {HEAVY_LEG_SETS} sets of legs exercises "
        "under load."
    )
    unit = "pounds" if request.weight == WeightUnit.POUNDS else "kilograms"
    prompt = f"""Lifting session: {lift.on.strftime("%A")} {lift.on}, \
{PROFILE_NAMES[request.profile]} profile.
Gear: {gear}.
Exercise list: {exercises or "none"}.
Give exactly {request.sets} working sets.{heavy}
It lasts at most {request.max_session_min} min.
Loads are in {unit}.
{rest_timers_text(request.rest_timers)}
The session now, for the {PROFILE_NAMES[lift.profile]} profile:
{_answer(lift, request.weight)}"""
    if request.previous is None and not request.failures:
        return prompt
    previous = (
        ""
        if request.previous is None
        else f"\n\nYour previous session:\n{_answer(request.previous, request.weight)}"
    )
    failures = "".join(f"\n- {f.guardrail}: {f.detail}" for f in request.failures)
    return f"""{prompt}{previous}
Your previous answer failed these rules:{failures}
Return a corrected session."""
