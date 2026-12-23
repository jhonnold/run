from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import date, datetime
from enum import IntEnum, StrEnum
from typing import Literal


@dataclass(frozen=True)
class StoredGarminKey:
    """The Garmin Personal API key on the server, and the date it expires."""

    api_key: str = field(repr=False)
    expires_on: date


@dataclass(frozen=True)
class GarminConnection:
    """The state of the Garmin connection, without the key."""

    connected: bool
    expires_on: date | None = None
    days_left: int | None = None
    expires_soon: bool = False


class DistanceUnit(StrEnum):
    MILES = "mi"
    KILOMETERS = "km"


class WeightUnit(StrEnum):
    POUNDS = "lb"
    KILOGRAMS = "kg"


@dataclass(frozen=True)
class Units:
    """The units in which the app shows distances, paces and weights."""

    distance: DistanceUnit
    weight: WeightUnit


class Weekday(StrEnum):
    MONDAY = "monday"
    TUESDAY = "tuesday"
    WEDNESDAY = "wednesday"
    THURSDAY = "thursday"
    FRIDAY = "friday"
    SATURDAY = "saturday"
    SUNDAY = "sunday"


@dataclass(frozen=True)
class WeeklyTemplate:
    """Your normal week: the run days, the long run day, the lifting days and the longest sessions.

    The long run may last up to `max_long_run_min`. Every other session may last up to
    `max_session_min`. The long run limits are the runner's overrides, for every plan: the most
    share of its week that the long run may be, in place of the default, and the longest long run
    in meters. None keeps the default share and sets no longest long run.
    """

    run_days: frozenset[Weekday]
    long_run_day: Weekday
    lifting_days: frozenset[Weekday]
    max_session_min: int
    max_long_run_min: int
    long_run_share_max: float | None = None
    long_run_max_m: float | None = None


class GearKey(StrEnum):
    """Gear from the catalog that the runner can select for the home gym."""

    DUMBBELLS = "dumbbells"
    KETTLEBELL = "kettlebell"
    BENCH = "bench"
    PULL_UP_BAR = "pull_up_bar"
    RESISTANCE_BANDS = "resistance_bands"
    PLYO_BOX = "plyo_box"
    BARBELL = "barbell"
    SQUAT_RACK = "squat_rack"
    CABLE_MACHINE = "cable_machine"
    LEG_PRESS = "leg_press"


@dataclass(frozen=True)
class HomeGym:
    """The gear of the home gym profile: gear from the catalog and gear that the runner added."""

    gear: frozenset[GearKey]
    custom_gear: tuple[str, ...] = ()


class ExerciseGroup(StrEnum):
    LEGS = "legs"
    CORE = "core"
    UPPER = "upper"


class ExerciseKey(StrEnum):
    GOBLET_SQUAT = "goblet_squat"
    ROMANIAN_DEADLIFT = "romanian_deadlift"
    BULGARIAN_SPLIT_SQUAT = "bulgarian_split_squat"
    REVERSE_LUNGE = "reverse_lunge"
    STEP_UP = "step_up"
    SINGLE_LEG_CALF_RAISE = "single_leg_calf_raise"
    SINGLE_LEG_GLUTE_BRIDGE = "single_leg_glute_bridge"
    KETTLEBELL_SWING = "kettlebell_swing"
    BOX_JUMP = "box_jump"
    BANDED_LATERAL_WALK = "banded_lateral_walk"
    BACK_SQUAT = "back_squat"
    LEG_PRESS = "leg_press"
    DEAD_BUG = "dead_bug"
    SIDE_PLANK = "side_plank"
    BIRD_DOG = "bird_dog"
    COPENHAGEN_PLANK = "copenhagen_plank"
    SUITCASE_CARRY = "suitcase_carry"
    HANGING_KNEE_RAISE = "hanging_knee_raise"
    PALLOF_PRESS = "pallof_press"
    PUSH_UP = "push_up"
    DUMBBELL_ROW = "dumbbell_row"
    BAND_PULL_APART = "band_pull_apart"
    PULL_UP = "pull_up"
    DUMBBELL_BENCH_PRESS = "dumbbell_bench_press"
    OVERHEAD_PRESS = "overhead_press"
    CABLE_ROW = "cable_row"


@dataclass(frozen=True)
class Exercise:
    """An exercise from the catalog.

    The gear allows the exercise when it holds, for every set in `needs`, at least one item of
    that set. An exercise with no sets needs no gear.
    """

    key: ExerciseKey
    name: str
    group: ExerciseGroup
    needs: tuple[frozenset[GearKey], ...] = ()
    timed: bool = False
    """The repetitions of a timed exercise count seconds."""


@dataclass(frozen=True)
class ExerciseChoice:
    """A suggested exercise, and whether it is on the exercise list."""

    exercise: Exercise
    approved: bool


@dataclass(frozen=True)
class WeekDistance:
    """The run distance of one week. Weeks run from Monday to Sunday."""

    start: date
    """The Monday."""
    meters: float
    longest_m: float = 0
    """The longest run of the week."""


@dataclass(frozen=True)
class BaselineValues:
    """The weekly volume and fitness at the start of a plan.

    Distances are in meters and the easy pace is in seconds per kilometer.
    """

    weekly_distance_m: float
    runs_per_week: float
    longest_run_m: float
    easy_pace_s_per_km: float


@dataclass(frozen=True)
class BaselineProposal:
    """The baseline that code proposes, and where each value comes from."""

    values: BaselineValues
    longest_run_on: date
    easy_runs: int
    """The runs of the slower half, from which the easy pace is the median."""


@dataclass(frozen=True)
class BaselineCorrections:
    """The values that the runner entered in place of the proposed ones. None keeps the proposal.

    Units as in `BaselineValues`.
    """

    weekly_distance_m: float | None = None
    runs_per_week: float | None = None
    longest_run_m: float | None = None
    easy_pace_s_per_km: float | None = None


@dataclass(frozen=True)
class ProposedBaseline:
    """The weekly distances that the proposal comes from, and the proposal.

    `history_weeks` counts the full weeks from the first run in range to last week. With fewer
    than 4, there is no proposal.
    """

    weeks: tuple[WeekDistance, ...]
    history_weeks: int
    proposal: BaselineProposal | None


@dataclass(frozen=True)
class Baseline:
    """The proposed baseline and the runner's corrections. A correction replaces its proposal."""

    proposed: ProposedBaseline
    corrections: BaselineCorrections


class FitnessSource(StrEnum):
    """Where current fitness comes from: the last full weeks of runs, or the baseline."""

    RUNS = "runs"
    BASELINE = "baseline"


@dataclass(frozen=True)
class CurrentFitness:
    """The weekly volume and longest run of the last full weeks of runs, in meters, and the
    threshold pace of the pace zones, in seconds per kilometer."""

    weekly_distance_m: float
    longest_run_m: float
    threshold_s_per_km: float
    source: FitnessSource


@dataclass(frozen=True)
class Result:
    """The distance, time and date of a race or time trial, from a Garmin activity or by hand."""

    distance_m: float
    duration_s: float
    run_on: date
    name: str
    garmin_id: int | None = None


class PaceZoneName(StrEnum):
    EASY = "easy"
    THRESHOLD = "threshold"
    INTERVAL = "interval"
    REPETITION = "repetition"


@dataclass(frozen=True)
class PaceZone:
    """A pace range in seconds per kilometer. The slow pace is the larger number."""

    name: PaceZoneName
    slow_s_per_km: float
    fast_s_per_km: float


@dataclass(frozen=True)
class PaceZones:
    """The pace zones from one result, easy first and repetition last."""

    result: Result
    vdot: float
    zones: tuple[PaceZone, ...]


@dataclass(frozen=True)
class Prediction:
    """The predicted range of finish times for an event distance, in whole seconds.

    `time_s` is the centre of the range: the equivalent time of the result, slowed down for a
    longest run that is short for the distance. `goal_s` is a round goal time in the range.
    """

    distance_m: float
    time_s: float
    fast_s: int
    slow_s: int
    goal_s: int
    result: Result
    longest_run_m: float


class ActivityType(StrEnum):
    RUN = "run"
    STRENGTH = "strength"


@dataclass(frozen=True)
class Activity:
    """A run or strength activity from Garmin. Distances are in meters and times in seconds."""

    garmin_id: int
    type: ActivityType
    name: str
    started_at_local: datetime
    """The start in the time zone where the activity took place, with no offset."""
    started_at_utc: datetime
    duration_s: float
    distance_m: float | None = None
    average_hr: int | None = None


@dataclass(frozen=True)
class GarminResponse:
    """One raw response body from Garmin, as JSON text."""

    endpoint: str
    fetched_at: datetime
    body: str = field(repr=False)


@dataclass(frozen=True)
class ActivityFile:
    """The activity file of one activity, as Garmin sent it. No content means Garmin has none."""

    garmin_id: int
    fetched_at: datetime
    content: bytes | None = field(default=None, repr=False)


@dataclass(frozen=True)
class HeartRateZones:
    """The heart rate zones that Garmin holds for one sport, as the floors of zones 1 to 5 in bpm.

    Each zone runs up to the floor of the next one. Zone 5 has no ceiling.
    """

    sport: str
    floors_bpm: tuple[int, int, int, int, int]
    fetched_at: datetime
    max_hr: int | None = None


@dataclass(frozen=True)
class HeartRateTarget:
    """The heart rate zones that a pace zone aims at, and their range in bpm.

    The range runs from the floor of `low_zone` to below the floor of the zone after `high_zone`.
    `low_bpm` is None from zone 1, which has no floor, and `high_bpm` is None to zone 5, which has
    no top.
    """

    pace_zone: PaceZoneName
    low_zone: int
    high_zone: int
    low_bpm: int | None
    high_bpm: int | None


@dataclass(frozen=True)
class HeartRateZoneFetch:
    """The heart rate zones of each sport, and the raw response that held them."""

    response: GarminResponse
    zones: tuple[HeartRateZones, ...]


@dataclass(frozen=True)
class SyncAttempt:
    """One Garmin sync. A sync with no error succeeded."""

    started_at: datetime
    finished_at: datetime
    error: str | None = None


@dataclass(frozen=True)
class SyncHistory:
    last_attempt: SyncAttempt | None = None
    last_success: SyncAttempt | None = None


@dataclass(frozen=True)
class GarminFetch:
    """The activities that one fetch read, and the raw responses that held them."""

    responses: tuple[GarminResponse, ...]
    activities: tuple[Activity, ...]


@dataclass(frozen=True)
class SyncStatus:
    """When Garmin last synced, whether the last attempt failed, and when the next is due."""

    last_synced_at: datetime | None = None
    last_attempt_at: datetime | None = None
    error: str | None = None
    next_sync_at: datetime | None = None

    @property
    def failed(self) -> bool:
        return self.error is not None


class LapIntensity(StrEnum):
    """The intensity that the watch gives a lap, from the workout step or the activity."""

    ACTIVE = "active"
    INTERVAL = "interval"
    WARMUP = "warmup"
    COOLDOWN = "cooldown"
    REST = "rest"
    RECOVERY = "recovery"
    OTHER = "other"


@dataclass(frozen=True)
class Lap:
    """One lap of an activity file. Times leave out pauses."""

    timer_s: float
    distance_m: float
    average_hr: int | None = None
    intensity: LapIntensity | None = None


@dataclass(frozen=True)
class LatLon:
    """A point on the earth in degrees."""

    lat: float
    lon: float


@dataclass(frozen=True)
class ActivityRoute:
    """The route thumbnail of one activity. None means its activity file holds no route."""

    garmin_id: int
    computed_at: datetime
    thumbnail: tuple[LatLon, ...] | None


@dataclass(frozen=True)
class ListedActivity:
    """An activity in the list, with its route thumbnail when it has one."""

    activity: Activity
    thumbnail: tuple[LatLon, ...] | None = None
    session: "RunSession | LiftingSession | None" = None
    """The session that the activity links to: in the active plan, else in the replaced plan
    approved last."""
    unplanned: bool = False
    """No session links to the activity, and it started on or after the first plan day."""


@dataclass(frozen=True)
class Sample:
    """One record of an activity file. `timer_s` is the timer time since the start, and
    `elapsed_s` the clock time since the first record, pauses included."""

    timer_s: float
    distance_m: float | None = None
    heart_rate: int | None = None
    altitude_m: float | None = None
    position: LatLon | None = None
    elapsed_s: float | None = None


class EffortDistance(StrEnum):
    """A standard distance of a best effort."""

    QUARTER_MILE = "quarter_mile"
    HALF_MILE = "half_mile"
    MILE = "mile"
    TWO_MILES = "two_miles"
    FIVE_K = "5k"
    EIGHT_K = "8k"
    TEN_K = "10k"
    FIFTEEN_K = "15k"
    HALF_MARATHON = "half_marathon"
    MARATHON = "marathon"


@dataclass(frozen=True)
class BestEffort:
    """The shortest elapsed time over one standard distance within one run, pauses included."""

    distance: EffortDistance
    elapsed_s: float


@dataclass(frozen=True)
class RunEffort:
    """A best effort as the page of its run shows it."""

    distance: EffortDistance
    elapsed_s: float
    excluded: bool = False
    """The runner left it out of the records."""
    rank: int | None = None
    """Its place in the record list of the distance. None when it is not in the list."""


@dataclass(frozen=True)
class EffortRecord:
    """The best effort of one run over one distance, with its run."""

    activity: Activity
    elapsed_s: float


@dataclass(frozen=True)
class EffortRecords:
    """The fastest best efforts over one distance, and the ones that the runner excluded."""

    distance: EffortDistance
    top: tuple[EffortRecord, ...]
    excluded: tuple[EffortRecord, ...]


@dataclass(frozen=True)
class DistanceTotal:
    """The run distance of one calendar week, month or year, from its first day."""

    starts_on: date
    distance_m: float
    runs: int


@dataclass(frozen=True)
class Records:
    """The records of the Records page. `scanned_runs` of `runs` have their best efforts."""

    efforts: tuple[EffortRecords, ...]
    longest_by_distance: tuple[Activity, ...]
    longest_by_duration: tuple[Activity, ...]
    weeks: tuple[DistanceTotal, ...]
    months: tuple[DistanceTotal, ...]
    years: tuple[DistanceTotal, ...]
    scanned_runs: int
    runs: int


@dataclass(frozen=True)
class SessionTotals:
    """Totals from an activity file that the activity search does not give."""

    max_hr: int | None = None
    ascent_m: float | None = None
    cadence_spm: int | None = None


@dataclass(frozen=True)
class Recording:
    """What an activity file holds: the laps, the samples and the session totals."""

    laps: tuple[Lap, ...]
    samples: tuple[Sample, ...]
    totals: SessionTotals


class FileState(StrEnum):
    """Whether the laps of an activity could be read from its activity file."""

    READ = "read"
    NONE = "none"
    """No laps: a strength activity, or Garmin has no file, or the file holds no FIT data."""
    UNAVAILABLE = "unavailable"
    """Garmin did not send the file this time. The next open tries again."""


class RepVerdict(StrEnum):
    """Where the pace of a rep falls against the pace zone of its hard session."""

    IN_ZONE = "in_zone"
    FAST = "fast"
    SLOW = "slow"


@dataclass(frozen=True)
class RepScore:
    """The verdict of a rep and how far its pace is from the nearer bound of the zone."""

    verdict: RepVerdict
    off_s_per_km: float
    """0 in the zone."""


class LegKind(StrEnum):
    """The kind of a leg of a hard session."""

    WARMUP = "warmup"
    REP = "rep"
    RECOVERY = "recovery"
    COOLDOWN = "cooldown"


@dataclass(frozen=True)
class StepLeg:
    """One stretch of a hard session that the laps match to, in order: the warm-up, each rep of
    a work step, each recovery between its reps, and the cool-down."""

    kind: LegKind
    distance_m: float
    zone: PaceZoneName


@dataclass(frozen=True)
class LapMatching:
    """The leg of each lap, in lap order, from the split whose laps best fit the legs."""

    legs: tuple[int, ...]
    fits: bool
    """False when the laps clearly do not fit the legs: the split is only the nearest one."""


@dataclass(frozen=True)
class SavedLapMatching:
    """The leg of each lap of an activity, as the runner matched them by hand. It holds only for
    the session and the steps that it was made for."""

    garmin_id: int
    session_id: int
    steps_key: str
    """The steps of the session when the runner saved it, as `steps_key` writes them."""
    legs: tuple[int, ...]


class StepMatch(StrEnum):
    """How the laps of a run review match the steps of its hard session."""

    AUTOMATIC = "automatic"
    MANUAL = "manual"
    """The runner matched the laps by hand."""
    NONE = "none"
    """The laps clearly do not fit the steps, so code matched none."""


@dataclass(frozen=True)
class ReviewStep:
    """One leg of a hard session in the run review, with the laps matched to it."""

    kind: LegKind
    name: str
    planned_m: float
    zone: PaceZoneName
    laps: tuple[int, ...] = ()
    """The positions of its laps in the review's laps, from 0."""
    distance_m: float = 0.0
    timer_s: float = 0.0
    average_hr: int | None = None
    score: RepScore | None = None
    """Only for a rep, with pace zones."""


@dataclass(frozen=True)
class LapSteps:
    """The laps of a run review matched to the steps of its hard session."""

    match: StepMatch
    steps: tuple[ReviewStep, ...]
    """Every leg, in order. With no match, each has no laps."""
    matching: tuple[int, ...] = ()
    """The leg of each lap from the split nearest the steps, also with no match; empty with
    fewer laps than legs."""


@dataclass(frozen=True)
class ReviewLap:
    name: str
    distance_m: float
    timer_s: float
    average_hr: int | None = None
    score: RepScore | None = None
    """Only for a rep of an activity linked to a hard session."""


@dataclass(frozen=True)
class Split:
    """One mile or kilometer of a run, or the part at the end."""

    distance_m: float
    timer_s: float
    average_hr: int | None = None
    elevation_change_m: float | None = None


class PaceBand(IntEnum):
    """Where the pace at a point of a route falls among the paces of that run, slow to fast."""

    SLOW = 0
    MIDDLE = 1
    FAST = 2


@dataclass(frozen=True)
class RoutePoint:
    position: LatLon
    band: PaceBand


@dataclass(frozen=True)
class Route:
    """The positions of a run in order, each with its pace band.

    `bounds` are the paces in seconds per meter between the bands, faster first. None means the
    run was at an even pace, and every point is in the middle band.
    """

    points: tuple[RoutePoint, ...]
    bounds: tuple[float, float] | None


@dataclass(frozen=True)
class ChartPoint:
    """One point of the run charts. None means the activity file has no value there."""

    distance_m: float
    pace_s_per_m: float | None
    heart_rate: int | None
    altitude_m: float | None


@dataclass(frozen=True)
class HrZoneTime:
    """The time of a run in one heart rate zone, in whole seconds.

    Zone 1 has no floor and zone 5 has no ceiling, so every heart rate is in a zone.
    """

    number: int
    floor_bpm: int | None
    ceiling_bpm: int | None
    time_s: int


@dataclass(frozen=True)
class RunReview:
    activity: Activity
    file: FileState
    laps: tuple[ReviewLap, ...] = ()
    splits: tuple[Split, ...] = ()
    km_splits: tuple[Split, ...] = ()
    totals: SessionTotals | None = None
    route: Route | None = None
    chart: tuple[ChartPoint, ...] = ()
    hr_zones: tuple[HrZoneTime, ...] | None = None
    """None when the run has no heart rate, or Garmin has sent no heart rate zones."""
    session: "RunSession | LiftingSession | None" = None
    """The session that the activity links to, as in the activity list."""
    unplanned: bool = False
    """No session links to the activity, and it started on or after the first plan day."""
    rep_zone: PaceZone | None = None
    """The pace zone that the reps are scored against. None when no lap has a score."""
    linkable: bool = False
    """The activity is in a week of the active plan, so the runner can change its link."""
    lap_steps: LapSteps | None = None
    """None unless the run links to a hard session with steps and its laps are not from a
    workout on the watch."""
    efforts: tuple[RunEffort, ...] = ()
    """The best efforts of the run, shortest distance first. Empty until the run is scanned."""


class TriggerKind(StrEnum):
    """The condition that starts an adjustment."""

    MISSED = "missed"
    PARTIAL = "partial"
    PACE = "pace"
    HEART_RATE = "heart_rate"
    WEEKLY_REVIEW = "weekly_review"
    """The weekly review of the week that ended. It has no session."""
    REQUEST = "request"
    """The runner asked for an adjustment in plain text."""
    HAND_MOVE = "hand_move"
    """Your change: a move of a session by hand. It is a trigger in the log only and never calls
    Claude."""
    DISRUPTION = "disruption"
    """The runner added or changed a disruption. It has no session."""
    NIGGLE = "niggle"
    """The runner logged a niggle or changed its severity: code applies its limits by rule. It
    has no session and never calls Claude."""
    HEALTH = "health"
    """Your health signals: a suggestion. It is a trigger in the log only and never calls
    Claude."""


@dataclass(frozen=True)
class PaceCheck:
    """The pace of a run against its zone in s/km: the "average" of the activity, or the "reps"
    of a hard session together. `off_s_per_km` is 0 in the zone, else the distance to the nearer
    bound."""

    basis: Literal["average", "reps"]
    zone: PaceZoneName
    pace_s_per_km: float
    off_s_per_km: float
    direction: RepVerdict
    limit_s_per_km: float
    fired: bool


@dataclass(frozen=True)
class HeartRateCheck:
    """The average heart rate of a run against the top of heart rate zone 3. `over_bpm` is
    negative under the top."""

    average_bpm: int
    ceiling_bpm: int
    over_bpm: int
    limit_bpm: int
    fired: bool


@dataclass(frozen=True)
class SessionCheck:
    """What code measured on the activity of a run session, and which triggers fired.

    `partial` is True when the partial trigger fires. None means that the check did not run.
    """

    partial: bool
    pace: PaceCheck | None
    heart_rate: HeartRateCheck | None

    @property
    def fired(self) -> tuple[TriggerKind, ...]:
        return tuple(
            kind
            for kind, fired in (
                (TriggerKind.PARTIAL, self.partial),
                (TriggerKind.PACE, self.pace is not None and self.pace.fired),
                (TriggerKind.HEART_RATE, self.heart_rate is not None and self.heart_rate.fired),
            )
            if fired
        )


@dataclass(frozen=True)
class Trigger:
    """A trigger that fired for one cause. `key` names the cause, never by a database id, so that
    each cause starts one adjustment at most. A missed session has no check. A suggestion is the
    one exception: its key names its session by id, so that a session moved by hand keeps its
    one suggestion, and a rebuilt plan's new sessions may each get their own."""

    kind: TriggerKind
    key: str
    session: "RunSession"
    check: SessionCheck | None = None

    @property
    def facts(self) -> "TriggerFacts":
        activity, check = self.session.activity, self.check
        return TriggerFacts(
            self.session.distance_m,
            None if activity is None else activity.distance_m,
            None if check is None else check.pace,
            None if check is None else check.heart_rate,
        )


@dataclass(frozen=True)
class TriggerFacts:
    """What a trigger measured, in SI units, for the log: the planned distance of its session, the
    distance of its activity, and the checks of the activity. A missed session has only the first.
    """

    planned_m: float
    done_m: float | None
    pace: PaceCheck | None
    heart_rate: HeartRateCheck | None
    sessions: int | None = None
    """The sessions of the week that a weekly review scored, and the completed ones. The planned
    and done distances are then those of the week."""
    completed: int | None = None


@dataclass(frozen=True)
class TuneUpRace:
    """An extra event that the plan holds as a fixed session on its date."""

    name: str
    distance_m: float
    run_on: date


@dataclass(frozen=True)
class Event:
    """A race with a distance and a date, and the goal time in seconds.

    A goal event carries its tune-up races, in date order.
    """

    name: str
    distance_m: float
    run_on: date
    goal_s: float
    tune_ups: tuple[TuneUpRace, ...] = ()


class PlanType(StrEnum):
    """A published training plan that a plan follows. `plan_types.PLAN_TYPES` holds its values."""

    HIGDON_MARATHON_NOVICE_1 = "higdon_marathon_novice_1"
    HIGDON_MARATHON_NOVICE_2 = "higdon_marathon_novice_2"
    HIGDON_MARATHON_INTERMEDIATE_1 = "higdon_marathon_intermediate_1"
    HIGDON_MARATHON_INTERMEDIATE_2 = "higdon_marathon_intermediate_2"
    HIGDON_MARATHON_ADVANCED_1 = "higdon_marathon_advanced_1"
    HANSONS_MARATHON_BEGINNER = "hansons_marathon_beginner"
    HANSONS_MARATHON_ADVANCED = "hansons_marathon_advanced"
    HIGDON_HALF_NOVICE_1 = "higdon_half_novice_1"
    HIGDON_HALF_INTERMEDIATE_1 = "higdon_half_intermediate_1"
    HANSONS_HALF_BEGINNER = "hansons_half_beginner"
    HANSONS_HALF_ADVANCED = "hansons_half_advanced"
    RUNNERS_WORLD_HALF_BREAK_130 = "runners_world_half_break_130"
    HIGDON_10K_NOVICE = "higdon_10k_novice"
    HIGDON_10K_INTERMEDIATE = "higdon_10k_intermediate"
    HIGDON_5K_NOVICE = "higdon_5k_novice"
    HIGDON_5K_INTERMEDIATE = "higdon_5k_intermediate"


class Phase(StrEnum):
    BASE = "base"
    BUILD = "build"
    PEAK = "peak"
    TAPER = "taper"


class RunType(StrEnum):
    """The type of a run session. Threshold, interval and repetition runs are hard sessions.

    A race is a tune-up race: a fixed session that code places, not a hard session.
    """

    EASY = "easy"
    LONG = "long"
    THRESHOLD = "threshold"
    INTERVAL = "interval"
    REPETITION = "repetition"
    RACE = "race"


class SessionState(StrEnum):
    """The state of a session: planned, completed, partial, missed or skipped.

    Skipped means that a disruption, the first week of a recovery block or your own choice excused
    the session. A hand mark or a link completes a session. A run session is partial when its
    activity covers less than 80% of the planned distance. A session is missed when its day ends
    with no activity and no hand mark.
    """

    PLANNED = "planned"
    COMPLETED = "completed"
    PARTIAL = "partial"
    MISSED = "missed"
    SKIPPED = "skipped"


@dataclass(frozen=True)
class SkeletonWeek:
    """One week of the skeleton. Week 1 starts on the plan's first Monday. Distances in meters."""

    number: int
    starts_on: date
    phase: Phase
    volume_m: float
    long_run_m: float
    id: int | None = None
    lift_sets: int = 0
    """The lifting load: the working sets of the lifting sessions of the week."""


class StepKind(StrEnum):
    """The kind of a step of a hard session: warm-up, work or cool-down."""

    WARMUP = "warmup"
    WORK = "work"
    COOLDOWN = "cooldown"


@dataclass(frozen=True)
class RunStep:
    """One step of a hard session. A work step may repeat `reps` times, with `recovery_m` of
    easy running between the reps. Code sets the pace zone: the session's zone for a work step,
    easy for the rest."""

    kind: StepKind
    distance_m: float
    reps: int = 1
    recovery_m: float = 0.0

    @property
    def length_m(self) -> float:
        """The distance of the step, the recoveries between its reps included."""
        return self.reps * self.distance_m + (self.reps - 1) * self.recovery_m


@dataclass(frozen=True)
class RunSession:
    """A run session on one date. Code sets the pace zone from the run type."""

    on: date
    run_type: RunType
    distance_m: float
    pace_zone: PaceZoneName
    description: str = ""
    id: int | None = None
    state: SessionState = SessionState.PLANNED
    activity: Activity | None = None
    """The activity linked to the session."""
    manual_link: bool = False
    """The runner set the link by hand; later syncs keep it."""
    uncapped_m: float | None = None
    """The distance of the run before a niggle capped it, None when no niggle capped it. Only
    code fills it: the guardrails read it again against the open niggles."""
    uncapped_zone: PaceZoneName | None = None
    """The pace zone of the run before a niggle capped it, with `uncapped_m`."""
    steps: tuple[RunStep, ...] = ()
    """The steps of a hard session, in order; none for any other run."""
    carried_from: date | None = None
    """The day of the original run, for a run that the runner carried over from a disruption.
    None for any other run."""


DEFAULT_REST_S = 60
"""The rest timer between sets of an exercise, in seconds, until the runner sets another."""

MAX_REST_S = 300
"""The longest rest timer between sets, in seconds."""


@dataclass(frozen=True)
class LiftExercise:
    """One exercise of a lifting session. The load in kilograms is per dumbbell, kettlebell or bar.

    A load of 0 means body weight. The repetitions of a timed exercise count seconds.
    """

    exercise: ExerciseKey
    sets: int
    reps: int
    load_kg: float
    rest_s: int = DEFAULT_REST_S
    """The rest timer between sets, in seconds."""


@dataclass(frozen=True)
class RestTimers:
    """The runner's rest timer between sets for each exercise group, in seconds. Claude starts
    from them when it plans the rest timer of each exercise."""

    legs_s: int = DEFAULT_REST_S
    core_s: int = DEFAULT_REST_S
    upper_s: int = DEFAULT_REST_S

    def for_group(self, group: ExerciseGroup) -> int:
        return {
            ExerciseGroup.LEGS: self.legs_s,
            ExerciseGroup.CORE: self.core_s,
            ExerciseGroup.UPPER: self.upper_s,
        }[group]


class EquipmentProfile(StrEnum):
    """The home gym profile holds the runner's gear. The gym profile assumes every gear."""

    HOME = "home"
    GYM = "gym"


@dataclass(frozen=True)
class HandMark:
    """The runner's statement that they did a lifting or mobility session, with its duration.

    `at` is when they marked it, in UTC.
    """

    minutes: int
    at: datetime


@dataclass(frozen=True)
class LiftingSession:
    """A lifting session on one date, with its exercises in order.

    A session with a hand mark is completed by the runner's mark, not by a link.
    """

    on: date
    exercises: tuple[LiftExercise, ...]
    description: str = ""
    id: int | None = None
    state: SessionState = SessionState.PLANNED
    profile: EquipmentProfile = EquipmentProfile.HOME
    mark: HandMark | None = None
    activity: Activity | None = None
    """The activity linked to the session."""
    manual_link: bool = False
    """The runner set the link by hand; later syncs keep it."""
    hevy_workout_id: str | None = None
    """The Hevy workout linked to the session, by its Hevy id."""
    hevy_manual_link: bool = False
    """The runner set the Hevy link by hand; later links keep it."""
    ruled_out: tuple[LiftExercise, ...] = ()
    """The exercises that a niggle took out of the session, as they were planned. Only code
    fills it: the guardrails read it again against the open niggles."""


PlanSession = RunSession | LiftingSession
"""A run session or a lifting session."""


@dataclass(frozen=True)
class SessionChange:
    """A session whose link, state or manual flag a change of link changes."""

    before: PlanSession
    after: PlanSession


@dataclass(frozen=True)
class ActivityMove:
    """An activity whose session a change of link changes. None: it becomes unplanned."""

    activity: Activity
    session: PlanSession | None


@dataclass(frozen=True)
class LinkPreview:
    """What a change of link does: the activities first, then the sessions."""

    activities: tuple[ActivityMove, ...]
    sessions: tuple[SessionChange, ...]


@dataclass(frozen=True)
class LinkChoices:
    """The sessions that an activity may link to: those of its type in its plan week, by date.
    `current` is the session that it links to now."""

    week_starts_on: date
    sessions: tuple[PlanSession, ...]
    current: PlanSession | None


@dataclass(frozen=True)
class MobilitySession:
    """A session of mobility work on one date, with a duration and no distance. It links to no
    activity: a hand mark completes it."""

    on: date
    minutes: int
    description: str = ""
    id: int | None = None
    state: SessionState = SessionState.PLANNED
    mark: HandMark | None = None


@dataclass(frozen=True)
class Proposal:
    """A plan that Claude returns: the skeleton weeks and the sessions of the detail window.

    The run sessions and the lifting sessions are two lists.
    """

    weeks: tuple[SkeletonWeek, ...]
    sessions: tuple[RunSession, ...]
    lifts: tuple[LiftingSession, ...] = ()
    mobility: tuple[MobilitySession, ...] = ()


class PlanKind(StrEnum):
    EVENT = "event"
    MAINTENANCE = "maintenance"
    RECOVERY = "recovery"


class PlanState(StrEnum):
    """A new plan is pending until the runner approves it. There is one active plan at a time."""

    PENDING = "pending"
    ACTIVE = "active"
    REPLACED = "replaced"
    REJECTED = "rejected"


@dataclass(frozen=True)
class Plan:
    """A stored plan. `baseline_weekly_m` is the baseline weekly volume when the plan was built.

    An event plan has an event. A maintenance plan has none, and keeps the weekly volume target of
    its build. A recovery block has none either: its goal event is in its `EventResult`. Times are
    UTC with no offset.
    """

    id: int
    kind: PlanKind
    state: PlanState
    event: Event | None
    starts_on: date
    baseline_weekly_m: float
    weeks: tuple[SkeletonWeek, ...]
    sessions: tuple[RunSession, ...]
    created_at: datetime
    approved_at: datetime | None = None
    lifts: tuple[LiftingSession, ...] = ()
    weekly_target_m: float | None = None
    mobility: tuple[MobilitySession, ...] = ()
    detail_through: int | None = None
    """The last week of the detail window. None: the default of the kind, from `window_end`."""
    rolled_from_id: int | None = None
    """The plan that a weekly review rolled this one from, copying its sessions to new ids."""
    plan_type: PlanType | None = None
    """The published plan that an event plan follows. None: the default limits."""


@dataclass(frozen=True)
class Plans:
    """The active plan, and the new plan that waits for approval. Either can be missing."""

    active: Plan | None
    pending: Plan | None
    originals: Mapping[int, RunSession] = field(default_factory=dict[int, RunSession])
    """The run from before a disruption, by the id of each run of the active plan that one
    changed."""


@dataclass(frozen=True)
class EventResult:
    """The goal event of a recovery block, and the run that finished it, if code found one."""

    plan_id: int
    event: Event
    activity: Activity | None

    @property
    def met(self) -> bool | None:
        """Whether the finish time is at most the goal. None with no finish."""
        return None if self.activity is None else self.activity.duration_s <= self.event.goal_s


class RecoveryLength(StrEnum):
    """The length of the recovery block: by the event distance, 1 week or 2 weeks."""

    BY_DISTANCE = "by_distance"
    ONE_WEEK = "one_week"
    TWO_WEEKS = "two_weeks"


class Guardrail(StrEnum):
    """The guardrails of the specification, then the structure rules of a plan."""

    WEEKLY_INCREASE = "weekly_increase"
    START_VOLUME = "start_volume"
    LONG_RUN_SHARE = "long_run_share"
    LONG_RUN_MAX = "long_run_max"
    HARD_DAYS = "hard_days"
    TUNE_UP = "tune_up"
    HEAVY_LEGS = "heavy_legs"
    TAPER = "taper"
    PHASES = "phases"
    DISRUPTIONS = "disruptions"
    EXERCISES = "exercises"
    LIFTING_LOAD = "lifting_load"
    WEEKLY_TARGET = "weekly_target"
    LIGHT_QUALITY = "light_quality"
    RECOVERY = "recovery"
    SKELETON_WEEKS = "skeleton_weeks"
    DETAIL_WINDOW = "detail_window"
    RUN_DAYS = "run_days"
    LIFTING_DAYS = "lifting_days"
    LONG_RUN_DAY = "long_run_day"
    SESSION_LENGTH = "session_length"
    STEPS = "steps"
    VOLUME_MATCH = "volume_match"
    LIFTING_SESSIONS = "lifting_sessions"
    PROPOSAL_SHAPE = "proposal_shape"


@dataclass(frozen=True)
class GuardrailFailure:
    """A guardrail that a plan breaks, and the week where it breaks it, if one."""

    guardrail: Guardrail
    detail: str
    week: int | None = None


class DisruptionMode(StrEnum):
    REDUCED = "reduced"
    OFF = "off"
    SICK = "sick"


@dataclass(frozen=True)
class Disruption:
    """A date range in which normal training is not possible. A sick entry has no end date.
    `reason` is the runner's own words, shown on the page and in the log, never sent to Claude."""

    starts_on: date
    ends_on: date | None
    mode: DisruptionMode = DisruptionMode.REDUCED
    id: int | None = None
    reason: str = ""
    revision: int = 1
    """It grows with each change of the dates or the mode."""
    still_open: bool = False
    """A sick entry that is still open, which `as_of` ends today for the plan's readers: no ramp
    follows it yet."""


@dataclass(frozen=True)
class PlanLimits:
    """The limits that a plan's plan type sets. None takes the default. The runner's long run
    share and longest long run in the weekly template win over the plan type's."""

    long_run_share_max: float | None = None
    long_run_max_m: float | None = None
    taper_weeks: int | None = None
    """The taper weeks, the event week included. None takes them from the event distance."""
    taper_week_max: float | None = None
    """The most share of the week before that each taper week may be."""
    phases: tuple[int, int, int, int] | None = None
    """The weeks of base, build, peak and taper of the published plan, which
    `guardrail_limits.phase_layout` fits to the plan's weeks. None: any phases."""


@dataclass(frozen=True)
class PlanTypeOption:
    """A plan type for an event, and the longest long run that the runner's plan can reach with
    it, in meters."""

    plan_type: PlanType
    reachable_long_run_m: float


@dataclass(frozen=True)
class PlanTypeOptions:
    """The plan types for an event's distance, with the weeks of a plan that starts next Monday
    and the runner's baseline weekly volume in meters."""

    weeks: int
    baseline_weekly_m: float
    options: tuple[PlanTypeOption, ...]


@dataclass(frozen=True)
class GuardrailContext:
    """What the guardrails check a plan against, besides the plan.

    An event plan has an event. A maintenance plan has none, and has a weekly volume target in
    meters.
    """

    event: Event | None
    starts_on: date
    template: WeeklyTemplate
    baseline_weekly_m: float
    zones: PaceZones
    exercises: frozenset[ExerciseKey] = frozenset()
    """The approved exercises that the home gym gear allows."""
    disruptions: tuple[Disruption, ...] = ()
    gym_exercises: frozenset[ExerciseKey] = frozenset()
    """The exercises that the gym profile allows: full gear, less those that the runner turned
    down."""
    weekly_target_m: float | None = None
    first_week: int = 1
    """The first week to check. A rebuild keeps the weeks before it, so their failures do not
    count. Failures with no week always count."""
    recovery_weeks: int | None = None
    """A recovery block of this many weeks. It has no event, and takes the rules of its kind."""
    detail_through: int | None = None
    """The last week of the plan's detail window, as `Plan.detail_through`."""
    niggles: tuple["Niggle", ...] = ()
    """The open niggles, each from today at the latest (`niggles.from_today`)."""
    first_day: date | None = None
    """The first day of a replan, in week `first_week`. The sessions before it stay, so a failure
    of one of them alone does not count."""
    limits: PlanLimits = PlanLimits()


@dataclass(frozen=True)
class ProposalRequest:
    """What Claude needs to propose a plan. A retry holds the previous proposal and its failures.

    An event plan has an event. A maintenance plan has none, and has a weekly volume target in
    meters. A rebuild of an event or a maintenance plan keeps the weeks before `first_week`:
    `kept` holds them, and Claude proposes the weeks from `first_week`.
    """

    event: Event | None
    starts_on: date
    weeks: int
    unit: DistanceUnit
    baseline: BaselineValues
    zones: PaceZones
    template: WeeklyTemplate
    previous: Proposal | None = None
    failures: tuple[GuardrailFailure, ...] = ()
    weight: WeightUnit = WeightUnit.POUNDS
    exercises: tuple[Exercise, ...] = ()
    """The approved exercises that the home gym gear allows, legs first."""
    gear: tuple[str, ...] = ()
    """The names of the home gym gear, added gear included."""
    weekly_target_m: float | None = None
    first_week: int = 1
    kept: Proposal | None = None
    detail_through: int | None = None
    """The last week of the detail window of the plan that a rebuild keeps, as
    `Plan.detail_through`."""
    first_day: date | None = None
    """The first day of a replan. `kept` then holds the sessions before it, and the week rows
    before its week, `first_week`: Claude proposes that week's row again."""
    limits: PlanLimits = PlanLimits()
    plan_type: PlanType | None = None
    """The published plan to follow. `limits` holds its limits."""
    rest_timers: RestTimers = RestTimers()


@dataclass(frozen=True)
class StepsRequest:
    """What Claude needs to give steps to planned hard sessions that have none: the sessions, in
    order, and the runner's unit. A retry holds the failures of the previous answer."""

    sessions: tuple[RunSession, ...]
    unit: DistanceUnit
    failures: tuple[str, ...] = ()


@dataclass(frozen=True)
class LiftRequest:
    """What Claude needs to rebuild one lifting session for an equipment profile.

    `sets` is the working sets of the old session, and the new one keeps them. `heavy_legs` says
    whether heavy legs is allowed. A retry holds the previous session and its failures.
    """

    session: LiftingSession
    profile: EquipmentProfile
    exercises: tuple[Exercise, ...]
    """The exercises that the profile allows, legs first."""
    gear: tuple[str, ...]
    """The names of the home gym gear. The gym profile ignores them: it has every gear."""
    sets: int
    heavy_legs: bool
    max_session_min: int
    weight: WeightUnit
    rest_timers: RestTimers = RestTimers()
    previous: LiftingSession | None = None
    failures: tuple[GuardrailFailure, ...] = ()


class BuildReason(StrEnum):
    """Why a plan build started."""

    NEW_EVENT = "new_event"
    MAINTENANCE = "maintenance"
    EVENT_CHANGE = "event_change"
    TUNE_UPS = "tune_ups"
    TARGET = "target"
    EVENT_REMOVAL = "event_removal"
    AFTER_RECOVERY = "after_recovery"
    TEMPLATE = "template"
    """The runner saved a new weekly template: a replan from today."""
    PLAN_CHANGE = "plan_change"
    """The runner changed the plan type or the long run limits: a replan from today."""


class BuildState(StrEnum):
    RUNNING = "running"
    READY = "ready"
    FAILED = "failed"


@dataclass(frozen=True)
class BuildTry:
    """One failed try of a plan build and the guardrails that its proposal broke."""

    number: int
    failures: tuple[GuardrailFailure, ...]


@dataclass(frozen=True)
class PlanBuild:
    """One plan build. A ready build has a pending plan. Times are UTC with no offset.

    An event build has an event. A maintenance build has a weekly volume target, and the
    maintenance plan that it rebuilds, if one.
    """

    id: int
    event: Event | None
    state: BuildState
    tries: tuple[BuildTry, ...]
    error: str | None
    plan_id: int | None
    started_at: datetime
    finished_at: datetime | None
    kind: PlanKind = PlanKind.EVENT
    weekly_target_m: float | None = None
    base_plan_id: int | None = None
    reason: BuildReason | None = None
    """Why the build started. None for a build before reasons were kept."""
    replan_from: date | None = None
    """The first day of a replan: its plan keeps the base plan's sessions before it."""
    plan_type: PlanType | None = None
    """The plan type of an event build, which its plan takes."""


class RebuildOutcome(StrEnum):
    """What a change to the weekly volume target or the weekly template did to the active
    plan."""

    STARTED = "started"
    """A build of the weeks that have not started, or a replan from today, began. Its plan waits
    for approval."""
    UNCHANGED = "unchanged"
    NO_MAINTENANCE_PLAN = "no_maintenance_plan"
    NO_PLAN = "no_plan"
    RECOVERY = "recovery"
    """A recovery block is active: the maintenance plan after it follows the new template."""
    PLAN_PENDING = "plan_pending"
    BUILD_RUNNING = "build_running"


@dataclass(frozen=True)
class TargetChange:
    """A saved weekly volume target in meters, and the build that it started, if one."""

    weekly_target_m: float
    outcome: RebuildOutcome
    build: PlanBuild | None = None


@dataclass(frozen=True)
class TemplateChange:
    """A saved weekly template, and the replan that it started, if one."""

    template: WeeklyTemplate
    outcome: RebuildOutcome
    build: PlanBuild | None = None


@dataclass(frozen=True)
class PlanChange:
    """A change to the shape of the active plan: its plan type, for an event plan, and the
    runner's long run limits, which the weekly template keeps for every plan. None clears each
    one."""

    plan_type: PlanType | None
    long_run_share_max: float | None
    long_run_max_m: float | None


class AdjustmentKind(StrEnum):
    """Code classifies each adjustment. A minor one applies at once; a major one waits (#26)."""

    MINOR = "minor"
    MAJOR = "major"


class AdjustmentStatus(StrEnum):
    """The status of an adjustment in the log. #25 writes running, applied, failed and skipped;
    #26 adds waiting, approved and rejected, #28 undone, and #30 cancelled."""

    RUNNING = "running"
    APPLIED = "applied"
    FAILED = "failed"
    SKIPPED = "skipped"
    WAITING = "waiting"
    APPROVED = "approved"
    REJECTED = "rejected"
    UNDONE = "undone"
    CANCELLED = "cancelled"
    """The runner cancelled the request while Claude drafted."""
    PROPOSED = "proposed"
    """A weekly review whose next week proposal waits for the runner's approval."""


class MajorRule(StrEnum):
    """The rules that make an adjustment major: it changes weekly volume, the long run
    progression, or the chance of the goal."""

    VOLUME = "volume"
    LONG_RUN = "long_run"
    GOAL = "goal"


@dataclass(frozen=True)
class WeekChange:
    """A skeleton week before and after an adjustment. Distances in meters."""

    number: int
    volume_before_m: float
    volume_after_m: float
    long_run_before_m: float
    long_run_after_m: float


@dataclass(frozen=True)
class SessionMove:
    """A move of the session with the number `index`, from 1, to a day of its own week."""

    index: int
    day: Weekday


@dataclass(frozen=True)
class SessionEdit:
    """A run session with the number `index`, from 1, made shorter, or a hard session made an
    easy run with `easy`. `distance_m` is its new distance."""

    index: int
    distance_m: float
    easy: bool = False


@dataclass(frozen=True)
class AdjustmentProposal:
    """The moves and edits that Claude proposes for a trigger, and the reason for the runner. A
    proposal with edits is major."""

    moves: tuple[SessionMove, ...]
    reason: str
    edits: tuple[SessionEdit, ...] = ()


@dataclass(frozen=True)
class AdjustedSession:
    """A session before and after an adjustment. None stays free for an added or removed one."""

    before: PlanSession | None
    after: PlanSession | None


@dataclass(frozen=True)
class Adjustment:
    """One row of the adjustment log. `kind` is None with no result. `tries` counts the calls to
    Claude, and `failures` the guardrails that each failed try broke. `at` is UTC."""

    id: int
    at: datetime
    plan_id: int
    trigger: TriggerKind
    trigger_on: date | None
    trigger_run_type: RunType | None
    kind: AdjustmentKind | None
    status: AdjustmentStatus
    reason: str
    tries: int
    failures: tuple[BuildTry, ...]
    changes: tuple[AdjustedSession, ...]
    facts: TriggerFacts | None = None
    """None for a row from before the facts were stored."""
    weeks: tuple[WeekChange, ...] = ()
    """The skeleton weeks that a major adjustment changes."""
    rules: frozenset[MajorRule] = frozenset()
    """The rules that make the adjustment major."""
    note: str | None = None
    """The runner's note: on a rejected adjustment, the note of the reject; on the adjustment
    that answers it, the same note."""
    follows_id: int | None = None
    """The rejected adjustment that this one answers."""
    reject_note: str | None = None
    """The runner's note with the reject of this adjustment. It starts the next one, whose
    `note` it becomes."""
    undoes_id: int | None = None
    """The adjustment that this undo puts back. An undo itself cannot be undone."""
    disruption_id: int | None = None
    """The disruption whose rule changes or proposal this row holds."""
    niggle_id: int | None = None
    """The niggle whose rule changes this row holds."""


@dataclass(frozen=True)
class AdjustmentRequest:
    """What Claude needs to propose moves and edits for a trigger, or for the runner's request,
    which has no trigger. `movable` holds the sessions that may change, numbered from 1. A retry
    holds the previous proposal and its failures."""

    plan: Plan
    trigger: Trigger | None
    movable: tuple[PlanSession, ...]
    today: date
    unit: DistanceUnit
    template: WeeklyTemplate
    previous: AdjustmentProposal | None = None
    failures: tuple[GuardrailFailure, ...] = ()
    note: str | None = None
    """The runner's note with the reject of the last proposal: a wish, quoted as data."""
    rejected: tuple[AdjustedSession, ...] = ()
    """The changes of the proposal that the runner rejected with the note."""
    ask: str | None = None
    """The runner's request, cleaned, with no trigger: a wish, quoted as data. It is never
    logged."""
    disruption: Disruption | None = None
    """The new disruption, with no trigger: Claude proposes changes to the weeks near it. Its
    reason is never sent."""


@dataclass(frozen=True)
class AdjustmentLog:
    """The adjustments, newest first, and the calls to Claude in the last 7 days."""

    adjustments: tuple[Adjustment, ...]
    calls_7_days: int
    plan_id: int | None = None
    """The active plan: only its adjustments can be undone."""


@dataclass(frozen=True)
class SavedDisruption:
    """A saved disruption, the log row of its rule changes, None with no change, and its running
    proposal, None with none."""

    disruption: Disruption
    rule_row_id: int | None
    proposal_row_id: int | None


class DisruptionState(StrEnum):
    """Where today is: before the range, in it, or after it. A range with no end is current."""

    UPCOMING = "upcoming"
    CURRENT = "current"
    ENDED = "ended"


@dataclass(frozen=True)
class DisruptionSummary:
    """A disruption for the page: its days (to today with no end), its state, the runs that its
    rules made short and the sessions that they skipped, and its newest proposal, if any."""

    disruption: Disruption
    days: int
    state: DisruptionState
    shortened: int
    skipped: int
    proposal: Adjustment | None
    lost: tuple[RunSession, ...] = ()
    """The long runs and hard sessions that its rules took, as they were, by date."""
    can_carry: bool = False
    """Whether the runner can still carry one of them over: none is carried, and the days for it
    have not passed."""
    carried: Adjustment | None = None
    """The log row of its carried run, until an undo. None with no carried run."""


@dataclass(frozen=True)
class CarryOption:
    """A run that a disruption took, as it was, and the easy runs that it can take the place of,
    by date. With none, `reason` says why."""

    run: RunSession
    targets: tuple[RunSession, ...]
    reason: str | None = None


@dataclass(frozen=True)
class CarryOptions:
    """What the runner can carry over from a disruption. With nothing to carry, `reason` says
    why."""

    runs: tuple[CarryOption, ...]
    reason: str | None = None


@dataclass(frozen=True)
class CarryPreview:
    """What a carry would do: the easy run before and the carried run after, what the runner
    should know first, and the run distance of that calendar week before and after."""

    change: AdjustedSession
    warnings: tuple[str, ...]
    week_starts_on: date
    before_m: float
    after_m: float


@dataclass(frozen=True)
class DeletedDisruption:
    """What deleting a disruption did: the sessions that came back as they were, and those that
    changed since its rules and stay as they are."""

    restored: int
    kept: int


@dataclass(frozen=True)
class DisruptionPreview:
    """What saving a draft disruption would do: each rule change, and the sessions in the range
    that stay. `proposes` says whether Claude would then propose changes to the weeks near it, and
    `empty` that the range holds no session yet."""

    changes: tuple[AdjustedSession, ...]
    kept: tuple[PlanSession, ...]
    proposes: bool
    empty: bool


@dataclass(frozen=True)
class RejectOutcome:
    """The rejected adjustment, and the one that its note starts, None with no note."""

    rejected: Adjustment
    follow_up_id: int | None


class UndoProblem(StrEnum):
    """Why an undo puts nothing back: a session would go back to a day that has passed, every
    session is done or past since, or a run would go back to a day that has another run now."""

    PAST_DAY = "past_day"
    NOTHING_LEFT = "nothing_left"
    RUN_ON_RUN = "run_on_run"


@dataclass(frozen=True)
class Undo:
    """What an undo writes: each open session from now back to its stored before, and each
    skeleton week from now to its value after the undo. `kept` counts the sessions that stay as
    they are: done, past, linked or marked since."""

    changes: tuple[AdjustedSession, ...]
    weeks: tuple[WeekChange, ...]
    kept: int


class MoveProblem(StrEnum):
    """Why a session cannot move by hand to the day: it is a race; it is done, missed, linked or
    marked; its day or the new day is before today; the new day is in another plan week or is
    its own day; or a run would join another run on the new day."""

    RACE = "race"
    DONE = "done"
    PAST_SESSION = "past_session"
    PAST_DAY = "past_day"
    OTHER_WEEK = "other_week"
    SAME_DAY = "same_day"
    RUN_ON_RUN = "run_on_run"


@dataclass(frozen=True)
class ClaudeLogin:
    """The login state of the Claude CLI on the host."""

    logged_in: bool
    method: str | None = None
    expires_at: datetime | None = None


@dataclass(frozen=True)
class ClaudeStatus:
    """The login of the Claude CLI, and the calls to Claude in the last 7 days."""

    login: ClaudeLogin
    calls_7_days: int


class BodyPart(StrEnum):
    FOOT = "foot"
    ANKLE = "ankle"
    ACHILLES = "achilles"
    CALF = "calf"
    SHIN = "shin"
    KNEE = "knee"
    HAMSTRING = "hamstring"
    QUAD = "quad"
    HIP = "hip"
    BACK = "back"


class Side(StrEnum):
    LEFT = "left"
    RIGHT = "right"
    BOTH = "both"


@dataclass(frozen=True)
class Niggle:
    """A minor pain or injury that the runner logs: a body part, a side, a severity from 1 to 10
    and a start date. It is open until `resolved_on`. While it is open, code limits the sessions
    from today on, by rule with no approval."""

    starts_on: date
    body_part: BodyPart
    side: Side
    severity: int
    id: int | None = None
    resolved_on: date | None = None


@dataclass(frozen=True)
class SavedNiggle:
    """A saved niggle, and the log row of its rule changes, None with no change."""

    niggle: Niggle
    rule_row_id: int | None


@dataclass(frozen=True)
class NigglePreview:
    """What saving a niggle would do: the limits of the open niggles with it, each change from
    today on, and the sessions that break them and stay (a race, or a done, linked or marked
    session). `empty` says that nothing changes and nothing stays."""

    limits: tuple[str, ...]
    changes: tuple[AdjustedSession, ...]
    kept: tuple[PlanSession, ...]
    empty: bool


class TrendKind(StrEnum):
    """The kinds of run that the fitness trend reads, by the pace zone that they run in."""

    EASY = "easy"
    THRESHOLD = "threshold"


@dataclass(frozen=True)
class TrendRun:
    """One run that counts in the fitness trend. `value` is the speed in meters per minute per
    beat for an easy run, and the speed in meters per minute for a threshold session."""

    on: date
    kind: TrendKind
    value: float


@dataclass(frozen=True)
class Rep:
    """One rep of a threshold session, as its activity file gives it."""

    distance_m: float
    timer_s: float
    average_hr: int | None


@dataclass(frozen=True)
class TrendWeek:
    """The median VDOT of the runs of one week of the trend, None with no run."""

    monday: date
    vdot: float | None
    runs: int


@dataclass(frozen=True)
class FitnessTrend:
    """The fitness trend at a weekly review.

    `vdot` is the trend, None with too few runs. `step` is the change that the review proposes
    to `current_vdot`, 0 with none. `easy_faster_s_per_km` and `threshold_faster_s_per_km` say
    how much faster, or slower when below 0, the middle of the zone runs at the median of the
    runs of each kind than at the result, None with no run of that kind.
    """

    current_vdot: float
    vdot: float | None
    step: float
    runs: int
    weeks: tuple[TrendWeek, ...]
    easy_faster_s_per_km: float | None = None
    threshold_faster_s_per_km: float | None = None

    @property
    def run_weeks(self) -> int:
        """The weeks of the trend that hold a run."""
        return sum(week.runs > 0 for week in self.weeks)


class NextWeekStatus(StrEnum):
    """Where a next week proposal stands."""

    WAITING = "waiting"
    APPROVED = "approved"
    DECLINED = "declined"
    """The runner kept the current plan."""
    EXPIRED = "expired"
    """The next week started, or the plan changed, before an approval."""


@dataclass(frozen=True)
class WeekRules:
    """The rule changes of a disruption to the sessions that a next week proposal adds, with
    their log text. The sessions get their ids with the approval."""

    disruption: Disruption
    changes: tuple[AdjustedSession, ...]
    reason: str


@dataclass(frozen=True)
class NextWeekChange:
    """What an approval writes to the plan: the sessions entering the detail window of an event
    plan (`detail_through` set), the weeks added by a roll of a maintenance plan (`roll_by`
    set), or nothing."""

    added: Proposal = Proposal((), ())
    detail_through_before: int | None = None
    detail_through: int | None = None
    first_week: int | None = None
    roll_by: int | None = None
    baseline_m: float | None = None
    rules: tuple[WeekRules, ...] = ()


@dataclass(frozen=True)
class NextWeek:
    """The next week proposal of a weekly review, by the id of the review's row. `starts_on`
    is the day from which it holds: the Monday after the reviewed week, or the day of a review
    that ran late. `result` is the result whose VDOT the trend step moves, None with no
    step."""

    adjustment_id: int
    plan_id: int
    starts_on: date
    change: NextWeekChange
    reason: str
    status: NextWeekStatus = NextWeekStatus.WAITING
    trend: FitnessTrend | None = None
    result: Result | None = None

    @property
    def step(self) -> float:
        return 0.0 if self.trend is None else self.trend.step


@dataclass(frozen=True)
class PredictionChange:
    """The predicted range of one race distance before and after a trend step."""

    distance_m: float
    before: Prediction
    after: Prediction


@dataclass(frozen=True)
class NextWeekPreview:
    """A next week proposal with the pace zones and predicted ranges before and after its trend
    step. With no step, `after` holds the zones as they are. No prediction with no baseline."""

    next_week: NextWeek
    before: PaceZones
    after: PaceZones
    predictions: tuple[PredictionChange, ...] = ()
    facts: TriggerFacts | None = None
    """The score of the reviewed week."""
    sessions: tuple[RunSession | LiftingSession, ...] = ()
    """The sessions of the proposed week from `starts_on`: the plan's and the added ones."""
