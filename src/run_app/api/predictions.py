from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel

from run_app.api.pace_zones import ResultResponse
from run_app.errors import DatabaseUnavailableError, InvalidEventError
from run_app.managers.predictions import PredictionManager
from run_app.pace_zones import PREDICTION_METHOD

router = APIRouter()


class PredictionBody(BaseModel):
    """The predicted range of an event in whole seconds, from `result` with `method`.

    `time_s` is the centre of the range, and `goal_s` a round goal time in it.
    """

    method: str
    distance_m: float
    time_s: float
    fast_s: int
    slow_s: int
    goal_s: int
    result: ResultResponse
    longest_run_m: float


def prediction_manager(request: Request) -> PredictionManager:
    manager = request.app.state.prediction_manager
    if not isinstance(manager, PredictionManager):
        msg = "PredictionManager is not configured"
        raise TypeError(msg)
    return manager


PredictionManagerDep = Annotated[PredictionManager, Depends(prediction_manager)]


@router.get("/predictions")
def get_prediction(distance_m: float, manager: PredictionManagerDep) -> PredictionBody | None:
    """The predicted range for an event distance. Null with no result or no baseline."""
    try:
        prediction = manager.predict(distance_m)
    except InvalidEventError as error:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=str(error)
        ) from error
    except DatabaseUnavailableError as error:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail="Database unavailable"
        ) from error
    if prediction is None:
        return None
    result = prediction.result
    return PredictionBody(
        method=PREDICTION_METHOD,
        distance_m=prediction.distance_m,
        time_s=prediction.time_s,
        fast_s=prediction.fast_s,
        slow_s=prediction.slow_s,
        goal_s=prediction.goal_s,
        result=ResultResponse(
            name=result.name,
            distance_m=result.distance_m,
            duration_s=result.duration_s,
            run_on=result.run_on,
            garmin_id=result.garmin_id,
        ),
        longest_run_m=prediction.longest_run_m,
    )
