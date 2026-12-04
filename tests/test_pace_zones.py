from datetime import date

import pytest

from run_app.models import PaceZoneName, Result
from run_app.pace_zones import latest, pace_zones, vdot

TEN_K = Result(distance_m=10_000, duration_s=2650, run_on=date(2026, 11, 22), name="10K")
FIVE_K = Result(distance_m=5000, duration_s=1200, run_on=date(2026, 11, 29), name="Park 5K")


def test_the_vdot_matches_the_daniels_tables() -> None:
    # The tables put a 19:57 5K at VDOT 50 and a 3:29:22 marathon at VDOT 45.
    assert vdot(5000, 1197) == pytest.approx(49.95, abs=0.01)
    assert vdot(42_195, 12_600) == pytest.approx(44.55, abs=0.01)


@pytest.mark.parametrize(
    ("result", "expected_vdot", "paces"),
    [
        (
            TEN_K,
            46.2630,
            [(374.22, 312.45), (284.89, 271.75), (255.43, 245.04), (235.54, 226.82)],
        ),
        (
            FIVE_K,
            49.8062,
            [(352.98, 294.45), (268.41, 256.00), (240.61, 230.81), (221.86, 213.65)],
        ),
    ],
)
def test_the_zones_of_known_results(
    result: Result, expected_vdot: float, paces: list[tuple[float, float]]
) -> None:
    zones = pace_zones(result)

    assert zones.result == result
    assert zones.vdot == pytest.approx(expected_vdot, abs=0.0001)
    assert [zone.name for zone in zones.zones] == list(PaceZoneName)
    assert [(zone.slow_s_per_km, zone.fast_s_per_km) for zone in zones.zones] == [
        (pytest.approx(slow, abs=0.01), pytest.approx(fast, abs=0.01)) for slow, fast in paces
    ]


def test_the_same_result_gives_the_same_zones() -> None:
    assert pace_zones(TEN_K) == pace_zones(Result(10_000, 2650, date(2026, 11, 22), "10K"))


def test_a_faster_result_gives_faster_zones() -> None:
    slower = pace_zones(TEN_K).zones
    faster = pace_zones(Result(10_000, 2500, TEN_K.run_on, "10K")).zones

    for old, new in zip(slower, faster, strict=True):
        assert new.fast_s_per_km < old.fast_s_per_km


def test_latest_picks_the_latest_date_and_a_tie_goes_to_the_last_logged() -> None:
    same_day = Result(5000, 1180, FIVE_K.run_on, "Parkrun")

    assert latest([]) is None
    assert latest([FIVE_K, TEN_K]) == FIVE_K
    assert latest([FIVE_K, same_day, TEN_K]) == same_day
