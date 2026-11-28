from dataclasses import dataclass
from typing import Protocol


class SchemaProbe(Protocol):
    def schema_revision(self) -> str:
        """Return the migration revision of the database."""
        ...


@dataclass(frozen=True)
class Health:
    schema_revision: str


class HealthManager:
    def __init__(self, probe: SchemaProbe) -> None:
        self._probe = probe

    def check(self) -> Health:
        return Health(schema_revision=self._probe.schema_revision())
