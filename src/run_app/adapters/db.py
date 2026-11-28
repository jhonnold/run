from pathlib import Path

from alembic import command
from alembic.config import Config
from sqlalchemy import Engine, create_engine, make_url, text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from run_app.adapters.tables import GarminConnectionRow
from run_app.errors import DatabaseUnavailableError
from run_app.models import StoredGarminKey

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
