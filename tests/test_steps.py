from collections.abc import Callable
from dataclasses import replace
from datetime import UTC, datetime

import pytest

from run_app.guardrails import check, session_minutes
from run_app.models import (
    BodyPart,
    DistanceUnit,
    Guardrail,
    Niggle,
    PaceZoneName,
    RunSession,
    RunStep,
    RunType,
    Side,
    StepKind,
)
from run_app.niggles import niggled
from run_app.plan import ZONE_OF
from run_app.steps import fit_steps, step_problem, step_zone, steps_minutes
from tests.plans import MILE_M, ZONES, context, day, design_plan

MILES = DistanceUnit.MILES
AT = datetime(2026, 12, 4, 18, tzinfo=UTC)


def _tempo(miles: float = 3) -> RunSession:
    """3 mi with 1 mi warm-up, 1.5 mi at threshold and 0.5 mi cool-down."""
    return RunSession(
        day(1, 2),
        RunType.THRESHOLD,
        miles * MILE_M,
        ZONE_OF[RunType.THRESHOLD],
        "3 mi pace run with 1.5 mi at tempo",
        steps=(
            RunStep(StepKind.WARMUP, 1 * MILE_M),
            RunStep(StepKind.WORK, 1.5 * MILE_M),
            RunStep(StepKind.COOLDOWN, 0.5 * MILE_M),
        ),
    )


def test_a_work_step_runs_in_the_session_s_zone_and_the_rest_runs_easy() -> None:
    tempo = _tempo()

    assert [step_zone(step, tempo) for step in tempo.steps] == [
        PaceZoneName.EASY,
        PaceZoneName.THRESHOLD,
        PaceZoneName.EASY,
    ]


def test_repeats_count_the_recoveries_between_them() -> None:
    reps = RunStep(StepKind.WORK, 0.5 * MILE_M, reps=6, recovery_m=0.25 * MILE_M)

    assert reps.length_m == pytest.approx(4.25 * MILE_M)


def _reversed(s: RunSession) -> RunSession:
    return replace(s, steps=s.steps[::-1])


def _no_work(s: RunSession) -> RunSession:
    return replace(s, steps=(s.steps[0], s.steps[2]))


def _longer(s: RunSession) -> RunSession:
    return replace(s, distance_m=4 * MILE_M)


def _easy(s: RunSession) -> RunSession:
    return replace(s, run_type=RunType.EASY)


def _bare(s: RunSession) -> RunSession:
    return replace(s, steps=())


def _same(s: RunSession) -> RunSession:
    return s


@pytest.mark.parametrize(
    ("change", "problem"),
    [
        (_same, None),
        (_bare, None),
        (_reversed, "Only the last step may be a cool-down."),
        (_no_work, "A hard session needs at least one work step."),
        (_longer, "The steps add up to 4.83 km; the session is 6.44 km."),
        (_easy, "A easy run has no steps."),
    ],
    ids=["valid", "none from before steps", "order", "no work", "sum", "easy run"],
)
def test_the_steps_of_a_session_are_checked(
    change: Callable[[RunSession], RunSession], problem: str | None
) -> None:
    assert step_problem(change(_tempo())) == problem


def test_the_steps_guardrail_names_the_run() -> None:
    plan = design_plan()
    broken = replace(plan.sessions[1], distance_m=plan.sessions[1].distance_m + MILE_M)
    proposal = replace(plan, sessions=(plan.sessions[0], broken, *plan.sessions[2:]))

    failures = [f for f in check(proposal, context()) if f.guardrail is Guardrail.STEPS]

    assert [(f.week, f.detail.split(":")[0]) for f in failures] == [
        (1, f"The threshold run on {broken.on}")
    ]


def test_a_shorter_session_takes_the_change_from_its_warm_up_and_cool_down() -> None:
    steps = fit_steps(_tempo().steps, 2.5 * MILE_M, MILES)

    assert [round(s.distance_m / MILE_M, 2) for s in steps] == [0.7, 1.5, 0.3]


def test_a_session_too_short_for_its_work_scales_every_step() -> None:
    steps = fit_steps(_tempo().steps, 1.5 * MILE_M, MILES)

    assert [round(s.distance_m / MILE_M, 2) for s in steps] == [0.5, 0.75, 0.25]


def test_the_minutes_of_the_steps_run_each_step_at_its_zone() -> None:
    tempo = _tempo()
    easy = next(z for z in ZONES.zones if z.name is PaceZoneName.EASY)
    threshold = next(z for z in ZONES.zones if z.name is PaceZoneName.THRESHOLD)
    km = MILE_M / 1000

    minutes = steps_minutes(tempo, ZONES, slow=True)

    expected = (1.5 * km * easy.slow_s_per_km + 1.5 * km * threshold.slow_s_per_km) / 60
    assert minutes == pytest.approx(expected)
    assert session_minutes(tempo, ZONES) == pytest.approx(expected)


def test_a_severe_niggle_makes_a_hard_session_easy_with_no_steps() -> None:
    severe = Niggle(day(1, 0), BodyPart.ACHILLES, Side.LEFT, 6)

    after = niggled(_tempo(), (severe,), ZONES, MILES)

    assert (after.run_type, after.steps) == (RunType.EASY, ())
