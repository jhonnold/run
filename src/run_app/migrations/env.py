from alembic import context
from sqlalchemy import Connection

from run_app import config as app_config
from run_app.adapters.db import create_db_engine


def run_migrations(connection: Connection) -> None:
    context.configure(connection=connection)
    with context.begin_transaction():
        context.run_migrations()


def main() -> None:
    connection = context.config.attributes.get("connection")
    if isinstance(connection, Connection):
        run_migrations(connection)
        return
    engine = create_db_engine(app_config.database_url())
    with engine.begin() as new_connection:
        run_migrations(new_connection)
    engine.dispose()


main()
