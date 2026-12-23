from collections.abc import Generator
from contextlib import contextmanager
from dataclasses import replace
from datetime import UTC, date, datetime, time, timedelta

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import Engine, text

from run_app.adapters.db import (
    SqlActivityFileStore,
    SqlActivityRouteStore,
    SqlActivityStore,
    SqlBestEffortStore,
    SqlHeartRateZoneStore,
    SqlLapMatchingStore,
    SqlPlanBuildStore,
    SqlPlanStore,
    SqlResultStore,
    SqlSyncLog,
)
from run_app.adapters.fit import FitRecordingReader
from run_app.api.activities import review_manager, sync_manager
from run_app.app import build_app
from run_app.errors import GarminUnavailableError
from run_app.managers.links import LinkManager
from run_app.managers.pace_zones import PaceZoneManager
from run_app.managers.review import ReviewManager
from run_app.managers.sync import SyncManager
from run_app.models import (
    Activity,
    ActivityRoute,
    ActivityType,
    BestEffort,
    BuildState,
    EffortDistance,
    HeartRateZones,
    LatLon,
    Plan,
    Proposal,
    Result,
    RunType,
    SavedLapMatching,
    SessionState,
    StoredGarminKey,
)
from run_app.units import METERS_PER_MILE
from tests.fakes import (
    FakeActivityFileSource,
    FakeActivitySource,
    FakeClock,
    FakeGarminKeyStore,
    FakeHeartRateZoneSource,
    FakeLinker,
    FakeRouteRecorder,
    a_run,
)
from tests.fit_files import START_LAT, START_LON, FitLap, north_of_start, recorded_run
from tests.plans import HALF, STARTS_ON, day, design_plan

KEY = StoredGarminKey(api_key="key", expires_on=date(2027, 10, 3))


def client_with(
    engine: Engine,
    source: FakeActivitySource,
    clock: FakeClock,
    key: StoredGarminKey | None = KEY,
) -> TestClient:
    manager = SyncManager(
        source,
        FakeGarminKeyStore(key),
        SqlActivityStore(engine),
        SqlSyncLog(engine),
        routes=FakeRouteRecorder(),
        thumbnails=SqlActivityRouteStore(engine),
        hr_zone_source=FakeHeartRateZoneSource(),
        hr_zone_store=SqlHeartRateZoneStore(engine),
        now=clock.now,
        interval=timedelta(minutes=30),
        linker=FakeLinker(),
        skip=lambda: None,
        sessions=SqlPlanStore(engine),
    )
    app = build_app()
    app.dependency_overrides[sync_manager] = lambda: manager
    return TestClient(app)


def test_sync_now_stores_each_raw_response_and_sets_the_last_sync_time(
    migrated_engine: Engine,
) -> None:
    clock = FakeClock()
    with client_with(migrated_engine, FakeActivitySource((a_run(1, 25),)), clock) as client:
        assert client.get("/api/garmin/sync").json()["last_synced_at"] is None

        response = client.post("/api/garmin/sync")

        assert response.status_code == 200
        assert response.json() == {
            "last_synced_at": "2026-11-29T16:12:00Z",
            "last_attempt_at": "2026-11-29T16:12:00Z",
            "failed": False,
            "error": None,
            "next_sync_at": "2026-11-29T16:42:00Z",
        }
        clock.advance(minutes=5)
        later = client.post("/api/garmin/sync").json()
        assert later["last_synced_at"] == "2026-11-29T16:17:00Z"

    with migrated_engine.connect() as connection:
        rows = connection.execute(text("SELECT endpoint, fetched_at FROM garmin_response")).all()
    assert [tuple(row) for row in rows] == [
        (endpoint, "2026-11-29 16:12:00.000000") for endpoint in ("/search", "/heartRateZones") * 2
    ]


def test_the_activities_show_once_after_two_syncs(migrated_engine: Engine) -> None:
    source = FakeActivitySource((a_run(1, 24), a_run(2, 25)))
    route = ActivityRoute(1, FakeClock.START, (LatLon(40.0, -74.0), LatLon(40.123456, -74.0)))
    SqlActivityRouteStore(migrated_engine).upsert(route)
    with client_with(migrated_engine, source, FakeClock()) as client:
        client.post("/api/garmin/sync")
        client.post("/api/garmin/sync")
        # A plan from Monday, November 16, whose first session links to the run of the 24th.
        plans = SqlPlanStore(migrated_engine)
        build = SqlPlanBuildStore(migrated_engine).start(HALF, FakeClock.START)
        pending = plans.add_pending(build.id, design_plan(), date(2026, 11, 16), 0, FakeClock.START)
        plan = plans.approve(pending.id, FakeClock.START)
        linked = replace(plan.sessions[0], activity=a_run(1, 24), state=SessionState.PARTIAL)
        plans.save_links(plan.id, [linked], [])

        everything = client.get("/api/activities").json()["activities"]
        recent = client.get("/api/activities", params={"since": "2026-11-25"}).json()

    assert [a["garmin_id"] for a in everything] == [2, 1]
    assert everything[0] == {
        "garmin_id": 2,
        "type": "run",
        "name": "Easy run",
        "started_at": "2026-11-25T06:30:00",
        "duration_s": 2227.0,
        "distance_m": 6470.0,
        "average_hr": 138,
        "thumbnail": None,
        "session": None,
        "unplanned": True,
    }
    assert everything[1]["thumbnail"] == [[40.0, -74.0], [40.12346, -74.0]]
    assert (everything[1]["session"], everything[1]["unplanned"]) == (
        {
            "id": linked.id,
            "on": linked.on.isoformat(),
            "kind": "run",
            "run_type": "easy",
            "description": linked.description,
            "distance_m": linked.distance_m,
            "state": "partial",
            "manual_link": False,
        },
        False,
    )
    assert [a["garmin_id"] for a in recent["activities"]] == [2]


def test_a_garmin_error_shows_the_failure_and_keeps_the_old_data(migrated_engine: Engine) -> None:
    source = FakeActivitySource((a_run(1, 24),))
    with client_with(migrated_engine, source, FakeClock()) as client:
        client.post("/api/garmin/sync")
        source.error = GarminUnavailableError()

        response = client.post("/api/garmin/sync")

        assert response.status_code == 200
        assert response.json()["failed"] is True
        assert response.json()["error"] == "Garmin is not reachable."
        assert client.get("/api/garmin/sync").json()["failed"] is True
        assert len(client.get("/api/activities").json()["activities"]) == 1


def test_sync_now_with_no_key_is_a_conflict(migrated_engine: Engine) -> None:
    with client_with(migrated_engine, FakeActivitySource(), FakeClock(), key=None) as client:
        response = client.post("/api/garmin/sync")

    assert response.status_code == 409
    assert response.json() == {"detail": "Connect Garmin first."}


def review_client_with(engine: Engine, files: FakeActivityFileSource) -> TestClient:
    SqlHeartRateZoneStore(engine).upsert(
        [HeartRateZones("RUNNING", (110, 130, 145, 160, 170), FakeClock.START)]
    )
    activities = SqlActivityStore(engine)
    lift = Activity(
        garmin_id=2,
        type=ActivityType.STRENGTH,
        name="Strength",
        started_at_local=a_run(1, 25).started_at_local,
        started_at_utc=a_run(1, 25).started_at_utc,
        duration_s=2358.0,
    )
    activities.upsert([a_run(1, 25), lift])
    manager = ReviewManager(
        activities,
        SqlActivityFileStore(engine),
        files,
        FitRecordingReader(),
        FakeGarminKeyStore(KEY),
        routes=SqlActivityRouteStore(engine),
        hr_zones=SqlHeartRateZoneStore(engine),
        sessions=SqlPlanStore(engine),
        zones=PaceZoneManager(
            SqlResultStore(engine), activities, lambda: date(2026, 11, 25), FakeClock().now
        ),
        matchings=SqlLapMatchingStore(engine),
        efforts=SqlBestEffortStore(engine),
        now=FakeClock().now,
    )
    app = build_app()
    app.dependency_overrides[review_manager] = lambda: manager
    return TestClient(app)


RUN_FILE = recorded_run(
    [FitLap("warmup", 1609.344, 600.0, 130), FitLap("active", 4860.656, 1627.0, 150)],
    gps_from_m=0.0,
)


def test_a_run_review_has_the_laps_and_splits_and_downloads_once(
    migrated_engine: Engine,
) -> None:
    files = FakeActivityFileSource(RUN_FILE)
    SqlBestEffortStore(migrated_engine).save(
        1, [BestEffort(EffortDistance.MILE, 410.5)], FakeClock.START
    )
    with review_client_with(migrated_engine, files) as client:
        response = client.get("/api/activities/1")
        assert client.get("/api/activities/1").json() == response.json()

    assert files.downloads == [1]
    body = response.json()
    assert body["activity"]["distance_m"] == 6470.0
    assert body["file"] == "read"
    assert body["totals"] == {"max_hr": 150, "ascent_m": 26.0, "cadence_spm": 161}
    assert [(lap["name"], lap["average_hr"], lap["score"]) for lap in body["laps"]] == [
        ("Warm-up", 130, None),
        ("Rep 1", 150, None),
    ]
    assert (body["session"], body["unplanned"], body["rep_zone"]) == (None, False, None)
    assert body["linkable"] is False
    assert body["lap_steps"] is None
    assert body["efforts"] == [
        {
            "distance": "mile",
            "distance_m": METERS_PER_MILE,
            "elapsed_s": 410.5,
            "excluded": False,
            "rank": 1,
        }
    ]
    assert len(body["splits"]) == 5
    assert sum(split["distance_m"] for split in body["splits"]) == 6470.0
    assert sum(split["timer_s"] for split in body["splits"]) == 2227.0
    assert len(body["km_splits"]) == 7
    assert sum(split["distance_m"] for split in body["km_splits"]) == 6470.0
    assert sum(split["timer_s"] for split in body["km_splits"]) == 2227.0
    route = body["route"]
    assert route["points"][0][:2] == pytest.approx([START_LAT, START_LON], abs=1e-3)
    assert route["points"][-1][0] == pytest.approx(north_of_start(6470.0), abs=1e-5)
    assert {point[2] for point in route["points"]} <= {0, 1, 2}
    chart = body["chart"]
    assert chart[0][0] < 50
    assert chart[-1][0] == pytest.approx(6470.0, abs=0.1)
    assert {point[2] for point in chart} == {130, 150}
    assert body["hr_zones"] == [
        {"zone": 1, "floor_bpm": None, "ceiling_bpm": 130, "time_s": 0},
        {"zone": 2, "floor_bpm": 130, "ceiling_bpm": 145, "time_s": 600},
        {"zone": 3, "floor_bpm": 145, "ceiling_bpm": 160, "time_s": 1627},
        {"zone": 4, "floor_bpm": 160, "ceiling_bpm": 170, "time_s": 0},
        {"zone": 5, "floor_bpm": 170, "ceiling_bpm": None, "time_s": 0},
    ]


def test_a_run_with_no_gps_has_no_route(migrated_engine: Engine) -> None:
    files = FakeActivityFileSource(recorded_run([FitLap("active", 6470.0, 2227.0, 140)]))
    with review_client_with(migrated_engine, files) as client:
        body = client.get("/api/activities/1").json()

    assert (body["file"], body["route"]) == ("read", None)
    assert body["chart"][0][1:3] == [pytest.approx(2227 / 6470, abs=1e-3), 140]


def test_a_strength_review_has_no_laps_and_a_threshold_run_scores_its_rep(
    migrated_engine: Engine,
) -> None:
    files = FakeActivityFileSource(RUN_FILE)
    with review_client_with(migrated_engine, files) as client:
        # The strength activity links to the first lift of an active plan, and the run to its
        # threshold run.
        SqlResultStore(migrated_engine).save(
            Result(21_097.5, 6300, date(2026, 11, 1), "Half"), FakeClock.START
        )
        plans = SqlPlanStore(migrated_engine)
        build = SqlPlanBuildStore(migrated_engine).start(HALF, FakeClock.START)
        pending = plans.add_pending(build.id, design_plan(), date(2026, 11, 16), 0, FakeClock.START)
        plan = plans.approve(pending.id, FakeClock.START)
        strength = SqlActivityStore(migrated_engine).get(2)
        lift = replace(plan.lifts[0], activity=strength, state=SessionState.COMPLETED)
        threshold = next(s for s in plan.sessions if s.run_type is RunType.THRESHOLD)
        ran = replace(threshold, activity=SqlActivityStore(migrated_engine).get(1))
        plans.save_links(plan.id, [ran], [lift])
        body = client.get("/api/activities/2").json()
        run_body = client.get("/api/activities/1").json()

    zone = run_body["rep_zone"]
    assert zone["name"] == "threshold"
    # The rep runs 4860.656 m in 1627 s, rounded in the file.
    off = 1627 * 1000 / 4860.656 - zone["slow_s_per_km"]
    assert [lap["score"] for lap in run_body["laps"]] == [
        None,
        {"verdict": "slow", "off_s_per_km": pytest.approx(off, abs=0.01)},
    ]

    assert (body["session"], body["unplanned"]) == (
        {
            "id": lift.id,
            "on": lift.on.isoformat(),
            "kind": "lift",
            "run_type": None,
            "description": lift.description,
            "distance_m": None,
            "state": "completed",
            "manual_link": False,
        },
        False,
    )

    assert (
        body["file"],
        body["laps"],
        body["splits"],
        body["km_splits"],
        body["totals"],
        body["route"],
    ) == (
        "none",
        [],
        [],
        [],
        None,
        None,
    )
    assert files.downloads == [1]


def test_a_review_while_garmin_is_down_shows_the_summary(migrated_engine: Engine) -> None:
    files = FakeActivityFileSource(error=GarminUnavailableError())
    with review_client_with(migrated_engine, files) as client:
        response = client.get("/api/activities/1")

    assert response.status_code == 200
    assert response.json()["file"] == "unavailable"
    assert response.json()["activity"]["name"] == "Easy run"


def test_an_unknown_activity_is_not_found(migrated_engine: Engine) -> None:
    with review_client_with(migrated_engine, FakeActivityFileSource()) as client:
        response = client.get("/api/activities/3")

    assert response.status_code == 404
    assert response.json() == {"detail": "No such activity."}


TUESDAY = replace(
    a_run(5, 1),
    started_at_local=datetime.combine(day(1, 1), time(6, 30)),
    started_at_utc=datetime.combine(day(1, 1), time(12, 30), tzinfo=UTC),
)
"""A run of 6470 m on Tuesday of week 1 of the design plan: it completes the easy 5 mi."""


@contextmanager
def link_client(engine: Engine) -> Generator[tuple[TestClient, Plan]]:
    """The design plan is active, and the link manager links Tuesday's run on Thursday."""
    with review_client_with(engine, FakeActivityFileSource(RUN_FILE)) as client:
        SqlActivityStore(engine).upsert([TUESDAY])
        plans = SqlPlanStore(engine)
        builds = SqlPlanBuildStore(engine)
        build = builds.start(HALF, FakeClock.START)
        builds.finish(build.id, BuildState.READY, FakeClock.START)
        pending = plans.add_pending(build.id, design_plan(), STARTS_ON, 0, FakeClock.START)
        plan = plans.approve(pending.id, FakeClock.START)
        manager = LinkManager(
            plans, SqlActivityStore(engine), today=lambda: day(1, 3), now=FakeClock().now
        )
        assert isinstance(client.app, FastAPI)
        client.app.state.link_manager = manager
        manager.link()
        yield client, plan


def _listed(client: TestClient) -> dict[int, tuple[object, bool]]:
    activities = client.get("/api/activities", params={"since": "2026-12-01"}).json()
    return {a["garmin_id"]: (a["session"], a["unplanned"]) for a in activities["activities"]}


def _week_1(client: TestClient) -> list[str]:
    sessions = client.get("/api/plans").json()["active"]["sessions"]
    return [s["state"] for s in sessions[:5]]


def _missed(client: TestClient, since: date | None = None) -> list[tuple[object, ...]]:
    params = {} if since is None else {"since": since.isoformat()}
    sessions = client.get("/api/sessions/missed", params=params).json()["sessions"]
    return [(s["id"], s["kind"], s["state"]) for s in sessions]


def test_a_removed_link_leaves_the_activity_unplanned_and_its_session_missed(
    migrated_engine: Engine,
) -> None:
    with link_client(migrated_engine) as (client, plan):
        assert _week_1(client)[:3] == ["completed", "missed", "planned"]
        monday, tuesday, wednesday = plan.lifts[0].id, plan.sessions[0].id, plan.sessions[1].id
        assert _missed(client) == [(monday, "lift", "missed"), (wednesday, "run", "missed")]

        response = client.put("/api/activities/5/link", json={"session_id": None})

        assert response.status_code == 200
        [change] = response.json()["sessions"]
        assert response.json()["activities"] == [
            {"garmin_id": 5, "name": "Easy run", "session": None}
        ]
        assert (change["before"], change["session"]["state"], change["activity_name"]) == (
            "completed",
            "missed",
            None,
        )
        assert change["session"]["id"] == plan.sessions[0].id
        assert _listed(client)[5] == (None, True)
        assert _week_1(client)[:3] == ["missed", "missed", "planned"]
        assert [s[0] for s in _missed(client)] == [monday, tuesday, wednesday]
        assert _missed(client, since=day(1, 2)) == [(wednesday, "run", "missed")]
        with migrated_engine.begin() as connection:
            connection.execute(text("DROP TABLE plan_session"))
        response = client.get("/api/sessions/missed")
        assert (response.status_code, response.json()) == (503, {"detail": "Database unavailable"})


def test_a_manual_link_shows_on_the_review_and_the_preview_writes_nothing(
    migrated_engine: Engine,
) -> None:
    with link_client(migrated_engine) as (client, plan):
        wednesday = plan.sessions[1].id
        plans = client.get("/api/plans").json()

        preview = client.get("/api/activities/5/link/preview", params={"session_id": wednesday})
        removal = client.get("/api/activities/5/link/preview")

        assert client.get("/api/plans").json() == plans
        assert [m["session"]["id"] for m in preview.json()["activities"]] == [wednesday]
        assert [m["session"] for m in removal.json()["activities"]] == [None]
        saved = client.put("/api/activities/5/link", json={"session_id": wednesday})
        assert saved.json() == preview.json()
        review = client.get("/api/activities/5").json()
        assert review["linkable"] is True
        session = review["session"]
        assert (session["id"], session["state"], session["manual_link"]) == (
            wednesday,
            "completed",
            True,
        )
        assert _week_1(client)[:2] == ["missed", "completed"]


def test_the_choices_are_the_runs_of_the_week_of_the_activity(migrated_engine: Engine) -> None:
    with link_client(migrated_engine) as (client, plan):
        body = client.get("/api/activities/5/link").json()

    assert (body["week_starts_on"], body["current_session_id"]) == (
        "2026-12-07",
        plan.sessions[0].id,
    )
    assert [s["session"]["id"] for s in body["sessions"]] == [s.id for s in plan.sessions[:5]]
    assert [s["activity_name"] for s in body["sessions"]] == ["Easy run", None, None, None, None]


def test_a_link_that_does_not_fit_is_refused(migrated_engine: Engine) -> None:
    with link_client(migrated_engine) as (client, plan):
        week_2 = client.put("/api/activities/5/link", json={"session_id": plan.sessions[5].id})
        lift = client.put("/api/activities/5/link", json={"session_id": plan.lifts[0].id})
        gone = client.put("/api/activities/5/link", json={"session_id": 9999})
        missing = client.put("/api/activities/5/link", json={})
        before = client.get("/api/activities/2/link")

    assert (week_2.status_code, week_2.json()) == (
        409,
        {"detail": "Pick a session in the week of the activity."},
    )
    assert (lift.status_code, lift.json()) == (
        409,
        {"detail": "A run links to a run session, and a strength activity to a lifting session."},
    )
    assert (gone.status_code, gone.json()) == (
        404,
        {"detail": "This session is not in the active plan."},
    )
    assert missing.status_code == 422
    assert (before.status_code, before.json()) == (
        409,
        {"detail": "This activity is not in the active plan."},
    )


def test_the_link_of_an_unknown_activity_is_not_found(migrated_engine: Engine) -> None:
    with review_client_with(migrated_engine, FakeActivityFileSource()) as client:
        response = client.get("/api/activities/99/link")

    assert (response.status_code, response.json()) == (404, {"detail": "No such activity."})


def test_a_removal_after_a_rebuild_does_not_show_the_link_of_the_replaced_plan(
    migrated_engine: Engine,
) -> None:
    with link_client(migrated_engine) as (client, plan):
        # The rebuild keeps week 1, so the replaced plan holds a copy of the link.
        plans = SqlPlanStore(migrated_engine)
        linked = plans.get(plan.id)
        assert linked is not None
        kept = Proposal(linked.weeks, linked.sessions, linked.lifts)
        build = SqlPlanBuildStore(migrated_engine).start(HALF, FakeClock.START)
        pending = plans.add_pending(build.id, kept, STARTS_ON, 0, FakeClock.START)
        plans.approve(pending.id, FakeClock.START, kept)
        before = client.get("/api/plans").json()

        # A session of the replaced plan, as an old preview had it, is refused.
        stale = client.put("/api/activities/5/link", json={"session_id": plan.sessions[1].id})
        assert (stale.status_code, client.get("/api/plans").json()) == (404, before)
        client.put("/api/activities/5/link", json={"session_id": None})

        assert _listed(client)[5] == (None, True)


def test_the_database_keeps_one_lap_matching_for_each_activity(migrated_engine: Engine) -> None:
    store = SqlLapMatchingStore(migrated_engine)
    store.save(SavedLapMatching(1, 7, "warmup,1207,1,0", (0, 1, 1)))
    store.save(SavedLapMatching(1, 8, "warmup,1207,1,0", (0, 0, 1)))

    assert store.get(1) == SavedLapMatching(1, 8, "warmup,1207,1,0", (0, 0, 1))
    store.delete(1)
    assert store.get(1) is None


def test_laps_of_a_run_with_no_steps_cannot_be_matched_by_hand(migrated_engine: Engine) -> None:
    files = FakeActivityFileSource(RUN_FILE)
    with review_client_with(migrated_engine, files) as client:
        put = client.put("/api/activities/1/lap-steps", json={"matching": [0, 0]})
        reset = client.delete("/api/activities/1/lap-steps")
        missing = client.delete("/api/activities/9/lap-steps")

    assert put.status_code == 422
    assert reset.status_code == 200
    assert reset.json()["lap_steps"] is None
    assert missing.status_code == 404
