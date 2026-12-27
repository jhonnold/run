import asyncio
import threading
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager, suppress
from datetime import UTC, date, datetime, timedelta
from functools import partial

from fastapi import FastAPI
from fastapi.exceptions import RequestValidationError
from sqlalchemy import Engine

from run_app import config
from run_app.adapters.claude import ClaudeLoginProbe, ClaudeProposer
from run_app.adapters.claude_fake import FakeLoginProbe, GeneratedProposer
from run_app.adapters.db import (
    SqlActivityFileStore,
    SqlActivityRouteStore,
    SqlActivityStore,
    SqlAdjustmentStore,
    SqlBestEffortStore,
    SqlDisruptionStore,
    SqlGarminKeyStore,
    SqlHeartRateZoneStore,
    SqlLapMatchingStore,
    SqlNiggleStore,
    SqlPlanBuildStore,
    SqlPlanStore,
    SqlResultStore,
    SqlSchemaProbe,
    SqlSettingsStore,
    SqlSickStore,
    SqlSyncLog,
    SqlWeeklyReviewStore,
    create_db_engine,
    upgrade_to_head,
)
from run_app.adapters.fit import FitRecordingReader
from run_app.adapters.garmin import (
    GarminActivityFileSource,
    GarminActivitySource,
    GarminHeartRateZoneSource,
    GarminKeyChecker,
)
from run_app.adapters.garmin_health import GarminHealthSignalSource
from run_app.adapters.health_signals_db import SqlHealthSignalStore
from run_app.adapters.hevy import HevyApi
from run_app.adapters.hevy_db import SqlHevyStore
from run_app.adapters.hevy_fake import FakeHevyApi
from run_app.api import (
    activities,
    adjustments,
    claude,
    disruptions,
    garmin,
    health,
    health_signals,
    hevy,
    lifts,
    links,
    niggles,
    pace_zones,
    plans,
    predictions,
    records,
    recovery,
    settings,
    sick,
    weekly_review,
)
from run_app.api.validation import validation_error_without_input
from run_app.api.web import SinglePageAppFiles
from run_app.managers.adjustments import AdjustmentManager
from run_app.managers.baseline import BaselineManager
from run_app.managers.carry import CarryManager
from run_app.managers.claude import ClaudeManager, LoginProbe
from run_app.managers.disruptions import DisruptionManager
from run_app.managers.fitness_trend import FitnessTrendManager
from run_app.managers.garmin import GarminConnectionManager
from run_app.managers.health import HealthManager
from run_app.managers.health_signals import HealthSignalsManager
from run_app.managers.heart_rate_zones import HeartRateZoneManager
from run_app.managers.hevy import HevyManager
from run_app.managers.hevy_workouts import HevyWorkoutManager
from run_app.managers.lifts import LiftManager
from run_app.managers.links import LinkManager
from run_app.managers.niggles import NiggleManager
from run_app.managers.originals import OriginalRuns
from run_app.managers.pace_zones import PaceZoneManager
from run_app.managers.plans import HardInputs, PlanManager
from run_app.managers.poller import (
    TickLinker,
    adjust_each,
    adjust_plan,
    advance_plans,
    link_once,
    link_sessions,
    link_tick,
    poll_each,
    poll_garmin,
    poll_hevy,
    review_weekly,
    run_once,
)
from run_app.managers.predictions import PredictionManager
from run_app.managers.records import RecordsManager
from run_app.managers.recovery import RecoveryManager
from run_app.managers.review import ReviewManager
from run_app.managers.settings import SettingsManager
from run_app.managers.sick import SickManager
from run_app.managers.steps import StepsManager
from run_app.managers.suggestions import SuggestionManager
from run_app.managers.sync import SyncManager
from run_app.managers.weekly_review import WeeklyReviewManager


def _proposer() -> ClaudeProposer | GeneratedProposer:
    match config.proposer():
        case "claude":
            return ClaudeProposer(config.claude_cli(), config.claude_model(), config.claude_dir())
        case "fake":
            return GeneratedProposer()
        case "fake-retry":
            return GeneratedProposer(retry=True)
        case "fake-slow":
            return GeneratedProposer(delay_s=3)
        case other:
            msg = f"RUN_PROPOSER must be claude, fake, fake-retry or fake-slow, not {other}"
            raise ValueError(msg)


def _login_probe() -> LoginProbe:
    """The real probe runs the Claude CLI, so it goes only with the Claude proposer."""
    if config.proposer() == "claude":
        return ClaudeLoginProbe(config.claude_cli())
    return FakeLoginProbe()


def _hevy_api() -> HevyApi | FakeHevyApi:
    match config.hevy_api():
        case "real":
            return HevyApi()
        case "fake":
            return FakeHevyApi(config.hevy_fake_file(), workouts_today=config.hevy_fake_workouts())
        case other:
            msg = f"RUN_HEVY must be real or fake, not {other}"
            raise ValueError(msg)


def _adjustment_manager(
    engine: Engine,
    proposer: ClaudeProposer | GeneratedProposer,
    zones: PaceZoneManager,
    settings: SettingsManager,
) -> AdjustmentManager:
    """The adjustment manager, with any adjustment that a restart stopped failed."""
    builds = SqlPlanBuildStore(engine)
    manager = AdjustmentManager(
        proposer,
        SqlAdjustmentStore(engine),
        SqlPlanStore(engine),
        builds=builds,
        syncs=SqlSyncLog(engine),
        zones=zones,
        settings=settings,
        calls=builds,
        local_now=datetime.now,
        now=partial(datetime.now, UTC),
        disruptions=HardInputs(SqlDisruptionStore(engine), date.today, SqlNiggleStore(engine)),
    )
    manager.abandon_running()
    return manager


def _weekly_review_manager(  # noqa: PLR0913 - a review reads from each of them
    engine: Engine,
    proposer: ClaudeProposer | GeneratedProposer,
    *,
    plans: PlanManager,
    baseline: BaselineManager,
    zones: PaceZoneManager,
    settings: SettingsManager,
    reps: ReviewManager,
) -> WeeklyReviewManager:
    """The weekly review. The plan manager builds and approves a maintenance plan that ran out.
    The fitness trend reads the reps of threshold sessions from their stored files."""
    activities = SqlActivityStore(engine)
    trend = FitnessTrendManager(activities, SqlPlanStore(engine), zones, reps)
    return WeeklyReviewManager(
        proposer,
        proposer,
        SqlWeeklyReviewStore(engine),
        SqlPlanStore(engine),
        builds=SqlPlanBuildStore(engine),
        activities=activities,
        baseline=baseline,
        zones=zones,
        settings=settings,
        restart=plans,
        local_now=datetime.now,
        now=partial(datetime.now, UTC),
        disruptions=HardInputs(SqlDisruptionStore(engine), date.today, SqlNiggleStore(engine)),
        trend=trend,
    )


async def _cancel(task: "asyncio.Task[None] | None") -> None:
    """Stop the job's task. A call that runs in a worker thread finishes on its own."""
    if task is not None:
        task.cancel()
        with suppress(asyncio.CancelledError):
            await task


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncGenerator[None]:  # noqa: PLR0915 - it wires every job
    engine = create_db_engine(config.database_url())
    upgrade_to_head(engine)
    app.state.health_manager = HealthManager(SqlSchemaProbe(engine))
    keys = SqlGarminKeyStore(engine)
    token_cache = config.garmin_token_cache_file()
    app.state.garmin_manager = GarminConnectionManager(
        GarminKeyChecker(token_cache),
        keys,
        date.today,
    )
    settings_manager = SettingsManager(SqlSettingsStore(engine))
    app.state.settings_manager = settings_manager
    now = partial(datetime.now, UTC)
    minutes = config.garmin_sync_minutes()
    activities = SqlActivityStore(engine)
    baseline_manager = BaselineManager(activities, SqlSettingsStore(engine), date.today)
    app.state.baseline_manager = baseline_manager
    pace_zone_manager = PaceZoneManager(
        SqlResultStore(engine), activities, date.today, now, SqlWeeklyReviewStore(engine)
    )
    app.state.pace_zone_manager = pace_zone_manager
    app.state.heart_rate_zone_manager = HeartRateZoneManager(SqlHeartRateZoneStore(engine))
    app.state.prediction_manager = PredictionManager(pace_zone_manager, baseline_manager)
    builds = SqlPlanBuildStore(engine)
    app.state.claude_manager = ClaudeManager(_login_probe(), builds, now)
    proposer = _proposer()
    originals = OriginalRuns(SqlDisruptionStore(engine), SqlPlanStore(engine))
    plan_manager = PlanManager(
        proposer,
        SqlPlanStore(engine),
        builds,
        baseline=baseline_manager,
        zones=pace_zone_manager,
        settings=settings_manager,
        today=date.today,
        now=now,
        disruptions=HardInputs(SqlDisruptionStore(engine), date.today, SqlNiggleStore(engine)),
        originals=originals,
    )
    plan_manager.abandon_running()
    app.state.plan_manager = plan_manager
    recovery_manager = RecoveryManager(
        SqlPlanStore(engine),
        builds,
        results=pace_zone_manager,
        settings=settings_manager,
        activities=activities,
        maintenance=plan_manager,
        today=date.today,
        now=now,
        disruptions=HardInputs(SqlDisruptionStore(engine), date.today, SqlNiggleStore(engine)),
    )
    app.state.recovery_manager = recovery_manager
    app.state.disruption_manager = DisruptionManager(
        SqlDisruptionStore(engine),
        SqlPlanStore(engine),
        builds=builds,
        zones=pace_zone_manager,
        settings=settings_manager,
        today=date.today,
        now=now,
        niggles=HardInputs(SqlDisruptionStore(engine), date.today, SqlNiggleStore(engine)),
    )
    app.state.carry_manager = CarryManager(
        SqlDisruptionStore(engine),
        SqlPlanStore(engine),
        builds=builds,
        zones=pace_zone_manager,
        settings=settings_manager,
        today=date.today,
        now=now,
        niggles=HardInputs(SqlDisruptionStore(engine), date.today, SqlNiggleStore(engine)),
    )
    app.state.sick_manager = sick_manager = SickManager(
        SqlSickStore(engine),
        SqlPlanStore(engine),
        zones=pace_zone_manager,
        settings=settings_manager,
        today=date.today,
        now=now,
        niggles=HardInputs(SqlDisruptionStore(engine), date.today, SqlNiggleStore(engine)),
    )
    app.state.niggle_manager = NiggleManager(
        SqlNiggleStore(engine),
        SqlPlanStore(engine),
        builds=builds,
        zones=pace_zone_manager,
        settings=settings_manager,
        today=date.today,
        now=now,
        disruptions=HardInputs(SqlDisruptionStore(engine), date.today, SqlNiggleStore(engine)),
    )
    steps_manager = StepsManager(
        proposer, SqlPlanStore(engine), settings=settings_manager, today=date.today
    )
    # Once at startup, in the background: the planned hard sessions from before steps get them.
    filler = (
        asyncio.create_task(run_once(steps_manager.fill, "steps job"))
        if config.steps_job()
        else None
    )
    app.state.lift_manager = LiftManager(
        proposer,
        SqlPlanStore(engine),
        zones=pace_zone_manager,
        settings=settings_manager,
        today=date.today,
        now=now,
        disruptions=HardInputs(SqlDisruptionStore(engine), date.today, SqlNiggleStore(engine)),
        originals=originals,
    )
    best_efforts = SqlBestEffortStore(engine)
    review_manager = ReviewManager(
        activities,
        SqlActivityFileStore(engine),
        GarminActivityFileSource(token_cache),
        FitRecordingReader(),
        keys,
        routes=SqlActivityRouteStore(engine),
        hr_zones=SqlHeartRateZoneStore(engine),
        sessions=SqlPlanStore(engine),
        zones=pace_zone_manager,
        matchings=SqlLapMatchingStore(engine),
        efforts=best_efforts,
        now=now,
    )
    link_manager = LinkManager(
        SqlPlanStore(engine),
        activities,
        today=date.today,
        now=now,
        disruptions=HardInputs(SqlDisruptionStore(engine), date.today, SqlNiggleStore(engine)),
        moves=SqlSickStore(engine),
        workouts=SqlHevyStore(engine),
        niggles=HardInputs(SqlDisruptionStore(engine), date.today, SqlNiggleStore(engine)),
        zones=pace_zone_manager,
        settings=settings_manager,
    )
    app.state.link_manager = link_manager
    sync_manager = SyncManager(
        GarminActivitySource(token_cache, now),
        keys,
        activities,
        SqlSyncLog(engine),
        routes=review_manager,
        thumbnails=SqlActivityRouteStore(engine),
        hr_zone_source=GarminHeartRateZoneSource(token_cache, now),
        hr_zone_store=SqlHeartRateZoneStore(engine),
        now=now,
        interval=timedelta(minutes=minutes) if minutes > 0 else None,
        linker=link_manager,
        skip=sick_manager.skip_days,
        sessions=SqlPlanStore(engine),
    )
    app.state.sync_manager = sync_manager
    app.state.records_manager = records_manager = RecordsManager(
        best_efforts,
        review_manager,
        FitRecordingReader(),
        activities,
        settings=settings_manager,
        now=now,
    )
    app.state.adjustment_manager = adjustment_manager = _adjustment_manager(
        engine, proposer, pace_zone_manager, settings_manager
    )
    # After the adjustment manager, which fails a review that a restart stopped.
    app.state.weekly_review_manager = weekly_review_manager = _weekly_review_manager(
        engine,
        proposer,
        plans=plan_manager,
        baseline=baseline_manager,
        zones=pace_zone_manager,
        settings=settings_manager,
        reps=review_manager,
    )
    app.state.review_manager = review_manager
    hevy_api, hevy_lock = _hevy_api(), threading.Lock()
    app.state.hevy_manager = hevy_manager = HevyManager(
        hevy_api,
        SqlHevyStore(engine),
        SqlPlanStore(engine),
        today=date.today,
        now=now,
        lock=hevy_lock,
    )
    app.state.hevy_workout_manager = hevy_workouts = HevyWorkoutManager(
        hevy_api,
        SqlHevyStore(engine),
        SqlPlanStore(engine),
        TickLinker(sick_manager.skip_days, link_manager.link),  # skip, then link, as a tick
        lock=hevy_lock,
        today=date.today,
        now=now,
    )
    health_signals_manager = HealthSignalsManager(
        GarminHealthSignalSource(token_cache, now),
        keys,
        SqlHealthSignalStore(engine),
        SqlSyncLog(engine),
        today=date.today,
        now=now,
    )
    app.state.health_signals_manager = health_signals_manager

    # One task for both reads, so they never refresh the bearer token at the same time.
    activities, health = (
        poll_each(sync_manager.poll, records_manager.poll),
        poll_each(health_signals_manager.poll),
    )
    # The recovery job and the weekly review wait for the end of the first activity poll, which
    # `polled` marks. It is set before the health read, which can take minutes at first.
    polled = asyncio.Event() if minutes > 0 else None
    poller = (
        asyncio.create_task(poll_garmin(activities, polled=polled, then=health))
        if minutes > 0
        else None
    )
    # The first link runs before the app answers, so that downtime is caught up at once. Each
    # tick skips the sick days first, so that none becomes missed.
    linker = None
    if config.link_job():
        tick = link_tick(sick_manager.skip_days, link_manager.link)
        link_once(tick)
        linker = asyncio.create_task(link_sessions(tick))
    hevy_sender = (
        asyncio.create_task(poll_hevy(hevy_manager.send, seconds=config.hevy_send_seconds()))
        if config.hevy_send()
        else None
    )
    # The first read runs at startup, so that downtime is caught up.
    hevy_reader = (
        asyncio.create_task(
            poll_hevy(hevy_workouts.read, seconds=config.hevy_read_seconds(), name="read")
        )
        if config.hevy_read()
        else None
    )
    suggestion_manager = SuggestionManager(
        SqlAdjustmentStore(engine),
        SqlHealthSignalStore(engine),
        SqlPlanStore(engine),
        builds=builds,
        zones=pace_zone_manager,
        settings=settings_manager,
        local_now=datetime.now,
        now=now,
        disruptions=HardInputs(SqlDisruptionStore(engine), date.today, SqlNiggleStore(engine)),
    )
    # After the first link, so that the states are fresh. The first check runs in the background.
    # Each tick ends the waiting proposals that can no longer apply, then checks whether the
    # health signals call for a suggestion.
    check = adjust_each(adjustment_manager.check_if_due, suggestion_manager.suggest_if_due)
    app.state.adjust_job_on = job_on = config.adjust_job()
    adjuster = asyncio.create_task(adjust_plan(check)) if job_on else None
    # The recovery job moves the plans on after a goal event.
    advancer = (
        asyncio.create_task(advance_plans(recovery_manager.advance, ready=polled))
        if config.recovery_job()
        else None
    )
    # After the adjustment manager failed any review that a restart stopped. The first review
    # runs at startup, so that a Sunday evening that the app missed is caught up.
    app.state.weekly_review_job_on = review_on = config.weekly_review_job()
    reviewer = (
        asyncio.create_task(review_weekly(weekly_review_manager.review, ready=polled))
        if review_on
        else None
    )
    yield
    await _cancel(filler)
    await _cancel(reviewer)
    await _cancel(adjuster)
    if linker is not None:
        linker.cancel()
        with suppress(asyncio.CancelledError):
            await linker
    if poller is not None:
        poller.cancel()
        with suppress(asyncio.CancelledError):
            await poller
    if hevy_sender is not None:
        hevy_sender.cancel()
        with suppress(asyncio.CancelledError):
            await hevy_sender
    await _cancel(hevy_reader)
    await _cancel(advancer)
    engine.dispose()


def build_app() -> FastAPI:
    app = FastAPI(title="run", lifespan=lifespan)
    app.add_exception_handler(RequestValidationError, validation_error_without_input)
    app.include_router(health.router, prefix="/api")
    app.include_router(garmin.router, prefix="/api")
    app.include_router(activities.router, prefix="/api")
    app.include_router(settings.router, prefix="/api")
    app.include_router(pace_zones.router, prefix="/api")
    app.include_router(plans.router, prefix="/api")
    app.include_router(lifts.router, prefix="/api")
    app.include_router(predictions.router, prefix="/api")
    app.include_router(claude.router, prefix="/api")
    app.include_router(adjustments.router, prefix="/api")
    app.include_router(niggles.router, prefix="/api")
    app.include_router(weekly_review.router, prefix="/api")
    app.include_router(links.router, prefix="/api")
    app.include_router(hevy.router, prefix="/api")
    app.include_router(recovery.router, prefix="/api")
    app.include_router(disruptions.router, prefix="/api")
    app.include_router(health_signals.router, prefix="/api")
    app.include_router(sick.router, prefix="/api")
    app.include_router(records.router, prefix="/api")
    web_dir = config.web_dir()
    if web_dir is not None:
        app.mount("/", SinglePageAppFiles(directory=web_dir, html=True), name="web")
    return app
