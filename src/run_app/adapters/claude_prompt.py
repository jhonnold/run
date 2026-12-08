"""The proposal schemas and the prompts that ask Claude for an event plan or a maintenance plan.

Claude returns weeks and weekdays, with distances and loads in the runner's units. Code sets the
dates and the pace zone of each run, and decides heavy legs and the length of each lifting session
from its exercises (ADR 3).
"""

from collections.abc import Sequence
from datetime import date, timedelta
from itertools import groupby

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
    long_run_max_m,
    long_run_share_max,
    phase_layout,
    taper_week_max,
    taper_weeks,
    weekly_aims,
)
from run_app.lifting import heavy_legs
from run_app.models import (
    MAX_REST_S,
    DistanceUnit,
    Event,
    ExerciseKey,
    LiftExercise,
    LiftingSession,
    Phase,
    PlanLimits,
    Proposal,
    ProposalRequest,
    RestTimers,
    RunSession,
    RunStep,
    RunType,
    SessionState,
    SkeletonWeek,
    StepKind,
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
from run_app.plan_types import PLAN_TYPES
from run_app.steps import STEP_RUNS
from run_app.units import METERS_PER_KM, kg_per, meters_per
from run_app.weekly_review import WindowProposal, WindowRequest

DESCRIPTION_MAX = 60
MAX_LIFT_SETS = 60
MAX_SETS = 6
MAX_REPS = 120
MAX_LOAD = 500
"""The most load per dumbbell, kettlebell or bar, in the runner's unit (kg or lb)."""
MAX_EXERCISES = 8
MAX_STEPS = 5
"""The most steps of a hard session: warm-up, up to 3 work steps, cool-down."""
MAX_STEP_REPS = 30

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
        "required": ["exercise", "sets", "reps", "load", "rest_s"],
        "properties": {
            "exercise": {"enum": [key.value for key in ExerciseKey]},
            "sets": {"type": "integer", "minimum": 1, "maximum": MAX_SETS},
            "reps": {"type": "integer", "minimum": 1, "maximum": MAX_REPS},
            "load": {"type": "number", "minimum": 0, "maximum": MAX_LOAD},
            "rest_s": {"type": "integer", "minimum": 0, "maximum": MAX_REST_S},
        },
    },
}
"""The exercises of a lifting session, in order. Loads are in the runner's weight unit."""


STEPS_SCHEMA: dict[str, JsonValue] = {
    "type": "array",
    "maxItems": MAX_STEPS,
    "items": {
        "type": "object",
        "additionalProperties": False,
        "required": ["kind", "distance", "reps", "recovery"],
        "properties": {
            "kind": {"enum": [kind.value for kind in StepKind]},
            "distance": _POSITIVE,
            "reps": {"type": "integer", "minimum": 1, "maximum": MAX_STEP_REPS},
            "recovery": {"type": "number", "minimum": 0},
        },
    },
}
"""The steps of a hard session, in order, in the runner's unit; none for any other run."""


def _sessions_schema(weeks: list[JsonValue]) -> dict[str, JsonValue]:
    return {
        "type": "array",
        "items": {
            "type": "object",
            "additionalProperties": False,
            "required": ["week", "weekday", "run_type", "distance", "description", "steps"],
            "properties": {
                "week": {"enum": weeks},
                "weekday": _WEEKDAY,
                "run_type": {"enum": [run_type.value for run_type in CLAUDE_RUN_TYPES]},
                "distance": _POSITIVE,
                "description": _DESCRIPTION,
                "steps": STEPS_SCHEMA,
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


class StepBody(BaseModel):
    """One step of a hard session, in the runner's unit."""

    model_config = ConfigDict(extra="forbid")

    kind: StepKind
    distance: float = Field(gt=0, allow_inf_nan=False)
    reps: int = Field(ge=1, le=MAX_STEP_REPS)
    recovery: float = Field(ge=0, allow_inf_nan=False)


class SessionBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    week: int = Field(ge=1, le=MAX_PLAN_WEEKS)
    weekday: Weekday
    run_type: RunType
    distance: float = Field(gt=0)
    description: str = Field(max_length=DESCRIPTION_MAX)
    steps: list[StepBody] = Field(max_length=MAX_STEPS)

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
    rest_s: int = Field(ge=0, le=MAX_REST_S)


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
    first_day: date | None = None,
) -> Proposal:
    """Turn Claude's answer into a proposal in meters and kilograms, with dates and pace zones
    from code. A rebuild has no week before `first_week`, and no session after `last_week`, the
    end of the detail window. A replan has no session before its first day, `first_day`."""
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
    _check_first_day(body.sessions, body.lifts, starts_on, first_day)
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
    _check_first_day(body.sessions, body.lifts, request.starts_on, request.first_day)
    sessions = _runs(body.sessions, request.starts_on, request.unit)
    lifts = _lifts(body.lifts, request.starts_on, request.weight)
    numbers = range(first, MAINTENANCE_WEEKS + 1)
    return Proposal(maintenance_weeks(request.starts_on, numbers, sessions, lifts), sessions, lifts)


def _check_first_day(
    sessions: Sequence[SessionBody],
    lifts: Sequence[LiftBody],
    starts_on: date,
    first_day: date | None,
) -> None:
    """Refuse a session or lift of a replan before its first day: those days stay as they are."""
    if first_day is None:
        return
    if any(_on(starts_on, item.week, item.weekday) < first_day for item in (*sessions, *lifts)):
        msg = (
            f"The days before {first_day.strftime('%A')} {first_day} stay as they are: give "
            "sessions from that day on."
        )
        raise InvalidProposalError(msg)


def _runs(
    bodies: Sequence[SessionBody], starts_on: date, unit: DistanceUnit
) -> tuple[RunSession, ...]:
    """The run sessions, with dates and pace zones from code. Refuse a hard session with no steps
    and any other run with steps."""
    for s in bodies:
        hard = s.run_type in STEP_RUNS
        if hard != bool(s.steps):
            day = f"The {s.run_type} run on {s.weekday} of week {s.week}"
            msg = f"{day} needs steps." if hard else f"{day} has no steps: give []."
            raise InvalidProposalError(msg)
    meters = meters_per(unit)
    return tuple(
        RunSession(
            on=_on(starts_on, s.week, s.weekday),
            run_type=s.run_type,
            distance_m=s.distance * meters,
            pace_zone=ZONE_OF[s.run_type],
            description=s.description,
            steps=steps_from(s.steps, unit),
        )
        for s in bodies
    )


def steps_from(bodies: Sequence[StepBody], unit: DistanceUnit) -> tuple[RunStep, ...]:
    """The steps in meters."""
    meters = meters_per(unit)
    return tuple(RunStep(b.kind, b.distance * meters, b.reps, b.recovery * meters) for b in bodies)


def step_bodies(steps: Sequence[RunStep], unit: DistanceUnit) -> list[StepBody]:
    """The steps as Claude gives them, in the runner's unit."""
    meters = meters_per(unit)
    return [
        StepBody(
            kind=t.kind,
            distance=round(t.distance_m / meters, 2),
            reps=t.reps,
            recovery=round(t.recovery_m / meters, 2),
        )
        for t in steps
    ]


def _lifts(
    bodies: Sequence[LiftBody], starts_on: date, weight: WeightUnit
) -> tuple[LiftingSession, ...]:
    kg = kg_per(weight)
    return tuple(
        LiftingSession(
            on=_on(starts_on, lift.week, lift.weekday),
            exercises=tuple(
                LiftExercise(e.exercise, e.sets, e.reps, e.load * kg, e.rest_s)
                for e in lift.exercises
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
            steps=step_bodies(s.steps, unit),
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
            exercises=[lift_exercise_body(e, kg) for e in lift.exercises],
        )
        for lift in proposal.lifts
    ]


def lift_exercise_body(e: LiftExercise, kg: float) -> LiftExerciseBody:
    """The exercise as Claude gives it, with the load in the runner's weight unit."""
    return LiftExerciseBody(
        exercise=e.exercise,
        sets=e.sets,
        reps=e.reps,
        load=round(e.load_kg / kg, 2),
        rest_s=e.rest_s,
    )


def rest_timers_text(timers: RestTimers) -> str:
    """For example "Rest timers between sets: legs 90 s, core 45 s, upper 60 s."."""
    return (
        f"Rest timers between sets: legs {timers.legs_s} s, core {timers.core_s} s, "
        f"upper {timers.upper_s} s."
    )


def _percent(share: float) -> str:
    return f"{share * 100:.0f}%"


REST_TIMER_RULE = """\
rest_s is the rest timer between sets in seconds: give the runner's rest timer for the \
exercise's group, and change it only when the exercise calls for a shorter or longer rest."""
_JSON_ONLY = """\
Answer only with JSON that fits the schema. Do not set paces or dates: code sets the pace \
zone of each run from its run type, and its date from its week and weekday."""
STEPS_RULE = """\
Give each threshold, interval and repetition run its steps, in order, in the runner's unit, so \
that the runner knows how far and in which pace zone to run from start to finish: a warm-up \
first, one or more work steps, a cool-down last. Code sets the pace zones: a work step runs in \
the zone of the run type, the warm-up, the cool-down and the recovery between reps run easy. A \
work step that repeats gives reps above 1 and the recovery distance between its reps; otherwise \
reps is 1 and recovery 0. The steps add up to the run's distance, recoveries included: 1 + 3 x \
1 with 0.25 recovery + 1 is 5.5. Easy and long runs have no steps: give []."""
_EXERCISE_LIST = f"""\
from the exercise list only: legs and core first, a small amount of upper body (at \
most a third of the sets). The repetitions of a timed exercise are seconds. The load is per \
dumbbell, kettlebell or bar in the runner's weight unit, and 0 for body weight. Do not give \
minutes or heavy legs: code takes {MINUTES_PER_SET} min a set, and counts a lifting session with \
{HEAVY_LEG_SETS} or more sets of legs exercises under load as heavy legs. {REST_TIMER_RULE}"""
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
- Session length: each run, at the slow end of its pace zone or of each step's pace zone, lasts \
at most the maximum \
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

{STEPS_RULE}

Give a skeleton week for every week from the first week asked for to the event week: its \
phase (base, build, peak or taper), its volume, its long run and its lifting load (lift_sets: the \
sets of its lifting sessions). Give run sessions only for the weeks of the detail window that \
the user prompt names, each with a short description such as "6 x 800 m". Distances are in the \
runner's unit.

Give one lifting session on each lifting day of those weeks, {_EXERCISE_LIST}

The plan must pass every one of these rules:
{_WEEKLY_INCREASE}
- Start volume: week 1 is at least {_percent(START_VOLUME_MIN)} of the baseline weekly volume.
- Long run share: the long run is at most {_percent(LONG_RUN_SHARE_MAX)} of its week's volume, \
or the runner's long run share when the weekly template gives one. The event week is exempt.
- Longest long run: when the weekly template gives the runner's longest long run, no long run is \
longer, and the long runs of the peak weeks build to it as the other rules allow. The event week \
is exempt.
{_HARD_DAYS}
- Tune-up race: code places each one as a fixed session; give no session of your own on its day \
and no hard run in the {TUNE_UP_EASY_DAYS} day before; count its distance in the week's volume.
- Lifting load: the lifting load of each peak and taper week is at most \
{_percent(LIFTING_DROP_MAX)} of the lowest build week with lifting.
- Taper: the last weeks, the event week included, have the phase taper ({tapers}, or as many as \
the user prompt says). Each taper week is at most {_percent(TAPER_WEEK_MAX)} of the week before, \
or the taper drop that the user prompt gives.
- Phases: when the user prompt gives the phases of a plan type, each skeleton week has its phase.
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

{STEPS_RULE}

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
- Long run share: the long run is at most {_percent(LONG_RUN_SHARE_MAX)} of its week's volume, \
or the runner's long run share when the weekly template gives one.
- Longest long run: when the weekly template gives the runner's longest long run, no long run is \
longer.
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


def _limits(request: ProposalRequest) -> str:
    """The long run limits of the runner or the plan type, after the weekly template's other
    values, or nothing when both take the defaults."""
    share = long_run_share_max(request.template, request.limits)
    most = long_run_max_m(request.template, request.limits)
    return (
        "" if share == LONG_RUN_SHARE_MAX else f"; long run share at most {_percent(share)}"
    ) + ("" if most is None else f"; longest long run {distance_text(most, request.unit)}")


def _plan_type(request: ProposalRequest) -> str:
    """The plan type to follow: its phases week by week, and its shape as guidance. Nothing for a
    plan with no plan type."""
    if request.plan_type is None:
        return ""
    spec = PLAN_TYPES[request.plan_type]
    unit = request.unit
    runs: list[str] = []
    first = 1
    for phase, group in groupby(phase_layout(spec.phases, request.weeks) or ()):
        count = len(list(group))
        runs.append(f"{phase} weeks {first}-{first + count - 1}")
        first += count
    return f"""
Plan type: {spec.name}, a published {spec.weeks}-week plan. Follow its shape. Phases: \
{", ".join(runs)}. Its longest long run is {distance_text(spec.long_run_max_m, unit)}, \
{spec.peak_long_runs} time{"" if spec.peak_long_runs == 1 else "s"}, in the peak weeks. Its \
biggest week is {distance_text(spec.peak_m, unit)}. {_hard_sessions(spec.hard_sessions)}"""


def _hard_sessions(count: int) -> str:
    if count == 0:
        return "It has no hard sessions."
    return f"It has at most {count} hard session{'' if count == 1 else 's'} a week."


def _taper_drop(limits: PlanLimits) -> str:
    """The plan type's taper drop, or nothing for the default."""
    if limits.taper_week_max is None:
        return ""
    return f", each at most {_percent(taper_week_max(limits))} of the week before"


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
session {template.max_session_min} min; maximum long run {template.max_long_run_min} \
min{_limits(request)}.
Exercise list: {_exercises(request) or "none"}.
Home gym gear: {", ".join(request.gear) or "none"}.
{rest_timers_text(request.rest_timers)}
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


def _kept_days(request: ProposalRequest) -> str:
    """The sessions of the week of a replan's first day that stay, before that day. None with
    no replan."""
    first = request.first_day
    if first is None:
        return ""
    week = week_of(request.starts_on, first)
    kept = request.kept or Proposal((), ())
    unit = request.unit

    def day(on: date) -> str:
        return f"{on.strftime('%A')} {on}"

    items = [
        (s.on, f"{day(s.on)}: {s.run_type} run {distance_text(s.distance_m, unit)} ({s.state})")
        for s in kept.sessions
        if week_of(request.starts_on, s.on) == week
    ] + [
        (lift.on, f"{day(lift.on)}: lifting session ({lift.state})")
        for lift in kept.lifts
        if week_of(request.starts_on, lift.on) == week
    ]
    listed = "; ".join(text for _, text in sorted(items)) or "none"
    return f"""
This is a replan from {day(first)}. The sessions of week {week} before that day stay, and \
count in its volume and long run: {listed}. Give the row of week {week} with them, and no session \
or lifting session before {first}."""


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
{taper_weeks(event.distance_m, request.limits)} weeks taper{_taper_drop(request.limits)}.\
{_plan_type(request)}
{_runner(request)}{start}{_kept_days(request)}{_tune_ups(request, event)}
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
{_kept_days(request)}{_aims(request)}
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


# The weekly review: the sessions of the weeks that enter the detail window of an event plan.

REASON_MAX = 300


def window_schema(weeks: Sequence[int]) -> dict[str, JsonValue]:
    """The JSON schema of Claude's answer for the weeks that enter the detail window: their run
    sessions and lifting sessions, and a reason. There is no skeleton: it stays as it is."""
    numbers: list[JsonValue] = list(weeks)
    return {
        "type": "object",
        "additionalProperties": False,
        "required": ["sessions", "lifts", "reason"],
        "properties": {
            "sessions": _sessions_schema(numbers),
            "lifts": _lifts_schema(numbers),
            "reason": {"type": "string", "minLength": 1, "maxLength": REASON_MAX},
        },
    }


class WindowBody(BaseModel):
    """Claude's answer, as `window_schema` describes it."""

    model_config = ConfigDict(extra="forbid")

    sessions: list[SessionBody]
    lifts: list[LiftBody]
    reason: str = Field(min_length=1, max_length=REASON_MAX)


def parse_window(data: object, request: WindowRequest) -> WindowProposal:
    """Turn Claude's answer into the sessions of the entering weeks, with dates from the plan's
    start and pace zones from code."""
    try:
        body = WindowBody.model_validate(data)
    except ValidationError as error:
        raise InvalidProposalError(str(error)) from error
    weeks = request.weeks
    if any(item.week not in weeks for item in (*body.sessions, *body.lifts)):
        msg = f"Give sessions for weeks {weeks[0]} to {weeks[-1]} only."
        raise InvalidProposalError(msg)
    runner = request.runner
    return WindowProposal(
        _runs(body.sessions, request.plan.starts_on, runner.unit),
        _lifts(body.lifts, request.plan.starts_on, runner.weight),
        body.reason,
    )


def window_body(proposal: WindowProposal, request: WindowRequest) -> WindowBody:
    """The proposal as Claude returned it: weeks and weekdays, in the runner's units."""
    added = Proposal((), proposal.sessions, proposal.lifts)
    starts_on, runner = request.plan.starts_on, request.runner
    return WindowBody(
        sessions=_session_bodies(SessionBody, added, starts_on, runner.unit),
        lifts=_lift_bodies(LiftBody, added, starts_on, runner.weight),
        reason=proposal.reason,
    )


def window_system_prompt() -> str:
    """The coach's instructions for the weeks that enter the detail window, with the rules and
    their values from `guardrail_limits`."""
    return f"""You are a running coach. Each week a weekly review adds full sessions to the weeks \
of an event plan that enter its detail window. The skeleton is fixed: the volume, long run and \
lifting load of each week stay as they are, and so do the sessions of the other weeks.

{_JSON_ONLY}

{STEPS_RULE}

Give the run sessions and the lifting sessions of the weeks that the user prompt names, and \
nothing for other weeks. Give each run a short description such as "6 x 800 m". Distances are in \
the runner's unit. Give one lifting session on each lifting day of those weeks, {_EXERCISE_LIST}

The sessions must pass every one of these rules:
- Volume match: the runs of a week add up to its volume, ±{_percent(VOLUME_MATCH)}. Its long run \
session is its skeleton long run, ±{_percent(LONG_RUN_MATCH)}. The sets of its lifting sessions \
add up to its lift_sets, ±{_percent(VOLUME_MATCH)}.
- Long run day: each week has one long run, on the long run day.
{_HARD_DAYS}
- Hard days count across weeks: the last day of the week before counts.
- Tune-up race: code places each one as a fixed session; give no session of your own on its day \
and no hard run in the {TUNE_UP_EASY_DAYS} day before; count its distance in the week's volume. A \
week with a tune-up race may skip its long run.
{_DISRUPTIONS}
{_TEMPLATE_DAYS}
{_SESSION_LENGTH}
- Event week: give runs only before the event day, and no long run session; the event counts as \
the long run and in the week's volume, so its runs and the event add up to at most its volume, \
+{_percent(VOLUME_MATCH)}. Give no hard run in the {TUNE_UP_EASY_DAYS} day before the event. Give \
no lifting session on or after the event day. The event week may have no session.

Give a reason of 1 or 2 sentences for the runner."""


def _score(request: WindowRequest) -> str:
    """The week that ended: its counts, and its missed and partial sessions."""
    score, unit, plan = request.score, request.runner.unit, request.plan
    off = [
        f"{s.on.strftime('%A')} {s.run_type} run {s.state}"
        for s in plan.sessions
        if week_of(plan.starts_on, s.on) == score.week
        and s.state in {SessionState.MISSED, SessionState.PARTIAL}
    ]
    missed = f" Not done as planned: {'; '.join(off)}." if off else ""
    return (
        f"The week that ended, week {score.week}: {score.completed} of {score.sessions} "
        f"sessions completed, {distance_text(score.done_m, unit)} of "
        f"{distance_text(score.planned_m, unit)} run.{missed}"
    )


def _entering(request: WindowRequest, event: Event) -> str:
    """The skeleton rows of the entering weeks, the sessions of the week before them, and their
    tune-up races."""
    plan, unit = request.plan, request.runner.unit
    last = week_count(plan.starts_on, event.run_on)
    rows = "".join(
        f"\nWeek {w.number}, from Monday {w.starts_on}: {w.phase}, "
        f"{distance_text(w.volume_m, unit)}, long run {distance_text(w.long_run_m, unit)}, "
        f"lift_sets {w.lift_sets}{' (the event week)' if w.number == last else ''}."
        for w in plan.weeks
        if w.number in request.weeks
    )
    before = request.weeks[0] - 1
    sessions = "; ".join(
        f"{s.on.strftime('%A')} {s.run_type} {distance_text(s.distance_m, unit)}"
        for s in plan.sessions
        if week_of(plan.starts_on, s.on) == before
    )
    lifts = "".join(
        f"; {lift.on.strftime('%A')} lifting {lift.description}"
        f"{', heavy legs' if heavy_legs(lift) else ''}"
        for lift in plan.lifts
        if week_of(plan.starts_on, lift.on) == before
    )
    # A race in the days after the last week makes the hard days before it count too.
    after = plan.starts_on + timedelta(weeks=request.weeks[-1], days=TUNE_UP_EASY_DAYS)
    races = "; ".join(
        f"{race.name}, {distance_text(race.distance_m, unit)} on {race.run_on.strftime('%A')} "
        f"{race.run_on}"
        for race in event.tune_ups
        if week_of(plan.starts_on, race.run_on) >= request.weeks[0] and race.run_on < after
    )
    return f"{rows}\nWeek {before} stays as it is: {sessions or 'no runs'}{lifts}." + (
        f"\nTune-up races in these weeks or the day after, fixed sessions that code places: "
        f"{races}."
        if races
        else ""
    )


def window_user_prompt(request: WindowRequest) -> str:
    """The event, the runner's values, the score of the week that ended, and the skeleton of the
    weeks to fill. A retry adds the previous answer and its failures."""
    plan, unit, weeks = request.plan, request.runner.unit, request.weeks
    event = plan.event
    if event is None:
        msg = "Only an event plan has a detail window that slides."
        raise InvalidProposalError(msg)
    prompt = f"""Goal event: {event.name}, {distance_text(event.distance_m, unit)} on \
{event.run_on.strftime("%A")} {event.run_on}.
Plan: starts on Monday {plan.starts_on}, {len(plan.weeks)} weeks. Weeks 1 to {weeks[0] - 1} \
keep their sessions.
{_runner(request.runner)}
New lifting sessions use the home gym profile: the exercise list.
{_score(request)}
The skeleton of the weeks to fill:{_entering(request, event)}
Give sessions and lifting sessions for weeks {weeks[0]} to {weeks[-1]} only."""
    if request.previous is None and not request.failures:
        return prompt
    shown = (
        ""
        if request.previous is None
        else "\n\nYour previous answer:\n"
        + window_body(request.previous, request).model_dump_json()
    )
    failures = "".join(
        f"\n- {f.guardrail}{'' if f.week is None else f' (week {f.week})'}: {f.detail}"
        for f in request.failures
    )
    return f"""{prompt}{shown}
Your previous answer failed these rules:{failures}
Return a corrected full answer."""
