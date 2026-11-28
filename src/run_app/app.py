from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles

from run_app import config
from run_app.adapters.db import SqlSchemaProbe, create_db_engine, upgrade_to_head
from run_app.api import health
from run_app.managers.health import HealthManager


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncGenerator[None]:
    engine = create_db_engine(config.database_url())
    upgrade_to_head(engine)
    app.state.health_manager = HealthManager(SqlSchemaProbe(engine))
    yield
    engine.dispose()


def build_app() -> FastAPI:
    app = FastAPI(title="run", lifespan=lifespan)
    app.include_router(health.router, prefix="/api")
    web_dir = config.web_dir()
    if web_dir is not None:
        app.mount("/", StaticFiles(directory=web_dir, html=True), name="web")
    return app
