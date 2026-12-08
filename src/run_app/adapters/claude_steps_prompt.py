"""The schema and the prompts that ask Claude for the steps of planned hard sessions that have
none: the sessions of a plan from before steps.

Claude returns the steps of each numbered session, in the runner's unit. Code keeps everything
else of the session, sets the pace zones of the steps and checks them (ADR 3).
"""

from dataclasses import replace

from pydantic import BaseModel, ConfigDict, Field, JsonValue, ValidationError

from run_app.adapters.claude_prompt import (
    MAX_STEPS,
    STEPS_RULE,
    STEPS_SCHEMA,
    StepBody,
    steps_from,
)
from run_app.errors import InvalidProposalError
from run_app.models import DistanceUnit, RunSession, StepsRequest
from run_app.units import meters_per


def steps_schema(count: int) -> dict[str, JsonValue]:
    """The JSON schema of Claude's answer: the steps of each of `count` sessions, by number."""
    return {
        "type": "object",
        "additionalProperties": False,
        "required": ["sessions"],
        "properties": {
            "sessions": {
                "type": "array",
                "minItems": count,
                "maxItems": count,
                "items": {
                    "type": "object",
                    "additionalProperties": False,
                    "required": ["number", "steps"],
                    "properties": {
                        "number": {"type": "integer", "minimum": 1, "maximum": count},
                        "steps": {**STEPS_SCHEMA, "minItems": 1},
                    },
                },
            }
        },
    }


class _NumberedBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    number: int = Field(ge=1)
    steps: list[StepBody] = Field(min_length=1, max_length=MAX_STEPS)


class StepsAnswerBody(BaseModel):
    """Claude's answer, as `steps_schema` describes it."""

    model_config = ConfigDict(extra="forbid")

    sessions: list[_NumberedBody]


def parse_steps(data: object, request: StepsRequest) -> tuple[RunSession, ...]:
    """The sessions of the request, in order, each with its steps in meters."""
    try:
        body = StepsAnswerBody.model_validate(data)
    except ValidationError as error:
        raise InvalidProposalError(str(error)) from error
    count = len(request.sessions)
    numbers = sorted(item.number for item in body.sessions)
    if numbers != list(range(1, count + 1)):
        msg = f"Give the steps of each session from 1 to {count}, once each."
        raise InvalidProposalError(msg)
    steps = {item.number: steps_from(item.steps, request.unit) for item in body.sessions}
    return tuple(
        replace(session, steps=steps[number])
        for number, session in enumerate(request.sessions, start=1)
    )


def steps_system_prompt() -> str:
    """The coach's instructions for the steps of planned hard sessions."""
    return f"""You are a running coach. Each run below is a planned hard session of a runner's \
plan, with its type, distance and short description. Give the steps of each one, so that the \
runner knows what to run from start to finish. Keep what the description says: for "3 mi with \
1.5 mi at tempo", 1.5 mi of work. Do not change a run's distance, type or date.

Answer only with JSON that fits the schema: for each run, its number and its steps.

{STEPS_RULE}"""


def _distance(meters: float, unit: DistanceUnit) -> str:
    return f"{meters / meters_per(unit):.2f} {unit}"


def steps_user_prompt(request: StepsRequest) -> str:
    """The numbered sessions. A retry adds the failures of the previous answer."""
    lines = "\n".join(
        f"{number}. {s.on.strftime('%A')} {s.on}: {s.run_type} run, "
        f'{_distance(s.distance_m, request.unit)}, "{s.description}"'
        for number, s in enumerate(request.sessions, start=1)
    )
    prompt = f"Distances are in {request.unit}.\nRuns:\n{lines}"
    if not request.failures:
        return prompt
    failures = "".join(f"\n- {failure}" for failure in request.failures)
    return f"""{prompt}
Your previous answer failed these rules:{failures}
Return corrected steps."""
