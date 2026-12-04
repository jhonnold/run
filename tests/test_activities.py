from dataclasses import replace
from datetime import date, timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine, text

from run_app.adapters.db import (
    SqlActivityFileStore,
    SqlActivityRouteStore,
    SqlActivityStore,
    SqlHeartRateZoneStore,
    SqlPlanBuildStore,
    SqlPlanStore,
    SqlResultStore,
    SqlSyncLog,
)
from run_app.adapters.fit import FitRecordingReader
from run_app.api.activities import review_manager, sync_manager
from run_app.app import build_app
from run_app.errors import GarminUnavailableError
from run_app.managers.pace_zones import PaceZoneManager
from run_app.managers.review import ReviewManager
from run_app.managers.sync import SyncManager
from run_app.models import (
    Activity,
    ActivityRoute,
    ActivityType,
    HeartRateZones,
    LatLon,
    Result,
    RunType,
    SessionState,
    StoredGarminKey,
)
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
from tests.plans import HALF, design_plan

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
