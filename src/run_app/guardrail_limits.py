"""The values of the guardrails, and the limits of a disruption. The Plan page shows them and the
prompt quotes them."""

TOLERANCE = 0.005
"""Every limit allows this share more, so that the rounding of meters cannot tip a plan over."""

WEEKLY_INCREASE_MAX = 0.10
"""A week may be at most this share above the highest earlier week. The baseline is week 0."""

START_VOLUME_MIN = 0.75
"""Week 1 of an event plan is at least this share of the baseline weekly volume, week 0."""

LONG_RUN_SHARE_MAX = 1 / 3
"""The long run may be at most this share of its week's volume. The event week is exempt."""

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

SICK_BACKDATE_DAYS = 7
"""A sick entry starts today or at most this many days before."""

SICK_RAMP_DAYS = 7
"""After a sick entry, the ramp eases this many days: easy runs only."""

SICK_RAMP_SHARE = 0.7
"""The runs of the ramp add up to at most this share of the volume of the week before the sick
entry."""


def taper_weeks(distance_m: float) -> int:
    """The taper weeks for an event of `distance_m`, the event week included."""
    for most_m, weeks in TAPER_WEEKS:
        if distance_m <= most_m:
            return weeks
    return TAPER_WEEKS[-1][1]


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
