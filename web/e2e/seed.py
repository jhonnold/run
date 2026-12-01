"""Store a fake Garmin key before the end-to-end tests, so that pages do not send them to setup.

The poller is off in these tests, so the app never sends the key to Garmin.
"""

from datetime import date

from run_app import config
from run_app.adapters.db import SqlGarminKeyStore, create_db_engine, upgrade_to_head
from run_app.models import StoredGarminKey

engine = create_db_engine(config.database_url())
upgrade_to_head(engine)
SqlGarminKeyStore(engine).save(StoredGarminKey(api_key="e2e-fake-key", expires_on=date(2099, 1, 1)))
engine.dispose()
