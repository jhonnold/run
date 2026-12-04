from collections.abc import Callable
from datetime import date, datetime
from typing import Protocol

from run_app.hevy import (
    CustomTemplate,
    HevyConnection,
    HevyFolder,
    HevyRoutine,
    HevyTemplate,
    HevyUser,
    RoutineDraft,
    RoutineRecord,
    RoutineSlot,
    StoredHevyKey,
)
from run_app.models import ExerciseKey, Plan


class HevyClient(Protocol):
    """Hevy's API. Each method raises the Hevy domain errors of `run_app.errors`."""

    def user(self, api_key: str) -> HevyUser:
        """The user of the key. Raise HevyKeyRejectedError, HevyNotProError or
        HevyUnavailableError unless Hevy accepts it."""
        ...

    def templates(self, api_key: str, page: int) -> tuple[list[HevyTemplate], int]:
        """One page of the exercise templates, and the number of pages."""
        ...

    def create_template(self, api_key: str, template: CustomTemplate) -> str: ...

    def folders(self, api_key: str, page: int) -> tuple[list[HevyFolder], int]: ...

    def create_folder(self, api_key: str, title: str) -> int: ...

    def routines(self, api_key: str, page: int) -> tuple[list[HevyRoutine], int]: ...

    def create_routine(self, api_key: str, draft: RoutineDraft) -> str: ...

    def update_routine(self, api_key: str, routine_id: str, draft: RoutineDraft) -> None:
        """Replace the routine. Raise HevyNotFoundError when it is gone from the account."""
        ...


class HevyStore(Protocol):
    def load_key(self) -> StoredHevyKey | None: ...

    def connection(self) -> HevyConnection: ...

    def save_key(self, key: StoredHevyKey, at: datetime) -> None:
        """Store the key. A key of another Hevy user forgets the folder, templates and routine
        ids."""
        ...

    def folder_id(self) -> int | None: ...

    def save_folder_id(self, folder_id: int) -> None: ...

    def templates(self) -> dict[ExerciseKey, HevyTemplate]: ...

    def save_template(self, key: ExerciseKey, template: HevyTemplate) -> None: ...

    def forget_template(self, key: ExerciseKey) -> None: ...

    def routines(self) -> dict[RoutineSlot, RoutineRecord]: ...

    def save_routine(self, record: RoutineRecord) -> None: ...

    def move_routine(self, old: RoutineSlot, record: RoutineRecord) -> None: ...


class ActivePlans(Protocol):
    def active(self) -> Plan | None: ...


class HevyManager:
    """Connect Hevy with the runner's API key."""

    def __init__(
        self,
        client: HevyClient,
        store: HevyStore,
        plans: ActivePlans,
        *,
        today: Callable[[], date],
        now: Callable[[], datetime],
    ) -> None:
        self._client = client
        self._store = store
        self._plans = plans
        self._today = today
        self._now = now

    def status(self) -> HevyConnection:
        return self._store.connection()

    def connect(self, api_key: str) -> HevyConnection:
        """Check the key with Hevy, and store it only when Hevy accepts it."""
        user = self._client.user(api_key)
        self._store.save_key(StoredHevyKey(api_key, user.id), self._now())
        return self.status()
