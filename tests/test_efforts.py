import pytest

from run_app.managers.efforts import best_efforts
from run_app.models import EffortDistance, LatLon, Sample
from run_app.units import METERS_PER_MILE

HERE = LatLon(32.2, -110.9)


def run(*legs: tuple[float, float], start_m: float = 0.0, gps: bool = True) -> list[Sample]:
    """Samples every second over legs of (meters, seconds); a leg of 0 meters is a pause."""
    samples = [Sample(timer_s=0.0, elapsed_s=0.0, distance_m=start_m, position=HERE)]
    for meters, seconds in legs:
        last = samples[-1]
        steps = round(seconds)
        samples.extend(
            Sample(
                timer_s=last.timer_s + (step if meters else 0),
                elapsed_s=(last.elapsed_s or 0.0) + step,
                distance_m=(last.distance_m or 0.0) + meters * step / steps,
                position=HERE if gps else None,
            )
            for step in range(1, steps + 1)
        )
    return samples


def times(samples: list[Sample]) -> dict[EffortDistance, float]:
    return {e.distance: e.elapsed_s for e in best_efforts(samples)}


def test_an_even_run_gives_each_distance_it_covers_at_its_pace() -> None:
    # 5K at 4:00/km.
    efforts = times(run((5000.0, 1200.0)))

    assert set(efforts) == {
        EffortDistance.QUARTER_MILE,
        EffortDistance.HALF_MILE,
        EffortDistance.MILE,
        EffortDistance.TWO_MILES,
        EffortDistance.FIVE_K,
    }
    assert efforts[EffortDistance.MILE] == pytest.approx(METERS_PER_MILE * 0.24)
    assert efforts[EffortDistance.FIVE_K] == pytest.approx(1200.0)


def test_the_fastest_stretch_wins_wherever_it_is_in_the_run() -> None:
    # Easy, then a fast mile at 5:00, then easy.
    efforts = times(run((2000.0, 600.0), (METERS_PER_MILE, 300.0), (2000.0, 600.0)))

    assert efforts[EffortDistance.MILE] == pytest.approx(300.0, abs=0.5)
    assert efforts[EffortDistance.QUARTER_MILE] == pytest.approx(75.0, abs=0.5)


def test_a_pause_within_the_stretch_counts() -> None:
    efforts = times(run((2500.0, 600.0), (0.0, 120.0), (2500.0, 600.0)))

    assert efforts[EffortDistance.FIVE_K] == pytest.approx(1320.0)


def test_a_stretch_faster_than_the_world_record_is_skipped() -> None:
    # A GPS spike: 400 m in 10 s inside an easy run.
    efforts = times(run((1000.0, 300.0), (400.0, 10.0), (1000.0, 300.0)))

    assert efforts[EffortDistance.QUARTER_MILE] > 43.0


def test_a_run_with_no_gps_track_has_no_best_efforts() -> None:
    assert best_efforts(run((5000.0, 1200.0), gps=False)[1:]) == ()


def test_samples_with_no_distance_or_clock_time_are_left_out() -> None:
    samples = [
        Sample(timer_s=0.0, position=HERE),
        *run((METERS_PER_MILE, 400.0)),
        Sample(timer_s=500.0, distance_m=9999.0, position=HERE),
    ]

    assert times(samples) == pytest.approx(
        {
            EffortDistance.QUARTER_MILE: 100.0,
            EffortDistance.HALF_MILE: 200.0,
            EffortDistance.MILE: 400.0,
        }
    )
