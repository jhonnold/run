import pytest

from run_app.guardrail_limits import phase_layout
from run_app.models import Phase, PlanLimits, PlanType
from run_app.plan_types import PLAN_TYPES, plan_limits
from run_app.units import METERS_PER_MILE


def test_every_plan_type_has_published_values() -> None:
    assert set(PLAN_TYPES) == set(PlanType)
    for spec in PLAN_TYPES.values():
        assert spec.taper_weeks >= 1
        assert 0 < spec.long_run_share_max < 1
        assert spec.long_run_max_m < spec.peak_m
        assert spec.start_m <= spec.peak_m
        assert spec.taper_week_max is None or 0.85 < spec.taper_week_max < 1
        assert spec.source.startswith("https://")


def test_a_plan_type_sets_the_long_run_limits_and_the_taper() -> None:
    assert plan_limits(None) == PlanLimits()
    assert plan_limits(PlanType.HIGDON_MARATHON_INTERMEDIATE_1) == PlanLimits(
        long_run_share_max=0.47,
        long_run_max_m=20 * METERS_PER_MILE,
        taper_weeks=3,
        phases=(0, 12, 3, 3),
    )
    hansons = plan_limits(PlanType.HANSONS_MARATHON_BEGINNER)
    assert (hansons.long_run_max_m, hansons.taper_weeks, hansons.taper_week_max) == (
        pytest.approx(16 * METERS_PER_MILE),
        3,
        0.98,
    )


B, U, P, T = Phase.BASE, Phase.BUILD, Phase.PEAK, Phase.TAPER


@pytest.mark.parametrize(
    ("plan_type", "weeks", "layout"),
    [
        # The published 18 weeks: 5 base, 5 build, 5 peak and 3 taper.
        pytest.param(
            PlanType.HANSONS_MARATHON_BEGINNER, 18, (B,) * 5 + (U,) * 5 + (P,) * 5 + (T,) * 3
        ),
        # 4 weeks fewer: base and build share the 6 weeks before the peak.
        pytest.param(
            PlanType.HANSONS_MARATHON_BEGINNER, 14, (B,) * 3 + (U,) * 3 + (P,) * 5 + (T,) * 3
        ),
        # 4 weeks more, and no base in the published plan.
        pytest.param(PlanType.HIGDON_MARATHON_INTERMEDIATE_2, 22, (U,) * 14 + (P,) * 5 + (T,) * 3),
        # The least weeks: one build week before the peak and the taper.
        pytest.param(PlanType.HIGDON_5K_NOVICE, 3, (U, P, T)),
        pytest.param(PlanType.HIGDON_5K_NOVICE, 2, None),
    ],
)
def test_the_phases_keep_the_peak_and_the_taper_and_share_the_other_weeks(
    plan_type: PlanType, weeks: int, layout: tuple[Phase, ...] | None
) -> None:
    assert phase_layout(PLAN_TYPES[plan_type].phases, weeks) == layout
