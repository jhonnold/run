from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel, SecretStr

from run_app.errors import (
    DatabaseUnavailableError,
    HevyKeyRejectedError,
    HevyNotProError,
    HevyRateLimitedError,
    HevyUnavailableError,
)
from run_app.hevy import HevyConnection
from run_app.managers.hevy import HevyManager

router = APIRouter()


class HevyConnectionResponse(BaseModel):
    """Whether a Hevy key is stored. It never holds the key."""

    connected: bool
    connected_at: datetime | None


class HevyKeyRequest(BaseModel):
    api_key: SecretStr


def hevy_manager(request: Request) -> HevyManager:
    manager = request.app.state.hevy_manager
    if not isinstance(manager, HevyManager):
        msg = "HevyManager is not configured"
        raise TypeError(msg)
    return manager


Manager = Annotated[HevyManager, Depends(hevy_manager)]


def _response(connection: HevyConnection) -> HevyConnectionResponse:
    return HevyConnectionResponse(
        connected=connection.connected, connected_at=connection.connected_at
    )


def _unprocessable(detail: str) -> HTTPException:
    return HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=detail)


def _database_unavailable() -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
        detail="Database unavailable",
    )


@router.get("/hevy/connection")
def get_connection(manager: Manager) -> HevyConnectionResponse:
    try:
        return _response(manager.status())
    except DatabaseUnavailableError as error:
        raise _database_unavailable() from error


@router.put("/hevy/connection")
def put_connection(body: HevyKeyRequest, manager: Manager) -> HevyConnectionResponse:
    api_key = body.api_key.get_secret_value().strip()
    if not api_key:
        detail = "Paste the Hevy API key."
        raise _unprocessable(detail)
    if not (api_key.isascii() and api_key.isprintable()) or any(c.isspace() for c in api_key):
        detail = "That does not look like a Hevy API key."  # never echo the key
        raise _unprocessable(detail)
    try:
        return _response(manager.connect(api_key))
    except HevyKeyRejectedError as error:
        detail = f"Hevy rejected this key ({error.status_code}). Check that you copied all of it."
        raise _unprocessable(detail) from error
    except HevyNotProError as error:
        detail = "This Hevy account has no Hevy Pro. The API key needs it."
        raise _unprocessable(detail) from error
    except (HevyUnavailableError, HevyRateLimitedError) as error:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="Hevy is not reachable. Try again later.",
        ) from error
    except DatabaseUnavailableError as error:
        raise _database_unavailable() from error
