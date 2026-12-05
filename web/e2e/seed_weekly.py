"""Seed a weekly review spec after `seed.py`: a plan that started the Monday before the week of
the latest Sunday 20:00, so the review of that week is due when the server starts.

`event` stores the fake's half marathon plan, 10 weeks long, with the detail window of a new plan
(weeks 1 and 2): the review fills the 2 weeks after the reviewed week. `maintenance` stores the
fake's maintenance plan for 25 mi from a 20 mi baseline: the review drops week 1 and copies the
last week forward, with no call to Claude. Both are the shapes that `tests/test_weekly_review.py`
checks. Each build is finished with no call, so the review's calls are the only ones this week.
"""

import sys
from datetime import UTC, datetime, timedelta

from run_app import config
from run_app.adapters.claude_fake import GeneratedProposer
from run_app.adapters.db import (
    SqlPlanBuildStore,
    SqlPlanStore,
    SqlResultStore,
    SqlSettingsStore,
    create_db_engine,
)
from run_app.models import (
    BaselineCorrections,
    BaselineValues,
    BuildState,
    DistanceUnit,
    Event,
    ProposalRequest,
    Result,
    Units,
    Weekday,
    WeeklyTemplate,
    WeightUnit,
)
from run_app.pace_zones import pace_zones
from run_app.plan import MAINTENANCE_WEEKS, week_count, with_tune_ups
from run_app.weekly_review import reviewed_monday

MILE_M = 1609.344
TEMPLATE = WeeklyTemplate(
    run_days=frozenset({Weekday.MONDAY, Weekday.WEDNESDAY, Weekday.FRIDAY, Weekday.SATURDAY}),
    long_run_day=Weekday.SATURDAY,
    lifting_days=frozenset(),
    max_session_min=75,
    max_long_run_min=150,
)

event_plan = sys.argv[1] == "event"
now = datetime.now()  # noqa: DTZ005 - the review's local time, as the server reads it
starts_on = reviewed_monday(now) - timedelta(weeks=1)
at = datetime.now(UTC)
result = Result(5000, 1200, now.date(), "Park 5K", 1000)
baseline_mi = 24 if event_plan else 20

engine = create_db_engine(config.database_url())
settings = SqlSettingsStore(engine)
settings.save_units(Units(DistanceUnit.MILES, WeightUnit.POUNDS))
settings.save_weekly_template(TEMPLATE)
settings.save_baseline(BaselineCorrections(baseline_mi * MILE_M, 5, 10 * MILE_M, 372.8))
SqlResultStore(engine).save(result, at)

builds = SqlPlanBuildStore(engine)
values = BaselineValues(baseline_mi * MILE_M, 5, 10 * MILE_M, 372.8)
zones = pace_zones(result)
if event_plan:
    event = Event("Spring Half", 21_097.5, starts_on + timedelta(weeks=9, days=6), 6300)
    weeks = week_count(starts_on, event.run_on)
    request = ProposalRequest(
        event, starts_on, weeks, DistanceUnit.MILES, values, zones, TEMPLATE
    )
    proposal = with_tune_ups(GeneratedProposer().propose(request), event, starts_on, 1)
    build = builds.start(event, at)
else:
    target_m = 25 * MILE_M
    request = ProposalRequest(
        None,
        starts_on,
        MAINTENANCE_WEEKS,
        DistanceUnit.MILES,
        values,
        zones,
        TEMPLATE,
        weekly_target_m=target_m,
    )
    proposal = GeneratedProposer().propose(request)
    build = builds.start_maintenance(target_m, None, at)
plans = SqlPlanStore(engine)
pending = plans.add_pending(build.id, proposal, starts_on, baseline_mi * MILE_M, at)
builds.finish(build.id, BuildState.READY, at, plan_id=pending.id)
plans.approve(pending.id, at)
engine.dispose()
