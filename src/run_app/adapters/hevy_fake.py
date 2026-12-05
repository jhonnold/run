"""A Hevy account in memory that calls no one.

End-to-end runs use it in place of Hevy (`RUN_HEVY=fake`). A key that starts with `e2e-` is a
Hevy Pro user; any other key is rejected with 401. When it has a file, it writes its routines
there after each change, and the number of updates of each by its id, so that a test can read
what the app sent. With `workouts_today`, the runner has done today's first routine: each read
of the workout events gives it as a Hevy workout from 18:00 to 18:40 local time, each set as
sent.
"""

import json
from collections.abc import Callable
from dataclasses import replace
from datetime import UTC, date, datetime, time, timedelta
from pathlib import Path

from run_app.adapters.hevy import parse_workout
from run_app.errors import HevyKeyRejectedError, HevyNotFoundError
from run_app.hevy import (
    FOLDER_TITLE,
    CustomTemplate,
    DeletedWorkout,
    HevyFolder,
    HevyRoutine,
    HevyTemplate,
    HevyUser,
    HevyWorkout,
    RoutineDraft,
    day_title,
    removed_title,
)

PRO_KEY_PREFIX = "e2e-"
BUILT_IN = (
    HevyTemplate("D04AC939", "Goblet Squat", custom=False),
    HevyTemplate("2B4B7310", "Romanian Deadlift (Dumbbell)", custom=False),
    HevyTemplate("392887AA", "Push Up", custom=False),
)


class FakeHevyApi:
    def __init__(
        self,
        file: Path | None = None,
        *,
        workouts_today: bool = False,
        today: Callable[[], date] = date.today,
    ) -> None:
        self._file = file
        self._workouts_today = workouts_today
        self._today = today
        self._templates = list(BUILT_IN)
        self._folders: list[HevyFolder] = []
        self._routines: list[HevyRoutine] = []
        self._drafts: dict[str, RoutineDraft] = {}
        self._updates: dict[str, int] = {}
        self._write()

    def user(self, api_key: str) -> HevyUser:
        self._check(api_key)
        return HevyUser("e2e-user", is_pro=True)

    def templates(self, api_key: str, page: int) -> tuple[list[HevyTemplate], int]:
        self._check(api_key)
        return (list(self._templates) if page == 1 else []), 1

    def create_template(self, api_key: str, template: CustomTemplate) -> str:
        self._check(api_key)
        template_id = str(len(self._templates) + 1)
        self._templates.append(HevyTemplate(template_id, template.title, custom=True))
        return template_id

    def folders(self, api_key: str, page: int) -> tuple[list[HevyFolder], int]:
        self._check(api_key)
        return (list(self._folders) if page == 1 else []), 1

    def create_folder(self, api_key: str, title: str) -> int:
        self._check(api_key)
        folder = HevyFolder(len(self._folders) + 1, title)
        self._folders.append(folder)
        return folder.id

    def routines(self, api_key: str, page: int) -> tuple[list[HevyRoutine], int]:
        self._check(api_key)
        return (list(self._routines) if page == 1 else []), 1

    def create_routine(self, api_key: str, draft: RoutineDraft) -> str:
        self._check(api_key)
        routine = HevyRoutine(f"r{len(self._routines) + 1}", draft.title, draft.folder_id)
        self._routines.append(routine)
        self._drafts[routine.id] = draft
        self._updates[routine.id] = 0
        self._write()
        return routine.id

    def update_routine(self, api_key: str, routine_id: str, draft: RoutineDraft) -> None:
        self._check(api_key)
        index = next((i for i, r in enumerate(self._routines) if r.id == routine_id), None)
        if index is None:
            raise HevyNotFoundError
        self._routines[index] = replace(
            self._routines[index], title=draft.title, folder_id=draft.folder_id
        )
        self._drafts[routine_id] = draft
        self._updates[routine_id] += 1
        self._write()

    def workout_events(
        self, api_key: str, since: datetime, page: int
    ) -> tuple[list[HevyWorkout | DeletedWorkout], int]:
        """With `workouts_today`, today's first routine done as sent; else nothing. One page."""
        self._check(api_key)
        del since
        day = self._today()
        if not self._workouts_today or page != 1:
            return [], 1
        first = f"{FOLDER_TITLE} · "
        done: list[HevyWorkout | DeletedWorkout] = [
            self._done(routine, day)
            for routine in self._routines
            if routine.title.startswith(first)
            and routine.title.endswith(f" · {day_title(day)}")
            and routine.title != removed_title(day)
        ]
        return done, 1

    def _done(self, routine: HevyRoutine, day: date) -> HevyWorkout:
        """The routine done as sent, read as the Hevy adapter reads a workout."""
        start = datetime.combine(day, time(18)).astimezone(UTC)
        end = start + timedelta(minutes=40)
        titles = {template.id: template.title for template in self._templates}
        exercises = [
            {
                "exercise_template_id": exercise.template_id,
                "title": titles.get(exercise.template_id, exercise.template_id),
                "sets": [
                    {
                        "type": "normal",
                        "reps": one.reps,
                        "duration_seconds": one.duration_s,
                        "weight_kg": one.weight_kg,
                    }
                    for one in exercise.sets
                ],
            }
            for exercise in self._drafts[routine.id].exercises
        ]
        workout = {
            "id": f"w-{routine.id}",
            "title": routine.title,
            "routine_id": routine.id,
            "start_time": start.isoformat(),
            "end_time": end.isoformat(),
            "updated_at": end.isoformat(),
            "exercises": exercises,
        }
        return parse_workout(json.dumps(workout))

    def _check(self, api_key: str) -> None:
        if not api_key.startswith(PRO_KEY_PREFIX):
            raise HevyKeyRejectedError(401)

    def _write(self) -> None:
        if self._file is None:
            return
        folders = {folder.id: folder.title for folder in self._folders}
        routines = [
            {
                "id": routine.id,
                "title": routine.title,
                "folder": folders.get(routine.folder_id) if routine.folder_id else None,
                "exercises": len(self._drafts[routine.id].exercises),
            }
            for routine in self._routines
        ]
        data = {"routines": routines, "updates": self._updates}
        self._file.write_text(json.dumps(data), encoding="utf-8")
