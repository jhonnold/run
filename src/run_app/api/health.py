from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel

from run_app.errors import DatabaseUnavailableError
from run_app.managers.health import HealthManager

router = APIRouter()


class HealthResponse(BaseModel):
    status: Literal["ok"]
    schema_revision: str


def health_manager(request: Request) -> HealthManager:
    manager = request.app.state.health_manager
    if not isinstance(manager, HealthManager):
        msg = "HealthManager is not configured"
        raise TypeError(msg)
    return manager


@router.get("/health")
def get_health(manager: Annotated[HealthManager, Depends(health_manager)]) -> HealthResponse:
    try:
        health = manager.check()
    except DatabaseUnavailableError as error:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Database unavailable",
        ) from error
    return HealthResponse(status="ok", schema_revision=health.schema_revision)
