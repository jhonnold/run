from pathlib import Path

from alembic.script import ScriptDirectory

from run_app.adapters.db import (
    SqlSchemaProbe,
    create_db_engine,
    migration_config,
    upgrade_to_head,
)


def test_upgrade_creates_database_from_empty(database_path: Path) -> None:
    assert not database_path.exists()
    engine = create_db_engine(f"sqlite:///{database_path}")

    upgrade_to_head(engine)

    head = ScriptDirectory.from_config(migration_config()).get_current_head()
    assert database_path.exists()
    assert SqlSchemaProbe(engine).schema_revision() == head
    engine.dispose()
