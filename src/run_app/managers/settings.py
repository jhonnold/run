from typing import Protocol

from run_app.errors import InvalidHomeGymError, InvalidTargetError, InvalidWeeklyTemplateError
from run_app.guardrail_limits import LONG_RUN_MAX_LIMITS_M, LONG_RUN_SHARE_LIMITS
from run_app.lifting import GEAR_NAMES, gym_exercises, suggest
from run_app.models import (
    DistanceUnit,
    Exercise,
    ExerciseChoice,
    ExerciseKey,
    HomeGym,
    RecoveryLength,
    RestTimers,
    Units,
    Weekday,
    WeeklyTemplate,
    WeightUnit,
)
from run_app.plan import MAX_TARGET_M, MIN_TARGET_M
from run_app.units import meters_per

DEFAULT_UNITS = Units(distance=DistanceUnit.MILES, weight=WeightUnit.POUNDS)
DEFAULT_WEEKLY_TEMPLATE = WeeklyTemplate(
    run_days=frozenset(Weekday) - {Weekday.MONDAY},
    long_run_day=Weekday.SATURDAY,
    lifting_days=frozenset({Weekday.TUESDAY, Weekday.THURSDAY}),
    max_session_min=60,
    max_long_run_min=150,
)
DEFAULT_HOME_GYM = HomeGym(gear=frozenset())


class SettingsStore(Protocol):
    def load_units(self) -> Units | None:
        """Return the saved units, or None before the first save."""
        ...

    def save_units(self, units: Units) -> None:
        """Save the units in place of the earlier ones."""
        ...

    def load_weekly_template(self) -> WeeklyTemplate | None:
        """Return the saved weekly template, or None before the first save."""
        ...

    def save_weekly_template(self, template: WeeklyTemplate) -> None:
        """Save the weekly template in place of the earlier one."""
        ...

    def load_home_gym(self) -> HomeGym | None:
        """Return the saved home gym, or None before the first save."""
        ...

    def save_home_gym(self, home_gym: HomeGym) -> None:
        """Save the home gym in place of the earlier one."""
        ...

    def load_approved_exercises(self) -> frozenset[ExerciseKey] | None:
        """Return the approved exercises, or None before the first save."""
        ...

    def save_approved_exercises(self, approved: frozenset[ExerciseKey]) -> None:
        """Save the approved exercises in place of the earlier ones."""
        ...

    def load_maintenance_target(self) -> float | None:
        """Return the weekly volume target in meters, or None before the first save."""
        ...

    def save_maintenance_target(self, weekly_m: float) -> None:
        """Save the weekly volume target in place of the earlier one."""
        ...

    def load_recovery_length(self) -> RecoveryLength | None:
        """Return the saved recovery block length, or None before the first save."""
        ...

    def save_recovery_length(self, length: RecoveryLength) -> None:
        """Save the recovery block length in place of the earlier one."""
        ...

    def load_week_start(self) -> Weekday | None:
        """Return the saved week start, or None before the first save."""
        ...

    def save_week_start(self, day: Weekday) -> None: ...

    def load_rest_timers(self) -> RestTimers | None:
        """Return the saved rest timers, or None before the first save."""
        ...

    def save_rest_timers(self, timers: RestTimers) -> None:
        """Save the rest timers in place of the earlier ones."""
        ...


class SettingsManager:
    """Read and save the runner's settings. Before a save, the defaults apply."""

    def __init__(self, store: SettingsStore) -> None:
        self._store = store

    def units(self) -> Units:
        return self._store.load_units() or DEFAULT_UNITS

    def save_units(self, units: Units) -> Units:
        self._store.save_units(units)
        return units

    def weekly_template(self) -> WeeklyTemplate:
        return self._store.load_weekly_template() or DEFAULT_WEEKLY_TEMPLATE

    def save_weekly_template(self, template: WeeklyTemplate) -> WeeklyTemplate:
        self.check_weekly_template(template)
        self._store.save_weekly_template(template)
        return template

    def check_weekly_template(self, template: WeeklyTemplate) -> None:
        """Raise `InvalidWeeklyTemplateError` for a template that breaks a rule."""
        if not template.run_days:
            msg = "Pick at least one run day."
            raise InvalidWeeklyTemplateError(msg)
        if template.long_run_day not in template.run_days:
            msg = "The long run day must be a run day."
            raise InvalidWeeklyTemplateError(msg)
        low, high = LONG_RUN_SHARE_LIMITS
        share = template.long_run_share_max
        if share is not None and not low <= share <= high:
            msg = f"Pick a long run share from {low:.0%} to {high:.0%}."
            raise InvalidWeeklyTemplateError(msg)
        shortest, longest = LONG_RUN_MAX_LIMITS_M
        most = template.long_run_max_m
        if most is not None and not shortest <= most <= longest:
            unit = self.units().distance
            per = meters_per(unit)
            msg = (
                f"Pick a longest long run from {shortest / per:.0f} to {longest / per:.1f} "
                f"{unit.value}."
            )
            raise InvalidWeeklyTemplateError(msg)

    def home_gym(self) -> HomeGym:
        return self._store.load_home_gym() or DEFAULT_HOME_GYM

    def save_home_gym(self, home_gym: HomeGym) -> HomeGym:
        """Save the home gym, with the names of added gear trimmed and each name kept once."""
        catalog = {name.casefold() for name in GEAR_NAMES.values()}
        custom: dict[str, str] = {}
        for raw in home_gym.custom_gear:
            name = raw.strip()
            if not name:
                msg = "Name the gear that you add."
                raise InvalidHomeGymError(msg)
            if name.casefold() in catalog:
                msg = f"{name} is already in the list."
                raise InvalidHomeGymError(msg)
            custom.setdefault(name.casefold(), name)
        saved = HomeGym(gear=home_gym.gear, custom_gear=tuple(custom.values()))
        self._store.save_home_gym(saved)
        return saved

    def exercise_list(self) -> list[ExerciseChoice]:
        """The exercises that the home gym gear allows, each with whether it is approved.

        Before the first save, every suggested exercise is approved.
        """
        approved = self._store.load_approved_exercises()
        return [
            ExerciseChoice(exercise, approved=approved is None or exercise.key in approved)
            for exercise in suggest(self.home_gym().gear)
        ]

    def gym_exercises(self) -> list[Exercise]:
        """The exercises that the gym profile allows: full gear, less those turned down at home."""
        return gym_exercises(self.exercise_list())

    def save_approved_exercises(self, approved: frozenset[ExerciseKey]) -> list[ExerciseChoice]:
        """Set which suggested exercises are approved.

        An approved exercise that the gear no longer allows stays approved, so that it comes back
        approved with the gear.
        """
        suggested = {exercise.key for exercise in suggest(self.home_gym().gear)}
        earlier = self._store.load_approved_exercises() or frozenset()
        self._store.save_approved_exercises((earlier - suggested) | (approved & suggested))
        return self.exercise_list()

    def maintenance_target(self) -> float | None:
        """The weekly volume target of a maintenance plan in meters. None before the first save."""
        return self._store.load_maintenance_target()

    def save_maintenance_target(self, weekly_m: float) -> float:
        self.check_maintenance_target(weekly_m)
        self._store.save_maintenance_target(weekly_m)
        return weekly_m

    def check_maintenance_target(self, weekly_m: float) -> None:
        """Raise `InvalidTargetError` for a target out of its limits."""
        if not MIN_TARGET_M <= weekly_m <= MAX_TARGET_M:
            unit = self.units().distance
            meters = meters_per(unit)
            msg = (
                f"Enter a weekly volume target from {MIN_TARGET_M / meters:.0f} to "
                f"{MAX_TARGET_M / meters:.0f} {unit}."
            )
            raise InvalidTargetError(msg)

    def recovery_length(self) -> RecoveryLength:
        """The length of the next recovery block. By distance before the first save."""
        return self._store.load_recovery_length() or RecoveryLength.BY_DISTANCE

    def save_recovery_length(self, length: RecoveryLength) -> RecoveryLength:
        self._store.save_recovery_length(length)
        return length

    def week_start(self) -> Weekday:
        """The first day of a week of the Records page. Monday before the first save."""
        return self._store.load_week_start() or Weekday.MONDAY

    def save_week_start(self, day: Weekday) -> Weekday:
        self._store.save_week_start(day)
        return day

    def rest_timers(self) -> RestTimers:
        """The rest timer between sets of each exercise group. 60 seconds before the first save."""
        return self._store.load_rest_timers() or RestTimers()

    def save_rest_timers(self, timers: RestTimers) -> RestTimers:
        """Lifting sessions planned from now on start from these. Planned ones keep theirs."""
        self._store.save_rest_timers(timers)
        return timers
