import json
from dataclasses import replace
from pathlib import Path

import pytest
from pydantic import JsonValue

from run_app.adapters.claude_prompt import (
    PROPOSAL_SCHEMA,
    parse_proposal,
    proposal_body,
    system_prompt,
    user_prompt,
)
from run_app.errors import InvalidProposalError
from run_app.guardrails import check
from run_app.models import (
    BaselineValues,
    DistanceUnit,
    Guardrail,
    GuardrailFailure,
    ProposalRequest,
    RunType,
    Weekday,
)
from tests.plans import (
    HALF,
    MILE_M,
    STARTS_ON,
    TEMPLATE,
    ZONES,
    context,
    design_plan,
    without_lifts,
)

FIXTURES = Path(__file__).parent / "fixtures"
MILES = DistanceUnit.MILES
WEEK = {"week": 1, "phase": "base", "volume": 40, "long_run": 12}
SESSION = {"week": 1, "weekday": "tuesday", "run_type": "easy", "distance": 5, "description": ""}


def _fixture(name: str) -> JsonValue:
    return json.loads((FIXTURES / name).read_text())


def _request() -> ProposalRequest:
    baseline = BaselineValues(24 * MILE_M, 5, 10 * MILE_M, 372.8)
    return ProposalRequest(HALF, STARTS_ON, 16, MILES, baseline, ZONES, TEMPLATE)


def test_the_valid_proposal_gets_dates_pace_zones_and_meters_from_code() -> None:
    proposal = parse_proposal(_fixture("proposal-valid.json"), STARTS_ON, MILES)

    assert proposal == without_lifts(design_plan())
    intervals = next(s for s in proposal.sessions if s.run_type == RunType.INTERVAL)
    assert intervals.on.isoformat() == "2026-12-16"
    assert check(proposal, context()) == []


def test_code_sets_the_pace_zone_of_each_run_type() -> None:
    sessions = [
        {**SESSION, "weekday": list(Weekday)[i], "run_type": t} for i, t in enumerate(RunType)
    ]

    proposal = parse_proposal({"weeks": [], "sessions": sessions}, STARTS_ON, MILES)

    assert {s.run_type: s.pace_zone for s in proposal.sessions} == {
        "easy": "easy",
        "long": "easy",
        "threshold": "threshold",
        "interval": "interval",
        "repetition": "repetition",
    }


def test_the_invalid_proposal_parses_and_fails_a_guardrail() -> None:
    proposal = parse_proposal(_fixture("proposal-invalid.json"), STARTS_ON, MILES)

    assert {f.guardrail for f in check(proposal, context())} == {Guardrail.LONG_RUN_SHARE}


def test_kilometers_turn_into_meters() -> None:
    proposal = parse_proposal({"weeks": [WEEK], "sessions": []}, STARTS_ON, DistanceUnit.KILOMETERS)

    assert (proposal.weeks[0].volume_m, proposal.weeks[0].long_run_m) == (40_000, 12_000)


@pytest.mark.parametrize(
    "data",
    [
        "not an object",
        {"weeks": []},
        {"weeks": [], "sessions": [], "paces": []},
        {"weeks": [{**WEEK, "week": 31}], "sessions": []},
        {"weeks": [], "sessions": [{**SESSION, "week": 3}]},
        {"weeks": [], "sessions": [{**SESSION, "weekday": "funday"}]},
        {"weeks": [], "sessions": [{**SESSION, "distance": 0}]},
        {"weeks": [], "sessions": [{**SESSION, "description": "x" * 61}]},
        {"weeks": [], "sessions": [{**SESSION, "pace": "8:00"}]},
    ],
)
def test_an_answer_off_the_schema_is_invalid(data: JsonValue) -> None:
    with pytest.raises(InvalidProposalError):
        parse_proposal(data, STARTS_ON, MILES)


def test_the_schema_allows_sessions_in_the_detail_window_only() -> None:
    assert '"week": {"enum": [1, 2]}' in json.dumps(PROPOSAL_SCHEMA)


def test_a_proposal_turns_back_into_the_answer() -> None:
    body = proposal_body(design_plan(), STARTS_ON, MILES)

    assert parse_proposal(body.model_dump(), STARTS_ON, MILES) == without_lifts(design_plan())
    assert body.model_dump(mode="json") == _fixture("proposal-valid.json")


def test_the_system_prompt_quotes_the_guardrail_values() -> None:
    prompt = system_prompt()

    for value in ("+10%", "33%", "85%", "30 min", "±10%", "±5%", "3 weeks up to 21.1 km"):
        assert value in prompt


def test_the_user_prompt_holds_the_event_baseline_and_template() -> None:
    prompt = user_prompt(_request())

    assert "Spring Half, 13.1 mi on Sunday 2027-03-28, goal time 1:45:00" in prompt
    assert "Week 16 is the event week. The last 3 weeks taper." in prompt
    assert "24.0 mi per week" in prompt
    assert "easy pace 10:00 /mi" in prompt
    assert "run days Tuesday, Wednesday, Thursday, Saturday, Sunday" in prompt
    assert "previous proposal" not in prompt


def test_a_retry_holds_the_previous_proposal_and_its_failures() -> None:
    failure = GuardrailFailure(Guardrail.LONG_RUN_SHARE, "The long run is 36%.", 7)
    request = replace(_request(), previous=design_plan(), failures=(failure,))

    prompt = user_prompt(request)

    assert '"run_type":"interval"' in prompt
    assert "- long_run_share (week 7): The long run is 36%." in prompt
    assert prompt.endswith("Return a corrected full proposal.")


def test_a_retry_after_an_answer_off_the_schema_holds_the_failure() -> None:
    failure = GuardrailFailure(Guardrail.PROPOSAL_SHAPE, "weeks: Field required")
    prompt = user_prompt(replace(_request(), failures=(failure,)))

    assert "previous proposal" not in prompt
    assert "- proposal_shape: weeks: Field required" in prompt
