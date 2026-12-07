"""The Hevy API client. Every Hevy request and response shape is in this file.

The shapes come from Hevy's OpenAPI document (https://developers.hevy.com/openapi.json), read on
2026-12-04. No response has been recorded yet. ASSUMED, until checked with a real key:
- a wrong key gets a 4xx other than 429 (the document lists no 401);
- the integer id that a template create returns is the template's id, as a string;
- the routine create returns the routine, or a list that holds it;
- the routine update keeps the `rest_seconds` of each exercise, as the create does.

The workout events are ASSUMED too. Every Hevy name of a workout is an alias in the private
models `_Workout`, `_Exercise` and `_Set` below, so a wrong name is fixed in one place:
- `start_time`, `end_time` and `updated_at` are ISO times with an offset, in UTC (`Z`);
- `routine_id` names the routine that a workout was done from, else it is null;
- `exercise_template_id`, `title` and `sets` of each exercise, and `type`, `reps`,
  `duration_seconds` and `weight_kg` of each set; `weight_kg` is per implement, as the app sends
  (`hevy.set_load_kg` reads it, for the compare and the API alike);
- an edit in Hevy gives an `updated` event, a delete a `deleted` event with the workout's `id`;
  an event of another type fails the read, so a wrong name never reads as no workouts;
- `since` filters the events by the time of the event, from that time on; the time of an
  `updated` event is the workout's `updated_at` (`hevy.event_at`);
- the pages give the events newest first. A read with more pages than it takes relies on it to
  go on from its oldest pages; with times in another order it does not move its cursor.
"""

import json
import logging
from datetime import UTC, datetime

import requests
from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, ValidationError

from run_app.errors import (
    HevyKeyRejectedError,
    HevyNotFoundError,
    HevyNotProError,
    HevyRateLimitedError,
    HevyRequestRejectedError,
    HevyUnavailableError,
    HevyUnknownEventError,
    HevyUnreachableError,
)
from run_app.hevy import (
    CustomTemplate,
    DeletedWorkout,
    DoneExercise,
    DoneSet,
    HevyFolder,
    HevyRoutine,
    HevyTemplate,
    HevyUser,
    HevyWorkout,
    RoutineDraft,
)

logger = logging.getLogger(__name__)

BASE_URL = "https://api.hevyapp.com"
TIMEOUT_S = 30
ROUTINES_PAGE_SIZE = 10
"""The most routines or routine folders that Hevy gives on one page."""
TEMPLATES_PAGE_SIZE = 100
WORKOUT_EVENTS_PAGE_SIZE = 10
"""The most workout events that Hevy gives on one page."""
LIMIT_ERRORS = ("routine-limit-exceeded", "exceeds-custom-exercise-limit")
"""The errors of a 403 that refuse one request over an account limit, not the key."""
_REDIRECT = 300
_BAD_REQUEST = 400
_TOO_MANY = 429
_NOT_FOUND = 404
_FORBIDDEN = 403
_UNAUTHORIZED = 401
_SERVER_ERROR = 500


class _User(BaseModel):
    id: int | str
    is_pro: bool


class _UserInfo(BaseModel):
    data: _User


class _Template(BaseModel):
    id: str
    title: str
    is_custom: bool


class _TemplatePage(BaseModel):
    page_count: int
    exercise_templates: list[_Template]


class _TemplateCreated(BaseModel):
    id: int | str


class _Folder(BaseModel):
    id: int
    title: str


class _FolderPage(BaseModel):
    page_count: int
    routine_folders: list[_Folder]


class _Routine(BaseModel):
    id: str
    title: str
    folder_id: int | None


class _RoutinePage(BaseModel):
    page_count: int
    routines: list[_Routine]


class _RoutineCreated(BaseModel):
    routine: _Routine | list[_Routine]


class _Error(BaseModel):
    error: str


class _Set(BaseModel):
    """`extra="allow"` here and in `_Exercise` and `_Workout` keeps the fields that the app does
    not read, such as `rpe` and `notes`, in the kept body."""

    model_config = ConfigDict(extra="allow")

    kind: str = Field(alias="type")
    reps: int | None = None
    duration_s: int | None = Field(default=None, alias="duration_seconds")
    weight_kg: float | None = None


class _Exercise(BaseModel):
    model_config = ConfigDict(extra="allow")

    template_id: str = Field(alias="exercise_template_id")
    title: str
    sets: list[_Set]


class _Workout(BaseModel):
    """The one place for the ASSUMED names of a Hevy workout. The app keeps a workout as this
    model writes it, so `parse_workout` reads it back with the same names."""

    model_config = ConfigDict(extra="allow")

    id: str
    title: str
    routine_id: str | None = None
    started_at: AwareDatetime = Field(alias="start_time")
    ended_at: AwareDatetime = Field(alias="end_time")
    updated_at: AwareDatetime
    exercises: list[_Exercise]


class _Event(BaseModel):
    """An `updated` event holds the workout, a `deleted` one its id. Another type fails."""

    type: str
    workout: _Workout | None = None
    id: str | None = None
    deleted_at: AwareDatetime | None = None


class _EventPage(BaseModel):
    page_count: int
    events: list[_Event]


def _routine(routine: _Routine) -> HevyRoutine:
    return HevyRoutine(routine.id, routine.title, routine.folder_id)


def _utc(moment: datetime) -> datetime:
    return moment.astimezone(UTC)


def _workout(workout: _Workout) -> HevyWorkout:
    exercises = tuple(
        DoneExercise(
            e.template_id,
            e.title,
            tuple(DoneSet(s.kind, s.reps, s.duration_s, s.weight_kg) for s in e.sets),
        )
        for e in workout.exercises
    )
    return HevyWorkout(
        workout.id,
        workout.title,
        workout.routine_id,
        _utc(workout.started_at),
        _utc(workout.ended_at),
        _utc(workout.updated_at),
        exercises,
        body=workout.model_dump_json(by_alias=True),
    )


def _warn_if_empty(workout: HevyWorkout) -> None:
    sets = [one for exercise in workout.exercises for one in exercise.sets]
    if sets and all(s.reps is None and s.duration_s is None and s.weight_kg is None for s in sets):
        logger.warning("Hevy workout %s has no reps, seconds or weight in any set", workout.id)


def parse_workout(body: str) -> HevyWorkout:
    """The workout of a body that `HevyWorkout.body` holds. A body of another shape raises
    HevyUnavailableError."""
    try:
        return _workout(_Workout.model_validate_json(body))
    except ValidationError as error:
        raise HevyUnavailableError from error


def _body(draft: RoutineDraft) -> dict[str, object]:
    """The routine as Hevy's POST and PUT take it. Every set is a normal set. A set has no
    `rep_range`: Hevy's PUT refuses a null one. `rest_seconds` is the rest timer between the sets
    of an exercise."""
    exercises = [
        {
            "exercise_template_id": exercise.template_id,
            "superset_id": None,
            "rest_seconds": exercise.rest_s,
            "notes": None,
            "sets": [
                {
                    "type": "normal",
                    "weight_kg": one.weight_kg,
                    "reps": one.reps,
                    "distance_meters": None,
                    "duration_seconds": one.duration_s,
                    "custom_metric": None,
                }
                for one in exercise.sets
            ],
        }
        for exercise in draft.exercises
    ]
    return {
        "routine": {
            "title": draft.title,
            "folder_id": draft.folder_id,
            "notes": draft.notes,
            "exercises": exercises,
        }
    }


def _error_text(response: requests.Response) -> str:
    try:
        return _Error.model_validate_json(response.content).error[:2000]
    except ValidationError:
        return ""


def _domain_error(response: requests.Response) -> Exception:
    """Translate a failed response into a domain error. It never holds the key or the body."""
    status = response.status_code
    if status == _TOO_MANY:
        return HevyRateLimitedError()
    if not _BAD_REQUEST <= status < _SERVER_ERROR:
        return HevyUnavailableError()  # a redirect or a server error
    error = _error_text(response)
    logger.warning("Hevy answered %s: %s", status, error)
    if status == _NOT_FOUND:
        return HevyNotFoundError()
    if status == _FORBIDDEN and error in LIMIT_ERRORS:
        return HevyRequestRejectedError(status)
    if status in {_UNAUTHORIZED, _FORBIDDEN}:
        return HevyKeyRejectedError(status)
    return HevyRequestRejectedError(status)


def _parse[T: BaseModel](model: type[T], response: requests.Response) -> T:
    """Read the body, or fail closed: a body of another shape means Hevy is not usable now."""
    try:
        return model.model_validate_json(response.content)
    except ValidationError as error:
        raise HevyUnavailableError from error


class HevyApi:
    """Call Hevy with the runner's API key, which goes only in the `api-key` header."""

    def __init__(self, session: requests.Session | None = None) -> None:
        self._session = session or requests.Session()

    def _send(
        self,
        method: str,
        path: str,
        api_key: str,
        *,
        params: dict[str, int | str] | None = None,
        body: dict[str, object] | None = None,
    ) -> requests.Response:
        try:
            response = self._session.request(
                method,
                f"{BASE_URL}{path}",
                headers={"api-key": api_key, "content-type": "application/json"},
                params=params,
                data=None if body is None else json.dumps(body),
                timeout=TIMEOUT_S,
                allow_redirects=False,
            )
        except (requests.exceptions.InvalidHeader, UnicodeError):
            raise HevyUnavailableError from None  # their message holds the key
        except (requests.Timeout, requests.ConnectionError) as error:
            raise HevyUnreachableError from error
        except requests.RequestException as error:
            raise HevyUnavailableError from error
        if response.status_code >= _REDIRECT:
            raise _domain_error(response)
        return response

    def user(self, api_key: str) -> HevyUser:
        """The user of the key. A key of an account with no Hevy Pro raises HevyNotProError."""
        try:
            info = _parse(_UserInfo, self._send("GET", "/v1/user/info", api_key))
        except HevyNotFoundError as error:
            raise HevyKeyRejectedError(_NOT_FOUND) from error
        except HevyRequestRejectedError as error:
            raise HevyKeyRejectedError(error.status_code) from error
        if not info.data.is_pro:
            raise HevyNotProError
        return HevyUser(str(info.data.id), is_pro=True)

    def templates(self, api_key: str, page: int) -> tuple[list[HevyTemplate], int]:
        """One page of the built-in and custom exercise templates, and the number of pages."""
        params: dict[str, int | str] = {"page": page, "pageSize": TEMPLATES_PAGE_SIZE}
        found = _parse(
            _TemplatePage, self._send("GET", "/v1/exercise_templates", api_key, params=params)
        )
        templates = [HevyTemplate(t.id, t.title, t.is_custom) for t in found.exercise_templates]
        return templates, found.page_count

    def create_template(self, api_key: str, template: CustomTemplate) -> str:
        body: dict[str, object] = {
            "exercise": {
                "title": template.title,
                "exercise_type": template.exercise_type,
                "equipment_category": template.equipment,
                "muscle_group": template.muscle_group,
                "other_muscles": [],
            }
        }
        response = self._send("POST", "/v1/exercise_templates", api_key, body=body)
        return str(_parse(_TemplateCreated, response).id)

    def folders(self, api_key: str, page: int) -> tuple[list[HevyFolder], int]:
        params: dict[str, int | str] = {"page": page, "pageSize": ROUTINES_PAGE_SIZE}
        found = _parse(
            _FolderPage, self._send("GET", "/v1/routine_folders", api_key, params=params)
        )
        return [HevyFolder(f.id, f.title) for f in found.routine_folders], found.page_count

    def create_folder(self, api_key: str, title: str) -> int:
        body: dict[str, object] = {"routine_folder": {"title": title}}
        return _parse(_Folder, self._send("POST", "/v1/routine_folders", api_key, body=body)).id

    def routines(self, api_key: str, page: int) -> tuple[list[HevyRoutine], int]:
        params: dict[str, int | str] = {"page": page, "pageSize": ROUTINES_PAGE_SIZE}
        found = _parse(_RoutinePage, self._send("GET", "/v1/routines", api_key, params=params))
        return [_routine(r) for r in found.routines], found.page_count

    def create_routine(self, api_key: str, draft: RoutineDraft) -> str:
        response = self._send("POST", "/v1/routines", api_key, body=_body(draft))
        created = _parse(_RoutineCreated, response).routine
        if isinstance(created, list):
            if not created:
                raise HevyUnavailableError
            return created[0].id
        return created.id

    def update_routine(self, api_key: str, routine_id: str, draft: RoutineDraft) -> None:
        """Replace the routine. A routine that is gone from the account raises HevyNotFoundError."""
        self._send("PUT", f"/v1/routines/{routine_id}", api_key, body=_body(draft))

    def workout_events(
        self, api_key: str, since: datetime, page: int
    ) -> tuple[list[HevyWorkout | DeletedWorkout], int]:
        """One page of the workouts that changed or were deleted since the time, newest first,
        and the number of pages. An event of another type raises HevyUnknownEventError, and an
        event of a known type that does not read HevyUnavailableError: the whole page fails
        closed. A workout whose sets all lack reps, seconds and weight is logged by its id, as a
        sign of a renamed field."""
        params: dict[str, int | str] = {
            "page": page,
            "pageSize": WORKOUT_EVENTS_PAGE_SIZE,
            "since": _utc(since).strftime("%Y-%m-%dT%H:%M:%SZ"),
        }
        found = _parse(_EventPage, self._send("GET", "/v1/workouts/events", api_key, params=params))
        items: list[HevyWorkout | DeletedWorkout] = []
        for event in found.events:
            if event.type == "updated":
                if event.workout is None:
                    raise HevyUnavailableError
                workout = _workout(event.workout)
                _warn_if_empty(workout)
                items.append(workout)
            elif event.type == "deleted":
                if event.id is None:
                    raise HevyUnavailableError
                deleted_at = None if event.deleted_at is None else _utc(event.deleted_at)
                items.append(DeletedWorkout(event.id, deleted_at))
            else:
                raise HevyUnknownEventError(event.type[:40])
        return items, found.page_count
