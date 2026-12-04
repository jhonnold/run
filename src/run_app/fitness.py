"""Current fitness: the weekly volume and longest run of the last full weeks of runs, and the
threshold pace of the pace zones."""

from run_app.baseline import MIN_HISTORY_WEEKS, effective_values
from run_app.models import Baseline, CurrentFitness, FitnessSource, PaceZoneName, PaceZones

FITNESS_WEEKS = 4
"""The full weeks before this week that current fitness comes from."""


def current_fitness(baseline: Baseline, zones: PaceZones) -> CurrentFitness | None:
    """The fitness of the last `FITNESS_WEEKS` full weeks of the baseline chart. A week with no
    runs counts as 0.

    With fewer than `MIN_HISTORY_WEEKS` full weeks of runs, or no run in those weeks, it is the
    baseline with the runner's corrections. None with no baseline. The threshold pace is the
    middle of the threshold zone.
    """
    threshold = next(zone for zone in zones.zones if zone.name == PaceZoneName.THRESHOLD)
    threshold_s_per_km = (threshold.fast_s_per_km + threshold.slow_s_per_km) / 2
    # The chart ends with this week, which has not ended.
    window = baseline.proposed.weeks[-FITNESS_WEEKS - 1 : -1]
    total = sum(week.meters for week in window)
    if baseline.proposed.history_weeks >= MIN_HISTORY_WEEKS and total > 0:
        return CurrentFitness(
            total / FITNESS_WEEKS,
            max(week.longest_m for week in window),
            threshold_s_per_km,
            FitnessSource.RUNS,
        )
    values = effective_values(baseline)
    if values is None:
        return None
    return CurrentFitness(
        values.weekly_distance_m,
        values.longest_run_m,
        threshold_s_per_km,
        FitnessSource.BASELINE,
    )
