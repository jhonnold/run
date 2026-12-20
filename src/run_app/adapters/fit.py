from __future__ import annotations

import io
import zipfile
from datetime import datetime
from typing import TYPE_CHECKING

from garmin_fit_sdk import Decoder, Stream, convert_timestamp_to_datetime

from run_app.models import Lap, LapIntensity, LatLon, Recording, Sample, SessionTotals

if TYPE_CHECKING:
    # The SDK ships the message types as stubs only, so they exist for type checks alone.
    from garmin_fit_sdk.mesgs import (  # pyright: ignore[reportMissingModuleSource]
        EventMesg,
        LapMesg,
        RecordMesg,
        SessionMesg,
    )

INTENSITIES = {intensity.value: intensity for intensity in LapIntensity}
DEGREES_PER_SEMICIRCLE = 180 / 2**31


class FitRecordingReader:
    """Read the laps, samples and totals of an activity file: a ZIP that holds one FIT file."""

    def read(self, content: bytes) -> Recording | None:
        """Return None for a file that holds no FIT file or cannot be read."""
        try:
            with zipfile.ZipFile(io.BytesIO(content)) as archive:
                names = [name for name in archive.namelist() if name.lower().endswith(".fit")]
                if not names:
                    return None
                data = archive.read(names[0])
        except zipfile.BadZipFile:
            return None
        decoder = Decoder(Stream.from_byte_array(bytearray(data)))
        if not decoder.is_fit():
            return None
        messages, errors = decoder.read()
        if errors:
            return None
        records = messages.get("record_mesgs", [])
        timer = _Timer(messages.get("event_mesgs", []), records)
        stamped = [record for record in records if "timestamp" in record]
        first = _moment(stamped[0]["timestamp"]) if stamped else None
        sessions = messages.get("session_mesgs", [])
        return Recording(
            laps=tuple(_lap(lap) for lap in messages.get("lap_mesgs", [])),
            samples=tuple(
                _sample(_moment(record["timestamp"]), record, timer, first) for record in stamped
            ),
            totals=_totals(sessions[0]) if sessions else SessionTotals(),
        )


def _moment(value: int | datetime) -> datetime:
    return value if isinstance(value, datetime) else convert_timestamp_to_datetime(value)


class _Timer:
    """Turn a clock time into timer time, which leaves out the pauses between stop and start."""

    def __init__(self, events: list[EventMesg], records: list[RecordMesg]) -> None:
        self._running: list[tuple[datetime, datetime | None]] = []
        started: datetime | None = None
        for event in events:
            if event.get("event") != "timer" or "timestamp" not in event:
                continue
            moment = _moment(event["timestamp"])
            kind = event.get("event_type")
            if kind == "start" and started is None:
                started = moment
            elif kind in {"stop", "stop_all"} and started is not None:
                self._running.append((started, moment))
                started = None
        if started is not None:
            self._running.append((started, None))
        if not self._running and records and "timestamp" in records[0]:
            self._running.append((_moment(records[0]["timestamp"]), None))

    def seconds(self, moment: datetime) -> float:
        total = 0.0
        for start, end in self._running:
            if moment <= start:
                break
            stop = moment if end is None else min(moment, end)
            total += (stop - start).total_seconds()
        return total


def _lap(lap: LapMesg) -> Lap:
    hr = lap.get("avg_heart_rate")
    intensity = lap.get("intensity")
    return Lap(
        timer_s=lap.get("total_timer_time", 0.0),
        distance_m=lap.get("total_distance", 0.0),
        average_hr=hr,
        intensity=INTENSITIES.get(intensity) if isinstance(intensity, str) else None,
    )


def _sample(moment: datetime, record: RecordMesg, timer: _Timer, first: datetime | None) -> Sample:
    altitude = record.get("enhanced_altitude", record.get("altitude"))
    return Sample(
        timer_s=timer.seconds(moment),
        elapsed_s=(moment - first).total_seconds() if first is not None else None,
        distance_m=record.get("distance"),
        heart_rate=record.get("heart_rate"),
        altitude_m=altitude,
        position=_position(record),
    )


def _position(record: RecordMesg) -> LatLon | None:
    """The position in degrees. A record without both coordinates has none, never (0, 0)."""
    lat = record.get("position_lat")
    lon = record.get("position_long")
    if lat is None or lon is None:
        return None
    return LatLon(lat * DEGREES_PER_SEMICIRCLE, lon * DEGREES_PER_SEMICIRCLE)


def _totals(session: SessionMesg) -> SessionTotals:
    cadence = session.get("avg_running_cadence")
    if cadence is not None:
        # The watch counts one foot. Garmin Connect shows steps of both feet.
        cadence = round((cadence + session.get("avg_fractional_cadence", 0.0)) * 2)
    return SessionTotals(
        max_hr=session.get("max_heart_rate"),
        ascent_m=session.get("total_ascent"),
        cadence_spm=cadence,
    )
