import os
from pathlib import Path


def database_url() -> str:
    return os.environ.get("RUN_DATABASE_URL", "sqlite:///data/run.db")


def web_dir() -> Path | None:
    value = os.environ.get("RUN_WEB_DIR")
    return Path(value) if value else None


def garmin_token_cache_file() -> Path:
    return Path(os.environ.get("RUN_GARMIN_TOKEN_CACHE", "data/garmin-token.json"))


def garmin_sync_minutes() -> int:
    """Minutes between Garmin syncs. Zero turns the poller off."""
    return int(os.environ.get("RUN_GARMIN_SYNC_MINUTES", "30"))


def claude_cli() -> str:
    """The Claude CLI that plan builds and the login check run."""
    return os.environ.get("RUN_CLAUDE_CLI", "claude")


def claude_model() -> str | None:
    """The model of Claude calls. None leaves the choice to the CLI."""
    return os.environ.get("RUN_CLAUDE_MODEL") or None


def claude_dir() -> Path:
    """The working directory of Claude calls: a folder with no project files for the CLI to read."""
    return Path(os.environ.get("RUN_CLAUDE_DIR", "data/claude"))


def proposer() -> str:
    """What proposes plans: `claude`, or `fake` and `fake-retry` for tests, which call no one."""
    return os.environ.get("RUN_PROPOSER", "claude")


def link_job() -> bool:
    """Whether the app links at startup and every minute. Tests turn it off with `0`."""
    return os.environ.get("RUN_LINK_JOB", "1") != "0"


def hevy_send() -> bool:
    """Whether the app sends the lifting sessions to Hevy every minute. `off` turns it off."""
    return os.environ.get("RUN_HEVY_SEND", "on") != "off"
