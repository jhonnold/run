import threading
from collections.abc import Callable
from dataclasses import replace
from datetime import date, timedelta

import pytest
from sqlalchemy import Engine

from run_app.adapters.db import SqlPlanBuildStore, SqlPlanStore
from run_app.adapters.hevy_db import SqlHevyStore
from run_app.errors import (
    HevyBusyError,
    HevyKeyRejectedError,
    HevyNotFoundError,
    HevyRateLimitedError,
    HevyRequestRejectedError,
    HevyUnavailableError,
    HevyUnreachableError,
)
from run_app.hevy import (
    FOLDER_TITLE,
    HEVY_TITLES,
    REMOVED_NOTE,
    HevyFolder,
    HevyRoutine,
    HevyTemplate,
    HevyUser,
    RoutineDraft,
    RoutineRecord,
    RoutineSlot,
    RoutineState,
    StoredHevyKey,
    custom_template,
)
from run_app.managers.hevy import (
    BUDGET_WINDOW,
    RECOVERY_PAGES,
    RETRY,
    TOO_MANY_ROUTINES,
    UNREACHABLE,
    WAIT_S,
    HevyManager,
)
from run_app.models import (
    DEFAULT_REST_S,
    BuildState,
    EquipmentProfile,
    ExerciseKey,
    HandMark,
    LiftExercise,
    LiftingSession,
    Plan,
    SessionState,
)
from tests.fakes import FakeClock, FakeHevyClient
from tests.plans import HALF, MILE_M, STARTS_ON, day, design_plan, lift

KEY = StoredHevyKey("secret-hevy-key", "u1")
TODAY = date(2026, 12, 8)
_X = ExerciseKey
LIFTS = (
    lift(day(1, 0), "Legs + core", [(_X.GOBLET_SQUAT, 3, 8, 25)]),
    lift(day(1, 4), "Light legs", [(_X.REVERSE_LUNGE, 3, 10, 0), (_X.SIDE_PLANK, 2, 30, 0)]),
    lift(day(2, 0), "Legs + core", [(_X.GOBLET_SQUAT, 3, 8, 25)]),
    lift(day(2, 4), "Upper", [(_X.DUMBBELL_ROW, 2, 10, 20)]),
)
"""The first lift is before TODAY."""
FUTURE = [RoutineSlot(day(1, 4), 0), RoutineSlot(day(2, 0), 0), RoutineSlot(day(2, 4), 0)]


@pytest.fixture
def store(migrated_engine: Engine) -> SqlHevyStore:
    store = SqlHevyStore(migrated_engine)
    store.save_key(KEY, FakeClock.START)
    return store


def manager_with(engine: Engine, hevy: FakeHevyClient, clock: FakeClock) -> HevyManager:
    return HevyManager(
        hevy, SqlHevyStore(engine), SqlPlanStore(engine), today=lambda: TODAY, now=clock.now
    )


def approved(engine: Engine, lifts: tuple[LiftingSession, ...] = LIFTS) -> Plan:
    """A new active plan with the lifts, as a build makes it. Its sessions have new ids."""
    builds, plans = SqlPlanBuildStore(engine), SqlPlanStore(engine)
    build = builds.start(HALF, FakeClock.START)
    builds.finish(build.id, BuildState.READY, FakeClock.START)
    proposal = replace(design_plan(), lifts=lifts)
    pending = plans.add_pending(build.id, proposal, STARTS_ON, 24 * MILE_M, FakeClock.START)
    return plans.approve(pending.id, FakeClock.START)


@pytest.fixture
def hevy() -> FakeHevyClient:
    """Hevy with the folder of the app and a built-in template for every exercise."""
    hevy = FakeHevyClient()
    hevy.known_folders = [HevyFolder(9, FOLDER_TITLE)]
    hevy.known_templates = [
        HevyTemplate(f"h-{key.value}", title, custom=False) for key, title in HEVY_TITLES.items()
    ]
    return hevy


def _sends(hevy: FakeHevyClient) -> list[tuple[str, tuple[object, ...]]]:
    return [call for call in hevy.calls if call[0] in {"create_routine", "update_routine"}]


def _calls(hevy: FakeHevyClient, method: str) -> list[tuple[object, ...]]:
    return [args for name, args in hevy.calls if name == method]


def test_a_built_in_template_is_found_by_its_title_ignoring_case(
    migrated_engine: Engine, store: SqlHevyStore
) -> None:
    hevy = FakeHevyClient()
    hevy.known_templates = [
        HevyTemplate("A1", "Goblet Squat", custom=True),
        HevyTemplate("B2", "goblet squat", custom=False),
    ]

    failures = manager_with(migrated_engine, hevy, FakeClock()).ensure_templates(
        KEY, [_X.GOBLET_SQUAT]
    )

    assert failures == {}
    assert hevy.calls == [("templates", (KEY.api_key, 1))]
    assert store.templates() == {_X.GOBLET_SQUAT: HevyTemplate("B2", "goblet squat", custom=False)}


def test_a_custom_template_with_the_catalog_name_is_reused(
    migrated_engine: Engine, store: SqlHevyStore
) -> None:
    hevy = FakeHevyClient()
    hevy.known_templates = [HevyTemplate("C3", "Copenhagen plank", custom=True)]

    manager_with(migrated_engine, hevy, FakeClock()).ensure_templates(KEY, [_X.COPENHAGEN_PLANK])

    assert _calls(hevy, "create_template") == []
    assert store.templates()[_X.COPENHAGEN_PLANK].id == "C3"


def test_an_exercise_hevy_has_no_template_for_gets_one_custom_template_once(
    migrated_engine: Engine, store: SqlHevyStore
) -> None:
    hevy = FakeHevyClient()
    manager = manager_with(migrated_engine, hevy, FakeClock())

    manager.ensure_templates(KEY, [_X.SUITCASE_CARRY, _X.SUITCASE_CARRY])
    calls = len(hevy.calls)
    manager.ensure_templates(KEY, [_X.SUITCASE_CARRY])

    assert _calls(hevy, "create_template") == [(KEY.api_key, custom_template(_X.SUITCASE_CARRY))]
    assert len(hevy.calls) == calls
    assert store.templates()[_X.SUITCASE_CARRY] == HevyTemplate("t1", "Suitcase carry", custom=True)


def test_a_template_hevy_refuses_fails_only_its_exercise_and_hevy_out_of_reach_ends_the_run(
    migrated_engine: Engine, store: SqlHevyStore
) -> None:
    hevy = FakeHevyClient()
    hevy.known_templates = [HevyTemplate("B2", "Goblet Squat", custom=False)]
    hevy.fail["create_template"] = HevyRequestRejectedError(400)
    manager = manager_with(migrated_engine, hevy, FakeClock())

    failures = manager.ensure_templates(KEY, [_X.SUITCASE_CARRY, _X.GOBLET_SQUAT])
    hevy.fail["create_template"] = HevyUnavailableError()  # a server error
    server_error = manager.ensure_templates(KEY, [_X.SUITCASE_CARRY])
    hevy.fail["create_template"] = HevyUnreachableError()
    with pytest.raises(HevyUnreachableError):
        manager.ensure_templates(KEY, [_X.SUITCASE_CARRY, _X.STEP_UP])

    assert failures == {_X.SUITCASE_CARRY: "Hevy refused the exercise Suitcase carry (400)."}
    assert server_error == {_X.SUITCASE_CARRY: UNREACHABLE}
    assert len(_calls(hevy, "create_template")) == 3
    assert set(store.templates()) == {_X.GOBLET_SQUAT}


def test_the_folder_is_found_by_its_title_and_stored(
    migrated_engine: Engine, store: SqlHevyStore
) -> None:
    hevy = FakeHevyClient()
    hevy.known_folders = [HevyFolder(7, "Mine"), HevyFolder(8, FOLDER_TITLE)]
    manager = manager_with(migrated_engine, hevy, FakeClock())

    assert manager.ensure_folder(KEY) == 8
    assert manager.ensure_folder(KEY) == 8
    assert hevy.calls == [("folders", (KEY.api_key, 1))]
    assert store.folder_id() == 8


def test_with_no_folder_of_its_title_one_folder_is_made(
    migrated_engine: Engine, store: SqlHevyStore
) -> None:
    hevy = FakeHevyClient()
    manager = manager_with(migrated_engine, hevy, FakeClock())

    folder_id = manager.ensure_folder(KEY)
    manager.ensure_folder(KEY)

    assert _calls(hevy, "create_folder") == [(KEY.api_key, FOLDER_TITLE)]
    assert store.folder_id() == folder_id


def test_each_planned_lift_from_today_on_is_sent_once_as_a_routine_in_the_folder(
    migrated_engine: Engine, store: SqlHevyStore, hevy: FakeHevyClient
) -> None:
    approved(migrated_engine)
    clock = FakeClock()
    manager_with(migrated_engine, hevy, clock).send()
    calls = len(hevy.calls)
    clock.advance(10)
    manager_with(migrated_engine, hevy, clock).send()

    drafts = [args[1] for args in _calls(hevy, "create_routine")]
    assert [draft.title for draft in drafts if isinstance(draft, RoutineDraft)] == [
        "RUN · Light legs · Fri Dec 11",
        "RUN · Legs + core · Mon Dec 14",
        "RUN · Upper · Fri Dec 18",
    ]
    assert {draft.folder_id for draft in drafts if isinstance(draft, RoutineDraft)} == {9}
    assert len(hevy.calls) == calls
    routines = store.routines()
    assert sorted(routines) == FUTURE
    assert [routines[slot].routine_id for slot in FUTURE] == ["r1", "r2", "r3"]
    assert {(r.state, r.sent_at) for r in routines.values()} == {(RoutineState.SENT, clock.START)}


def test_a_pending_plan_is_not_sent(
    migrated_engine: Engine, store: SqlHevyStore, hevy: FakeHevyClient
) -> None:
    builds = SqlPlanBuildStore(migrated_engine)
    build = builds.start(HALF, FakeClock.START)
    proposal = replace(design_plan(), lifts=LIFTS)
    SqlPlanStore(migrated_engine).add_pending(
        build.id, proposal, STARTS_ON, 24 * MILE_M, FakeClock.START
    )

    manager_with(migrated_engine, hevy, FakeClock()).send()

    assert hevy.calls == []
    assert store.routines() == {}


def test_with_no_key_hevy_is_never_called(migrated_engine: Engine, hevy: FakeHevyClient) -> None:
    approved(migrated_engine)

    manager_with(migrated_engine, hevy, FakeClock()).send()

    assert hevy.calls == []


def _heavier(one: LiftingSession) -> LiftingSession:
    first = one.exercises[0]
    return replace(one, exercises=(replace(first, load_kg=first.load_kg + 2),))


def _at_the_gym(one: LiftingSession) -> LiftingSession:
    return replace(
        one,
        profile=EquipmentProfile.GYM,
        exercises=(LiftExercise(_X.BACK_SQUAT, 3, 5, 60), LiftExercise(_X.LEG_PRESS, 3, 10, 80)),
    )


def _longer_rest_timer(one: LiftingSession) -> LiftingSession:
    first = one.exercises[0]
    return replace(one, exercises=(replace(first, rest_s=first.rest_s + 30), *one.exercises[1:]))


@pytest.mark.parametrize("change", [_heavier, _at_the_gym, _longer_rest_timer])
def test_a_changed_lift_updates_its_routine_and_makes_no_second_one(
    migrated_engine: Engine,
    store: SqlHevyStore,
    hevy: FakeHevyClient,
    change: Callable[[LiftingSession], LiftingSession],
) -> None:
    plan = approved(migrated_engine)
    clock = FakeClock()
    manager_with(migrated_engine, hevy, clock).send()
    hevy.calls.clear()
    SqlPlanStore(migrated_engine).save_lift(change(plan.lifts[2]))
    clock.advance(1)

    manager_with(migrated_engine, hevy, clock).send()

    assert [(name, args[1]) for name, args in _sends(hevy)] == [("update_routine", "r2")]
    assert store.routines()[FUTURE[1]].sent_at == clock.moment


def test_a_routine_sent_before_rest_timers_is_sent_again_with_them(
    migrated_engine: Engine, store: SqlHevyStore, hevy: FakeHevyClient
) -> None:
    approved(migrated_engine)
    clock = FakeClock()
    manager_with(migrated_engine, hevy, clock).send()
    hevy.calls.clear()
    for record in store.routines().values():
        assert record.draft is not None
        exercises = tuple(replace(e, rest_s=None) for e in record.draft.exercises)
        store.save_routine(replace(record, draft=replace(record.draft, exercises=exercises)))
    clock.advance(1)

    manager_with(migrated_engine, hevy, clock).send()

    updates = _calls(hevy, "update_routine")
    assert sorted(str(args[1]) for args in updates) == ["r1", "r2", "r3"]
    drafts = [args[2] for args in updates]
    assert all(
        isinstance(d, RoutineDraft) and {e.rest_s for e in d.exercises} == {DEFAULT_REST_S}
        for d in drafts
    )


def test_a_new_plan_with_the_same_lifts_sends_only_the_changed_one(
    migrated_engine: Engine, store: SqlHevyStore, hevy: FakeHevyClient
) -> None:
    approved(migrated_engine)
    manager = manager_with(migrated_engine, hevy, FakeClock())
    manager.send()
    hevy.calls.clear()

    approved(migrated_engine)
    manager.send()
    unchanged = list(hevy.calls)
    approved(migrated_engine, (*LIFTS[:3], _heavier(LIFTS[3])))
    manager.send()

    assert unchanged == []
    assert [(name, args[1]) for name, args in _sends(hevy)] == [("update_routine", "r3")]
    assert len(store.routines()) == 3


def test_a_lift_with_a_hand_mark_is_not_sent_and_keeps_the_slots_of_its_date(
    migrated_engine: Engine, store: SqlHevyStore, hevy: FakeHevyClient
) -> None:
    second = lift(day(1, 4), "Core", [(_X.DEAD_BUG, 2, 10, 0)])
    plan = approved(migrated_engine, (*LIFTS, second))
    first = min((one for one in plan.lifts if one.on == day(1, 4)), key=lambda one: one.id or 0)
    mark = HandMark(40, FakeClock.START)
    SqlPlanStore(migrated_engine).save_lift(replace(first, state=SessionState.COMPLETED, mark=mark))

    manager_with(migrated_engine, hevy, FakeClock()).send()

    routines = store.routines()
    assert RoutineSlot(day(1, 4), 0) not in routines
    assert routines[RoutineSlot(day(1, 4), 1)].title == "RUN · Core · Fri Dec 11 (2)"
    assert len(_sends(hevy)) == 3


def test_a_routine_hevy_refuses_is_failed_and_sent_again_after_the_retry_time(
    migrated_engine: Engine, store: SqlHevyStore, hevy: FakeHevyClient
) -> None:
    approved(migrated_engine, LIFTS[:2])
    hevy.fail["create_routine"] = HevyRequestRejectedError(400)
    clock = FakeClock()
    manager = manager_with(migrated_engine, hevy, clock)
    manager.send()
    failed = store.routines()[FUTURE[0]]
    clock.advance(1)
    manager.send()
    waited = len(_sends(hevy))
    del hevy.fail["create_routine"]
    clock.moment = failed.retry_at or clock.moment
    manager.send()

    assert (failed.state, failed.routine_id) == (RoutineState.FAILED, None)
    assert failed.error == "Hevy refused the routine (400)."
    assert failed.retry_at == FakeClock.START + RETRY
    assert waited == 1
    assert len(_sends(hevy)) == 2
    assert store.routines()[FUTURE[0]].state == RoutineState.SENT


def test_a_lift_whose_exercise_has_no_template_fails_and_the_others_are_sent(
    migrated_engine: Engine, store: SqlHevyStore, hevy: FakeHevyClient
) -> None:
    approved(migrated_engine)
    hevy.known_templates = [t for t in hevy.known_templates if t.id != "h-side_plank"]
    hevy.fail["create_template"] = HevyRequestRejectedError(400)

    manager_with(migrated_engine, hevy, FakeClock()).send()

    routines = store.routines()
    assert routines[FUTURE[0]].state == RoutineState.FAILED
    assert routines[FUTURE[0]].error == "Hevy refused the exercise Side plank (400)."
    assert routines[FUTURE[0]].title == "RUN · Light legs · Fri Dec 11"
    assert [routines[slot].state for slot in FUTURE[1:]] == [RoutineState.SENT] * 2


def test_hevy_out_of_reach_ends_the_run_at_the_first_update_and_each_slot_keeps_its_routine(
    migrated_engine: Engine, store: SqlHevyStore, hevy: FakeHevyClient
) -> None:
    plan = approved(migrated_engine)
    manager = manager_with(migrated_engine, hevy, FakeClock())
    manager.send()
    hevy.fail["update_routine"] = HevyUnreachableError()
    for one in plan.lifts[2:]:
        SqlPlanStore(migrated_engine).save_lift(_heavier(one))
    hevy.calls.clear()

    manager.send()

    assert [name for name, _ in hevy.calls] == ["update_routine"]
    routines = store.routines()
    assert [(routines[s].state, routines[s].routine_id) for s in FUTURE[1:]] == [
        (RoutineState.FAILED, "r2"),
        (RoutineState.FAILED, "r3"),
    ]
    assert {(routines[s].error, routines[s].retry_at) for s in FUTURE[1:]} == {
        ("Hevy is not reachable.", FakeClock.START + RETRY)
    }


class _OneRoutineFails(FakeHevyClient):
    """Hevy answers every create of the first routine it is sent with a server error."""

    failing: str | None = None

    def create_routine(self, api_key: str, draft: RoutineDraft) -> str:
        self.failing = self.failing or draft.title
        if draft.title == self.failing:
            raise HevyUnavailableError
        return super().create_routine(api_key, draft)


def test_a_routine_that_hevy_always_answers_with_a_server_error_does_not_stop_the_later_ones(
    migrated_engine: Engine, store: SqlHevyStore
) -> None:
    approved(migrated_engine)
    clock = FakeClock()
    manager = manager_with(migrated_engine, _OneRoutineFails(), clock)

    manager.send()

    routines = store.routines()
    assert [routines[s].state for s in FUTURE] == [
        RoutineState.SENDING,
        RoutineState.SENT,
        RoutineState.SENT,
    ]
    assert routines[FUTURE[0]].error == UNREACHABLE


def test_a_run_sends_no_more_than_the_budgets_and_a_later_run_sends_the_rest(
    migrated_engine: Engine, store: SqlHevyStore, hevy: FakeHevyClient
) -> None:
    on = [TODAY + timedelta(days=n) for n in range(40)]
    approved(migrated_engine, tuple(lift(d, "Legs", [(_X.GOBLET_SQUAT, 3, 8, 25)]) for d in on))
    clock = FakeClock()
    manager = manager_with(migrated_engine, hevy, clock)
    manager.send()
    first = len(_sends(hevy))
    clock.advance(4)
    manager.send()
    spent = len(_sends(hevy))
    clock.moment = FakeClock.START + BUDGET_WINDOW
    manager.send()
    created = len(_sends(hevy))
    heavier = tuple(lift(d, "Legs", [(_X.GOBLET_SQUAT, 3, 8, 30)]) for d in on)
    approved(migrated_engine, heavier)
    manager.send()

    assert (first, spent, created) == (30, 30, 40)
    assert len(_calls(hevy, "update_routine")) == 15
    assert len(store.routines()) == 40


@pytest.mark.parametrize(
    ("error", "reason"),
    [
        (HevyRateLimitedError(), "Hevy's rate limit was reached (429)."),
        (HevyKeyRejectedError(401), "Hevy rejected the key (401). Replace it in Settings."),
    ],
)
def test_a_rate_limit_or_a_rejected_key_stops_the_run_and_pauses_the_next(
    migrated_engine: Engine,
    store: SqlHevyStore,
    hevy: FakeHevyClient,
    error: Exception,
    reason: str,
) -> None:
    plan = approved(migrated_engine)
    clock = FakeClock()
    manager = manager_with(migrated_engine, hevy, clock)
    manager.send()
    for one in plan.lifts[1:3]:
        SqlPlanStore(migrated_engine).save_lift(_heavier(one))
    hevy.fail["update_routine"] = error
    hevy.calls.clear()
    manager.send()
    stopped = list(hevy.calls)
    failed = [r.error for r in store.routines().values() if r.state == RoutineState.FAILED]
    SqlPlanStore(migrated_engine).save_lift(_heavier(plan.lifts[3]))
    clock.advance(4)
    manager.send()
    paused = len(hevy.calls)
    del hevy.fail["update_routine"]
    clock.advance(1)
    manager.send()

    assert [name for name, _ in stopped] == ["update_routine"]
    assert failed == [reason, reason]
    assert paused == 1
    routines = store.routines()
    assert [routines[slot].routine_id for slot in FUTURE] == ["r1", "r2", "r3"]
    assert {(r.state, r.error) for r in routines.values()} == {(RoutineState.SENT, None)}
    assert len(_calls(hevy, "update_routine")) == 4


def test_each_slot_a_stopped_run_did_not_send_shows_the_reason(
    migrated_engine: Engine, store: SqlHevyStore, hevy: FakeHevyClient
) -> None:
    approved(migrated_engine)
    hevy.fail["create_routine"] = HevyKeyRejectedError(401)

    manager_with(migrated_engine, hevy, FakeClock()).send()

    assert len(_sends(hevy)) == 1
    routines = store.routines()
    assert sorted(routines) == FUTURE
    assert {(r.state, r.routine_id, r.retry_at) for r in routines.values()} == {
        (RoutineState.FAILED, None, FakeClock.START + RETRY)
    }
    assert {r.error for r in routines.values()} == {
        "Hevy rejected the key (401). Replace it in Settings."
    }


def test_hevy_out_of_reach_before_any_routine_fails_each_slot_until_the_retry_time(
    migrated_engine: Engine, store: SqlHevyStore, hevy: FakeHevyClient
) -> None:
    approved(migrated_engine)
    hevy.known_folders = []
    hevy.fail["folders"] = HevyUnavailableError()
    clock = FakeClock()
    manager = manager_with(migrated_engine, hevy, clock)
    manager.send()
    clock.advance(1)
    manager.send()

    assert len(hevy.calls) == 1
    assert {r.error for r in store.routines().values()} == {"Hevy is not reachable."}


class _ConnectedDuringARun(FakeHevyClient):
    """Hevy where the runner stores the key of another account while the first routine is made."""

    manager: HevyManager | None = None
    connect: threading.Thread | None = None

    def create_routine(self, api_key: str, draft: RoutineDraft) -> str:
        manager = self.manager
        if self.connect is None and manager is not None:
            self.user_of = HevyUser("u2", is_pro=True)
            stored = threading.Event()

            def connect() -> None:
                manager.connect("other-key")
                stored.set()

            self.connect = threading.Thread(target=connect)
            self.connect.start()
            stored.wait(timeout=0.3)  # a run that does not hold the key back lets it through
        return super().create_routine(api_key, draft)


def test_a_key_of_another_account_stored_during_a_run_is_not_overwritten_by_the_run(
    migrated_engine: Engine, store: SqlHevyStore, hevy: FakeHevyClient
) -> None:
    approved(migrated_engine)
    racing = _ConnectedDuringARun()
    racing.known_folders, racing.known_templates = hevy.known_folders, hevy.known_templates
    racing.manager = manager_with(migrated_engine, racing, FakeClock())

    racing.manager.send()
    assert racing.connect is not None
    racing.connect.join()

    assert store.load_key() == StoredHevyKey("other-key", "u2")
    assert {(r.state, r.routine_id) for r in store.routines().values()} == {
        (RoutineState.SENDING, None)
    }


def test_a_lift_that_leaves_the_plan_has_its_routine_retitled_once(
    migrated_engine: Engine, store: SqlHevyStore, hevy: FakeHevyClient
) -> None:
    approved(migrated_engine)
    manager = manager_with(migrated_engine, hevy, FakeClock())
    manager.send()
    hevy.calls.clear()
    approved(migrated_engine, LIFTS[:3])
    manager.send()
    calls = list(hevy.calls)
    manager.send()

    assert [(name, args[1]) for name, args in calls] == [("update_routine", "r3")]
    draft = calls[0][1][2]
    assert isinstance(draft, RoutineDraft)
    assert (draft.title, draft.notes) == ("RUN · not in the plan · Fri Dec 18", REMOVED_NOTE)
    assert len(draft.exercises) == 1
    assert hevy.calls == calls
    removed = store.routines()[FUTURE[2]]
    assert (removed.state, removed.routine_id) == (RoutineState.REMOVED, "r3")


def test_hevy_out_of_reach_ends_the_retitles_and_each_one_left_waits(
    migrated_engine: Engine, store: SqlHevyStore, hevy: FakeHevyClient
) -> None:
    approved(migrated_engine)
    clock = FakeClock()
    manager = manager_with(migrated_engine, hevy, clock)
    manager.send()
    hevy.fail["update_routine"] = HevyUnreachableError()
    approved(migrated_engine, LIFTS[:2])
    hevy.calls.clear()
    manager.send()
    clock.advance(1)
    manager.send()

    assert [(name, args[1]) for name, args in hevy.calls] == [("update_routine", "r2")]
    routines = store.routines()
    assert {(routines[s].state, routines[s].error, routines[s].retry_at) for s in FUTURE[1:]} == {
        (RoutineState.SENT, UNREACHABLE, FakeClock.START + RETRY)
    }


class _FirstUpdateFails(FakeHevyClient):
    """Hevy that answers the first routine update with a server error."""

    def update_routine(self, api_key: str, routine_id: str, draft: RoutineDraft) -> None:
        first = all(name != "update_routine" for name, _ in self.calls)
        super().update_routine(api_key, routine_id, draft)
        if first:
            raise HevyUnavailableError


def test_a_server_error_fails_only_its_retitle_and_the_next_routine_is_still_removed(
    migrated_engine: Engine, store: SqlHevyStore, hevy: FakeHevyClient
) -> None:
    approved(migrated_engine)
    once = _FirstUpdateFails()
    once.known_folders, once.known_templates = hevy.known_folders, hevy.known_templates
    manager = manager_with(migrated_engine, once, FakeClock())
    manager.send()
    approved(migrated_engine, LIFTS[:2])
    manager.send()

    assert [args[1] for name, args in once.calls if name == "update_routine"] == ["r2", "r3"]
    routines = store.routines()
    assert [(routines[s].state, routines[s].error) for s in FUTURE[1:]] == [
        (RoutineState.REMOVED, UNREACHABLE),
        (RoutineState.REMOVED, None),
    ]


def test_a_past_routine_and_a_kept_lift_are_not_removed(
    migrated_engine: Engine, store: SqlHevyStore, hevy: FakeHevyClient
) -> None:
    plan = approved(migrated_engine)
    clock = FakeClock()
    HevyManager(
        hevy,
        SqlHevyStore(migrated_engine),
        SqlPlanStore(migrated_engine),
        today=lambda: day(1, 0),
        now=clock.now,
    ).send()
    mark = HandMark(40, FakeClock.START)
    SqlPlanStore(migrated_engine).save_lift(
        replace(plan.lifts[1], state=SessionState.COMPLETED, mark=mark)
    )
    hevy.calls.clear()

    manager_with(migrated_engine, hevy, clock).send()

    assert hevy.calls == []
    assert {r.state for r in store.routines().values()} == {RoutineState.SENT}


@pytest.mark.parametrize("at_new_date", [(), (RoutineState.SENDING,)])
def test_a_new_lift_reuses_a_removed_routine(
    migrated_engine: Engine,
    store: SqlHevyStore,
    hevy: FakeHevyClient,
    at_new_date: tuple[RoutineState, ...],
) -> None:
    """With or without a routine at the new date that is sending and has no id."""
    approved(migrated_engine)
    manager = manager_with(migrated_engine, hevy, FakeClock())
    manager.send()
    approved(migrated_engine, LIFTS[:3])
    manager.send()
    new = RoutineSlot(day(3, 0), 0)
    for state in at_new_date:
        store.save_routine(RoutineRecord(new, None, "RUN · Legs · Mon Dec 21", state, None))
    hevy.calls.clear()
    approved(migrated_engine, (*LIFTS[:3], lift(new.on, "Legs", [(_X.STEP_UP, 3, 8, 0)])))
    manager.send()

    assert [(name, args[1]) for name, args in _sends(hevy)] == [("update_routine", "r3")]
    routines = store.routines()
    assert FUTURE[2] not in routines
    assert (routines[new].routine_id, routines[new].state) == ("r3", RoutineState.SENT)
    assert routines[new].title == "RUN · Legs · Mon Dec 21"


def test_a_lift_moved_to_another_day_keeps_its_routine(
    migrated_engine: Engine, store: SqlHevyStore, hevy: FakeHevyClient
) -> None:
    approved(migrated_engine)
    manager = manager_with(migrated_engine, hevy, FakeClock())
    manager.send()
    hevy.calls.clear()
    approved(migrated_engine, (*LIFTS[:3], replace(LIFTS[3], on=day(2, 5))))
    manager.send()
    moved = list(hevy.calls)
    manager.send()

    assert [(name, args[1]) for name, args in moved] == [("update_routine", "r3")]
    assert hevy.calls == moved
    routines = store.routines()
    assert FUTURE[2] not in routines
    saturday = routines[RoutineSlot(day(2, 5), 0)]
    assert (saturday.routine_id, saturday.title) == ("r3", "RUN · Upper · Sat Dec 19")


def test_a_lift_that_leaves_the_plan_before_its_routine_is_made_is_removed_with_no_call(
    migrated_engine: Engine, store: SqlHevyStore, hevy: FakeHevyClient
) -> None:
    approved(migrated_engine, LIFTS[:2])
    hevy.fail["create_routine"] = HevyRequestRejectedError(400)
    clock = FakeClock()
    manager = manager_with(migrated_engine, hevy, clock)
    manager.send()
    hevy.calls.clear()
    approved(migrated_engine, LIFTS[:1])
    clock.advance(10)
    manager.send()

    assert hevy.calls == []
    assert store.routines()[FUTURE[0]].state == RoutineState.REMOVED


def test_a_routine_deleted_in_hevy_is_made_again(
    migrated_engine: Engine, store: SqlHevyStore, hevy: FakeHevyClient
) -> None:
    plan = approved(migrated_engine)
    manager = manager_with(migrated_engine, hevy, FakeClock())
    manager.send()
    hevy.fail["update_routine"] = HevyNotFoundError()
    SqlPlanStore(migrated_engine).save_lift(_heavier(plan.lifts[3]))
    hevy.calls.clear()
    manager.send()

    assert [name for name, _ in _sends(hevy)] == ["update_routine", "create_routine"]
    sent = store.routines()[FUTURE[2]]
    assert (sent.state, sent.routine_id) == (RoutineState.SENT, "r4")


@pytest.mark.parametrize(("made", "creates"), [(["r9"], 1), ([], 2)])
def test_a_create_that_was_cut_short_is_found_by_its_title_and_not_made_twice(
    migrated_engine: Engine,
    store: SqlHevyStore,
    hevy: FakeHevyClient,
    made: list[str],
    creates: int,
) -> None:
    """Hevy made the routine before the cut, or it did not."""
    approved(migrated_engine, LIFTS[:2])
    hevy.fail["create_routine"] = HevyUnavailableError()
    clock = FakeClock()
    manager = manager_with(migrated_engine, hevy, clock)
    manager.send()
    cut = store.routines()[FUTURE[0]]
    del hevy.fail["create_routine"]
    hevy.known_routines.extend(HevyRoutine(made_id, cut.title, 9) for made_id in made)
    clock.advance(5)
    manager.send()

    assert (cut.state, cut.error) == (RoutineState.SENDING, "Hevy is not reachable.")
    assert cut.retry_at == FakeClock.START + RETRY
    assert len(_calls(hevy, "routines")) == 1
    assert len(_calls(hevy, "create_routine")) == creates
    sent = store.routines()[FUTURE[0]]
    assert (sent.state, sent.routine_id) == (RoutineState.SENT, (*made, "r1")[0])
    assert (sent.error, sent.retry_at) == (None, None)


@pytest.mark.parametrize(("before", "listed"), [(14, 15), (RECOVERY_PAGES, RECOVERY_PAGES)])
def test_a_cut_short_create_is_looked_for_page_by_page_and_never_made_twice(
    migrated_engine: Engine, store: SqlHevyStore, hevy: FakeHevyClient, before: int, listed: int
) -> None:
    """With one routine a page, the one made is on page 15, or past the last page read."""
    approved(migrated_engine, LIFTS[:2])
    hevy.fail["create_routine"] = HevyUnavailableError()
    clock = FakeClock()
    manager = manager_with(migrated_engine, hevy, clock)
    manager.send()
    title = store.routines()[FUTURE[0]].title
    del hevy.fail["create_routine"]
    hevy.routines_per_page = 1
    others = [HevyRoutine(f"x{n}", "Mine", None) for n in range(before)]
    hevy.known_routines = [*others, HevyRoutine("r9", title, 9), HevyRoutine("x", "Mine", None)]
    hevy.calls.clear()
    clock.advance(5)
    manager.send()

    assert len(_calls(hevy, "routines")) == listed
    assert _calls(hevy, "create_routine") == []
    found = store.routines()[FUTURE[0]]
    if listed < RECOVERY_PAGES:
        assert (found.state, found.routine_id) == (RoutineState.SENT, "r9")
    else:
        assert (found.state, found.routine_id) == (RoutineState.SENDING, None)
        assert (found.error, found.retry_at) == (TOO_MANY_ROUTINES, clock.moment + RETRY)


@pytest.mark.parametrize("made", [["r9"], []])
def test_a_create_that_was_cut_short_and_then_left_the_plan_is_looked_for_and_retitled(
    migrated_engine: Engine, store: SqlHevyStore, hevy: FakeHevyClient, made: list[str]
) -> None:
    """Hevy made the routine before the cut, or it did not."""
    approved(migrated_engine, LIFTS[:2])
    hevy.fail["create_routine"] = HevyUnavailableError()
    clock = FakeClock()
    manager = manager_with(migrated_engine, hevy, clock)
    manager.send()
    cut = store.routines()[FUTURE[0]]
    del hevy.fail["create_routine"]
    hevy.known_routines.extend(HevyRoutine(made_id, cut.title, 9) for made_id in made)
    approved(migrated_engine, LIFTS[:1])
    hevy.calls.clear()
    clock.advance(5)
    manager.send()

    assert [name for name, _ in hevy.calls] == ["routines"] + ["update_routine"] * len(made)
    removed = store.routines()[FUTURE[0]]
    assert (removed.state, removed.routine_id) == (RoutineState.REMOVED, (*made, None)[0])
    assert [r.title for r in hevy.known_routines] == ["RUN · not in the plan · Fri Dec 11"] * len(
        made
    )


def test_connecting_or_sending_again_while_a_run_holds_the_lock_is_refused_and_changes_nothing(
    migrated_engine: Engine, store: SqlHevyStore, hevy: FakeHevyClient
) -> None:
    plan = approved(migrated_engine)
    lock = threading.Lock()
    manager = HevyManager(
        hevy,
        store,
        SqlPlanStore(migrated_engine),
        today=lambda: TODAY,
        now=FakeClock().now,
        lock=lock,
        wait_s=0.05,
    )
    manager.send()
    before = store.routines()
    lock.acquire()

    with pytest.raises(HevyBusyError):
        manager.connect("other-key")
    with pytest.raises(HevyBusyError):
        manager.send_again(plan.lifts[2].id or 0)

    lock.release()
    assert WAIT_S == 10
    assert store.load_key() == KEY
    assert store.routines() == before


@pytest.mark.usefixtures("store")
def test_send_again_updates_the_routine_of_the_session_on_the_next_run(
    migrated_engine: Engine, hevy: FakeHevyClient
) -> None:
    plan = approved(migrated_engine)
    manager = manager_with(migrated_engine, hevy, FakeClock())
    manager.send()
    hevy.calls.clear()
    manager.send_again(plan.lifts[2].id or 0)
    manager.send()
    unchanged = list(hevy.calls)
    hevy.fail["update_routine"] = HevyUnavailableError()
    SqlPlanStore(migrated_engine).save_lift(_heavier(plan.lifts[2]))
    manager.send()

    manager.send_again(plan.lifts[2].id or 0)
    _, shown = manager.routines()

    assert [(name, args[1]) for name, args in unchanged] == [("update_routine", "r2")]
    assert [status.state for status in shown] == ["sent", "waiting", "sent"]


def test_a_lift_is_shown_as_sent_only_while_its_routine_is_as_the_lift_is(
    migrated_engine: Engine, hevy: FakeHevyClient
) -> None:
    manager = manager_with(migrated_engine, hevy, FakeClock())
    unconnected = manager.routines()
    SqlHevyStore(migrated_engine).save_key(KEY, FakeClock.START)
    plan = approved(migrated_engine)
    manager.send()
    calls = len(hevy.calls)
    connected, sent = manager.routines()
    SqlPlanStore(migrated_engine).save_lift(_heavier(plan.lifts[3]))
    _, changed = manager.routines()

    assert unconnected == (False, [])
    assert connected
    assert [(s.session_id, s.state, s.sent_at) for s in sent] == [
        (one.id, "sent", FakeClock.START) for one in plan.lifts[1:]
    ]
    assert [s.state for s in changed] == ["sent", "sent", "waiting"]
    assert len(hevy.calls) == calls


@pytest.mark.parametrize("state", [RoutineState.FAILED, RoutineState.SENDING])
def test_a_lift_that_is_not_planned_shows_no_routine_that_was_not_sent(
    migrated_engine: Engine, store: SqlHevyStore, hevy: FakeHevyClient, state: RoutineState
) -> None:
    plan = approved(migrated_engine)
    done = replace(plan.lifts[1], state=SessionState.COMPLETED, mark=HandMark(40, FakeClock.START))
    SqlPlanStore(migrated_engine).save_lift(done)
    store.save_routine(RoutineRecord(FUTURE[0], "r1", "RUN", state, None, error=UNREACHABLE))

    _, shown = manager_with(migrated_engine, hevy, FakeClock()).routines()

    assert done.id not in [status.session_id for status in shown]


class _CutAfterTheCreate(FakeHevyClient):
    """Hevy that makes the first routine, after which the run stops on an error of its own."""

    def create_routine(self, api_key: str, draft: RoutineDraft) -> str:
        made = super().create_routine(api_key, draft)
        if made == "r1":
            raise RuntimeError
        return made


def test_a_run_stopped_after_hevy_made_a_routine_does_not_make_it_twice(
    migrated_engine: Engine, store: SqlHevyStore, hevy: FakeHevyClient
) -> None:
    approved(migrated_engine, LIFTS[:2])
    cut = _CutAfterTheCreate()
    cut.known_folders, cut.known_templates = hevy.known_folders, hevy.known_templates
    with pytest.raises(RuntimeError):
        manager_with(migrated_engine, cut, FakeClock()).send()

    manager_with(migrated_engine, cut, FakeClock()).send()

    assert len(_calls(cut, "create_routine")) == 1
    assert store.routines()[FUTURE[0]].routine_id == "r1"


def test_a_past_routine_is_never_reused(
    migrated_engine: Engine, store: SqlHevyStore, hevy: FakeHevyClient
) -> None:
    approved(migrated_engine)
    clock = FakeClock()
    HevyManager(
        hevy,
        SqlHevyStore(migrated_engine),
        SqlPlanStore(migrated_engine),
        today=lambda: day(1, 0),
        now=clock.now,
    ).send()
    hevy.calls.clear()
    approved(migrated_engine, (*LIFTS[1:], lift(day(3, 0), "Legs", [(_X.STEP_UP, 3, 8, 0)])))

    manager_with(migrated_engine, hevy, clock).send()

    assert [name for name, _ in _sends(hevy)] == ["create_routine"]
    assert store.routines()[RoutineSlot(day(1, 0), 0)].routine_id == "r1"


def test_a_removed_routine_deleted_in_hevy_is_removed_with_no_id(
    migrated_engine: Engine, store: SqlHevyStore, hevy: FakeHevyClient
) -> None:
    approved(migrated_engine)
    manager = manager_with(migrated_engine, hevy, FakeClock())
    manager.send()
    hevy.fail["update_routine"] = HevyNotFoundError()
    approved(migrated_engine, LIFTS[:3])

    manager.send()

    removed = store.routines()[FUTURE[2]]
    assert (removed.state, removed.routine_id) == (RoutineState.REMOVED, None)


def test_a_cut_short_create_that_left_the_plan_and_is_not_found_in_time_waits(
    migrated_engine: Engine, store: SqlHevyStore, hevy: FakeHevyClient
) -> None:
    approved(migrated_engine, LIFTS[:2])
    hevy.fail["create_routine"] = HevyUnavailableError()
    clock = FakeClock()
    manager = manager_with(migrated_engine, hevy, clock)
    manager.send()
    hevy.routines_per_page = 1
    hevy.known_routines = [HevyRoutine(f"x{n}", "Mine", None) for n in range(RECOVERY_PAGES + 1)]
    approved(migrated_engine, LIFTS[:1])
    clock.advance(5)
    manager.send()

    cut = store.routines()[FUTURE[0]]
    assert (cut.state, cut.error) == (RoutineState.SENDING, TOO_MANY_ROUTINES)
