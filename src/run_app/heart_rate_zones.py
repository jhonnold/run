"""The heart rate zone that each pace zone aims at.

An easy run stays in zones 1 to 3, under the floor of zone 4, as the easy run check does. A
threshold run aims at zone 4 and an interval run at zone 5. A repetition run has no target: its
reps are too short for the heart rate to settle.
"""

from collections.abc import Sequence

from run_app.models import HeartRateTarget, PaceZoneName

TARGET_ZONES: dict[PaceZoneName, tuple[int, int]] = {
    PaceZoneName.EASY: (1, 3),
    PaceZoneName.THRESHOLD: (4, 4),
    PaceZoneName.INTERVAL: (5, 5),
}
"""The lowest and highest heart rate zone of each pace zone that has a target."""


def heart_rate_targets(floors_bpm: Sequence[int]) -> tuple[HeartRateTarget, ...]:
    """The target of each pace zone that has one, from the floors of heart rate zones 1 to 5."""
    return tuple(
        HeartRateTarget(
            pace_zone=name,
            low_zone=low,
            high_zone=high,
            low_bpm=floors_bpm[low - 1] if low > 1 else None,
            high_bpm=floors_bpm[high] - 1 if high < len(floors_bpm) else None,
        )
        for name, (low, high) in TARGET_ZONES.items()
    )
