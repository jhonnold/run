from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from datetime import date

from fastapi import FastAPI
from fastapi.exceptions import RequestValidationError

from run_app import config
from run_app.adapters.db import (
    SqlGarminKeyStore,
    SqlSchemaProbe,
    create_db_engine,
    upgrade_to_head,
)
from run_app.adapters.garmin import GarminKeyChecker
from run_app.api import garmin, health
from run_app.api.validation import validation_error_without_input
from run_app.api.web import SinglePageAppFiles
from run_app.managers.garmin import GarminConnectionManager
from run_app.managers.health import HealthManager


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncGenerator[None]:
    engine = create_db_engine(config.database_url())
    upgrade_to_head(engine)
    app.state.health_manager = HealthManager(SqlSchemaProbe(engine))
    app.state.garmin_manager = GarminConnectionManager(
        GarminKeyChecker(config.garmin_token_cache_file()),
        SqlGarminKeyStore(engine),
        date.today,
    )
    yield
    engine.dispose()


def build_app() -> FastAPI:
    app = FastAPI(title="run", lifespan=lifespan)
    app.add_exception_handler(RequestValidationError, validation_error_without_input)
    app.include_router(health.router, prefix="/api")
    app.include_router(garmin.router, prefix="/api")
    web_dir = config.web_dir()
    if web_dir is not None:
        app.mount("/", SinglePageAppFiles(directory=web_dir, html=True), name="web")
    return app
