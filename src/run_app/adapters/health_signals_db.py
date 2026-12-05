from collections.abc import Sequence
from datetime import UTC, date, datetime

from sqlalchemy import Engine, select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from run_app.adapters.tables import HealthSignalSyncRow, HealthSignalValueRow
from run_app.errors import DatabaseUnavailableError
from run_app.health_signals import HealthSignal, HealthSyncAttempt, HealthSyncHistory, HealthValue


def _to_db(moment: datetime) -> datetime:
    """Store an aware time as UTC with no offset, because SQLite keeps no offset."""
    return moment.astimezone(UTC).replace(tzinfo=None)


def _from_db(moment: datetime) -> datetime:
    return moment.replace(tzinfo=UTC)


def _attempt(row: HealthSignalSyncRow | None) -> HealthSyncAttempt | None:
    if row is None:
        return None
    return HealthSyncAttempt(_from_db(row.started_at), _from_db(row.finished_at), row.error)


class SqlHealthSignalStore:
    """Keep the daily values of the health signals and each read of them."""

    def __init__(self, engine: Engine) -> None:
        self._engine = engine

    def upsert(self, values: Sequence[HealthValue], fetched_at: datetime) -> None:
        """Add new values and update the ones of a known day and signal. Never deletes a value."""
        days = {value.day for value in values}
        query = select(HealthSignalValueRow).where(HealthSignalValueRow.day.in_(days))
        try:
            with Session(self._engine) as session, session.begin():
                rows = {(row.day, row.signal): row for row in session.scalars(query)}
                for value in values:
                    row = rows.setdefault(
                        (value.day, value.signal.value),
                        HealthSignalValueRow(day=value.day, signal=value.signal.value),
                    )
                    row.value = value.value
                    row.fetched_at = _to_db(fetched_at)
                    session.add(row)
        except SQLAlchemyError as error:
            raise DatabaseUnavailableError from error

    def values(self, start: date, end: date) -> list[HealthValue]:
        """The values from `start` to `end`, inclusive, oldest first."""
        query = (
            select(HealthSignalValueRow)
            .where(HealthSignalValueRow.day.between(start, end))
            .order_by(HealthSignalValueRow.day, HealthSignalValueRow.signal)
        )
        try:
            with Session(self._engine) as session:
                rows = session.scalars(query).all()
        except SQLAlchemyError as error:
            raise DatabaseUnavailableError from error
        return [HealthValue(row.day, HealthSignal(row.signal), row.value) for row in rows]

    def record(self, attempt: HealthSyncAttempt) -> None:
        row = HealthSignalSyncRow(
            started_at=_to_db(attempt.started_at),
            finished_at=_to_db(attempt.finished_at),
            error=attempt.error,
        )
        try:
            with Session(self._engine) as session, session.begin():
                session.add(row)
        except SQLAlchemyError as error:
            raise DatabaseUnavailableError from error

    def history(self) -> HealthSyncHistory:
        newest = select(HealthSignalSyncRow).order_by(HealthSignalSyncRow.id.desc()).limit(1)
        try:
            with Session(self._engine) as session:
                last_attempt = session.scalars(newest).first()
                last_success = session.scalars(
                    newest.where(HealthSignalSyncRow.error.is_(None)),
                ).first()
        except SQLAlchemyError as error:
            raise DatabaseUnavailableError from error
        return HealthSyncHistory(_attempt(last_attempt), _attempt(last_success))
