from datetime import date, timedelta

import pytest

from run_app.plan import plan_start, week_count, week_of


@pytest.mark.parametrize(
    ("today", "start"),
    [
        (date(2026, 12, 4), date(2026, 12, 7)),
        (date(2026, 12, 6), date(2026, 12, 7)),
        (date(2026, 12, 7), date(2026, 12, 14)),
    ],
)
def test_a_plan_starts_the_next_monday(today: date, start: date) -> None:
    assert plan_start(today) == start


@pytest.mark.parametrize("today", [date(2026, 12, 4), date(2026, 12, 7)])
def test_an_event_16_weeks_away_gives_16_weeks(today: date) -> None:
    starts_on = plan_start(today)

    assert week_count(starts_on, today + timedelta(weeks=16)) == 16


def test_the_event_week_is_the_last_week() -> None:
    starts_on = date(2026, 12, 7)
    sunday = date(2027, 3, 28)

    assert week_count(starts_on, sunday) == 16
    assert week_count(starts_on, sunday - timedelta(days=6)) == 16
    assert week_of(starts_on, sunday) == 16
    assert week_of(starts_on, starts_on) == 1
