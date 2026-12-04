from collections.abc import Callable, Collection
from dataclasses import replace
from datetime import date, datetime, timedelta
from functools import partial
from typing import Protocol

from run_app.errors import HevyNotFoundError, HevyRequestRejectedError, HevyUnavailableError
from run_app.hevy import (
    FOLDER_TITLE,
    HEVY_TITLES,
    CustomTemplate,
    HevyConnection,
    HevyFolder,
    HevyRoutine,
    HevyTemplate,
    HevyUser,
    RoutineDraft,
    RoutineRecord,
    RoutineSlot,
    RoutineState,
    StoredHevyKey,
    custom_template,
    routine_draft,
    routine_title,
    slots,
)
from run_app.lifting import exercise_name
from run_app.models import ExerciseKey, LiftingSession, Plan, SessionState

MAX_LIST_PAGES = 10
"""The most pages of one Hevy list that a run reads."""
UNREACHABLE = "Hevy is not reachable."
RETRY = timedelta(minutes=5)
"""How long a slot that failed waits before the app sends it again."""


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


def _pages[T](fetch: Callable[[int], tuple[list[T], int]]) -> list[T]:
    """The items of every page of a Hevy list, up to MAX_LIST_PAGES pages."""
    found: list[T] = []
    page, page_count = 1, 1
    while page <= min(page_count, MAX_LIST_PAGES):
        items, page_count = fetch(page)
        found.extend(items)
        page += 1
    return found


def _match(key: ExerciseKey, known: list[HevyTemplate]) -> HevyTemplate | None:
    """The built-in template with the Hevy title of the exercise, else a custom template with the
    catalog name, which an earlier run made. Case is ignored."""
    built_in = HEVY_TITLES[key].casefold()
    custom = exercise_name(key).casefold()
    for wanted, is_custom in ((built_in, False), (custom, True)):
        for template in known:
            if template.custom == is_custom and template.title.casefold() == wanted:
                return template
    return None


def _template_failure(key: ExerciseKey, error: Exception) -> str:
    if isinstance(error, HevyRequestRejectedError):
        return f"Hevy refused the exercise {exercise_name(key)} ({error.status_code})."
    return UNREACHABLE


def _waiting(record: RoutineRecord | None, now: datetime) -> bool:
    return record is not None and record.retry_at is not None and record.retry_at > now


def _is_sent(record: RoutineRecord | None, draft: RoutineDraft | None) -> bool:
    """Whether Hevy holds the routine as the app would send it now."""
    return (
        record is not None
        and record.state == RoutineState.SENT
        and record.routine_id is not None
        and draft is not None
        and record.draft == draft
    )


def _unknown_create(record: RoutineRecord | None) -> bool:
    """A create that may have reached Hevy: it stays sending, so a later run looks for it."""
    return record is not None and record.state == RoutineState.SENDING and record.routine_id is None


def _retry(record: RoutineRecord, reason: str, now: datetime) -> RoutineRecord:
    """The record of a slot that the run could not send, with the reason, to try again later."""
    state = RoutineState.SENDING if _unknown_create(record) else RoutineState.FAILED
    return replace(record, state=state, sent_at=None, error=reason, retry_at=now + RETRY)


def _send_failure(error: Exception) -> str:
    if isinstance(error, HevyRequestRejectedError):
        return f"Hevy refused the routine ({error.status_code})."
    return UNREACHABLE


class HevyManager:
    """Connect Hevy with the runner's API key, and send the lifting sessions as routines."""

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

    def ensure_folder(self, key: StoredHevyKey) -> int:
        """The id of the routine folder of the app: the stored one, else the one Hevy has with
        its title, else a new one."""
        folder_id = self._store.folder_id()
        if folder_id is None:
            folders = _pages(partial(self._client.folders, key.api_key))
            found = [folder.id for folder in folders if folder.title == FOLDER_TITLE]
            folder_id = found[0] if found else self._client.create_folder(key.api_key, FOLDER_TITLE)
            self._store.save_folder_id(folder_id)
        return folder_id

    def ensure_templates(
        self, key: StoredHevyKey, exercises: Collection[ExerciseKey]
    ) -> dict[ExerciseKey, str]:
        """Find or make the template of each exercise that has none stored, and store it.

        Return each exercise whose template Hevy did not make, with the reason. A rejected key or
        a rate limit is raised, because every later call would fail the same way.
        """
        missing = sorted(set(exercises) - self._store.templates().keys())
        if not missing:
            return {}
        known = _pages(partial(self._client.templates, key.api_key))
        failures: dict[ExerciseKey, str] = {}
        for exercise in missing:
            template = _match(exercise, known)
            if template is None:
                try:
                    template_id = self._client.create_template(
                        key.api_key, custom_template(exercise)
                    )
                except (HevyRequestRejectedError, HevyUnavailableError) as error:
                    failures[exercise] = _template_failure(exercise, error)
                    continue
                template = HevyTemplate(template_id, exercise_name(exercise), custom=True)
            self._store.save_template(exercise, template)
        return failures

    def send(self) -> None:
        """Send each planned lifting session of the active plan, from today on, as one routine.

        Hevy is called only for a slot whose routine is missing, changed or failed, and a failed
        slot only after its retry time. With no key, nothing is called.
        """
        key = self._store.load_key()
        if key is None:
            return
        now = self._now()
        records = self._store.routines()
        todo = self._todo(records, now)
        if not todo:
            return
        folder_id = self.ensure_folder(key)
        failures = self.ensure_templates(
            key, {planned.exercise for lift in todo.values() for planned in lift.exercises}
        )
        templates = self._store.templates()
        for slot, lift in sorted(todo.items()):
            record = records.get(slot)
            draft = routine_draft(lift, slot.slot, templates, folder_id)
            if draft is not None:
                self._send_one(key, slot, draft, record, now)
                continue
            reasons = (failures[p.exercise] for p in lift.exercises if p.exercise in failures)
            title = routine_title(lift, slot.slot)
            base = record or RoutineRecord(slot, None, title, RoutineState.FAILED, None)
            self._store.save_routine(_retry(base, next(reasons, UNREACHABLE), now))

    def _slots(self) -> dict[RoutineSlot, LiftingSession]:
        """Every lift of the active plan from today on, by slot. The slots count every lift of the
        plan, so a lift that is done moves no other lift to another slot."""
        plan = self._plans.active()
        today = self._today()
        found = {} if plan is None else slots(plan.lifts)
        return {slot: lift for slot, lift in found.items() if slot.on >= today}

    def _todo(
        self, records: dict[RoutineSlot, RoutineRecord], now: datetime
    ) -> dict[RoutineSlot, LiftingSession]:
        """The planned lifts whose routine is not sent as it is now, and not waiting to retry."""
        templates = self._store.templates()
        folder_id = self._store.folder_id()
        return {
            slot: lift
            for slot, lift in self._slots().items()
            if lift.state == SessionState.PLANNED
            and not _waiting(record := records.get(slot), now)
            and not _is_sent(record, routine_draft(lift, slot.slot, templates, folder_id))
        }

    def _send_one(
        self,
        key: StoredHevyKey,
        slot: RoutineSlot,
        draft: RoutineDraft,
        record: RoutineRecord | None,
        now: datetime,
    ) -> None:
        """Update the routine of the slot, or make it. The slot is saved as sending before a
        create, so a create that is cut short is not made twice."""
        routine_id = None if record is None else record.routine_id
        base = RoutineRecord(slot, routine_id, draft.title, RoutineState.FAILED, draft)
        try:
            if routine_id is not None:
                self._client.update_routine(key.api_key, routine_id, draft)
            else:
                base = replace(base, state=RoutineState.SENDING)
                self._store.save_routine(base)
                routine_id = self._client.create_routine(key.api_key, draft)
        except HevyUnavailableError:
            self._store.save_routine(_retry(base, UNREACHABLE, now))
            return
        except (HevyRequestRejectedError, HevyNotFoundError) as error:
            failed = replace(base, state=RoutineState.FAILED)
            self._store.save_routine(_retry(failed, _send_failure(error), now))
            return
        sent = RoutineRecord(slot, routine_id, draft.title, RoutineState.SENT, draft, sent_at=now)
        self._store.save_routine(sent)
