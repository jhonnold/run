from datetime import UTC, datetime

from pydantic import TypeAdapter, ValidationError
from sqlalchemy import Engine, delete, select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from run_app.adapters.tables import HevyConnectionRow, HevyExerciseTemplateRow, HevyRoutineRow
from run_app.errors import DatabaseUnavailableError
from run_app.hevy import (
    HevyConnection,
    HevyTemplate,
    RoutineDraft,
    RoutineRecord,
    RoutineSlot,
    RoutineState,
    StoredHevyKey,
)
from run_app.models import ExerciseKey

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
        routine id, and sends each routine that is not removed again."""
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
