from datetime import date

import pytest

from run_app.errors import ActivityNotFoundError, GarminUnavailableError
from run_app.managers.review import ReviewManager
from run_app.managers.splits import METERS_PER_MILE, mile_splits
from run_app.models import (
    Activity,
    ActivityFile,
    ActivityType,
    FileState,
    Lap,
    LapIntensity,
    Recording,
    ReviewLap,
    RunReview,
    Sample,
    SessionTotals,
    StoredGarminKey,
)
from tests.fakes import (
    FakeActivityFileSource,
    FakeActivityFileStore,
    FakeActivityLookup,
    FakeClock,
    FakeGarminKeyStore,
    FakeRecordingReader,
    a_run,
)

KEY = StoredGarminKey(api_key="key", expires_on=date(2027, 10, 3))
TOTALS = SessionTotals(max_hr=175, ascent_m=26, cadence_spm=162)
RECORDING = Recording(
    laps=(Lap(600.0, 1609.344, 140, LapIntensity.INTERVAL),),
    samples=(Sample(0.0, 0.0), Sample(600.0, 1609.344)),
    totals=TOTALS,
)
RUN = a_run(1, 24)
LIFT = Activity(
    garmin_id=2,
    type=ActivityType.STRENGTH,
    name="Strength",
    started_at_local=RUN.started_at_local,
    started_at_utc=RUN.started_at_utc,
    duration_s=2358.0,
)


def manager_with(
    source: FakeActivityFileSource,
    files: FakeActivityFileStore | None = None,
    key: StoredGarminKey | None = KEY,
    recording: Recording | None = RECORDING,
) -> ReviewManager:
    return ReviewManager(
        FakeActivityLookup(RUN, LIFT),
        files if files is not None else FakeActivityFileStore(),
        source,
        FakeRecordingReader(recording),
        FakeGarminKeyStore(key),
        now=FakeClock().now,
    )


def test_two_opens_download_the_file_once() -> None:
    source = FakeActivityFileSource()
    files = FakeActivityFileStore()
    manager = manager_with(source, files)

    first = manager.review(1)
    second = manager.review(1)

    assert source.downloads == [1]
    assert files.files[1] == ActivityFile(1, FakeClock.START, b"zip")
    assert first == second
    assert first.file == FileState.READ
    assert first.laps == (ReviewLap("Lap 1", 1609.344, 600.0, 140),)
    assert first.totals == TOTALS
    assert sum(split.distance_m for split in first.splits) == pytest.approx(RUN.distance_m)


def test_a_run_with_no_file_is_not_downloaded_again() -> None:
    source = FakeActivityFileSource(content=None)
    manager = manager_with(source)

    assert manager.review(1).file == FileState.NONE
    assert manager.review(1).file == FileState.NONE
    assert source.downloads == [1]


def test_a_file_with_nothing_to_read_shows_no_laps() -> None:
    review = manager_with(FakeActivityFileSource(), recording=None).review(1)

    assert review == RunReview(RUN, FileState.NONE)


def test_a_strength_activity_shows_no_laps_and_is_not_downloaded() -> None:
    source = FakeActivityFileSource()

    review = manager_with(source).review(2)

    assert review == RunReview(LIFT, FileState.NONE)
    assert source.downloads == []


def test_garmin_down_keeps_the_summary_and_tries_again() -> None:
    source = FakeActivityFileSource(error=GarminUnavailableError())
    files = FakeActivityFileStore()
    manager = manager_with(source, files)

    review = manager.review(1)

    assert (review.activity, review.file, review.laps) == (RUN, FileState.UNAVAILABLE, ())
    assert files.files == {}
    source.error = None
    assert manager.review(1).file == FileState.READ
    assert source.downloads == [1, 1]


def test_no_key_and_no_stored_file_is_unavailable() -> None:
    source = FakeActivityFileSource()

    assert manager_with(source, key=None).review(1).file == FileState.UNAVAILABLE
    assert source.downloads == []


def test_an_unknown_activity_raises() -> None:
    with pytest.raises(ActivityNotFoundError):
        manager_with(FakeActivityFileSource()).review(3)


def lap(intensity: LapIntensity) -> Lap:
    return Lap(300.0, 1000.0, 150, intensity)


@pytest.mark.parametrize(
    ("intensities", "names"),
    [
        (
            "warmup active rest active cooldown cooldown",
            ["Warm-up", "Rep 1", "Recovery", "Rep 2", "Cool-down", "Cool-down"],
        ),
        ("interval interval", ["Lap 1", "Lap 2"]),
    ],
    ids=["workout", "auto laps"],
)
def test_laps_are_named_by_workout_step_or_by_number(
    intensities: str,
    names: list[str],
) -> None:
    laps = tuple(lap(LapIntensity(i)) for i in intensities.split())
    recording = Recording(laps, (), SessionTotals())

    review = manager_with(FakeActivityFileSource(), recording=recording).review(1)

    assert [lap.name for lap in review.laps] == names


def even_run(miles: float, seconds_per_mile: float) -> list[Sample]:
    """Samples every 10 s at an even pace. HR is 140 in the first mile, then 160.

    The road climbs 10 m each mile.
    """
    samples: list[Sample] = []
    total_s = miles * seconds_per_mile
    t = 0.0
    while t <= total_s:
        distance = t / seconds_per_mile * METERS_PER_MILE
        hr = 140 if distance <= METERS_PER_MILE else 160
        samples.append(Sample(t, distance, hr, 300 + 10 * distance / METERS_PER_MILE))
        t += 10
    return samples


def test_the_splits_add_up_to_the_distance_and_the_time() -> None:
    distance_m = 2.5 * METERS_PER_MILE

    splits = mile_splits(even_run(2.5, 600), distance_m, 1500.0)

    assert [(s.distance_m, s.timer_s, s.average_hr) for s in splits] == [
        (METERS_PER_MILE, 600.0, 140),
        (METERS_PER_MILE, 600.0, 160),
        (METERS_PER_MILE / 2, 300.0, 160),
    ]
    assert [s.elevation_change_m for s in splits] == pytest.approx([10.0, 10.0, 5.0])
    assert sum(s.distance_m for s in splits) == distance_m
    assert sum(s.timer_s for s in splits) == 1500.0


def test_a_whole_number_of_miles_has_no_part_mile() -> None:
    splits = mile_splits(even_run(2, 500), 2 * METERS_PER_MILE, 1000.0)

    assert [(s.distance_m, s.timer_s) for s in splits] == [
        (METERS_PER_MILE, 500.0),
        (METERS_PER_MILE, 500.0),
    ]


def test_samples_with_no_distance_give_no_splits() -> None:
    assert mile_splits([Sample(0.0), Sample(10.0)], 1000.0, 10.0) == ()
