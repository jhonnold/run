from datetime import date
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel, SecretStr

from run_app.errors import (
    DatabaseUnavailableError,
    ExpiryDateInPastError,
    GarminKeyRejectedError,
    GarminUnavailableError,
)
from run_app.managers.garmin import GarminConnectionManager
from run_app.models import GarminConnection

router = APIRouter()


class GarminConnectionResponse(BaseModel):
    connected: bool
    expires_on: date | None
    days_left: int | None
    expires_soon: bool


class GarminKeyRequest(BaseModel):
    api_key: SecretStr
    expires_on: date


def garmin_manager(request: Request) -> GarminConnectionManager:
    manager = request.app.state.garmin_manager
    if not isinstance(manager, GarminConnectionManager):
        msg = "GarminConnectionManager is not configured"
        raise TypeError(msg)
    return manager


Manager = Annotated[GarminConnectionManager, Depends(garmin_manager)]


def _response(connection: GarminConnection) -> GarminConnectionResponse:
    return GarminConnectionResponse(
        connected=connection.connected,
        expires_on=connection.expires_on,
        days_left=connection.days_left,
        expires_soon=connection.expires_soon,
    )


def _database_unavailable() -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
        detail="Database unavailable",
    )


@router.get("/garmin/connection")
def get_connection(manager: Manager) -> GarminConnectionResponse:
    try:
        return _response(manager.status())
    except DatabaseUnavailableError as error:
        raise _database_unavailable() from error


@router.put("/garmin/connection")
def put_connection(body: GarminKeyRequest, manager: Manager) -> GarminConnectionResponse:
    api_key = body.api_key.get_secret_value().strip()
    if not api_key:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="Paste the Personal API key.",
        )
    try:
        return _response(manager.connect(api_key, body.expires_on))
    except ExpiryDateInPastError as error:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="The expiry date is in the past.",
        ) from error
    except GarminKeyRejectedError as error:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=(
                f"Garmin rejected this key ({error.status_code}). "
                "Check that you copied all of it and that it is not expired."
            ),
        ) from error
    except GarminUnavailableError as error:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="Garmin is not reachable. Try again later.",
        ) from error
    except DatabaseUnavailableError as error:
        raise _database_unavailable() from error
