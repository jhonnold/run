import pytest

from run_app.adapters.fit import FitRecordingReader
from run_app.models import Lap, LapIntensity, SessionTotals
from tests.fit_files import START_LON, FitLap, north_of_start, recorded_run, zipped

INTERVALS = (
    FitLap("warmup", 1609.34, 576.0, 131),
    FitLap("active", 1000.0, 287.0, 161),
    FitLap("rest", 200.0, 90.0, 140),
    FitLap("active", 1000.0, 286.0, 165),
    FitLap("cooldown", 0.0, 2.0, 150),
)


def test_the_reader_keeps_every_lap_with_its_intensity() -> None:
    recording = FitRecordingReader().read(recorded_run(INTERVALS))

    assert recording is not None
    assert recording.laps == (
        Lap(576.0, 1609.34, 131, LapIntensity.WARMUP),
        Lap(287.0, 1000.0, 161, LapIntensity.ACTIVE),
        Lap(90.0, 200.0, 140, LapIntensity.REST),
        Lap(286.0, 1000.0, 165, LapIntensity.ACTIVE),
        Lap(2.0, 0.0, 150, LapIntensity.COOLDOWN),
    )
    assert recording.totals == SessionTotals(max_hr=165, ascent_m=26, cadence_spm=161)


def test_the_samples_leave_out_a_pause_from_the_timer_and_keep_it_in_the_elapsed_time() -> None:
    laps = (FitLap("interval", 1609.34, 560.0, 136), FitLap("interval", 1609.34, 550.0, 151))

    recording = FitRecordingReader().read(recorded_run(laps, pause=(300.0, 60.0)))

    assert recording is not None
    last = recording.samples[-1]
    assert last.timer_s == pytest.approx(1110.0, abs=1)
    # 1170 s of clock time less the 10 s before the first record.
    assert last.elapsed_s == pytest.approx(1160.0, abs=1)
    assert last.distance_m == pytest.approx(3218.68)
    assert last.heart_rate == 151
    assert last.altitude_m == pytest.approx(332.2, abs=0.1)
    assert last.position is None


def test_the_samples_hold_positions_in_degrees_once_gps_starts() -> None:
    laps = (FitLap("active", 1000.0, 300.0, 150),)

    recording = FitRecordingReader().read(recorded_run(laps, gps_from_m=500.0))

    assert recording is not None
    before = [s for s in recording.samples if s.distance_m is not None and s.distance_m < 500]
    assert before
    assert all(s.position is None for s in before)
    last = recording.samples[-1].position
    assert last is not None
    assert last.lat == pytest.approx(north_of_start(1000.0), abs=1e-6)
    assert last.lon == pytest.approx(START_LON, abs=1e-6)


@pytest.mark.parametrize(
    "content",
    [
        zipped(b"<gpx></gpx>", name="activity.gpx"),
        zipped(b"not a fit file"),
        b"not a zip",
    ],
    ids=["gpx only", "not fit", "not a zip"],
)
def test_a_file_with_no_readable_fit_gives_none(content: bytes) -> None:
    assert FitRecordingReader().read(content) is None
