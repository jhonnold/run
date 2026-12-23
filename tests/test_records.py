from dataclasses import replace
from datetime import UTC, date, datetime

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine

from run_app.adapters.db import SqlActivityStore, SqlBestEffortStore
from run_app.adapters.fit import FitRecordingReader
from run_app.api.records import records_manager
from run_app.app import build_app
from run_app.errors import BestEffortNotFoundError
from run_app.managers.records import RecordsManager
from run_app.managers.settings import SettingsManager
from run_app.models import (
    ActivityFile,
    BestEffort,
    EffortDistance,
    EffortRecord,
    RunEffort,
    Weekday,
)
from run_app.units import METERS_PER_MILE
from tests.fakes import FakeSettingsStore, a_run, a_strength
from tests.fit_files import FitLap, recorded_run

NOW = datetime(2026, 12, 20, 12, tzinfo=UTC)


def test_the_store_lists_unscanned_runs_newest_first(migrated_engine: Engine) -> None:
    SqlActivityStore(migrated_engine).upsert(
        [a_run(1, 1), a_run(2, 3), a_run(3, 2), a_strength(4, date(2026, 11, 4), 30)]
    )
    store = SqlBestEffortStore(migrated_engine)
    store.save(2, [], NOW)

    assert store.missing_runs(10) == [3, 1]
    assert store.missing_runs(1) == [3]
    assert store.scanned() == 1


def test_the_store_ranks_efforts_and_keeps_an_exclusion_across_a_rescan(
    migrated_engine: Engine,
) -> None:
    runs = [a_run(1, 1), a_run(2, 2), a_run(3, 3)]
    SqlActivityStore(migrated_engine).upsert(runs)
    store = SqlBestEffortStore(migrated_engine)
    for run, seconds in zip(runs, (330.0, 310.0, 320.0), strict=True):
        store.save(run.garmin_id, [BestEffort(EffortDistance.MILE, seconds)], NOW)

    store.set_excluded(2, EffortDistance.MILE, excluded=True)
    store.save(2, [BestEffort(EffortDistance.MILE, 305.0)], NOW)

    assert store.top(EffortDistance.MILE, 2) == [
        EffortRecord(runs[2], 320.0),
        EffortRecord(runs[0], 330.0),
    ]
    assert store.excluded(EffortDistance.MILE) == [EffortRecord(runs[1], 305.0)]
    assert store.top(EffortDistance.FIVE_K, 10) == []

    store.set_excluded(2, EffortDistance.MILE, excluded=False)

    assert store.top(EffortDistance.MILE, 1) == [EffortRecord(runs[1], 305.0)]
    assert store.excluded(EffortDistance.MILE) == []


def test_the_store_lists_the_efforts_of_a_run_with_their_ranks(migrated_engine: Engine) -> None:
    SqlActivityStore(migrated_engine).upsert([a_run(n, n) for n in range(1, 5)])
    store = SqlBestEffortStore(migrated_engine)
    for n in range(1, 5):
        # Run 1 is the fastest. Saved longest first, to check the order.
        efforts = [
            BestEffort(EffortDistance.FIVE_K, 1200.0 + n),
            BestEffort(EffortDistance.MILE, 300.0 + n),
        ]
        store.save(n, efforts, NOW)
    # An effort of a run that is no longer stored does not count.
    store.save(9, [BestEffort(EffortDistance.MILE, 250.0)], NOW)
    store.set_excluded(1, EffortDistance.MILE, excluded=True)

    assert store.of_run(1, 2) == [
        RunEffort(EffortDistance.MILE, 301.0, excluded=True),
        RunEffort(EffortDistance.FIVE_K, 1201.0, rank=1),
    ]
    assert [(e.distance, e.rank) for e in store.of_run(3, 2)] == [
        (EffortDistance.MILE, 2),
        (EffortDistance.FIVE_K, None),
    ]
    assert store.of_run(8, 2) == []


def test_excluding_an_effort_that_does_not_exist_fails(migrated_engine: Engine) -> None:
    with pytest.raises(BestEffortNotFoundError):
        SqlBestEffortStore(migrated_engine).set_excluded(9, EffortDistance.MILE, excluded=True)


class FakeFiles:
    """Activity files by Garmin id. A missing id is a file that Garmin cannot send yet."""

    def __init__(self, files: dict[int, bytes | None]) -> None:
        self.files = files
        self.asked: list[int] = []

    def activity_file(self, garmin_id: int) -> ActivityFile | None:
        self.asked.append(garmin_id)
        if garmin_id not in self.files:
            return None
        return ActivityFile(garmin_id, NOW, self.files[garmin_id])


TWO_MILES_GPS = recorded_run((FitLap("active", 2 * METERS_PER_MILE, 800.0, 150),), gps_from_m=0.0)


def manager_with(
    engine: Engine, files: FakeFiles, settings: FakeSettingsStore | None = None
) -> RecordsManager:
    return RecordsManager(
        SqlBestEffortStore(engine),
        files,
        FitRecordingReader(),
        SqlActivityStore(engine),
        settings=SettingsManager(settings or FakeSettingsStore()),
        now=lambda: NOW,
    )


def test_the_job_scans_runs_newest_first_and_stops_at_a_file_garmin_cannot_send(
    migrated_engine: Engine,
) -> None:
    SqlActivityStore(migrated_engine).upsert([a_run(n, n) for n in range(1, 5)])
    # Run 4 has a GPS file, run 3 no file at all, run 2 a file Garmin cannot send yet.
    files = FakeFiles({4: TWO_MILES_GPS, 3: None, 1: TWO_MILES_GPS})
    manager = manager_with(migrated_engine, files)

    manager.record_missing_efforts(10)
    records = manager.records()

    assert files.asked == [4, 3, 2]
    assert (records.scanned_runs, records.runs) == (2, 4)
    mile = records.efforts[2]
    assert mile.distance is EffortDistance.MILE
    assert [(r.activity.garmin_id, r.elapsed_s) for r in mile.top] == [
        (4, pytest.approx(400.0, abs=1))
    ]
    assert records.efforts[-1].top == ()


def test_an_excluded_effort_leaves_the_top_list_until_restored(migrated_engine: Engine) -> None:
    SqlActivityStore(migrated_engine).upsert([a_run(1, 1)])
    manager = manager_with(migrated_engine, FakeFiles({1: TWO_MILES_GPS}))
    manager.record_missing_efforts(10)

    manager.exclude(1, EffortDistance.MILE, excluded=True)
    excluded = manager.records().efforts[2]
    manager.exclude(1, EffortDistance.MILE, excluded=False)
    restored = manager.records().efforts[2]

    assert (len(excluded.top), len(excluded.excluded)) == (0, 1)
    assert (len(restored.top), len(restored.excluded)) == (1, 0)


@pytest.mark.parametrize(
    ("week_start", "weeks"),
    [
        (Weekday.MONDAY, [(date(2026, 11, 2), 2), (date(2026, 10, 26), 1)]),
        (Weekday.SUNDAY, [(date(2026, 11, 1), 3)]),
    ],
)
def test_the_most_distance_counts_calendar_weeks_from_the_chosen_day(
    migrated_engine: Engine, week_start: Weekday, weeks: list[tuple[date, int]]
) -> None:
    # Sunday 1, Monday 2 and Tuesday 3 November, and a longer run in January 2027.
    runs = [a_run(1, 1), a_run(2, 2), a_run(3, 3)]
    january = replace(a_run(4, 3), started_at_local=datetime(2027, 1, 5, 7), distance_m=30000.0)  # noqa: DTZ001 - local time
    SqlActivityStore(migrated_engine).upsert([*runs, january, a_strength(5, date(2026, 11, 2), 30)])
    settings = FakeSettingsStore()
    settings.week_start = week_start

    records = manager_with(migrated_engine, FakeFiles({}), settings).records()

    assert [(w.starts_on, w.runs) for w in records.weeks][1:] == weeks
    assert [(m.starts_on, m.runs) for m in records.months] == [
        (date(2027, 1, 1), 1),
        (date(2026, 11, 1), 3),
    ]
    assert [y.distance_m for y in records.years] == [30000.0, 3 * 6470.0]
    assert [a.garmin_id for a in records.longest_by_distance][:1] == [4]
    assert records.runs == 4


def test_the_api_lists_the_records_and_excludes_and_restores_an_effort(
    migrated_engine: Engine,
) -> None:
    SqlActivityStore(migrated_engine).upsert([a_run(1, 1)])
    manager = manager_with(migrated_engine, FakeFiles({1: TWO_MILES_GPS}))
    manager.record_missing_efforts(10)
    app = build_app()
    app.dependency_overrides[records_manager] = lambda: manager

    with TestClient(app) as client:
        body = client.get("/api/records").json()
        excluded = client.put("/api/records/efforts/1/mile/excluded")
        restored = client.delete("/api/records/efforts/1/mile/excluded")
        missing = client.put("/api/records/efforts/1/marathon/excluded")
        unknown = client.put("/api/records/efforts/1/7k/excluded")

    mile = body["efforts"][2]
    assert (mile["distance"], mile["distance_m"]) == ("mile", METERS_PER_MILE)
    assert mile["top"][0]["activity"]["garmin_id"] == 1
    assert mile["top"][0]["elapsed_s"] == pytest.approx(400.0, abs=1)
    assert (body["scanned_runs"], body["runs"]) == (1, 1)
    assert body["weeks"] == [{"starts_on": "2026-10-26", "distance_m": 6470.0, "runs": 1}]
    after = excluded.json()["efforts"][2]
    assert (len(after["top"]), len(after["excluded"])) == (0, 1)
    assert len(restored.json()["efforts"][2]["top"]) == 1
    assert (missing.status_code, unknown.status_code) == (404, 422)
