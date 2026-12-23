from dataclasses import replace
from datetime import date, timedelta

import pytest

from run_app.errors import ActivityNotFoundError, GarminUnavailableError, LapMatchingError
from run_app.managers.charts import STOPPED_S_PER_M, chart_points, time_in_hr_zones
from run_app.managers.pace_zones import PaceZoneManager
from run_app.managers.review import ReviewManager
from run_app.managers.route import EVEN_PACE_S_PER_M, THUMBNAIL_POINTS, route, thumbnail
from run_app.managers.splits import distance_splits
from run_app.models import (
    Activity,
    ActivityFile,
    ActivityRoute,
    ActivityType,
    EffortDistance,
    FileState,
    HeartRateZones,
    HrZoneTime,
    Lap,
    LapIntensity,
    LatLon,
    LegKind,
    PaceBand,
    PaceZoneName,
    Phase,
    Plan,
    PlanKind,
    PlanState,
    Recording,
    Rep,
    RepVerdict,
    Result,
    ReviewLap,
    RunEffort,
    RunReview,
    RunSession,
    RunType,
    Sample,
    SessionTotals,
    SkeletonWeek,
    StepKind,
    StepMatch,
    StoredGarminKey,
)
from run_app.units import METERS_PER_KM, METERS_PER_MILE
from tests.fakes import (
    FakeActivityFileSource,
    FakeActivityFileStore,
    FakeActivityLookup,
    FakeActivityRouteStore,
    FakeClock,
    FakeGarminKeyStore,
    FakeHeartRateZoneStore,
    FakeLapMatchingStore,
    FakePlanBuildStore,
    FakePlanStore,
    FakeRecordingReader,
    FakeResultStore,
    FakeRunEfforts,
    a_run,
)
from tests.plans import HALF, MILE_M, ZONES, lift, run

KEY = StoredGarminKey(api_key="key", expires_on=date(2027, 10, 3))
TOTALS = SessionTotals(max_hr=175, ascent_m=26, cadence_spm=162)
RECORDING = Recording(
    laps=(Lap(600.0, 1609.344, 140, LapIntensity.INTERVAL),),
    samples=(Sample(0.0, 0.0), Sample(600.0, 1609.344)),
    totals=TOTALS,
)
RUN = a_run(1, 24)
RUN_DAY = RUN.started_at_local.date()
LIFT = Activity(
    garmin_id=2,
    type=ActivityType.STRENGTH,
    name="Strength",
    started_at_local=RUN.started_at_local,
    started_at_utc=RUN.started_at_utc,
    duration_s=2358.0,
)


def manager_with(  # noqa: PLR0913
    source: FakeActivityFileSource,
    files: FakeActivityFileStore | None = None,
    key: StoredGarminKey | None = KEY,
    recording: Recording | None = RECORDING,
    routes: FakeActivityRouteStore | None = None,
    *,
    hr_zones: FakeHeartRateZoneStore | None = None,
    sessions: FakePlanStore | None = None,
    results: tuple[Result, ...] = (),
    matchings: FakeLapMatchingStore | None = None,
    efforts: FakeRunEfforts | None = None,
) -> ReviewManager:
    return ReviewManager(
        FakeActivityLookup(RUN, LIFT),
        files if files is not None else FakeActivityFileStore(),
        source,
        FakeRecordingReader(recording),
        FakeGarminKeyStore(key),
        routes=routes if routes is not None else FakeActivityRouteStore(),
        hr_zones=hr_zones if hr_zones is not None else FakeHeartRateZoneStore(),
        sessions=sessions if sessions is not None else FakePlanStore(FakePlanBuildStore()),
        zones=PaceZoneManager(
            FakeResultStore(*results), FakeActivityLookup(), lambda: RUN_DAY, FakeClock().now
        ),
        matchings=matchings if matchings is not None else FakeLapMatchingStore(),
        efforts=efforts if efforts is not None else FakeRunEfforts(),
        now=FakeClock().now,
    )


def test_a_review_has_the_best_efforts_of_a_run_with_the_ranks_of_the_top_10() -> None:
    mile = RunEffort(EffortDistance.MILE, 400.0, rank=10)
    five_k = RunEffort(EffortDistance.FIVE_K, 1300.0, rank=11)
    efforts = FakeRunEfforts({1: [mile, five_k], 2: [mile]})
    manager = manager_with(FakeActivityFileSource(), efforts=efforts)

    assert manager.review(1).efforts == (mile, replace(five_k, rank=None))
    assert manager.review(2).efforts == ()


def test_two_opens_download_the_file_once() -> None:
    source = FakeActivityFileSource()
    files = FakeActivityFileStore()
    manager = manager_with(source, files)

    first = manager.review(1)
    second = manager.review(1)

    assert source.downloads == [1]
    assert files.files[1] == ActivityFile(1, FakeClock.START, b"zip")
    assert first == second
    assert first.file == FileState.READ
    assert first.laps == (ReviewLap("Lap 1", 1609.344, 600.0, 140),)
    assert first.totals == TOTALS
    assert sum(split.distance_m for split in first.splits) == pytest.approx(RUN.distance_m)
    assert first.route is None
    assert [p.distance_m for p in first.chart] == [0.0, 1609.344]
    assert first.hr_zones is None


def test_a_file_with_gps_gives_the_route_and_stores_its_thumbnail() -> None:
    recording = Recording((), gps_run([6.0, 5.0, 4.0]), TOTALS)
    routes = FakeActivityRouteStore()

    review = manager_with(FakeActivityFileSource(), recording=recording, routes=routes).review(1)

    assert review.route is not None
    assert review.route.points[0].position == LatLon(40.0, -74.0)
    stored = routes.routes[1]
    assert stored.computed_at == FakeClock.START
    assert stored.thumbnail == thumbnail(recording.samples)


@pytest.mark.parametrize("recording", [RECORDING, None], ids=["no gps", "unreadable"])
def test_a_file_with_no_route_stores_that_it_has_none(recording: Recording | None) -> None:
    routes = FakeActivityRouteStore()

    manager_with(FakeActivityFileSource(), recording=recording, routes=routes).review(1)

    assert routes.routes[1] == ActivityRoute(1, FakeClock.START, None)


def test_missing_routes_are_stored_for_runs_newest_first_up_to_the_limit() -> None:
    routes = FakeActivityRouteStore(runs=[5, 4, 3])
    source = FakeActivityFileSource()
    recording = Recording((), gps_run([5.0, 4.0]), TOTALS)

    manager_with(source, recording=recording, routes=routes).record_missing_routes(2)

    assert source.downloads == [5, 4]
    assert sorted(routes.routes) == [4, 5]
    assert routes.routes[5].thumbnail == thumbnail(recording.samples)


def test_missing_routes_stop_at_the_first_garmin_failure() -> None:
    routes = FakeActivityRouteStore(runs=[5, 4])
    source = FakeActivityFileSource(error=GarminUnavailableError())

    manager_with(source, routes=routes).record_missing_routes(25)

    assert source.downloads == [5]
    assert routes.routes == {}


def test_a_run_with_no_file_gets_no_route_and_is_not_asked_for_again() -> None:
    routes = FakeActivityRouteStore(runs=[5])
    source = FakeActivityFileSource(content=None)
    manager = manager_with(source, routes=routes)

    manager.record_missing_routes(25)
    manager.record_missing_routes(25)

    assert source.downloads == [5]
    assert routes.routes[5] == ActivityRoute(5, FakeClock.START, None)


def test_garmin_down_stores_no_route_and_a_stored_route_is_kept() -> None:
    routes = FakeActivityRouteStore()
    manager_with(FakeActivityFileSource(error=GarminUnavailableError()), routes=routes).review(1)
    assert routes.routes == {}

    kept = ActivityRoute(1, FakeClock.START, (LatLon(1.0, 2.0), LatLon(1.1, 2.0)))
    routes.upsert(kept)
    manager_with(FakeActivityFileSource(), routes=routes).review(1)
    assert routes.routes[1] == kept


def test_a_run_with_no_file_is_not_downloaded_again() -> None:
    source = FakeActivityFileSource(content=None)
    manager = manager_with(source)

    assert manager.review(1).file == FileState.NONE
    assert manager.review(1).file == FileState.NONE
    assert source.downloads == [1]


def test_a_file_with_nothing_to_read_shows_no_laps() -> None:
    review = manager_with(FakeActivityFileSource(), recording=None).review(1)

    assert review == RunReview(RUN, FileState.NONE)


def test_a_strength_activity_shows_no_laps_and_is_not_downloaded() -> None:
    source = FakeActivityFileSource()

    review = manager_with(source).review(2)

    assert review == RunReview(LIFT, FileState.NONE)
    assert source.downloads == []
    # Linked to a lift, it shows the lift and is not unplanned.
    plans = plan_with(strength=LIFT)
    linked = manager_with(source, sessions=plans).review(2)
    assert (linked.session, linked.unplanned) == (plans.sessions_of([2])[2], False)
    assert source.downloads == []


def test_a_run_with_no_session_is_unplanned_from_the_first_plan_day() -> None:
    assert manager_with(FakeActivityFileSource(), sessions=plan_with()).review(1).unplanned
    assert not manager_with(FakeActivityFileSource()).review(1).unplanned


@pytest.mark.parametrize(
    ("starts_on", "weeks", "linkable"),
    [
        (date(2026, 11, 16), 2, True),
        (date(2026, 11, 16), 1, False),
        (date(2026, 11, 25), 1, False),
    ],
    ids=["in week 2", "after the last week", "before the first day"],
)
def test_a_run_in_a_week_of_the_active_plan_is_linkable(
    starts_on: date, weeks: int, *, linkable: bool
) -> None:
    plans = plan_with()
    skeleton = tuple(
        SkeletonWeek(n, starts_on + timedelta(weeks=n - 1), Phase.BASE, 0, 0)
        for n in range(1, weeks + 1)
    )
    plans.plans[0] = replace(plans.plans[0], starts_on=starts_on, weeks=skeleton)

    assert manager_with(FakeActivityFileSource(), sessions=plans).review(1).linkable is linkable
    assert not manager_with(FakeActivityFileSource()).review(1).linkable


def test_garmin_down_keeps_the_summary_and_tries_again() -> None:
    source = FakeActivityFileSource(error=GarminUnavailableError())
    files = FakeActivityFileStore()
    manager = manager_with(source, files)

    review = manager.review(1)

    assert (review.activity, review.file, review.laps) == (RUN, FileState.UNAVAILABLE, ())
    # The linked session shows while Garmin is down.
    down_source = FakeActivityFileSource(error=GarminUnavailableError())
    down = manager_with(down_source, sessions=plan_with(RunType.EASY)).review(1)
    assert (down.file, down.session) == (
        FileState.UNAVAILABLE,
        plan_with(RunType.EASY).sessions_of([1])[1],
    )
    assert files.files == {}
    source.error = None
    assert manager.review(1).file == FileState.READ
    assert source.downloads == [1, 1]


def test_no_key_and_no_stored_file_is_unavailable() -> None:
    source = FakeActivityFileSource()

    assert manager_with(source, key=None).review(1).file == FileState.UNAVAILABLE
    assert source.downloads == []


def test_an_unknown_activity_raises() -> None:
    with pytest.raises(ActivityNotFoundError):
        manager_with(FakeActivityFileSource()).review(3)


def lap(intensity: LapIntensity) -> Lap:
    return Lap(300.0, 1000.0, 150, intensity)


@pytest.mark.parametrize(
    ("intensities", "names"),
    [
        (
            "warmup active rest active cooldown cooldown",
            ["Warm-up", "Rep 1", "Recovery", "Rep 2", "Cool-down", "Cool-down"],
        ),
        ("interval interval", ["Lap 1", "Lap 2"]),
    ],
    ids=["workout", "auto laps"],
)
def test_laps_are_named_by_workout_step_or_by_number(
    intensities: str,
    names: list[str],
) -> None:
    laps = tuple(lap(LapIntensity(i)) for i in intensities.split())
    recording = Recording(laps, (), SessionTotals())

    review = manager_with(FakeActivityFileSource(), recording=recording).review(1)

    assert [lap.name for lap in review.laps] == names
    # An activity with no linked session gets no scores.
    assert {lap.score for lap in review.laps} == {None}
    assert review.rep_zone is None


TEMPO_STEPS = (
    (StepKind.WARMUP, 0.75, 1, 0.0),
    (StepKind.WORK, 1.5, 1, 0.0),
    (StepKind.COOLDOWN, 0.75, 1, 0.0),
)


def plan_with(
    run_type: RunType | None = None,
    *,
    strength: Activity | None = None,
    steps: tuple[tuple[StepKind, float, int, float], ...] = (),
) -> FakePlanStore:
    """An active plan from November 16 whose session on the day of RUN, with `steps`, links to
    it, and whose lift links to `strength`."""
    runs = (
        ()
        if run_type is None
        else (replace(run(RUN_DAY, run_type, 6, steps=steps), id=1, activity=RUN),)
    )
    lifts = (
        () if strength is None else (replace(lift(RUN_DAY, "Lift A", []), id=2, activity=strength),)
    )
    plan = Plan(
        1,
        PlanKind.EVENT,
        PlanState.ACTIVE,
        HALF,
        date(2026, 11, 16),
        0,
        (),
        runs,
        FakeClock.START,
        lifts=lifts,
    )
    return FakePlanStore(FakePlanBuildStore(), plan)


def zone_of(name: PaceZoneName) -> tuple[float, float]:
    """The slow and the fast bound of a zone of ZONES, in seconds per kilometer."""
    zone = next(z for z in ZONES.zones if z.name == name)
    return zone.slow_s_per_km, zone.fast_s_per_km


def workout(name: PaceZoneName) -> Recording:
    """Warm-up, then three 1 km reps: in the middle of the zone, 5 s/km fast and 6 s/km slow,
    with recoveries between them, then a cool-down."""
    slow, fast = zone_of(name)
    reps = [
        Lap(t, 1000.0, 160, LapIntensity.ACTIVE) for t in [(slow + fast) / 2, fast - 5, slow + 6]
    ]
    easy = Lap(360.0, 1000.0, 140, LapIntensity.WARMUP)
    rest = Lap(120.0, 300.0, 140, LapIntensity.RECOVERY)
    cool = Lap(360.0, 1000.0, 140, LapIntensity.COOLDOWN)
    return Recording((easy, reps[0], rest, reps[1], rest, reps[2], cool), (), SessionTotals())


@pytest.mark.parametrize("run_type", [RunType.THRESHOLD, RunType.INTERVAL, RunType.REPETITION])
def test_each_rep_of_a_hard_session_is_scored_against_its_pace_zone(run_type: RunType) -> None:
    name = PaceZoneName(run_type.value)
    manager = manager_with(
        FakeActivityFileSource(),
        recording=workout(name),
        sessions=plan_with(run_type),
        results=(ZONES.result,),
    )

    review = manager.review(1)

    assert [(lap.name, lap.score and lap.score.verdict) for lap in review.laps] == [
        ("Warm-up", None),
        ("Rep 1", RepVerdict.IN_ZONE),
        ("Recovery", None),
        ("Rep 2", RepVerdict.FAST),
        ("Recovery", None),
        ("Rep 3", RepVerdict.SLOW),
        ("Cool-down", None),
    ]
    offs = [lap.score.off_s_per_km for lap in review.laps if lap.score is not None]
    assert offs == pytest.approx([0.0, 5.0, 6.0])
    assert review.rep_zone == next(z for z in ZONES.zones if z.name == name)
    assert review.session == plan_with(run_type).sessions_of([1])[1]


def plain_laps(*laps: tuple[float, PaceZoneName, float]) -> Recording:
    """Laps with no workout step, from miles, a pace zone and seconds per km faster than the
    middle of the zone."""
    out: list[Lap] = []
    for miles, name, faster in laps:
        slow, fast = zone_of(name)
        meters = miles * MILE_M
        out.append(
            Lap(meters / 1000 * ((slow + fast) / 2 - faster), meters, 150, LapIntensity.ACTIVE)
        )
    return Recording(tuple(out), (), SessionTotals())


def test_plain_laps_of_a_hard_session_are_matched_to_its_steps() -> None:
    """A short warm-up, the tempo over a mile auto-lap, and a cool-down that ran long."""
    easy, threshold = PaceZoneName.EASY, PaceZoneName.THRESHOLD
    recording = plain_laps(
        (0.5, easy, 0), (1.0, threshold, 0), (0.51, threshold, 0), (1.0, easy, 0), (0.04, easy, 0)
    )
    manager = manager_with(
        FakeActivityFileSource(),
        recording=recording,
        sessions=plan_with(RunType.THRESHOLD, steps=TEMPO_STEPS),
        results=(ZONES.result,),
    )

    review = manager.review(1)

    assert [lap.name for lap in review.laps] == ["Lap 1", "Lap 2", "Lap 3", "Lap 4", "Lap 5"]
    lap_steps = review.lap_steps
    assert lap_steps is not None
    assert lap_steps.match is StepMatch.AUTOMATIC
    assert lap_steps.matching == (0, 1, 1, 2, 2)
    assert [(s.kind, s.name, s.laps) for s in lap_steps.steps] == [
        (LegKind.WARMUP, "Warm-up", (0,)),
        (LegKind.REP, "Threshold", (1, 2)),
        (LegKind.COOLDOWN, "Cool-down", (3, 4)),
    ]
    tempo = lap_steps.steps[1]
    assert tempo.distance_m == pytest.approx(1.51 * MILE_M)
    assert tempo.average_hr == 150
    assert tempo.score is not None
    assert tempo.score.verdict is RepVerdict.IN_ZONE
    assert [s.score for s in lap_steps.steps if s.kind is not LegKind.REP] == [None, None]
    assert review.rep_zone == next(z for z in ZONES.zones if z.name == threshold)
    # The weekly review reads the matched rep from the file that the review stored.
    session = plan_with(RunType.THRESHOLD, steps=TEMPO_STEPS).sessions_of([1])[1]
    assert isinstance(session, RunSession)
    assert manager.trend_reps(session) == (Rep(tempo.distance_m, tempo.timer_s, 150),)


DEC_9 = (
    (0.5, PaceZoneName.EASY, 0),
    (1.0, PaceZoneName.THRESHOLD, 0),
    (0.51, PaceZoneName.THRESHOLD, 0),
    (1.0, PaceZoneName.EASY, 0),
    (0.04, PaceZoneName.EASY, 0),
)


def test_the_runner_matches_the_laps_by_hand_until_the_steps_change() -> None:
    matchings = FakeLapMatchingStore()
    plans = plan_with(RunType.THRESHOLD, steps=TEMPO_STEPS)
    manager = manager_with(
        FakeActivityFileSource(),
        recording=plain_laps(*DEC_9),
        sessions=plans,
        results=(ZONES.result,),
        matchings=matchings,
    )

    review = manager.match_laps(1, [0, 0, 1, 2, 2])

    assert review.lap_steps is not None
    assert review.lap_steps.match is StepMatch.MANUAL
    assert [s.laps for s in review.lap_steps.steps] == [(0, 1), (2,), (3, 4)]
    with pytest.raises(LapMatchingError):
        manager.match_laps(1, [0, 2, 1, 2, 2])
    # Other steps for the session: the saved matching no longer holds.
    saved = matchings.matchings[1]
    matchings.save(replace(saved, steps_key="warmup,1207,1,0"))
    stale = manager.review(1).lap_steps
    assert stale is not None
    assert stale.match is StepMatch.AUTOMATIC
    matchings.save(saved)
    reset = manager.reset_laps(1).lap_steps
    assert reset is not None
    assert reset.match is StepMatch.AUTOMATIC
    assert matchings.matchings == {}


def test_laps_that_do_not_fit_the_steps_match_none() -> None:
    """The tempo ran at an easy pace, far outside the threshold zone."""
    easy = PaceZoneName.EASY
    manager = manager_with(
        FakeActivityFileSource(),
        recording=plain_laps((0.75, easy, 0), (1.5, easy, 0), (0.75, easy, 0)),
        sessions=plan_with(RunType.THRESHOLD, steps=TEMPO_STEPS),
        results=(ZONES.result,),
    )

    review = manager.review(1)

    assert review.lap_steps is not None
    assert review.lap_steps.match is StepMatch.NONE
    assert review.lap_steps.matching == (0, 1, 2)
    assert {s.laps for s in review.lap_steps.steps} == {()}
    assert review.rep_zone is None
    session = plan_with(RunType.THRESHOLD, steps=TEMPO_STEPS).sessions_of([1])[1]
    assert isinstance(session, RunSession)
    assert manager.trend_reps(session) is None


def test_laps_from_a_workout_on_the_watch_keep_their_own_steps() -> None:
    manager = manager_with(
        FakeActivityFileSource(),
        recording=workout(PaceZoneName.THRESHOLD),
        sessions=plan_with(RunType.THRESHOLD, steps=TEMPO_STEPS),
        results=(ZONES.result,),
    )

    review = manager.review(1)

    assert review.lap_steps is None
    assert review.laps[1].name == "Rep 1"


@pytest.mark.parametrize(
    ("run_type", "results", "intensities"),
    [
        (RunType.EASY, (ZONES.result,), None),
        (RunType.LONG, (ZONES.result,), None),
        (RunType.RACE, (ZONES.result,), None),
        (RunType.THRESHOLD, (), None),
        (RunType.THRESHOLD, (ZONES.result,), LapIntensity.INTERVAL),
    ],
    ids=["easy run", "long run", "race", "no pace zones", "auto laps"],
)
def test_only_the_workout_reps_of_a_hard_session_with_pace_zones_are_scored(
    run_type: RunType, results: tuple[Result, ...], intensities: LapIntensity | None
) -> None:
    recording = workout(PaceZoneName.THRESHOLD)
    if intensities is not None:
        recording = replace(
            recording, laps=tuple(replace(lap, intensity=intensities) for lap in recording.laps)
        )
    manager = manager_with(
        FakeActivityFileSource(),
        recording=recording,
        sessions=plan_with(run_type),
        results=results,
    )

    review = manager.review(1)

    assert {lap.score for lap in review.laps} == {None}
    assert review.rep_zone is None
    assert review.session is not None


def even_run(miles: float, seconds_per_mile: float) -> list[Sample]:
    """Samples every 10 s at an even pace. HR is 140 in the first mile, then 160.

    The road climbs 10 m each mile.
    """
    samples: list[Sample] = []
    total_s = miles * seconds_per_mile
    t = 0.0
    while t <= total_s:
        distance = t / seconds_per_mile * METERS_PER_MILE
        hr = 140 if distance <= METERS_PER_MILE else 160
        samples.append(Sample(t, distance, hr, 300 + 10 * distance / METERS_PER_MILE))
        t += 10
    return samples


def test_the_splits_add_up_to_the_distance_and_the_time() -> None:
    distance_m = 2.5 * METERS_PER_MILE

    splits = distance_splits(even_run(2.5, 600), distance_m, 1500.0, METERS_PER_MILE)
    km_splits = distance_splits(even_run(2.5, 600), distance_m, 1500.0, METERS_PER_KM)

    assert [(s.distance_m, s.timer_s, s.average_hr) for s in splits] == [
        (METERS_PER_MILE, 600.0, 140),
        (METERS_PER_MILE, 600.0, 160),
        (METERS_PER_MILE / 2, 300.0, 160),
    ]
    assert [s.elevation_change_m for s in splits] == pytest.approx([10.0, 10.0, 5.0])
    assert sum(s.distance_m for s in splits) == distance_m
    assert sum(s.timer_s for s in splits) == 1500.0
    assert len(km_splits) == 5
    assert sum(s.distance_m for s in km_splits) == pytest.approx(distance_m)
    assert sum(s.timer_s for s in km_splits) == pytest.approx(1500.0)


def test_a_whole_number_of_miles_has_no_part_mile() -> None:
    splits = distance_splits(even_run(2, 500), 2 * METERS_PER_MILE, 1000.0, METERS_PER_MILE)
    km_miles = 2 * METERS_PER_KM / METERS_PER_MILE
    km_splits = distance_splits(
        even_run(km_miles, 500), 2 * METERS_PER_KM, km_miles * 500, METERS_PER_KM
    )

    assert [(s.distance_m, s.timer_s) for s in splits] == [
        (METERS_PER_MILE, 500.0),
        (METERS_PER_MILE, 500.0),
    ]
    assert [s.distance_m for s in km_splits] == pytest.approx([METERS_PER_KM, METERS_PER_KM])


def test_samples_with_no_distance_give_no_splits() -> None:
    assert distance_splits([Sample(0.0), Sample(10.0)], 1000.0, 10.0, METERS_PER_MILE) == ()
    assert chart_points([Sample(0.0), Sample(10.0)]) == ()


FLOORS = (110, 130, 150, 160, 170)


def zones_of(sport: str, floors: tuple[int, int, int, int, int] = FLOORS) -> HeartRateZones:
    return HeartRateZones(sport, floors, FakeClock.START)


def test_the_run_review_uses_the_running_zones_before_the_default() -> None:
    recording = Recording((), tuple(even_run(1, 600)), TOTALS)
    default = zones_of("DEFAULT", (100, 120, 140, 150, 155))

    with_running = manager_with(
        FakeActivityFileSource(),
        recording=recording,
        hr_zones=FakeHeartRateZoneStore(default, zones_of("RUNNING")),
    ).review(1)
    default_only = manager_with(
        FakeActivityFileSource(), recording=recording, hr_zones=FakeHeartRateZoneStore(default)
    ).review(1)
    no_zones = manager_with(FakeActivityFileSource(), recording=recording).review(1)

    assert with_running.hr_zones is not None
    assert [z.time_s for z in with_running.hr_zones] == [0, 2227, 0, 0, 0]
    assert default_only.hr_zones is not None
    assert [z.time_s for z in default_only.hr_zones] == [0, 0, 2227, 0, 0]
    assert [z.floor_bpm for z in default_only.hr_zones] == [None, 120, 140, 150, 155]
    assert no_zones.hr_zones is None


def test_the_times_in_heart_rate_zones_add_up_to_the_activity_time() -> None:
    samples = [
        Sample(5.0, 10.0, None),
        Sample(10.0, 20.0, 120),
        Sample(20.5, 40.0, None),
        Sample(30.0, 60.0, 155),
        Sample(40.0, 80.0, 175),
    ]

    zones = time_in_hr_zones(samples, FLOORS, 60.4)

    assert zones is not None
    assert zones == (
        HrZoneTime(1, None, 130, 21),
        HrZoneTime(2, 130, 150, 0),
        HrZoneTime(3, 150, 160, 9),
        HrZoneTime(4, 160, 170, 0),
        HrZoneTime(5, 170, None, 30),
    )
    assert sum(z.time_s for z in zones) == round(60.4)


def test_samples_past_the_activity_time_are_cut_and_no_hr_gives_no_zones() -> None:
    samples = [Sample(0.0, 0.0, 165), Sample(50.0, 100.0, 165), Sample(80.0, 160.0, 175)]

    zones = time_in_hr_zones(samples, FLOORS, 60.0)

    assert zones is not None
    assert [z.time_s for z in zones] == [0, 0, 0, 50, 10]
    half = time_in_hr_zones(samples, FLOORS, 60.5)
    assert half is not None
    assert sum(z.time_s for z in half) == 61
    assert time_in_hr_zones([Sample(0.0, 0.0), Sample(10.0, 20.0)], FLOORS, 10.0) is None


def test_the_chart_has_a_point_every_10_m_and_a_stop_leaves_a_gap_in_pace() -> None:
    samples = list(even_run(1, 480))
    stop = samples[len(samples) // 2]
    stopped = [
        replace(s, timer_s=s.timer_s + (300 if s.timer_s > stop.timer_s else 0)) for s in samples
    ]

    points = chart_points(stopped)

    # The samples are 33.5 m apart, so the chart keeps each one.
    assert [p.distance_m for p in points] == [s.distance_m for s in stopped]
    assert points[0].heart_rate == 140
    assert points[0].altitude_m == 300
    paces = [p.pace_s_per_m for p in points]
    assert paces[0] == pytest.approx(480 / METERS_PER_MILE)
    assert None in paces
    assert all(p is None or p <= STOPPED_S_PER_M for p in paces)


def gps_run(
    paces_s_per_m: list[float], km_each: float = 1.0, gps_from_m: float = 0.0
) -> tuple[Sample, ...]:
    """Samples every 10 m due north, one stretch of `km_each` at each pace in turn."""
    samples: list[Sample] = []
    t = 0.0
    d = 0.0
    for pace in paces_s_per_m:
        for _ in range(round(km_each * 100)):
            position = LatLon(40.0 + d / 111_320, -74.0) if d >= gps_from_m else None
            samples.append(Sample(t, d, position=position))
            t += pace * 10
            d += 10
    samples.append(Sample(t, d, position=LatLon(40.0 + d / 111_320, -74.0)))
    return tuple(samples)


def test_the_route_bands_the_slow_middle_and_fast_thirds() -> None:
    result = route(gps_run([6.0, 5.0, 4.0]))

    assert result is not None
    assert result.bounds is not None
    faster, slower = result.bounds
    assert 4.0 <= faster <= 5.0 <= slower <= 6.0
    bands = [point.band for point in result.points]
    assert bands[0] == PaceBand.SLOW
    assert bands[len(bands) // 2] == PaceBand.MIDDLE
    assert bands[-1] == PaceBand.FAST


def test_a_stretch_at_a_bound_stays_in_one_band() -> None:
    # The second and fourth stretches set the bounds, so rounding must not flip their points.
    result = route(gps_run([0.36, 0.28, 0.47, 0.27, 0.45]))

    assert result is not None
    assert result.bounds == pytest.approx((0.28, 0.45))
    bands = [point.band for point in result.points]
    assert set(bands[110:190]) == {PaceBand.MIDDLE}
    assert set(bands[410:490]) == {PaceBand.MIDDLE}


def test_an_even_pace_gives_one_band() -> None:
    nearly_even = 5.0 + EVEN_PACE_S_PER_M / 4

    result = route(gps_run([5.0, nearly_even, 5.0]))

    assert result is not None
    assert result.bounds is None
    assert {point.band for point in result.points} == {PaceBand.MIDDLE}


def test_the_route_starts_where_gps_starts() -> None:
    result = route(gps_run([5.0], gps_from_m=500.0))

    assert result is not None
    assert result.points[0].position.lat == pytest.approx(40.0 + 500 / 111_320)


@pytest.mark.parametrize(
    "samples",
    [even_run(2, 500), [Sample(0.0, 0.0, position=LatLon(40.0, -74.0))]],
    ids=["no gps", "one position"],
)
def test_samples_that_make_no_line_give_no_route(samples: list[Sample]) -> None:
    assert route(samples) is None
    assert thumbnail(samples) is None


def test_the_thumbnail_spreads_its_points_from_start_to_finish() -> None:
    samples = gps_run([5.0, 4.0, 6.0])

    points = thumbnail(samples)

    assert points is not None
    assert len(points) <= THUMBNAIL_POINTS
    assert points[0] == samples[0].position
    assert points[-1] == samples[-1].position


def test_trend_reps_read_the_stored_file_and_never_download() -> None:
    source, files = FakeActivityFileSource(), FakeActivityFileStore()
    session = plan_with(RunType.THRESHOLD).sessions_of([1])[1]
    assert isinstance(session, RunSession)
    recording = workout(PaceZoneName.THRESHOLD)
    manager = manager_with(source, files, recording=recording, results=(ZONES.result,))

    assert manager.trend_reps(session) is None
    files.add(ActivityFile(1, FakeClock.START, b"zip"))
    reps = manager.trend_reps(session)

    work = [lap for lap in recording.laps if lap.intensity is LapIntensity.ACTIVE]
    assert reps == tuple(Rep(lap.distance_m, lap.timer_s, lap.average_hr) for lap in work)
    assert len(work) == 3
    assert manager.trend_reps(replace(session, activity=None)) is None
    assert source.downloads == []
