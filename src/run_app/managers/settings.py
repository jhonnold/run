from typing import Protocol

from run_app.errors import InvalidWeeklyTemplateError
from run_app.models import DistanceUnit, Units, Weekday, WeeklyTemplate, WeightUnit

DEFAULT_UNITS = Units(distance=DistanceUnit.MILES, weight=WeightUnit.POUNDS)
DEFAULT_WEEKLY_TEMPLATE = WeeklyTemplate(
    run_days=frozenset(Weekday) - {Weekday.MONDAY},
    long_run_day=Weekday.SATURDAY,
    lifting_days=frozenset({Weekday.TUESDAY, Weekday.THURSDAY}),
    max_session_min=60,
    max_long_run_min=150,
)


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


class SettingsManager:
    """Read and save the runner's units and weekly template. Before a save, the defaults apply."""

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
        if not template.run_days:
            msg = "Pick at least one run day."
            raise InvalidWeeklyTemplateError(msg)
        if template.long_run_day not in template.run_days:
            msg = "The long run day must be a run day."
            raise InvalidWeeklyTemplateError(msg)
        self._store.save_weekly_template(template)
        return template
