import io
import json
import logging
import traceback
from dataclasses import replace
from datetime import UTC, date, datetime, time, timedelta, timezone
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import pytest
import requests
from requests.adapters import BaseAdapter

from run_app.adapters.hevy import HevyApi, parse_workout
from run_app.adapters.hevy_fake import FakeHevyApi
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
    RoutineExercise,
    RoutineSet,
    removed_title,
)

FIXTURES = Path(__file__).parent / "fixtures" / "hevy"
KEY = "secret-hevy-key"
DRAFT = RoutineDraft(
    "RUN · Lift A · Tue Dec 8",
    "Planned by run.",
    42,
    (
        RoutineExercise("3BC06AD3", (RoutineSet(8, None, 22.68),)),
        RoutineExercise("99", (RoutineSet(None, 30, None),)),
    ),
)

type Reply = tuple[int, str] | Exception


def fixture(name: str) -> str:
    return (FIXTURES / f"{name}.openapi.json").read_text()


class RouteTransport(BaseAdapter):
    """Answer each request by its method and path, and record it."""

    def __init__(self, routes: dict[tuple[str, str], Reply]) -> None:
        super().__init__()
        self._routes = routes
        self.requests: list[requests.PreparedRequest] = []
        self.timeouts: list[object] = []

    def send(
        self, request: requests.PreparedRequest, *_args: object, **kwargs: object
    ) -> requests.Response:
        self.requests.append(request)
        self.timeouts.append(kwargs.get("timeout"))
        reply = self._routes[(str(request.method), urlsplit(str(request.url)).path)]
        if isinstance(reply, Exception):
            raise reply
        response = requests.Response()
        response.status_code, body = reply
        response.raw = io.BytesIO(body.encode())
        if 300 <= response.status_code < 400:
            response.headers["location"] = "https://elsewhere.example/v1/user/info"
        response.url = str(request.url)
        response.request = request
        return response

    def close(self) -> None:
        pass


def api_with(transport: RouteTransport) -> HevyApi:
    session = requests.Session()
    session.mount("https://", transport)
    return HevyApi(session)


def test_the_key_check_sends_the_key_in_the_header_and_reads_the_user() -> None:
    transport = RouteTransport({("GET", "/v1/user/info"): (200, fixture("user_info"))})

    user = api_with(transport).user(KEY)

    assert user == HevyUser("b459cba5-cd6d-463c-abd6-54f8eafcadcb", is_pro=True)
    (request,) = transport.requests
    assert request.url == "https://api.hevyapp.com/v1/user/info"
    assert request.headers["api-key"] == KEY
    assert transport.timeouts == [30]


@pytest.mark.parametrize(
    ("reply", "error"),
    [
        ((401, '{"error": "Unauthorized"}'), HevyKeyRejectedError),
        ((403, '{"error": "Forbidden"}'), HevyKeyRejectedError),
        ((404, '{"error": "User not found"}'), HevyKeyRejectedError),
        ((400, '{"error": "Bad request"}'), HevyKeyRejectedError),
        ((429, ""), HevyRateLimitedError),
        ((503, "Service unavailable"), HevyUnavailableError),
        (requests.ConnectionError("no route"), HevyUnreachableError),
        (requests.Timeout("too slow"), HevyUnreachableError),
        ((200, '{"user": "other shape"}'), HevyUnavailableError),
        ((200, '{"data": {"id": "u1", "is_pro": false}}'), HevyNotProError),
    ],
)
def test_a_key_check_that_fails_raises_a_domain_error(
    reply: Reply, error: type[Exception], caplog: pytest.LogCaptureFixture
) -> None:
    transport = RouteTransport({("GET", "/v1/user/info"): reply})

    with caplog.at_level(logging.DEBUG), pytest.raises(error) as raised:
        api_with(transport).user(KEY)

    assert type(raised.value) is error  # only a timeout or no connection ends a send run
    assert KEY not in str(raised.value)
    assert KEY not in caplog.text


def test_a_key_hevy_cannot_take_in_a_header_is_not_in_the_error() -> None:
    key = "secret\nhevy-key"
    transport = RouteTransport({("GET", "/v1/user/info"): (200, fixture("user_info"))})

    with pytest.raises(HevyUnavailableError) as raised:
        api_with(transport).user(key)

    assert raised.value.__cause__ is None
    assert "secret" not in repr(raised.value)
    assert "secret" not in "".join(traceback.format_exception(raised.value))


def test_a_redirect_is_not_followed_so_the_key_stays_with_hevy() -> None:
    transport = RouteTransport({("GET", "/v1/user/info"): (302, fixture("user_info"))})

    with pytest.raises(HevyUnavailableError):
        api_with(transport).user(KEY)

    assert len(transport.requests) == 1


def test_a_rejected_key_carries_its_status_and_logs_hevys_error(
    caplog: pytest.LogCaptureFixture,
) -> None:
    transport = RouteTransport({("GET", "/v1/user/info"): (401, '{"error": "bad key"}')})

    with pytest.raises(HevyKeyRejectedError) as raised:
        api_with(transport).user(KEY)

    assert raised.value.status_code == 401
    assert "Hevy answered 401: bad key" in caplog.text


def _body(request: requests.PreparedRequest) -> object:
    assert isinstance(request.body, str)
    return json.loads(request.body)


def test_every_routine_call_sends_the_key_in_the_header_and_reads_its_answer() -> None:
    transport = RouteTransport(
        {
            ("GET", "/v1/exercise_templates"): (200, fixture("exercise_templates_page1")),
            ("POST", "/v1/exercise_templates"): (200, fixture("template_created")),
            ("GET", "/v1/routine_folders"): (200, fixture("routine_folders")),
            ("POST", "/v1/routine_folders"): (201, fixture("folder_created")),
            ("GET", "/v1/routines"): (200, fixture("routines_page1")),
            ("POST", "/v1/routines"): (201, fixture("routine_created")),
            ("PUT", "/v1/routines/r1"): (200, fixture("routine_created")),
        }
    )
    api = api_with(transport)
    plank = CustomTemplate("Copenhagen plank", "duration", "none", "abdominals")

    assert api.templates(KEY, 1) == (
        [
            HevyTemplate("D04AC939", "Squat (Barbell)", custom=False),
            HevyTemplate("3BC06AD3", "Goblet Squat", custom=False),
            HevyTemplate("99", "Copenhagen plank", custom=True),
        ],
        2,
    )
    assert api.create_template(KEY, plank) == "123"
    assert api.folders(KEY, 1) == ([HevyFolder(42, "RUN")], 1)
    assert api.create_folder(KEY, "RUN") == 43
    assert api.routines(KEY, 2) == (
        [
            HevyRoutine("b459cba5-cd6d-463c-abd6-54f8eafcadcb", "RUN · Lift A · Tue Dec 8", 42),
            HevyRoutine("0c8b2d4e-1111-4a2b-9c3d-123456789abc", "Push day", None),
        ],
        3,
    )
    assert api.create_routine(KEY, DRAFT) == "b459cba5-cd6d-463c-abd6-54f8eafcadcb"
    api.update_routine(KEY, "r1", DRAFT)

    assert len(transport.requests) == 7
    for request in transport.requests:
        assert request.headers["api-key"] == KEY
        assert KEY not in str(request.url)
    templates, routines = transport.requests[0], transport.requests[4]
    assert urlsplit(str(templates.url)).query == "page=1&pageSize=100"
    assert urlsplit(str(routines.url)).query == "page=2&pageSize=10"
    assert _body(transport.requests[1]) == {
        "exercise": {
            "title": "Copenhagen plank",
            "exercise_type": "duration",
            "equipment_category": "none",
            "muscle_group": "abdominals",
            "other_muscles": [],
        }
    }
    assert _body(transport.requests[3]) == {"routine_folder": {"title": "RUN"}}


def test_a_routine_is_sent_in_the_documented_shape() -> None:
    transport = RouteTransport({("POST", "/v1/routines"): (201, fixture("routine_created"))})

    api_with(transport).create_routine(KEY, DRAFT)

    def a_set(weight: float | None, reps: int | None, seconds: int | None) -> dict[str, object]:
        return {
            "type": "normal",
            "weight_kg": weight,
            "reps": reps,
            "distance_meters": None,
            "duration_seconds": seconds,
            "custom_metric": None,
            "rep_range": None,
        }

    def an_exercise(template_id: str, one: dict[str, object]) -> dict[str, object]:
        return {
            "exercise_template_id": template_id,
            "superset_id": None,
            "rest_seconds": None,
            "notes": None,
            "sets": [one],
        }

    assert _body(transport.requests[0]) == {
        "routine": {
            "title": "RUN · Lift A · Tue Dec 8",
            "folder_id": 42,
            "notes": "Planned by run.",
            "exercises": [
                an_exercise("3BC06AD3", a_set(22.68, 8, None)),
                an_exercise("99", a_set(None, None, 30)),
            ],
        }
    }


def test_a_created_routine_in_a_list_gives_its_id() -> None:
    created = json.loads(fixture("routine_created"))
    body = json.dumps({"routine": [created["routine"]]})
    transport = RouteTransport({("POST", "/v1/routines"): (201, body)})

    empty = RouteTransport({("POST", "/v1/routines"): (201, '{"routine": []}')})

    assert api_with(transport).create_routine(KEY, DRAFT) == created["routine"]["id"]
    with pytest.raises(HevyUnavailableError):
        api_with(empty).create_routine(KEY, DRAFT)


@pytest.mark.parametrize(
    ("reply", "error"),
    [
        ((404, '{"error": "Routine doesn\'t exist"}'), HevyNotFoundError),
        ((400, '{"error": "Invalid exercise template id"}'), HevyRequestRejectedError),
        ((403, fixture("limit_exceeded")), HevyRequestRejectedError),
        ((429, ""), HevyRateLimitedError),
        ((502, ""), HevyUnavailableError),
    ],
)
def test_a_routine_update_that_fails_raises_a_domain_error(
    reply: Reply, error: type[Exception], caplog: pytest.LogCaptureFixture
) -> None:
    transport = RouteTransport({("PUT", "/v1/routines/r1"): reply})

    with caplog.at_level(logging.DEBUG), pytest.raises(error) as raised:
        api_with(transport).update_routine(KEY, "r1", DRAFT)

    assert KEY not in str(raised.value)
    assert KEY not in caplog.text


def test_a_refused_routine_carries_its_status_and_logs_hevys_error(
    caplog: pytest.LogCaptureFixture,
) -> None:
    transport = RouteTransport({("POST", "/v1/routines"): (400, '{"error": "bad set"}')})

    with pytest.raises(HevyRequestRejectedError) as raised:
        api_with(transport).create_routine(KEY, DRAFT)

    assert raised.value.status_code == 400
    assert "Hevy answered 400: bad set" in caplog.text


def test_a_template_page_of_another_shape_is_unavailable() -> None:
    transport = RouteTransport({("GET", "/v1/exercise_templates"): (200, '{"page": 1}')})

    with pytest.raises(HevyUnavailableError):
        api_with(transport).templates(KEY, 1)


def test_the_fake_hevy_takes_only_e2e_keys_and_writes_its_routines(tmp_path: Path) -> None:
    file = tmp_path / "hevy.json"
    file.write_text("stale", encoding="utf-8")
    fake = FakeHevyApi(file)
    assert json.loads(file.read_text(encoding="utf-8")) == {"routines": [], "updates": {}}

    with pytest.raises(HevyKeyRejectedError):
        fake.user("wrong-key")
    assert fake.user("e2e-key").is_pro
    folder = fake.create_folder("e2e-key", "RUN")
    routine_id = fake.create_routine("e2e-key", replace(DRAFT, folder_id=folder))
    fake.update_routine("e2e-key", routine_id, replace(DRAFT, title="RUN · new", folder_id=folder))

    assert json.loads(file.read_text(encoding="utf-8")) == {
        "routines": [{"id": routine_id, "title": "RUN · new", "folder": "RUN", "exercises": 2}],
        "updates": {routine_id: 1},
    }
    with pytest.raises(HevyNotFoundError):
        fake.update_routine("e2e-key", "gone", DRAFT)
    assert fake.workout_events("e2e-key", datetime(2026, 12, 1, tzinfo=UTC), 1) == ([], 1)


def test_the_fake_hevy_gives_todays_first_routine_done_as_sent() -> None:
    today = date(2026, 12, 8)
    fake = FakeHevyApi(workouts_today=True, today=lambda: today)
    first = fake.create_routine("e2e-key", DRAFT)
    for title in ("RUN · Lift B · Tue Dec 8 (2)", "RUN · Lift A · Wed Dec 9", removed_title(today)):
        fake.create_routine("e2e-key", replace(DRAFT, title=title))

    items, pages = fake.workout_events("e2e-key", datetime(2026, 12, 1, tzinfo=UTC), 1)

    assert pages == 1
    [workout] = items
    assert isinstance(workout, HevyWorkout)
    start = datetime.combine(today, time(18)).astimezone(UTC)
    assert (workout.id, workout.routine_id, workout.title) == (f"w-{first}", first, DRAFT.title)
    assert (workout.started_at, workout.ended_at) == (start, start + timedelta(minutes=40))
    assert [(e.template_id, e.sets) for e in workout.exercises] == [
        ("3BC06AD3", (DoneSet("normal", 8, None, 22.68),)),
        ("99", (DoneSet("normal", None, 30, None),)),
    ]
    assert fake.workout_events("e2e-key", start, 2) == ([], 1)


SINCE = datetime(2026, 12, 7, 6, tzinfo=timezone(timedelta(hours=-6)))
EVENTS = ("GET", "/v1/workouts/events")


def test_the_workout_events_are_read_with_the_key_in_the_header_since_a_utc_time() -> None:
    """The page is synthetic, from the OpenAPI document: its names are ASSUMED."""
    transport = RouteTransport({EVENTS: (200, fixture("workout_events_page1"))})

    items, page_count = api_with(transport).workout_events(KEY, SINCE, 2)

    (request,) = transport.requests
    assert request.headers["api-key"] == KEY
    assert KEY not in str(request.url)
    assert parse_qs(urlsplit(str(request.url)).query) == {
        "page": ["2"],
        "pageSize": ["10"],
        "since": ["2026-12-07T12:00:00Z"],
    }
    assert page_count == 2
    workout, deleted = items
    assert isinstance(workout, HevyWorkout)
    assert workout == HevyWorkout(
        "b459cba5-cd6d-463c-abd6-54f8eafcadcb",
        "RUN · Lift A · Tue Dec 8",
        "0c8b2d4e-1111-4a2b-9c3d-123456789abc",
        datetime(2026, 12, 9, 0, 30, tzinfo=UTC),
        datetime(2026, 12, 9, 1, 12, tzinfo=UTC),
        datetime(2026, 12, 9, 1, 13, 5, tzinfo=UTC),
        (
            DoneExercise(
                "D04AC939",
                "Goblet Squat",
                (
                    DoneSet("warmup", 10, None, 9.07),
                    DoneSet("normal", 8, None, 22.68),
                    DoneSet("failure", 7, None, 22.68),
                ),
            ),
            DoneExercise("99", "Side Plank", (DoneSet("normal", None, 30, None),)),
        ),
        body=workout.body,
    )
    assert deleted == DeletedWorkout(
        "efe6801c-4aee-4959-bcdd-fca3f272821b", datetime(2026, 12, 8, 12, tzinfo=UTC)
    )


def test_a_kept_workout_body_reads_back_and_another_body_is_unavailable() -> None:
    transport = RouteTransport({EVENTS: (200, fixture("workout_events_page1"))})
    workout = api_with(transport).workout_events(KEY, SINCE, 1)[0][0]
    assert isinstance(workout, HevyWorkout)

    assert parse_workout(workout.body) == workout
    kept = json.loads(parse_workout(workout.body).body)  # the fields the app does not read too
    assert kept["created_at"] == "2026-12-09T01:13:05Z"
    assert kept["exercises"][0]["sets"][1]["rpe"] == 8
    assert kept["exercises"][1]["notes"] == "Left side first"
    with pytest.raises(HevyUnavailableError):
        parse_workout('{"id": "w1"}')


def _page(*events: object) -> str:
    return json.dumps({"page": 1, "page_count": 1, "events": list(events)})


_WORKOUT = json.loads(fixture("workout_events_page1"))["events"][0]["workout"]
_NAIVE = _WORKOUT | {"start_time": "2026-12-08T18:00:00"}


@pytest.mark.parametrize(
    ("reply", "error"),
    [
        ((401, '{"error": "Unauthorized"}'), HevyKeyRejectedError),
        ((429, ""), HevyRateLimitedError),
        ((500, ""), HevyUnavailableError),
        (requests.ConnectionError("no route"), HevyUnavailableError),
        ((200, '{"workouts": []}'), HevyUnavailableError),
        ((200, '{"page_count": 1, "workouts": []}'), HevyUnavailableError),
        ((200, _page({"type": "updated"})), HevyUnavailableError),
        ((200, _page({"type": "deleted"})), HevyUnavailableError),
        ((200, _page({"type": "updated", "workout": {"id": "w1"}})), HevyUnavailableError),
        ((200, _page({"type": "updated", "workout": _NAIVE})), HevyUnavailableError),
        ((200, _page({"type": "workout_updated", "workout": _WORKOUT})), HevyUnknownEventError),
    ],
)
def test_a_workout_read_that_fails_raises_a_domain_error_and_never_gives_no_workouts(
    reply: Reply, error: type[Exception], caplog: pytest.LogCaptureFixture
) -> None:
    """An outage, a rejected key, a rate limit or a body of another shape is an error, never an
    empty page. A time with no offset is another shape."""
    transport = RouteTransport({EVENTS: reply})

    with caplog.at_level(logging.DEBUG), pytest.raises(error) as raised:
        api_with(transport).workout_events(KEY, SINCE, 1)

    assert KEY not in str(raised.value)
    assert KEY not in caplog.text


def test_an_event_of_an_unknown_type_names_it_and_a_workout_of_empty_sets_is_logged_by_its_id(
    caplog: pytest.LogCaptureFixture,
) -> None:
    unknown = RouteTransport({EVENTS: (200, _page({"type": "archived", "id": "w9"}))})
    empty_set = {"type": "normal", "repetitions": 8, "kilograms": 22.68}
    renamed = _WORKOUT | {"exercises": [_WORKOUT["exercises"][0] | {"sets": [empty_set]}]}
    empty = RouteTransport({EVENTS: (200, _page({"type": "updated", "workout": renamed}))})

    with pytest.raises(HevyUnknownEventError) as raised:
        api_with(unknown).workout_events(KEY, SINCE, 1)
    with caplog.at_level(logging.WARNING):
        api_with(empty).workout_events(KEY, SINCE, 1)
        api_with(RouteTransport({EVENTS: (200, fixture("workout_events_page1"))})).workout_events(
            KEY, SINCE, 1
        )

    assert raised.value.event_type == "archived"
    assert [r.getMessage() for r in caplog.records] == [
        f"Hevy workout {_WORKOUT['id']} has no reps, seconds or weight in any set"
    ]
