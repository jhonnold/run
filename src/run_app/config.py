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
    """What proposes plans: `claude`, or `fake`, `fake-retry` and `fake-slow` for tests, which
    call no one."""
    return os.environ.get("RUN_PROPOSER", "claude")


def link_job() -> bool:
    """Whether the app links at startup and every minute. Tests turn it off with `0`."""
    return os.environ.get("RUN_LINK_JOB", "1") != "0"


def hevy_send() -> bool:
    """Whether the app sends the lifting sessions to Hevy every minute. `off` turns it off."""
    return os.environ.get("RUN_HEVY_SEND", "on") != "off"


def hevy_api() -> str:
    """What answers for Hevy: `real`, or `fake` for end-to-end runs, which calls no one."""
    return os.environ.get("RUN_HEVY", "real")


def hevy_fake_file() -> Path | None:
    """Where the fake Hevy writes its routines, for end-to-end tests to read. Not set: nowhere."""
    value = os.environ.get("RUN_HEVY_FAKE_FILE")
    return Path(value) if value else None


def hevy_fake_workouts() -> bool:
    """Whether the fake Hevy gives a finished Hevy workout for today's first routine. Only
    `today` turns it on, for the end-to-end run of the Hevy workouts."""
    return os.environ.get("RUN_HEVY_FAKE_WORKOUTS") == "today"


def hevy_send_seconds() -> float:
    """Seconds between two Hevy sends, at least 1."""
    seconds = float(os.environ.get("RUN_HEVY_SEND_SECONDS", "60"))
    if not seconds >= 1:
        msg = "RUN_HEVY_SEND_SECONDS must be at least 1."
        raise ValueError(msg)
    return seconds


def hevy_read() -> bool:
    """Whether the app reads the completed Hevy workouts about every 30 minutes. `off` turns it
    off."""
    return os.environ.get("RUN_HEVY_READ", "on") != "off"


def hevy_read_seconds() -> float:
    """Seconds between two reads of the Hevy workouts, at least 1."""
    seconds = float(os.environ.get("RUN_HEVY_READ_SECONDS", "1800"))
    if not seconds >= 1:
        msg = "RUN_HEVY_READ_SECONDS must be at least 1."
        raise ValueError(msg)
    return seconds


def adjust_job() -> bool:
    """Whether the app ends expired proposals and checks for health suggestions after each sync
    and each morning. Tests turn it off with `0`."""
    return os.environ.get("RUN_ADJUST_JOB", "1") != "0"


def recovery_job() -> bool:
    """Whether the app starts the recovery block and the maintenance plan after it on its own,
    checked every minute. Tests turn it off with `0`."""
    return os.environ.get("RUN_RECOVERY_JOB", "1") != "0"


def weekly_review_job() -> bool:
    """Whether the app runs the weekly review each Sunday at 20:00 and at the next start. Tests
    turn it off with `0`."""
    return os.environ.get("RUN_WEEKLY_REVIEW_JOB", "1") != "0"


def steps_job() -> bool:
    """Whether the app gives steps, at startup, to the planned hard sessions that have none. Tests
    turn it off with `0`."""
    return os.environ.get("RUN_STEPS_JOB", "1") != "0"
