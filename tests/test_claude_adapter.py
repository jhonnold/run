import json
from collections.abc import AsyncIterator
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path
from typing import TYPE_CHECKING

import pytest
from claude_agent_sdk import (
    AssistantMessage,
    ClaudeAgentOptions,
    CLIJSONDecodeError,
    CLINotFoundError,
    ProcessError,
    ResultError,
    ResultMessage,
    TextBlock,
)

from run_app.adapters.claude import ClaudeLoginProbe, ClaudeProposer
from run_app.adapters.claude_adjust_prompt import adjust_system_prompt, adjustment_schema
from run_app.adapters.claude_lift_prompt import LIFT_SCHEMA, lift_system_prompt
from run_app.adapters.claude_prompt import (
    event_schema,
    maintenance_body,
    maintenance_schema,
    maintenance_system_prompt,
    window_schema,
    window_system_prompt,
)
from run_app.errors import ClaudeNotLoggedInError, ClaudeUnavailableError, InvalidProposalError
from run_app.models import (
    AdjustmentProposal,
    AdjustmentRequest,
    BaselineValues,
    ClaudeLogin,
    DistanceUnit,
    EquipmentProfile,
    ExerciseKey,
    LiftExercise,
    LiftRequest,
    ProposalRequest,
    SessionEdit,
    SessionMove,
    Trigger,
    TriggerKind,
    Weekday,
    WeightUnit,
)
from run_app.weekly_review import WeekScore, WindowRequest
from tests.plans import (
    HALF,
    MILE_M,
    STARTS_ON,
    TEMPLATE,
    ZONES,
    active,
    day,
    design_plan,
    maintenance_plan,
)

if TYPE_CHECKING:
    from pydantic import JsonValue

FIXTURES = Path(__file__).parent / "fixtures"
MILES = DistanceUnit.MILES
REQUEST = ProposalRequest(
    HALF,
    STARTS_ON,
    16,
    DistanceUnit.MILES,
    BaselineValues(24 * MILE_M, 5, 10 * MILE_M, 372.8),
    ZONES,
    TEMPLATE,
)


def _result(*, is_error: bool = False, subtype: str = "success", output: object = None) -> object:
    return ResultMessage(
        subtype=subtype,
        duration_ms=2600,
        duration_api_ms=2400,
        is_error=is_error,
        num_turns=2,
        session_id="session",
        result="Claude gave an error." if is_error else None,
        structured_output=output,
    )


class FakeQuery:
    """Yield the given messages, then raise the given error. Record the options of each call."""

    def __init__(self, *messages: object, error: Exception | None = None) -> None:
        self._messages = messages
        self._error = error
        self.calls: list[tuple[str, ClaudeAgentOptions]] = []

    async def __call__(self, *, prompt: str, options: ClaudeAgentOptions) -> AsyncIterator[object]:
        self.calls.append((prompt, options))
        for message in self._messages:
            yield message
        if self._error is not None:
            raise self._error


def _proposer(query: FakeQuery, tmp_path: Path) -> ClaudeProposer:
    return ClaudeProposer("/opt/claude", None, tmp_path / "claude", query)


def test_a_result_turns_into_a_proposal_and_the_call_reads_nothing_from_the_host(
    tmp_path: Path,
) -> None:
    answer = json.loads((FIXTURES / "proposal-valid.json").read_text())
    query = FakeQuery(_result(output=answer))

    proposal = _proposer(query, tmp_path).propose(REQUEST)

    assert proposal == design_plan()
    [(prompt, options)] = query.calls
    assert "Spring Half" in prompt
    assert options.tools == []
    assert options.setting_sources == []
    assert options.mcp_servers == {}
    assert options.strict_mcp_config
    assert options.cli_path == "/opt/claude"
    assert options.model is None
    assert options.cwd == tmp_path / "claude"
    assert (tmp_path / "claude").is_dir()
    assert options.output_format is not None
    assert options.output_format["type"] == "json_schema"


def test_a_rebuild_asks_for_the_weeks_that_have_not_started(tmp_path: Path) -> None:
    answer = json.loads((FIXTURES / "proposal-valid.json").read_text())
    query = FakeQuery(_result(output=answer))

    # The answer holds week 1, which has started.
    with pytest.raises(InvalidProposalError):
        _proposer(query, tmp_path).propose(replace(REQUEST, first_week=2))

    [(_, options)] = query.calls
    assert options.output_format == {"type": "json_schema", "schema": event_schema(2)}


def test_a_rebuild_asks_for_sessions_to_the_end_of_the_plan_s_detail_window(
    tmp_path: Path,
) -> None:
    answer = json.loads((FIXTURES / "proposal-valid.json").read_text())
    query = FakeQuery(_result(output=answer))

    _proposer(query, tmp_path).propose(replace(REQUEST, detail_through=4))
    # The answer holds sessions in week 2, past a window that ends at week 1.
    with pytest.raises(InvalidProposalError, match="Only weeks to week 1"):
        _proposer(query, tmp_path).propose(replace(REQUEST, detail_through=1))

    [(_, options), _] = query.calls
    assert options.output_format == {"type": "json_schema", "schema": event_schema(1, 4)}


def test_a_request_with_no_event_asks_for_a_maintenance_plan(tmp_path: Path) -> None:
    request = replace(REQUEST, event=None, weeks=4, weekly_target_m=24 * MILE_M, first_week=2)
    later = replace(maintenance_plan(), sessions=maintenance_plan().sessions[5:], lifts=())
    answer = maintenance_body(later, request).model_dump()
    query = FakeQuery(_result(output=answer))

    proposal = _proposer(query, tmp_path).propose(request)

    assert proposal.sessions == later.sessions
    assert [w.number for w in proposal.weeks] == [2, 3, 4]
    [(prompt, options)] = query.calls
    assert "Weekly volume target: 24.0 mi per week." in prompt
    assert options.system_prompt == maintenance_system_prompt()
    assert options.output_format == {"type": "json_schema", "schema": maintenance_schema(2)}


def test_a_lift_answer_turns_into_a_lifting_session(tmp_path: Path) -> None:
    monday = design_plan().lifts[0]
    request = LiftRequest(
        monday,
        EquipmentProfile.GYM,
        (),
        (),
        sets=10,
        heavy_legs=True,
        max_session_min=75,
        weight=WeightUnit.KILOGRAMS,
    )
    squat = {"exercise": "back_squat", "sets": 4, "reps": 6, "load": 40, "rest_s": 120}
    query = FakeQuery(_result(output={"description": "Gym legs", "exercises": [squat]}))

    lift = _proposer(query, tmp_path).propose_lift(request)

    assert lift == replace(
        monday,
        exercises=(LiftExercise(ExerciseKey.BACK_SQUAT, 4, 6, 40, 120),),
        description="Gym legs",
        profile=EquipmentProfile.GYM,
    )
    [(prompt, options)] = query.calls
    assert "Lifting session: Monday 2026-12-07, gym profile." in prompt
    assert options.system_prompt == lift_system_prompt()
    assert options.tools == []
    assert options.output_format == {"type": "json_schema", "schema": LIFT_SCHEMA}
    with pytest.raises(InvalidProposalError):
        _proposer(FakeQuery(_result(output={"exercises": []})), tmp_path).propose_lift(request)


def test_an_adjustment_answer_turns_into_moves_with_the_schema_of_its_count(
    tmp_path: Path,
) -> None:
    plan = active(design_plan())
    trigger = Trigger(TriggerKind.MISSED, "missed:2026-12-09:threshold", plan.sessions[1])
    request = AdjustmentRequest(plan, trigger, plan.sessions[2:5], day(1, 3), MILES, TEMPLATE)
    answer = {
        "moves": [{"session": 3, "day": "monday"}],
        "edits": [{"session": 2, "distance": 4.5, "easy": False}],
        "reason": "Rest.",
    }
    query = FakeQuery(_result(output=answer))

    proposal = _proposer(query, tmp_path).propose_adjustment(request)

    edit = SessionEdit(2, 4.5 * MILE_M)
    assert proposal == AdjustmentProposal((SessionMove(3, Weekday.MONDAY),), "Rest.", (edit,))
    [(prompt, options)] = query.calls
    assert "Trigger: Missed threshold run" in prompt
    assert options.system_prompt == adjust_system_prompt()
    assert options.tools == []
    assert options.output_format == {"type": "json_schema", "schema": adjustment_schema(3)}
    assert "'edits': {'type': 'array'" in str(adjustment_schema(3))


def test_a_window_answer_turns_into_the_sessions_of_the_entering_weeks(tmp_path: Path) -> None:
    plan = replace(active(design_plan()), detail_through=2)
    score = WeekScore(2, day(2, 0), 5, 5, 28 * MILE_M, 28 * MILE_M)
    request = WindowRequest(REQUEST, plan, (3, 4), score)
    run: dict[str, JsonValue] = {
        "week": 3,
        "weekday": "tuesday",
        "run_type": "easy",
        "distance": 5,
        "description": "",
        "steps": [],
    }
    query = FakeQuery(_result(output={"sessions": [run], "lifts": [], "reason": "Week 3."}))

    proposal = _proposer(query, tmp_path).propose_window(request)

    assert [(s.on, s.run_type) for s in proposal.sessions] == [(day(3, 1), "easy")]
    assert proposal.reason == "Week 3."
    [(prompt, options)] = query.calls
    assert "weeks 3 to 4 only" in prompt
    assert options.system_prompt == window_system_prompt()
    assert options.tools == []
    assert options.output_format == {"type": "json_schema", "schema": window_schema((3, 4))}


def test_an_answer_off_the_schema_is_invalid(tmp_path: Path) -> None:
    with pytest.raises(InvalidProposalError):
        _proposer(FakeQuery(_result(output={"weeks": []})), tmp_path).propose(REQUEST)

    turns = FakeQuery(
        _result(is_error=True, subtype="error_max_turns"), error=ResultError("max turns")
    )
    with pytest.raises(InvalidProposalError):
        _proposer(turns, tmp_path).propose(REQUEST)

    with pytest.raises(InvalidProposalError):
        _proposer(FakeQuery(_result(output=None)), tmp_path).propose(REQUEST)


def test_a_cli_with_no_login_is_not_logged_in(tmp_path: Path) -> None:
    query = FakeQuery(
        AssistantMessage([TextBlock("Not logged in")], model="fake", error="authentication_failed"),
        _result(is_error=True),
        error=ResultError("Claude Code returned an error result"),
    )

    with pytest.raises(ClaudeNotLoggedInError):
        _proposer(query, tmp_path).propose(REQUEST)


@pytest.mark.parametrize(
    "error",
    [
        CLINotFoundError(cli_path="/opt/claude"),
        ProcessError("exit code 1", exit_code=1),
        CLIJSONDecodeError("{", ValueError("no JSON")),
        Exception("Control request timeout: initialize"),
    ],
)
def test_a_cli_that_cannot_run_is_unavailable(tmp_path: Path, error: Exception) -> None:
    with pytest.raises(ClaudeUnavailableError):
        _proposer(FakeQuery(error=error), tmp_path).propose(REQUEST)


def test_an_error_result_is_unavailable(tmp_path: Path) -> None:
    query = FakeQuery(_result(is_error=True), error=ResultError("API Error"))

    with pytest.raises(ClaudeUnavailableError):
        _proposer(query, tmp_path).propose(REQUEST)


def _fake_cli(tmp_path: Path, output: str, code: int, sleep_s: int = 0) -> str:
    cli = tmp_path / "claude"
    cli.write_text(f"#!/bin/sh\nsleep {sleep_s}\necho '{output}'\nexit {code}\n")
    cli.chmod(0o755)
    return str(cli)


def test_the_probe_reads_the_login_and_keeps_no_account_details(tmp_path: Path) -> None:
    output = (
        '{"loggedIn": true, "authMethod": "claude.ai", "email": "runner@example.com", '
        '"loginExpiresAt": "2026-12-19T16:34:35.807Z"}'
    )

    login = ClaudeLoginProbe(_fake_cli(tmp_path, output, 0)).status()

    expires = datetime(2026, 12, 19, 16, 34, 35, 807000, tzinfo=UTC)
    assert login == ClaudeLogin(logged_in=True, method="claude.ai", expires_at=expires)


def test_the_probe_reads_a_cli_with_no_login(tmp_path: Path) -> None:
    cli = _fake_cli(tmp_path, '{"loggedIn": false, "authMethod": "none"}', 1)

    assert ClaudeLoginProbe(cli).status() == ClaudeLogin(logged_in=False)


@pytest.mark.parametrize(
    ("output", "code", "sleep_s"),
    [
        ("", 1, 0),
        ("Unknown command: auth", 1, 0),
        # A hung CLI would answer well, but only after the timeout.
        ('{"loggedIn": true, "authMethod": "claude.ai"}', 0, 1),
    ],
)
def test_a_missing_old_or_hung_cli_is_unavailable(
    tmp_path: Path, output: str, code: int, sleep_s: int
) -> None:
    with pytest.raises(ClaudeUnavailableError):
        ClaudeLoginProbe(str(tmp_path / "missing")).status()
    with pytest.raises(ClaudeUnavailableError):
        ClaudeLoginProbe(_fake_cli(tmp_path, output, code, sleep_s), timeout_s=0.2).status()
