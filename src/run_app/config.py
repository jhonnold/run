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
