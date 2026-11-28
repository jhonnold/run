from dataclasses import dataclass, field
from datetime import date


@dataclass(frozen=True)
class StoredGarminKey:
    """The Garmin Personal API key on the server, and the date it expires."""

    api_key: str = field(repr=False)
    expires_on: date


@dataclass(frozen=True)
class GarminConnection:
    """The state of the Garmin connection, without the key."""

    connected: bool
    expires_on: date | None = None
    days_left: int | None = None
    expires_soon: bool = False
