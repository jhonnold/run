"""Ask Claude for plan proposals, lifting sessions and adjustments through the Agent SDK, and
read the login of the Claude CLI.

The SDK runs the Claude CLI of the host with its login (ADR 2). Every call reads no settings, no
project files and no MCP servers, and offers Claude no tools.
"""

import subprocess
from collections.abc import AsyncIterator
from datetime import datetime
from pathlib import Path
from typing import Protocol

import anyio
from claude_agent_sdk import (
    AssistantMessage,
    ClaudeAgentOptions,
    ClaudeSDKError,
    CLINotFoundError,
    ResultMessage,
)
from claude_agent_sdk import query as sdk_query
from pydantic import BaseModel, Field, JsonValue, ValidationError

from run_app.adapters.claude_adjust_prompt import (
    adjust_system_prompt,
    adjust_user_prompt,
    adjustment_schema,
    parse_adjustment,
)
from run_app.adapters.claude_lift_prompt import (
    LIFT_SCHEMA,
    lift_system_prompt,
    lift_user_prompt,
    parse_lift,
)
from run_app.adapters.claude_prompt import (
    event_schema,
    maintenance_schema,
    maintenance_system_prompt,
    parse_maintenance,
    parse_proposal,
    parse_window,
    system_prompt,
    user_prompt,
    window_schema,
    window_system_prompt,
    window_user_prompt,
)
from run_app.adapters.claude_steps_prompt import (
    parse_steps,
    steps_schema,
    steps_system_prompt,
    steps_user_prompt,
)
from run_app.errors import ClaudeNotLoggedInError, ClaudeUnavailableError, InvalidProposalError
from run_app.models import (
    AdjustmentProposal,
    AdjustmentRequest,
    ClaudeLogin,
    LiftingSession,
    LiftRequest,
    Proposal,
    ProposalRequest,
    RunSession,
    StepsRequest,
)
from run_app.plan import window_end
from run_app.weekly_review import WindowProposal, WindowRequest

MAX_TURNS = 4
"""The CLI answers through an internal structured output tool, which takes 2 turns."""
STATUS_TIMEOUT_S = 10


class Query(Protocol):
    def __call__(self, *, prompt: str, options: ClaudeAgentOptions) -> AsyncIterator[object]: ...


class ClaudeProposer:
    """Ask Claude for a proposal that fits the proposal schema, for one lifting session that
    fits the lift schema, or for the moves of an adjustment. One call per answer."""

    def __init__(
        self, cli_path: str, model: str | None, cwd: Path, query: Query = sdk_query
    ) -> None:
        self._cli_path = cli_path
        self._model = model
        self._cwd = cwd
        self._query = query

    def propose(self, request: ProposalRequest) -> Proposal:
        """Ask for an event plan, or a maintenance plan when the request has no event."""
        if request.event is None:
            schema = maintenance_schema(request.first_week)
            answer = self._ask(user_prompt(request), maintenance_system_prompt(), schema)
            return parse_maintenance(answer, request)
        first, last = request.first_week, window_end(request.event, request.detail_through)
        answer = self._ask(user_prompt(request), system_prompt(), event_schema(first, last))
        return parse_proposal(
            answer,
            request.starts_on,
            request.unit,
            request.weight,
            first,
            last_week=last,
            first_day=request.first_day,
        )

    def propose_lift(self, request: LiftRequest) -> LiftingSession:
        answer = self._ask(lift_user_prompt(request), lift_system_prompt(), LIFT_SCHEMA)
        return parse_lift(answer, request)

    def propose_adjustment(self, request: AdjustmentRequest) -> AdjustmentProposal:
        """Ask for moves and edits of the sessions of `request.movable`, numbered from 1."""
        count = len(request.movable)
        prompt = adjust_user_prompt(request)
        answer = self._ask(prompt, adjust_system_prompt(), adjustment_schema(count))
        return parse_adjustment(answer, count, request.unit)

    def propose_steps(self, request: StepsRequest) -> tuple[RunSession, ...]:
        """Ask for the steps of the hard sessions of the request, in order."""
        count = len(request.sessions)
        prompt = steps_user_prompt(request)
        answer = self._ask(prompt, steps_system_prompt(), steps_schema(count))
        return parse_steps(answer, request)

    def propose_window(self, request: WindowRequest) -> WindowProposal:
        """Ask for the sessions of the weeks that enter the detail window, and nothing else."""
        prompt = window_user_prompt(request)
        answer = self._ask(prompt, window_system_prompt(), window_schema(request.weeks))
        return parse_window(answer, request)

    def _ask(self, prompt: str, system: str, schema: dict[str, JsonValue]) -> object:
        self._cwd.mkdir(parents=True, exist_ok=True)
        return anyio.run(self._answer, prompt, system, schema)

    def _options(self, system: str, schema: dict[str, JsonValue]) -> ClaudeAgentOptions:
        return ClaudeAgentOptions(
            system_prompt=system,
            tools=[],
            setting_sources=[],
            strict_mcp_config=True,
            mcp_servers={},
            cwd=self._cwd,
            max_turns=MAX_TURNS,
            output_format={"type": "json_schema", "schema": schema},
            cli_path=self._cli_path,
            model=self._model,
        )

    async def _answer(self, prompt: str, system: str, schema: dict[str, JsonValue]) -> object:
        logged_out = False
        result: ResultMessage | None = None
        try:
            async for message in self._query(prompt=prompt, options=self._options(system, schema)):
                if isinstance(message, AssistantMessage) and message.error is not None:
                    logged_out = logged_out or message.error == "authentication_failed"
                elif isinstance(message, ResultMessage):
                    result = message
        except CLINotFoundError as error:
            msg = f"The Claude CLI was not found at {self._cli_path}."
            raise ClaudeUnavailableError(msg) from error
        except ClaudeSDKError as error:
            # After an error result, the CLI exits with an error, and the result tells why.
            if not logged_out and result is None:
                raise ClaudeUnavailableError(str(error)) from error
        except Exception as error:
            # The SDK raises a bare exception when the CLI hangs at startup or is too old.
            raise ClaudeUnavailableError(str(error)) from error
        return _output(result, logged_out=logged_out)


def _output(result: ResultMessage | None, *, logged_out: bool) -> object:
    if logged_out:
        raise ClaudeNotLoggedInError
    if result is None:
        msg = "Claude gave no result."
        raise ClaudeUnavailableError(msg)
    if result.is_error and result.subtype.startswith("error_max"):
        msg = f"Claude gave no answer that fits the schema ({result.subtype})."
        raise InvalidProposalError(msg)
    if result.is_error:
        raise ClaudeUnavailableError(result.result or result.subtype)
    output: object = result.structured_output
    return output


class LoginBody(BaseModel):
    """The fields of `claude auth status --json` that the app keeps. It ignores the rest."""

    logged_in: bool = Field(alias="loggedIn")
    auth_method: str | None = Field(default=None, alias="authMethod")
    login_expires_at: datetime | None = Field(default=None, alias="loginExpiresAt")


class ClaudeLoginProbe:
    """Ask the Claude CLI whether it has a login."""

    def __init__(self, cli_path: str, timeout_s: float = STATUS_TIMEOUT_S) -> None:
        self._cli_path = cli_path
        self._timeout_s = timeout_s

    def status(self) -> ClaudeLogin:
        try:
            done = subprocess.run(  # noqa: S603 - the CLI path is the app's configuration
                [self._cli_path, "auth", "status", "--json"],
                capture_output=True,
                text=True,
                timeout=self._timeout_s,
                check=False,
            )
        except (OSError, subprocess.TimeoutExpired) as error:
            msg = f"The Claude CLI at {self._cli_path} could not be run."
            raise ClaudeUnavailableError(msg) from error
        try:
            body = LoginBody.model_validate_json(done.stdout)
        except ValidationError as error:
            msg = "The Claude CLI did not report its login."
            raise ClaudeUnavailableError(msg) from error
        method = None if body.auth_method in {None, "none"} else body.auth_method
        return ClaudeLogin(body.logged_in, method, body.login_expires_at)
