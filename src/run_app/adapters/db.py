from collections.abc import Sequence
from datetime import UTC, date, datetime, time
from pathlib import Path

from alembic import command
from alembic.config import Config
from sqlalchemy import Engine, create_engine, make_url, select, text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from run_app.adapters.tables import (
    ActivityFileRow,
    ActivityRouteRow,
    ActivityRow,
    Base,
    BaselineRow,
    ExerciseListRow,
    GarminConnectionRow,
    GarminResponseRow,
    GarminSyncRow,
    HeartRateZonesRow,
    HomeGymRow,
    ResultRow,
    UnitsRow,
    WeeklyTemplateRow,
)
from run_app.errors import DatabaseUnavailableError
from run_app.models import (
    Activity,
    ActivityFile,
    ActivityRoute,
    ActivityType,
    BaselineCorrections,
    DistanceUnit,
    ExerciseKey,
    GarminResponse,
    GearKey,
    HeartRateZones,
    HomeGym,
    LatLon,
    Result,
    StoredGarminKey,
    SyncAttempt,
    SyncHistory,
    Units,
    Weekday,
    WeeklyTemplate,
    WeightUnit,
)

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
    """Keep the runner's units, weekly template, home gym and exercise list, one row each."""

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
        )

    def save_weekly_template(self, template: WeeklyTemplate) -> None:
        row = WeeklyTemplateRow(
            id=1,
            run_days=_day_names(template.run_days),
            long_run_day=template.long_run_day.value,
            lifting_days=_day_names(template.lifting_days),
            max_session_min=template.max_session_min,
            max_long_run_min=template.max_long_run_min,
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
        """Return the results in the order they were first logged."""
        try:
            with Session(self._engine) as session:
                rows = session.scalars(select(ResultRow).order_by(ResultRow.id)).all()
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
