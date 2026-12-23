from datetime import date, datetime

from pydantic import JsonValue
from sqlalchemy import (
    JSON,
    BigInteger,
    CheckConstraint,
    ForeignKey,
    Index,
    LargeBinary,
    Text,
    UniqueConstraint,
    false,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


class Base(DeclarativeBase):
    pass


class GarminConnectionRow(Base):
    """The one stored Garmin Personal API key. The table holds at most one row, with id 1."""

    __tablename__ = "garmin_connection"
    __table_args__ = (CheckConstraint("id = 1", name="ck_garmin_connection_single_row"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    api_key: Mapped[str] = mapped_column(Text)
    expires_on: Mapped[date]


class UnitsRow(Base):
    """The runner's units. The table holds at most one row, with id 1."""

    __tablename__ = "units"
    __table_args__ = (CheckConstraint("id = 1", name="ck_units_single_row"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    distance_unit: Mapped[str] = mapped_column(Text)
    weight_unit: Mapped[str] = mapped_column(Text)


class WeeklyTemplateRow(Base):
    """The runner's weekly template, with days as lists of weekday names. At most one row, id 1."""

    __tablename__ = "weekly_template"
    __table_args__ = (CheckConstraint("id = 1", name="ck_weekly_template_single_row"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    run_days: Mapped[list[str]] = mapped_column(JSON)
    long_run_day: Mapped[str] = mapped_column(Text)
    lifting_days: Mapped[list[str]] = mapped_column(JSON)
    max_session_min: Mapped[int]
    max_long_run_min: Mapped[int]
    long_run_share_max: Mapped[float | None]
    long_run_max_m: Mapped[float | None]


class HomeGymRow(Base):
    """The gear of the home gym: catalog gear keys and the names of added gear. At most one row."""

    __tablename__ = "home_gym"
    __table_args__ = (CheckConstraint("id = 1", name="ck_home_gym_single_row"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    gear: Mapped[list[str]] = mapped_column(JSON)
    custom_gear: Mapped[list[str]] = mapped_column(JSON)


class ExerciseListRow(Base):
    """The keys of the approved exercises. The table holds at most one row, with id 1."""

    __tablename__ = "exercise_list"
    __table_args__ = (CheckConstraint("id = 1", name="ck_exercise_list_single_row"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    approved: Mapped[list[str]] = mapped_column(JSON)


class BaselineRow(Base):
    """The runner's corrections to the proposed baseline. A null column keeps the proposed value.

    The table holds at most one row, with id 1.
    """

    __tablename__ = "baseline"
    __table_args__ = (CheckConstraint("id = 1", name="ck_baseline_single_row"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    weekly_distance_m: Mapped[float | None]
    runs_per_week: Mapped[float | None]
    longest_run_m: Mapped[float | None]
    easy_pace_s_per_km: Mapped[float | None]


class MaintenanceTargetRow(Base):
    """The weekly volume target of a maintenance plan in meters. At most one row, with id 1."""

    __tablename__ = "maintenance_target"
    __table_args__ = (CheckConstraint("id = 1", name="ck_maintenance_target_single_row"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    weekly_m: Mapped[float]


class RecoveryLengthRow(Base):
    """The recovery block length that Settings selects. At most one row, with id 1."""

    __tablename__ = "recovery_length"
    __table_args__ = (CheckConstraint("id = 1", name="ck_recovery_length_single_row"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    length: Mapped[str] = mapped_column(Text)


class WeekStartRow(Base):
    """The day on which a week of the Records page starts. At most one row, with id 1."""

    __tablename__ = "week_start"
    __table_args__ = (CheckConstraint("id = 1", name="ck_week_start_single_row"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    day: Mapped[str] = mapped_column(Text)


class RestTimersRow(Base):
    """The runner's rest timer between sets for each exercise group, in seconds. At most one row,
    with id 1."""

    __tablename__ = "rest_timers"
    __table_args__ = (CheckConstraint("id = 1", name="ck_rest_timers_single_row"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    legs_s: Mapped[int]
    core_s: Mapped[int]
    upper_s: Mapped[int]


class ActivityRow(Base):
    __tablename__ = "activity"

    id: Mapped[int] = mapped_column(primary_key=True)
    garmin_id: Mapped[int] = mapped_column(BigInteger, unique=True)
    type: Mapped[str] = mapped_column(Text)
    name: Mapped[str] = mapped_column(Text)
    started_at_local: Mapped[datetime]
    started_at_utc: Mapped[datetime]
    duration_s: Mapped[float]
    distance_m: Mapped[float | None]
    average_hr: Mapped[int | None]


class GarminResponseRow(Base):
    """A raw Garmin response. Times are UTC with no offset."""

    __tablename__ = "garmin_response"

    id: Mapped[int] = mapped_column(primary_key=True)
    endpoint: Mapped[str] = mapped_column(Text)
    fetched_at: Mapped[datetime]
    body: Mapped[str] = mapped_column(Text)


class GarminSyncRow(Base):
    """One sync attempt. Times are UTC with no offset. A row with no error succeeded."""

    __tablename__ = "garmin_sync"

    id: Mapped[int] = mapped_column(primary_key=True)
    started_at: Mapped[datetime]
    finished_at: Mapped[datetime]
    error: Mapped[str | None] = mapped_column(Text)


class ActivityFileRow(Base):
    """The activity file of one Garmin activity, as Garmin sent it. Times are UTC with no offset.

    No content means that Garmin has no file for the activity.
    """

    __tablename__ = "activity_file"

    id: Mapped[int] = mapped_column(primary_key=True)
    garmin_id: Mapped[int] = mapped_column(BigInteger, unique=True)
    fetched_at: Mapped[datetime]
    content: Mapped[bytes | None] = mapped_column(LargeBinary)


class LapMatchingRow(Base):
    """The leg of each lap of one activity, as the runner matched them by hand."""

    __tablename__ = "lap_matching"

    id: Mapped[int] = mapped_column(primary_key=True)
    garmin_id: Mapped[int] = mapped_column(BigInteger, unique=True)
    session_id: Mapped[int]
    steps_key: Mapped[str] = mapped_column(Text)
    legs: Mapped[list[int]] = mapped_column(JSON)


class ActivityRouteRow(Base):
    """The route thumbnail of one run activity, as [latitude, longitude] pairs. Times are UTC.

    No points means that the activity file holds no route.
    """

    __tablename__ = "activity_route"

    id: Mapped[int] = mapped_column(primary_key=True)
    garmin_id: Mapped[int] = mapped_column(BigInteger, unique=True)
    computed_at: Mapped[datetime]
    points: Mapped[list[list[float]] | None] = mapped_column(JSON)


class BestEffortScanRow(Base):
    """A run whose best efforts are stored, even when it has none. Times are UTC."""

    __tablename__ = "best_effort_scan"

    id: Mapped[int] = mapped_column(primary_key=True)
    garmin_id: Mapped[int] = mapped_column(BigInteger, unique=True)
    scanned_at: Mapped[datetime]


class BestEffortRow(Base):
    """The best effort of one run over one standard distance, in elapsed seconds."""

    __tablename__ = "best_effort"
    __table_args__ = (UniqueConstraint("garmin_id", "distance"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    garmin_id: Mapped[int] = mapped_column(BigInteger)
    distance: Mapped[str] = mapped_column(Text)
    elapsed_s: Mapped[float]
    excluded: Mapped[bool] = mapped_column(server_default=false())


class HeartRateZonesRow(Base):
    """The heart rate zones that Garmin holds for one sport, as floors in bpm. Times are UTC."""

    __tablename__ = "heart_rate_zones"

    id: Mapped[int] = mapped_column(primary_key=True)
    sport: Mapped[str] = mapped_column(unique=True)
    fetched_at: Mapped[datetime]
    zone1_floor_bpm: Mapped[int]
    zone2_floor_bpm: Mapped[int]
    zone3_floor_bpm: Mapped[int]
    zone4_floor_bpm: Mapped[int]
    zone5_floor_bpm: Mapped[int]
    max_hr: Mapped[int | None]


class ResultRow(Base):
    """The result of a race or time trial. A result entered by hand has no Garmin id.

    `logged_at` is UTC with no offset.
    """

    __tablename__ = "result"

    id: Mapped[int] = mapped_column(primary_key=True)
    garmin_id: Mapped[int | None] = mapped_column(BigInteger, unique=True)
    name: Mapped[str] = mapped_column(Text)
    distance_m: Mapped[float]
    duration_s: Mapped[float]
    run_on: Mapped[date]
    logged_at: Mapped[datetime]


class EventRow(Base):
    """A goal event. A new build adds a row and never changes one. `created_at` is UTC."""

    __tablename__ = "event"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(Text)
    distance_m: Mapped[float]
    run_on: Mapped[date]
    goal_s: Mapped[float]
    created_at: Mapped[datetime]


class TuneUpRaceRow(Base):
    """A tune-up race of one event row, written with it. One a day at most."""

    __tablename__ = "tune_up_race"
    __table_args__ = (
        UniqueConstraint("event_id", "run_on", name="uq_tune_up_race_event_id_run_on"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    event_id: Mapped[int] = mapped_column(ForeignKey("event.id"))
    name: Mapped[str] = mapped_column(Text)
    distance_m: Mapped[float]
    run_on: Mapped[date]


class PlanRow(Base):
    """A plan. `baseline_weekly_m` is the baseline weekly volume at the build, and
    `weekly_target_m` the weekly volume target of a maintenance plan. Times are UTC."""

    __tablename__ = "plan"

    id: Mapped[int] = mapped_column(primary_key=True)
    kind: Mapped[str] = mapped_column(Text)
    state: Mapped[str] = mapped_column(Text)
    event_id: Mapped[int | None] = mapped_column(ForeignKey("event.id"))
    starts_on: Mapped[date]
    baseline_weekly_m: Mapped[float]
    created_at: Mapped[datetime]
    approved_at: Mapped[datetime | None]
    weekly_target_m: Mapped[float | None]
    garmin_id: Mapped[int | None] = mapped_column(BigInteger)
    """The run that finished the goal event of a recovery block, once code found it."""
    detail_through: Mapped[int | None]
    rolled_from_id: Mapped[int | None]
    """The last plan week with full sessions. None: the default window of the plan's kind."""
    plan_type: Mapped[str | None] = mapped_column(Text)


class PlanWeekRow(Base):
    """One skeleton week of a plan."""

    __tablename__ = "plan_week"
    __table_args__ = (UniqueConstraint("plan_id", "number", name="uq_plan_week_plan_id_number"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    plan_id: Mapped[int] = mapped_column(ForeignKey("plan.id"))
    number: Mapped[int]
    starts_on: Mapped[date]
    phase: Mapped[str] = mapped_column(Text)
    volume_m: Mapped[float]
    long_run_m: Mapped[float]
    lift_sets: Mapped[int] = mapped_column(server_default="0")


class PlanSessionRow(Base):
    """One session of a plan, in a skeleton week: a run, a lift or mobility, by `kind`.

    A lift has no run type, distance or pace zone. The pace zone is a zone name. Only a lift has
    an equipment profile, and a lift with a hand mark has `marked_at` (UTC) and `marked_min`.
    """

    __tablename__ = "plan_session"
    __table_args__ = (
        Index("ix_plan_session_plan_id_on_date", "plan_id", "on_date"),
        Index("uq_plan_session_plan_id_garmin_id", "plan_id", "garmin_id", unique=True),
        Index("uq_plan_session_plan_id_hevy_workout_id", "plan_id", "hevy_workout_id", unique=True),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    plan_id: Mapped[int] = mapped_column(ForeignKey("plan.id"))
    week_id: Mapped[int] = mapped_column(ForeignKey("plan_week.id"))
    on_date: Mapped[date]
    kind: Mapped[str] = mapped_column(Text)
    run_type: Mapped[str | None] = mapped_column(Text)
    distance_m: Mapped[float | None]
    pace_zone: Mapped[str | None] = mapped_column(Text)
    description: Mapped[str] = mapped_column(Text)
    state: Mapped[str] = mapped_column(Text)
    profile: Mapped[str | None] = mapped_column(Text)
    marked_at: Mapped[datetime | None]
    marked_min: Mapped[int | None]
    garmin_id: Mapped[int | None] = mapped_column(BigInteger)
    """The activity linked to the session, if one. Within a plan, an activity links once."""
    manual_link: Mapped[bool] = mapped_column(server_default=false())
    """The runner set the link by hand. True only with a `garmin_id`."""
    minutes: Mapped[int | None]
    """The duration of a mobility session, which has no run type, distance or profile."""
    hevy_workout_id: Mapped[str | None] = mapped_column(Text)
    """The Hevy workout linked to a lift, if one. Within a plan, a Hevy workout links once."""
    hevy_manual_link: Mapped[bool] = mapped_column(server_default=false())
    """The runner set the Hevy link by hand. True only with a `hevy_workout_id`."""
    ruled_out: Mapped[list[dict[str, JsonValue]]] = mapped_column(JSON, server_default="[]")
    """The exercises that a niggle took out of a lift, as `_ExerciseJson`."""
    uncapped_m: Mapped[float | None]
    """The distance of a run before a niggle capped it."""
    uncapped_zone: Mapped[str | None] = mapped_column(Text)
    """The pace zone of a run before a niggle capped it."""
    carried_from: Mapped[date | None]
    """The day of the original run, for a run carried over from a disruption."""


class PlanExerciseRow(Base):
    """One exercise of a lifting session, at its position. The load is in kilograms."""

    __tablename__ = "plan_exercise"
    __table_args__ = (
        UniqueConstraint("session_id", "position", name="uq_plan_exercise_session_id_position"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    session_id: Mapped[int] = mapped_column(ForeignKey("plan_session.id"))
    position: Mapped[int]
    exercise: Mapped[str] = mapped_column(Text)
    sets: Mapped[int]
    reps: Mapped[int]
    load_kg: Mapped[float]
    rest_s: Mapped[int] = mapped_column(server_default="60")


class PlanStepRow(Base):
    """One step of a hard session, at its position. Distances are in meters."""

    __tablename__ = "plan_step"
    __table_args__ = (
        UniqueConstraint("session_id", "position", name="uq_plan_step_session_id_position"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    session_id: Mapped[int] = mapped_column(ForeignKey("plan_session.id"))
    position: Mapped[int]
    kind: Mapped[str] = mapped_column(Text)
    distance_m: Mapped[float]
    reps: Mapped[int]
    recovery_m: Mapped[float]


class UnplannedActivityRow(Base):
    """An activity whose link the runner removed: it takes no automatic link. `at` is UTC."""

    __tablename__ = "unplanned_activity"
    __table_args__ = (UniqueConstraint("garmin_id", name="uq_unplanned_activity_garmin_id"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    garmin_id: Mapped[int] = mapped_column(BigInteger)
    at: Mapped[datetime]


class PlanBuildRow(Base):
    """One plan build. `failures` holds [try, guardrail, week or null, detail] lists.

    An event build has an event. A maintenance build has a weekly volume target instead, and the
    maintenance plan that it rebuilds, if one. Times are UTC with no offset.
    """

    __tablename__ = "plan_build"

    id: Mapped[int] = mapped_column(primary_key=True)
    event_id: Mapped[int | None] = mapped_column(ForeignKey("event.id"))
    state: Mapped[str] = mapped_column(Text)
    tries: Mapped[int]
    failures: Mapped[list[list[int | str | None]]] = mapped_column(JSON)
    error: Mapped[str | None] = mapped_column(Text)
    plan_id: Mapped[int | None] = mapped_column(ForeignKey("plan.id"))
    started_at: Mapped[datetime]
    finished_at: Mapped[datetime | None]
    kind: Mapped[str] = mapped_column(Text, server_default="event")
    weekly_target_m: Mapped[float | None]
    base_plan_id: Mapped[int | None] = mapped_column(ForeignKey("plan.id"))
    reason: Mapped[str | None] = mapped_column(Text)
    replan_from: Mapped[date | None]
    plan_type: Mapped[str | None] = mapped_column(Text)


class AdjustmentRow(Base):
    """One adjustment of the active plan after a trigger. `trigger_key` names the cause, with no
    database id, and is unique: a cause that has a row never starts another one. `failures`
    holds [try, guardrail, week or null, detail] lists, and `changes` {"before", "after"} objects
    with the content of each changed session, or null. `at` is UTC with no offset."""

    __tablename__ = "adjustment"
    __table_args__ = (UniqueConstraint("trigger_key", name="uq_adjustment_trigger_key"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    at: Mapped[datetime]
    plan_id: Mapped[int] = mapped_column(ForeignKey("plan.id"))
    trigger: Mapped[str] = mapped_column(Text)
    trigger_key: Mapped[str | None] = mapped_column(Text)
    trigger_on: Mapped[date | None]
    trigger_run_type: Mapped[str | None] = mapped_column(Text)
    kind: Mapped[str | None] = mapped_column(Text)
    status: Mapped[str] = mapped_column(Text)
    reason: Mapped[str] = mapped_column(Text)
    tries: Mapped[int]
    failures: Mapped[list[list[int | str | None]]] = mapped_column(JSON)
    changes: Mapped[list[dict[str, JsonValue]]] = mapped_column(JSON)
    trigger_facts: Mapped[dict[str, JsonValue] | None] = mapped_column(JSON)
    """What the trigger measured, in SI units: planned_m, done_m, pace and heart_rate."""
    weeks: Mapped[list[dict[str, JsonValue]] | None] = mapped_column(JSON)
    """The skeleton weeks that a major adjustment changes, before and after."""
    rules: Mapped[list[str] | None] = mapped_column(JSON)
    """The rules that make the adjustment major."""
    note: Mapped[str | None] = mapped_column(Text)
    """The runner's note of a reject, on the rejected adjustment and on the one that answers it."""
    follows_id: Mapped[int | None]
    """The rejected adjustment that this one answers. Not a foreign key, as in the migration."""
    reject_note: Mapped[str | None] = mapped_column(Text)
    """The runner's note with the reject of this adjustment."""
    undoes_id: Mapped[int | None]
    """On an undo row, the adjustment that it puts back. Not a foreign key, as `follows_id`."""
    disruption_id: Mapped[int | None]
    """The disruption whose rule changes or proposal the row holds. Not a foreign key: the row
    stays after a delete of the disruption."""
    niggle_id: Mapped[int | None]
    """The niggle whose rule changes the row holds. Not a foreign key, as `disruption_id`."""


class DisruptionRow(Base):
    """A disruption that the runner added. A sick entry has no end date. `revision` grows with
    each change of the dates or the mode. Times are UTC with no offset."""

    __tablename__ = "disruption"
    __table_args__ = (
        CheckConstraint("mode IN ('reduced', 'off', 'sick')", name="ck_disruption_mode"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    starts_on: Mapped[date]
    ends_on: Mapped[date | None]
    mode: Mapped[str] = mapped_column(Text)
    reason: Mapped[str] = mapped_column(Text)
    revision: Mapped[int]
    created_at: Mapped[datetime]
    updated_at: Mapped[datetime]


class NiggleRow(Base):
    """A niggle that the runner logged, open until `resolved_on`. Times are UTC with no
    offset."""

    __tablename__ = "niggle"
    __table_args__ = (
        CheckConstraint(
            "body_part IN ('foot', 'ankle', 'achilles', 'calf', 'shin', 'knee', 'hamstring', "
            "'quad', 'hip', 'back')",
            name="ck_niggle_body_part",
        ),
        CheckConstraint("side IN ('left', 'right', 'both')", name="ck_niggle_side"),
        CheckConstraint("severity BETWEEN 1 AND 10", name="ck_niggle_severity"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    body_part: Mapped[str] = mapped_column(Text)
    side: Mapped[str] = mapped_column(Text)
    severity: Mapped[int]
    starts_on: Mapped[date]
    resolved_on: Mapped[date | None]
    created_at: Mapped[datetime]
    updated_at: Mapped[datetime]


class LiftRebuildRow(Base):
    """The calls to Claude of one rebuild of a lifting session. `at` is UTC with no offset."""

    __tablename__ = "lift_rebuild"

    id: Mapped[int] = mapped_column(primary_key=True)
    session_id: Mapped[int] = mapped_column(ForeignKey("plan_session.id"))
    tries: Mapped[int]
    at: Mapped[datetime]


class HevyConnectionRow(Base):
    """The one stored Hevy API key, its Hevy user and the id of the app's routine folder.
    At most one row, with id 1. `connected_at` is UTC with no offset."""

    __tablename__ = "hevy_connection"
    __table_args__ = (CheckConstraint("id = 1", name="ck_hevy_connection_single_row"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    api_key: Mapped[str] = mapped_column(Text)
    user_id: Mapped[str] = mapped_column(Text)
    folder_id: Mapped[int | None]
    connected_at: Mapped[datetime]
    workouts_since: Mapped[datetime | None]
    """The time from which the next read of the Hevy workouts starts."""
    workouts_read_at: Mapped[datetime | None]
    workouts_error: Mapped[str | None] = mapped_column(Text)
    """Why the last read of the Hevy workouts failed. None after a read that worked."""


class HevyExerciseTemplateRow(Base):
    """The Hevy exercise template of one exercise of the catalog."""

    __tablename__ = "hevy_exercise_template"
    __table_args__ = (UniqueConstraint("exercise", name="uq_hevy_exercise_template_exercise"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    exercise: Mapped[str] = mapped_column(Text)
    template_id: Mapped[str] = mapped_column(Text)
    title: Mapped[str] = mapped_column(Text)
    custom: Mapped[bool]


class HevyRoutineRow(Base):
    """The Hevy routine of one slot: a date and a position among the lifts on it.

    `draft` is the app's own routine model, never a Hevy body. Times are UTC with no offset.
    """

    __tablename__ = "hevy_routine"
    __table_args__ = (
        UniqueConstraint("on_date", "slot", name="uq_hevy_routine_on_date_slot"),
        UniqueConstraint("routine_id", name="uq_hevy_routine_routine_id"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    on_date: Mapped[date]
    slot: Mapped[int]
    routine_id: Mapped[str | None] = mapped_column(Text)
    title: Mapped[str] = mapped_column(Text)
    state: Mapped[str] = mapped_column(Text)
    draft: Mapped[dict[str, object] | None] = mapped_column(JSON)
    sent_at: Mapped[datetime | None]
    error: Mapped[str | None] = mapped_column(Text)
    retry_at: Mapped[datetime | None]


class HealthSignalValueRow(Base):
    """The value of one health signal on one day. `fetched_at` is UTC with no offset."""

    __tablename__ = "health_signal_value"
    __table_args__ = (UniqueConstraint("day", "signal", name="uq_health_signal_value_day_signal"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    day: Mapped[date]
    signal: Mapped[str] = mapped_column(Text)
    value: Mapped[float]
    fetched_at: Mapped[datetime]


class HealthSignalSyncRow(Base):
    """One read of the health signals. Times are UTC with no offset. No error means success."""

    __tablename__ = "health_signal_sync"

    id: Mapped[int] = mapped_column(primary_key=True)
    started_at: Mapped[datetime]
    finished_at: Mapped[datetime]
    error: Mapped[str | None] = mapped_column(Text)


class HevyWorkoutRow(Base):
    """A Hevy workout, by Hevy's id. `body` is the workout as the Hevy adapter keeps it; the
    other columns copy it for queries. Times are UTC with no offset.

    `deleted_at` is set when the runner deleted it in Hevy, and `unplanned_at` when the runner
    removed its link.
    """

    __tablename__ = "hevy_workout"
    __table_args__ = (UniqueConstraint("workout_id", name="uq_hevy_workout_workout_id"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    workout_id: Mapped[str] = mapped_column(Text)
    routine_id: Mapped[str | None] = mapped_column(Text)
    title: Mapped[str] = mapped_column(Text)
    started_at: Mapped[datetime]
    ended_at: Mapped[datetime]
    updated_at: Mapped[datetime]
    deleted_at: Mapped[datetime | None]
    unplanned_at: Mapped[datetime | None]
    body: Mapped[str] = mapped_column(Text)
    read_at: Mapped[datetime]


class NextWeekRow(Base):
    """The next week proposal of a weekly review, by its adjustment row. `change` holds what an
    approval writes to the plan, `trend` the fitness trend, and `result` the result whose VDOT
    the step moves. `decided_at` is UTC with no offset."""

    __tablename__ = "next_week"

    adjustment_id: Mapped[int] = mapped_column(ForeignKey("adjustment.id"), primary_key=True)
    plan_id: Mapped[int] = mapped_column(ForeignKey("plan.id"))
    starts_on: Mapped[date]
    status: Mapped[str] = mapped_column(Text)
    step: Mapped[float]
    change: Mapped[dict[str, JsonValue]] = mapped_column(JSON)
    trend: Mapped[dict[str, JsonValue] | None] = mapped_column(JSON)
    result: Mapped[dict[str, JsonValue] | None] = mapped_column(JSON)
    decided_at: Mapped[datetime | None]
