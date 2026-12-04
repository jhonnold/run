"""The proposal schema and the prompts that ask Claude for an event plan.

Claude returns weeks and weekdays, with distances in the runner's unit. Code sets the dates and
the pace zone of each session (ADR 3).
"""

from datetime import date, timedelta

from pydantic import BaseModel, ConfigDict, Field, JsonValue, ValidationError

from run_app.errors import InvalidProposalError
from run_app.guardrail_limits import (
    LONG_RUN_MATCH,
    LONG_RUN_SHARE_MAX,
    REDUCED_RUN_MAX_MIN,
    TAPER_WEEK_MAX,
    TAPER_WEEKS,
    VOLUME_MATCH,
    WEEKLY_INCREASE_MAX,
    taper_weeks,
)
from run_app.models import (
    DistanceUnit,
    Phase,
    Proposal,
    ProposalRequest,
    RunSession,
    RunType,
    SkeletonWeek,
    Weekday,
)
from run_app.plan import DETAIL_WEEKS, MAX_PLAN_WEEKS, ZONE_OF, week_count, week_of
from run_app.units import METERS_PER_KM, meters_per

DETAIL_WEEK_NUMBERS: list[JsonValue] = list(range(1, DETAIL_WEEKS + 1))
DESCRIPTION_MAX = 60

_POSITIVE: dict[str, JsonValue] = {"type": "number", "exclusiveMinimum": 0}

PROPOSAL_SCHEMA: dict[str, JsonValue] = {
    "type": "object",
    "additionalProperties": False,
    "required": ["weeks", "sessions"],
    "properties": {
        "weeks": {
            "type": "array",
            "items": {
                "type": "object",
                "additionalProperties": False,
                "required": ["week", "phase", "volume", "long_run"],
                "properties": {
                    "week": {"type": "integer", "minimum": 1, "maximum": MAX_PLAN_WEEKS},
                    "phase": {"enum": [phase.value for phase in Phase]},
                    "volume": _POSITIVE,
                    "long_run": _POSITIVE,
                },
            },
        },
        "sessions": {
            "type": "array",
            "items": {
                "type": "object",
                "additionalProperties": False,
                "required": ["week", "weekday", "run_type", "distance", "description"],
                "properties": {
                    "week": {"enum": DETAIL_WEEK_NUMBERS},
                    "weekday": {"enum": [weekday.value for weekday in Weekday]},
                    "run_type": {"enum": [run_type.value for run_type in RunType]},
                    "distance": _POSITIVE,
                    "description": {"type": "string", "maxLength": DESCRIPTION_MAX},
                },
            },
        },
    },
}
"""The JSON schema of Claude's answer. Distances are in the runner's unit."""


class WeekBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    week: int = Field(ge=1, le=MAX_PLAN_WEEKS)
    phase: Phase
    volume: float = Field(gt=0)
    long_run: float = Field(gt=0)


class SessionBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    week: int = Field(ge=1, le=DETAIL_WEEKS)
    weekday: Weekday
    run_type: RunType
    distance: float = Field(gt=0)
    description: str = Field(max_length=DESCRIPTION_MAX)


class ProposalBody(BaseModel):
    """Claude's answer, as `PROPOSAL_SCHEMA` describes it."""

    model_config = ConfigDict(extra="forbid")

    weeks: list[WeekBody]
    sessions: list[SessionBody]


def _monday(starts_on: date, week: int) -> date:
    return starts_on + timedelta(weeks=week - 1)


def parse_proposal(data: object, starts_on: date, unit: DistanceUnit) -> Proposal:
    """Turn Claude's answer into a proposal in meters, with dates and pace zones from code."""
    try:
        body = ProposalBody.model_validate(data)
    except ValidationError as error:
        raise InvalidProposalError(str(error)) from error
    meters = meters_per(unit)
    weeks = tuple(
        SkeletonWeek(
            w.week, _monday(starts_on, w.week), w.phase, w.volume * meters, w.long_run * meters
        )
        for w in body.weeks
    )
    sessions = tuple(
        RunSession(
            on=_monday(starts_on, s.week) + timedelta(days=list(Weekday).index(s.weekday)),
            run_type=s.run_type,
            distance_m=s.distance * meters,
            pace_zone=ZONE_OF[s.run_type],
            description=s.description,
        )
        for s in body.sessions
    )
    return Proposal(weeks, sessions)


def proposal_body(proposal: Proposal, starts_on: date, unit: DistanceUnit) -> ProposalBody:
    """The proposal as Claude returned it: weeks and weekdays, distances in the runner's unit."""
    meters = meters_per(unit)
    return ProposalBody(
        weeks=[
            WeekBody(
                week=w.number,
                phase=w.phase,
                volume=round(w.volume_m / meters, 2),
                long_run=round(w.long_run_m / meters, 2),
            )
            for w in proposal.weeks
        ],
        sessions=[
            SessionBody(
                week=week_of(starts_on, s.on),
                weekday=list(Weekday)[s.on.weekday()],
                run_type=s.run_type,
                distance=round(s.distance_m / meters, 2),
                description=s.description,
            )
            for s in proposal.sessions
        ],
    )


def _percent(share: float) -> str:
    return f"{share * 100:.0f}%"


def system_prompt() -> str:
    """The coach's instructions, with the rules and their values from `guardrail_limits`."""
    tapers = ", ".join(
        f"{weeks} weeks up to {most_m / 1000:.1f} km" for most_m, weeks in TAPER_WEEKS
    )
    return f"""You are a running coach. You plan the training of one runner for a goal event.

Answer only with JSON that fits the schema. Do not set paces or dates: code sets the pace zone \
of each run from its run type, and its date from its week and weekday.

Give a skeleton week for every week from 1 to the event week: its phase (base, build, peak or \
taper), its volume and its long run. Give run sessions for weeks 1 to {DETAIL_WEEKS} only, each \
with a short description such as "6 x 800 m". Distances are in the runner's unit.

The plan must pass every one of these rules:
- Weekly increase: a week's volume is at most +{_percent(WEEKLY_INCREASE_MAX)} over the highest \
earlier week. The baseline weekly volume counts as week 0.
- Long run share: the long run is at most {_percent(LONG_RUN_SHARE_MAX)} of its week's volume. \
The event week is exempt.
- Hard days: no hard sessions on consecutive days. Threshold, interval and repetition runs are \
hard sessions. A long run is not.
- Heavy legs: no heavy legs lifting on the day before a hard session or a long run.
- Taper: the last weeks, the event week included, have the phase taper ({tapers}). Each taper \
week is at most {_percent(TAPER_WEEK_MAX)} of the week before.
- Disruptions: no session in an off or sick disruption. In a reduced disruption, only easy runs \
of {REDUCED_RUN_MAX_MIN} min at most.
- Skeleton weeks: one skeleton week for each week from 1 to the event week.
- Detail window: sessions in weeks 1 to {DETAIL_WEEKS} only, and each of them has sessions.
- Run days: runs only on the run days of the weekly template.
- Long run day: each of weeks 1 to {DETAIL_WEEKS} has one long run, on the long run day.
- Session length: each run, at the slow end of its pace zone, lasts at most the maximum session \
length. The long run lasts at most the maximum long run length.
- Volume match: the sessions of a week add up to its volume, ±{_percent(VOLUME_MATCH)}. Its long \
run session is its skeleton long run, ±{_percent(LONG_RUN_MATCH)}.

The long run of the event week is the event itself."""


def _distance(meters: float, unit: DistanceUnit) -> str:
    return f"{meters / meters_per(unit):.1f} {unit}"


def _pace(s_per_km: float, unit: DistanceUnit) -> str:
    seconds = round(s_per_km * meters_per(unit) / METERS_PER_KM)
    return f"{seconds // 60}:{seconds % 60:02d} /{unit}"


def _duration(seconds: float) -> str:
    whole = round(seconds)
    return f"{whole // 3600}:{whole // 60 % 60:02d}:{whole % 60:02d}"


def _days(days: frozenset[Weekday]) -> str:
    return ", ".join(day.capitalize() for day in Weekday if day in days) or "none"


def user_prompt(request: ProposalRequest) -> str:
    """The runner's event, baseline, pace zones and weekly template. A retry adds the failures."""
    event, unit, baseline, template = (
        request.event,
        request.unit,
        request.baseline,
        request.template,
    )
    zones = ", ".join(
        f"{zone.name} (slow end {_pace(zone.slow_s_per_km, unit)})" for zone in request.zones.zones
    )
    prompt = f"""Goal event: {event.name}, {_distance(event.distance_m, unit)} on \
{event.run_on.strftime("%A")} {event.run_on}, goal time {_duration(event.goal_s)}.
Plan: starts on Monday {request.starts_on}, {request.weeks} weeks. Week \
{week_count(request.starts_on, event.run_on)} is the event week. The last \
{taper_weeks(event.distance_m)} weeks taper.
Baseline: {_distance(baseline.weekly_distance_m, unit)} per week, {baseline.runs_per_week:.1f} \
runs per week, longest run {_distance(baseline.longest_run_m, unit)}, easy pace \
{_pace(baseline.easy_pace_s_per_km, unit)}.
Pace zones: VDOT {request.zones.vdot:.1f}; {zones}. Code sets the paces.
Weekly template: run days {_days(template.run_days)}; long run on \
{template.long_run_day.capitalize()}; lifting days {_days(template.lifting_days)}; maximum \
session {template.max_session_min} min; maximum long run {template.max_long_run_min} min.
Distances are in {"miles" if unit == DistanceUnit.MILES else "kilometers"}.
Give the skeleton for weeks 1 to {request.weeks} and sessions for weeks 1 to {DETAIL_WEEKS} only."""
    if request.previous is None and not request.failures:
        return prompt
    previous = (
        ""
        if request.previous is None
        else "\n\nYour previous proposal:\n"
        + proposal_body(request.previous, request.starts_on, unit).model_dump_json()
    )
    failures = "".join(
        f"\n- {f.guardrail}{'' if f.week is None else f' (week {f.week})'}: {f.detail}"
        for f in request.failures
    )
    return f"""{prompt}{previous}
Your previous answer failed these rules:{failures}
Return a corrected full proposal."""
