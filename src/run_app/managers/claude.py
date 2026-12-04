from collections.abc import Callable
from datetime import datetime, timedelta
from typing import Protocol

from run_app.models import ClaudeLogin, ClaudeStatus

CALLS_WINDOW = timedelta(days=7)


class LoginProbe(Protocol):
    def status(self) -> ClaudeLogin:
        """Read the login of the Claude CLI. Raise `ClaudeUnavailableError` if it cannot run."""
        ...


class CallCounter(Protocol):
    def calls_since(self, at: datetime) -> int: ...


class ClaudeManager:
    """Report the Claude login and how many calls the plan builds and lift rebuilds made. Calls
    share the subscription limits, so the runner sees them."""

    def __init__(self, probe: LoginProbe, builds: CallCounter, now: Callable[[], datetime]) -> None:
        self._probe = probe
        self._builds = builds
        self._now = now

    def status(self) -> ClaudeStatus:
        calls = self._builds.calls_since(self._now() - CALLS_WINDOW)
        return ClaudeStatus(self._probe.status(), calls)
