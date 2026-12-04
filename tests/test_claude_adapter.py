import json
from collections.abc import AsyncIterator
from datetime import UTC, datetime
from pathlib import Path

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
from run_app.errors import ClaudeNotLoggedInError, ClaudeUnavailableError, InvalidProposalError
from run_app.models import BaselineValues, ClaudeLogin, DistanceUnit, ProposalRequest
from tests.plans import HALF, MILE_M, STARTS_ON, TEMPLATE, ZONES, design_plan, without_lifts

FIXTURES = Path(__file__).parent / "fixtures"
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

    assert proposal == without_lifts(design_plan())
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


@pytest.mark.parametrize(("output", "sleep_s"), [("", 0), ("Unknown command: auth", 0), ("", 1)])
def test_a_missing_old_or_hung_cli_is_unavailable(
    tmp_path: Path, output: str, sleep_s: int
) -> None:
    with pytest.raises(ClaudeUnavailableError):
        ClaudeLoginProbe(str(tmp_path / "missing")).status()
    with pytest.raises(ClaudeUnavailableError):
        ClaudeLoginProbe(_fake_cli(tmp_path, output, 1, sleep_s), timeout_s=0.2).status()
