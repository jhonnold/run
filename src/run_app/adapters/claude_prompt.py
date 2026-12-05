"""The proposal schemas and the prompts that ask Claude for an event plan or a maintenance plan.

Claude returns weeks and weekdays, with distances and loads in the runner's units. Code sets the
dates and the pace zone of each run, and decides heavy legs and the length of each lifting session
from its exercises (ADR 3).
"""

from collections.abc import Sequence
from datetime import date, timedelta

from pydantic import BaseModel, ConfigDict, Field, JsonValue, ValidationError, field_validator

from run_app.errors import InvalidProposalError
from run_app.guardrail_limits import (
    HEAVY_LEG_SETS,
    LIFTING_DROP_MAX,
    LIGHT_QUALITY_SHARE_MAX,
    LONG_RUN_MATCH,
    LONG_RUN_SHARE_MAX,
    MAINTENANCE_LIFTS,
    MINUTES_PER_SET,
    REDUCED_RUN_MAX_MIN,
    START_VOLUME_MIN,
    TAPER_WEEK_MAX,
    TAPER_WEEKS,
    TUNE_UP_EASY_DAYS,
    VOLUME_MATCH,
    WEEKLY_INCREASE_MAX,
    WEEKLY_TARGET_MATCH,
    taper_weeks,
    weekly_aims,
)
from run_app.models import (
    DistanceUnit,
    Event,
    ExerciseKey,
    LiftExercise,
    LiftingSession,
    Phase,
    Proposal,
    ProposalRequest,
    RunSession,
    RunType,
    SkeletonWeek,
    TuneUpRace,
    Weekday,
    WeightUnit,
)
from run_app.plan import (
    CLAUDE_RUN_TYPES,
    DETAIL_WEEKS,
    MAINTENANCE_WEEKS,
    MAX_PLAN_WEEKS,
    ZONE_OF,
    maintenance_weeks,
    week_count,
    week_of,
    window_end,
)
from run_app.units import METERS_PER_KM, kg_per, meters_per

DESCRIPTION_MAX = 60
MAX_LIFT_SETS = 60
MAX_SETS = 6
MAX_REPS = 120
MAX_LOAD = 500
"""The most load per dumbbell, kettlebell or bar, in the runner's unit (kg or lb)."""
MAX_EXERCISES = 8

_POSITIVE: dict[str, JsonValue] = {"type": "number", "exclusiveMinimum": 0}
_WEEKDAY: dict[str, JsonValue] = {"enum": [weekday.value for weekday in Weekday]}
_DESCRIPTION: dict[str, JsonValue] = {"type": "string", "maxLength": DESCRIPTION_MAX}

LIFT_EXERCISES_SCHEMA: dict[str, JsonValue] = {
    "type": "array",
    "minItems": 1,
    "maxItems": MAX_EXERCISES,
    "items": {
        "type": "object",
        "additionalProperties": False,
        "required": ["exercise", "sets", "reps", "load"],
        "properties": {
            "exercise": {"enum": [key.value for key in ExerciseKey]},
            "sets": {"type": "integer", "minimum": 1, "maximum": MAX_SETS},
            "reps": {"type": "integer", "minimum": 1, "maximum": MAX_REPS},
            "load": {"type": "number", "minimum": 0, "maximum": MAX_LOAD},
        },
    },
}
"""The exercises of a lifting session, in order. Loads are in the runner's weight unit."""


def _sessions_schema(weeks: list[JsonValue]) -> dict[str, JsonValue]:
    return {
        "type": "array",
        "items": {
            "type": "object",
            "additionalProperties": False,
            "required": ["week", "weekday", "run_type", "distance", "description"],
            "properties": {
                "week": {"enum": weeks},
                "weekday": _WEEKDAY,
                "run_type": {"enum": [run_type.value for run_type in CLAUDE_RUN_TYPES]},
                "distance": _POSITIVE,
                "description": _DESCRIPTION,
            },
        },
    }


def _lifts_schema(weeks: list[JsonValue]) -> dict[str, JsonValue]:
    return {
        "type": "array",
        "items": {
            "type": "object",
            "additionalProperties": False,
            "required": ["week", "weekday", "description", "exercises"],
            "properties": {
                "week": {"enum": weeks},
                "weekday": _WEEKDAY,
                "description": _DESCRIPTION,
                "exercises": LIFT_EXERCISES_SCHEMA,
            },
        },
    }


def event_schema(first_week: int, last_week: int = DETAIL_WEEKS) -> dict[str, JsonValue]:
    """The JSON schema of Claude's answer for an event plan: the skeleton weeks from
    `first_week`, and the sessions and lifts of the detail window from it to `last_week`.
    Distances and loads are in the runner's units.

    The exercise key may be any of the catalog: a guardrail checks the exercise list.
    """
    detail: list[JsonValue] = list(range(first_week, last_week + 1))
    none: dict[str, JsonValue] = {"type": "array", "maxItems": 0}
    return {
        "type": "object",
        "additionalProperties": False,
        "required": ["weeks", "sessions", "lifts"],
        "properties": {
            "weeks": {
                "type": "array",
                "items": {
                    "type": "object",
                    "additionalProperties": False,
                    "required": ["week", "phase", "volume", "long_run", "lift_sets"],
                    "properties": {
                        "week": {
                            "type": "integer",
                            "minimum": first_week,
                            "maximum": MAX_PLAN_WEEKS,
                        },
                        "phase": {"enum": [phase.value for phase in Phase]},
                        "volume": _POSITIVE,
                        "long_run": _POSITIVE,
                        "lift_sets": {"type": "integer", "minimum": 0, "maximum": MAX_LIFT_SETS},
                    },
                },
            },
            "sessions": _sessions_schema(detail) if detail else none,
            "lifts": _lifts_schema(detail) if detail else none,
        },
    }


PROPOSAL_SCHEMA = event_schema(1)
"""The schema of a new event plan."""


def maintenance_schema(first_week: int) -> dict[str, JsonValue]:
    """The JSON schema of Claude's answer for a maintenance plan: the sessions of the weeks from
    `first_week`, and no weeks. Code derives the weeks from the sessions."""
    weeks: list[JsonValue] = list(range(first_week, MAINTENANCE_WEEKS + 1))
    return {
        "type": "object",
        "additionalProperties": False,
        "required": ["sessions", "lifts"],
        "properties": {"sessions": _sessions_schema(weeks), "lifts": _lifts_schema(weeks)},
    }


class WeekBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    week: int = Field(ge=1, le=MAX_PLAN_WEEKS)
    phase: Phase
    volume: float = Field(gt=0)
    long_run: float = Field(gt=0)
    lift_sets: int = Field(ge=0, le=MAX_LIFT_SETS)


class SessionBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    week: int = Field(ge=1, le=MAX_PLAN_WEEKS)
    weekday: Weekday
    run_type: RunType
    distance: float = Field(gt=0)
    description: str = Field(max_length=DESCRIPTION_MAX)

    @field_validator("run_type")
    @classmethod
    def _not_a_race(cls, run_type: RunType) -> RunType:
        """Code places each tune-up race. Claude proposes none."""
        if run_type not in CLAUDE_RUN_TYPES:
            msg = "Code places each tune-up race: propose no race session."
            raise ValueError(msg)
        return run_type


class LiftExerciseBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    exercise: ExerciseKey
    sets: int = Field(ge=1, le=MAX_SETS)
    reps: int = Field(ge=1, le=MAX_REPS)
    load: float = Field(ge=0, le=MAX_LOAD, allow_inf_nan=False)


class LiftBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    week: int = Field(ge=1, le=MAX_PLAN_WEEKS)
    weekday: Weekday
    description: str = Field(max_length=DESCRIPTION_MAX)
    exercises: list[LiftExerciseBody] = Field(min_length=1, max_length=MAX_EXERCISES)


class ProposalBody(BaseModel):
    """Claude's answer, as `event_schema` describes it."""

    model_config = ConfigDict(extra="forbid")

    weeks: list[WeekBody]
    sessions: list[SessionBody]
    lifts: list[LiftBody]


class MaintenanceSessionBody(SessionBody):
    week: int = Field(ge=1, le=MAINTENANCE_WEEKS)


class MaintenanceLiftBody(LiftBody):
    week: int = Field(ge=1, le=MAINTENANCE_WEEKS)


class MaintenanceBody(BaseModel):
    """Claude's answer for a maintenance plan, as `maintenance_schema` describes it."""

    model_config = ConfigDict(extra="forbid")

    sessions: list[MaintenanceSessionBody]
    lifts: list[MaintenanceLiftBody]


def _monday(starts_on: date, week: int) -> date:
    return starts_on + timedelta(weeks=week - 1)


def _on(starts_on: date, week: int, weekday: Weekday) -> date:
    return _monday(starts_on, week) + timedelta(days=list(Weekday).index(weekday))


def parse_proposal(  # noqa: PLR0913 - the answer, the plan's values and its weeks by keyword
    data: object,
    starts_on: date,
    unit: DistanceUnit,
    weight: WeightUnit,
    first_week: int = 1,
    *,
    last_week: int = DETAIL_WEEKS,
) -> Proposal:
    """Turn Claude's answer into a proposal in meters and kilograms, with dates and pace zones
    from code. A rebuild has no week before `first_week`, and no session after `last_week`, the
    end of the detail window."""
    try:
        body = ProposalBody.model_validate(data)
    except ValidationError as error:
        raise InvalidProposalError(str(error)) from error
    if any(item.week < first_week for item in (*body.weeks, *body.sessions, *body.lifts)):
        msg = f"Weeks before week {first_week} have started: give weeks from week {first_week}."
        raise InvalidProposalError(msg)
    if any(item.week > last_week for item in (*body.sessions, *body.lifts)):
        msg = f"Only weeks to week {last_week} have sessions: give none after it."
        raise InvalidProposalError(msg)
    meters = meters_per(unit)
    weeks = tuple(
        SkeletonWeek(
            w.week,
            _monday(starts_on, w.week),
            w.phase,
            w.volume * meters,
            w.long_run * meters,
            lift_sets=w.lift_sets,
        )
        for w in body.weeks
    )
    return Proposal(
        weeks, _runs(body.sessions, starts_on, unit), _lifts(body.lifts, starts_on, weight)
    )


def parse_maintenance(data: object, request: ProposalRequest) -> Proposal:
    """Turn Claude's answer into the weeks of a maintenance plan from `request.first_week`, with
    week rows that code derives from the sessions."""
    try:
        body = MaintenanceBody.model_validate(data)
    except ValidationError as error:
        raise InvalidProposalError(str(error)) from error
    first = request.first_week
    if any(item.week < first for item in (*body.sessions, *body.lifts)):
        msg = f"Weeks before week {first} have started: give weeks {first} to {MAINTENANCE_WEEKS}."
        raise InvalidProposalError(msg)
    sessions = _runs(body.sessions, request.starts_on, request.unit)
    lifts = _lifts(body.lifts, request.starts_on, request.weight)
    numbers = range(first, MAINTENANCE_WEEKS + 1)
    return Proposal(maintenance_weeks(request.starts_on, numbers, sessions, lifts), sessions, lifts)


def _runs(
    bodies: Sequence[SessionBody], starts_on: date, unit: DistanceUnit
) -> tuple[RunSession, ...]:
    meters = meters_per(unit)
    return tuple(
        RunSession(
            on=_on(starts_on, s.week, s.weekday),
            run_type=s.run_type,
            distance_m=s.distance * meters,
            pace_zone=ZONE_OF[s.run_type],
            description=s.description,
        )
        for s in bodies
    )


def _lifts(
    bodies: Sequence[LiftBody], starts_on: date, weight: WeightUnit
) -> tuple[LiftingSession, ...]:
    kg = kg_per(weight)
    return tuple(
        LiftingSession(
            on=_on(starts_on, lift.week, lift.weekday),
            exercises=tuple(
                LiftExercise(e.exercise, e.sets, e.reps, e.load * kg) for e in lift.exercises
            ),
            description=lift.description,
        )
        for lift in bodies
    )


def proposal_body(
    proposal: Proposal, starts_on: date, unit: DistanceUnit, weight: WeightUnit
) -> ProposalBody:
    """The proposal as Claude returned it: weeks and weekdays, in the runner's units."""
    meters = meters_per(unit)
    return ProposalBody(
        weeks=[
            WeekBody(
                week=w.number,
                phase=w.phase,
                volume=round(w.volume_m / meters, 2),
                long_run=round(w.long_run_m / meters, 2),
                lift_sets=w.lift_sets,
            )
            for w in proposal.weeks
        ],
        sessions=_session_bodies(SessionBody, proposal, starts_on, unit),
        lifts=_lift_bodies(LiftBody, proposal, starts_on, weight),
    )


def maintenance_body(proposal: Proposal, request: ProposalRequest) -> MaintenanceBody:
    """The maintenance proposal as Claude returned it: sessions with weeks and weekdays."""
    return MaintenanceBody(
        sessions=_session_bodies(MaintenanceSessionBody, proposal, request.starts_on, request.unit),
        lifts=_lift_bodies(MaintenanceLiftBody, proposal, request.starts_on, request.weight),
    )


def _session_bodies[S: SessionBody](
    body: type[S], proposal: Proposal, starts_on: date, unit: DistanceUnit
) -> list[S]:
    meters = meters_per(unit)
    return [
        body(
            week=week_of(starts_on, s.on),
            weekday=list(Weekday)[s.on.weekday()],
            run_type=s.run_type,
            distance=round(s.distance_m / meters, 2),
            description=s.description,
        )
        for s in proposal.sessions
    ]


def _lift_bodies[L: LiftBody](
    body: type[L], proposal: Proposal, starts_on: date, weight: WeightUnit
) -> list[L]:
    kg = kg_per(weight)
    return [
        body(
            week=week_of(starts_on, lift.on),
            weekday=list(Weekday)[lift.on.weekday()],
            description=lift.description,
            exercises=[
                LiftExerciseBody(
                    exercise=e.exercise, sets=e.sets, reps=e.reps, load=round(e.load_kg / kg, 2)
                )
                for e in lift.exercises
            ],
        )
        for lift in proposal.lifts
    ]


def _percent(share: float) -> str:
    return f"{share * 100:.0f}%"


_JSON_ONLY = """\
Answer only with JSON that fits the schema. Do not set paces or dates: code sets the pace \
zone of each run from its run type, and its date from its week and weekday."""
_EXERCISE_LIST = f"""\
from the exercise list only: legs and core first, a small amount of upper body (at \
most a third of the sets). The repetitions of a timed exercise are seconds. The load is per \
dumbbell, kettlebell or bar in the runner's weight unit, and 0 for body weight. Do not give \
minutes or heavy legs: code takes {MINUTES_PER_SET} min a set, and counts a lifting session with \
{HEAVY_LEG_SETS} or more sets of legs exercises under load as heavy legs."""
_WEEKLY_INCREASE = f"""\
- Weekly increase: a week's volume is at most +{_percent(WEEKLY_INCREASE_MAX)} over the \
highest earlier week. The baseline weekly volume counts as week 0."""
_HARD_DAYS = """\
- Hard days: no hard sessions on consecutive days. Threshold, interval and repetition runs \
are hard sessions. A long run is not.
- Heavy legs: no heavy legs lifting on the day before a hard session or a long run.
- Exercises: lifting sessions use only exercises of the exercise list."""
_DISRUPTIONS = f"""\
- Disruptions: no session in an off or sick disruption. In a reduced disruption, only \
easy runs of {REDUCED_RUN_MAX_MIN} min at most."""
_TEMPLATE_DAYS = """\
- Run days: runs only on the run days of the weekly template.
- Lifting days: lifting sessions only on the lifting days of the weekly template, one a day at \
most."""
_SESSION_LENGTH = """\
- Session length: each run, at the slow end of its pace zone, lasts at most the maximum \
session length. The long run lasts at most the maximum long run length. Each lifting session \
lasts at most the maximum session length."""


def system_prompt() -> str:
    """The coach's instructions for an event plan, with the rules and their values from
    `guardrail_limits`."""
    tapers = ", ".join(
        f"{weeks} weeks up to {most_m / 1000:.1f} km" for most_m, weeks in TAPER_WEEKS
    )
    return f"""You are a running coach. You plan the training of one runner for a goal event.

{_JSON_ONLY}

Give a skeleton week for every week from the first week asked for to the event week: its \
phase (base, build, peak or taper), its volume, its long run and its lifting load (lift_sets: the \
sets of its lifting sessions). Give run sessions only for the weeks of the detail window that \
the user prompt names, each with a short description such as "6 x 800 m". Distances are in the \
runner's unit.

Give one lifting session on each lifting day of those weeks, {_EXERCISE_LIST}

The plan must pass every one of these rules:
{_WEEKLY_INCREASE}
- Start volume: week 1 is at least {_percent(START_VOLUME_MIN)} of the baseline weekly volume.
- Long run share: the long run is at most {_percent(LONG_RUN_SHARE_MAX)} of its week's volume. \
The event week is exempt.
{_HARD_DAYS}
- Tune-up race: code places each one as a fixed session; give no session of your own on its day \
and no hard run in the {TUNE_UP_EASY_DAYS} day before; count its distance in the week's volume.
- Lifting load: the lifting load of each peak and taper week is at most \
{_percent(LIFTING_DROP_MAX)} of the lowest build week with lifting.
- Taper: the last weeks, the event week included, have the phase taper ({tapers}). Each taper \
week is at most {_percent(TAPER_WEEK_MAX)} of the week before.
{_DISRUPTIONS}
- Skeleton weeks: one skeleton week for each week from the first week asked for to the event \
week.
- Detail window: sessions only in the weeks of the detail window that the user prompt names, and \
each of them has sessions.
{_TEMPLATE_DAYS}
- Long run day: each week of the detail window has one long run, on the long run day.
{_SESSION_LENGTH}
- Volume match: the sessions of a week add up to its volume, ±{_percent(VOLUME_MATCH)}. Its long \
run session is its skeleton long run, ±{_percent(LONG_RUN_MATCH)}. The sets of its lifting \
sessions add up to its lift_sets, ±{_percent(VOLUME_MATCH)}.
- Event week: give runs only before the event day, and no long run session; the event counts as \
the long run and in the week's volume, so its runs and the event add up to at most its volume, \
+{_percent(VOLUME_MATCH)}. Give no hard run in the {TUNE_UP_EASY_DAYS} day before the event. Give \
no lifting session on or after the event day. The event week may have no session.

The long run of the event week is the event itself."""


def maintenance_system_prompt() -> str:
    """The coach's instructions for a maintenance plan, with the rules and their values from
    `guardrail_limits`."""
    weeks = MAINTENANCE_WEEKS
    return f"""You are a running coach. You plan {weeks} weeks of training for one runner with no \
goal event: a maintenance plan that holds a weekly volume target.

{_JSON_ONLY} Do not give weeks, phases or volumes: code adds up each week from its sessions.

Give the run sessions of each week that the runner asks for: easy runs, one long run and one \
light quality session, each with a short description. The light quality session is one threshold \
run; strides, fartlek or tempo go in its description. Distances are in the runner's unit.

Give {MAINTENANCE_LIFTS} lifting sessions in each week on its lifting days, {_EXERCISE_LIST}

The plan must pass every one of these rules:
- Weekly target: the user prompt gives the aim of each week. Each week is at least \
{_percent(1 - WEEKLY_TARGET_MATCH)} of its aim and at most {_percent(1 + WEEKLY_TARGET_MATCH)} \
of the target. A week above its aim raises the aims after it, by at most \
+{_percent(WEEKLY_INCREASE_MAX)} of that week, up to the target.
{_WEEKLY_INCREASE}
- Long run share: the long run is at most {_percent(LONG_RUN_SHARE_MAX)} of its week's volume.
- Light quality: each week has exactly one hard session, a threshold run of at most \
{_percent(LIGHT_QUALITY_SHARE_MAX)} of its week's volume.
{_HARD_DAYS}
- Lifting sessions: each week has {MAINTENANCE_LIFTS} lifting sessions, or one on each lifting \
day outside a disruption when it has fewer. With an empty exercise list, none.
{_DISRUPTIONS}
- Full weeks: each week that you give has sessions.
{_TEMPLATE_DAYS}
- Long run day: each week has one long run, on the long run day.
{_SESSION_LENGTH}

There is no taper and no lifting load rule."""


def distance_text(meters: float, unit: DistanceUnit) -> str:
    return f"{meters / meters_per(unit):.1f} {unit}"


def pace_text(s_per_km: float, unit: DistanceUnit) -> str:
    seconds = round(s_per_km * meters_per(unit) / METERS_PER_KM)
    return f"{seconds // 60}:{seconds % 60:02d} /{unit}"


def _duration(seconds: float) -> str:
    whole = round(seconds)
    return f"{whole // 3600}:{whole // 60 % 60:02d}:{whole % 60:02d}"


def _days(days: frozenset[Weekday]) -> str:
    return ", ".join(day.capitalize() for day in Weekday if day in days) or "none"


def _exercises(request: ProposalRequest) -> str:
    return "; ".join(
        f"{e.key}: {e.name} ({e.group}{', timed' if e.timed else ''})" for e in request.exercises
    )


def _runner(request: ProposalRequest) -> str:
    """The runner's baseline, pace zones, weekly template, exercise list, gear and units."""
    unit, baseline, template = request.unit, request.baseline, request.template
    zones = ", ".join(
        f"{zone.name} (slow end {pace_text(zone.slow_s_per_km, unit)})"
        for zone in request.zones.zones
    )
    return f"""Baseline: {distance_text(baseline.weekly_distance_m, unit)} per week, \
{baseline.runs_per_week:.1f} runs per week, longest run \
{distance_text(baseline.longest_run_m, unit)}, \
easy pace {pace_text(baseline.easy_pace_s_per_km, unit)}.
Pace zones: VDOT {request.zones.vdot:.1f}; {zones}. Code sets the paces.
Weekly template: run days {_days(template.run_days)}; long run on \
{template.long_run_day.capitalize()}; lifting days {_days(template.lifting_days)}; maximum \
session {template.max_session_min} min; maximum long run {template.max_long_run_min} min.
Exercise list: {_exercises(request) or "none"}.
Home gym gear: {", ".join(request.gear) or "none"}.
Distances are in {"miles" if unit == DistanceUnit.MILES else "kilometers"}. Loads are in \
{"pounds" if request.weight == WeightUnit.POUNDS else "kilograms"}."""


def _tune_ups(request: ProposalRequest, event: Event) -> str:
    """The tune-up races of the event, and the rules that go with them. None with no race."""
    if not event.tune_ups:
        return ""

    def line(race: TuneUpRace) -> str:
        week = week_of(request.starts_on, race.run_on)
        return (
            f"{race.name}, {distance_text(race.distance_m, request.unit)} on "
            f"{race.run_on.strftime('%A')} {race.run_on} (week {week})"
        )

    races = "; ".join(map(line, event.tune_ups))
    return f"""
Tune-up races, fixed sessions that code places: {races}. Give no session of your own on the day \
of a tune-up race and no hard run in the {TUNE_UP_EASY_DAYS} day before it. Count its distance in \
its week's volume. A week with a tune-up race may skip its long run."""


def _kept_weeks(request: ProposalRequest) -> str:
    """The skeleton of the weeks that have started, from `request.kept`: its weeks only."""
    kept = () if request.kept is None else sorted(request.kept.weeks, key=lambda w: w.number)
    if not kept:
        return ""
    weeks = "; ".join(
        f"week {w.number}, {w.phase}, {distance_text(w.volume_m, request.unit)}, long run "
        f"{distance_text(w.long_run_m, request.unit)}"
        for w in kept
    )
    return f"\nThe weeks before week {request.first_week} have started and stay: {weeks}."


def _event_prompt(request: ProposalRequest, event: Event) -> str:
    unit, baseline, first = request.unit, request.baseline.weekly_distance_m, request.first_week
    # Week 1 between the start volume and the weekly increase over the baseline, as the rules say.
    start = (
        f"\nWeek 1: from {distance_text(baseline * START_VOLUME_MIN, unit)} to "
        f"{distance_text(baseline * (1 + WEEKLY_INCREASE_MAX), unit)}."
        if baseline > 0 and first == 1
        else _kept_weeks(request)
    )
    last = window_end(event, request.detail_through)
    sessions = (
        f"sessions for weeks {first} to {last} only"
        if first <= last
        else "no sessions or lifting sessions"
    )
    return f"""Goal event: {event.name}, {distance_text(event.distance_m, unit)} on \
{event.run_on.strftime("%A")} {event.run_on}, goal time {_duration(event.goal_s)}.
Plan: starts on Monday {request.starts_on}, {request.weeks} weeks. Week \
{week_count(request.starts_on, event.run_on)} is the event week. The last \
{taper_weeks(event.distance_m)} weeks taper.
{_runner(request)}{start}{_tune_ups(request, event)}
If the exercise list is empty or there are no lifting days, give no lifting sessions and \
lift_sets 0.
Give the skeleton for weeks {first} to {request.weeks} and {sessions}."""


def _aims(request: ProposalRequest) -> str:
    """The aim of each week to plan and its range, from the validator's `weekly_aims`."""
    target, unit, first = request.weekly_target_m, request.unit, request.first_week
    if target is None:
        return ""
    kept = () if request.kept is None else request.kept.weeks
    volumes = [(w.number, w.volume_m) for w in kept]
    volumes += [(n, 0.0) for n in range(first, MAINTENANCE_WEEKS + 1)]
    aims = weekly_aims(request.baseline.weekly_distance_m, target, volumes, first)
    most = distance_text(target * (1 + WEEKLY_TARGET_MATCH), unit)
    started = "\nStarted weeks count by their actual volume." if first > 1 else ""
    return started + "".join(
        f"\nWeek {n}: aim {distance_text(aim, unit)}, from "
        f"{distance_text(aim * (1 - WEEKLY_TARGET_MATCH), unit)} to {most}."
        for n, aim in sorted(aims.items())
    )


def _maintenance_prompt(request: ProposalRequest) -> str:
    unit, first, last = request.unit, request.first_week, MAINTENANCE_WEEKS
    target = (
        "none" if request.weekly_target_m is None else distance_text(request.weekly_target_m, unit)
    )
    kept = (
        ""
        if request.kept is None
        else "".join(
            f"\nWeek {w.number} has started and stays as it is: {distance_text(w.volume_m, unit)}."
            for w in sorted(request.kept.weeks, key=lambda w: w.number)
        )
    )
    return f"""No goal event: a maintenance plan of {last} weeks that starts on Monday \
{request.starts_on}.
Weekly volume target: {target} per week.
{_runner(request)}
If the exercise list is empty or there are no lifting days, give no lifting sessions.{kept}\
{_aims(request)}
Give sessions for weeks {first} to {last} only."""


def user_prompt(request: ProposalRequest) -> str:
    """The runner's event or weekly volume target, baseline, pace zones, weekly template and
    exercise list. A retry adds the failures."""
    event = request.event
    if event is None:
        prompt = _maintenance_prompt(request)
        previous = None if request.previous is None else maintenance_body(request.previous, request)
    else:
        prompt = _event_prompt(request, event)
        previous = (
            None
            if request.previous is None
            else proposal_body(request.previous, request.starts_on, request.unit, request.weight)
        )
    if previous is None and not request.failures:
        return prompt
    shown = "" if previous is None else "\n\nYour previous proposal:\n" + previous.model_dump_json()
    failures = "".join(
        f"\n- {f.guardrail}{'' if f.week is None else f' (week {f.week})'}: {f.detail}"
        for f in request.failures
    )
    return f"""{prompt}{shown}
Your previous answer failed these rules:{failures}
Return a corrected full proposal."""
