import threading
from collections import deque
from collections.abc import Callable, Collection, Generator
from contextlib import contextmanager
from dataclasses import replace
from datetime import date, datetime, timedelta
from functools import partial
from typing import Protocol

from run_app.errors import (
    HevyBusyError,
    HevyKeyRejectedError,
    HevyNotFoundError,
    HevyRateLimitedError,
    HevyRequestRejectedError,
    HevySendRefusedError,
    HevyUnavailableError,
    HevyUnreachableError,
    SessionNotFoundError,
)
from run_app.hevy import (
    FOLDER_TITLE,
    HEVY_TITLES,
    REMOVED_NOTE,
    CustomTemplate,
    DeletedWorkout,
    HevyConnection,
    HevyFolder,
    HevyRoutine,
    HevyTemplate,
    HevyUser,
    HevyWorkout,
    RoutineDraft,
    RoutineRecord,
    RoutineSlot,
    RoutineState,
    RoutineStatus,
    StoredHevyKey,
    custom_template,
    removed_title,
    routine_draft,
    routine_title,
    slots,
)
from run_app.lifting import exercise_name
from run_app.models import ExerciseKey, LiftingSession, Plan, SessionState

MAX_LIST_PAGES = 10
"""The most pages of one Hevy list that a run reads."""
UNREACHABLE = "Hevy is not reachable."
RECOVERY_PAGES = 100
"""The most pages of routines a run reads to find a create that was cut short."""
TOO_MANY_ROUTINES = "Hevy has too many routines to check whether this one was made."
RETRY = timedelta(minutes=5)
"""How long a slot that failed waits before the app sends it again."""
CREATE_BUDGET = 30
"""Routine creates in BUDGET_WINDOW. Hevy allows 40, shared by every app of the account, and a
restart forgets the count."""
UPDATE_BUDGET = 15
"""Routine updates in BUDGET_WINDOW. Hevy allows 20."""
BUDGET_WINDOW = timedelta(minutes=5)
RATE_LIMITED = "Hevy's rate limit was reached (429)."
NOT_CONNECTED = "Connect Hevy first."
NOT_PLANNED = "Only a planned lifting session is sent to Hevy."
WAIT_S = 10.0
"""The most seconds that connecting Hevy or sending again waits for a send run to end."""
_RUN_ERRORS = (
    HevyKeyRejectedError,
    HevyRateLimitedError,
    HevyRequestRejectedError,
    HevyUnavailableError,
)
"""The errors that stop a run. A rejected key and a rate limit also pause the next runs."""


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

    def workout_events(
        self, api_key: str, since: datetime, page: int
    ) -> tuple[list[HevyWorkout | DeletedWorkout], int]:
        """One page of the workouts changed or deleted since the time, and the number of pages."""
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


def _status(
    session_id: int, record: RoutineRecord | None, draft: RoutineDraft | None
) -> RoutineStatus:
    """Sent only while Hevy holds the routine as the app would send it now, so a routine that is
    out of date is never shown as sent."""
    if _is_sent(record, draft) and record is not None:
        return RoutineStatus(session_id, "sent", sent_at=record.sent_at)
    if record is not None and record.error is not None and record.state != RoutineState.REMOVED:
        return RoutineStatus(session_id, "failed", error=record.error, retry_at=record.retry_at)
    return RoutineStatus(session_id, "waiting")


def _unknown_create(record: RoutineRecord | None) -> bool:
    """A create that may have reached Hevy: it stays sending, so a later run looks for it."""
    return record is not None and record.state == RoutineState.SENDING and record.routine_id is None


def _retry(record: RoutineRecord, reason: str, now: datetime) -> RoutineRecord:
    """The record of a slot that the run could not send, with the reason, to try again later."""
    state = RoutineState.SENDING if _unknown_create(record) else RoutineState.FAILED
    return replace(record, state=state, sent_at=None, error=reason, retry_at=now + RETRY)


def _reason(error: Exception) -> str:
    match error:
        case HevyKeyRejectedError():
            return f"Hevy rejected the key ({error.status_code}). Replace it in Settings."
        case HevyRateLimitedError():
            return RATE_LIMITED
        case HevyRequestRejectedError():
            return f"Hevy refused the routine ({error.status_code})."
        case _:
            return UNREACHABLE


def _base(record: RoutineRecord | None, slot: RoutineSlot, lift: LiftingSession) -> RoutineRecord:
    return record or RoutineRecord(
        slot, None, routine_title(lift, slot.slot), RoutineState.FAILED, None
    )


class RateBudget:
    """At most `limit` calls in any window of time, counted in memory."""

    def __init__(self, limit: int, window: timedelta, now: Callable[[], datetime]) -> None:
        self._limit = limit
        self._window = window
        self._now = now
        self._taken: deque[datetime] = deque()

    def take(self) -> bool:
        """Count one call, or return False when the budget of the window is spent."""
        moment = self._now()
        while self._taken and self._taken[0] <= moment - self._window:
            self._taken.popleft()
        if len(self._taken) >= self._limit:
            return False
        self._taken.append(moment)
        return True


class HevyManager:
    """Connect Hevy with the runner's API key, and send the lifting sessions as routines."""

    def __init__(  # noqa: PLR0913 - the clock and the shared lock are injected
        self,
        client: HevyClient,
        store: HevyStore,
        plans: ActivePlans,
        *,
        today: Callable[[], date],
        now: Callable[[], datetime],
        lock: threading.Lock | None = None,
        wait_s: float = WAIT_S,
    ) -> None:
        self._client = client
        self._store = store
        self._plans = plans
        self._today = today
        self._now = now
        self._creates = RateBudget(CREATE_BUDGET, BUDGET_WINDOW, now)
        self._updates = RateBudget(UPDATE_BUDGET, BUDGET_WINDOW, now)
        self._paused_until: datetime | None = None
        self._lock = lock or threading.Lock()
        """The Hevy lock, shared with the workout read. It is held by a send run, and by `connect`
        while it stores the key, so a run never saves the routines of a key that was replaced
        while it ran."""
        self._wait_s = wait_s

    def status(self) -> HevyConnection:
        return self._store.connection()

    def connect(self, api_key: str) -> HevyConnection:
        """Check the key with Hevy, and store it only when Hevy accepts it."""
        user = self._client.user(api_key)
        with self._held():
            self._store.save_key(StoredHevyKey(api_key, user.id), self._now())
        return self.status()

    @contextmanager
    def _held(self) -> Generator[None]:
        """Hold the Hevy lock for a request of the runner. Raise HevyBusyError when a run holds
        it longer than `wait_s`, so a request never waits for a whole run."""
        if not self._lock.acquire(timeout=self._wait_s):
            raise HevyBusyError
        try:
            yield
        finally:
            self._lock.release()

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

        Return each exercise whose template Hevy did not make, with the reason. A rejected key, a
        rate limit or Hevy out of reach (a timeout or no connection) is raised, because every
        later call would fail or wait the same way.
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
                except HevyUnreachableError:
                    raise
                except (HevyRequestRejectedError, HevyUnavailableError) as error:
                    failures[exercise] = _template_failure(exercise, error)
                    continue
                template = HevyTemplate(template_id, exercise_name(exercise), custom=True)
            self._store.save_template(exercise, template)
        return failures

    def routines(self) -> tuple[bool, list[RoutineStatus]]:
        """Whether Hevy is connected, and the routine of each lift of the active plan from today
        on that is planned or was sent. A removed routine is never shown. Hevy is not called."""
        if self._store.load_key() is None:
            return False, []
        records = self._store.routines()
        templates = self._store.templates()
        folder_id = self._store.folder_id()
        found: list[RoutineStatus] = []
        for slot, lift in self._slots().items():
            record = records.get(slot)
            if lift.id is None:
                continue
            if lift.state == SessionState.PLANNED:
                draft = routine_draft(lift, slot.slot, templates, folder_id)
                found.append(_status(lift.id, record, draft))
            elif record is not None and record.state == RoutineState.SENT:
                found.append(RoutineStatus(lift.id, "sent", sent_at=record.sent_at))
        return True, found

    def send(self) -> None:
        """Send each planned lifting session of the active plan, from today on, as one routine,
        and retitle the routine of each session that left the plan.

        Hevy is called only for a slot whose routine is missing, changed, failed or removed, and
        a failed slot only after its retry time. With no key, nothing is called.
        """
        with self._lock:
            self._send()

    def _send(self) -> None:
        key = self._store.load_key()
        if key is None:
            return
        now = self._now()
        if self._paused_until is not None and now < self._paused_until:
            return
        records = self._store.routines()
        current = self._slots()
        pending = sorted(self._todo(records, now, current).items())
        removed = self._removed(records, current, now)
        if not pending and not removed:
            return
        try:
            self._recover(
                key, [slot for slot, _ in pending] + [r.slot for r in removed], records, now
            )
            pending[:] = [
                (slot, lift) for slot, lift in pending if not _waiting(records.get(slot), now)
            ]
            if self._send_all(key, pending, records, now, current):
                left = [
                    records[record.slot]
                    for record in removed
                    if record.slot in records and not _waiting(records[record.slot], now)
                ]
                self._remove_all(key, left, now)
        except _RUN_ERRORS as error:
            if isinstance(error, HevyKeyRejectedError | HevyRateLimitedError):
                self._paused_until = now + RETRY
            for slot, lift in pending:
                self._store.save_routine(
                    _retry(_base(records.get(slot), slot, lift), _reason(error), now)
                )

    def send_again(self, session_id: int) -> None:
        """Send the routine of the lifting session on the next run, even when Hevy has it or
        it waits to retry. Raise SessionNotFoundError when the session is not a lift of the active
        plan from today on, and HevySendRefusedError with no key or a lift that is not planned."""
        with self._held():
            if self._store.load_key() is None:
                raise HevySendRefusedError(NOT_CONNECTED)
            found = [(s, lift) for s, lift in self._slots().items() if lift.id == session_id]
            if not found:
                raise SessionNotFoundError
            slot, lift = found[0]
            if lift.state is not SessionState.PLANNED:
                raise HevySendRefusedError(NOT_PLANNED)
            record = self._store.routines().get(slot)
            if record is not None:  # with no record, the next run makes the routine
                state = RoutineState.SENDING if record.routine_id is not None else record.state
                self._store.save_routine(replace(record, state=state, error=None, retry_at=None))

    def _send_all(
        self,
        key: StoredHevyKey,
        pending: list[tuple[RoutineSlot, LiftingSession]],
        records: dict[RoutineSlot, RoutineRecord],
        now: datetime,
        current: dict[RoutineSlot, LiftingSession],
    ) -> bool:
        """Send the slots in order, and take each one done off `pending`. Return False when a
        budget is spent: the rest is sent by a later run."""
        if not pending:
            return True
        folder_id = self.ensure_folder(key)
        failures = self.ensure_templates(
            key, {planned.exercise for _, lift in pending for planned in lift.exercises}
        )
        templates = self._store.templates()
        while pending:
            slot, lift = pending[0]
            record = records.get(slot)
            draft = routine_draft(lift, slot.slot, templates, folder_id)
            if draft is None:
                reasons = (failures[p.exercise] for p in lift.exercises if p.exercise in failures)
                failed = _retry(_base(record, slot, lift), next(reasons, UNREACHABLE), now)
                self._store.save_routine(failed)
            elif not _is_sent(record, draft) and not self._send_one(
                key, slot, draft, records, now, spare=self._spare(records, current)
            ):
                return False
            pending.pop(0)
        return True

    def _recover(
        self,
        key: StoredHevyKey,
        pending: list[RoutineSlot],
        records: dict[RoutineSlot, RoutineRecord],
        now: datetime,
    ) -> None:
        """Adopt the routine of each create that was cut short and that Hevy made after all, for
        a slot to send or to retitle. It is found by its title, which holds the date and slot, in
        the folder of its draft.

        Hevy never deletes a routine, so the list is read until every one is found or the list
        ends. Past RECOVERY_PAGES pages the slot fails and waits, so no second routine is made.
        """
        wanted = {
            (record.title, None if record.draft is None else record.draft.folder_id): slot
            for slot in pending
            if _unknown_create(record := records.get(slot)) and record is not None
        }
        page, page_count = 1, 1
        while wanted and page <= page_count:
            if page > RECOVERY_PAGES:
                for slot in wanted.values():
                    records[slot] = _retry(records[slot], TOO_MANY_ROUTINES, now)
                    self._store.save_routine(records[slot])
                return
            made, page_count = self._client.routines(key.api_key, page)
            for routine in made:
                slot = wanted.pop((routine.title, routine.folder_id), None)
                if slot is not None:
                    record = replace(
                        records[slot],
                        routine_id=routine.id,
                        state=RoutineState.SENT,
                        sent_at=now,
                        error=None,
                        retry_at=None,
                    )
                    records[slot] = record
                    self._store.save_routine(record)
            page += 1

    def _slots(self) -> dict[RoutineSlot, LiftingSession]:
        """Every lift of the active plan from today on, by slot. The slots count every lift of the
        plan, so a lift that is done moves no other lift to another slot."""
        plan = self._plans.active()
        today = self._today()
        found = {} if plan is None else slots(plan.lifts)
        return {slot: lift for slot, lift in found.items() if slot.on >= today}

    def _todo(
        self,
        records: dict[RoutineSlot, RoutineRecord],
        now: datetime,
        current: dict[RoutineSlot, LiftingSession],
    ) -> dict[RoutineSlot, LiftingSession]:
        """The planned lifts whose routine is not sent as it is now, and not waiting to retry."""
        templates = self._store.templates()
        folder_id = self._store.folder_id()
        return {
            slot: lift
            for slot, lift in current.items()
            if lift.state == SessionState.PLANNED
            and not _waiting(record := records.get(slot), now)
            and not _is_sent(record, routine_draft(lift, slot.slot, templates, folder_id))
        }

    def _removed(
        self,
        records: dict[RoutineSlot, RoutineRecord],
        current: dict[RoutineSlot, LiftingSession],
        now: datetime,
    ) -> list[RoutineRecord]:
        """The routines from today on whose session left the active plan and that are not
        retitled yet. A past routine is kept as it is."""
        today = self._today()
        return [
            record
            for slot, record in sorted(records.items())
            if slot.on >= today
            and slot not in current
            and (record.state != RoutineState.REMOVED or record.error is not None)
            and not _waiting(record, now)
        ]

    def _spare(
        self, records: dict[RoutineSlot, RoutineRecord], current: dict[RoutineSlot, LiftingSession]
    ) -> RoutineRecord | None:
        """The earliest routine from today on that no session of the plan has, removed or about
        to be, to reuse in place of a new one. A past routine is never reused: a workout may
        belong to it."""
        today = self._today()
        spares = [
            record
            for slot, record in records.items()
            if record.routine_id is not None and slot.on >= today and slot not in current
        ]
        return min(spares, key=lambda record: record.slot, default=None)

    def _send_one(  # noqa: PLR0913 - the run's state, passed rather than kept on the manager
        self,
        key: StoredHevyKey,
        slot: RoutineSlot,
        draft: RoutineDraft,
        records: dict[RoutineSlot, RoutineRecord],
        now: datetime,
        *,
        spare: RoutineRecord | None,
    ) -> bool:
        """Update the routine of the slot, or reuse a removed one, or make one. Return False when
        the budget for it is spent. The slot is saved as sending before a create, so a create
        that is cut short is found by a later run and not made twice. Hevy out of reach ends the
        run, so a slow Hevy holds the lock for one call, not for each slot; a server error fails
        this slot only."""
        record = records.get(slot)
        own_id = None if record is None else record.routine_id
        reused = None if own_id is not None else spare
        routine_id = own_id if reused is None else reused.routine_id
        base = RoutineRecord(slot, own_id, draft.title, RoutineState.FAILED, draft)
        if not (self._creates if routine_id is None else self._updates).take():
            return False
        try:
            if routine_id is not None:
                self._client.update_routine(key.api_key, routine_id, draft)
            else:
                base = replace(base, state=RoutineState.SENDING)
                self._store.save_routine(base)
                routine_id = self._client.create_routine(key.api_key, draft)
        except HevyNotFoundError:
            gone = reused or record
            if gone is not None:
                records[gone.slot] = replace(gone, routine_id=None)
                self._store.save_routine(records[gone.slot])
            return self._send_one(key, slot, draft, records, now, spare=None)
        except HevyUnreachableError:
            records[slot] = base  # the run's error handler keeps a create cut short as sending
            raise
        except HevyUnavailableError:
            self._store.save_routine(_retry(base, UNREACHABLE, now))
            return True
        except HevyRequestRejectedError as error:
            failed = replace(base, state=RoutineState.FAILED)
            self._store.save_routine(_retry(failed, _reason(error), now))
            return True
        records[slot] = RoutineRecord(
            slot, routine_id, draft.title, RoutineState.SENT, draft, sent_at=now
        )
        if reused is None:
            self._store.save_routine(records[slot])
        else:
            del records[reused.slot]
            self._store.move_routine(reused.slot, records[slot])
        return True

    def _remove_all(self, key: StoredHevyKey, removed: list[RoutineRecord], now: datetime) -> None:
        """Retitle the routine of each removed session, so the runner sees it is not in the plan.
        Hevy cannot delete a routine. A routine that is gone, or that was never made, needs no
        call. Hevy out of reach ends the run: this routine and the rest wait for the retry time."""
        for n, record in enumerate(removed):
            title = removed_title(record.slot.on)
            done = replace(
                record, title=title, state=RoutineState.REMOVED, error=None, retry_at=None
            )
            if record.routine_id is not None and record.draft is not None:
                if not self._updates.take():
                    return
                draft = replace(record.draft, title=title, notes=REMOVED_NOTE)
                done = replace(done, draft=draft, sent_at=now)
                try:
                    self._client.update_routine(key.api_key, record.routine_id, draft)
                except HevyNotFoundError:
                    done = replace(done, routine_id=None)
                except HevyUnreachableError:
                    for left in removed[n:]:
                        waiting = replace(left, error=UNREACHABLE, retry_at=now + RETRY)
                        self._store.save_routine(waiting)
                    return
                except (HevyUnavailableError, HevyRequestRejectedError) as error:
                    done = replace(done, error=_reason(error), retry_at=now + RETRY)
            self._store.save_routine(done)
