import logging
from collections.abc import Sequence
from datetime import UTC, date, datetime, time

from pydantic import TypeAdapter, ValidationError
from sqlalchemy import Engine, delete, select, update
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from run_app.adapters.hevy import parse_workout
from run_app.adapters.tables import (
    HevyConnectionRow,
    HevyExerciseTemplateRow,
    HevyRoutineRow,
    HevyWorkoutRow,
    PlanSessionRow,
)
from run_app.errors import DatabaseUnavailableError, HevyUnavailableError
from run_app.hevy import (
    DeletedWorkout,
    HevyConnection,
    HevyTemplate,
    HevyWorkout,
    RoutineDraft,
    RoutineRecord,
    RoutineSlot,
    RoutineState,
    StoredHevyKey,
    WorkoutRead,
)
from run_app.models import ExerciseKey

logger = logging.getLogger(__name__)

_DRAFT = TypeAdapter(RoutineDraft)


def _to_db(moment: datetime | None) -> datetime | None:
    """Store an aware time as UTC with no offset, because SQLite keeps no offset."""
    return None if moment is None else moment.astimezone(UTC).replace(tzinfo=None)


def _from_db(moment: datetime | None) -> datetime | None:
    return None if moment is None else moment.replace(tzinfo=UTC)


def _draft_json(draft: RoutineDraft | None) -> dict[str, object] | None:
    return None if draft is None else _DRAFT.dump_python(draft, mode="json")


def _draft(stored: dict[str, object] | None) -> RoutineDraft | None:
    try:
        return None if stored is None else _DRAFT.validate_python(stored)
    except ValidationError as error:
        raise DatabaseUnavailableError from error


def _record(row: HevyRoutineRow) -> RoutineRecord:
    return RoutineRecord(
        slot=RoutineSlot(row.on_date, row.slot),
        routine_id=row.routine_id,
        title=row.title,
        state=RoutineState(row.state),
        draft=_draft(row.draft),
        sent_at=_from_db(row.sent_at),
        error=row.error,
        retry_at=_from_db(row.retry_at),
    )


def _write(row: HevyRoutineRow, record: RoutineRecord) -> None:
    row.on_date = record.slot.on
    row.slot = record.slot.slot
    row.routine_id = record.routine_id
    row.title = record.title
    row.state = record.state.value
    row.draft = _draft_json(record.draft)
    row.sent_at = _to_db(record.sent_at)
    row.error = record.error
    row.retry_at = _to_db(record.retry_at)


def _routine_row(session: Session, slot: RoutineSlot) -> HevyRoutineRow | None:
    return session.scalars(
        select(HevyRoutineRow).where(
            HevyRoutineRow.on_date == slot.on, HevyRoutineRow.slot == slot.slot
        )
    ).one_or_none()


def _utc(moment: datetime) -> datetime:
    return moment.astimezone(UTC).replace(tzinfo=None)


def _newer(row: HevyWorkoutRow, workout: HevyWorkout) -> bool:
    """Whether the stored workout is newer than the event, or was deleted after its edit: an
    event that an overlap of reads gives again changes nothing."""
    updated_at = _utc(workout.updated_at)
    return row.updated_at > updated_at or (
        row.deleted_at is not None and row.deleted_at >= updated_at
    )


def _write_workout(row: HevyWorkoutRow, workout: HevyWorkout, at: datetime) -> None:
    row.routine_id = workout.routine_id
    row.title = workout.title
    row.started_at = _utc(workout.started_at)
    row.ended_at = _utc(workout.ended_at)
    row.updated_at = _utc(workout.updated_at)
    row.deleted_at = None
    row.body = workout.body
    row.read_at = _utc(at)


def _forget_workouts(session: Session, row: HevyConnectionRow) -> None:
    session.execute(delete(HevyWorkoutRow))
    session.execute(
        update(PlanSessionRow)
        .where(PlanSessionRow.hevy_workout_id.is_not(None))
        .values(hevy_workout_id=None, hevy_manual_link=False)
    )
    row.workouts_since = row.workouts_read_at = row.workouts_error = None


class SqlHevyStore:
    """Keep the Hevy key, the template of each exercise and the routine of each slot."""

    def __init__(self, engine: Engine) -> None:
        self._engine = engine

    def load_key(self) -> StoredHevyKey | None:
        try:
            with Session(self._engine) as session:
                row = session.get(HevyConnectionRow, 1)
        except SQLAlchemyError as error:
            raise DatabaseUnavailableError from error
        return None if row is None else StoredHevyKey(row.api_key, row.user_id)

    def connection(self) -> HevyConnection:
        try:
            with Session(self._engine) as session:
                row = session.get(HevyConnectionRow, 1)
        except SQLAlchemyError as error:
            raise DatabaseUnavailableError from error
        if row is None:
            return HevyConnection(connected=False)
        return HevyConnection(connected=True, connected_at=_from_db(row.connected_at))

    def save_key(self, key: StoredHevyKey, at: datetime) -> None:
        """Store the key. A key of another Hevy user forgets the folder, the templates and every
        routine id, and sends each routine that is not removed again. It also forgets every Hevy
        workout, the read cursor and every Hevy link of a lift, so the next link reopens them."""
        connected_at = at.astimezone(UTC).replace(tzinfo=None)
        try:
            with Session(self._engine) as session, session.begin():
                row = session.get(HevyConnectionRow, 1)
                if row is None:
                    row = HevyConnectionRow(id=1, user_id=key.user_id)
                    session.add(row)
                elif row.user_id != key.user_id:
                    row.user_id = key.user_id
                    row.folder_id = None
                    session.execute(delete(HevyExerciseTemplateRow))
                    for routine in session.scalars(select(HevyRoutineRow)):
                        routine.routine_id = None
                        if routine.state != RoutineState.REMOVED:
                            routine.state = RoutineState.SENDING.value
                            routine.retry_at = None
                            routine.error = None
                    _forget_workouts(session, row)
                row.api_key = key.api_key
                row.connected_at = connected_at
        except SQLAlchemyError as error:
            raise DatabaseUnavailableError from error

    def folder_id(self) -> int | None:
        try:
            with Session(self._engine) as session:
                row = session.get(HevyConnectionRow, 1)
        except SQLAlchemyError as error:
            raise DatabaseUnavailableError from error
        return None if row is None else row.folder_id

    def save_folder_id(self, folder_id: int) -> None:
        try:
            with Session(self._engine) as session, session.begin():
                row = session.get(HevyConnectionRow, 1)
                if row is not None:
                    row.folder_id = folder_id
        except SQLAlchemyError as error:
            raise DatabaseUnavailableError from error

    def templates(self) -> dict[ExerciseKey, HevyTemplate]:
        """The template of each exercise. A row of an exercise that left the catalog is skipped."""
        try:
            with Session(self._engine) as session:
                rows = session.scalars(select(HevyExerciseTemplateRow)).all()
        except SQLAlchemyError as error:
            raise DatabaseUnavailableError from error
        found: dict[ExerciseKey, HevyTemplate] = {}
        for row in rows:
            try:
                key = ExerciseKey(row.exercise)
            except ValueError:
                continue
            found[key] = HevyTemplate(row.template_id, row.title, row.custom)
        return found

    def save_template(self, key: ExerciseKey, template: HevyTemplate) -> None:
        try:
            with Session(self._engine) as session, session.begin():
                row = session.scalars(
                    select(HevyExerciseTemplateRow).where(
                        HevyExerciseTemplateRow.exercise == key.value
                    )
                ).one_or_none()
                if row is None:
                    row = HevyExerciseTemplateRow(exercise=key.value)
                    session.add(row)
                row.template_id = template.id
                row.title = template.title
                row.custom = template.custom
        except SQLAlchemyError as error:
            raise DatabaseUnavailableError from error

    def forget_template(self, key: ExerciseKey) -> None:
        try:
            with Session(self._engine) as session, session.begin():
                session.execute(
                    delete(HevyExerciseTemplateRow).where(
                        HevyExerciseTemplateRow.exercise == key.value
                    )
                )
        except SQLAlchemyError as error:
            raise DatabaseUnavailableError from error

    def routines(self) -> dict[RoutineSlot, RoutineRecord]:
        try:
            with Session(self._engine) as session:
                rows = session.scalars(select(HevyRoutineRow)).all()
        except SQLAlchemyError as error:
            raise DatabaseUnavailableError from error
        return {record.slot: record for record in map(_record, rows)}

    def save_routine(self, record: RoutineRecord) -> None:
        """Add the routine of the slot, or update the one stored for it."""
        try:
            with Session(self._engine) as session, session.begin():
                row = _routine_row(session, record.slot)
                if row is None:
                    row = HevyRoutineRow()
                    session.add(row)
                _write(row, record)
        except SQLAlchemyError as error:
            raise DatabaseUnavailableError from error

    def move_routine(self, old: RoutineSlot, record: RoutineRecord) -> None:
        """Move the routine of `old` to the slot of the record, in place of any row there."""
        try:
            with Session(self._engine) as session, session.begin():
                row = _routine_row(session, old)
                there = _routine_row(session, record.slot)
                if there is not None and there is not row:
                    session.delete(there)
                    session.flush()
                if row is None:
                    row = HevyRoutineRow()
                    session.add(row)
                _write(row, record)
        except SQLAlchemyError as error:
            raise DatabaseUnavailableError from error

    def save_workouts(self, items: Sequence[HevyWorkout | DeletedWorkout], at: datetime) -> None:
        """Add or update each workout by its Hevy id, and mark each deleted one, in one
        transaction. The items come newest first, as Hevy lists them, so the first item of an id
        wins. A deletion of an unknown id adds nothing."""
        first: dict[str, HevyWorkout | DeletedWorkout] = {}
        for item in items:
            first.setdefault(item.id, item)
        try:
            with Session(self._engine) as session, session.begin():
                known = session.scalars(
                    select(HevyWorkoutRow).where(HevyWorkoutRow.workout_id.in_(first))
                )
                rows = {row.workout_id: row for row in known}
                for workout_id, item in first.items():
                    row = rows.get(workout_id)
                    if isinstance(item, DeletedWorkout):
                        if row is not None and row.deleted_at is None:
                            row.deleted_at = _utc(item.deleted_at or at)
                    elif row is None:
                        row = HevyWorkoutRow(workout_id=workout_id)
                        _write_workout(row, item, at)
                        session.add(row)
                    elif not _newer(row, item):
                        _write_workout(row, item, at)
        except SQLAlchemyError as error:
            raise DatabaseUnavailableError from error

    def workouts(self, since: date) -> list[HevyWorkout]:
        """The workouts not deleted that started from `since` on, UTC, by start. A stored body
        that no longer reads is skipped with a warning that names its Hevy id."""
        query = (
            select(HevyWorkoutRow.workout_id, HevyWorkoutRow.body)
            .where(
                HevyWorkoutRow.deleted_at.is_(None),
                HevyWorkoutRow.started_at >= datetime.combine(since, time()),
            )
            .order_by(HevyWorkoutRow.started_at, HevyWorkoutRow.workout_id)
        )
        try:
            with Session(self._engine) as session:
                bodies = [(row.workout_id, row.body) for row in session.execute(query)]
        except SQLAlchemyError as error:
            raise DatabaseUnavailableError from error
        found: list[HevyWorkout] = []
        for workout_id, body in bodies:
            try:
                found.append(parse_workout(body))
            except HevyUnavailableError:
                logger.warning(
                    "The stored Hevy workout %s no longer reads; it is skipped", workout_id
                )
        return found

    def unplanned_workouts(self) -> frozenset[str]:
        """The Hevy ids of the workouts whose link the runner removed."""
        query = select(HevyWorkoutRow.workout_id).where(HevyWorkoutRow.unplanned_at.is_not(None))
        try:
            with Session(self._engine) as session:
                return frozenset(session.scalars(query))
        except SQLAlchemyError as error:
            raise DatabaseUnavailableError from error

    def routine_slots(self) -> dict[str, RoutineSlot]:
        """The slot of each routine that Hevy holds, by its routine id, past slots included."""
        query = select(HevyRoutineRow).where(HevyRoutineRow.routine_id.is_not(None))
        try:
            with Session(self._engine) as session:
                rows = session.scalars(query).all()
        except SQLAlchemyError as error:
            raise DatabaseUnavailableError from error
        return {
            row.routine_id: RoutineSlot(row.on_date, row.slot)
            for row in rows
            if row.routine_id is not None
        }

    def read_state(self) -> WorkoutRead:
        try:
            with Session(self._engine) as session:
                row = session.get(HevyConnectionRow, 1)
        except SQLAlchemyError as error:
            raise DatabaseUnavailableError from error
        if row is None:
            return WorkoutRead()
        return WorkoutRead(
            _from_db(row.workouts_since), _from_db(row.workouts_read_at), row.workouts_error
        )

    def save_read(self, read: WorkoutRead) -> None:
        """Store the cursor and the outcome of a read. With no key stored, nothing."""
        try:
            with Session(self._engine) as session, session.begin():
                row = session.get(HevyConnectionRow, 1)
                if row is not None:
                    row.workouts_since = _to_db(read.since)
                    row.workouts_read_at = _to_db(read.read_at)
                    row.workouts_error = read.error
        except SQLAlchemyError as error:
            raise DatabaseUnavailableError from error
