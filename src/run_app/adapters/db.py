from collections.abc import Callable, Collection, Sequence
from dataclasses import replace
from datetime import UTC, date, datetime, time, timedelta
from pathlib import Path
from typing import Annotated, Literal

from alembic import command
from alembic.config import Config
from pydantic import BaseModel, Field, JsonValue, TypeAdapter, ValidationError
from sqlalchemy import (
    ColumnElement,
    Engine,
    Select,
    create_engine,
    delete,
    func,
    make_url,
    or_,
    select,
    text,
    update,
)
from sqlalchemy.exc import IntegrityError, SQLAlchemyError
from sqlalchemy.orm import Session, aliased

from run_app.adapters.tables import (
    ActivityFileRow,
    ActivityRouteRow,
    ActivityRow,
    AdjustmentRow,
    Base,
    BaselineRow,
    BestEffortRow,
    BestEffortScanRow,
    DisruptionRow,
    EventRow,
    ExerciseListRow,
    GarminConnectionRow,
    GarminResponseRow,
    GarminSyncRow,
    HeartRateZonesRow,
    HevyWorkoutRow,
    HomeGymRow,
    LapMatchingRow,
    LiftRebuildRow,
    MaintenanceTargetRow,
    NextWeekRow,
    NiggleRow,
    PlanBuildRow,
    PlanExerciseRow,
    PlanRow,
    PlanSessionRow,
    PlanStepRow,
    PlanWeekRow,
    RecoveryLengthRow,
    RestTimersRow,
    ResultRow,
    TuneUpRaceRow,
    UnitsRow,
    UnplannedActivityRow,
    WeeklyTemplateRow,
    WeekStartRow,
)
from run_app.adjustments import held_ids, undo_blocker, undoable
from run_app.disruptions import (
    PROPOSAL_ENDED,
    REMOVED,
    WAITING_ENDED,
    eased_until,
    inside,
    overlap,
    planned_again,
    proposal_key,
)
from run_app.errors import (
    AdjustmentNotFoundError,
    AdjustmentNotRunningError,
    AdjustmentNotUndoableError,
    AdjustmentNotWaitingError,
    BestEffortNotFoundError,
    BuildInProgressError,
    DatabaseUnavailableError,
    DisruptionNotFoundError,
    DisruptionOverlapError,
    InvalidNiggleError,
    NiggleNotFoundError,
    PlanChangedError,
    RequestRunningError,
    SessionNotFoundError,
)
from run_app.models import (
    DEFAULT_REST_S,
    Activity,
    ActivityFile,
    ActivityRoute,
    ActivityType,
    AdjustedSession,
    Adjustment,
    AdjustmentKind,
    AdjustmentStatus,
    BaselineCorrections,
    BestEffort,
    BodyPart,
    BuildReason,
    BuildState,
    BuildTry,
    Disruption,
    DisruptionMode,
    DistanceUnit,
    EffortDistance,
    EffortRecord,
    EquipmentProfile,
    Event,
    EventResult,
    ExerciseKey,
    FitnessTrend,
    GarminResponse,
    GearKey,
    Guardrail,
    GuardrailFailure,
    HandMark,
    HeartRateZones,
    HomeGym,
    LatLon,
    LiftExercise,
    LiftingSession,
    MajorRule,
    MobilitySession,
    NextWeek,
    NextWeekChange,
    NextWeekStatus,
    Niggle,
    PaceZoneName,
    Phase,
    Plan,
    PlanBuild,
    PlanKind,
    PlanSession,
    PlanState,
    PlanType,
    Proposal,
    RecoveryLength,
    RestTimers,
    Result,
    RunEffort,
    RunSession,
    RunStep,
    RunType,
    SavedDisruption,
    SavedLapMatching,
    SavedNiggle,
    SessionState,
    Side,
    SkeletonWeek,
    StepKind,
    StoredGarminKey,
    SyncAttempt,
    SyncHistory,
    Trigger,
    TriggerFacts,
    TriggerKind,
    TuneUpRace,
    Undo,
    Units,
    WeekChange,
    Weekday,
    WeeklyTemplate,
    WeekRules,
    WeightUnit,
)
from run_app.niggles import RESOLVED, open_clash
from run_app.plan import DETAIL_WEEKS, week_of

MIGRATIONS_DIR = Path(__file__).resolve().parent.parent / "migrations"


def create_db_engine(url: str) -> Engine:
    parsed = make_url(url)
    if parsed.get_backend_name() == "sqlite" and parsed.database not in {None, "", ":memory:"}:
        Path(str(parsed.database)).parent.mkdir(parents=True, exist_ok=True)
    return create_engine(url)


def migration_config() -> Config:
    config = Config()
    config.set_main_option("script_location", str(MIGRATIONS_DIR))
    return config


def upgrade_to_head(engine: Engine) -> None:
    config = migration_config()
    with engine.begin() as connection:
        config.attributes["connection"] = connection
        command.upgrade(config, "head")


class SqlSchemaProbe:
    def __init__(self, engine: Engine) -> None:
        self._engine = engine

    def schema_revision(self) -> str:
        try:
            with self._engine.connect() as connection:
                revision = connection.execute(
                    text("SELECT version_num FROM alembic_version"),
                ).scalar_one()
        except SQLAlchemyError as error:
            raise DatabaseUnavailableError from error
        return str(revision)


class SqlGarminKeyStore:
    """Keep the one Garmin Personal API key in the database."""

    def __init__(self, engine: Engine) -> None:
        self._engine = engine

    def load(self) -> StoredGarminKey | None:
        try:
            with Session(self._engine) as session:
                row = session.get(GarminConnectionRow, 1)
        except SQLAlchemyError as error:
            raise DatabaseUnavailableError from error
        if row is None:
            return None
        return StoredGarminKey(api_key=row.api_key, expires_on=row.expires_on)

    def save(self, key: StoredGarminKey) -> None:
        row = GarminConnectionRow(id=1, api_key=key.api_key, expires_on=key.expires_on)
        try:
            with Session(self._engine) as session, session.begin():
                session.merge(row)
        except SQLAlchemyError as error:
            raise DatabaseUnavailableError from error


class SqlSettingsStore:
    """Keep the runner's units, weekly template, home gym, exercise list, baseline corrections,
    weekly volume target and recovery block length, one row each."""

    def __init__(self, engine: Engine) -> None:
        self._engine = engine

    def load_units(self) -> Units | None:
        try:
            with Session(self._engine) as session:
                row = session.get(UnitsRow, 1)
        except SQLAlchemyError as error:
            raise DatabaseUnavailableError from error
        if row is None:
            return None
        return Units(distance=DistanceUnit(row.distance_unit), weight=WeightUnit(row.weight_unit))

    def save_units(self, units: Units) -> None:
        row = UnitsRow(id=1, distance_unit=units.distance.value, weight_unit=units.weight.value)
        try:
            with Session(self._engine) as session, session.begin():
                session.merge(row)
        except SQLAlchemyError as error:
            raise DatabaseUnavailableError from error

    def load_weekly_template(self) -> WeeklyTemplate | None:
        try:
            with Session(self._engine) as session:
                row = session.get(WeeklyTemplateRow, 1)
        except SQLAlchemyError as error:
            raise DatabaseUnavailableError from error
        if row is None:
            return None
        return WeeklyTemplate(
            run_days=frozenset(Weekday(day) for day in row.run_days),
            long_run_day=Weekday(row.long_run_day),
            lifting_days=frozenset(Weekday(day) for day in row.lifting_days),
            max_session_min=row.max_session_min,
            max_long_run_min=row.max_long_run_min,
            long_run_share_max=row.long_run_share_max,
            long_run_max_m=row.long_run_max_m,
        )

    def save_weekly_template(self, template: WeeklyTemplate) -> None:
        row = WeeklyTemplateRow(
            id=1,
            run_days=_day_names(template.run_days),
            long_run_day=template.long_run_day.value,
            lifting_days=_day_names(template.lifting_days),
            max_session_min=template.max_session_min,
            max_long_run_min=template.max_long_run_min,
            long_run_share_max=template.long_run_share_max,
            long_run_max_m=template.long_run_max_m,
        )
        try:
            with Session(self._engine) as session, session.begin():
                session.merge(row)
        except SQLAlchemyError as error:
            raise DatabaseUnavailableError from error

    def load_home_gym(self) -> HomeGym | None:
        try:
            with Session(self._engine) as session:
                row = session.get(HomeGymRow, 1)
        except SQLAlchemyError as error:
            raise DatabaseUnavailableError from error
        if row is None:
            return None
        known = {key.value for key in GearKey}
        return HomeGym(
            gear=frozenset(GearKey(key) for key in row.gear if key in known),
            custom_gear=tuple(row.custom_gear),
        )

    def save_home_gym(self, home_gym: HomeGym) -> None:
        row = HomeGymRow(
            id=1,
            gear=[key.value for key in GearKey if key in home_gym.gear],
            custom_gear=list(home_gym.custom_gear),
        )
        try:
            with Session(self._engine) as session, session.begin():
                session.merge(row)
        except SQLAlchemyError as error:
            raise DatabaseUnavailableError from error

    def load_approved_exercises(self) -> frozenset[ExerciseKey] | None:
        """Return the approved exercises, or None before the first save.

        Keys that are no longer in the catalog are left out.
        """
        try:
            with Session(self._engine) as session:
                row = session.get(ExerciseListRow, 1)
        except SQLAlchemyError as error:
            raise DatabaseUnavailableError from error
        if row is None:
            return None
        known = {key.value for key in ExerciseKey}
        return frozenset(ExerciseKey(key) for key in row.approved if key in known)

    def save_approved_exercises(self, approved: frozenset[ExerciseKey]) -> None:
        row = ExerciseListRow(id=1, approved=[key.value for key in ExerciseKey if key in approved])
        try:
            with Session(self._engine) as session, session.begin():
                session.merge(row)
        except SQLAlchemyError as error:
            raise DatabaseUnavailableError from error

    def load_baseline(self) -> BaselineCorrections | None:
        try:
            with Session(self._engine) as session:
                row = session.get(BaselineRow, 1)
        except SQLAlchemyError as error:
            raise DatabaseUnavailableError from error
        if row is None:
            return None
        return BaselineCorrections(
            weekly_distance_m=row.weekly_distance_m,
            runs_per_week=row.runs_per_week,
            longest_run_m=row.longest_run_m,
            easy_pace_s_per_km=row.easy_pace_s_per_km,
        )

    def save_baseline(self, corrections: BaselineCorrections) -> None:
        row = BaselineRow(
            id=1,
            weekly_distance_m=corrections.weekly_distance_m,
            runs_per_week=corrections.runs_per_week,
            longest_run_m=corrections.longest_run_m,
            easy_pace_s_per_km=corrections.easy_pace_s_per_km,
        )
        try:
            with Session(self._engine) as session, session.begin():
                session.merge(row)
        except SQLAlchemyError as error:
            raise DatabaseUnavailableError from error

    def load_maintenance_target(self) -> float | None:
        try:
            with Session(self._engine) as session:
                row = session.get(MaintenanceTargetRow, 1)
        except SQLAlchemyError as error:
            raise DatabaseUnavailableError from error
        return None if row is None else row.weekly_m

    def save_maintenance_target(self, weekly_m: float) -> None:
        try:
            with Session(self._engine) as session, session.begin():
                session.merge(MaintenanceTargetRow(id=1, weekly_m=weekly_m))
        except SQLAlchemyError as error:
            raise DatabaseUnavailableError from error

    def load_recovery_length(self) -> RecoveryLength | None:
        try:
            with Session(self._engine) as session:
                row = session.get(RecoveryLengthRow, 1)
        except SQLAlchemyError as error:
            raise DatabaseUnavailableError from error
        return None if row is None else RecoveryLength(row.length)

    def save_recovery_length(self, length: RecoveryLength) -> None:
        try:
            with Session(self._engine) as session, session.begin():
                session.merge(RecoveryLengthRow(id=1, length=length.value))
        except SQLAlchemyError as error:
            raise DatabaseUnavailableError from error

    def load_week_start(self) -> Weekday | None:
        try:
            with Session(self._engine) as session:
                row = session.get(WeekStartRow, 1)
        except SQLAlchemyError as error:
            raise DatabaseUnavailableError from error
        return None if row is None else Weekday(row.day)

    def save_week_start(self, day: Weekday) -> None:
        try:
            with Session(self._engine) as session, session.begin():
                session.merge(WeekStartRow(id=1, day=day.value))
        except SQLAlchemyError as error:
            raise DatabaseUnavailableError from error

    def load_rest_timers(self) -> RestTimers | None:
        try:
            with Session(self._engine) as session:
                row = session.get(RestTimersRow, 1)
        except SQLAlchemyError as error:
            raise DatabaseUnavailableError from error
        return None if row is None else RestTimers(row.legs_s, row.core_s, row.upper_s)

    def save_rest_timers(self, timers: RestTimers) -> None:
        try:
            with Session(self._engine) as session, session.begin():
                session.merge(
                    RestTimersRow(
                        id=1, legs_s=timers.legs_s, core_s=timers.core_s, upper_s=timers.upper_s
                    )
                )
        except SQLAlchemyError as error:
            raise DatabaseUnavailableError from error


def _day_names(days: frozenset[Weekday]) -> list[str]:
    """The days from Monday to Sunday."""
    return [day.value for day in Weekday if day in days]


def _to_db(moment: datetime) -> datetime:
    """Store an aware time as UTC with no offset, because SQLite keeps no offset."""
    return moment.astimezone(UTC).replace(tzinfo=None)


def _from_db(moment: datetime) -> datetime:
    return moment.replace(tzinfo=UTC)


class SqlActivityStore:
    def __init__(self, engine: Engine) -> None:
        self._engine = engine

    def upsert(self, activities: Sequence[Activity]) -> None:
        """Add new activities and update the ones with a known Garmin id."""
        ids = [activity.garmin_id for activity in activities]
        try:
            with Session(self._engine) as session, session.begin():
                known = session.scalars(select(ActivityRow).where(ActivityRow.garmin_id.in_(ids)))
                rows = {row.garmin_id: row for row in known}
                for activity in activities:
                    # A repeat within one batch (pages can shift) updates the same row.
                    row = rows.setdefault(activity.garmin_id, ActivityRow())
                    _fill_activity_row(row, activity)
                    session.add(row)
        except SQLAlchemyError as error:
            raise DatabaseUnavailableError from error

    def list(self, since: date | None = None) -> list[Activity]:
        """Return the activities that started on or after `since`, newest first."""
        query = select(ActivityRow).order_by(ActivityRow.started_at_local.desc())
        if since is not None:
            query = query.where(ActivityRow.started_at_local >= datetime.combine(since, time()))
        try:
            with Session(self._engine) as session:
                rows = session.scalars(query).all()
        except SQLAlchemyError as error:
            raise DatabaseUnavailableError from error
        return [_activity(row) for row in rows]

    def get(self, garmin_id: int) -> Activity | None:
        query = select(ActivityRow).where(ActivityRow.garmin_id == garmin_id)
        try:
            with Session(self._engine) as session:
                row = session.scalars(query).first()
        except SQLAlchemyError as error:
            raise DatabaseUnavailableError from error
        return _activity(row) if row is not None else None


def _fill_activity_row(row: ActivityRow, activity: Activity) -> None:
    row.garmin_id = activity.garmin_id
    row.type = activity.type.value
    row.name = activity.name
    row.started_at_local = activity.started_at_local
    row.started_at_utc = _to_db(activity.started_at_utc)
    row.duration_s = activity.duration_s
    row.distance_m = activity.distance_m
    row.average_hr = activity.average_hr


def _activity(row: ActivityRow) -> Activity:
    return Activity(
        garmin_id=row.garmin_id,
        type=ActivityType(row.type),
        name=row.name,
        started_at_local=row.started_at_local,
        started_at_utc=_from_db(row.started_at_utc),
        duration_s=row.duration_s,
        distance_m=row.distance_m,
        average_hr=row.average_hr,
    )


class SqlSyncLog:
    """Keep each raw Garmin response and each sync attempt."""

    def __init__(self, engine: Engine) -> None:
        self._engine = engine

    def add_responses(self, responses: Sequence[GarminResponse]) -> None:
        rows = [
            GarminResponseRow(
                endpoint=response.endpoint,
                fetched_at=_to_db(response.fetched_at),
                body=response.body,
            )
            for response in responses
        ]
        self._add(rows)

    def record(self, attempt: SyncAttempt) -> None:
        row = GarminSyncRow(
            started_at=_to_db(attempt.started_at),
            finished_at=_to_db(attempt.finished_at),
            error=attempt.error,
        )
        self._add([row])

    def history(self) -> SyncHistory:
        newest = select(GarminSyncRow).order_by(GarminSyncRow.id.desc()).limit(1)
        try:
            with Session(self._engine) as session:
                last_attempt = session.scalars(newest).first()
                last_success = session.scalars(
                    newest.where(GarminSyncRow.error.is_(None)),
                ).first()
        except SQLAlchemyError as error:
            raise DatabaseUnavailableError from error
        return SyncHistory(
            last_attempt=_attempt(last_attempt),
            last_success=_attempt(last_success),
        )

    def _add(self, rows: Sequence[Base]) -> None:
        try:
            with Session(self._engine) as session, session.begin():
                session.add_all(rows)
        except SQLAlchemyError as error:
            raise DatabaseUnavailableError from error


def _attempt(row: GarminSyncRow | None) -> SyncAttempt | None:
    if row is None:
        return None
    return SyncAttempt(
        started_at=_from_db(row.started_at),
        finished_at=_from_db(row.finished_at),
        error=row.error,
    )


class SqlLapMatchingStore:
    """Keep the laps of each activity as the runner matched them to steps by hand."""

    def __init__(self, engine: Engine) -> None:
        self._engine = engine

    def get(self, garmin_id: int) -> SavedLapMatching | None:
        query = select(LapMatchingRow).where(LapMatchingRow.garmin_id == garmin_id)
        try:
            with Session(self._engine) as session:
                row = session.scalars(query).first()
        except SQLAlchemyError as error:
            raise DatabaseUnavailableError from error
        if row is None:
            return None
        return SavedLapMatching(row.garmin_id, row.session_id, row.steps_key, tuple(row.legs))

    def save(self, matching: SavedLapMatching) -> None:
        query = select(LapMatchingRow).where(LapMatchingRow.garmin_id == matching.garmin_id)
        try:
            with Session(self._engine) as session, session.begin():
                row = session.scalars(query).first()
                if row is None:
                    row = LapMatchingRow(garmin_id=matching.garmin_id)
                    session.add(row)
                row.session_id = matching.session_id
                row.steps_key = matching.steps_key
                row.legs = list(matching.legs)
        except SQLAlchemyError as error:
            raise DatabaseUnavailableError from error

    def delete(self, garmin_id: int) -> None:
        try:
            with Session(self._engine) as session, session.begin():
                session.execute(delete(LapMatchingRow).where(LapMatchingRow.garmin_id == garmin_id))
        except SQLAlchemyError as error:
            raise DatabaseUnavailableError from error


class SqlActivityFileStore:
    """Keep each activity file that Garmin sent, or the fact that Garmin has none."""

    def __init__(self, engine: Engine) -> None:
        self._engine = engine

    def get(self, garmin_id: int) -> ActivityFile | None:
        query = select(ActivityFileRow).where(ActivityFileRow.garmin_id == garmin_id)
        try:
            with Session(self._engine) as session:
                row = session.scalars(query).first()
        except SQLAlchemyError as error:
            raise DatabaseUnavailableError from error
        if row is None:
            return None
        return ActivityFile(
            garmin_id=row.garmin_id,
            fetched_at=_from_db(row.fetched_at),
            content=row.content,
        )

    def add(self, file: ActivityFile) -> None:
        row = ActivityFileRow(
            garmin_id=file.garmin_id,
            fetched_at=_to_db(file.fetched_at),
            content=file.content,
        )
        try:
            with Session(self._engine) as session, session.begin():
                session.add(row)
        except SQLAlchemyError as error:
            raise DatabaseUnavailableError from error


class SqlBestEffortStore:
    """Keep the best efforts of each run, and which runs have been scanned for them."""

    def __init__(self, engine: Engine) -> None:
        self._engine = engine

    def missing_runs(self, limit: int) -> list[int]:
        """The newest runs that have not been scanned yet."""
        scanned = select(BestEffortScanRow.garmin_id)
        query = (
            select(ActivityRow.garmin_id)
            .where(ActivityRow.type == ActivityType.RUN.value)
            .where(ActivityRow.garmin_id.not_in(scanned))
            .order_by(ActivityRow.started_at_local.desc())
            .limit(limit)
        )
        try:
            with Session(self._engine) as session:
                return list(session.scalars(query))
        except SQLAlchemyError as error:
            raise DatabaseUnavailableError from error

    def scanned(self) -> int:
        """How many runs have been scanned."""
        try:
            with Session(self._engine) as session:
                return session.scalar(select(func.count()).select_from(BestEffortScanRow)) or 0
        except SQLAlchemyError as error:
            raise DatabaseUnavailableError from error

    def save(self, garmin_id: int, efforts: Sequence[BestEffort], scanned_at: datetime) -> None:
        """Store the run's best efforts and mark it scanned. An effort keeps its exclusion."""
        known = select(BestEffortRow).where(BestEffortRow.garmin_id == garmin_id)
        scan = select(BestEffortScanRow).where(BestEffortScanRow.garmin_id == garmin_id)
        try:
            with Session(self._engine) as session, session.begin():
                rows = {row.distance: row for row in session.scalars(known)}
                for effort in efforts:
                    row = rows.setdefault(
                        effort.distance.value,
                        BestEffortRow(garmin_id=garmin_id, distance=effort.distance.value),
                    )
                    row.elapsed_s = effort.elapsed_s
                    session.add(row)
                scan_row = session.scalars(scan).first() or BestEffortScanRow(garmin_id=garmin_id)
                scan_row.scanned_at = _to_db(scanned_at)
                session.add(scan_row)
        except SQLAlchemyError as error:
            raise DatabaseUnavailableError from error

    def top(self, distance: EffortDistance, limit: int) -> list[EffortRecord]:
        """The fastest efforts over the distance that are not excluded, fastest first."""
        return self._records(distance, excluded=False, limit=limit)

    def excluded(self, distance: EffortDistance) -> list[EffortRecord]:
        """The excluded efforts over the distance, fastest first."""
        return self._records(distance, excluded=True, limit=None)

    def of_run(self, garmin_id: int, ranks: int) -> list[RunEffort]:
        """The run's efforts, shortest distance first, with a rank for those in the top `ranks`."""
        other = aliased(BestEffortRow)
        faster = (
            select(func.count())
            .select_from(other)
            .join(ActivityRow, ActivityRow.garmin_id == other.garmin_id)
            .where(other.distance == BestEffortRow.distance)
            .where(other.excluded.is_(False))
            .where(other.elapsed_s < BestEffortRow.elapsed_s)
            .correlate(BestEffortRow)
            .scalar_subquery()
        )
        query = select(BestEffortRow, faster).where(BestEffortRow.garmin_id == garmin_id)
        try:
            with Session(self._engine) as session:
                rows = {EffortDistance(row.distance): (row, n) for row, n in session.execute(query)}
        except SQLAlchemyError as error:
            raise DatabaseUnavailableError from error
        return [
            RunEffort(
                distance,
                row.elapsed_s,
                excluded=row.excluded,
                rank=n + 1 if n < ranks and not row.excluded else None,
            )
            for distance in EffortDistance
            if distance in rows
            for row, n in [rows[distance]]
        ]

    def set_excluded(self, garmin_id: int, distance: EffortDistance, *, excluded: bool) -> None:
        query = (
            select(BestEffortRow)
            .where(BestEffortRow.garmin_id == garmin_id)
            .where(BestEffortRow.distance == distance.value)
        )
        try:
            with Session(self._engine) as session, session.begin():
                row = session.scalars(query).first()
                if row is None:
                    raise BestEffortNotFoundError
                row.excluded = excluded
        except SQLAlchemyError as error:
            raise DatabaseUnavailableError from error

    def _records(
        self, distance: EffortDistance, *, excluded: bool, limit: int | None
    ) -> list[EffortRecord]:
        query = (
            select(BestEffortRow, ActivityRow)
            .join(ActivityRow, ActivityRow.garmin_id == BestEffortRow.garmin_id)
            .where(BestEffortRow.distance == distance.value)
            .where(BestEffortRow.excluded == excluded)
            .order_by(BestEffortRow.elapsed_s)
            .limit(limit)
        )
        try:
            with Session(self._engine) as session:
                rows = session.execute(query).all()
        except SQLAlchemyError as error:
            raise DatabaseUnavailableError from error
        return [EffortRecord(_activity(activity), effort.elapsed_s) for effort, activity in rows]


class SqlActivityRouteStore:
    """Keep the route thumbnail of each run, or the fact that it has none."""

    def __init__(self, engine: Engine) -> None:
        self._engine = engine

    def get(self, garmin_id: int) -> ActivityRoute | None:
        query = select(ActivityRouteRow).where(ActivityRouteRow.garmin_id == garmin_id)
        try:
            with Session(self._engine) as session:
                row = session.scalars(query).first()
        except SQLAlchemyError as error:
            raise DatabaseUnavailableError from error
        return _route(row) if row is not None else None

    def get_many(self, garmin_ids: Sequence[int]) -> dict[int, tuple[LatLon, ...]]:
        query = (
            select(ActivityRouteRow)
            .where(ActivityRouteRow.garmin_id.in_(garmin_ids))
            .where(ActivityRouteRow.points.is_not(None))
        )
        try:
            with Session(self._engine) as session:
                rows = session.scalars(query).all()
        except SQLAlchemyError as error:
            raise DatabaseUnavailableError from error
        return {
            row.garmin_id: thumbnail
            for row in rows
            if (thumbnail := _route(row).thumbnail) is not None
        }

    def missing_runs(self, limit: int) -> list[int]:
        stored = select(ActivityRouteRow.garmin_id)
        query = (
            select(ActivityRow.garmin_id)
            .where(ActivityRow.type == ActivityType.RUN.value)
            .where(ActivityRow.garmin_id.not_in(stored))
            .order_by(ActivityRow.started_at_local.desc())
            .limit(limit)
        )
        try:
            with Session(self._engine) as session:
                return list(session.scalars(query))
        except SQLAlchemyError as error:
            raise DatabaseUnavailableError from error

    def upsert(self, route: ActivityRoute) -> None:
        query = select(ActivityRouteRow).where(ActivityRouteRow.garmin_id == route.garmin_id)
        try:
            with Session(self._engine) as session, session.begin():
                row = session.scalars(query).first() or ActivityRouteRow(garmin_id=route.garmin_id)
                row.computed_at = _to_db(route.computed_at)
                row.points = (
                    [[point.lat, point.lon] for point in route.thumbnail]
                    if route.thumbnail is not None
                    else None
                )
                session.add(row)
        except SQLAlchemyError as error:
            raise DatabaseUnavailableError from error


def _route(row: ActivityRouteRow) -> ActivityRoute:
    return ActivityRoute(
        garmin_id=row.garmin_id,
        computed_at=_from_db(row.computed_at),
        thumbnail=tuple(LatLon(lat, lon) for lat, lon in row.points)
        if row.points is not None
        else None,
    )


class SqlHeartRateZoneStore:
    """Keep the latest heart rate zones of each sport."""

    def __init__(self, engine: Engine) -> None:
        self._engine = engine

    def get(self, sport: str) -> HeartRateZones | None:
        query = select(HeartRateZonesRow).where(HeartRateZonesRow.sport == sport)
        try:
            with Session(self._engine) as session:
                row = session.scalars(query).first()
        except SQLAlchemyError as error:
            raise DatabaseUnavailableError from error
        return _hr_zones(row) if row is not None else None

    def upsert(self, zones: Sequence[HeartRateZones]) -> None:
        sports = {z.sport for z in zones}
        query = select(HeartRateZonesRow).where(HeartRateZonesRow.sport.in_(sports))
        try:
            with Session(self._engine) as session, session.begin():
                rows = {row.sport: row for row in session.scalars(query)}
                for z in zones:
                    row = rows.setdefault(z.sport, HeartRateZonesRow(sport=z.sport))
                    row.fetched_at = _to_db(z.fetched_at)
                    (
                        row.zone1_floor_bpm,
                        row.zone2_floor_bpm,
                        row.zone3_floor_bpm,
                        row.zone4_floor_bpm,
                        row.zone5_floor_bpm,
                    ) = z.floors_bpm
                    row.max_hr = z.max_hr
                    session.add(row)
        except SQLAlchemyError as error:
            raise DatabaseUnavailableError from error


def _hr_zones(row: HeartRateZonesRow) -> HeartRateZones:
    return HeartRateZones(
        sport=row.sport,
        floors_bpm=(
            row.zone1_floor_bpm,
            row.zone2_floor_bpm,
            row.zone3_floor_bpm,
            row.zone4_floor_bpm,
            row.zone5_floor_bpm,
        ),
        fetched_at=_from_db(row.fetched_at),
        max_hr=row.max_hr,
    )


class SqlResultStore:
    """Keep each result that the runner logged."""

    def __init__(self, engine: Engine) -> None:
        self._engine = engine

    def list(self) -> list[Result]:
        """Return the results in the order they were last logged. A re-logged result moves last."""
        try:
            with Session(self._engine) as session:
                query = select(ResultRow).order_by(ResultRow.logged_at, ResultRow.id)
                rows = session.scalars(query).all()
        except SQLAlchemyError as error:
            raise DatabaseUnavailableError from error
        return [
            Result(
                distance_m=row.distance_m,
                duration_s=row.duration_s,
                run_on=row.run_on,
                name=row.name,
                garmin_id=row.garmin_id,
            )
            for row in rows
        ]

    def save(self, result: Result, logged_at: datetime) -> None:
        """Add the result. A result from a Garmin activity that is already logged updates it."""
        try:
            with Session(self._engine) as session, session.begin():
                row = None
                if result.garmin_id is not None:
                    query = select(ResultRow).where(ResultRow.garmin_id == result.garmin_id)
                    row = session.scalars(query).first()
                row = row or ResultRow(garmin_id=result.garmin_id)
                row.name = result.name
                row.distance_m = result.distance_m
                row.duration_s = result.duration_s
                row.run_on = result.run_on
                row.logged_at = _to_db(logged_at)
                session.add(row)
        except SQLAlchemyError as error:
            raise DatabaseUnavailableError from error


class SqlPlanStore:
    """Keep the plans with their skeleton weeks and sessions. One plan is active, one pending."""

    def __init__(self, engine: Engine) -> None:
        self._engine = engine

    def add_pending(  # noqa: PLR0913 - the plan's values, and its window by keyword
        self,
        build_id: int,
        proposal: Proposal,
        starts_on: date,
        baseline_weekly_m: float,
        at: datetime,
        *,
        detail_through: int | None = None,
    ) -> Plan:
        """Store the proposal as the build's pending plan, with the last week of its detail
        window. Reject an older pending plan."""
        try:
            with Session(self._engine) as session, session.begin():
                build = session.get_one(PlanBuildRow, build_id)
                _set_state(session, PlanState.PENDING, PlanState.REJECTED)
                row = PlanRow(
                    kind=build.kind,
                    state=PlanState.PENDING.value,
                    event_id=build.event_id,
                    starts_on=starts_on,
                    baseline_weekly_m=baseline_weekly_m,
                    created_at=_to_db(at),
                    weekly_target_m=build.weekly_target_m,
                    detail_through=detail_through,
                    plan_type=build.plan_type,
                )
                session.add(row)
                session.flush()
                _add_weeks(session, row.id, starts_on, proposal)
                session.flush()
                plan = _plan(session, row)
        except SQLAlchemyError as error:
            raise DatabaseUnavailableError from error
        return plan

    def get(self, plan_id: int) -> Plan | None:
        try:
            with Session(self._engine) as session:
                row = session.get(PlanRow, plan_id)
                return None if row is None else _plan(session, row)
        except SQLAlchemyError as error:
            raise DatabaseUnavailableError from error

    def active(self) -> Plan | None:
        return self._in_state(PlanState.ACTIVE)

    def pending(self) -> Plan | None:
        return self._in_state(PlanState.PENDING)

    def approve(self, plan_id: int, at: datetime, proposal: Proposal | None = None) -> Plan:
        """Make the plan active. The active plan before it is replaced. With `proposal`, its
        weeks, sessions and lifts take the place of the plan's, in the same transaction."""
        try:
            with Session(self._engine) as session, session.begin():
                _set_state(session, PlanState.ACTIVE, PlanState.REPLACED)
                row = session.get_one(PlanRow, plan_id)
                if proposal is not None:
                    sessions = select(PlanSessionRow.id).where(PlanSessionRow.plan_id == plan_id)
                    session.execute(
                        delete(PlanExerciseRow).where(PlanExerciseRow.session_id.in_(sessions))
                    )
                    session.execute(delete(PlanStepRow).where(PlanStepRow.session_id.in_(sessions)))
                    session.execute(delete(PlanSessionRow).where(PlanSessionRow.plan_id == plan_id))
                    session.execute(delete(PlanWeekRow).where(PlanWeekRow.plan_id == plan_id))
                    _add_weeks(session, plan_id, row.starts_on, proposal)
                row.state = PlanState.ACTIVE.value
                row.approved_at = _to_db(at)
                session.flush()
                plan = _plan(session, row)
        except SQLAlchemyError as error:
            raise DatabaseUnavailableError from error
        return plan

    def reject(self, plan_id: int) -> None:
        try:
            with Session(self._engine) as session, session.begin():
                session.get_one(PlanRow, plan_id).state = PlanState.REJECTED.value
        except SQLAlchemyError as error:
            raise DatabaseUnavailableError from error

    def plan_of_session(self, session_id: int) -> Plan | None:
        """The plan that holds the session, or None when no session has the id."""
        try:
            with Session(self._engine) as session:
                row = session.get(PlanSessionRow, session_id)
                return (
                    None if row is None else _plan(session, session.get_one(PlanRow, row.plan_id))
                )
        except SQLAlchemyError as error:
            raise DatabaseUnavailableError from error

    def save_lift(self, lift: LiftingSession) -> LiftingSession:
        """Store the lifting session in place of the one with its id. The date stays.

        Raise `SessionNotFoundError` when no lifting session has the id.
        """
        try:
            with Session(self._engine) as session, session.begin():
                row = None if lift.id is None else session.get(PlanSessionRow, lift.id)
                if row is None or row.kind != "lift":
                    raise SessionNotFoundError
                _fill_lift_row(row, lift)
                for old in session.scalars(
                    select(PlanExerciseRow).where(PlanExerciseRow.session_id == row.id)
                ):
                    session.delete(old)
                # The new rows take the positions of the old ones, so the old ones go first.
                session.flush()
                session.add_all(_exercise_rows(row.id, lift))
                session.flush()
                exercises = _exercises(session, PlanExerciseRow.session_id == row.id)
                saved = _lift(row, exercises.get(row.id, ()), _linked(session, [row]))
        except SQLAlchemyError as error:
            raise DatabaseUnavailableError from error
        return saved

    def save_steps(self, plan_id: int, sessions: Sequence[RunSession]) -> int:
        """Store the steps of each run of the plan that is still planned with no steps, as the
        session that asked for them. Return how many runs took steps."""
        saved = 0
        try:
            with Session(self._engine) as session, session.begin():
                for run in sessions:
                    row = None if run.id is None else session.get(PlanSessionRow, run.id)
                    if (
                        row is None
                        or row.plan_id != plan_id
                        or _stored(session, row) != replace(run, steps=(), manual_link=False)
                    ):
                        continue
                    _write_steps(session, row, run)
                    saved += 1
        except SQLAlchemyError as error:
            raise DatabaseUnavailableError from error
        return saved

    def save_links(  # noqa: PLR0913 - the rule changes are a keyword
        self,
        plan_id: int,
        runs: Sequence[RunSession],
        lifts: Sequence[LiftingSession],
        mobility: Sequence[MobilitySession] = (),
        *,
        loads: Sequence[LiftingSession] = (),
        ruled: Sequence[AdjustedSession] = (),
    ) -> None:
        """Store the linked activity and the state of each session, by its id, in one transaction.

        Only the active plan changes: when an approve came first, nothing does. An unknown id, or
        the id of a session of another plan, is skipped. A session with a hand mark stays
        completed. Every link goes to NULL first, so that an activity that moves from one session
        to another does not break the unique index. A mobility session has a state only. The
        niggle rule changes `ruled` follow, and nothing is written when one's session changed
        meanwhile. The loads of `loads` rise, never fall, and only in a lift that is planned.
        """
        try:
            with Session(self._engine) as session, session.begin():
                if _write_links(session, plan_id, runs, lifts, mobility):
                    _write_ruled(session, plan_id, ruled)
                    _raise_loads(session, plan_id, loads)
        except PlanChangedError:
            return  # the next link catches up
        except SQLAlchemyError as error:
            raise DatabaseUnavailableError from error

    def unplanned_by_hand(self) -> frozenset[int]:
        """The Garmin ids of the activities whose link the runner removed."""
        try:
            with Session(self._engine) as session:
                return frozenset(session.scalars(select(UnplannedActivityRow.garmin_id)))
        except SQLAlchemyError as error:
            raise DatabaseUnavailableError from error

    def save_change(  # noqa: PLR0913 - the rule changes are a keyword
        self,
        plan_id: int,
        garmin_id: int,
        runs: Sequence[RunSession],
        lifts: Sequence[LiftingSession],
        *,
        removed_at: datetime | None,
        ruled: Sequence[AdjustedSession] = (),
    ) -> bool:
        """Store the links and rule changes of a change by the runner, as `save_links` does, in
        one transaction. With `removed_at`, the runner removed the activity's link and it is
        unplanned by hand from then on; with None, the runner linked it by hand. False, and
        nothing changes, when the plan is not active or a ruled session changed meanwhile."""
        try:
            with Session(self._engine) as session, session.begin():
                if not _write_links(session, plan_id, runs, lifts):
                    return False
                _write_ruled(session, plan_id, ruled)
                row = session.scalars(
                    select(UnplannedActivityRow).where(UnplannedActivityRow.garmin_id == garmin_id)
                ).first()
                if removed_at is not None and row is None:
                    session.add(UnplannedActivityRow(garmin_id=garmin_id, at=_to_db(removed_at)))
                elif removed_at is None and row is not None:
                    session.delete(row)
        except PlanChangedError:
            return False
        except SQLAlchemyError as error:
            raise DatabaseUnavailableError from error
        return True

    def save_workout_change(  # noqa: PLR0913 - the rule changes are a keyword
        self,
        plan_id: int,
        workout_id: str,
        runs: Sequence[RunSession],
        lifts: Sequence[LiftingSession],
        *,
        removed_at: datetime | None,
        ruled: Sequence[AdjustedSession] = (),
    ) -> bool:
        """Store the links and rule changes of a change of a Hevy workout's link by the runner,
        as `save_links` does, in one transaction. With `removed_at`, the runner removed the
        workout's link and it is unplanned by hand from then on; with None, the runner linked it
        by hand. False, and nothing changes, when the plan is not active, the workout is not
        stored or deleted, or a ruled session changed meanwhile."""
        try:
            with Session(self._engine) as session, session.begin():
                # The write lock first, as in `_write_links`: no read or link commits between the
                # check of the workout and the writes.
                session.execute(
                    update(PlanRow).where(PlanRow.id == plan_id).values(state=PlanRow.state)
                )
                row = session.scalars(
                    select(HevyWorkoutRow).where(HevyWorkoutRow.workout_id == workout_id)
                ).first()
                if row is None or row.deleted_at is not None:
                    return False
                if not _write_links(session, plan_id, runs, lifts):
                    return False
                _write_ruled(session, plan_id, ruled)
                if removed_at is None:
                    row.unplanned_at = None
                elif row.unplanned_at is None:
                    row.unplanned_at = _to_db(removed_at)
        except PlanChangedError:
            return False
        except SQLAlchemyError as error:
            raise DatabaseUnavailableError from error
        return True

    def sessions_of(self, garmin_ids: Sequence[int]) -> dict[int, RunSession | LiftingSession]:
        """The session that each activity links to: in the active plan, else in the replaced
        plan approved last. A replaced plan counts only before the first day of the active plan:
        from that day on, a link that is not in the active plan is stale. A link is on the day of
        its session. Pending and rejected plans are never read."""
        if not garmin_ids:
            return {}
        active_from = (
            select(PlanRow.starts_on)
            .where(PlanRow.state == PlanState.ACTIVE.value)
            .scalar_subquery()
        )
        try:
            with Session(self._engine) as session:
                # The row of the active plan comes last, after the replaced plans by approval.
                rows = session.scalars(
                    select(PlanSessionRow)
                    .join(PlanRow, PlanRow.id == PlanSessionRow.plan_id)
                    .where(
                        PlanSessionRow.garmin_id.in_(garmin_ids),
                        or_(
                            PlanRow.state == PlanState.ACTIVE.value,
                            (PlanRow.state == PlanState.REPLACED.value)
                            & or_(active_from.is_(None), PlanSessionRow.on_date < active_from),
                        ),
                    )
                    .order_by(PlanRow.state == PlanState.ACTIVE.value, PlanRow.approved_at)
                ).all()
                ids = [row.id for row in rows if row.kind == "lift"]
                exercises = _exercises(session, PlanSessionRow.id.in_(ids))
                steps = _steps(session, PlanSessionRow.id.in_([row.id for row in rows]))
                linked = _linked(session, rows)
                return {
                    row.garmin_id: _run(row, linked, steps.get(row.id, ()))
                    if row.kind == "run"
                    else _lift(row, exercises.get(row.id, ()), linked)
                    for row in rows
                    if row.garmin_id is not None
                }
        except SQLAlchemyError as error:
            raise DatabaseUnavailableError from error

    def first_plan_day(self) -> date | None:
        """The first day of any active or replaced plan. None before the first approve."""
        try:
            with Session(self._engine) as session:
                return session.scalar(
                    select(func.min(PlanRow.starts_on)).where(
                        PlanRow.state.in_([PlanState.ACTIVE.value, PlanState.REPLACED.value])
                    )
                )
        except SQLAlchemyError as error:
            raise DatabaseUnavailableError from error

    def active_weeks(self) -> tuple[date, date] | None:
        """The first day of the active plan, and the day after its last week."""
        query = (
            select(PlanRow.starts_on, func.max(PlanWeekRow.starts_on))
            .join(PlanWeekRow, PlanWeekRow.plan_id == PlanRow.id)
            .where(PlanRow.state == PlanState.ACTIVE.value)
            .group_by(PlanRow.id)
        )
        try:
            with Session(self._engine) as session:
                row = session.execute(query).first()
        except SQLAlchemyError as error:
            raise DatabaseUnavailableError from error
        return None if row is None else (row[0], row[1] + timedelta(weeks=1))

    def add_rebuild(self, session_id: int, tries: int, at: datetime) -> None:
        """Count the calls to Claude of one rebuild of the lifting session."""
        try:
            with Session(self._engine) as session, session.begin():
                session.add(LiftRebuildRow(session_id=session_id, tries=tries, at=_to_db(at)))
        except SQLAlchemyError as error:
            raise DatabaseUnavailableError from error

    def add_recovery(
        self,
        event_plan_id: int,
        proposal: Proposal,
        starts_on: date,
        baseline_weekly_m: float,
        at: datetime,
    ) -> Plan | None:
        """Replace the active event plan with the recovery block of its goal event, active at
        once, in one transaction. A pending rebuild of the event plan is rejected: approved later,
        it would replace the block. None, and nothing written, when that event plan is no longer
        the active event plan."""
        try:
            with Session(self._engine) as session, session.begin():
                # The write lock first, so that a second start cannot pass the check meanwhile.
                session.execute(
                    update(PlanRow).where(PlanRow.id == event_plan_id).values(state=PlanRow.state)
                )
                event_plan = session.get(PlanRow, event_plan_id)
                if (
                    event_plan is None
                    or event_plan.state != PlanState.ACTIVE.value
                    or event_plan.kind != PlanKind.EVENT.value
                ):
                    return None
                event_plan.state = PlanState.REPLACED.value
                rebuilds = select(PlanBuildRow.plan_id).where(
                    PlanBuildRow.base_plan_id == event_plan_id
                )
                session.execute(
                    update(PlanRow)
                    .where(PlanRow.state == PlanState.PENDING.value, PlanRow.id.in_(rebuilds))
                    .values(state=PlanState.REJECTED.value)
                )
                row = PlanRow(
                    kind=PlanKind.RECOVERY.value,
                    state=PlanState.ACTIVE.value,
                    event_id=event_plan.event_id,
                    starts_on=starts_on,
                    baseline_weekly_m=baseline_weekly_m,
                    created_at=_to_db(at),
                    approved_at=_to_db(at),
                )
                session.add(row)
                session.flush()
                _add_weeks(session, row.id, starts_on, proposal)
                session.flush()
                return _plan(session, row)
        except SQLAlchemyError as error:
            raise DatabaseUnavailableError from error

    def save_event_activity(self, plan_id: int, garmin_id: int) -> None:
        """Store the run that finished the goal event of the recovery block."""
        try:
            with Session(self._engine) as session, session.begin():
                session.get_one(PlanRow, plan_id).garmin_id = garmin_id
        except SQLAlchemyError as error:
            raise DatabaseUnavailableError from error

    def event_result(self) -> EventResult | None:
        """The goal event of the recovery block approved last, active or replaced, and its run.
        None before the first block."""
        query = (
            select(PlanRow)
            .where(
                PlanRow.kind == PlanKind.RECOVERY.value,
                PlanRow.state.in_([PlanState.ACTIVE.value, PlanState.REPLACED.value]),
            )
            .order_by(PlanRow.approved_at.desc(), PlanRow.id.desc())
        )
        try:
            with Session(self._engine) as session:
                row = session.scalars(query).first()
                if row is None or row.event_id is None:
                    return None
                event = _event(session, session.get_one(EventRow, row.event_id))
                activity = session.scalars(
                    select(ActivityRow).where(ActivityRow.garmin_id == row.garmin_id)
                ).first()
                return EventResult(row.id, event, None if activity is None else _activity(activity))
        except SQLAlchemyError as error:
            raise DatabaseUnavailableError from error

    def save_mobility(self, mobility: MobilitySession) -> MobilitySession:
        """Store the state and hand mark of the mobility session with its id.

        Raise `SessionNotFoundError` when no mobility session has the id.
        """
        try:
            with Session(self._engine) as session, session.begin():
                row = None if mobility.id is None else session.get(PlanSessionRow, mobility.id)
                if row is None or row.kind != "mobility":
                    raise SessionNotFoundError
                _fill_mark(row, mobility.state, mobility.mark)
                session.flush()
                return _mobility(row)
        except SQLAlchemyError as error:
            raise DatabaseUnavailableError from error

    def _in_state(self, state: PlanState) -> Plan | None:
        try:
            with Session(self._engine) as session:
                query = select(PlanRow).where(PlanRow.state == state.value)
                row = session.scalars(query.order_by(PlanRow.id.desc())).first()
                return None if row is None else _plan(session, row)
        except SQLAlchemyError as error:
            raise DatabaseUnavailableError from error


_UNDONE = frozenset({SessionState.PLANNED, SessionState.MISSED})
"""The states of a session that no activity or mark completes."""


def _write_links(
    session: Session,
    plan_id: int,
    runs: Sequence[RunSession],
    lifts: Sequence[LiftingSession],
    mobility: Sequence[MobilitySession] = (),
) -> bool:
    """The writes of `save_links`. False, and nothing written, when the plan is not active."""
    # A write first takes the write lock, so an approve cannot commit between the check of the
    # state and the writes.
    session.execute(update(PlanRow).where(PlanRow.id == plan_id).values(state=PlanRow.state))
    plan = session.get(PlanRow, plan_id)
    if plan is None or plan.state != PlanState.ACTIVE.value:
        return False
    rows = [
        (row, s)
        for s in (*runs, *lifts)
        if s.id is not None
        and (row := session.get(PlanSessionRow, s.id)) is not None
        and row.plan_id == plan_id
    ]
    if not _workouts_hold(session, [s for _, s in rows if isinstance(s, LiftingSession)]):
        return False
    for row, _ in rows:
        row.garmin_id = None
        row.hevy_workout_id = None
    session.flush()
    for row, s in rows:
        row.garmin_id = None if s.activity is None else s.activity.garmin_id
        row.manual_link = s.manual_link
        if isinstance(s, LiftingSession):
            row.hevy_workout_id = s.hevy_workout_id
            row.hevy_manual_link = s.hevy_manual_link
        # A snapshot read before a disruption skipped the session does not plan it again. A link
        # still completes it.
        stale = row.state == SessionState.SKIPPED.value and s.state in _UNDONE
        if (row.marked_at is None or s.state is SessionState.COMPLETED) and not stale:
            row.state = s.state.value
    for m in mobility:
        row = None if m.id is None else session.get(PlanSessionRow, m.id)
        if (
            row is not None
            and row.plan_id == plan_id
            and row.kind == "mobility"
            # Only a mark completes it: a tick that read it before an undo leaves it open.
            and (row.marked_at is None) is not (m.state is SessionState.COMPLETED)
        ):
            row.state = m.state.value
    return True


def _write_ruled(session: Session, plan_id: int, ruled: Sequence[AdjustedSession]) -> None:
    """Write the niggle rule changes of the sessions that a link write just planned again.
    Raise `PlanChangedError` when a row is not its before with the state just written."""
    plan = session.get(PlanRow, plan_id)
    for c in ruled:
        if plan is None or c.before is None or c.after is None:
            raise PlanChangedError
        before = replace(c.before, state=c.after.state, manual_link=False)
        _set_session(session, plan, AdjustedSession(before, c.after))


def _raise_loads(session: Session, plan_id: int, lifts: Sequence[LiftingSession]) -> None:
    """Raise the load of each exercise at its position, in planned lifts of the plan only."""
    for lift in lifts:
        row = None if lift.id is None else session.get(PlanSessionRow, lift.id)
        if row is None or row.plan_id != plan_id or row.state != SessionState.PLANNED.value:
            continue
        query = select(PlanExerciseRow).where(PlanExerciseRow.session_id == row.id)
        stored = {one.position: one for one in session.scalars(query)}
        for position, planned in enumerate(lift.exercises):
            one = stored.get(position)
            if one is not None and one.exercise == planned.exercise.value:
                one.load_kg = max(one.load_kg, planned.load_kg)


def _workouts_hold(session: Session, lifts: Sequence[LiftingSession]) -> bool:
    """Whether each Hevy workout that the lifts link to is stored and not deleted, and is not
    unplanned by hand unless the link is manual. A link that read the workouts before a delete,
    or before the key of another Hevy user, then writes nothing; the next link catches up."""
    wanted = {s.hevy_workout_id: s.hevy_manual_link for s in lifts if s.hevy_workout_id}
    if not wanted:
        return True
    query = select(HevyWorkoutRow).where(HevyWorkoutRow.workout_id.in_(wanted))
    found = {row.workout_id: row for row in session.scalars(query)}
    return all(
        (row := found.get(workout_id)) is not None
        and row.deleted_at is None
        and (manual or row.unplanned_at is None)
        for workout_id, manual in wanted.items()
    )


def _set_state(session: Session, old: PlanState, new: PlanState) -> None:
    for row in session.scalars(select(PlanRow).where(PlanRow.state == old.value)):
        row.state = new.value


def _add_weeks(session: Session, plan_id: int, starts_on: date, proposal: Proposal) -> None:
    weeks = {
        week.number: PlanWeekRow(
            plan_id=plan_id,
            number=week.number,
            starts_on=week.starts_on,
            phase=week.phase.value,
            volume_m=week.volume_m,
            long_run_m=week.long_run_m,
            lift_sets=week.lift_sets,
        )
        for week in proposal.weeks
    }
    session.add_all(weeks.values())
    session.flush()
    _add_sessions(session, plan_id, starts_on, weeks, proposal)


def _add_sessions(
    session: Session,
    plan_id: int,
    starts_on: date,
    weeks: dict[int, PlanWeekRow],
    proposal: Proposal,
) -> None:
    """Add the sessions, lifts and mobility of the proposal to their stored week rows."""

    def session_row(kind: str, s: RunSession | LiftingSession) -> PlanSessionRow:
        week = weeks[week_of(starts_on, s.on)]
        return PlanSessionRow(
            plan_id=week.plan_id,
            week_id=week.id,
            on_date=s.on,
            kind=kind,
            description=s.description,
            state=s.state.value,
            garmin_id=None if s.activity is None else s.activity.garmin_id,
            manual_link=s.manual_link,
        )

    runs = [(session_row("run", run), run) for run in proposal.sessions]
    for row, run in runs:
        row.run_type = run.run_type.value
        row.distance_m = run.distance_m
        row.uncapped_m = run.uncapped_m
        row.uncapped_zone = run.uncapped_zone
        row.carried_from = run.carried_from
        row.pace_zone = run.pace_zone.value
    session.add_all(row for row, _ in runs)
    lifts = [(session_row("lift", lift), lift) for lift in proposal.lifts]
    for row, lift in lifts:
        _fill_lift_row(row, lift)
        row.hevy_workout_id = lift.hevy_workout_id
        row.hevy_manual_link = lift.hevy_manual_link
    session.add_all(row for row, _ in lifts)
    session.flush()
    session.add_all(e for row, lift in lifts for e in _exercise_rows(row.id, lift))
    session.add_all(step for row, run in runs for step in _step_rows(row.id, run))
    for m in proposal.mobility:
        week = weeks[week_of(starts_on, m.on)]
        row = PlanSessionRow(
            plan_id=plan_id, week_id=week.id, on_date=m.on, kind="mobility", minutes=m.minutes
        )
        row.description = m.description
        _fill_mark(row, m.state, m.mark)
        session.add(row)


def _fill_lift_row(row: PlanSessionRow, lift: LiftingSession) -> None:
    row.description = lift.description
    row.ruled_out = _ruled_out_json(lift)
    row.state = lift.state.value
    row.profile = lift.profile.value
    row.marked_at = None if lift.mark is None else _to_db(lift.mark.at)
    row.marked_min = None if lift.mark is None else lift.mark.minutes


def _fill_mark(row: PlanSessionRow, state: SessionState, mark: HandMark | None) -> None:
    row.state = state.value
    row.marked_at = None if mark is None else _to_db(mark.at)
    row.marked_min = None if mark is None else mark.minutes


def _exercise_rows(session_id: int, lift: LiftingSession) -> list[PlanExerciseRow]:
    return [
        PlanExerciseRow(
            session_id=session_id,
            position=position,
            exercise=exercise.exercise.value,
            sets=exercise.sets,
            reps=exercise.reps,
            load_kg=exercise.load_kg,
            rest_s=exercise.rest_s,
        )
        for position, exercise in enumerate(lift.exercises)
    ]


def _step_rows(session_id: int, run: RunSession) -> list[PlanStepRow]:
    return [
        PlanStepRow(
            session_id=session_id,
            position=position,
            kind=step.kind.value,
            distance_m=step.distance_m,
            reps=step.reps,
            recovery_m=step.recovery_m,
        )
        for position, step in enumerate(run.steps)
    ]


def _steps(session: Session, where: ColumnElement[bool]) -> dict[int, tuple[RunStep, ...]]:
    """The steps of the run sessions that match `where`, in order, by session id."""
    steps: dict[int, list[RunStep]] = {}
    query = select(PlanStepRow).join(PlanSessionRow, PlanStepRow.session_id == PlanSessionRow.id)
    for step in session.scalars(
        query.where(where).order_by(PlanStepRow.session_id, PlanStepRow.position)
    ):
        steps.setdefault(step.session_id, []).append(
            RunStep(StepKind(step.kind), step.distance_m, step.reps, step.recovery_m)
        )
    return {session_id: tuple(found) for session_id, found in steps.items()}


def _write_steps(session: Session, row: PlanSessionRow, run: RunSession) -> None:
    """Store the run's steps in place of the row's. The new rows take the positions of the old
    ones, so the old ones go first."""
    session.execute(delete(PlanStepRow).where(PlanStepRow.session_id == row.id))
    session.flush()
    session.add_all(_step_rows(row.id, run))


def _exercises(session: Session, where: ColumnElement[bool]) -> dict[int, list[LiftExercise]]:
    """The exercises of the lifting sessions that match `where`, in order, by session id."""
    exercises: dict[int, list[LiftExercise]] = {}
    query = select(PlanExerciseRow).join(
        PlanSessionRow, PlanExerciseRow.session_id == PlanSessionRow.id
    )
    for e in session.scalars(
        query.where(where).order_by(PlanExerciseRow.session_id, PlanExerciseRow.position)
    ):
        exercises.setdefault(e.session_id, []).append(
            LiftExercise(ExerciseKey(e.exercise), e.sets, e.reps, e.load_kg, e.rest_s)
        )
    return exercises


def _linked(session: Session, rows: Sequence[PlanSessionRow]) -> dict[int, Activity]:
    """The stored activities that the rows link to, by Garmin id."""
    ids = [row.garmin_id for row in rows if row.garmin_id is not None]
    if not ids:
        return {}
    found = session.scalars(select(ActivityRow).where(ActivityRow.garmin_id.in_(ids)))
    return {row.garmin_id: _activity(row) for row in found}


def _activity_of(row: PlanSessionRow, linked: dict[int, Activity]) -> Activity | None:
    """The linked activity of the row. A link whose activity row is gone gives None."""
    return None if row.garmin_id is None else linked.get(row.garmin_id)


def _lift(
    row: PlanSessionRow, exercises: Sequence[LiftExercise], linked: dict[int, Activity]
) -> LiftingSession:
    if row.profile is None:
        raise DatabaseUnavailableError
    mark = (
        None
        if row.marked_at is None or row.marked_min is None
        else HandMark(row.marked_min, _from_db(row.marked_at))
    )
    return LiftingSession(
        row.on_date,
        tuple(exercises),
        row.description,
        row.id,
        SessionState(row.state),
        EquipmentProfile(row.profile),
        mark,
        _activity_of(row, linked),
        row.manual_link,
        row.hevy_workout_id,
        row.hevy_manual_link,
        tuple(_exercise(_ExerciseJson.model_validate(e)) for e in row.ruled_out),
    )


def _run(
    row: PlanSessionRow, linked: dict[int, Activity], steps: tuple[RunStep, ...] = ()
) -> RunSession:
    if row.run_type is None or row.distance_m is None or row.pace_zone is None:
        raise DatabaseUnavailableError
    return RunSession(
        on=row.on_date,
        run_type=RunType(row.run_type),
        distance_m=row.distance_m,
        pace_zone=PaceZoneName(row.pace_zone),
        description=row.description,
        id=row.id,
        state=SessionState(row.state),
        activity=_activity_of(row, linked),
        manual_link=row.manual_link,
        uncapped_m=row.uncapped_m,
        uncapped_zone=None if row.uncapped_zone is None else PaceZoneName(row.uncapped_zone),
        steps=steps,
        carried_from=row.carried_from,
    )


def _mobility(row: PlanSessionRow) -> MobilitySession:
    if row.minutes is None:
        raise DatabaseUnavailableError
    mark = (
        None
        if row.marked_at is None or row.marked_min is None
        else HandMark(row.marked_min, _from_db(row.marked_at))
    )
    return MobilitySession(
        row.on_date, row.minutes, row.description, row.id, SessionState(row.state), mark
    )


def _plan(session: Session, row: PlanRow) -> Plan:
    weeks = session.scalars(
        select(PlanWeekRow).where(PlanWeekRow.plan_id == row.id).order_by(PlanWeekRow.number)
    )
    sessions = session.scalars(
        select(PlanSessionRow)
        .where(PlanSessionRow.plan_id == row.id)
        .order_by(PlanSessionRow.on_date, PlanSessionRow.id)
    ).all()
    exercises = _exercises(session, PlanSessionRow.plan_id == row.id)
    steps = _steps(session, PlanSessionRow.plan_id == row.id)
    linked = _linked(session, sessions)
    # A recovery block keeps the event of its event plan for its result, but has no event.
    has_event = row.event_id is not None and row.kind != PlanKind.RECOVERY.value
    event = session.get_one(EventRow, row.event_id) if has_event else None
    return Plan(
        id=row.id,
        kind=PlanKind(row.kind),
        state=PlanState(row.state),
        event=None if event is None else _event(session, event),
        starts_on=row.starts_on,
        baseline_weekly_m=row.baseline_weekly_m,
        weeks=tuple(
            SkeletonWeek(
                w.number, w.starts_on, Phase(w.phase), w.volume_m, w.long_run_m, w.id, w.lift_sets
            )
            for w in weeks
        ),
        sessions=tuple(_run(s, linked, steps.get(s.id, ())) for s in sessions if s.kind == "run"),
        created_at=_from_db(row.created_at),
        approved_at=None if row.approved_at is None else _from_db(row.approved_at),
        lifts=tuple(
            _lift(s, exercises.get(s.id, ()), linked) for s in sessions if s.kind == "lift"
        ),
        weekly_target_m=row.weekly_target_m,
        mobility=tuple(_mobility(s) for s in sessions if s.kind == "mobility"),
        detail_through=row.detail_through,
        rolled_from_id=row.rolled_from_id,
        plan_type=None if row.plan_type is None else PlanType(row.plan_type),
    )


def _event(session: Session, row: EventRow) -> Event:
    races = session.scalars(
        select(TuneUpRaceRow).where(TuneUpRaceRow.event_id == row.id).order_by(TuneUpRaceRow.run_on)
    )
    tune_ups = tuple(TuneUpRace(r.name, r.distance_m, r.run_on) for r in races)
    return Event(row.name, row.distance_m, row.run_on, row.goal_s, tune_ups)


class SqlPlanBuildStore:
    """Keep each plan build with its event or target, and the failures of its tries.

    `tries` counts the calls to Claude, the last one included, whatever its outcome.
    """

    def __init__(self, engine: Engine) -> None:
        self._engine = engine

    def start(  # noqa: PLR0913 - the build's values by keyword
        self,
        event: Event,
        at: datetime,
        base_plan_id: int | None = None,
        *,
        reason: BuildReason | None = None,
        replan_from: date | None = None,
        plan_type: PlanType | None = None,
    ) -> PlanBuild:
        """Store the event with its tune-up races, and a running build for it, unless a build is
        running. `base_plan_id` is the event plan that the build rebuilds, if one."""

        def new_row(session: Session) -> PlanBuildRow:
            event_row = EventRow(
                name=event.name,
                distance_m=event.distance_m,
                run_on=event.run_on,
                goal_s=event.goal_s,
                created_at=_to_db(at),
            )
            session.add(event_row)
            session.flush()
            session.add_all(
                TuneUpRaceRow(
                    event_id=event_row.id,
                    name=race.name,
                    distance_m=race.distance_m,
                    run_on=race.run_on,
                )
                for race in event.tune_ups
            )
            return PlanBuildRow(
                kind=PlanKind.EVENT.value,
                event_id=event_row.id,
                base_plan_id=base_plan_id,
                plan_type=None if plan_type is None else plan_type.value,
            )

        return self._start(new_row, at, reason, replan_from)

    def start_maintenance(
        self,
        weekly_target_m: float,
        base_plan_id: int | None,
        at: datetime,
        *,
        reason: BuildReason | None = None,
        replan_from: date | None = None,
    ) -> PlanBuild:
        """Store a running maintenance build for the target, unless a build is running.

        `base_plan_id` is the maintenance plan that the build rebuilds, if one.
        """
        return self._start(
            lambda _: PlanBuildRow(
                kind=PlanKind.MAINTENANCE.value,
                weekly_target_m=weekly_target_m,
                base_plan_id=base_plan_id,
            ),
            at,
            reason,
            replan_from,
        )

    def _start(
        self,
        new_row: Callable[[Session], PlanBuildRow],
        at: datetime,
        reason: BuildReason | None,
        replan_from: date | None,
    ) -> PlanBuild:
        """Store a running build, of any kind, unless a build is running.

        The insert comes first, so the transaction holds the write lock when it looks for another
        running build.
        """
        try:
            with Session(self._engine) as session, session.begin():
                row = new_row(session)
                row.state = BuildState.RUNNING.value
                row.tries = 0
                row.failures = []
                row.started_at = _to_db(at)
                row.reason = None if reason is None else reason.value
                row.replan_from = replan_from
                session.add(row)
                session.flush()
                running = select(func.count()).where(
                    PlanBuildRow.state == BuildState.RUNNING.value, PlanBuildRow.id != row.id
                )
                if session.scalar(running):
                    raise BuildInProgressError
                build = _build(session, row)
        except SQLAlchemyError as error:
            raise DatabaseUnavailableError from error
        return build

    def add_try(self, build_id: int, failures: Sequence[GuardrailFailure]) -> None:
        """Count one more call to Claude, and keep the failures of its proposal."""
        try:
            with Session(self._engine) as session, session.begin():
                row = session.get_one(PlanBuildRow, build_id)
                row.tries += 1
                row.failures = [
                    *row.failures,
                    *([row.tries, f.guardrail.value, f.week, f.detail] for f in failures),
                ]
        except SQLAlchemyError as error:
            raise DatabaseUnavailableError from error

    def finish(
        self,
        build_id: int,
        state: BuildState,
        at: datetime,
        plan_id: int | None = None,
        error: str | None = None,
    ) -> None:
        try:
            with Session(self._engine) as session, session.begin():
                row = session.get_one(PlanBuildRow, build_id)
                row.state = state.value
                row.finished_at = _to_db(at)
                row.plan_id = plan_id
                row.error = error
        except SQLAlchemyError as error_:
            raise DatabaseUnavailableError from error_

    def get(self, build_id: int) -> PlanBuild | None:
        try:
            with Session(self._engine) as session:
                row = session.get(PlanBuildRow, build_id)
                return None if row is None else _build(session, row)
        except SQLAlchemyError as error:
            raise DatabaseUnavailableError from error

    def of_plan(self, plan_id: int) -> PlanBuild | None:
        try:
            with Session(self._engine) as session:
                query = select(PlanBuildRow).where(PlanBuildRow.plan_id == plan_id)
                row = session.scalars(query).first()
                return None if row is None else _build(session, row)
        except SQLAlchemyError as error:
            raise DatabaseUnavailableError from error

    def latest(self) -> PlanBuild | None:
        try:
            with Session(self._engine) as session:
                query = select(PlanBuildRow).order_by(PlanBuildRow.id.desc())
                row = session.scalars(query).first()
                return None if row is None else _build(session, row)
        except SQLAlchemyError as error:
            raise DatabaseUnavailableError from error

    def latest_on(self, base_plan_id: int) -> PlanBuild | None:
        """The latest build that rebuilds or follows the plan with the id."""
        try:
            with Session(self._engine) as session:
                query = select(PlanBuildRow).where(PlanBuildRow.base_plan_id == base_plan_id)
                row = session.scalars(query.order_by(PlanBuildRow.id.desc())).first()
                return None if row is None else _build(session, row)
        except SQLAlchemyError as error:
            raise DatabaseUnavailableError from error

    def abandon_running(self, at: datetime, error: str) -> None:
        """Fail each running build, with the error."""
        try:
            with Session(self._engine) as session, session.begin():
                query = select(PlanBuildRow).where(PlanBuildRow.state == BuildState.RUNNING.value)
                for row in session.scalars(query):
                    row.state = BuildState.FAILED.value
                    row.finished_at = _to_db(at)
                    row.error = error
        except SQLAlchemyError as error_:
            raise DatabaseUnavailableError from error_

    def calls_since(self, at: datetime) -> int:
        """The calls to Claude of the builds and the lift rebuilds at or after `at`."""
        try:
            with Session(self._engine) as session:
                builds = select(func.sum(PlanBuildRow.tries)).where(
                    PlanBuildRow.started_at >= _to_db(at)
                )
                rebuilds = select(func.sum(LiftRebuildRow.tries)).where(
                    LiftRebuildRow.at >= _to_db(at)
                )
                adjustments = select(func.sum(AdjustmentRow.tries)).where(
                    AdjustmentRow.at >= _to_db(at)
                )
                return (
                    (session.scalar(builds) or 0)
                    + (session.scalar(rebuilds) or 0)
                    + (session.scalar(adjustments) or 0)
                )
        except SQLAlchemyError as error:
            raise DatabaseUnavailableError from error


LOG_ROWS = 100
"""The newest adjustments that the log shows."""


def _past(changes: Sequence[AdjustedSession], today: date) -> bool:
    """Whether a session of an undo is on a day before today, or would go back to one where it
    was not missed."""
    return any(
        c.before is None
        or c.after is None
        or c.before.on < today
        or (c.after.on < today and c.after.state is not SessionState.MISSED)
        for c in changes
    )


class SqlDisruptionStore:
    """Keep the disruptions. A write takes the write lock first and checks the overlap again, so
    that two saves at once cannot store two disruptions on one day."""

    def __init__(self, engine: Engine) -> None:
        self._engine = engine

    def disruptions(self) -> tuple[Disruption, ...]:
        """Every disruption, by start date."""
        query = select(DisruptionRow).order_by(DisruptionRow.starts_on, DisruptionRow.id)
        try:
            with Session(self._engine) as session:
                return tuple(_disruption(row) for row in session.scalars(query))
        except SQLAlchemyError as error:
            raise DatabaseUnavailableError from error

    def get(self, disruption_id: int) -> Disruption | None:
        try:
            with Session(self._engine) as session:
                row = session.get(DisruptionRow, disruption_id)
                return None if row is None else _disruption(row)
        except SQLAlchemyError as error:
            raise DatabaseUnavailableError from error

    def save_row(self, disruption: Disruption, at: datetime) -> Disruption:
        """Add the disruption, or change the one with its id, and give it as stored. A change of
        the dates or the mode takes the next revision. Raise `DisruptionOverlapError`, and write
        nothing, when it overlaps another one, or `DisruptionNotFoundError`."""
        try:
            with Session(self._engine) as session, session.begin():
                return _disruption(_save_disruption(session, disruption, at))
        except SQLAlchemyError as error:
            raise DatabaseUnavailableError from error

    def rule_rows(self, disruption_id: int) -> tuple[Adjustment, ...]:
        """The applied log rows of the disruption's rule changes, oldest first."""
        try:
            with Session(self._engine) as session:
                rows = session.scalars(_rule_rows(disruption_id).order_by(AdjustmentRow.id))
                return tuple(_adjustment(row) for row in rows)
        except (SQLAlchemyError, ValidationError) as error:
            raise DatabaseUnavailableError from error

    def proposal_of(self, disruption_id: int) -> Adjustment | None:
        """The newest proposal row of the disruption: a row with its key, or a reject's
        follow-up. None with none."""
        query = (
            select(AdjustmentRow)
            .where(
                AdjustmentRow.disruption_id == disruption_id,
                or_(AdjustmentRow.trigger_key.is_not(None), AdjustmentRow.follows_id.is_not(None)),
            )
            .order_by(AdjustmentRow.id.desc())
        )
        try:
            with Session(self._engine) as session:
                row = session.scalars(query).first()
                return None if row is None else _adjustment(row)
        except (SQLAlchemyError, ValidationError) as error:
            raise DatabaseUnavailableError from error

    def carry_of(self, disruption_id: int) -> Adjustment | None:
        """The applied log row of the disruption's carried run. None with none, or once it is
        undone."""
        try:
            with Session(self._engine) as session:
                row = session.scalars(_carry_rows(disruption_id)).first()
                return None if row is None else _adjustment(row)
        except (SQLAlchemyError, ValidationError) as error:
            raise DatabaseUnavailableError from error

    def later(self, adjustment_id: int) -> tuple[Adjustment, ...]:
        """The log rows after the row, newest first."""
        query = select(AdjustmentRow).where(AdjustmentRow.id > adjustment_id)
        try:
            with Session(self._engine) as session:
                rows = session.scalars(query.order_by(AdjustmentRow.id.desc()))
                return tuple(_adjustment(row) for row in rows)
        except (SQLAlchemyError, ValidationError) as error:
            raise DatabaseUnavailableError from error

    def waiting(self, plan_id: int) -> tuple[Adjustment, ...]:
        """The proposals of the plan that wait for approval, oldest first."""
        try:
            with Session(self._engine) as session:
                return _waiting_of(session, plan_id)
        except (SQLAlchemyError, ValidationError) as error:
            raise DatabaseUnavailableError from error

    def carry(  # noqa: PLR0913 - the disruption, the change, and the values of its log row
        self,
        disruption: Disruption,
        plan_id: int,
        change: AdjustedSession,
        *,
        rules: frozenset[MajorRule],
        reason: str,
        at: datetime,
    ) -> int:
        """Write a carried run in the place of its easy run and log it, in one transaction, after
        the write lock: applied and major, with the trigger "hand_move", the disruption and no
        call to Claude. Give the row's id.

        Raise `PlanChangedError`, and write nothing, when the plan is not active; the disruption
        is not as given, or has a carried run; the easy run is not exactly as before, planned,
        with no link; or a waiting proposal of the plan holds it."""
        before = change.before
        try:
            with Session(self._engine) as session, session.begin():
                session.execute(
                    update(PlanRow).where(PlanRow.id == plan_id).values(state=PlanRow.state)
                )
                plan = session.get(PlanRow, plan_id)
                stored = session.get(DisruptionRow, disruption.id)
                if (
                    plan is None
                    or plan.state != PlanState.ACTIVE.value
                    or stored is None
                    or _disruption(stored) != disruption
                    or before is None
                    or before.state is not SessionState.PLANNED
                    or before.id in held_ids(_waiting_of(session, plan_id), plan_id)
                    or session.scalars(_carry_rows(stored.id)).first() is not None
                ):
                    raise PlanChangedError
                _set_session(session, plan, change)
                row = AdjustmentRow(
                    at=_to_db(at),
                    plan_id=plan_id,
                    trigger=TriggerKind.HAND_MOVE.value,
                    trigger_on=before.on,
                    kind=AdjustmentKind.MAJOR.value,
                    status=AdjustmentStatus.APPLIED.value,
                    reason=reason,
                    tries=0,
                    failures=[],
                    changes=[_change_json(change)],
                    rules=[rule.value for rule in MajorRule if rule in rules],
                    disruption_id=stored.id,
                )
                session.add(row)
                session.flush()
                return row.id
        except (SQLAlchemyError, ValidationError) as error:
            raise DatabaseUnavailableError from error

    def save(  # noqa: PLR0913 - the disruption, its plan and writes, the log row and the time
        self,
        disruption: Disruption,
        plan_id: int,
        writes: Sequence[AdjustedSession],
        reason: str,
        *,
        logged: Sequence[AdjustedSession] | None = None,
        propose: bool,
        at: datetime,
    ) -> SavedDisruption:
        """Save the disruption and its rule changes in one transaction, after the write lock:
        the row as `save_row`; each session of `writes` in place to its after, with its state
        and a run's content; each waiting proposal of the plan with a day in the old or the new
        range ended as failed; on an edit of the dates or the mode, its old rule rows and the row
        of its carried run undone and its waiting proposal ended; the applied rule row with
        `logged` (by default `writes`), when there are any; and with `propose`, its running
        proposal row, unless a row has its key (`proposal_key`). An edit writes from the sessions
        as they are to the new rules, and logs them from before any rule.

        Raise `PlanChangedError`, and write nothing, when the plan is not active, or a session is
        not exactly its before any more, or is linked or marked."""
        try:
            with Session(self._engine) as session, session.begin():
                session.execute(
                    update(PlanRow).where(PlanRow.id == plan_id).values(state=PlanRow.state)
                )
                plan = session.get(PlanRow, plan_id)
                if plan is None or plan.state != PlanState.ACTIVE.value:
                    raise PlanChangedError
                old = None if disruption.id is None else session.get(DisruptionRow, disruption.id)
                ranges = [] if old is None else [_disruption(old)]
                saved = _disruption(_save_disruption(session, disruption, at))
                _restore_clash(session, plan_id, writes)
                for change in writes:
                    _set_session(session, plan, change)
                _end_waiting(session, plan_id, [*ranges, saved])
                if ranges and ranges[0].revision != saved.revision:
                    _end_disruption(session, ranges[0], PROPOSAL_ENDED)
                logged = writes if logged is None else logged
                rule_id = _rule_row(session, plan_id, saved, logged, reason=reason, at=at)
                key = proposal_key(saved)
                proposal_id = _proposal(session, plan_id, saved, key, at) if propose else None
                return SavedDisruption(saved, rule_id, proposal_id)
        except (SQLAlchemyError, ValidationError) as error:
            raise DatabaseUnavailableError from error

    def delete(
        self, disruption_id: int, plan_id: int | None, writes: Sequence[AdjustedSession]
    ) -> None:
        """Delete the disruption in one transaction, after the write lock: each session of
        `writes` in place to its after, as `save` writes them; its rule rows and the row of its
        carried run undone; its waiting proposal ended; and its row. Its log rows stay. Raise
        `DisruptionNotFoundError`, or `PlanChangedError` as `save`, and then write nothing."""
        try:
            with Session(self._engine) as session, session.begin():
                session.execute(update(DisruptionRow).values(id=DisruptionRow.id))
                row = session.get(DisruptionRow, disruption_id)
                if row is None:
                    raise DisruptionNotFoundError
                if plan_id is not None:
                    plan = session.get(PlanRow, plan_id)
                    if plan is None or plan.state != PlanState.ACTIVE.value:
                        raise PlanChangedError
                    _restore_clash(session, plan_id, writes)
                    for change in writes:
                        _set_session(session, plan, change)
                _end_disruption(session, _disruption(row), REMOVED)
                session.delete(row)
        except (SQLAlchemyError, ValidationError) as error:
            raise DatabaseUnavailableError from error


def _waiting_of(session: Session, plan_id: int) -> tuple[Adjustment, ...]:
    query = select(AdjustmentRow).where(
        AdjustmentRow.plan_id == plan_id,
        AdjustmentRow.status == AdjustmentStatus.WAITING.value,
    )
    return tuple(_adjustment(row) for row in session.scalars(query.order_by(AdjustmentRow.id)))


def _rule_rows(disruption_id: int) -> Select[AdjustmentRow]:
    """The applied rule rows of the disruption: no key, no reject and no undo before them, and not
    its carried run."""
    return select(AdjustmentRow).where(
        AdjustmentRow.disruption_id == disruption_id,
        AdjustmentRow.status == AdjustmentStatus.APPLIED.value,
        AdjustmentRow.trigger_key.is_(None),
        AdjustmentRow.follows_id.is_(None),
        AdjustmentRow.undoes_id.is_(None),
        AdjustmentRow.trigger != TriggerKind.HAND_MOVE.value,
    )


def _carry_rows(disruption_id: int) -> Select[AdjustmentRow]:
    """The applied row of the disruption's carried run, one at most (`carry_row`)."""
    return select(AdjustmentRow).where(
        AdjustmentRow.disruption_id == disruption_id,
        AdjustmentRow.status == AdjustmentStatus.APPLIED.value,
        AdjustmentRow.trigger == TriggerKind.HAND_MOVE.value,
    )


def _end_disruption(session: Session, d: Disruption, reason: str) -> None:
    """Undo the rule rows of the disruption and the row of its carried run, and fail its waiting
    proposals with `reason`."""
    for query in (_rule_rows(d.id or 0), _carry_rows(d.id or 0)):
        for row in session.scalars(query):
            row.status = AdjustmentStatus.UNDONE.value
    waiting = select(AdjustmentRow).where(
        AdjustmentRow.disruption_id == d.id,
        AdjustmentRow.status == AdjustmentStatus.WAITING.value,
    )
    for row in session.scalars(waiting):
        row.status = AdjustmentStatus.FAILED.value
        row.reason = reason


def _restore_clash(session: Session, plan_id: int, writes: Sequence[AdjustedSession]) -> None:
    """Raise `PlanChangedError` when a run that comes back from skipped lands on a day with
    another run of the plan."""
    back = planned_again(writes)
    if back and _run_clash(session, plan_id, back):
        raise PlanChangedError


def _set_session(session: Session, plan: PlanRow, change: AdjustedSession) -> None:
    """Write a rule change in place: the state, and a run's content. Unlike `_write_change`, it
    keeps the date and writes any state. Raise `PlanChangedError` when the session is not of
    the plan, is linked or marked, or is not exactly its before."""
    before, after = change.before, change.after
    row = None if before is None or before.id is None else session.get(PlanSessionRow, before.id)
    if (
        row is None
        or after is None
        or row.plan_id != plan.id
        or row.garmin_id is not None
        or row.marked_at is not None
        or after.on != row.on_date
        or _stored(session, row) != before
    ):
        raise PlanChangedError
    row.state = after.state.value
    if isinstance(after, RunSession):
        row.run_type = after.run_type.value
        row.distance_m = after.distance_m
        row.uncapped_m = after.uncapped_m
        row.uncapped_zone = after.uncapped_zone
        row.carried_from = after.carried_from
        row.pace_zone = after.pace_zone.value
        row.description = after.description
        _write_steps(session, row, after)
    elif isinstance(before, LiftingSession) and after.exercises != before.exercises:
        # A niggle removes exercises and says so in the description. The new rows take the
        # positions of the old ones, as in `save_lift`, so the old ones go first.
        row.description = after.description
        row.ruled_out = _ruled_out_json(after)
        session.execute(delete(PlanExerciseRow).where(PlanExerciseRow.session_id == row.id))
        session.flush()
        session.add_all(_exercise_rows(row.id, after))


def _end_waiting(
    session: Session, plan_id: int, ranges: Sequence[Disruption], reason: str = WAITING_ENDED
) -> None:
    query = select(AdjustmentRow).where(
        AdjustmentRow.plan_id == plan_id,
        AdjustmentRow.status == AdjustmentStatus.WAITING.value,
    )
    for row in session.scalars(query):
        days = {s.on for c in _adjustment(row).changes for s in (c.before, c.after) if s}
        if any(inside(d, on) for d in ranges for on in days):
            row.status = AdjustmentStatus.FAILED.value
            row.reason = reason


def _disruption_row(plan_id: int, d: Disruption, at: datetime) -> AdjustmentRow:
    return AdjustmentRow(
        at=_to_db(at),
        plan_id=plan_id,
        trigger=TriggerKind.DISRUPTION.value,
        trigger_on=d.starts_on,
        reason="",
        tries=0,
        failures=[],
        changes=[],
        disruption_id=d.id,
    )


def _rule_row(  # noqa: PLR0913 - the row's plan, disruption, changes, reason and time
    session: Session,
    plan_id: int,
    d: Disruption | Niggle,
    writes: Sequence[AdjustedSession],
    *,
    reason: str,
    at: datetime,
) -> int | None:
    """The applied log row of the rule changes. None, and no row, with no change."""
    if not writes:
        return None
    if isinstance(d, Niggle):
        # A niggle's row has no disruption: its day is the first day that it changes.
        first = min(s.on for c in writes for s in (c.before, c.after) if s)
        row = _disruption_row(plan_id, Disruption(first, first), at)
        row.trigger = TriggerKind.NIGGLE.value
        row.niggle_id = d.id
    else:
        row = _disruption_row(plan_id, d, at)
    row.kind = AdjustmentKind.MAJOR.value
    row.status = AdjustmentStatus.APPLIED.value
    row.reason = reason
    row.changes = [_change_json(change) for change in writes]
    row.rules = []
    session.add(row)
    session.flush()
    return row.id


def _proposal(session: Session, plan_id: int, d: Disruption, key: str, at: datetime) -> int | None:
    """The running proposal row of the disruption. None when a row has the key: a double
    submit starts one."""
    if session.scalars(select(AdjustmentRow.id).where(AdjustmentRow.trigger_key == key)).first():
        return None
    row = _disruption_row(plan_id, d, at)
    row.trigger_key = key
    row.status = AdjustmentStatus.RUNNING.value
    session.add(row)
    session.flush()
    return row.id


def _save_disruption(session: Session, disruption: Disruption, at: datetime) -> DisruptionRow:
    # A write first takes the write lock, as in `_write_links`, so that no other save can commit
    # between the overlap check and the write.
    session.execute(update(DisruptionRow).values(id=DisruptionRow.id))
    others = [
        _disruption(r)
        for r in session.scalars(select(DisruptionRow).where(DisruptionRow.id != disruption.id))
    ]
    problem = overlap(disruption, others)
    if problem is not None:
        raise DisruptionOverlapError(problem)
    row = None if disruption.id is None else session.get(DisruptionRow, disruption.id)
    if disruption.id is not None and row is None:
        raise DisruptionNotFoundError
    if row is None:
        row = DisruptionRow(revision=1, created_at=_to_db(at))
        session.add(row)
    elif (row.starts_on, row.ends_on, row.mode) != (
        disruption.starts_on,
        disruption.ends_on,
        disruption.mode.value,
    ):
        row.revision += 1
    row.starts_on = disruption.starts_on
    row.ends_on = disruption.ends_on
    row.mode = disruption.mode.value
    row.reason = disruption.reason
    row.updated_at = _to_db(at)
    session.flush()
    return row


def _disruption(row: DisruptionRow) -> Disruption:
    return Disruption(
        row.starts_on, row.ends_on, DisruptionMode(row.mode), row.id, row.reason, row.revision
    )


class SqlSickStore(SqlDisruptionStore):
    """Keep the sick entries: disruptions in sick mode, open with no end date until the runner is
    well again. Each write is one transaction after the write lock, and checks again that the
    entry is open, so that one entry is open at most and an ended one is never skipped again."""

    def open_sick(self) -> Disruption | None:
        """The open sick entry. None with none."""
        query = select(DisruptionRow).where(
            DisruptionRow.mode == DisruptionMode.SICK.value, DisruptionRow.ends_on.is_(None)
        )
        try:
            with Session(self._engine) as session:
                row = session.scalars(query).first()
                return None if row is None else _disruption(row)
        except SQLAlchemyError as error:
            raise DatabaseUnavailableError from error

    def start_sick(  # noqa: PLR0913 - the entry, its plan and writes, the log row and the time
        self,
        entry: Disruption,
        plan_id: int | None,
        writes: Sequence[AdjustedSession],
        reason: str,
        *,
        today: date,
        at: datetime,
    ) -> SavedDisruption:
        """Store the new open sick entry, and with a plan its skips of the days so far, each
        waiting proposal with a day in them ended, and their applied rule row. Raise
        `DisruptionOverlapError` when another sick entry is open or overlaps it, and
        `PlanChangedError` as `save`. Then nothing is written."""
        try:
            with Session(self._engine) as session, session.begin():
                saved = _disruption(_save_disruption(session, entry, at))
                rule_id = None
                if plan_id is not None:
                    ended = [replace(saved, ends_on=today)]
                    rule_id = _write_rules(
                        session, plan_id, saved, writes, ends=ended, reason=reason, at=at
                    )
                return SavedDisruption(saved, rule_id, None)
        except (SQLAlchemyError, ValidationError) as error:
            raise DatabaseUnavailableError from error

    def hand_moves(self, plan_id: int) -> tuple[Adjustment, ...]:
        """The applied log rows of the plan's moves by hand, oldest first."""
        query = select(AdjustmentRow).where(
            AdjustmentRow.plan_id == plan_id,
            AdjustmentRow.trigger == TriggerKind.HAND_MOVE.value,
            AdjustmentRow.status == AdjustmentStatus.APPLIED.value,
        )
        try:
            with Session(self._engine) as session:
                rows = session.scalars(query.order_by(AdjustmentRow.id))
                return tuple(_adjustment(row) for row in rows)
        except (SQLAlchemyError, ValidationError) as error:
            raise DatabaseUnavailableError from error

    def skip_sick(  # noqa: PLR0913 - the entry, its plan and writes, the log row and the time
        self,
        disruption_id: int,
        plan_id: int,
        writes: Sequence[AdjustedSession],
        reason: str,
        *,
        today: date,
        at: datetime,
    ) -> int | None:
        """Write the skips of a day of the open sick entry as `start_sick` does, and give the id
        of their rule row. Raise `PlanChangedError`, and write nothing, when the entry is not
        open any more, or as `save`."""
        try:
            with Session(self._engine) as session, session.begin():
                entry = _open_sick(session, disruption_id)
                ended = [replace(entry, ends_on=today)]
                return _write_rules(
                    session, plan_id, entry, writes, ends=ended, reason=reason, at=at
                )
        except (SQLAlchemyError, ValidationError) as error:
            raise DatabaseUnavailableError from error

    def end_sick(  # noqa: PLR0913 - the entry, its plan and writes, the log row and the time
        self,
        disruption_id: int,
        plan_id: int | None,
        writes: Sequence[AdjustedSession],
        reason: str,
        *,
        today: date,
        at: datetime,
    ) -> SavedDisruption:
        """End the open sick entry today, and with a plan write the ramp, end each waiting
        proposal with a day in the entry or its ramp, and add their rule row. Raise
        `PlanChangedError`, and write nothing, when the entry is not open any more, or as
        `save`."""
        try:
            with Session(self._engine) as session, session.begin():
                entry = _open_sick(session, disruption_id)
                ended = _disruption(_save_disruption(session, replace(entry, ends_on=today), at))
                rule_id = None
                if plan_id is not None:
                    eased = [replace(ended, ends_on=eased_until(ended))]
                    rule_id = _write_rules(
                        session, plan_id, ended, writes, ends=eased, reason=reason, at=at
                    )
                return SavedDisruption(ended, rule_id, None)
        except (SQLAlchemyError, ValidationError) as error:
            raise DatabaseUnavailableError from error


def _open_sick(session: Session, disruption_id: int) -> Disruption:
    """The open sick entry with the id, after the write lock. Raise `PlanChangedError` when it
    is gone or has ended."""
    session.execute(update(DisruptionRow).values(id=DisruptionRow.id))
    row = session.get(DisruptionRow, disruption_id)
    if row is None or row.mode != DisruptionMode.SICK.value or row.ends_on is not None:
        raise PlanChangedError
    return _disruption(row)


def _write_rules(  # noqa: PLR0913 - the plan, the entry, its writes, the ranges, reason and time
    session: Session,
    plan_id: int,
    d: Disruption | Niggle,
    writes: Sequence[AdjustedSession],
    *,
    ends: Sequence[Disruption],
    reason: str,
    at: datetime,
    ended: str = WAITING_ENDED,
) -> int | None:
    """Write the rule changes of the disruption to the active plan, end each waiting proposal
    with a day in `ends`, and add their applied rule row. Raise `PlanChangedError` as `save`."""
    session.execute(update(PlanRow).where(PlanRow.id == plan_id).values(state=PlanRow.state))
    plan = session.get(PlanRow, plan_id)
    if plan is None or plan.state != PlanState.ACTIVE.value:
        raise PlanChangedError
    for change in writes:
        _set_session(session, plan, change)
    _end_waiting(session, plan_id, ends, ended)
    return _rule_row(session, plan_id, d, writes, reason=reason, at=at)


NIGGLE_ENDED = "A niggle changed these sessions. Nothing changed."
"""The reason of a waiting proposal that the rule changes of a niggle ended."""


class SqlNiggleStore:
    """Keep the niggles. A write takes the write lock first and checks again that one niggle is
    open for each body part and side, and that a niggle that changes is still open."""

    def __init__(self, engine: Engine) -> None:
        self._engine = engine

    def niggles(self) -> tuple[Niggle, ...]:
        """Every niggle, newest first."""
        query = select(NiggleRow).order_by(NiggleRow.starts_on.desc(), NiggleRow.id.desc())
        try:
            with Session(self._engine) as session:
                return tuple(_niggle(row) for row in session.scalars(query))
        except SQLAlchemyError as error:
            raise DatabaseUnavailableError from error

    def open(self) -> tuple[Niggle, ...]:
        """The open niggles, newest first."""
        return tuple(n for n in self.niggles() if n.resolved_on is None)

    def get(self, niggle_id: int) -> Niggle | None:
        try:
            with Session(self._engine) as session:
                row = session.get(NiggleRow, niggle_id)
                return None if row is None else _niggle(row)
        except SQLAlchemyError as error:
            raise DatabaseUnavailableError from error

    def save(
        self,
        niggle: Niggle,
        plan_id: int | None = None,
        writes: Sequence[AdjustedSession] = (),
        reason: str = "",
        *,
        at: datetime,
    ) -> SavedNiggle:
        """Add the niggle, or change the severity of the one with its id, and with a plan write
        its rule changes, in one transaction:
        each session of `writes` in place to its after, the exercises of a lifting session
        included; each waiting proposal of the plan with a day of a change ended as failed; and
        their applied rule row, when there are any.

        Raise `InvalidNiggleError` when another niggle of its body part and side is open, or the
        one with its id is resolved; `NiggleNotFoundError` with none; and `PlanChangedError` when
        the plan is not active, or a session is not exactly its before any more, or is linked or
        marked. Then nothing is written."""
        try:
            with Session(self._engine) as session, session.begin():
                saved = _niggle(_save_niggle(session, niggle, at))
                if plan_id is None:
                    return SavedNiggle(saved, None)
                days = sorted({s.on for c in writes for s in (c.before, c.after) if s})
                ends = [Disruption(on, on) for on in days]
                rule_id = _write_rules(
                    session,
                    plan_id,
                    saved,
                    writes,
                    ends=ends,
                    reason=reason,
                    at=at,
                    ended=NIGGLE_ENDED,
                )
                return SavedNiggle(saved, rule_id)
        except (SQLAlchemyError, ValidationError) as error:
            raise DatabaseUnavailableError from error

    def resolve(self, niggle_id: int, on: date, at: datetime) -> Niggle:
        """Mark the open niggle resolved on `on`. No session changes. Raise
        `NiggleNotFoundError`, or `InvalidNiggleError` when it is resolved, and write nothing."""
        try:
            with Session(self._engine) as session, session.begin():
                row = _open_niggle(session, niggle_id)
                row.resolved_on = on
                row.updated_at = _to_db(at)
                return _niggle(row)
        except SQLAlchemyError as error:
            raise DatabaseUnavailableError from error


def _open_niggle(session: Session, niggle_id: int) -> NiggleRow:
    """The open niggle with the id, after the write lock. Raise `NiggleNotFoundError`, or
    `InvalidNiggleError` when it is resolved."""
    session.execute(update(NiggleRow).values(id=NiggleRow.id))
    row = session.get(NiggleRow, niggle_id)
    if row is None:
        raise NiggleNotFoundError
    if row.resolved_on is not None:
        raise InvalidNiggleError(RESOLVED)
    return row


def _save_niggle(session: Session, niggle: Niggle, at: datetime) -> NiggleRow:
    if niggle.id is not None:
        row = _open_niggle(session, niggle.id)
        row.severity = niggle.severity
        row.updated_at = _to_db(at)
        return row
    session.execute(update(NiggleRow).values(id=NiggleRow.id))
    others = [_niggle(r) for r in session.scalars(select(NiggleRow))]
    if (problem := open_clash(niggle, others)) is not None:
        raise InvalidNiggleError(problem)
    row = NiggleRow(
        body_part=niggle.body_part.value,
        side=niggle.side.value,
        severity=niggle.severity,
        starts_on=niggle.starts_on,
        resolved_on=None,
        created_at=_to_db(at),
        updated_at=_to_db(at),
    )
    session.add(row)
    session.flush()
    return row


def _niggle(row: NiggleRow) -> Niggle:
    return Niggle(
        row.starts_on,
        BodyPart(row.body_part),
        Side(row.side),
        row.severity,
        row.id,
        row.resolved_on,
    )


class SqlAdjustmentStore:
    """Keep the log of adjustments. A cause starts one adjustment at most: its key is unique.

    `tries` counts the calls to Claude, the last one included, whatever its outcome.
    """

    def __init__(self, engine: Engine) -> None:
        self._engine = engine

    def start(self, trigger: Trigger, plan_id: int, at: datetime) -> int | None:
        """Store a running adjustment for the trigger, before any call to Claude, and give its
        id. None when an adjustment of the same cause exists, in any status."""
        row = AdjustmentRow(
            at=_to_db(at),
            plan_id=plan_id,
            trigger=trigger.kind.value,
            trigger_key=trigger.key,
            trigger_on=trigger.session.on,
            trigger_run_type=trigger.session.run_type.value,
            status=AdjustmentStatus.RUNNING.value,
            reason="",
            tries=0,
            failures=[],
            changes=[],
            trigger_facts=_FACTS.dump_python(trigger.facts, mode="json"),
        )
        try:
            with Session(self._engine) as session, session.begin():
                session.add(row)
                session.flush()
                return row.id
        except IntegrityError:
            return None
        except SQLAlchemyError as error:
            raise DatabaseUnavailableError from error

    def start_request(self, plan_id: int, on: date, text: str, at: datetime) -> int:
        """Store the runner's request as a running adjustment, before any call to Claude, and
        give its id: trigger `request` on `on`, no key, no facts, and the text as its `note`.
        Raise `RequestRunningError`, and write nothing, while a request runs: one runs at a
        time, across two tabs or a double click too."""
        running = select(AdjustmentRow.id).where(
            AdjustmentRow.trigger == TriggerKind.REQUEST.value,
            AdjustmentRow.status == AdjustmentStatus.RUNNING.value,
        )
        try:
            with Session(self._engine) as session, session.begin():
                # A write first takes the write lock, as in `apply`, so that two requests cannot
                # both see no running one.
                session.execute(
                    update(PlanRow).where(PlanRow.id == plan_id).values(state=PlanRow.state)
                )
                if session.scalars(running).first() is not None:
                    raise RequestRunningError
                row = AdjustmentRow(
                    at=_to_db(at),
                    plan_id=plan_id,
                    trigger=TriggerKind.REQUEST.value,
                    trigger_key=None,
                    trigger_on=on,
                    trigger_run_type=None,
                    status=AdjustmentStatus.RUNNING.value,
                    reason="",
                    tries=0,
                    failures=[],
                    changes=[],
                    trigger_facts=None,
                    note=text,
                )
                session.add(row)
                session.flush()
                return row.id
        except SQLAlchemyError as error:
            raise DatabaseUnavailableError from error

    def end_running(self, adjustment_id: int, status: AdjustmentStatus, reason: str) -> bool:
        """End a running adjustment with the status and reason, for example a cancelled request.
        False, and nothing written, when it does not run any more."""
        try:
            with Session(self._engine) as session, session.begin():
                _lock(session, adjustment_id)
                row = session.get(AdjustmentRow, adjustment_id)
                if row is None or row.status != AdjustmentStatus.RUNNING.value:
                    return False
                row.status = status.value
                row.reason = reason
                return True
        except SQLAlchemyError as error:
            raise DatabaseUnavailableError from error

    def taken(self, keys: Collection[str]) -> frozenset[str]:
        """The keys among `keys` whose cause has an adjustment."""
        query = select(AdjustmentRow.trigger_key).where(AdjustmentRow.trigger_key.in_(keys))
        try:
            with Session(self._engine) as session:
                return frozenset(key for key in session.scalars(query) if key is not None)
        except SQLAlchemyError as error:
            raise DatabaseUnavailableError from error

    def add_try(self, adjustment_id: int, failures: Sequence[GuardrailFailure]) -> None:
        """Count one more call to Claude, and keep the failures of its proposal."""
        try:
            with Session(self._engine) as session, session.begin():
                row = session.get_one(AdjustmentRow, adjustment_id)
                row.tries += 1
                row.failures = [
                    *row.failures,
                    *([row.tries, f.guardrail.value, f.week, f.detail] for f in failures),
                ]
        except SQLAlchemyError as error:
            raise DatabaseUnavailableError from error

    def finish(
        self,
        adjustment_id: int,
        status: AdjustmentStatus,
        reason: str,
        kind: AdjustmentKind | None = None,
    ) -> None:
        """End a running adjustment with no change to the plan: failed or skipped, with the
        reason. It writes nothing when the adjustment does not run any more: a cancel stays."""
        try:
            with Session(self._engine) as session, session.begin():
                _lock(session, adjustment_id)
                row = session.get_one(AdjustmentRow, adjustment_id)
                if row.status != AdjustmentStatus.RUNNING.value:
                    return
                row.status = status.value
                row.reason = reason
                row.kind = None if kind is None else kind.value
        except SQLAlchemyError as error:
            raise DatabaseUnavailableError from error

    def by_key(self, key: str) -> Adjustment | None:
        """The adjustment of a cause, in any status. None when code has not handled the cause."""
        query = select(AdjustmentRow).where(AdjustmentRow.trigger_key == key)
        try:
            with Session(self._engine) as session:
                row = session.scalars(query).one_or_none()
                return None if row is None else _adjustment(row)
        except (SQLAlchemyError, ValidationError) as error:
            raise DatabaseUnavailableError from error

    def list(self) -> tuple[Adjustment, ...]:
        """The newest adjustments first."""
        query = select(AdjustmentRow).order_by(AdjustmentRow.at.desc(), AdjustmentRow.id.desc())
        try:
            with Session(self._engine) as session:
                return tuple(_adjustment(row) for row in session.scalars(query.limit(LOG_ROWS)))
        except (SQLAlchemyError, ValidationError) as error:
            raise DatabaseUnavailableError from error

    def apply(
        self,
        adjustment_id: int,
        plan_id: int,
        changes: Sequence[AdjustedSession],
        kind: AdjustmentKind,
        reason: str,
    ) -> None:
        """Move each changed session to its new date, in place, and log the adjustment as
        applied, in one transaction. Only the date, the plan week and the state of a session
        change: a rescheduled missed session becomes planned. Its id, link, manual flag and hand
        mark stay.

        Raise `PlanChangedError`, and write nothing, when the plan is not the active plan, or a
        session is not planned or missed, is linked or marked, or does not have its state and
        date before any more. Raise `AdjustmentNotRunningError`, and write nothing, when the
        adjustment does not run any more, for example a cancelled request.
        """
        try:
            with Session(self._engine) as session, session.begin():
                # A write first takes the write lock, as in `_write_links`, so that no approve
                # or link can commit between the checks and the writes.
                session.execute(
                    update(PlanRow).where(PlanRow.id == plan_id).values(state=PlanRow.state)
                )
                _running_row(session, adjustment_id)
                plan = session.get(PlanRow, plan_id)
                if plan is None or plan.state != PlanState.ACTIVE.value:
                    raise PlanChangedError
                weeks = {
                    w.number: w.id
                    for w in session.scalars(
                        select(PlanWeekRow).where(PlanWeekRow.plan_id == plan_id)
                    )
                }
                for change in changes:
                    _move(session, plan, weeks, change)
                row = session.get_one(AdjustmentRow, adjustment_id)
                row.status = AdjustmentStatus.APPLIED.value
                row.kind = kind.value
                row.reason = reason
                row.changes = [_change_json(change) for change in changes]
        except SQLAlchemyError as error:
            raise DatabaseUnavailableError from error

    def wait(
        self,
        adjustment_id: int,
        changes: Sequence[AdjustedSession],
        weeks: Sequence[WeekChange],
        rules: Collection[MajorRule],
        reason: str,
    ) -> None:
        """Keep a major adjustment, with the full change of each session and week, before and
        after, to wait for the runner's approval. It writes no session and no week. Raise
        `AdjustmentNotRunningError`, and write nothing, when it does not run any more."""
        try:
            with Session(self._engine) as session, session.begin():
                _lock(session, adjustment_id)
                row = _running_row(session, adjustment_id)
                row.status = AdjustmentStatus.WAITING.value
                row.kind = AdjustmentKind.MAJOR.value
                row.reason = reason
                row.changes = [_change_json(change) for change in changes]
                row.weeks = _WEEKS.dump_python(list(weeks), mode="json")
                row.rules = [rule.value for rule in MajorRule if rule in rules]
        except SQLAlchemyError as error:
            raise DatabaseUnavailableError from error

    def move(self, plan_id: int, change: AdjustedSession, reason: str, at: datetime) -> int:
        """Move one session by hand, in place, and log the move as its own row, in one
        transaction: applied, minor, with the trigger "hand_move", no key, no call to Claude and
        the change with its ids. Give the row's id. Only the date and the plan week change.

        Raise `PlanChangedError`, and write nothing, when the plan is not the active plan; the
        session is not exactly as before, planned, with no link or mark; a waiting proposal of
        the plan holds it; or, for a run, another run of the plan is on the new day.
        """
        before, after = change.before, change.after
        try:
            with Session(self._engine) as session, session.begin():
                # The write lock first, as in `apply`: no link, decision or other move can commit
                # between the checks and the writes.
                session.execute(
                    update(PlanRow).where(PlanRow.id == plan_id).values(state=PlanRow.state)
                )
                plan = session.get(PlanRow, plan_id)
                if (
                    plan is None
                    or plan.state != PlanState.ACTIVE.value
                    or before is None
                    or after is None
                    or before.state is not SessionState.PLANNED
                ):
                    raise PlanChangedError
                held = held_ids(_waiting_of(session, plan_id), plan_id)
                if before.id in held or _run_clash(session, plan_id, [change]):
                    raise PlanChangedError
                weeks = {
                    w.number: w.id
                    for w in session.scalars(
                        select(PlanWeekRow).where(PlanWeekRow.plan_id == plan_id)
                    )
                }
                _write_change(session, plan, weeks, change)
                row = AdjustmentRow(
                    at=_to_db(at),
                    plan_id=plan_id,
                    trigger=TriggerKind.HAND_MOVE.value,
                    trigger_key=None,
                    trigger_on=before.on,
                    trigger_run_type=before.run_type.value
                    if isinstance(before, RunSession)
                    else None,
                    kind=AdjustmentKind.MINOR.value,
                    status=AdjustmentStatus.APPLIED.value,
                    reason=reason,
                    tries=0,
                    failures=[],
                    changes=[_change_json(change)],
                    trigger_facts=None,
                )
                session.add(row)
                session.flush()
                return row.id
        except (SQLAlchemyError, ValidationError) as error:
            raise DatabaseUnavailableError from error

    def waiting(self) -> tuple[Adjustment, ...]:
        """The adjustments that wait for approval, oldest first."""
        query = (
            select(AdjustmentRow)
            .where(AdjustmentRow.status == AdjustmentStatus.WAITING.value)
            .order_by(AdjustmentRow.at, AdjustmentRow.id)
        )
        try:
            with Session(self._engine) as session:
                return tuple(_adjustment(row) for row in session.scalars(query))
        except (SQLAlchemyError, ValidationError) as error:
            raise DatabaseUnavailableError from error

    def active_waiting(self) -> tuple[Adjustment, ...]:
        """The adjustments of the active plan that wait for approval, oldest first, in one
        query."""
        query = (
            select(AdjustmentRow)
            .join(PlanRow, PlanRow.id == AdjustmentRow.plan_id)
            .where(
                AdjustmentRow.status == AdjustmentStatus.WAITING.value,
                PlanRow.state == PlanState.ACTIVE.value,
            )
            .order_by(AdjustmentRow.at, AdjustmentRow.id)
        )
        try:
            with Session(self._engine) as session:
                return tuple(_adjustment(row) for row in session.scalars(query))
        except (SQLAlchemyError, ValidationError) as error:
            raise DatabaseUnavailableError from error

    def get(self, adjustment_id: int) -> Adjustment | None:
        """The adjustment with the id, in any status. None when there is none."""
        try:
            with Session(self._engine) as session:
                row = session.get(AdjustmentRow, adjustment_id)
                return None if row is None else _adjustment(row)
        except (SQLAlchemyError, ValidationError) as error:
            raise DatabaseUnavailableError from error

    def approve(self, adjustment_id: int) -> None:
        """Apply the stored changes of a waiting adjustment and log it as approved, in one
        transaction. Each session changes in place to its stored `after`: its date, plan week and
        state, and a run's type, distance, pace zone and description. Each skeleton week takes
        its stored volume and long run after. Ids, links, manual flags and hand marks stay.

        Raise `AdjustmentNotFoundError` or `AdjustmentNotWaitingError` for the row. Raise
        `PlanChangedError`, and write nothing, when the plan is not active, a session or a week
        is not exactly as stored before: its content, date and state, with no link or mark, or a
        run would land on a day with another run.
        """
        try:
            with Session(self._engine) as session, session.begin():
                row = _waiting_row(session, adjustment_id)
                plan = session.get(PlanRow, row.plan_id)
                if plan is None or plan.state != PlanState.ACTIVE.value:
                    raise PlanChangedError
                weeks = {
                    w.number: w
                    for w in session.scalars(
                        select(PlanWeekRow).where(PlanWeekRow.plan_id == plan.id)
                    )
                }
                week_ids = {number: week.id for number, week in weeks.items()}
                changes = [_change(item) for item in row.changes]
                if _run_clash(session, plan.id, changes):
                    raise PlanChangedError
                for change in changes:
                    _write_change(session, plan, week_ids, change)
                for change in _WEEKS.validate_python(row.weeks or []):
                    week = weeks.get(change.number)
                    if week is None or (week.volume_m, week.long_run_m) != (
                        change.volume_before_m,
                        change.long_run_before_m,
                    ):
                        raise PlanChangedError
                    week.volume_m = change.volume_after_m
                    week.long_run_m = change.long_run_after_m
                row.status = AdjustmentStatus.APPROVED.value
        except (SQLAlchemyError, ValidationError) as error:
            raise DatabaseUnavailableError from error

    def end_waiting(self, adjustment_id: int, status: AdjustmentStatus, reason: str) -> bool:
        """End a waiting adjustment with the status and reason. False, and nothing written, when
        it does not wait any more, so that two ends of one adjustment end it once."""
        try:
            with Session(self._engine) as session, session.begin():
                _lock(session, adjustment_id)
                row = session.get(AdjustmentRow, adjustment_id)
                if row is None or row.status != AdjustmentStatus.WAITING.value:
                    return False
                row.status = status.value
                row.reason = reason
                return True
        except SQLAlchemyError as error:
            raise DatabaseUnavailableError from error

    def reject(self, adjustment_id: int, note: str | None, at: datetime, busy: str) -> int | None:
        """Log a waiting adjustment as rejected, with the runner's note as its `reject_note`, in
        one transaction. Its own `note`, the request that it answers, stays. With a note, also
        start the one adjustment that answers it: running, with the trigger of the rejected one,
        no key, the note and `follows_id`. Give its id, or None with no note. One request runs
        at a time: while one runs, the follow-up of a request is skipped at once, with `busy`.

        Raise `AdjustmentNotFoundError` or `AdjustmentNotWaitingError`. The plan never changes.
        """
        try:
            with Session(self._engine) as session, session.begin():
                row = _waiting_row(session, adjustment_id)
                row.status = AdjustmentStatus.REJECTED.value
                row.reject_note = note
                if note is None:
                    return None
                running = select(AdjustmentRow.id).where(
                    AdjustmentRow.trigger == TriggerKind.REQUEST.value,
                    AdjustmentRow.status == AdjustmentStatus.RUNNING.value,
                )
                held = row.trigger == TriggerKind.REQUEST.value and bool(
                    session.scalars(running).first()
                )
                follow_up = AdjustmentRow(
                    at=_to_db(at),
                    plan_id=row.plan_id,
                    trigger=row.trigger,
                    trigger_key=None,
                    trigger_on=row.trigger_on,
                    trigger_run_type=row.trigger_run_type,
                    status=(AdjustmentStatus.SKIPPED if held else AdjustmentStatus.RUNNING).value,
                    reason=busy if held else "",
                    tries=0,
                    failures=[],
                    changes=[],
                    trigger_facts=row.trigger_facts,
                    note=note,
                    follows_id=row.id,
                    disruption_id=row.disruption_id,
                )
                session.add(follow_up)
                session.flush()
                return follow_up.id
        except SQLAlchemyError as error:
            raise DatabaseUnavailableError from error

    def undo(self, adjustment_id: int, undo: Undo, reason: str, at: datetime, today: date) -> int:
        """Put each session of the undo back to its `after`, with its date, state and content,
        and each week to its value after, log the adjustment as undone, and add the undo's own
        row, applied, with the trigger and kind of the adjustment, in one transaction. Give the
        id of the undo's row. Ids, links, manual flags and hand marks stay.

        Raise `AdjustmentNotFoundError`, or `AdjustmentNotUndoableError` when the adjustment
        cannot be undone (any more). Raise `PlanChangedError`, and write nothing, when its plan is
        not active, a later adjustment or a waiting proposal changed one of its sessions, a
        session is on a past day or would go back to one where it was not missed, a run would go
        back to a day with another run, or a session or week is not as the undo found it.
        """
        try:
            with Session(self._engine) as session, session.begin():
                _lock(session, adjustment_id)
                row = session.get(AdjustmentRow, adjustment_id)
                if row is None:
                    raise AdjustmentNotFoundError
                target = _adjustment(row)
                if not undoable(target):
                    raise AdjustmentNotUndoableError
                plan = session.get(PlanRow, row.plan_id)
                if plan is None or plan.state != PlanState.ACTIVE.value:
                    raise PlanChangedError
                query = select(AdjustmentRow).where(
                    AdjustmentRow.plan_id == plan.id, AdjustmentRow.id != row.id
                )
                others = [_adjustment(r) for r in session.scalars(query)]
                waiting = [r for r in others if r.status is AdjustmentStatus.WAITING]
                if (
                    undo_blocker(target, others, waiting) is not None
                    or _past(undo.changes, today)
                    or _run_clash(session, plan.id, undo.changes)
                ):
                    raise PlanChangedError
                weeks = {
                    w.number: w
                    for w in session.scalars(
                        select(PlanWeekRow).where(PlanWeekRow.plan_id == plan.id)
                    )
                }
                week_ids = {number: week.id for number, week in weeks.items()}
                for change in undo.changes:
                    _write_change(session, plan, week_ids, change)
                    if change.after is not None and change.after.id is not None:
                        back = session.get_one(PlanSessionRow, change.after.id)
                        back.state = change.after.state.value
                for change in undo.weeks:
                    week = weeks.get(change.number)
                    if week is None or (week.volume_m, week.long_run_m) != (
                        change.volume_before_m,
                        change.long_run_before_m,
                    ):
                        raise PlanChangedError
                    week.volume_m = change.volume_after_m
                    week.long_run_m = change.long_run_after_m
                row.status = AdjustmentStatus.UNDONE.value
                undo_row = AdjustmentRow(
                    at=_to_db(at),
                    plan_id=row.plan_id,
                    trigger=row.trigger,
                    trigger_key=None,
                    trigger_on=row.trigger_on,
                    trigger_run_type=row.trigger_run_type,
                    kind=row.kind,
                    status=AdjustmentStatus.APPLIED.value,
                    reason=reason,
                    tries=0,
                    failures=[],
                    changes=[_change_json(change) for change in undo.changes],
                    weeks=_WEEKS.dump_python(list(undo.weeks), mode="json"),
                    rules=[],
                    undoes_id=row.id,
                )
                session.add(undo_row)
                session.flush()
                return undo_row.id
        except (SQLAlchemyError, ValidationError) as error:
            raise DatabaseUnavailableError from error

    def abandon_running(self, error: str) -> None:
        """Fail each running adjustment, with the error as its reason."""
        query = select(AdjustmentRow).where(AdjustmentRow.status == AdjustmentStatus.RUNNING.value)
        try:
            with Session(self._engine) as session, session.begin():
                for row in session.scalars(query):
                    row.status = AdjustmentStatus.FAILED.value
                    row.reason = error
        except SQLAlchemyError as error_:
            raise DatabaseUnavailableError from error_


def _move(session: Session, plan: PlanRow, weeks: dict[int, int], change: AdjustedSession) -> None:
    before, after = change.before, change.after
    row = None if before is None or before.id is None else session.get(PlanSessionRow, before.id)
    week = None if after is None else weeks.get(week_of(plan.starts_on, after.on))
    if (
        row is None
        or before is None
        or after is None
        or week is None
        or row.plan_id != plan.id
        or row.garmin_id is not None
        or row.marked_at is not None
        or before.state not in {SessionState.PLANNED, SessionState.MISSED}
        or row.state != before.state.value
        or row.on_date != before.on
    ):
        raise PlanChangedError
    row.on_date = after.on
    row.week_id = week
    row.state = SessionState.PLANNED.value


def _run_clash(session: Session, plan_id: int, changes: Sequence[AdjustedSession]) -> bool:
    """Whether a run of the changes lands on a day with another run of the plan, one that the
    changes do not move, as `run_clash` of the adjustments."""
    ids = [c.after.id for c in changes if c.after is not None and c.after.id is not None]
    days = [c.after.on for c in changes if isinstance(c.after, RunSession)]
    clash = select(PlanSessionRow.id).where(
        PlanSessionRow.plan_id == plan_id,
        PlanSessionRow.kind == "run",
        PlanSessionRow.on_date.in_(days),
        PlanSessionRow.id.not_in(ids),
    )
    return session.scalars(clash).first() is not None


def _lock(session: Session, adjustment_id: int) -> None:
    """Take SQLite's write lock with a write that changes nothing, as in `_write_links`, so that
    no other decision, apply or link can commit between the checks and the writes."""
    session.execute(
        update(AdjustmentRow)
        .where(AdjustmentRow.id == adjustment_id)
        .values(status=AdjustmentRow.status)
    )


def _running_row(session: Session, adjustment_id: int) -> AdjustmentRow:
    """The adjustment, while it runs. Raise `AdjustmentNotRunningError` otherwise."""
    row = session.get_one(AdjustmentRow, adjustment_id)
    if row.status != AdjustmentStatus.RUNNING.value:
        raise AdjustmentNotRunningError
    return row


def _waiting_row(session: Session, adjustment_id: int) -> AdjustmentRow:
    _lock(session, adjustment_id)
    row = session.get(AdjustmentRow, adjustment_id)
    if row is None:
        raise AdjustmentNotFoundError
    if row.status != AdjustmentStatus.WAITING.value:
        raise AdjustmentNotWaitingError
    return row


def _write_change(
    session: Session, plan: PlanRow, weeks: dict[int, int], change: AdjustedSession
) -> None:
    """`_move`, when the session is still exactly as stored before, with its id, date, state and
    content; then a run takes the content after. A lift only moves."""
    before, after = change.before, change.after
    row = None if before is None or before.id is None else session.get(PlanSessionRow, before.id)
    if row is None or _stored(session, row) != before:
        raise PlanChangedError
    _move(session, plan, weeks, change)
    if isinstance(after, RunSession):
        row.run_type = after.run_type.value
        row.distance_m = after.distance_m
        row.uncapped_m = after.uncapped_m
        row.uncapped_zone = after.uncapped_zone
        row.carried_from = after.carried_from
        row.pace_zone = after.pace_zone.value
        row.description = after.description
        _write_steps(session, row, after)


def _stored(session: Session, row: PlanSessionRow) -> PlanSession:
    """The session of the row as the log keeps it: no link."""
    if row.kind == "run":
        steps = _steps(session, PlanSessionRow.id == row.id).get(row.id, ())
        return replace(_run(row, {}, steps), manual_link=False)
    exercises = _exercises(session, PlanSessionRow.id == row.id).get(row.id, [])
    return replace(_lift(row, exercises, {}), manual_link=False)


class SqlWeeklyReviewStore(SqlAdjustmentStore):
    """The adjustment log of the weekly review, and the writes of a review to the active plan."""

    def open(  # noqa: PLR0913 - the row's trigger, key, plan and time, and its facts by keyword
        self,
        kind: TriggerKind,
        key: str,
        plan_id: int,
        at: datetime,
        *,
        on: date | None = None,
        facts: TriggerFacts | None = None,
    ) -> int | None:
        """Store a running adjustment with no trigger session, before any call to Claude, and
        give its id. None when an adjustment with the same key exists, in any status."""
        row = AdjustmentRow(
            at=_to_db(at),
            plan_id=plan_id,
            trigger=kind.value,
            trigger_key=key,
            trigger_on=on,
            trigger_run_type=None,
            status=AdjustmentStatus.RUNNING.value,
            reason="",
            tries=0,
            failures=[],
            changes=[],
            trigger_facts=None if facts is None else _FACTS.dump_python(facts, mode="json"),
        )
        try:
            with Session(self._engine) as session, session.begin():
                session.add(row)
                session.flush()
                return row.id
        except IntegrityError as error:
            # Only the unique key means that the week was reviewed; any other refusal is a fault.
            if "trigger_key" in str(error.orig):
                return None
            raise DatabaseUnavailableError from error
        except SQLAlchemyError as error:
            raise DatabaseUnavailableError from error

    def extend(  # noqa: PLR0913 - the row, the plan, its window before and after, and the result
        self,
        adjustment_id: int,
        plan_id: int,
        detail_through_before: int | None,
        detail_through: int,
        *,
        added: Proposal,
        reason: str,
        first_week: int | None = None,
        at: datetime | None = None,
        rules: Sequence[WeekRules] = (),
    ) -> None:
        """Add the sessions of the weeks that enter the detail window to the active event plan in
        place, move its window to `detail_through`, and log the review as applied and minor, in
        one transaction, with its next week proposal approved at `at`.
        The sessions of the other weeks stay as they are, with their ids. The
        entering weeks start after the window, or at `first_week` when it is later: a week
        between may hold the sessions that a rebuild kept. The rule changes `rules` of each
        disruption get their own applied row, with the ids of the added sessions.

        Raise `PlanChangedError`, and write nothing, when the plan is not the active event plan,
        its window is not `detail_through_before` any more, a build runs, the review is not
        running or proposed, a session is not in an entering week or is a race, or an entering
        week has a session that code did not place.
        """
        try:
            with Session(self._engine) as session, session.begin():
                # A write first takes the write lock, as in `apply`.
                session.execute(
                    update(PlanRow).where(PlanRow.id == plan_id).values(state=PlanRow.state)
                )
                plan = session.get(PlanRow, plan_id)
                review = session.get(AdjustmentRow, adjustment_id)
                build = session.scalars(
                    select(PlanBuildRow.state).order_by(PlanBuildRow.id.desc()).limit(1)
                ).first()
                if (
                    plan is None
                    or plan.state != PlanState.ACTIVE.value
                    or plan.kind != PlanKind.EVENT.value
                    or build == BuildState.RUNNING.value
                    or (plan.detail_through or DETAIL_WEEKS)
                    != (detail_through_before or DETAIL_WEEKS)
                    or review is None
                    or review.status not in _REVIEWING
                ):
                    raise PlanChangedError
                first = max(first_week or 0, (plan.detail_through or DETAIL_WEEKS) + 1)
                entering = range(first, detail_through + 1)
                weeks = {
                    w.number: w
                    for w in session.scalars(
                        select(PlanWeekRow).where(PlanWeekRow.plan_id == plan_id)
                    )
                    if w.number in entering
                }
                held = select(PlanSessionRow.id).where(
                    PlanSessionRow.plan_id == plan_id,
                    PlanSessionRow.week_id.in_([w.id for w in weeks.values()]),
                    (PlanSessionRow.kind != "run") | (PlanSessionRow.run_type != RunType.RACE),
                )
                if (
                    len(weeks) != len(entering)
                    or session.scalars(held).first() is not None
                    or any(s.run_type is RunType.RACE for s in added.sessions)
                    or any(
                        week_of(plan.starts_on, s.on) not in entering
                        for s in (*added.sessions, *added.lifts)
                    )
                ):
                    raise PlanChangedError
                _add_sessions(session, plan_id, plan.starts_on, weeks, added)
                plan.detail_through = detail_through
                _approve_next_week(session, adjustment_id, at)
                review.status = AdjustmentStatus.APPLIED.value
                review.kind = AdjustmentKind.MINOR.value
                review.reason = reason
                review.changes = [
                    _change_json(AdjustedSession(None, s)) for s in (*added.sessions, *added.lifts)
                ]
                _log_week_rules(session, plan_id, rules, at or _from_db(review.at))
        except SQLAlchemyError as error:
            raise DatabaseUnavailableError from error

    def roll(  # noqa: PLR0913 - the row, the plan, the weeks it drops, and the new plan's values
        self,
        adjustment_id: int,
        plan_id: int,
        by: int,
        *,
        added: Proposal,
        baseline_m: float,
        reason: str,
        at: datetime,
        rules: Sequence[WeekRules] = (),
    ) -> Plan:
        """Replace the active maintenance plan with a new active plan from `by` weeks later, and
        log the review as applied and minor, with its next week proposal approved, in one
        transaction. The new plan holds the old plan's weeks after week `by`, copied inside the
        transaction with their links, manual flags, states and hand marks, and then the `added`
        weeks. The dropped weeks stay on the
        replaced plan. The rule changes `rules` get their rows as in `extend`.

        Raise `PlanChangedError`, and write nothing, when the plan is not the active maintenance
        plan, a plan waits for approval, a build runs, the review is not running or proposed,
        or a session of `added` is not in one of its weeks.
        """
        try:
            with Session(self._engine) as session, session.begin():
                # A write first takes the write lock, as in `apply`.
                session.execute(
                    update(PlanRow).where(PlanRow.id == plan_id).values(state=PlanRow.state)
                )
                old = session.get(PlanRow, plan_id)
                review = session.get(AdjustmentRow, adjustment_id)
                pending = select(PlanRow.id).where(PlanRow.state == PlanState.PENDING.value)
                build = session.scalars(
                    select(PlanBuildRow.state).order_by(PlanBuildRow.id.desc()).limit(1)
                ).first()
                if (
                    old is None
                    or old.state != PlanState.ACTIVE.value
                    or old.kind != PlanKind.MAINTENANCE.value
                    or session.scalars(pending).first() is not None
                    or build == BuildState.RUNNING.value
                    or review is None
                    or review.status not in _REVIEWING
                ):
                    raise PlanChangedError
                starts_on = old.starts_on + timedelta(weeks=by)
                numbers = {w.number for w in added.weeks}
                if any(
                    week_of(starts_on, s.on) not in numbers for s in (*added.sessions, *added.lifts)
                ):
                    raise PlanChangedError
                old.state = PlanState.REPLACED.value
                row = PlanRow(
                    kind=PlanKind.MAINTENANCE.value,
                    state=PlanState.ACTIVE.value,
                    starts_on=starts_on,
                    baseline_weekly_m=baseline_m,
                    created_at=_to_db(at),
                    approved_at=_to_db(at),
                    weekly_target_m=old.weekly_target_m,
                    rolled_from_id=plan_id,
                )
                session.add(row)
                session.flush()
                _copy_weeks(session, plan_id, row.id, by)
                _add_weeks(session, row.id, starts_on, added)
                _approve_next_week(session, adjustment_id, at)
                review.status = AdjustmentStatus.APPLIED.value
                review.kind = AdjustmentKind.MINOR.value
                review.reason = reason
                review.changes = [
                    _change_json(AdjustedSession(None, s)) for s in (*added.sessions, *added.lifts)
                ]
                session.flush()
                _log_week_rules(session, row.id, rules, at)
                return _plan(session, row)
        except SQLAlchemyError as error:
            raise DatabaseUnavailableError from error

    def stage(self, next_week: NextWeek) -> None:
        """Log the running review as proposed, with the sessions that its approval adds, and
        store its next week proposal, waiting. Raise `PlanChangedError`, and write nothing, when
        the review is not running."""
        added = next_week.change.added
        try:
            with Session(self._engine) as session, session.begin():
                review = session.get(AdjustmentRow, next_week.adjustment_id)
                if review is None or review.status != AdjustmentStatus.RUNNING.value:
                    raise PlanChangedError
                review.status = AdjustmentStatus.PROPOSED.value
                review.kind = AdjustmentKind.MINOR.value
                review.reason = next_week.reason
                review.changes = [
                    _change_json(AdjustedSession(None, s)) for s in (*added.sessions, *added.lifts)
                ]
                session.add(
                    NextWeekRow(
                        adjustment_id=next_week.adjustment_id,
                        plan_id=next_week.plan_id,
                        starts_on=next_week.starts_on,
                        status=NextWeekStatus.WAITING.value,
                        step=next_week.step,
                        change=_next_week_change_json(next_week.change),
                        trend=None
                        if next_week.trend is None
                        else _TREND.dump_python(next_week.trend, mode="json"),
                        result=None
                        if next_week.result is None
                        else _RESULT.dump_python(next_week.result, mode="json"),
                    )
                )
        except SQLAlchemyError as error:
            raise DatabaseUnavailableError from error

    def next_weeks(self) -> tuple[NextWeek, ...]:
        """The next week proposals, the newest first."""
        try:
            with Session(self._engine) as session:
                rows = session.scalars(
                    select(NextWeekRow).order_by(NextWeekRow.adjustment_id.desc())
                ).all()
                return tuple(_next_week(session, row) for row in rows)
        except SQLAlchemyError as error:
            raise DatabaseUnavailableError from error

    def approved_step(self, result: Result) -> float:
        """The sum of the trend steps approved for `result`."""
        try:
            with Session(self._engine) as session:
                rows = session.scalars(
                    select(NextWeekRow).where(
                        NextWeekRow.status == NextWeekStatus.APPROVED.value,
                        NextWeekRow.result.is_not(None),
                    )
                ).all()
                return sum(
                    row.step for row in rows if _RESULT.validate_python(row.result) == result
                )
        except SQLAlchemyError as error:
            raise DatabaseUnavailableError from error

    def approve_step(self, adjustment_id: int, at: datetime) -> None:
        """Approve a next week proposal that changes no session: log its review as applied.
        Raise `PlanChangedError`, and write nothing, when it is not waiting."""
        try:
            with Session(self._engine) as session, session.begin():
                review = session.get(AdjustmentRow, adjustment_id)
                if review is None or review.status != AdjustmentStatus.PROPOSED.value:
                    raise PlanChangedError
                _approve_next_week(session, adjustment_id, at)
                review.status = AdjustmentStatus.APPLIED.value
        except SQLAlchemyError as error:
            raise DatabaseUnavailableError from error

    def end_next_week(
        self, adjustment_id: int, status: NextWeekStatus, reason: str, at: datetime
    ) -> bool:
        """End a waiting next week proposal as declined or expired, and log its review as
        rejected or failed with `reason`. False when it was not waiting."""
        try:
            with Session(self._engine) as session, session.begin():
                row = session.get(NextWeekRow, adjustment_id)
                review = session.get(AdjustmentRow, adjustment_id)
                if (
                    row is None
                    or review is None
                    or row.status != NextWeekStatus.WAITING.value
                    or review.status != AdjustmentStatus.PROPOSED.value
                ):
                    return False
                row.status = status.value
                row.decided_at = _to_db(at)
                declined = status is NextWeekStatus.DECLINED
                review.status = (
                    AdjustmentStatus.REJECTED if declined else AdjustmentStatus.FAILED
                ).value
                review.reason = reason
                return True
        except SQLAlchemyError as error:
            raise DatabaseUnavailableError from error


_REVIEWING = (AdjustmentStatus.RUNNING.value, AdjustmentStatus.PROPOSED.value)


def _approve_next_week(session: Session, adjustment_id: int, at: datetime | None) -> None:
    """Mark the next week proposal of the review approved, when it has one. Raise
    `PlanChangedError` when it is not waiting."""
    row = session.get(NextWeekRow, adjustment_id)
    if row is None:
        return
    if row.status != NextWeekStatus.WAITING.value:
        raise PlanChangedError
    row.status = NextWeekStatus.APPROVED.value
    row.decided_at = None if at is None else _to_db(at)


def _log_week_rules(
    session: Session, plan_id: int, rules: Sequence[WeekRules], at: datetime
) -> None:
    """Log the rule changes of each disruption to the sessions that the review just added to the
    plan, each with the id of its session. A plan has one run and one lift a day at most."""
    for one in rules:
        writes: list[AdjustedSession] = []
        for change in one.changes:
            before, after = change.before, change.after
            if before is None or after is None:
                continue
            session_id = session.scalars(
                select(PlanSessionRow.id).where(
                    PlanSessionRow.plan_id == plan_id,
                    PlanSessionRow.on_date == after.on,
                    PlanSessionRow.kind == ("run" if isinstance(after, RunSession) else "lift"),
                )
            ).one()
            writes.append(
                AdjustedSession(replace(before, id=session_id), replace(after, id=session_id))
            )
        _rule_row(session, plan_id, one.disruption, writes, reason=one.reason, at=at)


def _next_week_change_json(change: NextWeekChange) -> dict[str, JsonValue]:
    added = change.added
    snaps = [_snap(s) for s in (*added.sessions, *added.lifts)]
    return _NextWeekChangeJson(
        weeks=list(added.weeks),
        sessions=[snap for snap in snaps if snap is not None],
        detail_through_before=change.detail_through_before,
        detail_through=change.detail_through,
        first_week=change.first_week,
        roll_by=change.roll_by,
        baseline_m=change.baseline_m,
        rules=[
            _WeekRulesJson(
                disruption=r.disruption,
                changes=[
                    _ChangeJson(before=_snap(c.before), after=_snap(c.after)) for c in r.changes
                ],
                reason=r.reason,
            )
            for r in change.rules
        ],
    ).model_dump(mode="json")


def _next_week(session: Session, row: NextWeekRow) -> NextWeek:
    change = _NextWeekChangeJson.model_validate(row.change)
    sessions = [_session(snap) for snap in change.sessions]
    added = Proposal(
        tuple(change.weeks),
        tuple(s for s in sessions if isinstance(s, RunSession)),
        tuple(s for s in sessions if isinstance(s, LiftingSession)),
    )
    review = session.get(AdjustmentRow, row.adjustment_id)
    return NextWeek(
        row.adjustment_id,
        row.plan_id,
        row.starts_on,
        NextWeekChange(
            added,
            change.detail_through_before,
            change.detail_through,
            change.first_week,
            change.roll_by,
            change.baseline_m,
            tuple(
                WeekRules(
                    r.disruption,
                    tuple(
                        AdjustedSession(_session(c.before), _session(c.after)) for c in r.changes
                    ),
                    r.reason,
                )
                for r in change.rules
            ),
        ),
        "" if review is None else review.reason,
        NextWeekStatus(row.status),
        None if row.trend is None else _TREND.validate_python(row.trend),
        None if row.result is None else _RESULT.validate_python(row.result),
    )


def _copy_weeks(session: Session, from_id: int, to_id: int, by: int) -> None:
    """Copy the weeks after week `by` of one plan to another, numbered from 1, with every column
    of their sessions and exercises."""
    weeks = session.scalars(
        select(PlanWeekRow).where(PlanWeekRow.plan_id == from_id, PlanWeekRow.number > by)
    ).all()
    for week in weeks:
        copy = PlanWeekRow(
            plan_id=to_id,
            number=week.number - by,
            starts_on=week.starts_on,
            phase=week.phase,
            volume_m=week.volume_m,
            long_run_m=week.long_run_m,
            lift_sets=week.lift_sets,
        )
        session.add(copy)
        session.flush()
        rows = session.scalars(
            select(PlanSessionRow)
            .where(PlanSessionRow.week_id == week.id)
            .order_by(PlanSessionRow.id)
        ).all()
        for s in rows:
            new = PlanSessionRow(
                plan_id=to_id,
                week_id=copy.id,
                on_date=s.on_date,
                kind=s.kind,
                run_type=s.run_type,
                distance_m=s.distance_m,
                pace_zone=s.pace_zone,
                description=s.description,
                state=s.state,
                profile=s.profile,
                marked_at=s.marked_at,
                marked_min=s.marked_min,
                garmin_id=s.garmin_id,
                manual_link=s.manual_link,
                minutes=s.minutes,
                ruled_out=s.ruled_out,
                uncapped_m=s.uncapped_m,
                uncapped_zone=s.uncapped_zone,
                carried_from=s.carried_from,
            )
            session.add(new)
            session.flush()
            exercises = session.scalars(
                select(PlanExerciseRow).where(PlanExerciseRow.session_id == s.id)
            ).all()
            session.add_all(
                PlanExerciseRow(
                    session_id=new.id,
                    position=e.position,
                    exercise=e.exercise,
                    sets=e.sets,
                    reps=e.reps,
                    load_kg=e.load_kg,
                    rest_s=e.rest_s,
                )
                for e in exercises
            )
            steps = session.scalars(select(PlanStepRow).where(PlanStepRow.session_id == s.id)).all()
            session.add_all(
                PlanStepRow(
                    session_id=new.id,
                    position=step.position,
                    kind=step.kind,
                    distance_m=step.distance_m,
                    reps=step.reps,
                    recovery_m=step.recovery_m,
                )
                for step in steps
            )


_FACTS = TypeAdapter(TriggerFacts)
_TREND = TypeAdapter(FitnessTrend)
_RESULT = TypeAdapter(Result)
_WEEKS = TypeAdapter(list[WeekChange])
_RULES = TypeAdapter(list[MajorRule])


class _ExerciseJson(BaseModel):
    exercise: ExerciseKey
    sets: int
    reps: int
    load_kg: float
    rest_s: int = DEFAULT_REST_S
    """Stored before rest timers: the default."""


class _StepJson(BaseModel):
    kind: StepKind
    distance_m: float
    reps: int = 1
    recovery_m: float = 0.0


class _RunJson(BaseModel):
    kind: Literal["run"] = "run"
    id: int | None = None
    state: SessionState = SessionState.PLANNED
    on: date
    run_type: RunType
    distance_m: float
    pace_zone: PaceZoneName
    description: str
    uncapped_m: float | None = None
    uncapped_zone: PaceZoneName | None = None
    steps: list[_StepJson] = []
    """Stored before steps: none."""
    carried_from: date | None = None
    """Stored before carried runs: none."""


class _LiftJson(BaseModel):
    kind: Literal["lift"] = "lift"
    id: int | None = None
    state: SessionState = SessionState.PLANNED
    on: date
    description: str
    profile: EquipmentProfile
    exercises: list[_ExerciseJson]
    ruled_out: list[_ExerciseJson] = []


class _ChangeJson(BaseModel):
    """The content of a session before and after an adjustment, with its id and state and no
    link. A row from before #26 has no id, and its sessions read as planned."""

    before: _RunJson | _LiftJson | None = Field(discriminator="kind")
    after: _RunJson | _LiftJson | None = Field(discriminator="kind")


def _snap(s: PlanSession | None) -> _RunJson | _LiftJson | None:
    if isinstance(s, RunSession):
        return _RunJson(
            id=s.id,
            state=s.state,
            on=s.on,
            run_type=s.run_type,
            distance_m=s.distance_m,
            pace_zone=s.pace_zone,
            description=s.description,
            uncapped_m=s.uncapped_m,
            uncapped_zone=s.uncapped_zone,
            steps=[
                _StepJson(
                    kind=t.kind, distance_m=t.distance_m, reps=t.reps, recovery_m=t.recovery_m
                )
                for t in s.steps
            ],
            carried_from=s.carried_from,
        )
    if s is None:
        return None
    return _LiftJson(
        id=s.id,
        state=s.state,
        on=s.on,
        description=s.description,
        profile=s.profile,
        exercises=[_exercise_json(e) for e in s.exercises],
        ruled_out=[_exercise_json(e) for e in s.ruled_out],
    )


def _exercise_json(e: LiftExercise) -> _ExerciseJson:
    return _ExerciseJson(
        exercise=e.exercise, sets=e.sets, reps=e.reps, load_kg=e.load_kg, rest_s=e.rest_s
    )


def _exercise(e: _ExerciseJson) -> LiftExercise:
    return LiftExercise(e.exercise, e.sets, e.reps, e.load_kg, e.rest_s)


def _ruled_out_json(lift: LiftingSession) -> list[dict[str, JsonValue]]:
    return [_exercise_json(e).model_dump(mode="json") for e in lift.ruled_out]


def _change_json(change: AdjustedSession) -> dict[str, JsonValue]:
    return _ChangeJson(before=_snap(change.before), after=_snap(change.after)).model_dump(
        mode="json"
    )


def _session(snap: _RunJson | _LiftJson | None) -> PlanSession | None:
    if isinstance(snap, _RunJson):
        return RunSession(
            snap.on,
            snap.run_type,
            snap.distance_m,
            snap.pace_zone,
            snap.description,
            snap.id,
            snap.state,
            uncapped_m=snap.uncapped_m,
            uncapped_zone=snap.uncapped_zone,
            steps=tuple(RunStep(t.kind, t.distance_m, t.reps, t.recovery_m) for t in snap.steps),
            carried_from=snap.carried_from,
        )
    if snap is None:
        return None
    return LiftingSession(
        snap.on,
        tuple(_exercise(e) for e in snap.exercises),
        snap.description,
        snap.id,
        snap.state,
        profile=snap.profile,
        ruled_out=tuple(_exercise(e) for e in snap.ruled_out),
    )


def _change(item: dict[str, JsonValue]) -> AdjustedSession:
    change = _ChangeJson.model_validate(item)
    return AdjustedSession(_session(change.before), _session(change.after))


def _adjustment(row: AdjustmentRow) -> Adjustment:
    tries: dict[int, list[GuardrailFailure]] = {}
    for number, guardrail, week, detail in row.failures:
        failure = GuardrailFailure(Guardrail(guardrail), str(detail), _optional_int(week))
        tries.setdefault(int(number or 0), []).append(failure)
    return Adjustment(
        id=row.id,
        at=_from_db(row.at),
        plan_id=row.plan_id,
        trigger=TriggerKind(row.trigger),
        trigger_on=row.trigger_on,
        trigger_run_type=None if row.trigger_run_type is None else RunType(row.trigger_run_type),
        kind=None if row.kind is None else AdjustmentKind(row.kind),
        status=AdjustmentStatus(row.status),
        reason=row.reason,
        tries=row.tries,
        failures=tuple(BuildTry(number, tuple(found)) for number, found in tries.items()),
        changes=tuple(_change(item) for item in row.changes),
        facts=None if row.trigger_facts is None else _FACTS.validate_python(row.trigger_facts),
        weeks=tuple(_WEEKS.validate_python(row.weeks or [])),
        rules=frozenset(_RULES.validate_python(row.rules or [])),
        note=row.note,
        follows_id=row.follows_id,
        reject_note=row.reject_note,
        undoes_id=row.undoes_id,
        disruption_id=row.disruption_id,
        niggle_id=row.niggle_id,
    )


def _build(session: Session, row: PlanBuildRow) -> PlanBuild:
    tries: dict[int, list[GuardrailFailure]] = {}
    for number, guardrail, week, detail in row.failures:
        failure = GuardrailFailure(Guardrail(guardrail), str(detail), _optional_int(week))
        tries.setdefault(int(number or 0), []).append(failure)
    return PlanBuild(
        id=row.id,
        event=None
        if row.event_id is None
        else _event(session, session.get_one(EventRow, row.event_id)),
        state=BuildState(row.state),
        tries=tuple(BuildTry(number, tuple(found)) for number, found in tries.items()),
        error=row.error,
        plan_id=row.plan_id,
        started_at=_from_db(row.started_at),
        finished_at=None if row.finished_at is None else _from_db(row.finished_at),
        kind=PlanKind(row.kind),
        weekly_target_m=row.weekly_target_m,
        base_plan_id=row.base_plan_id,
        reason=None if row.reason is None else BuildReason(row.reason),
        replan_from=row.replan_from,
        plan_type=None if row.plan_type is None else PlanType(row.plan_type),
    )


def _optional_int(value: int | str | None) -> int | None:
    return None if value is None else int(value)


class _WeekRulesJson(BaseModel):
    disruption: Disruption
    changes: list[_ChangeJson]
    reason: str


class _NextWeekChangeJson(BaseModel):
    weeks: list[SkeletonWeek] = []
    sessions: list[Annotated[_RunJson | _LiftJson, Field(discriminator="kind")]] = []
    detail_through_before: int | None = None
    detail_through: int | None = None
    first_week: int | None = None
    roll_by: int | None = None
    baseline_m: float | None = None
    rules: list[_WeekRulesJson] = []
