from dataclasses import dataclass, field
from datetime import date


@dataclass(frozen=True)
class StoredGarminKey:
    """The Garmin Personal API key on the server, and the date it expires."""

    api_key: str = field(repr=False)
    expires_on: date
