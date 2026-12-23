"""The values of the guardrails, and the limits of a disruption. The Plan page shows them and the
prompt quotes them."""

from run_app.models import BodyPart, ExerciseKey, Phase, PlanLimits, WeeklyTemplate

TOLERANCE = 0.005
"""Every limit allows this share more, so that the rounding of meters cannot tip a plan over."""

WEEKLY_INCREASE_MAX = 0.10
"""A week may be at most this share above the highest earlier week. The baseline is week 0."""

START_VOLUME_MIN = 0.75
"""Week 1 of an event plan is at least this share of the baseline weekly volume, week 0."""

LONG_RUN_SHARE_MAX = 1 / 3
"""The long run may be at most this share of its week's volume. The event week is exempt."""

LONG_RUN_SHARE_LIMITS = (0.25, 0.5)
"""The lowest and highest long run share that the runner may set in place of the default."""

LONG_RUN_MAX_LIMITS_M = (8_000.0, 42_195.0)
"""The shortest and longest longest long run that the runner may set, in meters."""

MAX_HARD_DAYS_IN_A_ROW = 1
"""Hard sessions may fall on this many consecutive days at most."""

TUNE_UP_EASY_DAYS = 1
"""No hard session falls on this many days before a tune-up race."""

TAPER_WEEKS: tuple[tuple[float, int], ...] = ((10_000, 2), (21_100, 3), (42_195, 4))
"""The taper weeks before an event, the event week included, by the most distance in meters."""

TAPER_WEEK_MAX = 0.85
"""Each taper week may be at most this share of the week before."""

REDUCED_RUN_MAX_MIN = 30
"""In a reduced disruption, each run is easy and lasts at most this many minutes."""

VOLUME_MATCH = 0.10
"""The sessions of a detail week add up to its skeleton volume, give or take this share."""

HEAVY_LEG_SETS = 6
"""A lifting session with at least this many sets of legs exercises under load is heavy legs."""

LIFTING_DROP_MAX = 0.75
"""The lifting load of each peak and taper week is at most this share of the lowest build week
with lifting."""

MINUTES_PER_SET = 2.5
"""Code takes this many minutes for each set of a lifting session, rest included."""

LONG_RUN_MATCH = 0.05
"""The long run session matches its skeleton long run, give or take this share. The long run of
the event week matches the event distance."""

WEEKLY_TARGET_MATCH = 0.10
"""Each week of a maintenance plan is at least its aim less this share, and at most the weekly
volume target plus this share. The aim is the target, or `WEEKLY_INCREASE_MAX` over the highest
earlier week when that is lower: see `weekly_aims`."""

LIGHT_QUALITY_SHARE_MAX = 0.20
"""The light quality session, one threshold run, is at most this share of its week's volume."""

MAINTENANCE_LIFTS = 2
"""The lifting sessions of each week of a maintenance plan, or fewer when the week has fewer
lifting days outside a disruption. None with no approved exercises."""

DISRUPTION_MAX_DAYS = 28
"""A disruption lasts at most this many days, both ends included."""

DISRUPTION_MAX_AHEAD_DAYS = 365
"""A disruption starts at most this many days after today."""

DISRUPTION_REASON_MAX = 60
"""The reason of a disruption holds at most this many characters, on one line."""

DISRUPTION_PROPOSAL_MIN_DAYS = 4
"""After a disruption of at least this many days, Claude proposes changes to the weeks near it."""

DISRUPTION_NEARBY_WEEKS = 1
"""The weeks near a disruption: this many before its first week and after its last week."""

DISRUPTION_CARRY_DAYS = 3
"""The runner can carry a run over to a day at most this many days after the disruption."""

CARRY_WEEK_OVER = 0.10
"""A carried run that takes its calendar week more than this over the skeleton volume gets a
warning. It blocks nothing."""

SICK_BACKDATE_DAYS = 7
"""A sick entry starts today or at most this many days before."""

SICK_RAMP_DAYS = 7
"""After a sick entry, the ramp eases this many days: easy runs only."""

SICK_RAMP_SHARE = 0.7
"""The runs of the ramp add up to at most this share of the volume of the week before the sick
entry."""

NIGGLE_SEVERITY_MAX = 10
"""The severity of a niggle runs from 1 to this."""

NIGGLE_HARD_SEVERITY = 6
"""From this severity, an open niggle allows no hard session, and each run lasts at most
`NIGGLE_SEVERE_RUN_MAX_MIN`."""

NIGGLE_LONG_RUN_MAX_MIN = 75
"""While a niggle is open, a long run lasts at most this many minutes at the slow end of the easy
zone."""

NIGGLE_SEVERE_RUN_MAX_MIN = 45
"""From `NIGGLE_HARD_SEVERITY`, each run lasts at most this many minutes at the slow end of the
easy zone."""

NIGGLE_WORDS = ("hill", "stride")
"""While a niggle is open, no run holds these words in its description: no hills and no strides.
"Hills", "uphill", "downhill" and "strides" match too."""

NIGGLE_BACKDATE_DAYS = 28
"""A niggle starts today or at most this many days before."""

_LOWER_LEG = frozenset(
    {
        ExerciseKey.BOX_JUMP,
        ExerciseKey.SINGLE_LEG_CALF_RAISE,
        ExerciseKey.STEP_UP,
        ExerciseKey.BULGARIAN_SPLIT_SQUAT,
        ExerciseKey.REVERSE_LUNGE,
    }
)
NIGGLE_EXERCISES: dict[BodyPart, frozenset[ExerciseKey]] = {
    BodyPart.FOOT: _LOWER_LEG,
    BodyPart.ANKLE: _LOWER_LEG,
    BodyPart.ACHILLES: _LOWER_LEG,
    BodyPart.CALF: _LOWER_LEG,
    BodyPart.SHIN: _LOWER_LEG,
    BodyPart.KNEE: frozenset(
        {
            ExerciseKey.BACK_SQUAT,
            ExerciseKey.GOBLET_SQUAT,
            ExerciseKey.LEG_PRESS,
            ExerciseKey.BULGARIAN_SPLIT_SQUAT,
            ExerciseKey.REVERSE_LUNGE,
            ExerciseKey.STEP_UP,
            ExerciseKey.BOX_JUMP,
        }
    ),
    BodyPart.HAMSTRING: frozenset(
        {
            ExerciseKey.ROMANIAN_DEADLIFT,
            ExerciseKey.KETTLEBELL_SWING,
            ExerciseKey.SINGLE_LEG_GLUTE_BRIDGE,
            ExerciseKey.BOX_JUMP,
        }
    ),
    BodyPart.QUAD: frozenset(
        {
            ExerciseKey.BACK_SQUAT,
            ExerciseKey.GOBLET_SQUAT,
            ExerciseKey.LEG_PRESS,
            ExerciseKey.BULGARIAN_SPLIT_SQUAT,
            ExerciseKey.STEP_UP,
            ExerciseKey.BOX_JUMP,
        }
    ),
    BodyPart.HIP: frozenset(
        {
            ExerciseKey.COPENHAGEN_PLANK,
            ExerciseKey.BANDED_LATERAL_WALK,
            ExerciseKey.BULGARIAN_SPLIT_SQUAT,
            ExerciseKey.REVERSE_LUNGE,
            ExerciseKey.BOX_JUMP,
        }
    ),
    BodyPart.BACK: frozenset(
        {
            ExerciseKey.BACK_SQUAT,
            ExerciseKey.ROMANIAN_DEADLIFT,
            ExerciseKey.KETTLEBELL_SWING,
            ExerciseKey.SUITCASE_CARRY,
            ExerciseKey.OVERHEAD_PRESS,
        }
    ),
}
"""The lifting exercises that load each body part. An open niggle removes them from each lifting
session. The side does not change them."""


def taper_weeks(distance_m: float, limits: PlanLimits) -> int:
    """The taper weeks for an event of `distance_m`, the event week included: the plan type's, or
    those for the distance."""
    if limits.taper_weeks is not None:
        return limits.taper_weeks
    for most_m, weeks in TAPER_WEEKS:
        if distance_m <= most_m:
            return weeks
    return TAPER_WEEKS[-1][1]


def phase_layout(phases: tuple[int, int, int, int], weeks: int) -> tuple[Phase, ...] | None:
    """The phase of each week of a plan of `weeks` weeks, from the base, build, peak and taper
    weeks of a published plan, or None when the plan has too few weeks. The peak and the taper
    keep their published weeks. Base and build share the other weeks in the published
    proportion, with at least one build week."""
    base, build, peak, taper = phases
    rest = weeks - peak - taper
    if rest < 1:
        return None
    bases = min(round(rest * base / (base + build)), rest - 1)
    return (
        (Phase.BASE,) * bases
        + (Phase.BUILD,) * (rest - bases)
        + (Phase.PEAK,) * peak
        + (Phase.TAPER,) * taper
    )


def taper_week_max(limits: PlanLimits) -> float:
    """The most share of the week before that each taper week may be: the plan type's, or the
    default."""
    return TAPER_WEEK_MAX if limits.taper_week_max is None else limits.taper_week_max


def long_run_share_max(template: WeeklyTemplate, limits: PlanLimits) -> float:
    """The most share of its week that the long run may be: the runner's, the plan type's, or the
    default."""
    for share in (template.long_run_share_max, limits.long_run_share_max):
        if share is not None:
            return share
    return LONG_RUN_SHARE_MAX


def long_run_max_m(template: WeeklyTemplate, limits: PlanLimits) -> float | None:
    """The longest long run in meters: the runner's, the plan type's, or none."""
    most = template.long_run_max_m
    return limits.long_run_max_m if most is None else most


def within(value: float, limit: float) -> bool:
    """Whether `value` is at most `limit`, with the tolerance."""
    return value <= limit * (1 + TOLERANCE)


def weekly_aims(
    baseline_m: float, target_m: float, volumes: list[tuple[int, float]], first_week: int
) -> dict[int, float]:
    """The aim of each week from `first_week`, from (number, volume) pairs. A week before
    `first_week` has started and counts by its volume only; a later week by its volume or aim."""
    aims: dict[int, float] = {}
    level = baseline_m
    for number, volume in sorted(volumes):
        if number >= first_week:
            aims[number] = (
                target_m if level <= 0 else min(target_m, level * (1 + WEEKLY_INCREASE_MAX))
            )
        level = max(level, volume, aims.get(number, 0.0))
    return aims
