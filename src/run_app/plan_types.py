"""The catalog of plan types: published training plans that a plan follows. Each value comes from
the plan's own page or sheet, read as `docs/plan-types.md` says, which also gives the source of
each one. Code takes the limits of a plan from its plan type: the long run share, the longest
long run and the taper. The rest guides Claude."""

from dataclasses import dataclass

from run_app.guardrail_limits import WEEKLY_INCREASE_MAX, long_run_max_m, long_run_share_max
from run_app.models import PaceZoneName, PaceZones, PlanLimits, PlanType, WeeklyTemplate
from run_app.units import METERS_PER_MILE

MARATHON_M = 42_195.0
HALF_M = 21_097.5
TEN_K_M = 10_000.0
FIVE_K_M = 5_000.0


@dataclass(frozen=True)
class PlanTypeSpec:
    """A published plan. Distances are in meters.

    `phases` holds the weeks of base, build, peak and taper, in that order: the taper counts the
    event week. `long_run_max_m` is the peak long run, and `peak_long_runs` how many runs reach
    it. `long_run_share_max` is the most share of its week that a long run takes in the plan.
    `taper_week_max` is the most share of the week before that a taper week takes, or None when
    the default limit holds it. `start_m` is the volume of week 1, and `peak_m` the most volume of
    a week.
    """

    name: str
    distance_m: float
    phases: tuple[int, int, int, int]
    long_run_max_m: float
    peak_long_runs: int
    long_run_share_max: float
    taper_week_max: float | None
    hard_sessions: int
    start_m: float
    peak_m: float
    source: str

    @property
    def weeks(self) -> int:
        """The weeks of the published plan."""
        return sum(self.phases)

    @property
    def min_weeks(self) -> int:
        """The fewest weeks of a plan of this type: the peak, the taper and one build week."""
        return self.phases[2] + self.phases[3] + 1

    @property
    def taper_weeks(self) -> int:
        """The taper weeks, the event week included."""
        return self.phases[3]


def _mi(miles: float) -> float:
    return miles * METERS_PER_MILE


_HIGDON = "https://www.halhigdon.com/training-programs"
_HANSONS = "https://s3.us-central-1.wasabisys.com/hansons"

PLAN_TYPES: dict[PlanType, PlanTypeSpec] = {
    PlanType.HIGDON_MARATHON_NOVICE_1: PlanTypeSpec(
        "Hal Higdon Novice 1",
        MARATHON_M,
        (7, 7, 1, 3),
        _mi(20),
        1,
        0.52,
        None,
        0,
        _mi(15),
        _mi(40),
        f"{_HIGDON}/marathon-training/novice-1-marathon/",
    ),
    PlanType.HIGDON_MARATHON_NOVICE_2: PlanTypeSpec(
        "Hal Higdon Novice 2",
        MARATHON_M,
        (0, 14, 1, 3),
        _mi(20),
        1,
        0.58,
        None,
        1,
        _mi(19),
        _mi(36),
        f"{_HIGDON}/marathon-training/novice-2-marathon/",
    ),
    PlanType.HIGDON_MARATHON_INTERMEDIATE_1: PlanTypeSpec(
        "Hal Higdon Intermediate 1",
        MARATHON_M,
        (0, 12, 3, 3),
        _mi(20),
        2,
        0.47,
        None,
        1,
        _mi(24),
        _mi(44),
        f"{_HIGDON}/marathon-training/intermediate-1-marathon/",
    ),
    PlanType.HIGDON_MARATHON_INTERMEDIATE_2: PlanTypeSpec(
        "Hal Higdon Intermediate 2",
        MARATHON_M,
        (0, 10, 5, 3),
        _mi(20),
        3,
        0.43,
        None,
        1,
        _mi(26),
        _mi(50),
        f"{_HIGDON}/marathon-training/intermediate-2-marathon/",
    ),
    PlanType.HIGDON_MARATHON_ADVANCED_1: PlanTypeSpec(
        "Hal Higdon Advanced 1",
        MARATHON_M,
        (0, 10, 5, 3),
        _mi(20),
        3,
        0.44,
        None,
        2,
        _mi(26),
        _mi(50),
        f"{_HIGDON}/marathon-training/advanced-1-marathon/",
    ),
    PlanType.HANSONS_MARATHON_BEGINNER: PlanTypeSpec(
        "Hansons Beginner",
        MARATHON_M,
        (5, 5, 5, 3),
        _mi(16),
        3,
        0.34,
        0.98,
        2,
        _mi(12),
        _mi(57.5),
        f"{_HANSONS}/Beginner_Marathon_-_new.pdf",
    ),
    PlanType.HANSONS_MARATHON_ADVANCED: PlanTypeSpec(
        "Hansons Advanced",
        MARATHON_M,
        (1, 9, 5, 3),
        _mi(16),
        3,
        0.27,
        0.98,
        2,
        _mi(38),
        _mi(61.5),
        f"{_HANSONS}/Advanced_Marathon_-_new.pdf",
    ),
    PlanType.HIGDON_HALF_NOVICE_1: PlanTypeSpec(
        "Hal Higdon Novice 1",
        HALF_M,
        (5, 5, 1, 1),
        _mi(10),
        1,
        0.44,
        None,
        0,
        _mi(12),
        _mi(23),
        f"{_HIGDON}/half-marathon-training/novice-1-half-marathon/",
    ),
    PlanType.HIGDON_HALF_INTERMEDIATE_1: PlanTypeSpec(
        "Hal Higdon Intermediate 1",
        HALF_M,
        (1, 9, 1, 1),
        _mi(12),
        1,
        0.40,
        None,
        2,
        _mi(17),
        _mi(34),
        f"{_HIGDON}/half-marathon-training/intermediate-1-half-marathon/",
    ),
    PlanType.HANSONS_HALF_BEGINNER: PlanTypeSpec(
        "Hansons Beginner",
        HALF_M,
        (4, 5, 7, 2),
        _mi(12),
        4,
        0.40,
        0.90,
        2,
        _mi(10),
        _mi(47),
        f"{_HANSONS}/Beginner_Half_Marathon_-_3.15.pdf",
    ),
    PlanType.HANSONS_HALF_ADVANCED: PlanTypeSpec(
        "Hansons Advanced",
        HALF_M,
        (1, 10, 5, 2),
        _mi(14),
        3,
        0.36,
        0.88,
        2,
        _mi(17),
        _mi(50),
        f"{_HANSONS}/Advanced_Half_Marathon_-_3.15.pdf",
    ),
    PlanType.RUNNERS_WORLD_HALF_BREAK_130: PlanTypeSpec(
        "Runner's World Break 1:30",
        HALF_M,
        (0, 6, 2, 2),
        _mi(16),
        1,
        0.39,
        0.96,
        2,
        _mi(27.5),
        _mi(41),
        "https://hmg-prod.s3.amazonaws.com/files/rw-halfmarathon-break130-3-1546614068.pdf",
    ),
    PlanType.HIGDON_10K_NOVICE: PlanTypeSpec(
        "Hal Higdon Novice",
        TEN_K_M,
        (3, 3, 1, 1),
        _mi(5.5),
        1,
        0.53,
        None,
        0,
        _mi(7.5),
        _mi(10.5),
        f"{_HIGDON}/10k-training/novice-10k/",
    ),
    PlanType.HIGDON_10K_INTERMEDIATE: PlanTypeSpec(
        "Hal Higdon Intermediate",
        TEN_K_M,
        (0, 6, 1, 1),
        _mi(8),
        1,
        0.39,
        None,
        1,
        _mi(13),
        _mi(21),
        f"{_HIGDON}/10k-training/intermediate-10k/",
    ),
    PlanType.HIGDON_5K_NOVICE: PlanTypeSpec(
        "Hal Higdon Novice",
        FIVE_K_M,
        (3, 3, 1, 1),
        _mi(3),
        1,
        0.38,
        None,
        0,
        _mi(4.5),
        _mi(8),
        f"{_HIGDON}/5k-training/novice-5k/",
    ),
    PlanType.HIGDON_5K_INTERMEDIATE: PlanTypeSpec(
        "Hal Higdon Intermediate",
        FIVE_K_M,
        (0, 5, 2, 1),
        _mi(7),
        2,
        0.39,
        None,
        2,
        _mi(14),
        _mi(18),
        f"{_HIGDON}/5k-training/intermediate-5k/",
    ),
}
"""Every plan type, with the values of its published plan."""


def reachable_long_run_m(
    plan_type: PlanType,
    template: WeeklyTemplate,
    zones: PaceZones,
    baseline_weekly_m: float,
    weeks: int,
) -> float:
    """About the longest long run that a plan of `weeks` weeks of the plan type can reach, in
    meters: within the long run time at the slow end of the easy zone, within the long run share
    of a week that the other run days can carry at the session length, within 10% more volume
    each week before the taper, and within the longest long run."""
    spec, limits = PLAN_TYPES[plan_type], plan_limits(plan_type)
    share = long_run_share_max(template, limits)
    slow = next(z.slow_s_per_km for z in zones.zones if z.name is PaceZoneName.EASY)
    meters_per_min = 1000 / slow * 60
    others = len(template.run_days - {template.long_run_day})
    carried = share / (1 - share) * others * template.max_session_min * meters_per_min
    growth = (1 + WEEKLY_INCREASE_MAX) ** max(weeks - spec.taper_weeks, 0)
    most = long_run_max_m(template, limits)
    return min(
        template.max_long_run_min * meters_per_min,
        carried,
        share * baseline_weekly_m * growth,
        spec.long_run_max_m if most is None else most,
    )


def plan_limits(plan_type: PlanType | None) -> PlanLimits:
    """The limits that the plan type sets. A plan with no plan type takes the defaults."""
    if plan_type is None:
        return PlanLimits()
    spec = PLAN_TYPES[plan_type]
    return PlanLimits(
        long_run_share_max=spec.long_run_share_max,
        long_run_max_m=spec.long_run_max_m,
        taper_weeks=spec.taper_weeks,
        taper_week_max=spec.taper_week_max,
        phases=spec.phases,
    )
