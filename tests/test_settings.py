from sqlalchemy import Engine

from run_app.adapters.db import SqlSettingsStore
from run_app.models import DistanceUnit, Units, Weekday, WeeklyTemplate, WeightUnit

TEMPLATE = WeeklyTemplate(
    run_days=frozenset({Weekday.SUNDAY, Weekday.TUESDAY, Weekday.THURSDAY}),
    long_run_day=Weekday.SUNDAY,
    lifting_days=frozenset({Weekday.MONDAY}),
    max_session_min=45,
    max_long_run_min=120,
)


def test_the_store_has_no_settings_before_the_first_save(migrated_engine: Engine) -> None:
    store = SqlSettingsStore(migrated_engine)

    assert store.load_units() is None
    assert store.load_weekly_template() is None


def test_the_store_keeps_the_last_units(migrated_engine: Engine) -> None:
    store = SqlSettingsStore(migrated_engine)
    store.save_units(Units(DistanceUnit.MILES, WeightUnit.POUNDS))
    store.save_units(Units(DistanceUnit.KILOMETERS, WeightUnit.KILOGRAMS))

    assert store.load_units() == Units(DistanceUnit.KILOMETERS, WeightUnit.KILOGRAMS)


def test_the_store_keeps_the_last_weekly_template(migrated_engine: Engine) -> None:
    store = SqlSettingsStore(migrated_engine)
    store.save_weekly_template(
        WeeklyTemplate(
            run_days=frozenset(Weekday),
            long_run_day=Weekday.SATURDAY,
            lifting_days=frozenset(),
            max_session_min=60,
            max_long_run_min=150,
        ),
    )
    store.save_weekly_template(TEMPLATE)

    assert store.load_weekly_template() == TEMPLATE
