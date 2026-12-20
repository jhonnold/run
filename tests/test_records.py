from datetime import UTC, date, datetime

import pytest
from sqlalchemy import Engine

from run_app.adapters.db import SqlActivityStore, SqlBestEffortStore
from run_app.errors import BestEffortNotFoundError
from run_app.models import BestEffort, EffortDistance, EffortRecord
from tests.fakes import a_run, a_strength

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


def test_excluding_an_effort_that_does_not_exist_fails(migrated_engine: Engine) -> None:
    with pytest.raises(BestEffortNotFoundError):
        SqlBestEffortStore(migrated_engine).set_excluded(9, EffortDistance.MILE, excluded=True)
