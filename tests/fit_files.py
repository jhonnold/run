"""Activity files built with the FIT SDK encoder, so that no recorded file with GPS is in git."""

import io
import zipfile
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from garmin_fit_sdk import Encoder, Profile

START = datetime(2026, 11, 3, 13, 8, 4, tzinfo=UTC)
SAMPLE_EVERY_S = 10
START_LAT = 40.0
START_LON = -74.0
METERS_PER_DEGREE_LAT = 111_320
SEMICIRCLES_PER_DEGREE = 2**31 / 180


@dataclass(frozen=True)
class FitLap:
    intensity: str
    distance_m: float
    timer_s: float
    average_hr: int


def recorded_run(
    laps: Sequence[FitLap],
    pause: tuple[float, float] | None = None,
    gps_from_m: float | None = None,
) -> bytes:
    """A ZIP that holds a FIT file of a run at an even pace within each lap.

    `pause` is (timer time when the timer stops, seconds stopped). With `gps_from_m`, the
    records from that distance on hold a position on a line due north from START_LAT, START_LON.
    """
    pause_at, pause_s = pause if pause is not None else (float("inf"), 0.0)

    def clock(timer_s: float) -> datetime:
        return START + timedelta(seconds=timer_s + (pause_s if timer_s >= pause_at else 0.0))

    encoder = _encoder()
    _write(encoder, "EVENT", {"timestamp": START, "event": "timer", "event_type": "start"})
    timer_s = 0.0
    distance_m = 0.0
    for lap in laps:
        steps = max(1, round(lap.timer_s / SAMPLE_EVERY_S))
        for step in range(1, steps + 1):
            t = timer_s + lap.timer_s * step / steps
            if pause is not None and t - lap.timer_s / steps < pause_at <= t:
                _write(
                    encoder,
                    "EVENT",
                    {
                        "timestamp": clock(pause_at - 0.001),
                        "event": "timer",
                        "event_type": "stop_all",
                    },
                )
                _write(
                    encoder,
                    "EVENT",
                    {"timestamp": clock(pause_at), "event": "timer", "event_type": "start"},
                )
            d = distance_m + lap.distance_m * step / steps
            record: dict[str, object] = {
                "timestamp": clock(t),
                "distance": d,
                "heart_rate": lap.average_hr,
                "enhanced_altitude": 300 + d / 100,
            }
            if gps_from_m is not None and d >= gps_from_m:
                record["position_lat"] = semicircles(north_of_start(d))
                record["position_long"] = semicircles(START_LON)
            _write(encoder, "RECORD", record)
        _write(
            encoder,
            "LAP",
            {
                "timestamp": clock(timer_s + lap.timer_s),
                "start_time": clock(timer_s),
                "total_timer_time": lap.timer_s,
                "total_distance": lap.distance_m,
                "avg_heart_rate": lap.average_hr,
                "intensity": lap.intensity,
            },
        )
        timer_s += lap.timer_s
        distance_m += lap.distance_m
    end = clock(timer_s)
    _write(encoder, "EVENT", {"timestamp": end, "event": "timer", "event_type": "stop_all"})
    _write(
        encoder,
        "SESSION",
        {
            "timestamp": end,
            "start_time": START,
            "sport": "running",
            "total_timer_time": timer_s,
            "total_distance": distance_m,
            "max_heart_rate": max(lap.average_hr for lap in laps),
            "total_ascent": 26,
            "avg_cadence": 80,  # Decoded as avg_running_cadence for a run.
            "avg_fractional_cadence": 0.5,
        },
    )
    return zipped(encoder.close())


def north_of_start(distance_m: float) -> float:
    """The latitude `distance_m` due north of the start."""
    return START_LAT + distance_m / METERS_PER_DEGREE_LAT


def semicircles(degrees: float) -> int:
    return round(degrees * SEMICIRCLES_PER_DEGREE)


def zipped(content: bytes, name: str = "24951635703_ACTIVITY.fit") -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr(name, content)
    return buffer.getvalue()


def _encoder() -> Encoder:
    encoder = Encoder()
    _write(
        encoder,
        "FILE_ID",
        {"manufacturer": "development", "product": 1, "time_created": START, "type": "activity"},
    )
    return encoder


def _write(encoder: Encoder, name: str, values: dict[str, object]) -> None:
    encoder.on_mesg(Profile["mesg_num"][name], values)
