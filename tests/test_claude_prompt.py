import json
from dataclasses import replace
from pathlib import Path

import pytest
from pydantic import JsonValue

from run_app.adapters.claude_lift_prompt import lift_system_prompt, lift_user_prompt, parse_lift
from run_app.adapters.claude_prompt import (
    PROPOSAL_SCHEMA,
    event_schema,
    maintenance_body,
    maintenance_schema,
    maintenance_system_prompt,
    parse_maintenance,
    parse_proposal,
    proposal_body,
    system_prompt,
    user_prompt,
)
from run_app.errors import InvalidProposalError
from run_app.guardrails import check
from run_app.lifting import FULL_GYM, suggest
from run_app.models import (
    BaselineValues,
    DistanceUnit,
    EquipmentProfile,
    ExerciseKey,
    Guardrail,
    GuardrailFailure,
    LiftExercise,
    LiftRequest,
    Proposal,
    ProposalRequest,
    RunType,
    Weekday,
    WeightUnit,
)
from run_app.plan import CLAUDE_RUN_TYPES, week_of
from tests.plans import (
    GEAR,
    HALF,
    LB_KG,
    MAINTENANCE_TEMPLATE,
    MILE_M,
    STARTS_ON,
    TEMPLATE,
    ZONES,
    context,
    design_plan,
    maintenance_context,
    maintenance_plan,
    tune_up_context,
)

FIXTURES = Path(__file__).parent / "fixtures"
MILES = DistanceUnit.MILES
LB = WeightUnit.POUNDS
WEEK = {"week": 1, "phase": "base", "volume": 40, "long_run": 12, "lift_sets": 4}
SESSION = {"week": 1, "weekday": "tuesday", "run_type": "easy", "distance": 5, "description": ""}
EXERCISE = {"exercise": "goblet_squat", "sets": 3, "reps": 8, "load": 25}
LIFT = {"week": 1, "weekday": "monday", "description": "", "exercises": [EXERCISE]}


def _fixture(name: str) -> JsonValue:
    return json.loads((FIXTURES / name).read_text())


def _request() -> ProposalRequest:
    baseline = BaselineValues(24 * MILE_M, 5, 10 * MILE_M, 372.8)
    return ProposalRequest(
        HALF,
        STARTS_ON,
        16,
        MILES,
        baseline,
        ZONES,
        TEMPLATE,
        exercises=tuple(suggest(GEAR)),
        gear=("Dumbbells", "Kettlebell", "Flat bench", "Sandbag"),
    )


def _maintenance_request(
    first_week: int = 1, target_mi: float = 24, baseline_mi: float = 24
) -> ProposalRequest:
    """A maintenance plan. A rebuild from `first_week` keeps the weeks before, at the baseline."""
    plan = maintenance_plan([baseline_mi] * 4)
    kept = Proposal(
        tuple(w for w in plan.weeks if w.number < first_week),
        tuple(s for s in plan.sessions if week_of(STARTS_ON, s.on) < first_week),
    )
    return replace(
        _request(),
        event=None,
        weeks=4,
        baseline=replace(_request().baseline, weekly_distance_m=baseline_mi * MILE_M),
        template=MAINTENANCE_TEMPLATE,
        weekly_target_m=target_mi * MILE_M,
        first_week=first_week,
        kept=kept if first_week > 1 else None,
    )


def test_the_valid_proposal_gets_dates_pace_zones_and_meters_from_code() -> None:
    proposal = parse_proposal(_fixture("proposal-valid.json"), STARTS_ON, MILES, LB)

    assert proposal == design_plan()
    intervals = next(s for s in proposal.sessions if s.run_type == RunType.INTERVAL)
    assert intervals.on.isoformat() == "2026-12-16"
    assert proposal.lifts[1].on.isoformat() == "2026-12-11"
    assert check(proposal, context()) == []


def test_code_sets_the_pace_zone_of_each_run_type() -> None:
    sessions = [
        {**SESSION, "weekday": list(Weekday)[i], "run_type": t}
        for i, t in enumerate(CLAUDE_RUN_TYPES)
    ]

    proposal = parse_proposal(
        {"weeks": [], "sessions": sessions, "lifts": []}, STARTS_ON, MILES, LB
    )

    assert {s.run_type: s.pace_zone for s in proposal.sessions} == {
        "easy": "easy",
        "long": "easy",
        "threshold": "threshold",
        "interval": "interval",
        "repetition": "repetition",
    }


def test_the_invalid_proposal_parses_and_fails_a_guardrail() -> None:
    proposal = parse_proposal(_fixture("proposal-invalid.json"), STARTS_ON, MILES, LB)

    assert {f.guardrail for f in check(proposal, context())} == {Guardrail.LONG_RUN_SHARE}


def test_kilometers_turn_into_meters() -> None:
    data = {"weeks": [WEEK], "sessions": [], "lifts": [LIFT]}

    proposal = parse_proposal(data, STARTS_ON, DistanceUnit.KILOMETERS, WeightUnit.KILOGRAMS)

    assert (proposal.weeks[0].volume_m, proposal.weeks[0].long_run_m) == (40_000, 12_000)
    assert proposal.weeks[0].lift_sets == 4
    assert proposal.lifts[0].exercises == (LiftExercise(ExerciseKey.GOBLET_SQUAT, 3, 8, 25),)


def test_pounds_turn_into_kilograms_and_timed_reps_stay_seconds() -> None:
    plank = {"exercise": "side_plank", "sets": 2, "reps": 30, "load": 0}
    data = {"weeks": [], "sessions": [], "lifts": [{**LIFT, "exercises": [EXERCISE, plank]}]}

    [lift] = parse_proposal(data, STARTS_ON, MILES, LB).lifts

    assert lift.on == STARTS_ON
    assert lift.exercises == (
        LiftExercise(ExerciseKey.GOBLET_SQUAT, 3, 8, 25 * LB_KG),
        LiftExercise(ExerciseKey.SIDE_PLANK, 2, 30, 0),
    )


@pytest.mark.parametrize(
    "data",
    [
        "not an object",
        {"weeks": [], "sessions": []},
        {"weeks": [], "sessions": [], "lifts": [], "paces": []},
        {"weeks": [{**WEEK, "week": 31}], "sessions": [], "lifts": []},
        {"weeks": [{**WEEK, "lift_sets": -1}], "sessions": [], "lifts": []},
        {"weeks": [], "sessions": [{**SESSION, "week": 3}], "lifts": []},
        {"weeks": [], "sessions": [{**SESSION, "weekday": "funday"}], "lifts": []},
        {"weeks": [], "sessions": [{**SESSION, "distance": 0}], "lifts": []},
        {"weeks": [], "sessions": [{**SESSION, "description": "x" * 61}], "lifts": []},
        {"weeks": [], "sessions": [{**SESSION, "pace": "8:00"}], "lifts": []},
        {"weeks": [], "sessions": [{**SESSION, "run_type": "race"}], "lifts": []},
        {"weeks": [], "sessions": [], "lifts": [{**LIFT, "week": 3}]},
        {"weeks": [], "sessions": [], "lifts": [{**LIFT, "exercises": []}]},
        {"weeks": [], "sessions": [], "lifts": [{**LIFT, "minutes": 40}]},
        {"weeks": [], "sessions": [], "lifts": [{**LIFT, "exercises": [{**EXERCISE, "sets": 0}]}]},
        {"weeks": [], "sessions": [], "lifts": [{**LIFT, "exercises": [{**EXERCISE, "load": -5}]}]},
        {
            "weeks": [],
            "sessions": [],
            "lifts": [{**LIFT, "exercises": [{**EXERCISE, "load": 1e308}]}],
        },
        {
            "weeks": [],
            "sessions": [],
            "lifts": [{**LIFT, "exercises": [{**EXERCISE, "exercise": "bench_squat"}]}],
        },
        {
            "weeks": [],
            "sessions": [],
            "lifts": [{**LIFT, "exercises": [{k: v for k, v in EXERCISE.items() if k != "reps"}]}],
        },
        {
            "weeks": [],
            "sessions": [],
            "lifts": [{**LIFT, "exercises": [{**EXERCISE, "heavy_legs": True}]}],
        },
    ],
)
def test_an_answer_off_the_schema_is_invalid(data: JsonValue) -> None:
    with pytest.raises(InvalidProposalError):
        parse_proposal(data, STARTS_ON, MILES, LB)


def test_the_schema_allows_sessions_in_the_detail_window_only_and_no_race() -> None:
    assert json.dumps(PROPOSAL_SCHEMA).count('"week": {"enum": [1, 2]}') == 2
    assert '"race"' not in json.dumps(PROPOSAL_SCHEMA)
    assert '"threshold"' in json.dumps(PROPOSAL_SCHEMA)
    # A rebuild asks for the weeks that have not started.
    assert json.dumps(event_schema(2)).count('"week": {"enum": [2]}') == 2
    assert '"minimum": 3, "maximum": 30' in json.dumps(event_schema(3))
    assert json.dumps(event_schema(3)).count('{"type": "array", "maxItems": 0}') == 2


def test_a_rebuild_answer_has_no_week_that_has_started() -> None:
    later = Proposal(design_plan().weeks[2:], (), ())
    body = proposal_body(later, STARTS_ON, MILES, LB).model_dump()

    assert parse_proposal(body, STARTS_ON, MILES, LB, first_week=3) == later
    for data in (
        {**body, "weeks": [{**WEEK, "week": 2}]},
        {**body, "sessions": [{**SESSION, "week": 2}]},
        {**body, "lifts": [{**LIFT, "week": 2}]},
    ):
        with pytest.raises(InvalidProposalError):
            parse_proposal(data, STARTS_ON, MILES, LB, first_week=3)


def test_a_proposal_turns_back_into_the_answer() -> None:
    body = proposal_body(design_plan(), STARTS_ON, MILES, LB)

    assert parse_proposal(body.model_dump(), STARTS_ON, MILES, LB) == design_plan()
    assert body.model_dump(mode="json") == _fixture("proposal-valid.json")


def test_the_system_prompt_quotes_the_guardrail_values() -> None:
    prompt = system_prompt()

    for value in ("+10%", "33%", "85%", "30 min", "±10%", "±5%", "3 weeks up to 21.1 km"):
        assert value in prompt
    assert "at most 75% of the lowest build week" in prompt
    assert "week 1 is at least 75% of the baseline weekly volume" in prompt
    assert "Start volume" not in maintenance_system_prompt()
    assert "6 or more sets of legs exercises under load" in prompt
    assert "2.5 min a set" in prompt
    assert "no hard run in the 1 day before" in prompt
    # A rebuild asks for weeks from a later week, so the rules name no first week of sessions.
    assert "Give run sessions only for the weeks asked for up to week 2," in prompt
    assert "weeks 1 to" not in prompt
    assert "Tune-up race" not in maintenance_system_prompt()
    assert "legs and core first, a small amount of upper body" in prompt


def test_the_user_prompt_holds_the_event_baseline_and_template() -> None:
    prompt = user_prompt(_request())
    with_races = user_prompt(replace(_request(), event=tune_up_context().event))

    assert "Spring Half, 13.1 mi on Sunday 2027-03-28, goal time 1:45:00" in prompt
    assert "Week 16 is the event week. The last 3 weeks taper." in prompt
    assert "24.0 mi per week" in prompt
    assert "Week 1: from 18.0 mi to 26.4 mi." in prompt
    assert "easy pace 10:00 /mi" in prompt
    assert "run days Tuesday, Wednesday, Thursday, Saturday, Sunday" in prompt
    assert "lifting days Monday, Friday" in prompt
    assert "goblet_squat: Goblet squat (legs); " in prompt
    assert "side_plank: Side plank (core, timed)" in prompt
    assert "back_squat" not in prompt
    assert "Home gym gear: Dumbbells, Kettlebell, Flat bench, Sandbag." in prompt
    assert "Loads are in pounds." in prompt
    assert "previous proposal" not in prompt
    assert "Tune-up races" not in prompt
    assert (
        "Tune-up races, fixed sessions that code places: City 10K, 6.2 mi on Sunday 2026-12-13 "
        "(week 1); Winter Half, 13.1 mi on Friday 2027-02-26 (week 12). Give no session of your "
        "own on the day of a tune-up race and no hard run in the 1 day before it."
    ) in with_races
    assert "Give the skeleton for weeks 1 to 16 and sessions for weeks 1 to 2 only." in prompt


def test_a_rebuild_prompt_lists_the_weeks_that_have_started() -> None:
    kept = Proposal(design_plan().weeks[:2], design_plan().sessions, design_plan().lifts)
    prompt = user_prompt(replace(_request(), first_week=3, kept=kept))

    assert (
        "The weeks before week 3 have started and stay: week 1, base, 26.0 mi, long run 8.0 mi; "
        "week 2, base, 28.0 mi, long run 9.0 mi."
    ) in prompt
    assert "Week 1: from" not in prompt
    assert "Give the skeleton for weeks 3 to 16 and no sessions or lifting sessions." in prompt


def test_with_no_exercises_the_user_prompt_asks_for_no_lifts() -> None:
    prompt = user_prompt(replace(_request(), exercises=(), gear=()))

    assert "Exercise list: none." in prompt
    assert "Home gym gear: none." in prompt


def test_a_retry_holds_the_previous_proposal_and_its_failures() -> None:
    failure = GuardrailFailure(Guardrail.LONG_RUN_SHARE, "The long run is 36%.", 7)
    request = replace(_request(), previous=design_plan(), failures=(failure,))

    prompt = user_prompt(request)

    assert '"run_type":"interval"' in prompt
    assert '"exercise":"goblet_squat","sets":3,"reps":8,"load":25.0' in prompt
    assert "- long_run_share (week 7): The long run is 36%." in prompt
    assert prompt.endswith("Return a corrected full proposal.")


def test_a_retry_after_an_answer_off_the_schema_holds_the_failure() -> None:
    failure = GuardrailFailure(Guardrail.PROPOSAL_SHAPE, "weeks: Field required")
    prompt = user_prompt(replace(_request(), failures=(failure,)))

    assert "previous proposal" not in prompt
    assert "- proposal_shape: weeks: Field required" in prompt


def _lift_request() -> LiftRequest:
    """Monday's lift of the design plan, to rebuild for the gym in pounds."""
    monday = design_plan().lifts[0]
    return LiftRequest(
        replace(monday, id=7),
        EquipmentProfile.GYM,
        tuple(suggest(FULL_GYM)),
        ("Dumbbells", "Sandbag"),
        sets=10,
        heavy_legs=False,
        max_session_min=75,
        weight=LB,
    )


def test_a_lift_answer_keeps_the_date_and_gets_the_profile_and_kilograms() -> None:
    squat = {"exercise": "back_squat", "sets": 4, "reps": 6, "load": 95}
    data = {"description": "Gym legs", "exercises": [squat, EXERCISE]}

    lift = parse_lift(data, _lift_request())

    assert lift == replace(
        _lift_request().session,
        exercises=(
            LiftExercise(ExerciseKey.BACK_SQUAT, 4, 6, 95 * LB_KG),
            LiftExercise(ExerciseKey.GOBLET_SQUAT, 3, 8, 25 * LB_KG),
        ),
        description="Gym legs",
        profile=EquipmentProfile.GYM,
    )
    assert (lift.on, lift.id) == (STARTS_ON, 7)


@pytest.mark.parametrize(
    "data",
    [
        "not an object",
        {"description": ""},
        {"description": "", "exercises": []},
        {"description": "", "exercises": [EXERCISE], "on": "2026-12-08"},
        {"description": "", "exercises": [EXERCISE], "minutes": 40},
        {"description": "", "exercises": [{**EXERCISE, "load": -5}]},
    ],
)
def test_a_lift_answer_off_the_schema_is_invalid(data: JsonValue) -> None:
    with pytest.raises(InvalidProposalError):
        parse_lift(data, _lift_request())


def test_the_lift_prompts_ask_for_the_sets_and_ban_heavy_legs() -> None:
    prompt = lift_user_prompt(_lift_request())

    assert "Lifting session: Monday 2026-12-07, gym profile." in prompt
    assert "Gear: a full commercial gym: Dumbbells, Kettlebell, " in prompt
    assert "Leg press." in prompt
    assert "Sandbag" not in prompt
    assert "back_squat: Back squat (legs); " in prompt
    assert "Give exactly 10 working sets." in prompt
    assert "It must not be heavy legs: fewer than 6 sets of legs exercises under load." in prompt
    assert "It lasts at most 75 min." in prompt
    assert "for the home gym profile:" in prompt
    assert '"exercise":"goblet_squat","sets":3,"reps":8,"load":25.0' in prompt
    assert "failed" not in prompt
    assert "2.5 min a set" in lift_system_prompt()
    assert "legs and core first, a small amount of upper body" in lift_system_prompt()


def test_a_home_lift_prompt_lists_the_home_gear_and_allows_heavy_legs() -> None:
    request = replace(_lift_request(), profile=EquipmentProfile.HOME, heavy_legs=True)

    prompt = lift_user_prompt(request)

    assert "home gym profile.\nGear: Dumbbells, Sandbag." in prompt
    assert "heavy legs" not in prompt


def test_a_lift_retry_holds_the_previous_session_and_its_failures() -> None:
    failure = GuardrailFailure(Guardrail.HEAVY_LEGS, "Heavy legs lifting on Monday.", 1)
    previous = design_plan().lifts[1]

    prompt = lift_user_prompt(replace(_lift_request(), previous=previous, failures=(failure,)))

    assert 'Your previous session:\n{"description":"Light legs + core"' in prompt
    assert "- heavy_legs: Heavy legs lifting on Monday." in prompt
    assert prompt.endswith("Return a corrected session.")


def test_a_maintenance_answer_has_sessions_and_code_derives_its_4_weeks() -> None:
    request = _maintenance_request()
    body = maintenance_body(maintenance_plan(), request).model_dump()

    proposal = parse_maintenance(body, request)

    assert "weeks" not in body
    assert proposal == maintenance_plan()
    assert [w.number for w in proposal.weeks] == [1, 2, 3, 4]
    assert check(proposal, maintenance_context()) == []


def test_a_maintenance_rebuild_parses_the_weeks_that_have_not_started() -> None:
    request = _maintenance_request(first_week=3)
    plan = maintenance_plan()
    later = Proposal((), plan.sessions[10:], plan.lifts[4:])

    proposal = parse_maintenance(maintenance_body(later, request).model_dump(), request)

    assert (proposal.sessions, proposal.lifts) == (later.sessions, later.lifts)
    assert proposal.weeks == plan.weeks[2:]


@pytest.mark.parametrize(
    ("data", "first_week"),
    [
        ({"weeks": [], "sessions": [], "lifts": []}, 1),
        ({"sessions": []}, 1),
        ({"sessions": [{**SESSION, "week": 5}], "lifts": []}, 1),
        ({"sessions": [], "lifts": [{**LIFT, "week": 0}]}, 1),
        ({"sessions": [{**SESSION, "week": 2}], "lifts": []}, 3),
        ({"sessions": [], "lifts": [{**LIFT, "week": 2}]}, 3),
    ],
)
def test_a_maintenance_answer_off_the_schema_is_invalid(data: JsonValue, first_week: int) -> None:
    with pytest.raises(InvalidProposalError):
        parse_maintenance(data, _maintenance_request(first_week))


def test_the_maintenance_schema_has_no_weeks_and_asks_for_the_weeks_not_started() -> None:
    assert "weeks" not in json.dumps(maintenance_schema(1))
    assert json.dumps(maintenance_schema(1)).count('"week": {"enum": [1, 2, 3, 4]}') == 2
    assert json.dumps(maintenance_schema(3)).count('"week": {"enum": [3, 4]}') == 2


def test_the_maintenance_prompts_quote_the_target_and_the_rules() -> None:
    system = maintenance_system_prompt()
    prompt = user_prompt(_maintenance_request())

    for value in ("+10%", "33%", "90% of its aim", "110%", "at most 20%", "30 min"):
        assert value in system
    assert "2 lifting sessions in each week" in system
    assert "There is no taper and no lifting load rule." in system
    assert "lift_sets" not in system
    assert "Weekly volume target: 24.0 mi per week." in prompt
    assert "lifting days Tuesday, Thursday" in prompt
    assert "Week 1: aim 24.0 mi, from 21.6 mi to 26.4 mi." in prompt
    assert "Give sessions for weeks 1 to 4 only." in prompt
    assert "Goal event" not in prompt


def test_a_maintenance_rebuild_asks_for_the_weeks_that_have_not_started() -> None:
    prompt = user_prompt(_maintenance_request(first_week=3, target_mi=25, baseline_mi=18))

    assert "Week 1 has started and stays as it is: 18.0 mi." in prompt
    assert "Week 2 has started and stays as it is: 18.0 mi." in prompt
    assert "Started weeks count by their actual volume." in prompt
    assert "Week 3: aim 19.8 mi, from 17.8 mi to 27.5 mi." in prompt
    assert "Week 4: aim 21.8 mi" in prompt
    assert "Give sessions for weeks 3 to 4 only." in prompt


def test_a_maintenance_retry_holds_the_previous_sessions_and_no_weeks() -> None:
    failure = GuardrailFailure(Guardrail.LIGHT_QUALITY, "Week 4 has an interval run.", 4)
    request = replace(_maintenance_request(), previous=maintenance_plan(), failures=(failure,))

    prompt = user_prompt(request)

    assert '"run_type":"threshold"' in prompt
    assert '"weeks"' not in prompt
    assert "- light_quality (week 4): Week 4 has an interval run." in prompt
