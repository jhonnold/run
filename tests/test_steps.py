from collections.abc import Callable
from dataclasses import replace
from datetime import UTC, date, datetime
from typing import TYPE_CHECKING

import pytest
from sqlalchemy import Engine

from run_app.adapters.claude_fake import GeneratedProposer
from run_app.adapters.claude_steps_prompt import parse_steps, steps_schema, steps_user_prompt
from run_app.adapters.db import SqlPlanBuildStore, SqlPlanStore
from run_app.errors import ClaudeUnavailableError, InvalidProposalError
from run_app.guardrails import check, session_minutes
from run_app.managers.settings import SettingsManager
from run_app.managers.steps import StepsManager, StepsProposer, StepsStore
from run_app.models import (
    BodyPart,
    DistanceUnit,
    Guardrail,
    Lap,
    LapMatching,
    LegKind,
    Niggle,
    PaceZone,
    PaceZoneName,
    PaceZones,
    Plan,
    Proposal,
    Result,
    RunSession,
    RunStep,
    RunType,
    SessionState,
    Side,
    StepKind,
    StepsRequest,
    Units,
    WeightUnit,
)
from run_app.niggles import niggled
from run_app.plan import ZONE_OF
from run_app.steps import (
    STEP_RUNS,
    fit_steps,
    match_laps,
    matching_fits,
    step_legs,
    step_problem,
    step_zone,
    steps_minutes,
)
from tests.fakes import FakePlanBuildStore, FakePlanStore, FakeSettingsStore
from tests.plans import HALF, MILE_M, STARTS_ON, ZONES, active, context, day, design_plan

if TYPE_CHECKING:
    from pydantic import JsonValue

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


def _request(*sessions: RunSession) -> StepsRequest:
    return StepsRequest(sessions, MILES)


def test_a_steps_answer_turns_into_meters_for_each_numbered_session() -> None:
    bare = replace(_tempo(), steps=())
    answer = {
        "sessions": [
            {
                "number": 1,
                "steps": [
                    {"kind": "warmup", "distance": 1, "reps": 1, "recovery": 0},
                    {"kind": "work", "distance": 1.5, "reps": 1, "recovery": 0},
                    {"kind": "cooldown", "distance": 0.5, "reps": 1, "recovery": 0},
                ],
            }
        ]
    }

    (session,) = parse_steps(answer, _request(bare))

    assert session == _tempo()


def test_a_steps_answer_must_number_each_session_once() -> None:
    bare = replace(_tempo(), steps=())
    step: JsonValue = {"kind": "work", "distance": 3, "reps": 1, "recovery": 0}
    empty: list[JsonValue] = []

    with pytest.raises(InvalidProposalError, match="from 1 to 2"):
        parse_steps(
            {"sessions": [{"number": 1, "steps": [step]}, {"number": 1, "steps": [step]}]},
            _request(bare, bare),
        )
    with pytest.raises(InvalidProposalError):
        parse_steps({"sessions": [{"number": 1, "steps": empty}]}, _request(bare))


def test_the_steps_prompt_lists_each_run_with_its_description() -> None:
    bare = replace(_tempo(), steps=())

    prompt = steps_user_prompt(StepsRequest((bare,), MILES, ("Run 1: wrong",)))

    assert '1. Wednesday 2026-12-09: threshold run, 3.00 mi, "3 mi pace run' in prompt
    assert "- Run 1: wrong" in prompt
    assert steps_schema(1)["required"] == ["sessions"]


class _Answers:
    """Give the answers in order: sessions, or an error to raise."""

    def __init__(self, *answers: tuple[RunSession, ...] | Exception) -> None:
        self._answers = list(answers)
        self.requests: list[StepsRequest] = []

    def propose_steps(self, request: StepsRequest) -> tuple[RunSession, ...]:
        self.requests.append(request)
        answer = self._answers.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return answer


def _bare_plan() -> Plan:
    """The design plan active, from before steps."""
    plan = active(design_plan())
    return replace(plan, sessions=tuple(replace(s, steps=()) for s in plan.sessions))


def _manager(proposer: StepsProposer, plans: StepsStore) -> StepsManager:
    settings = FakeSettingsStore()
    settings.units = Units(MILES, WeightUnit.POUNDS)
    return StepsManager(
        proposer,
        plans,
        settings=SettingsManager(settings),
        today=lambda: STARTS_ON,
    )


def test_the_planned_hard_sessions_with_no_steps_get_them_once() -> None:
    plans = FakePlanStore(FakePlanBuildStore(), _bare_plan())
    manager = _manager(GeneratedProposer(), plans)

    assert manager.fill() == 2
    hard = [
        s for s in plans.plans[0].sessions if s.run_type in {RunType.THRESHOLD, RunType.INTERVAL}
    ]
    assert all(s.steps and step_problem(s) is None for s in hard)
    assert manager.fill() == 0


def test_steps_that_fail_are_asked_again_then_nothing_changes() -> None:
    plan = _bare_plan()
    hard = tuple(s for s in plan.sessions if s.run_type in STEP_RUNS)
    short = tuple(replace(s, steps=(RunStep(StepKind.WORK, MILE_M),)) for s in hard)
    proposer = _Answers(short, InvalidProposalError("off the schema"))
    plans = FakePlanStore(FakePlanBuildStore(), plan)

    assert _manager(proposer, plans).fill() == 0
    assert [r.failures for r in proposer.requests][1][0].startswith("Run 1: The steps add up")
    assert plans.plans[0] == plan


def test_a_claude_error_stops_the_steps_at_once() -> None:
    proposer = _Answers(ClaudeUnavailableError())
    plans = FakePlanStore(FakePlanBuildStore(), _bare_plan())

    assert _manager(proposer, plans).fill() == 0
    assert len(proposer.requests) == 1


def test_the_database_stores_the_steps_of_a_plan_from_before_steps(
    migrated_engine: Engine,
) -> None:
    builds, plans = SqlPlanBuildStore(migrated_engine), SqlPlanStore(migrated_engine)
    build = builds.start(HALF, AT)
    bare = Proposal(
        design_plan().weeks,
        tuple(replace(s, steps=()) for s in design_plan().sessions),
        design_plan().lifts,
    )
    pending = plans.add_pending(build.id, bare, STARTS_ON, 24 * MILE_M, AT)
    plans.approve(pending.id, AT)
    linked = next(s for s in pending.sessions if s.run_type is RunType.INTERVAL)
    # A run that changed since the request keeps no steps.
    stale = replace(linked, state=SessionState.SKIPPED)

    assert _manager(GeneratedProposer(), plans).fill() == 2
    stored = plans.active()
    assert stored is not None
    assert [s.steps for s in stored.sessions if s.steps] == [
        GeneratedProposer().propose_steps(_request(s))[0].steps
        for s in pending.sessions
        if s.run_type in STEP_RUNS
    ]
    assert plans.save_steps(pending.id, (stale,)) == 0


def _per_km(per_mile: str) -> float:
    minutes, seconds = per_mile.split(":")
    return (int(minutes) * 60 + int(seconds)) * 1000 / MILE_M


DEC_9_ZONES = PaceZones(
    Result(5000, 1300, date(2026, 11, 1), "5K"),
    48.0,
    (
        PaceZone(PaceZoneName.EASY, _per_km("11:05"), _per_km("9:16")),
        PaceZone(PaceZoneName.THRESHOLD, _per_km("8:27"), _per_km("8:04")),
    ),
)
"""The zones of the Dec 9 tempo run: easy 9:16 to 11:05 and threshold 8:04 to 8:27 per mile."""


def _laps(*laps: tuple[float, str]) -> tuple[Lap, ...]:
    """Laps from miles and a time in minutes and seconds."""
    out: list[Lap] = []
    for miles, time in laps:
        minutes, seconds = time.split(":")
        out.append(Lap(timer_s=int(minutes) * 60 + int(seconds), distance_m=miles * MILE_M))
    return tuple(out)


def _hard(*steps: RunStep) -> RunSession:
    return RunSession(
        STARTS_ON,
        RunType.THRESHOLD,
        sum(s.length_m for s in steps),
        PaceZoneName.THRESHOLD,
        steps=steps,
    )


TEMPO = _hard(
    RunStep(StepKind.WARMUP, 0.75 * MILE_M),
    RunStep(StepKind.WORK, 1.5 * MILE_M),
    RunStep(StepKind.COOLDOWN, 0.75 * MILE_M),
)
CRUISE = _hard(
    RunStep(StepKind.WARMUP, 1.5 * MILE_M),
    RunStep(StepKind.WORK, 1.5 * MILE_M, reps=3, recovery_m=0.25 * MILE_M),
    RunStep(StepKind.COOLDOWN, 1.0 * MILE_M),
)
CRUISE_ZONES = PaceZones(
    DEC_9_ZONES.result,
    50.0,
    (
        PaceZone(PaceZoneName.EASY, _per_km("10:30"), _per_km("8:30")),
        PaceZone(PaceZoneName.THRESHOLD, _per_km("7:15"), _per_km("7:05")),
    ),
)


def test_a_work_step_with_reps_gives_a_leg_for_each_rep_and_recovery() -> None:
    legs = step_legs(CRUISE)

    assert [leg.kind for leg in legs] == [
        LegKind.WARMUP,
        LegKind.REP,
        LegKind.RECOVERY,
        LegKind.REP,
        LegKind.RECOVERY,
        LegKind.REP,
        LegKind.COOLDOWN,
    ]
    assert [leg.zone for leg in legs] == [
        PaceZoneName.EASY,
        PaceZoneName.THRESHOLD,
        PaceZoneName.EASY,
        PaceZoneName.THRESHOLD,
        PaceZoneName.EASY,
        PaceZoneName.THRESHOLD,
        PaceZoneName.EASY,
    ]
    assert legs[2].distance_m == pytest.approx(0.25 * MILE_M)


def test_laps_match_steps_by_distance_and_pace() -> None:
    """Dec 9: a short warm-up, the tempo over a mile auto-lap, and a cool-down that ran long."""
    laps = _laps((0.50, "4:32"), (1.00, "7:52"), (0.51, "4:00"), (1.00, "9:26"), (0.04, "0:21"))

    assert match_laps(laps, step_legs(TEMPO), DEC_9_ZONES) == LapMatching(
        (0, 1, 1, 2, 2), fits=True
    )


def test_each_rep_takes_the_laps_that_a_mile_auto_lap_cut() -> None:
    laps = _laps(
        (1.00, "9:04"),
        (0.50, "4:23"),
        (1.00, "7:08"),
        (0.50, "3:36"),
        (0.25, "2:25"),
        (1.00, "7:11"),
        (0.50, "3:37"),
        (0.25, "2:22"),
        (1.00, "7:18"),
        (0.50, "3:44"),
        (0.92, "7:53"),
    )

    matching = match_laps(laps, step_legs(CRUISE), CRUISE_ZONES)

    assert matching == LapMatching((0, 0, 1, 1, 2, 3, 3, 4, 5, 5, 6), fits=True)


def test_laps_with_no_press_at_the_step_changes_do_not_fit() -> None:
    laps = _laps(
        (1.00, "8:58"),
        (1.00, "7:46"),
        (1.00, "7:10"),
        (1.00, "7:42"),
        (1.00, "7:22"),
        (1.00, "7:18"),
        (1.00, "8:04"),
        (0.42, "3:43"),
    )

    matching = match_laps(laps, step_legs(CRUISE), CRUISE_ZONES)

    assert matching is not None
    assert not matching.fits
    assert len(matching.legs) == len(laps)


def test_fewer_laps_than_legs_do_not_fit() -> None:
    laps = _laps((1.50, "13:00"), (1.50, "12:00"))

    assert match_laps(laps, step_legs(TEMPO), DEC_9_ZONES) is None


def test_a_step_far_outside_its_zone_does_not_fit() -> None:
    """The tempo ran at an easy pace: 9:30 per mile is 40 s/km off the threshold zone."""
    laps = _laps((0.75, "7:30"), (1.50, "14:15"), (0.75, "7:30"))

    assert match_laps(laps, step_legs(TEMPO), DEC_9_ZONES) == LapMatching((0, 1, 2), fits=False)


def test_with_no_pace_zones_only_the_distances_count() -> None:
    laps = _laps((0.75, "7:30"), (1.00, "8:00"), (0.50, "4:00"), (0.75, "7:30"))

    assert match_laps(laps, step_legs(TEMPO), None) == LapMatching((0, 1, 1, 2), fits=True)


def test_a_matching_fits_when_each_lap_has_a_leg_in_order() -> None:
    assert matching_fits((0, 1, 1, 2), laps=4, legs=3)
    assert matching_fits((0, 0, 2, 2), laps=4, legs=3)
    assert not matching_fits((0, 2, 1, 2), laps=4, legs=3)
    assert not matching_fits((0, 1, 3), laps=3, legs=3)
    assert not matching_fits((0, 1), laps=3, legs=3)
