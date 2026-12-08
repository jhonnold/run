"""The trigger function, with fixed data that fires each trigger and data that does not.

The zones have whole-second bounds and the activities 1000 m, so each boundary is exact.
"""

from dataclasses import replace
from datetime import UTC, date, datetime, time, timedelta

import pytest

from run_app.links import rep_score
from run_app.models import (
    Activity,
    ActivityType,
    HeartRateCheck,
    Lap,
    NoCheck,
    PaceCheck,
    PaceZone,
    PaceZoneName,
    PaceZones,
    Plan,
    PlanKind,
    PlanState,
    RepVerdict,
    Result,
    ReviewLap,
    RunSession,
    RunType,
    SessionState,
    TriggerKind,
)
from run_app.plan import ZONE_OF
from run_app.triggers import fired_triggers, not_measured, session_check
from tests.plans import HALF, STARTS_ON

Z = PaceZoneName
ZONES = PaceZones(
    Result(5000, 1200, date(2026, 11, 1), "5K"),
    50.0,
    (PaceZone(Z.EASY, 400, 340), PaceZone(Z.THRESHOLD, 280, 270), PaceZone(Z.INTERVAL, 255, 250)),
)
FLOORS = (100, 120, 135, 151, 178)
"""The top of zone 3 is 151 bpm."""
WED = STARTS_ON + timedelta(days=2)
NOW = datetime.combine(WED + timedelta(days=1), time(7))
"""Thursday 07:00, the morning after Wednesday."""
MISSED, PARTIAL, PACE, HR = (
    TriggerKind.MISSED,
    TriggerKind.PARTIAL,
    TriggerKind.PACE,
    TriggerKind.HEART_RATE,
)
RepPace = float | tuple[float, float]


def _session(
    run_type: RunType,
    on: date = WED,
    state: SessionState = SessionState.MISSED,
    km: float = 1,
    activity: Activity | None = None,
) -> RunSession:
    return RunSession(on, run_type, km * 1000, ZONE_OF[run_type], "", 1, state, activity)


def _ran(seconds: float, km: float = 1, hr: int | None = None, gid: int = 42) -> Activity:
    start = datetime.combine(WED, time(6))
    return Activity(
        gid, ActivityType.RUN, "", start, start.replace(tzinfo=UTC), seconds, km * 1000, hr
    )


def _linked(
    run_type: RunType, seconds: float, *, km: float = 1, hr: int | None = None, done_km: float = 1
) -> RunSession:
    state = SessionState.PARTIAL if done_km < 0.8 * km else SessionState.COMPLETED
    return _session(run_type, state=state, km=km, activity=_ran(seconds, done_km, hr))


def _plan(*sessions: RunSession) -> Plan:
    at = datetime(2026, 12, 1, tzinfo=UTC)
    return Plan(1, PlanKind.EVENT, PlanState.ACTIVE, HALF, STARTS_ON, 0, (), sessions, at)


def _kinds(
    *sessions: RunSession, now: datetime = NOW, reps: list[ReviewLap] | None = None
) -> list[TriggerKind]:
    checks = {
        s.activity.garmin_id: session_check(s, reps, ZONES, FLOORS)
        for s in sessions
        if s.activity is not None
    }
    return [t.kind for t in fired_triggers(_plan(*sessions), now, checks)]


def _reps(*paces: RepPace) -> list[ReviewLap]:
    """Threshold reps of 500 m at a pace in s/km, or of (seconds, metres), between unscored laps."""
    zone = ZONES.zones[1]
    laps = [Lap(*p) if isinstance(p, tuple) else Lap(p / 2, 500) for p in paces]
    reps = [ReviewLap("Rep", x.distance_m, x.timer_s, score=rep_score(x, zone)) for x in laps]
    return [ReviewLap("Warm-up", 1000, 200), *reps, ReviewLap("Recovery", 400, 300)]


@pytest.mark.parametrize(
    ("session", "now", "fires"),
    [
        pytest.param(_session(RunType.THRESHOLD), NOW.replace(hour=5, minute=59), False, id="5:59"),
        pytest.param(_session(RunType.THRESHOLD), NOW.replace(hour=6), True, id="06:00"),
        pytest.param(_session(RunType.INTERVAL), NOW, True, id="interval"),
        pytest.param(_session(RunType.REPETITION), NOW, True, id="repetition"),
        pytest.param(_session(RunType.LONG), NOW, True, id="long"),
        pytest.param(_session(RunType.EASY), NOW + timedelta(days=3), False, id="easy"),
        pytest.param(_session(RunType.RACE), NOW, False, id="race"),
        pytest.param(
            _session(RunType.THRESHOLD, state=SessionState.SKIPPED), NOW, False, id="skipped"
        ),
        # The event plan's long run after the event, skipped as the recovery block starts.
        pytest.param(
            _session(RunType.LONG, state=SessionState.SKIPPED), NOW, False, id="skipped long"
        ),
        pytest.param(_session(RunType.THRESHOLD, on=WED - timedelta(6)), NOW, True, id="7 back"),
        pytest.param(_session(RunType.THRESHOLD, on=WED - timedelta(7)), NOW, False, id="8 back"),
    ],
)
def test_a_missed_hard_session_or_long_run_fires_the_morning_after(
    session: RunSession, now: datetime, *, fires: bool
) -> None:
    assert _kinds(session, now=now) == ([MISSED] if fires else [])


def test_an_activity_that_the_runner_unlinked_leaves_its_session_missed() -> None:
    """The session fires MISSED once the link is gone; the activity's own check fires nothing."""
    session, unlinked = _session(RunType.THRESHOLD), _ran(300, 0.5)
    check = session_check(
        replace(session, state=SessionState.PARTIAL, activity=unlinked), None, ZONES, FLOORS
    )
    assert check.fired == (PARTIAL,)

    triggers = fired_triggers(_plan(session), NOW, {unlinked.garmin_id: check})

    assert [(t.kind, t.key, t.check) for t in triggers] == [
        (MISSED, "missed:2026-12-09:threshold", None)
    ]


@pytest.mark.parametrize(
    ("session", "fired"),
    [
        pytest.param(_linked(RunType.LONG, 6500, km=20, done_km=15.9), [PARTIAL], id="long"),
        pytest.param(_linked(RunType.THRESHOLD, 1500, km=8, done_km=6), [PARTIAL], id="hard"),
        pytest.param(_linked(RunType.LONG, 7000, km=20, done_km=16), [], id="80 percent"),
        pytest.param(_linked(RunType.EASY, 1500, km=8, done_km=4), [], id="easy"),
        pytest.param(_linked(RunType.EASY, 1200, km=8, done_km=4), [PACE], id="easy too fast"),
    ],
)
def test_a_partial_hard_session_or_long_run_fires(
    session: RunSession, fired: list[TriggerKind]
) -> None:
    assert _kinds(session) == fired


def test_a_manual_link_that_is_partial_fires_on_its_activity() -> None:
    session = replace(_linked(RunType.LONG, 6500, km=20, done_km=15), manual_link=True)

    (trigger,) = fired_triggers(
        _plan(session), NOW, {42: session_check(session, None, ZONES, FLOORS)}
    )

    assert (trigger.kind, trigger.key, trigger.session) == (PARTIAL, "activity:42", session)


@pytest.mark.parametrize(
    ("run_type", "seconds", "off", "direction", "fires"),
    [
        pytest.param(RunType.EASY, 324, 16, RepVerdict.FAST, True, id="16 fast"),
        pytest.param(RunType.EASY, 325, 15, RepVerdict.FAST, False, id="15 fast"),
        pytest.param(RunType.LONG, 324, 16, RepVerdict.FAST, True, id="long 16 fast"),
        pytest.param(RunType.EASY, 370, 0, RepVerdict.IN_ZONE, False, id="in zone"),
        pytest.param(RunType.EASY, 460, 60, RepVerdict.SLOW, False, id="60 slow"),
    ],
)
def test_an_easy_run_or_long_run_fires_when_its_average_is_too_fast(
    run_type: RunType, seconds: int, off: int, direction: RepVerdict, *, fires: bool
) -> None:
    session = _linked(run_type, seconds)

    pace = session_check(session, None, ZONES, FLOORS).pace

    assert pace == PaceCheck("average", Z.EASY, seconds, off, direction, 15, fires)
    assert _kinds(session) == ([PACE] if fires else [])


@pytest.mark.parametrize(
    ("paces", "pace", "off", "direction", "fires"),
    [
        pytest.param((290, 292), 291, 11, RepVerdict.SLOW, True, id="11 slow"),
        pytest.param((258, 260), 259, 11, RepVerdict.FAST, True, id="11 fast"),
        pytest.param(((288, 1000), 294), 290, 10, RepVerdict.SLOW, False, id="10 slow"),
        pytest.param((259, 261), 260, 10, RepVerdict.FAST, False, id="10 fast"),
        pytest.param((275, 260, 290), 275, 0, RepVerdict.IN_ZONE, False, id="links seed"),
    ],
)
def test_the_reps_of_a_hard_session_fire_together_when_off_their_zone(
    paces: tuple[RepPace, ...], pace: float, off: float, direction: RepVerdict, *, fires: bool
) -> None:
    session = _linked(RunType.THRESHOLD, 1800, km=8, done_km=8)
    reps = _reps(*paces)

    check = session_check(session, reps, ZONES, FLOORS).pace

    assert check == PaceCheck("reps", Z.THRESHOLD, pace, off, direction, 10, fires)
    assert _kinds(session, reps=reps) == ([PACE] if fires else [])


@pytest.mark.parametrize("reps", [None, [ReviewLap("Lap 1", 1000, 200)]], ids=["no file", "no rep"])
def test_a_hard_session_has_no_pace_check_without_scored_reps(reps: list[ReviewLap] | None) -> None:
    session = _linked(RunType.THRESHOLD, 100, km=8, done_km=8, hr=190)

    assert session_check(session, reps, ZONES, FLOORS).pace is None
    assert _kinds(session, reps=reps) == []


@pytest.mark.parametrize(
    ("run_type", "hr", "fires"),
    [
        pytest.param(RunType.EASY, 157, True, id="6 over"),
        pytest.param(RunType.EASY, 156, False, id="5 over"),
        pytest.param(RunType.LONG, 157, True, id="long 6 over"),
    ],
)
def test_an_easy_run_or_long_run_fires_when_its_heart_rate_is_too_high(
    run_type: RunType, hr: int, *, fires: bool
) -> None:
    session = _linked(run_type, 370, hr=hr)

    check = session_check(session, None, ZONES, FLOORS).heart_rate

    assert check == HeartRateCheck(hr, 151, hr - 151, 5, fires)
    assert _kinds(session) == ([HR] if fires else [])


def test_heart_rate_and_pace_are_not_checked_on_a_hard_session_or_without_data() -> None:
    easy = _linked(RunType.EASY, 370, hr=180)

    assert (
        session_check(_linked(RunType.THRESHOLD, 1800, hr=180), None, ZONES, FLOORS).heart_rate
        is None
    )
    assert session_check(_linked(RunType.EASY, 370), None, ZONES, FLOORS).heart_rate is None
    assert session_check(easy, None, ZONES, None).heart_rate is None
    assert session_check(easy, None, None, FLOORS).pace is None


def test_a_race_or_an_unlinked_session_has_no_check() -> None:
    race = _linked(RunType.RACE, 100, hr=190)

    assert session_check(race, _reps(200, 200), ZONES, FLOORS).fired == ()
    assert session_check(_session(RunType.EASY), None, ZONES, FLOORS).fired == ()
    assert _kinds(race, reps=_reps(200, 200)) == []


def test_one_activity_fires_one_trigger_with_every_fact() -> None:
    session = _linked(RunType.LONG, 3000, km=20, done_km=10, hr=170)

    (trigger,) = fired_triggers(
        _plan(session), NOW, {42: session_check(session, None, ZONES, FLOORS)}
    )

    assert trigger.kind is PARTIAL
    assert trigger.check is not None
    assert trigger.check.fired == (PARTIAL, PACE, HR)


def test_triggers_come_by_date_with_their_keys() -> None:
    missed = _session(RunType.THRESHOLD)
    long_run = replace(_linked(RunType.LONG, 3000, km=20, done_km=10), on=WED - timedelta(1))
    checks = {42: session_check(long_run, None, ZONES, FLOORS)}

    triggers = fired_triggers(_plan(missed, long_run), NOW, checks)

    assert [(t.kind, t.key) for t in triggers] == [
        (PARTIAL, "activity:42"),
        (MISSED, "missed:2026-12-09:threshold"),
    ]


def test_a_session_whose_zone_is_missing_has_no_pace_zones_as_its_reason() -> None:
    """The zones here have no repetition zone."""
    session, reps = _linked(RunType.REPETITION, 1800, km=8, done_km=8), _reps(200, 200)

    check = session_check(session, reps, ZONES, FLOORS)

    assert not_measured(session, reps, ZONES, FLOORS, check)[0] is NoCheck.NO_PACE_ZONES
