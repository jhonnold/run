"""A Hevy account in memory that calls no one.

End-to-end runs use it in place of Hevy (`RUN_HEVY=fake`). A key that starts with `e2e-` is a
Hevy Pro user; any other key is rejected with 401. When it has a file, it writes its routines
there after each change, so that a test can read what the app sent.
"""

import json
from dataclasses import replace
from datetime import datetime
from pathlib import Path

from run_app.errors import HevyKeyRejectedError, HevyNotFoundError
from run_app.hevy import (
    CustomTemplate,
    DeletedWorkout,
    HevyFolder,
    HevyRoutine,
    HevyTemplate,
    HevyUser,
    HevyWorkout,
    RoutineDraft,
)

PRO_KEY_PREFIX = "e2e-"
BUILT_IN = (
    HevyTemplate("D04AC939", "Goblet Squat", custom=False),
    HevyTemplate("2B4B7310", "Romanian Deadlift (Dumbbell)", custom=False),
    HevyTemplate("392887AA", "Push Up", custom=False),
)


class FakeHevyApi:
    def __init__(self, file: Path | None = None) -> None:
        self._file = file
        self._templates = list(BUILT_IN)
        self._folders: list[HevyFolder] = []
        self._routines: list[HevyRoutine] = []
        self._exercises: dict[str, int] = {}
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
        self._exercises[routine.id] = len(draft.exercises)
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
        self._exercises[routine_id] = len(draft.exercises)
        self._write()

    def workout_events(
        self, api_key: str, since: datetime, page: int
    ) -> tuple[list[HevyWorkout | DeletedWorkout], int]:
        """No workouts yet."""
        self._check(api_key)
        del since, page
        return [], 1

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
                "exercises": self._exercises[routine.id],
            }
            for routine in self._routines
        ]
        self._file.write_text(json.dumps({"routines": routines}), encoding="utf-8")
