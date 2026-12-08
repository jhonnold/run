"""The trigger function: from the active plan and the checks of its linked runs, the triggers that
fire. It is pure: it never reads a store and never calls Claude or Garmin. The limits are in
`trigger_limits`. Only run sessions of the last 7 days count, never a race, and one activity fires
one trigger at most."""

from collections.abc import Mapping, Sequence
from datetime import date, datetime, time, timedelta
from typing import Literal

from run_app.guardrails import HARD_RUNS
from run_app.links import rep_score
from run_app.models import (
    Activity,
    HeartRateCheck,
    Lap,
    NoCheck,
    PaceCheck,
    PaceZone,
    PaceZones,
    Plan,
    RepVerdict,
    ReviewLap,
    RunSession,
    RunType,
    SessionCheck,
    SessionState,
    Trigger,
    TriggerKind,
)
from run_app.trigger_limits import (
    EASY_FAST_LIMIT_S_PER_KM,
    HR_LIMIT_BPM,
    LATE_UPLOAD_HOUR,
    LOOKBACK_DAYS,
    REP_LIMIT_S_PER_KM,
)

MISSED_RUNS = HARD_RUNS | {RunType.LONG}
"""The run types whose missed or partial session fires a trigger."""
AVERAGE_RUNS = frozenset({RunType.EASY, RunType.LONG})
"""The run types whose average pace and heart rate are checked."""
NO_CHECK = SessionCheck(partial=False, pace=None, heart_rate=None)


def missed_due(on: date, local_now: datetime) -> bool:
    """Whether a session missed on `on` counts at the local time `local_now` (no offset): from
    06:00 on the morning after its day."""
    return local_now >= datetime.combine(on + timedelta(days=1), time(LATE_UPLOAD_HOUR))


def easy_ceiling_bpm(floors_bpm: Sequence[int]) -> int:
    """The top of heart rate zone 3: the floor of zone 4."""
    return floors_bpm[3]


def session_check(
    session: RunSession,
    reps: Sequence[ReviewLap] | None,
    zones: PaceZones | None,
    hr_floors: Sequence[int] | None,
) -> SessionCheck:
    """Check the activity of a run session. `reps` are the laps of its stored activity file, and
    only those with a score count; None means no stored file. `hr_floors` are the floors of the
    heart rate zones of a run."""
    activity = session.activity
    if activity is None or session.run_type is RunType.RACE:
        return NO_CHECK
    zone = next((z for z in zones.zones if z.name == session.pace_zone), None) if zones else None
    partial = session.state is SessionState.PARTIAL and session.run_type in MISSED_RUNS
    if session.run_type not in AVERAGE_RUNS:
        scored = [lap for lap in reps or () if lap.score is not None]
        lap = Lap(sum(r.timer_s for r in scored), sum(r.distance_m for r in scored))
        return SessionCheck(partial, _pace(lap, zone, "reps", REP_LIMIT_S_PER_KM), None)
    lap = Lap(activity.duration_s, activity.distance_m or 0.0)
    pace = _pace(lap, zone, "average", EASY_FAST_LIMIT_S_PER_KM)
    return SessionCheck(partial, pace, _heart_rate(activity, hr_floors))


def _pace(
    lap: Lap, zone: PaceZone | None, basis: Literal["average", "reps"], limit: float
) -> PaceCheck | None:
    """The pace of `lap` against the zone. On the average, only a run that is too fast counts:
    a slow easy run never fires."""
    score = None if zone is None else rep_score(lap, zone)
    if zone is None or score is None:
        return None
    counts = basis == "reps" or score.verdict is RepVerdict.FAST
    pace = lap.timer_s * 1000 / lap.distance_m
    fired = counts and score.off_s_per_km > limit
    return PaceCheck(basis, zone.name, pace, score.off_s_per_km, score.verdict, limit, fired)


def _heart_rate(activity: Activity, hr_floors: Sequence[int] | None) -> HeartRateCheck | None:
    if activity.average_hr is None or hr_floors is None:
        return None
    ceiling = easy_ceiling_bpm(hr_floors)
    over = activity.average_hr - ceiling
    return HeartRateCheck(activity.average_hr, ceiling, over, HR_LIMIT_BPM, over > HR_LIMIT_BPM)


def not_measured(
    session: RunSession,
    reps: Sequence[ReviewLap] | None,
    zones: PaceZones,
    hr_floors: Sequence[int] | None,
    check: SessionCheck,
) -> tuple[NoCheck | None, NoCheck | None]:
    """Why `session_check` measured no pace and no heart rate on a linked run, when it did not.
    The pace zones are known, but they may lack the session's zone."""
    hard = session.run_type not in AVERAGE_RUNS
    pace = None
    if check.pace is None:
        if all(z.name != session.pace_zone for z in zones.zones):
            pace = NoCheck.NO_PACE_ZONES
        elif hard and reps is None:
            pace = NoCheck.NO_FILE
        elif hard and all(lap.score is None for lap in reps or ()):
            pace = NoCheck.NO_REPS
        else:
            pace = NoCheck.NO_PACE
    heart_rate = None
    if check.heart_rate is None:
        if hard:
            heart_rate = NoCheck.HARD_SESSION
        elif hr_floors is None:
            heart_rate = NoCheck.NO_HR_ZONES
        else:
            heart_rate = NoCheck.NO_HEART_RATE
    return pace, heart_rate


def activity_key(garmin_id: int) -> str:
    """The cause of a trigger on a linked activity."""
    return f"activity:{garmin_id}"


def fired_triggers(
    plan: Plan, local_now: datetime, checks: Mapping[int, SessionCheck]
) -> tuple[Trigger, ...]:
    """The triggers of the plan's run sessions of the last 7 days, by session date, then kind.

    `checks` holds the check of each linked activity, by Garmin id. A missed session fires
    MISSED. A linked session fires the first of its check's triggers: partial, else pace, else
    heart rate. Its check rides along with every fact.
    """
    since = local_now.date() - timedelta(days=LOOKBACK_DAYS)
    kinds = list(TriggerKind)
    triggers: list[Trigger] = []
    for s in plan.sessions:
        if s.on < since:
            continue
        if s.state is SessionState.MISSED:
            if s.run_type in MISSED_RUNS and missed_due(s.on, local_now):
                key = f"missed:{s.on.isoformat()}:{s.run_type}"
                triggers.append(Trigger(TriggerKind.MISSED, key, s))
        elif s.activity is not None:
            check = checks.get(s.activity.garmin_id, NO_CHECK)
            if check.fired:
                key = activity_key(s.activity.garmin_id)
                triggers.append(Trigger(check.fired[0], key, s, check))
    return tuple(sorted(triggers, key=lambda t: (t.session.on, kinds.index(t.kind))))
