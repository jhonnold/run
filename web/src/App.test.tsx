import {
  act,
  cleanup,
  fireEvent,
  render,
  renderHook,
  screen,
  waitFor,
  within,
} from "@testing-library/react";
import { useEffect, useLayoutEffect, useState } from "react";
import type { ReactElement } from "react";
import { MemoryRouter } from "react-router";
import { afterEach, describe, expect, it, vi } from "vitest";

import { App } from "./App";
import type { FitnessTrend, NextWeek, NextWeekClient } from "./nextWeekApi";
import type { Effort, Records, RecordsClient } from "./recordsApi";
import {
  ActivitiesError,
  AdjustmentsError,
  DecisionError,
  DisruptionError,
  GarminError,
  PaceZonesError,
  MoveBreaksError,
  PlansError,
  SettingsError,
  NiggleError,
  SickError,
  WeeklyReviewError,
} from "./api";
import type {
  ActivitiesClient,
  Activity,
  Adjustment,
  AdjustmentsClient,
  BuildsClient,
  Baseline,
  BaselineCorrections,
  ClaudeClient,
  ClaudeStatus,
  CurrentFitness,
  Disruption,
  CarryOptions,
  CarryPreview,
  DisruptionLimits,
  LostRun,
  DisruptionsClient,
  ExerciseChoice,
  GarminClient,
  GarminConnection,
  GoalEvent,
  Gear,
  GuardrailLimits,
  HomeGym,
  LiftExercise,
  LiftingSession,
  LinkChoices,
  LinkClient,
  LinkPreview,
  ListedActivity,
  MissedSessionsClient,
  PaceZones,
  PaceZonesClient,
  Plan,
  PlanBuild,
  PlanChange,
  PlanTypes,
  Plans,
  PlansClient,
  Prediction,
  PredictionsClient,
  RebuildOutcome,
  RecoveryLength,
  Weekday,
  RestTimers,
  RejectOutcome,
  ResultEntry,
  RunReview,
  LapStepsClient,
  ReviewLap,
  ReviewStep,
  ActivitySession,
  RunSession,
  Route,
  SessionActivity,
  RunReviewClient,
  SettingsClient,
  Niggle,
  NiggleDraft,
  NiggleLimits,
  NigglesClient,
  SickClient,
  SickEntry,
  SickLimits,
  SyncClient,
  SyncStatus,
  TriggerLimits,
  TuneUpRace,
  Units,
  WaitingClient,
  WeeklyReview,
  WeeklyReviewClient,
  WellAgain,
  WeeklyTemplate,
} from "./api";
import { KG_PER_LB, METERS_PER_MILE, parseDuration } from "./format";
import { HEALTH_SIGNALS, HealthSignalsError } from "./healthSignalsApi";
import type {
  HealthSignal,
  HealthSignals,
  HealthSignalsClient,
  HealthSyncStatus,
} from "./healthSignalsApi";
import { HevyProvider, SEND_POLL_MS, SEND_POLLS, useHevy } from "./hevy";
import { HevyError } from "./hevyApi";
import type {
  DoneSet,
  HevyClient,
  HevyConnection,
  LiftReview,
  RoutineStatus,
  WorkoutLinkPreview,
} from "./hevyApi";
import type { MapViewComponent, MapViewProps } from "./map/MapView";
import { SettingsProvider } from "./settings";
import { SyncProvider, useSync } from "./sync";
import { WaitingProvider, useWaiting } from "./waiting";
import { useEscape } from "./pages/DecisionDialogs";
import { EntryDialog } from "./pages/EntryDialog";
import { NiggleDialog } from "./pages/NiggleDialog";
import { PHONE_MENU_ID } from "./shell/PhoneHeader";
import type { NiggleView } from "./pages/NiggleDialog";
import {
  DeleteDisruptionDialog,
  DisruptionDialog,
} from "./pages/DisruptionDialog";
import { isoDate, weekStart } from "./weeks";

const NOT_CONNECTED: GarminConnection = {
  connected: false,
  expiresOn: null,
  daysLeft: null,
  expiresSoon: false,
};

function connectedFor(daysLeft: number, expiresOn = "2027-10-03") {
  return {
    connected: true,
    expiresOn,
    daysLeft,
    expiresSoon: daysLeft <= 14,
  } satisfies GarminConnection;
}

const REJECTED =
  "Garmin rejected this key (401). Check that you copied all of it and that it is not expired.";

function garminWith(
  connection: GarminConnection,
  connect: GarminClient["connect"] = () =>
    Promise.reject(new GarminError(REJECTED)),
): GarminClient {
  return { get: () => Promise.resolve(connection), connect };
}

function enterKey(apiKey: string, expiresOn: string): void {
  fireEvent.change(screen.getByLabelText("Personal API key"), {
    target: { value: apiKey },
  });
  fireEvent.change(screen.getByLabelText("Expires on"), {
    target: { value: expiresOn },
  });
  fireEvent.click(screen.getByRole("button", { name: "Test connection" }));
}

const NOW = new Date("2026-11-29T16:24:00Z");

const NEVER_SYNCED: SyncStatus = {
  lastSyncedAt: null,
  lastAttemptAt: null,
  failed: false,
  error: null,
  nextSyncAt: null,
};

function syncWith(status: SyncStatus): SyncClient {
  return {
    get: () => Promise.resolve(status),
    syncNow: () => Promise.resolve(status),
  };
}

const TEMPLATE: WeeklyTemplate = {
  runDays: ["tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"],
  longRunDay: "saturday",
  liftingDays: ["tuesday", "thursday"],
  maxSessionMin: 60,
  maxLongRunMin: 150,
  longRunShareMax: null,
  longRunMaxM: null,
};

const GEAR: Gear[] = [
  { key: "dumbbells", name: "Dumbbells" },
  { key: "kettlebell", name: "Kettlebell" },
  { key: "bench", name: "Flat bench" },
];

/** A small catalog. The fake suggests the exercises that the saved gear allows. */
const EXERCISES: ExerciseChoice[] = [
  {
    key: "goblet_squat",
    name: "Goblet squat",
    group: "legs",
    needs: [["Dumbbells", "Kettlebell"]],
    approved: true,
  },
  {
    key: "reverse_lunge",
    name: "Reverse lunge",
    group: "legs",
    needs: [],
    approved: true,
  },
  {
    key: "kettlebell_swing",
    name: "Kettlebell swing",
    group: "legs",
    needs: [["Kettlebell"]],
    approved: true,
  },
  {
    key: "dead_bug",
    name: "Dead bug",
    group: "core",
    needs: [],
    approved: true,
  },
  {
    key: "copenhagen_plank",
    name: "Copenhagen plank",
    group: "core",
    needs: [["Flat bench"]],
    approved: true,
  },
  {
    key: "push_up",
    name: "Push-up",
    group: "upper",
    needs: [],
    approved: true,
  },
];

const NO_CORRECTIONS: BaselineCorrections = {
  weeklyDistanceM: null,
  runsPerWeek: null,
  longestRunM: null,
  easyPaceSPerKm: null,
};

/** A proposal from 5 weeks of runs: 25 miles and 4 runs a week. */
const BASELINE: Baseline = {
  weeks: Array.from({ length: 12 }, (_, index) => ({
    start: isoDate(weekStart(new Date(), 11 - index)),
    meters: index < 6 ? 0 : 25 * METERS_PER_MILE,
  })),
  historyWeeks: 5,
  proposed: {
    weeklyDistanceM: 25 * METERS_PER_MILE,
    runsPerWeek: 4,
    longestRunM: 10.2 * METERS_PER_MILE,
    easyPaceSPerKm: 555 / (METERS_PER_MILE / 1000),
    longestRunOn: "2026-10-25",
    easyRuns: 10,
  },
  corrections: NO_CORRECTIONS,
};

/** Settings kept in memory, so that a save shows on the next read. */
function settingsWith(
  units: Units = { distance: "mi", weight: "lb" },
  template: WeeklyTemplate = TEMPLATE,
  baseline: Baseline = BASELINE,
  /** What a saved new template does to the plan. */
  templateOutcome: RebuildOutcome = "no_plan",
): SettingsClient {
  let savedBaseline = baseline;
  let savedUnits = units;
  let savedTemplate = template;
  let savedHomeGym: HomeGym = { catalog: GEAR, gear: [], customGear: [] };
  let approved: Set<string> | null = null;
  let savedLength: RecoveryLength = "by_distance";
  let savedWeekStart: Weekday = "monday";
  let savedRestTimers: RestTimers = { legsS: 60, coreS: 60, upperS: 60 };
  const suggested = (): ExerciseChoice[] =>
    EXERCISES.filter(({ needs }) =>
      needs.every((options) =>
        options.some((name) =>
          GEAR.some(
            (gear) =>
              gear.name === name && savedHomeGym.gear.includes(gear.key),
          ),
        ),
      ),
    ).map((exercise) => ({
      ...exercise,
      approved: approved === null || approved.has(exercise.key),
    }));
  return {
    getUnits: () => Promise.resolve(savedUnits),
    saveUnits: (next) => {
      savedUnits = next;
      return Promise.resolve(next);
    },
    getWeeklyTemplate: () => Promise.resolve(savedTemplate),
    saveWeeklyTemplate: (next) => {
      if (next.runDays.length === 0) {
        return Promise.reject(new SettingsError("Pick at least one run day."));
      }
      const rebuild =
        JSON.stringify(next) === JSON.stringify(savedTemplate)
          ? "unchanged"
          : templateOutcome;
      savedTemplate = next;
      return Promise.resolve({ template: next, rebuild, build: null });
    },
    getHomeGym: () => Promise.resolve(savedHomeGym),
    saveHomeGym: (next) => {
      savedHomeGym = next;
      return Promise.resolve(next);
    },
    getExercises: () => Promise.resolve(suggested()),
    saveApprovedExercises: (keys) => {
      approved = new Set(keys);
      return Promise.resolve(suggested());
    },
    getBaseline: () => Promise.resolve(savedBaseline),
    saveBaselineCorrections: (corrections) => {
      if (
        savedBaseline.proposed === null &&
        Object.values(corrections).includes(null)
      ) {
        return Promise.reject(new SettingsError("Enter each value."));
      }
      savedBaseline = { ...savedBaseline, corrections };
      return Promise.resolve(savedBaseline);
    },
    getRecoveryLength: () => Promise.resolve(savedLength),
    saveRecoveryLength: (length) => {
      savedLength = length;
      return Promise.resolve(length);
    },
    getWeekStart: () => Promise.resolve(savedWeekStart),
    saveWeekStart: (day) => {
      savedWeekStart = day;
      return Promise.resolve(day);
    },
    getRestTimers: () => Promise.resolve(savedRestTimers),
    saveRestTimers: (next) => {
      savedRestTimers = next;
      return Promise.resolve(next);
    },
  };
}

/** A map that counts zooms, because jsdom has no WebGL and tests make no tile requests. */
const zooms: string[] = [];

function FakeMapView({ route, onReady }: MapViewProps): ReactElement {
  useEffect(() => {
    onReady?.({
      zoomIn: () => zooms.push("in"),
      zoomOut: () => zooms.push("out"),
    });
  }, [onReady]);
  return <div>Map of {route.points.length} points</div>;
}

/** The pace zones from a 10K in 44:10, from the backend's known pairs. */
const ZONES_10K: PaceZones = {
  result: {
    name: "10K",
    distanceM: 10_000,
    durationS: 2650,
    runOn: "2026-10-31",
    garminId: null,
  },
  zones: [
    { name: "easy", slowSPerKm: 374.22, fastSPerKm: 312.45 },
    { name: "threshold", slowSPerKm: 284.89, fastSPerKm: 271.75 },
    { name: "interval", slowSPerKm: 255.43, fastSPerKm: 245.04 },
    { name: "repetition", slowSPerKm: 235.54, fastSPerKm: 226.82 },
  ],
};

const PARK_5K = { name: "Park 5K", distanceM: 5000, durationS: 1200 };

/** The zones of a 5K in 20:00, from the backend's known pairs. */
const ZONES_5K: PaceZones["zones"] = [
  { name: "easy", slowSPerKm: 352.98, fastSPerKm: 294.45 },
  { name: "threshold", slowSPerKm: 268.41, fastSPerKm: 256.0 },
  { name: "interval", slowSPerKm: 240.61, fastSPerKm: 230.81 },
  { name: "repetition", slowSPerKm: 221.86, fastSPerKm: 213.65 },
];

/** Pace zones whose preview and log give the zones of a 5K in 20:00. */
function paceZonesWith(
  zones: PaceZones | null,
  logged: ResultEntry[] = [],
): PaceZonesClient {
  const after = (entry: ResultEntry): Promise<PaceZones> =>
    "name" in entry
      ? Promise.resolve({
          result: { ...entry, garminId: null },
          zones: ZONES_5K,
        })
      : Promise.resolve({
          result: { ...PARK_5K, runOn: "2026-11-28", garminId: entry.garminId },
          zones: ZONES_5K,
        });
  return {
    get: () => Promise.resolve(zones),
    preview: after,
    log: (entry) => {
      logged.push(entry);
      return after(entry);
    },
  };
}

const LOGGED_IN: ClaudeStatus = {
  loggedIn: true,
  method: "claude.ai",
  expiresAt: "2026-12-18T09:00:00Z",
  calls7Days: 3,
};

function claudeWith(status: ClaudeStatus): ClaudeClient {
  return { get: () => Promise.resolve(status) };
}

const VOLUMES_MI = [
  26, 28, 30, 33, 28, 34, 36, 30, 38, 40, 33, 42, 40, 32, 26, 18,
];
const LONG_RUNS_MI = [
  8, 9, 9, 10, 8, 11, 12, 9, 12, 13, 10, 14, 12, 10, 8, 13.1,
];

function run(
  on: string,
  runType: RunSession["runType"],
  miles: number,
  paceZone: RunSession["paceZone"],
  description = "",
): RunSession {
  const distanceM = miles * METERS_PER_MILE;
  return {
    id: null,
    on,
    runType,
    distanceM,
    paceZone,
    description,
    state: "planned",
    activity: null,
    steps: [],
    original: null,
    carriedFrom: null,
  };
}

function exercise(
  name: string,
  group: LiftExercise["group"],
  sets: number,
  reps: number,
  loadLb = 0,
  timed = false,
): LiftExercise {
  const key = name.toLowerCase().replaceAll(" ", "_");
  const loadKg = loadLb * KG_PER_LB;
  return { exercise: key, name, group, timed, sets, reps, loadKg, restS: 60 };
}

/** A light lift on the Tuesday before a threshold run, and heavy legs on Thursday. */
const LIFTS: LiftingSession[] = [
  {
    id: 11,
    on: "2026-12-01",
    description: "Lift B",
    minutes: 10,
    groups: ["legs", "core"],
    heavyLegs: false,
    state: "planned",
    profile: "home",
    markedAt: null,
    markedMin: null,
    exercises: [
      exercise("Reverse lunge", "legs", 2, 8),
      exercise("Side plank", "core", 2, 30, 0, true),
    ],
    activity: null,
    hevyWorkoutId: null,
  },
  {
    id: 12,
    on: "2026-12-03",
    description: "Lift A",
    minutes: 20,
    groups: ["legs", "upper"],
    heavyLegs: true,
    state: "planned",
    profile: "home",
    markedAt: null,
    markedMin: null,
    exercises: [
      exercise("Goblet squat", "legs", 3, 10, 50),
      exercise("Romanian deadlift", "legs", 3, 8, 40),
      exercise("Push-up", "upper", 2, 12),
    ],
    activity: null,
    hevyWorkoutId: null,
  },
];

const EVENT: GoalEvent = {
  name: "Spring Half",
  distanceM: 21_097.5,
  runOn: "2027-03-20",
  goalS: 5940,
};

/** The design's 16-week half marathon plan, from Mon Nov 30, the day after `NOW`. */
const PLAN: Plan = {
  id: 3,
  kind: "event",
  state: "pending",
  event: { ...EVENT, tuneUps: [] },
  weeklyTargetM: null,
  startsOn: "2026-11-30",
  baselineWeeklyM: 24 * METERS_PER_MILE,
  weeks: VOLUMES_MI.map((miles, index) => ({
    number: index + 1,
    startsOn: isoDate(new Date(2026, 10, 30 + 7 * index)),
    phase:
      index < 5 ? "base" : index < 11 ? "build" : index < 13 ? "peak" : "taper",
    volumeM: miles * METERS_PER_MILE,
    longRunM: (LONG_RUNS_MI[index] ?? 0) * METERS_PER_MILE,
    liftSets: index === 0 ? 12 : 0,
  })),
  sessions: [
    run("2026-12-01", "easy", 5, "easy"),
    run("2026-12-02", "threshold", 6, "threshold", "2 x 2 mi"),
    run("2026-12-05", "long", 8, "easy"),
    run("2026-12-09", "interval", 6, "interval", "6 x 800 m"),
    run("2026-12-12", "long", 9, "easy"),
  ],
  lifts: LIFTS,
  createdAt: "2026-11-29T16:00:00",
  approvedAt: null,
  mobility: [],
  detailThrough: 2,
  planType: null,
  planTypeName: null,
};

const NO_PLANS: Plans = { active: null, pending: null };

/** A tune-up race on Saturday of week 12. */
const CITY_10K: TuneUpRace = {
  name: "City 10K",
  distanceM: 10_000,
  runOn: "2027-02-20",
};

/** A tune-up race on Sunday of week 1. */
const PARKRUN: TuneUpRace = {
  name: "Parkrun",
  distanceM: 5000,
  runOn: "2026-12-06",
};

/** The fixed session of a tune-up race. */
function raceOf(race: TuneUpRace): RunSession {
  const session = run(race.runOn, "race", 0, "threshold", race.name);
  return { ...session, distanceM: race.distanceM };
}

/** The active event plan with Parkrun in week 1 and City 10K in week 12. */
const RACE_PLANS: Plans = {
  active: {
    ...PLAN,
    state: "active",
    event: { ...EVENT, tuneUps: [PARKRUN, CITY_10K] },
    sessions: [...PLAN.sessions, raceOf(PARKRUN), raceOf(CITY_10K)],
    approvedAt: "2026-11-29T17:00:00",
  },
  pending: null,
};

const PLAN_PLANS: Plans = {
  active: { ...PLAN, state: "active", approvedAt: "2026-11-29T17:00:00" },
  pending: null,
};

const LIMITS: GuardrailLimits = {
  weeklyIncreaseMax: 0.1,
  longRunShareMax: 1 / 3,
  longRunMaxM: null,
  maxHardDaysInARow: 1,
  tuneUpEasyDays: 1,
  taperWeeks: [
    { maxDistanceM: 10_000, weeks: 2 },
    { maxDistanceM: 21_100, weeks: 3 },
    { maxDistanceM: 42_195, weeks: 4 },
  ],
  taperWeekMax: 0.85,
  reducedRunMaxMin: 30,
  heavyLegSets: 6,
  liftingDropMax: 0.75,
  minutesPerSet: 2.5,
  weeklyTargetMatch: 0.1,
  lightQualityShareMax: 0.2,
  maintenanceLifts: 2,
  startVolumeMin: 0.75,
  sickRampDays: 7,
  sickRampShare: 0.7,
  niggleHardSeverity: 6,
  niggleLongRunMaxMin: 75,
  niggleSevereRunMaxMin: 45,
};

/** 25 miles a week with a long run of 9 miles, and a threshold pace of 7:08 a mile. */
const FITNESS: CurrentFitness = {
  weeklyDistanceM: 25 * METERS_PER_MILE,
  longestRunM: 9 * METERS_PER_MILE,
  thresholdSPerKm: 266,
  source: "runs",
};

/** The predicted range of a half marathon from a 10K in 44:10 and a longest run of 10 km. */
const PREDICTION: Prediction = {
  method: "Daniels VDOT equivalent time",
  distanceM: 21_097.5,
  timeS: 6045,
  fastS: 5924,
  slowS: 6166,
  goalS: 5940,
  result: ZONES_10K.result,
  longestRunM: 10_000,
};

function predictionsWith(prediction: Prediction | null): PredictionsClient {
  return { get: () => Promise.resolve(prediction) };
}

/** The plans with the changes on the lifting session of the id. */
function changeLift(
  plans: Plans,
  liftId: number,
  changes: Partial<LiftingSession>,
): Plans {
  const change = (plan: Plan | null): Plan | null =>
    plan && {
      ...plan,
      lifts: plan.lifts.map((lift) =>
        lift.id === liftId ? { ...lift, ...changes } : lift,
      ),
    };
  return { active: change(plans.active), pending: change(plans.pending) };
}

/** The plans with the changes on the mobility session of the id. */
function changeMobility(
  plans: Plans,
  sessionId: number,
  changes: Partial<Plan["mobility"][number]>,
): Plans {
  const change = (plan: Plan | null): Plan | null =>
    plan && {
      ...plan,
      mobility: plan.mobility.map((m) =>
        m.id === sessionId ? { ...m, ...changes } : m,
      ),
    };
  return { active: change(plans.active), pending: change(plans.pending) };
}

/** The plans with the changes on the run sessions of each ISO date. */
function changeRuns(
  plans: Plans,
  changes: Record<string, Partial<RunSession>>,
): Plans {
  const change = (plan: Plan | null): Plan | null =>
    plan && {
      ...plan,
      sessions: plan.sessions.map((s) => ({ ...s, ...changes[s.on] })),
    };
  return { active: change(plans.active), pending: change(plans.pending) };
}

/** A run linked to a session: its miles and seconds. */
function linkedRun(miles: number, durationS = 3600): SessionActivity {
  const distanceM = miles * METERS_PER_MILE;
  return { garminId: 31, name: "Run", distanceM, durationS };
}

/**
 * Plans kept in memory: approve makes the pending plan active, reject drops it. A switch of the
 * profile keeps the exercises; a hand mark completes the lifting session and undo plans it again.
 * A move by hand puts the session of the active plan on its new day.
 */
function plansWith(
  plans: Plans,
  overrides: Partial<PlansClient> = {},
): PlansClient {
  let current = plans;
  return {
    get: () => Promise.resolve(current),
    approve: () => {
      const { pending } = current;
      current = {
        active: pending && { ...pending, state: "active", approvedAt: "x" },
        pending: null,
      };
      return Promise.resolve(current);
    },
    reject: () => {
      current = { ...current, pending: null };
      return Promise.resolve(current);
    },
    guardrails: () => Promise.resolve(LIMITS),
    setProfile: (liftId, profile) => {
      current = changeLift(current, liftId, { profile });
      return Promise.resolve(current);
    },
    mark: (liftId, minutes) => {
      current = changeLift(current, liftId, {
        state: "completed",
        markedAt: "2026-11-29T16:30:00Z",
        markedMin: minutes,
      });
      return Promise.resolve(current);
    },
    unmark: (liftId) => {
      const changes = {
        state: "planned" as const,
        markedAt: null,
        markedMin: null,
      };
      current = changeLift(current, liftId, changes);
      return Promise.resolve(current);
    },
    target: () => Promise.resolve(null),
    changeTarget: (weeklyTargetM) =>
      Promise.resolve({ weeklyTargetM, rebuild: "unchanged", build: null }),
    fitness: () => Promise.resolve(FITNESS),
    eventResult: () => Promise.resolve(null),
    markMobility: (sessionId) => {
      current = changeMobility(current, sessionId, {
        state: "completed",
        markedAt: "2026-12-01T16:30:00Z",
      });
      return Promise.resolve(current);
    },
    unmarkMobility: (sessionId) => {
      const changes = { state: "planned" as const, markedAt: null };
      current = changeMobility(current, sessionId, changes);
      return Promise.resolve(current);
    },
    move: (sessionId, _fromOn, on) => {
      const move = (plan: Plan | null): Plan | null =>
        plan && {
          ...plan,
          sessions: plan.sessions.map((s) =>
            s.id === sessionId ? { ...s, on } : s,
          ),
          lifts: plan.lifts.map((l) => (l.id === sessionId ? { ...l, on } : l)),
        };
      current = { active: move(current.active), pending: current.pending };
      return Promise.resolve(current);
    },
    ...overrides,
  };
}

/** A build of the plan's event, running with no failed try. */
function buildOf(
  event: GoalEvent,
  changes: Partial<PlanBuild> = {},
): PlanBuild {
  return {
    id: 5,
    kind: "event",
    event: { ...event, tuneUps: [] },
    weeklyTargetM: null,
    state: "running",
    tries: [],
    error: null,
    planId: null,
    startedAt: "2026-11-29T16:30:00",
    finishedAt: null,
    reason: "new_event",
    replanFrom: null,
    planType: null,
    ...changes,
  };
}

/** A maintenance build of 20 miles a week, running with no failed try. */
function maintenanceBuild(changes: Partial<PlanBuild> = {}): PlanBuild {
  return buildOf(EVENT, {
    kind: "maintenance",
    event: null,
    weeklyTargetM: 20 * METERS_PER_MILE,
    ...changes,
  });
}

/** Two published half marathon plans; the second needs more weeks than the event gives. */
const PLAN_TYPES: PlanTypes = {
  weeks: 16,
  baselineWeeklyM: 24 * METERS_PER_MILE,
  planTypes: [
    {
      planType: "higdon_half_intermediate_1",
      name: "Hal Higdon Intermediate 1",
      weeks: 12,
      minWeeks: 3,
      longRunMaxM: 12 * METERS_PER_MILE,
      peakLongRuns: 1,
      longRunShareMax: 0.4,
      taperWeeks: 1,
      hardSessions: 2,
      startM: 17 * METERS_PER_MILE,
      peakM: 34 * METERS_PER_MILE,
      source: "https://www.halhigdon.com/",
      reachableLongRunM: 10 * METERS_PER_MILE,
    },
    {
      planType: "hansons_half_beginner",
      name: "Hansons Beginner",
      weeks: 18,
      minWeeks: 20,
      longRunMaxM: 12 * METERS_PER_MILE,
      peakLongRuns: 4,
      longRunShareMax: 0.4,
      taperWeeks: 2,
      hardSessions: 2,
      startM: 10 * METERS_PER_MILE,
      peakM: 47 * METERS_PER_MILE,
      source: "https://hansons-running.com/",
      reachableLongRunM: 12 * METERS_PER_MILE,
    },
  ],
};

/** Builds that start as running, then read as each of `latest` in turn; the last one stays. */
function buildsWith(
  latest: (PlanBuild | null)[],
  started: GoalEvent[] = [],
  targets: number[] = [],
  saved: TuneUpRace[][] = [],
  changed: GoalEvent[] = [],
  removed: number[] = [],
  replans: PlanBuild[] = [],
  planTypes: (string | null)[] = [],
  changes: PlanChange[] = [],
): BuildsClient {
  return {
    start: (event, planType = null) => {
      started.push(event);
      planTypes.push(planType);
      return Promise.resolve(buildOf(event));
    },
    planTypes: () => Promise.resolve(PLAN_TYPES),
    saveTuneUps: (races) => {
      saved.push(races);
      return Promise.resolve(
        buildOf(EVENT, { event: { ...EVENT, tuneUps: races } }),
      );
    },
    startMaintenance: (weeklyTargetM) => {
      targets.push(weeklyTargetM);
      return Promise.resolve(maintenanceBuild({ weeklyTargetM }));
    },
    latest: () =>
      Promise.resolve((latest.length > 1 ? latest.shift() : latest[0]) ?? null),
    changeEvent: (event) => {
      changed.push(event);
      return Promise.resolve(buildOf(event));
    },
    removeEvent: (weeklyTargetM) => {
      removed.push(weeklyTargetM);
      return Promise.resolve(maintenanceBuild({ weeklyTargetM }));
    },
    replan: () => {
      const build = buildOf(EVENT, {
        reason: "template",
        replanFrom: "2026-12-02",
      });
      replans.push(build);
      return Promise.resolve(build);
    },
    changePlan: (change) => {
      changes.push(change);
      return Promise.resolve(
        buildOf(EVENT, { reason: "plan_change", replanFrom: "2026-12-02" }),
      );
    },
  };
}

interface Clients {
  garmin?: GarminClient;
  sync?: SyncClient;
  activities?: ActivitiesClient;
  review?: RunReviewClient;
  lapSteps?: LapStepsClient;
  settings?: SettingsClient;
  paceZones?: PaceZonesClient;
  plans?: PlansClient;
  builds?: BuildsClient;
  predictions?: PredictionsClient;
  claude?: ClaudeClient;
  links?: LinkClient;
  missed?: MissedSessionsClient;
  mapView?: MapViewComponent;
  now?: Date;
  hevy?: HevyClient;
  adjustments?: AdjustmentsClient;
  waiting?: WaitingClient;
  weeklyReview?: WeeklyReviewClient;
  disruptions?: DisruptionsClient;
  healthSignals?: HealthSignalsClient;
  sick?: SickClient;
  niggles?: NigglesClient;
  nextWeek?: NextWeekClient;
  records?: RecordsClient;
}

/** A next week client that shows `nextWeek` and records the decisions. */
function nextWeekWith(nextWeek: NextWeek | null): NextWeekClient & {
  decided: string[];
} {
  const decided: string[] = [];
  const decide = (status: "approved" | "declined") => (id: number) => {
    decided.push(`${status} ${String(id)}`);
    return Promise.resolve(nextWeek && { ...nextWeek, status });
  };
  return {
    get: () => Promise.resolve(nextWeek),
    approve: decide("approved"),
    decline: decide("declined"),
    decided,
  };
}

/** A link client whose calls answer from the given functions, and fail by default. */
function linksWith(calls: Partial<LinkClient> = {}): LinkClient & {
  saves: [number, number | null][];
} {
  const saves: [number, number | null][] = [];
  const fail = () => Promise.reject(new Error("No link."));
  const save = calls.save ?? fail;
  return {
    choices: calls.choices ?? fail,
    preview: calls.preview ?? fail,
    save: (garminId, sessionId) => {
      saves.push([garminId, sessionId]);
      return save(garminId, sessionId);
    },
    saves,
  };
}

const TRIGGER_LIMITS: TriggerLimits = {
  disruptionProposalMinDays: 4,
  disruptionNearbyWeeks: 1,
  suggestionDays: 3,
  suggestionShorterShare: 0.7,
};

function logWith(...adjustments: Adjustment[]): AdjustmentsClient {
  return () =>
    Promise.resolve({
      adjustments,
      calls7Days: 3,
      limits: TRIGGER_LIMITS,
      jobOn: true,
    });
}

const LONG_RUN: ActivitySession = {
  id: 7,
  on: "2026-12-19",
  kind: "run",
  runType: "long",
  description: "",
  distanceM: 16_000,
  state: "planned",
  manualLink: false,
};

/** A partial long run's proposal that waits: Saturday's long run from 9.9 to 8.9 mi. */
const WAITING: Adjustment = {
  id: 6,
  at: "2026-12-03T07:02:00Z",
  kind: "major",
  trigger: "partial",
  triggerOn: "2026-12-02",
  triggerRunType: "long",
  facts: {
    plannedM: 20_000,
    doneM: 15_000,
    pace: null,
    heartRate: null,
    sessions: null,
    completed: null,
  },
  status: "waiting",
  reason: "Shortened Saturday's long run by a tenth to hold the progression.",
  tries: 1,
  sessionsChanged: 1,
  changes: [{ before: LONG_RUN, after: { ...LONG_RUN, distanceM: 14_400 } }],
  failures: [],
  weeks: [
    {
      number: 3,
      volumeBeforeM: 29_000,
      volumeAfterM: 27_400,
      longRunBeforeM: 16_000,
      longRunAfterM: 14_400,
    },
  ],
  rules: ["volume", "long_run"],
  note: null,
  followsId: null,
  rejectNote: null,
  expiresOn: "2026-12-19",
  undoesId: null,
  undoable: false,
  disruption: null,
};

/** A proposal that cuts week 2 of `PLAN` from 28 to 24 mi, and its long run from 9 to 8 mi. */
const WEEK_2: Adjustment = {
  ...WAITING,
  weeks: [
    {
      number: 2,
      volumeBeforeM: 28 * METERS_PER_MILE,
      volumeAfterM: 24 * METERS_PER_MILE,
      longRunBeforeM: 9 * METERS_PER_MILE,
      longRunAfterM: 8 * METERS_PER_MILE,
    },
  ],
};

const WEEK_2_TEXT =
  " Week 2 has a proposal: 28 to 24 miles, long run 9.0 to 8.0.";

const INTERVAL_RUN: ActivitySession = {
  ...LONG_RUN,
  id: 12,
  on: "2026-12-10",
  runType: "interval",
  distanceM: 8_000,
};

/** A suggestion from poor HRV: Thursday's interval run as an easy run. */
const SUGGESTION: Adjustment = {
  ...WAITING,
  id: 21,
  trigger: "health",
  triggerOn: "2026-12-10",
  triggerRunType: "interval",
  facts: null,
  reason:
    "HRV was 40, 39 and 38 ms on Dec 7, Dec 8 and Dec 9, under its normal range of 55 to 58 ms. Suggested: an easy run in place of the interval run.",
  tries: 0,
  changes: [
    { before: INTERVAL_RUN, after: { ...INTERVAL_RUN, runType: "easy" } },
  ],
  weeks: [],
  rules: ["goal"],
  expiresOn: "2026-12-10",
};

/** A waiting client whose list answers each list in turn, then the last again. */
function waitingWith(...lists: Adjustment[][]): WaitingClient & {
  approved: number[];
  rejected: [number, string | null][];
  undone: number[];
  asked: string[];
  cancelled: number[];
} {
  const approved: number[] = [];
  const rejected: [number, string | null][] = [];
  const undone: number[] = [];
  const asked: string[] = [];
  const cancelled: number[] = [];
  return {
    list: () =>
      Promise.resolve((lists.length > 1 ? lists.shift() : lists[0]) ?? []),
    approve: (id) => {
      approved.push(id);
      return Promise.resolve({ ...WAITING, id, status: "approved" });
    },
    reject: (id, note) => {
      rejected.push([id, note]);
      const row: Adjustment = {
        ...WAITING,
        id,
        status: "rejected",
        rejectNote: note,
      };
      // A note starts a new proposal, as on the backend.
      return Promise.resolve({
        rejected: row,
        followUpId: note === null ? null : 9,
      });
    },
    undo: (id) => {
      undone.push(id);
      // The undo row, on top of the log, puts back the adjustment `id`.
      return Promise.resolve({
        ...WAITING,
        id: 10,
        status: "applied",
        undoesId: id,
      });
    },
    status: () => Promise.resolve("running"),
    // A request runs until a test answers `get` otherwise.
    ask: (text) => {
      asked.push(text);
      return Promise.resolve(12);
    },
    get: (id) => Promise.resolve({ ...WAITING, id, status: "running" }),
    cancel: (id) => {
      cancelled.push(id);
      return Promise.resolve({ ...WAITING, id, status: "cancelled" });
    },
    approved,
    rejected,
    undone,
    asked,
    cancelled,
  };
}

const DISRUPTION_LIMITS: DisruptionLimits = {
  maxDays: 28,
  maxAheadDays: 365,
  reasonMax: 60,
  reducedRunMaxMin: 30,
  proposalMinDays: 4,
  nearbyWeeks: 1,
  carryDays: 3,
};

/** Travel, reduced, from Mon Dec 14 to Fri Dec 18, with nothing changed yet. */
const TRAVEL: Disruption = {
  id: 7,
  startsOn: "2026-12-14",
  endsOn: "2026-12-18",
  mode: "reduced",
  reason: "Travel",
  revision: 1,
  days: 5,
  state: "upcoming",
  shortened: 0,
  skipped: 0,
  proposal: null,
  lost: [],
  canCarry: false,
  carried: null,
};

/** A disruptions client that saves every draft. Tests replace the calls they check. */
function disruptionsWith(
  disruptions: Disruption[] = [],
  calls: Partial<DisruptionsClient> = {},
): DisruptionsClient {
  const saved = { id: 7, revision: 1, ruleRowId: 30, proposalId: null };
  return {
    list: () => Promise.resolve({ disruptions, limits: DISRUPTION_LIMITS }),
    preview: () =>
      Promise.resolve({ changes: [], kept: [], proposes: false, empty: true }),
    add: () => Promise.resolve(saved),
    edit: () => Promise.resolve(saved),
    remove: () => Promise.resolve({ restored: 0, kept: 0 }),
    carryOptions: () => Promise.resolve({ runs: [], reason: null }),
    previewCarry: () => Promise.reject(new DisruptionError("No preview.")),
    carry: () => Promise.resolve(),
    ...calls,
  };
}

const SICK_LIMITS: SickLimits = {
  backdateDays: 7,
  rampDays: 7,
  rampShare: 0.7,
};

/** Sick since Fri Nov 27: NOW is Sun Nov 29, its day 3. */
const SICK: SickEntry = {
  id: 9,
  startsOn: "2026-11-27",
  endsOn: null,
  days: 3,
  eased: [],
};

/** A sick client with no open entry by default. `start` opens one, `well` ends it. */
function sickWith(
  open: SickEntry | null = null,
  calls: Partial<SickClient> = {},
): SickClient & { entry: { open: SickEntry | null } } {
  const entry = { open };
  return {
    entry,
    current: () =>
      Promise.resolve({ open: entry.open, last: null, limits: SICK_LIMITS }),
    preview: () => Promise.resolve([]),
    start: (startsOn) => {
      entry.open = { id: 9, startsOn, endsOn: null, days: 1, eased: [] };
      return Promise.resolve(entry.open);
    },
    ramp: () =>
      Promise.resolve({ levelM: 0, rampM: 0, changes: [], refused: null }),
    well: () => {
      const sick = { ...(entry.open ?? SICK), endsOn: isoDate(NOW) };
      entry.open = null;
      return Promise.resolve({ sick, changed: 0, refused: null });
    },
    ...calls,
  };
}

const NIGGLE_LIMITS: NiggleLimits = {
  severityMax: 10,
  hardSeverity: 6,
  longRunMaxMin: 75,
  severeRunMaxMin: 45,
  backdateDays: 28,
};

/** A niggles client with the given niggles, and a preview that lists the limits only. */
function nigglesWith(
  niggles: Niggle[] = [],
  calls: Partial<NigglesClient> = {},
): NigglesClient {
  return {
    list: () => Promise.resolve({ niggles, limits: NIGGLE_LIMITS }),
    preview: () =>
      Promise.resolve({ limits: [], changes: [], kept: [], empty: true }),
    add: () => Promise.reject(new Error("Not in this test.")),
    update: () => Promise.reject(new Error("Not in this test.")),
    resolve: () => Promise.reject(new Error("Not in this test.")),
    ...calls,
  };
}

function renderAt(
  path: string,
  {
    garmin = garminWith(connectedFor(309)),
    sync = syncWith(NEVER_SYNCED),
    activities = () => Promise.resolve([]),
    review = () => Promise.reject(new Error("No such activity.")),
    lapSteps = {
      save: () => new Promise<RunReview>(() => undefined),
      reset: () => new Promise<RunReview>(() => undefined),
    },
    settings = settingsWith(),
    paceZones = paceZonesWith(null),
    plans = plansWith(NO_PLANS),
    builds = buildsWith([null]),
    predictions = predictionsWith(null),
    claude = claudeWith(LOGGED_IN),
    links = linksWith(),
    missed = () => Promise.resolve([]),
    mapView = FakeMapView,
    now = NOW,
    hevy = hevyWith(HEVY_NOT_CONNECTED),
    adjustments = logWith(),
    waiting = waitingWith([]),
    // By default the weekly review never answers, so the Adjustments page shows no time.
    weeklyReview = () => new Promise<WeeklyReview>(() => undefined),
    disruptions = disruptionsWith(),
    healthSignals = () => new Promise<HealthSignals>(() => undefined),
    sick = sickWith(),
    niggles = nigglesWith(),
    nextWeek = nextWeekWith(null),
    records = {
      ...recordsWith(),
      get: () => new Promise<Records>(() => undefined),
    },
  }: Clients = {},
): void {
  render(
    <MemoryRouter initialEntries={[path]}>
      <App
        garmin={garmin}
        sync={sync}
        activities={activities}
        review={review}
        lapSteps={lapSteps}
        settings={settings}
        paceZones={paceZones}
        plans={plans}
        builds={builds}
        predictions={predictions}
        claude={claude}
        links={links}
        missed={missed}
        mapView={mapView}
        clock={() => now}
        hevy={hevy}
        adjustments={adjustments}
        waiting={waiting}
        weeklyReview={weeklyReview}
        disruptions={disruptions}
        healthSignals={healthSignals}
        sick={sick}
        niggles={niggles}
        nextWeek={nextWeek}
        records={records}
      />
    </MemoryRouter>,
  );
}

const PAGES = [
  ["/", "Today"],
  ["/activities", "Activities"],
  ["/plan", "Plan"],
  ["/health", "Health"],
  ["/disruptions", "Disruptions"],
  ["/adjustments", "Adjustments"],
  ["/records", "Records"],
  ["/settings", "Settings"],
] as const;

function nav(name: string): HTMLElement {
  return screen.getByRole("navigation", { name });
}

describe("App", () => {
  it.each(PAGES)("shows the page of %s", async (path, title) => {
    renderAt(path);

    expect(
      await screen.findByRole("heading", { level: 1, name: title }),
    ).toBeInTheDocument();
  });

  it("shows the not-found page for an unknown route", () => {
    renderAt("/no/such/page");

    expect(
      screen.getByRole("heading", { level: 1, name: "Page not found" }),
    ).toBeInTheDocument();
  });

  it("has eight entries in the side navigation and four tabs", () => {
    renderAt("/");

    expect(within(nav("Main")).getAllByRole("link")).toHaveLength(8);
    expect(
      within(nav("Tabs"))
        .getAllByRole("link")
        .map((link) => link.textContent),
    ).toEqual(["Today", "Activities", "Plan", "Health"]);
    expect(within(nav("Main")).getByText("HOMESTRETCH")).toBeInTheDocument();
    expect(document.title).toBe("Today · Homestretch");
  });

  it("marks the current page in the navigation", () => {
    renderAt("/plan");

    for (const name of ["Main", "Tabs"]) {
      const links = within(nav(name));
      const today = name === "Main" ? "Overview" : "Today";
      expect(links.getByRole("link", { name: "Plan" })).toHaveAttribute(
        "aria-current",
        "page",
      );
      expect(links.getByRole("link", { name: today })).not.toHaveAttribute(
        "aria-current",
      );
    }
    expect(document.title).toBe("Plan · Homestretch");
  });

  it("opens the menu and closes it when an entry opens its page", () => {
    renderAt("/");
    const open = screen.getByRole("button", { name: "Open menu" });
    expect(open).toHaveAttribute("aria-expanded", "false");
    expect(
      screen.queryByRole("navigation", { name: "Menu" }),
    ).not.toBeInTheDocument();

    fireEvent.click(open);

    expect(open).toHaveAttribute("aria-expanded", "true");
    fireEvent.click(
      within(nav("Menu")).getByRole("link", { name: "Settings" }),
    );

    expect(
      screen.getByRole("heading", { level: 1, name: "Settings" }),
    ).toBeInTheDocument();
    expect(
      screen.queryByRole("navigation", { name: "Menu" }),
    ).not.toBeInTheDocument();
  });

  it("shows the number of waiting proposals on the Adjustments entry", async () => {
    renderAt("/", { waiting: waitingWith([WAITING, { ...WAITING, id: 8 }]) });

    const desk = await within(nav("Main")).findByRole("link", {
      name: "Adjustments, 2 waiting for approval",
    });
    expect(await within(desk).findByText("2")).toBeInTheDocument();
    const open = screen.getByRole("button", {
      name: "Open menu, 2 waiting for approval",
    });
    fireEvent.click(open);
    expect(
      within(nav("Menu")).getByRole("link", {
        name: "Adjustments, 2 waiting for approval",
      }),
    ).toBeInTheDocument();
  });

  it("shows no badge with nothing waiting, or when the proposals fail to load", async () => {
    const list = vi.fn(() => Promise.resolve<Adjustment[]>([]));
    renderAt("/", { waiting: { ...waitingWith([]), list } });
    await waitFor(() => {
      expect(list).toHaveBeenCalledTimes(1);
    });
    expect(document.querySelector(".nav-badge, .menu-dot")).toBeNull();
    expect(screen.getByRole("button", { name: "Open menu" })).toBeVisible();
    cleanup();

    const failing = vi.fn(() => Promise.reject(new AdjustmentsError("Down.")));
    renderAt("/adjustments", {
      waiting: { ...waitingWith([]), list: failing },
    });

    expect(
      await screen.findByRole("heading", { level: 1, name: "Adjustments" }),
    ).toBeInTheDocument();
    await waitFor(() => {
      expect(failing).toHaveBeenCalledTimes(1);
    });
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
    expect(document.querySelector(".nav-badge, .menu-dot")).toBeNull();
  });

  it("drops the badge when no proposal waits any more, each minute", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    renderAt("/", { waiting: waitingWith([WAITING], []) });
    const link = within(nav("Main")).getByRole("link", {
      name: /^Adjustments/,
    });
    expect(await within(link).findByText("1")).toBeInTheDocument();

    await act(() => vi.advanceTimersByTimeAsync(60_000));

    expect(link).toHaveAccessibleName("Adjustments");
    expect(document.querySelector(".nav-badge, .menu-dot")).toBeNull();
    vi.useRealTimers();
  });

  it("stops reading the proposals each minute once the app unmounts", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    const list = vi.fn(() => Promise.resolve<Adjustment[]>([]));
    renderAt("/", { waiting: { ...waitingWith([]), list } });
    await waitFor(() => {
      expect(list).toHaveBeenCalledTimes(1);
    });

    cleanup();
    await act(() => vi.advanceTimersByTimeAsync(3 * 60_000));

    expect(list).toHaveBeenCalledTimes(1);
    vi.useRealTimers();
  });

  it("reads the proposals again after a decision, an undo and a sync", async () => {
    function Probe(): ReactElement {
      const { waiting, revision, approve, undo, ask, cancel, refresh } =
        useWaiting();
      const { syncNow } = useSync();
      const [error, setError] = useState("");
      return (
        <>
          <p>
            {waiting.length} waiting · {revision} decisions · {error}
          </p>
          <button
            type="button"
            onClick={() => {
              approve(6).catch((refused: unknown) => {
                setError(refused instanceof Error ? refused.message : "");
              });
            }}
          >
            Approve
          </button>
          <button type="button" onClick={() => void undo(6)}>
            Undo
          </button>
          <button type="button" onClick={() => void syncNow()}>
            Sync
          </button>
          <button type="button" onClick={() => void ask("Less load")}>
            Ask
          </button>
          <button type="button" onClick={() => void cancel(12)}>
            Cancel
          </button>
          <button type="button" onClick={refresh}>
            Refresh
          </button>
        </>
      );
    }
    const sentence = "The plan changed since the proposal. Nothing changed.";
    const client = waitingWith([WAITING, { ...WAITING, id: 8 }], [WAITING], []);
    const approve = vi
      .fn(client.approve)
      .mockRejectedValueOnce(new DecisionError(sentence));
    const synced = { ...NEVER_SYNCED, lastSyncedAt: "2026-11-29T16:00:00Z" };
    render(
      <SyncProvider
        client={{
          ...syncWith(NEVER_SYNCED),
          syncNow: () => Promise.resolve(synced),
        }}
        clock={() => NOW}
      >
        <WaitingProvider client={{ ...client, approve }}>
          <Probe />
        </WaitingProvider>
      </SyncProvider>,
    );
    expect(
      await screen.findByText(/^2 waiting · 0 decisions/),
    ).toBeInTheDocument();

    // A refused approval still reads the proposals again, and passes the sentence on.
    fireEvent.click(screen.getByRole("button", { name: "Approve" }));
    expect(
      await screen.findByText(`1 waiting · 1 decisions · ${sentence}`),
    ).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: "Sync" }));
    expect(
      await screen.findByText(/^0 waiting · 1 decisions/),
    ).toBeInTheDocument();
    expect(approve).toHaveBeenCalledTimes(1);

    // An undo is a decision too: it counts, so that the pages read their data again.
    fireEvent.click(screen.getByRole("button", { name: "Undo" }));
    expect(
      await screen.findByText(/^0 waiting · 2 decisions/),
    ).toBeInTheDocument();
    expect(client.undone).toEqual([6]);

    // A request, its cancel and the end of a request read the pages again too.
    for (const [name, count] of [
      ["Ask", 3],
      ["Cancel", 4],
      ["Refresh", 5],
    ] as const) {
      fireEvent.click(screen.getByRole("button", { name }));
      expect(
        await screen.findByText(new RegExp(`^0 waiting · ${String(count)} `)),
      ).toBeInTheDocument();
    }
    expect([client.asked, client.cancelled]).toEqual([["Less load"], [12]]);
  });

  it("closes the menu with its close button and with Escape", () => {
    renderAt("/");

    fireEvent.click(screen.getByRole("button", { name: "Open menu" }));
    fireEvent.click(screen.getByRole("button", { name: "Close menu" }));
    expect(
      screen.queryByRole("navigation", { name: "Menu" }),
    ).not.toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: "Open menu" }));
    fireEvent.keyDown(document, { key: "Escape" });
    expect(
      screen.queryByRole("navigation", { name: "Menu" }),
    ).not.toBeInTheDocument();
  });
});

describe("Today", () => {
  it("shows the active plan's event, the day and the phase and week, as the Plan page counts them", async () => {
    renderAt("/", { plans: plansWith(PLAN_PLANS) });

    expect(
      await screen.findByRole("heading", { level: 1, name: "Spring Half" }),
    ).toBeInTheDocument();
    expect(
      screen.getByText("Sunday, Nov 29 · Event plan · starts Mon, Nov 30"),
    ).toBeInTheDocument();
    expect(screen.getByText("To go").parentElement).toHaveTextContent(
      "To go16 weeks",
    );
    cleanup();

    renderAt("/", {
      plans: plansWith(PLAN_PLANS),
      now: new Date(2026, 11, 4, 7),
    });
    expect(
      await screen.findByText(
        "Friday, Dec 4 · Event plan · Base · week 1 of 16",
      ),
    ).toBeInTheDocument();
  });

  /** Today's session on a local day of December 2026. */
  async function sessionOn(date: number, clients: Clients = {}) {
    renderAt("/", {
      plans: plansWith(PLAN_PLANS),
      now: new Date(2026, 11, date, 7),
      ...clients,
    });
    return screen.findByRole("region", { name: "Today's session" });
  }

  it("shows the proposal that expires first before today's session, and an approval reads the plan again", async () => {
    const get = vi.fn(() => Promise.resolve(PLAN_PLANS));
    const second: Adjustment = {
      ...WAITING,
      id: 8,
      reason: "Second.",
      expiresOn: "2026-12-17",
    };
    const waiting = waitingWith([WAITING, second], [WAITING]);
    await sessionOn(5, { plans: { ...plansWith(PLAN_PLANS), get }, waiting });

    const card = await screen.findByRole("region", {
      name: "Adjustment waiting for approval",
    });
    expect(card).toHaveTextContent("Second.");
    expect(
      within(card)
        .getAllByRole("button")
        .map((button) => button.textContent),
    ).toEqual(["Approve", "Reject"]);
    expect(
      card.compareDocumentPosition(
        screen.getByRole("region", { name: "Today's session" }),
      ),
    ).toBe(Node.DOCUMENT_POSITION_FOLLOWING);
    expect(
      screen.getByRole("link", { name: "1 more proposal waits for approval" }),
    ).toHaveAttribute("href", "/adjustments");
    expect(get).toHaveBeenCalledTimes(1);

    fireEvent.click(within(card).getByRole("button", { name: "Approve" }));
    fireEvent.click(
      within(screen.getByRole("dialog")).getByRole("button", {
        name: "Approve and apply",
      }),
    );

    expect(
      await screen.findByText("Approved: the plan has the changes."),
    ).toBeInTheDocument();
    expect(waiting.approved).toEqual([8]);
    await waitFor(() => {
      expect(get).toHaveBeenCalledTimes(2);
    });
    expect(
      await screen.findByRole("region", {
        name: "Adjustment waiting for approval",
      }),
    ).toHaveTextContent(WAITING.reason);
    expect(screen.queryByRole("link", { name: /more proposal/ })).toBeNull();
  });

  it("points to the new proposal of a note when another one shows on Today", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    const answer: Adjustment = {
      ...WAITING,
      id: 9,
      followsId: 6,
      expiresOn: "2026-12-26",
    };
    const sooner: Adjustment = {
      ...WAITING,
      id: 8,
      reason: "Sooner.",
      expiresOn: "2026-12-18",
    };
    const lists = [[WAITING], [], [answer, sooner]];
    const waiting = {
      ...waitingWith(),
      list: () => Promise.resolve([...(lists.shift() ?? [answer, sooner])]),
    };
    await sessionOn(5, { waiting });

    fireEvent.click(
      within(
        await screen.findByRole("region", {
          name: "Adjustment waiting for approval",
        }),
      ).getByRole("button", { name: "Reject" }),
    );
    const dialog = screen.getByRole("dialog");
    fireEvent.change(within(dialog).getByRole("textbox", { name: /Why\?/ }), {
      target: { value: "Less" },
    });
    fireEvent.click(within(dialog).getByRole("button", { name: "Reject" }));
    await act(() => vi.advanceTimersByTimeAsync(60_000));

    await waitFor(() => {
      expect(screen.getByRole("status")).toHaveTextContent(
        "The new proposal waits for you on the Adjustments page.",
      );
    });
    expect(
      screen.getByRole("region", { name: "Adjustment waiting for approval" }),
    ).toHaveTextContent("Sooner.");
    expect(
      within(screen.getByRole("status")).getByRole("link", {
        name: "Adjustments",
      }),
    ).toHaveAttribute("href", "/adjustments");
    vi.useRealTimers();
  });

  it("shows a suggestion on Today apart from the proposals, and the badge counts none", async () => {
    await sessionOn(5, { waiting: waitingWith([SUGGESTION]) });

    const card = await screen.findByRole("region", { name: "Suggestion" });
    expect(card).toHaveTextContent(SUGGESTION.reason);
    expect(
      screen.queryByRole("region", { name: "Adjustment waiting for approval" }),
    ).toBeNull();
    expect(document.querySelector(".nav-badge, .menu-dot")).toBeNull();
    cleanup();

    // Beside a waiting proposal: both show, and the badge counts the proposal only.
    let accepted = (): void => undefined;
    const both = {
      ...waitingWith([SUGGESTION, WAITING]),
      approve: (id: number) =>
        new Promise<Adjustment>((resolve) => {
          accepted = () => {
            resolve({ ...SUGGESTION, id, status: "approved" });
          };
        }),
    };
    await sessionOn(5, { waiting: both });
    const beside = await screen.findByRole("region", { name: "Suggestion" });
    expect(
      screen.getByRole("region", { name: "Adjustment waiting for approval" }),
    ).toBeInTheDocument();
    expect(
      await within(nav("Main")).findByRole("link", {
        name: "Adjustments, 1 waiting for approval",
      }),
    ).toBeInTheDocument();
    fireEvent.click(within(beside).getByRole("button", { name: "Accept" }));
    for (const name of ["Accept", "Dismiss"]) {
      expect(within(beside).getByRole("button", { name })).toBeDisabled();
    }
    accepted();
    expect(
      await screen.findByText("Accepted: the session is easier."),
    ).toBeInTheDocument();
    cleanup();

    await sessionOn(5);
    expect(screen.queryByRole("region", { name: "Suggestion" })).toBeNull();
  });

  it("shows no waiting card when nothing waits, and a waiting one on a maintenance plan", async () => {
    await sessionOn(5);
    expect(
      screen.queryByRole("region", { name: "Adjustment waiting for approval" }),
    ).not.toBeInTheDocument();
    cleanup();

    const active = PLAN_PLANS.active ?? PLAN;
    renderAt("/", {
      plans: plansWith({
        active: { ...active, kind: "maintenance", event: null },
        pending: null,
      }),
      now: new Date(2026, 11, 5, 7),
      waiting: waitingWith([WAITING]),
    });
    expect(
      await screen.findByRole("region", {
        name: "Adjustment waiting for approval",
      }),
    ).toBeInTheDocument();
    expect(
      screen.getByRole("region", { name: "Today's session" }),
    ).toBeInTheDocument();
  });

  it("shows today's run with the pace range of its zone now, as the Plan page shows it", async () => {
    let card = await sessionOn(5, { paceZones: paceZonesWith(ZONES_10K) });

    expect(await within(card).findByText("8:23–10:02 /mi")).toBeInTheDocument();
    expect(card).toHaveTextContent("Today · Long run8.0 miPace zone · Easy");
    expect(
      await openSession("Today: Long run 8.0 mi. Open details"),
    ).toHaveTextContent("Distance8.0 miPace zoneE 8:23–10:02 /mi");
    fireEvent.keyDown(document, { key: "Escape" });
    fireEvent.click(within(nav("Main")).getByRole("link", { name: "Plan" }));
    expect(await openSession("Long run Sat 12/5")).toHaveTextContent(
      "Distance8.0 miPace zoneE 8:23–10:02 /mi",
    );
    cleanup();

    card = await sessionOn(5, {
      paceZones: paceZonesWith(ZONES_10K),
      settings: settingsWith({ distance: "km", weight: "kg" }),
    });
    expect(await within(card).findByText("5:12–6:14 /km")).toBeInTheDocument();
    expect(card).toHaveTextContent("12.9 km");
  });

  it("says what a run was before a disruption, on Today, once done, and with its steps in the dialog", async () => {
    const mile = METERS_PER_MILE;
    const original: RunSession["original"] = {
      runType: "threshold",
      distanceM: 6 * mile,
      paceZone: "threshold",
      description: "2 x 2 mi",
      steps: [
        {
          kind: "work",
          distanceM: 2 * mile,
          reps: 2,
          recoveryM: 0.25 * mile,
          paceZone: "threshold",
        },
      ],
    };
    const active = PLAN_PLANS.active ?? PLAN;
    const plansOf = (state: RunSession["state"]): Plans => ({
      active: {
        ...active,
        sessions: active.sessions.map((session) =>
          session.description === "2 x 2 mi"
            ? {
                ...session,
                runType: "easy",
                paceZone: "easy",
                distanceM: 2.7 * mile,
                description: "",
                state,
                original,
              }
            : session,
        ),
      },
      pending: null,
    });
    const options = {
      paceZones: paceZonesWith(ZONES_10K),
      now: new Date(2026, 11, 2, 7),
    };
    renderAt("/", { plans: plansWith(plansOf("planned")), ...options });
    const card = await screen.findByRole("region", { name: "Today's session" });
    expect(await within(card).findByText("2.7 mi")).toBeInTheDocument();
    expect(card).toHaveTextContent("Was: Threshold run 6.0 mi");

    const dialog = await openSession("Today: Easy run 2.7 mi. Open details");
    const was = within(dialog).getByRole("region", {
      name: "Was: Threshold run 6.0 mi",
    });
    expect(was).toHaveTextContent("2 x 2 miT 7:17–7:38 /mi");
    expect(within(was).getByRole("listitem")).toHaveTextContent(
      "2 × 2.0 miThresholdT 7:17–7:38 /mi0.25 mi easy between",
    );
    cleanup();

    renderAt("/", { plans: plansWith(plansOf("completed")), ...options });
    expect(await screen.findByText("Was: Threshold run 6.0 mi")).toBeVisible();
  });

  it("says which day a carried run comes from, on Today, once done, in the dialog and on the Plan page", async () => {
    const active = PLAN_PLANS.active ?? PLAN;
    const plansOf = (state: RunSession["state"]): Plans => ({
      active: {
        ...active,
        sessions: active.sessions.map((session) =>
          session.description === "2 x 2 mi"
            ? { ...session, state, carriedFrom: "2026-11-29" }
            : session,
        ),
      },
      pending: null,
    });
    const options = {
      paceZones: paceZonesWith(ZONES_10K),
      now: new Date(2026, 11, 2, 7),
    };
    const plans = plansWith(plansOf("planned"));
    renderAt("/", { plans, ...options });
    const card = await screen.findByRole("region", { name: "Today's session" });
    expect(
      await within(card).findByText("Carried from Sun Nov 29"),
    ).toBeVisible();
    fireEvent.click(within(card).getByRole("button", { name: /2 x 2 mi/ }));
    expect(await screen.findByRole("dialog")).toHaveTextContent(
      "Carried from Sun Nov 29",
    );
    cleanup();

    renderAt("/plan", { plans, ...options });
    expect(
      await screen.findByRole("button", { name: /^2 x 2 mi Wed/ }),
    ).toHaveTextContent("carried from Sun 11/29");
    cleanup();

    renderAt("/", { plans: plansWith(plansOf("completed")), ...options });
    expect(await screen.findByText("Carried from Sun Nov 29")).toBeVisible();
  });

  it("lists the steps of today's hard session with the pace of each, and so does its dialog", async () => {
    const mile = METERS_PER_MILE;
    const steps: RunSession["steps"] = [
      {
        kind: "warmup",
        distanceM: mile,
        reps: 1,
        recoveryM: 0,
        paceZone: "easy",
      },
      {
        kind: "work",
        distanceM: 2 * mile,
        reps: 2,
        recoveryM: 0.25 * mile,
        paceZone: "threshold",
      },
      {
        kind: "cooldown",
        distanceM: 0.75 * mile,
        reps: 1,
        recoveryM: 0,
        paceZone: "easy",
      },
    ];
    const active = PLAN_PLANS.active ?? PLAN;
    const plans: Plans = {
      active: {
        ...active,
        sessions: active.sessions.map((session) =>
          session.description === "2 x 2 mi" ? { ...session, steps } : session,
        ),
      },
      pending: null,
    };
    const hr = [
      { lowZone: 1, highZone: 3, lowBpm: null, highBpm: 155 },
      { lowZone: 4, highZone: 4, lowBpm: 156, highBpm: 169 },
      { lowZone: 5, highZone: 5, lowBpm: 170, highBpm: null },
      null,
    ];
    renderAt("/", {
      plans: plansWith(plans),
      paceZones: paceZonesWith({
        ...ZONES_10K,
        zones: ZONES_10K.zones.map((zone, i) => ({
          ...zone,
          heartRate: hr[i] ?? null,
        })),
      }),
      now: new Date(2026, 11, 2, 7),
    });
    const card = await screen.findByRole("region", { name: "Today's session" });

    expect(await within(card).findByText("2 × 2.0 mi")).toBeInTheDocument();
    expect(card).toHaveTextContent(
      "1.0 miWarm-upE 8:23–10:02 /mi2 × 2.0 miThresholdT 7:17–7:38 /mi0.25 mi easy between0.75 miCool-downE 8:23–10:02 /mi",
    );

    const dialog = await openSession(
      "Today: 2 x 2 mi 6.0 mi: 1.0 mi warm-up E, 2 × 2.0 mi threshold T, 0.75 mi cool-down E. Open details",
    );
    expect(dialog).toHaveTextContent(
      "Distance6.0 miPace zoneT 7:17–7:38 /miZ4Heart rate zone 4 · 156–169 bpmAbout48 min",
    );
    const list = within(dialog).getByRole("region", { name: "Steps" });
    const easy = "Z1–3Heart rate zones 1–3 · under 156 bpm";
    expect(
      within(list)
        .getAllByRole("listitem")
        .map((item) => item.textContent),
    ).toEqual([
      `1.0 miWarm-upE 8:23–10:02 /mi${easy}`,
      "2 × 2.0 miThresholdT 7:17–7:38 /miZ4Heart rate zone 4 · 156–169 bpm0.25 mi easy between",
      `0.75 miCool-downE 8:23–10:02 /mi${easy}`,
    ]);

    // A tap on a heart rate zone shows its range in bpm, for a phone with no hover.
    const chip = within(list).getByRole("button", {
      name: "Heart rate zone 4, 156–169 bpm",
    });
    expect(chip).toHaveAttribute("aria-expanded", "false");
    fireEvent.click(chip);
    expect(chip).toHaveAttribute("aria-expanded", "true");
    expect(chip).toHaveAccessibleDescription("Heart rate zone 4 · 156–169 bpm");

    // Escape hides the tooltip first, and the dialog stays open.
    fireEvent.keyDown(chip, { key: "Escape" });
    expect(chip).toHaveAttribute("aria-expanded", "false");
    expect(dialog).toBeInTheDocument();
  });

  it("shows a tune-up race today and this week with no pace, and a week with a race alone as not planned yet", async () => {
    renderAt("/", {
      plans: plansWith(RACE_PLANS),
      paceZones: paceZonesWith(ZONES_10K),
      now: new Date(2026, 11, 6, 7),
    });
    const week = await screen.findByRole("region", { name: "This week" });
    expect(
      await within(week).findByText(/^6\.0 mi · T \d/),
    ).toBeInTheDocument();

    expect(
      screen.getByRole("region", { name: "Today's session" }),
    ).toHaveTextContent(
      /^Today · Tune-up raceParkrun3\.1 miFixed sessionThen Wed · 6 x 800 m 6\.0 mi$/,
    );
    expect(within(week).getAllByRole("listitem")[6]).toHaveTextContent(
      /^Sun6TodayRACE 3\.1Parkrun3\.1 mi · fixed session$/,
    );
    cleanup();

    // Week 12 is past the detail window: its tune-up race is its only session.
    renderAt("/", {
      plans: plansWith(RACE_PLANS),
      now: new Date(2027, 1, 17, 7),
    });
    expect(
      await screen.findByRole("region", { name: "Today's session" }),
    ).toHaveTextContent(/^TodayThis week's sessions are not planned yet\.$/);
    const strip = screen.getByRole("region", { name: "This week" });
    expect(await within(strip).findByText("0.0")).toBeInTheDocument();
    expect(strip).toHaveTextContent("0.0 / 42.0 mi");
    expect(within(strip).queryByText("Rest")).toBeNull();
    expect(within(strip).getAllByRole("listitem")[5]).toHaveTextContent(
      "RACE 6.2City 10K6.2 mi · fixed session",
    );
    cleanup();

    // On its day, the race of a skeleton week is today's session, with no pace.
    renderAt("/", {
      plans: plansWith(RACE_PLANS),
      paceZones: paceZonesWith(ZONES_10K),
      now: new Date(2027, 1, 20, 7),
    });
    expect(
      await screen.findByRole("region", { name: "Today's session" }),
    ).toHaveTextContent(/^Today · Tune-up raceCity 10K6\.2 miFixed session$/);
  });

  it("shows a run and a lifting session on one day, with the zone name alone before the pace zones", async () => {
    const plans = plansWith(changeLift(PLAN_PLANS, 11, { state: "completed" }));
    const card = await sessionOn(1, { plans });

    expect(card).toHaveTextContent(
      "Today · Easy run5.0 miPace zone · EasyThen Wed · 2 x 2 mi 6.0 mi" +
        "Today · Lifting sessionLift Blegs + core · 10 min · light · home gymDone",
    );
  });

  it("leads with today's lifting session and its exercises when it is today's alone", async () => {
    const card = await sessionOn(3);

    expect(card).toHaveTextContent(
      "Today · Lifting sessionLift Alegs + upper · 20 min · heavy legs · home gym" +
        "Goblet squat3 × 1050 lbRomanian deadlift3 × 840 lbPush-up2 × 12body",
    );
    expect(
      await openSession("Today: Lift A. Open details"),
    ).toHaveAccessibleName("Lift A");
  });

  it("says today is done once today's run is, and leads with the next session", async () => {
    const run: SessionActivity = {
      garminId: 4001,
      name: "Long run",
      distanceM: 8.1 * METERS_PER_MILE,
      durationS: 4374,
    };
    const plans = plansWith(
      changeRuns(PLAN_PLANS, {
        "2026-12-05": { state: "completed", activity: run },
      }),
    );
    const card = await sessionOn(5, { plans });

    expect(card).toHaveTextContent(
      "Next up · Wed 12/96.0 miIntervalsPace zone IThen Sat · Long run 9.0 mi" +
        "Today done · Long run · did 8.10 mi · 9:00 /mi DoneReview",
    );
    expect(within(card).getByRole("link", { name: "Review" })).toHaveAttribute(
      "href",
      "/activities/4001",
    );
    expect(await openSession(/^Next up: Wed 12\/9/)).toHaveAccessibleName(
      "6 x 800 m",
    );
  });

  it("shows a rest day in the plan, and when the plan starts before its first week", async () => {
    let card = await sessionOn(4);
    expect(card).toHaveTextContent(/^TodayRest day$/);
    cleanup();

    renderAt("/", { plans: plansWith(PLAN_PLANS) });
    card = await screen.findByRole("region", { name: "Today's session" });
    expect(card).toHaveTextContent("TodayRest dayYour plan starts Mon, Nov 30");
    let week = screen.getByRole("region", { name: "This week" });
    expect(await within(week).findByText("0.0")).toBeInTheDocument();
    expect(week).toHaveTextContent(
      "This week · Nov 23–290.0 / 0.0 miYour plan starts Mon, Nov 30.",
    );
    expect(within(week).getAllByText("Rest")).toHaveLength(7);
    cleanup();

    // Week 3 is past the detail window: its sessions come later, so no day is a rest day.
    card = await sessionOn(16);
    expect(card).toHaveTextContent(
      /^TodayThis week's sessions are not planned yet\.$/,
    );
    week = screen.getByRole("region", { name: "This week" });
    expect(await within(week).findByText("0.0")).toBeInTheDocument();
    expect(week).toHaveTextContent(
      "This week · Dec 14–200.0 / 30.0 miThis week's sessions are not planned yet.",
    );
    expect(within(week).queryByText("Rest")).toBeNull();
    expect(within(week).getAllByRole("listitem")[2]).toHaveTextContent(
      /^Wed16Today$/,
    );
  });

  /** A run of some miles, or a strength activity with no distance, at a local time. */
  function activity(startedAt: string, miles: number | null): ListedActivity {
    return {
      garminId: Date.parse(`${startedAt}Z`),
      type: miles === null ? "strength" : "run",
      name: miles === null ? "Strength" : "Run",
      startedAt,
      durationS: 2400,
      distanceM: miles === null ? null : miles * METERS_PER_MILE,
      averageHr: 140,
      thumbnail: null,
      session: null,
      unplanned: false,
    };
  }

  // Sunday 23:59 counts in the week before and Monday 00:00 in this week. Strength adds no miles.
  const WEEK_ACTIVITIES = [
    activity("2026-11-29T23:59:00", 4),
    activity("2026-11-30T00:00:00", 5),
    activity("2026-12-01T06:30:00", 3.1),
    activity("2026-12-01T18:00:00", null),
  ];

  /** This week at a local day and hour of December 2026. */
  async function weekOn(date: number, hour: number, clients: Clients = {}) {
    renderAt("/", {
      plans: plansWith(PLAN_PLANS),
      activities: () => Promise.resolve(WEEK_ACTIVITIES),
      now: new Date(2026, 11, date, hour),
      ...clients,
    });
    return screen.findByRole("region", { name: "This week" });
  }

  it("shows each day of this week from Monday, with rest days and the miles done against planned", async () => {
    let week = await weekOn(1, 7);

    expect(await within(week).findByText("8.1")).toBeInTheDocument();
    expect(week).toHaveTextContent("This week · Nov 30–Dec 68.1 / 19.0 mi");
    const days = within(week).getAllByRole("listitem");
    expect(days.map((day) => day.textContent)).toEqual([
      "Mon30Rest",
      "Tue1TodayEASY 5.0Easy run5.0 mi · E" +
        "LIFTLift Blegs + core · 10 min · light · home gym",
      "Wed2T 6.02 x 2 mi6.0 mi · T",
      "Thu3LIFTLift Alegs + upper · 20 min · heavy legs · home gym",
      "Fri4Rest",
      "Sat5LONG 8.0Long run8.0 mi · E",
      "Sun6Rest",
    ]);
    expect(days[1]).toHaveAttribute("aria-current", "date");
    expect(days.filter((day) => day.hasAttribute("aria-current"))).toHaveLength(
      1,
    );
    // Log sick sits below the week, and a session of the week opens its details.
    expect(
      week.compareDocumentPosition(
        await screen.findByRole("button", { name: "Log sick" }),
      ),
    ).toBe(Node.DOCUMENT_POSITION_FOLLOWING);
    expect(await openSession("2 x 2 mi Wed 12/2")).toHaveAccessibleName(
      "2 x 2 mi",
    );
    cleanup();

    week = await weekOn(1, 7, {
      settings: settingsWith({ distance: "km", weight: "kg" }),
    });
    expect(await within(week).findByText("13.0")).toBeInTheDocument();
    expect(week).toHaveTextContent("13.0 / 30.6 km");
  });

  it("starts the week on Monday in local time, on a Sunday evening and a Monday morning", async () => {
    let week = await weekOn(6, 21);
    expect(await within(week).findByText("8.1")).toBeInTheDocument();
    expect(within(week).getAllByRole("listitem")[6]).toHaveAttribute(
      "aria-current",
      "date",
    );
    cleanup();

    week = await weekOn(7, 6);
    expect(await within(week).findByText("0.0")).toBeInTheDocument();
    expect(week).toHaveTextContent("This week · Dec 7–130.0 / 15.0 mi");
    expect(within(week).getAllByRole("listitem")[0]).toHaveAttribute(
      "aria-current",
      "date",
    );
  });

  it("shows this week's sessions and the planned miles when the activities cannot load", async () => {
    const week = await weekOn(1, 7, {
      activities: () => Promise.reject(new ActivitiesError("Garmin is down.")),
    });

    expect(await within(week).findByRole("alert")).toHaveTextContent(
      "The activities cannot load. Garmin is down.",
    );
    expect(week).toHaveTextContent("19.0 mi planned");
    expect(within(week).getAllByText("Rest")).toHaveLength(3);
    cleanup();

    // While the activities load, the week shows the planned miles alone, with no alert.
    const loading = await weekOn(1, 7, {
      activities: () => new Promise<ListedActivity[]>(() => undefined),
    });
    expect(loading).toHaveTextContent("19.0 mi planned");
    expect(within(loading).queryByRole("alert")).toBeNull();
    expect(
      screen.getByRole("region", { name: "Today's session" }),
    ).toHaveTextContent("Easy run");
  });

  it("shows today's run when the pace zones cannot load", async () => {
    const get = () => Promise.reject(new PaceZonesError("No database."));
    const card = await sessionOn(5, {
      paceZones: { ...paceZonesWith(null), get },
    });

    expect(await within(card).findByRole("alert")).toHaveTextContent(
      "The pace zones cannot load. No database.",
    );
    expect(card).toHaveTextContent("8.0 miPace zone · Easy");
  });

  it("shows the latest activity with a link to its review, and the newest 6 on the desktop", async () => {
    const latest: ListedActivity = {
      ...activity("2026-12-01T06:30:00", 3.1),
      garminId: 7,
      name: "Easy run",
      durationS: 1860,
      averageHr: 138,
      thumbnail: [
        [40, -74],
        [40.01, -74.01],
      ],
    };
    const older = [1, 2, 3, 4, 5, 6].map((day) =>
      activity(`2026-11-2${String(day)}T06:30:00`, 4),
    );
    renderAt("/", {
      plans: plansWith(PLAN_PLANS),
      activities: () => Promise.resolve([latest, ...older.reverse()]),
      now: new Date(2026, 11, 1, 7),
    });

    const card = await screen.findByRole("region", { name: "Latest activity" });
    expect(card).toHaveTextContent(
      "Latest activityTue Dec 1 · 6:30 AMEasy run" +
        "Dist3.10 miTime31:00Pace10:00 /miAvg HR138Review run",
    );
    expect(card.querySelector(".route-thumbnail polyline")).not.toBeNull();
    expect(
      within(card).getByRole("link", { name: "Review run" }),
    ).toHaveAttribute("href", "/activities/7");
    const recent = screen.getByRole("region", { name: "Recent activities" });
    const rows = within(recent).getAllByRole("listitem");
    expect(rows).toHaveLength(6);
    expect(rows[0]).toHaveTextContent("Tue 12/1Easy run3.10 mi10:00 /mi");
    expect(
      within(recent).getByRole("link", { name: /Easy run/ }),
    ).toHaveAttribute("href", "/activities/7");
    expect(
      within(recent).getByRole("link", { name: "All activities" }),
    ).toHaveAttribute("href", "/activities");
  });

  it("shows a strength activity with no review link, and a short text with no activities", async () => {
    const lift = activity("2026-12-01T18:00:00", null);
    renderAt("/", {
      plans: plansWith(PLAN_PLANS),
      activities: () => Promise.resolve([lift]),
      now: new Date(2026, 11, 1, 20),
    });
    const card = await screen.findByRole("region", { name: "Latest activity" });
    expect(card).toHaveTextContent("StrengthDist—Time40:00Pace—Avg HR140");
    expect(within(card).queryByRole("link")).toBeNull();
    cleanup();

    renderAt("/", { plans: plansWith(PLAN_PLANS) });
    for (const name of ["Latest activity", "Recent activities"]) {
      expect(await screen.findByRole("region", { name })).toHaveTextContent(
        "No activities in the last 12 weeks.",
      );
    }
  });

  it("marks this week in the skeleton chart, and the weeks that a proposal changes", async () => {
    await sessionOn(1);
    expect(
      screen.getByRole("img", { name: /^Weekly miles across 16 weeks/ }),
    ).toHaveAccessibleName(/ Week 1 is this week\.$/);
    expect(document.querySelector(".skeleton__col--proposed")).toBeNull();
    expect(screen.queryByText("Proposal")).toBeNull();
    cleanup();

    await sessionOn(1, { waiting: waitingWith([WEEK_2]) });
    const overlay = await screen.findByRole("img", {
      name: new RegExp(`is this week\\.${WEEK_2_TEXT}$`),
    });
    const proposed = overlay.querySelectorAll(".skeleton__col--proposed");
    expect(proposed).toHaveLength(1);
    expect(proposed[0]).toHaveTextContent(/^28→242$/);
    expect(screen.getByText("Proposal")).toBeInTheDocument();
    cleanup();

    // A cut that reads the same in whole miles shows 1 decimal.
    const [week2] = WEEK_2.weeks;
    if (week2 === undefined) throw new Error("No week.");
    const small = {
      ...WEEK_2,
      weeks: [{ ...week2, volumeAfterM: 27.6 * METERS_PER_MILE }],
    };
    await sessionOn(1, { waiting: waitingWith([small]) });
    expect(
      await screen.findByRole("img", {
        name: /proposal: 28\.0 to 27\.6 miles/,
      }),
    ).toBeInTheDocument();
    expect(
      document.querySelector(".skeleton__col--proposed"),
    ).toHaveTextContent(/^28\.0→27\.6/);
    cleanup();

    renderAt("/", { plans: plansWith(PLAN_PLANS) });
    const chart = await screen.findByRole("img", {
      name: /^Weekly miles across 16 weeks/,
    });
    expect(chart).not.toHaveAccessibleName(/is this week/);
    expect(document.querySelector(".skeleton__col--current")).toBeNull();
  });

  it("adds an event of a plan type with no active plan, then shows the build on the Plan page", async () => {
    const started: GoalEvent[] = [];
    const types: (string | null)[] = [];
    renderAt("/", {
      builds: buildsWith([buildOf(EVENT)], started, [], [], [], [], [], types),
    });
    const card = await screen.findByRole("region", { name: "No active plan" });

    fireEvent.click(within(card).getByRole("button", { name: "Add an event" }));
    const dialog = screen.getByRole("dialog", { name: "Add an event" });
    const field = (label: string) => within(dialog).getByLabelText(label);
    fireEvent.change(field("Name"), { target: { value: "Spring Half" } });
    fireEvent.change(field("Distance"), { target: { value: "Half marathon" } });
    fireEvent.change(field("Date"), { target: { value: "2027-03-20" } });
    fireEvent.change(field("Goal time"), { target: { value: "1:39:00" } });
    const picker = await within(dialog).findByLabelText("Plan type");
    // Hansons needs 20 weeks, and the event is 16 weeks away.
    expect(
      within(picker).getByRole("option", {
        name: "Hansons Beginner (needs 20 weeks)",
      }),
    ).toBeDisabled();
    fireEvent.change(picker, {
      target: { value: "higdon_half_intermediate_1" },
    });
    expect(dialog).toHaveTextContent(
      "12 weeks published. Longest long run 12.0 mi, up to 40% of its week; up to 2 hard sessions a week; 1-week taper; biggest week 34.0 mi.",
    );
    expect(within(dialog).getByRole("alert")).toHaveTextContent(
      "Your weekly template reaches a long run of about 10.0 mi, not 12.0 mi.",
    );
    fireEvent.click(screen.getByRole("button", { name: "Build my plan" }));

    expect(
      await screen.findByRole("heading", { level: 1, name: "Plan" }),
    ).toBeInTheDocument();
    expect(started).toEqual([EVENT]);
    expect(types).toEqual(["higdon_half_intermediate_1"]);
    expect(await screen.findByRole("status")).toHaveTextContent(
      "Building your plan · try 1 of 3",
    );
  });

  it("links to the new plan that waits for approval, with the first day of its replan", async () => {
    const replan = buildOf(EVENT, {
      state: "ready",
      planId: PLAN.id,
      reason: "template",
      replanFrom: "2026-12-02",
    });
    renderAt("/", {
      plans: plansWith({ active: null, pending: PLAN }),
      builds: buildsWith([replan]),
    });

    const card = await screen.findByRole("region", { name: "New plan" });
    expect(card).toHaveTextContent("A new plan waits for your approval");
    expect(
      await within(card).findByText("From Wed, Dec 2"),
    ).toBeInTheDocument();
    expect(
      within(card).getByRole("link", { name: "Review the plan" }),
    ).toHaveAttribute("href", "/plan");
    expect(
      screen.getByRole("heading", { level: 1, name: "Today" }),
    ).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Add an event" })).toBeNull();
  });

  it("shows why the plans cannot load", async () => {
    const get = () => Promise.reject(new PlansError("Database unavailable"));
    renderAt("/", { plans: plansWith(NO_PLANS, { get }) });

    expect(await screen.findByRole("alert")).toHaveTextContent(
      "Database unavailable",
    );
    expect(screen.queryByRole("button", { name: "Add an event" })).toBeNull();
  });

  it("sends the runner to setup when no Garmin key is stored", async () => {
    renderAt("/", { garmin: garminWith(NOT_CONNECTED) });

    expect(
      await screen.findByRole("heading", { level: 1, name: "Connect Garmin" }),
    ).toBeInTheDocument();
  });

  it("shows today's run as done, and counts the miles of the activities alone", async () => {
    const plans = changeRuns(PLAN_PLANS, {
      "2026-12-01": { state: "completed", activity: linkedRun(3.1, 2400) },
    });
    const week = await weekOn(1, 7, { plans: plansWith(plans) });

    // The linked run counts once: 5 + 3.1 miles, not the 5 miles of its session on top.
    expect(await within(week).findByText("8.1")).toBeInTheDocument();
    expect(week).toHaveTextContent("8.1 / 19.0 mi");
    expect(within(week).getAllByRole("listitem")[1]).toHaveTextContent(
      "EASY 5.0Easy rundid 3.10 mi · 12:54 /miDone",
    );
    expect(
      screen.getByRole("region", { name: "Today's session" }),
    ).toHaveTextContent(
      "Today · Easy run5.0 miPace zone · Easydid 3.10 mi · 12:54 /miDone",
    );
  });
});

describe("Garmin sync status", () => {
  const synced: SyncStatus = {
    lastSyncedAt: "2026-11-29T16:12:00Z",
    lastAttemptAt: "2026-11-29T16:12:00Z",
    failed: false,
    error: null,
    nextSyncAt: "2026-11-29T16:42:00Z",
  };

  it("shows the last sync time and the key expiry in the navigation", async () => {
    renderAt("/plan", {
      garmin: garminWith(connectedFor(309)),
      sync: syncWith(synced),
    });

    expect(
      await within(nav("Main")).findByText(/Garmin synced 12 min ago/),
    ).toHaveTextContent("API key valid to Oct 3, 2027");
    expect(screen.getByLabelText("Garmin synced 12 min ago")).toHaveTextContent(
      "12 min",
    );
  });

  it("shows that the last sync failed", async () => {
    renderAt("/plan", {
      sync: syncWith({ ...synced, failed: true, error: "Garmin is down." }),
    });

    expect(
      await within(nav("Main")).findByText(/Garmin sync failed/),
    ).toBeInTheDocument();
    expect(screen.getByLabelText("Garmin sync failed")).toHaveTextContent(
      "failed",
    );
  });

  it("shows that Garmin has not synced yet", async () => {
    renderAt("/plan");

    expect(
      await within(nav("Main")).findByText(/Garmin not synced yet/),
    ).toBeInTheDocument();
  });
});

describe("Garmin key expiry", () => {
  it.each(PAGES)(
    "warns on %s when the key expires in 14 days",
    async (path) => {
      renderAt(path, { garmin: garminWith(connectedFor(14)) });

      const banner = await screen.findByRole("alert");
      expect(banner).toHaveTextContent(
        "Garmin key expires in 14 days · Replace key",
      );
      expect(
        within(banner).getByRole("link", { name: "Replace key" }),
      ).toHaveAttribute("href", "/settings");
    },
  );

  it.each(PAGES)(
    "does not warn on %s when the key expires in 15 days",
    async (path) => {
      const connection = Promise.resolve(connectedFor(15));
      renderAt(path, {
        garmin: { ...garminWith(NOT_CONNECTED), get: () => connection },
      });

      await act(() => connection);

      expect(screen.queryByText(/Garmin key expire/)).not.toBeInTheDocument();
    },
  );

  it.each([
    [1, "Garmin key expires in 1 day"],
    [0, "Garmin key expires today"],
    [-2, "Garmin key expired"],
  ])("words the warning for %i days", async (daysLeft, text) => {
    renderAt("/plan", { garmin: garminWith(connectedFor(daysLeft)) });

    expect(await screen.findByRole("alert")).toHaveTextContent(
      `${text} · Replace key`,
    );
  });
});

describe("Pace zones", () => {
  function zoneRows(): string[] {
    return within(screen.getByRole("region", { name: "Pace zones" }))
      .getAllByRole("listitem")
      .map((row) => row.textContent);
  }

  it("shows each zone in miles and the result it came from", async () => {
    renderAt("/plan", { paceZones: paceZonesWith(ZONES_10K) });

    expect(
      await screen.findByText("Calculated from 10K · Oct 31, 2026 · 44:10"),
    ).toBeInTheDocument();
    expect(zoneRows()).toEqual([
      "EEasy8:23–10:02 /mi",
      "TThreshold7:17–7:38 /mi",
      "IInterval6:34–6:51 /mi",
      "RRepetition6:05–6:19 /mi",
    ]);
  });

  it("shows the zones in kilometers", async () => {
    renderAt("/plan", {
      paceZones: paceZonesWith(ZONES_10K),
      settings: settingsWith({ distance: "km", weight: "kg" }),
    });

    expect(await screen.findByText("4:32–4:45 /km")).toBeInTheDocument();
  });

  function enterResult(distance: string, time: string, runOn: string): void {
    fireEvent.change(screen.getByLabelText("Distance"), {
      target: { value: distance },
    });
    fireEvent.change(screen.getByLabelText("Time"), {
      target: { value: time },
    });
    fireEvent.change(screen.getByLabelText("Date"), {
      target: { value: runOn },
    });
  }

  async function openDialog(): Promise<HTMLElement> {
    fireEvent.click(
      await screen.findByRole("button", { name: "Log a race or time trial" }),
    );
    return screen.getByRole("dialog", { name: "Log a race or time trial" });
  }

  it("logs a result by hand after it shows the old and new zones", async () => {
    const logged: ResultEntry[] = [];
    renderAt("/plan", { paceZones: paceZonesWith(ZONES_10K, logged) });
    const dialog = await openDialog();

    enterResult("5K", "20:00", "2026-11-20");

    const preview = await within(dialog).findByRole("region", {
      name: "New pace zones",
    });
    expect(
      within(preview).getByText("New pace zones · per mile"),
    ).toBeInTheDocument();
    expect(within(preview).getAllByRole("listitem")[1]).toHaveTextContent(
      "T7:17–7:386:52–7:12",
    );
    expect(within(preview).getByText("7:17–7:38").tagName).toBe("S");
    fireEvent.click(screen.getByRole("button", { name: "Update pace zones" }));

    expect(
      await screen.findByText("Calculated from 5K · Nov 20, 2026 · 20:00"),
    ).toBeInTheDocument();
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    expect(logged).toEqual([
      { distanceM: 5000, durationS: 1200, runOn: "2026-11-20", name: "5K" },
    ]);
  });

  it("logs a Garmin run of the last 12 weeks by its id alone", async () => {
    const logged: ResultEntry[] = [];
    const sinces: (string | null)[] = [];
    const park: ListedActivity = {
      ...PARK_5K,
      garminId: 1000,
      type: "run",
      startedAt: "2026-11-28T08:00:00",
      averageHr: 160,
      thumbnail: null,
      session: null,
      unplanned: false,
    };
    const strides = { ...park, garminId: 7, name: "Strides", distanceM: 800 };
    const lift = {
      ...park,
      garminId: 8,
      name: "Lift",
      type: "strength" as const,
    };
    renderAt("/plan", {
      paceZones: paceZonesWith(ZONES_10K, logged),
      activities: (since) => {
        sinces.push(since);
        return Promise.resolve([park, strides, lift]);
      },
    });
    await openDialog();

    fireEvent.click(
      await screen.findByRole("radio", {
        name: /^Park 5K\s*Sat 11\/28 · 3\.11 mi\s*20:00$/,
      }),
    );
    const save = screen.getByRole("button", { name: "Update pace zones" });
    await waitFor(() => {
      expect(save).toBeEnabled();
    });
    fireEvent.click(save);

    expect(
      await screen.findByText("Calculated from Park 5K · Nov 28, 2026 · 20:00"),
    ).toBeInTheDocument();
    expect(logged).toEqual([{ garminId: 1000 }]);
    expect(sinces).toEqual([isoDate(weekStart(NOW, 11))]);
    expect(screen.queryByText("Strides")).not.toBeInTheDocument();
    expect(screen.queryByText("Lift")).not.toBeInTheDocument();
  });

  it("keeps the save off for a time of zero or no distance", async () => {
    const logged: ResultEntry[] = [];
    renderAt("/plan", { paceZones: paceZonesWith(null, logged) });
    await openDialog();
    const save = screen.getByRole("button", { name: "Update pace zones" });

    enterResult("10K", "0:00", "2026-11-20");
    expect(save).toBeDisabled();
    enterResult("10K", "44:10", "2026-11-20");
    await waitFor(() => {
      expect(save).toBeEnabled();
    });
    enterResult("", "44:10", "2026-11-20");
    expect(save).toBeDisabled();
    fireEvent.click(save);

    expect(logged).toEqual([]);
  });

  it("gives each session of the detail window the paces of its zone now", async () => {
    renderAt("/plan", {
      paceZones: paceZonesWith(ZONES_10K),
      plans: plansWith({ active: PLAN, pending: null }),
    });
    expect(await openSession("2 x 2 mi Wed 12/2")).toHaveTextContent(
      "Distance6.0 miPace zoneT 7:17–7:38 /miAbout45 min",
    );
    fireEvent.keyDown(document, { key: "Escape" });
    await openDialog();

    enterResult("5K", "20:00", "2026-11-20");
    const save = screen.getByRole("button", { name: "Update pace zones" });
    await waitFor(() => {
      expect(save).toBeEnabled();
    });
    fireEvent.click(save);

    await waitFor(() => {
      expect(screen.queryByRole("dialog")).toBeNull();
    });
    expect(await openSession("2 x 2 mi Wed 12/2")).toHaveTextContent(
      "T 6:52–7:12 /mi",
    );
  });

  it("shows why a log fails", async () => {
    const reason = "Enter a date that is not in the future.";
    renderAt("/plan", {
      paceZones: {
        ...paceZonesWith(null),
        log: () => Promise.reject(new PaceZonesError(reason)),
      },
    });
    await openDialog();

    enterResult("10K", "44:10", "2026-11-20");
    const save = screen.getByRole("button", { name: "Update pace zones" });
    await waitFor(() => {
      expect(save).toBeEnabled();
    });
    fireEvent.click(save);

    expect(await screen.findByRole("alert")).toHaveTextContent(reason);
  });

  it("closes the dialog with Cancel and with Escape", async () => {
    renderAt("/plan");

    await openDialog();
    fireEvent.click(screen.getByRole("button", { name: "Cancel" }));
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();

    await openDialog();
    fireEvent.keyDown(document, { key: "Escape" });
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
  });

  it.each([
    ["44:10", 2650],
    ["1:32:05", 5525],
    ["0:00", null],
    ["1:75:00", null],
    ["44", null],
  ])("reads the time %s as %s seconds", (text, seconds) => {
    expect(parseDuration(text)).toBe(seconds);
  });

  it("shows why the zones cannot load", async () => {
    renderAt("/plan", {
      paceZones: {
        ...paceZonesWith(null),
        get: () => Promise.reject(new PaceZonesError("Database unavailable")),
      },
    });

    expect(await screen.findByRole("alert")).toHaveTextContent(
      "Database unavailable",
    );
  });

  it("asks for a result before the first one", async () => {
    renderAt("/plan");

    expect(
      await screen.findByText(
        "Log a race or time trial to calculate your pace zones.",
      ),
    ).toBeInTheDocument();
  });
});

/** Open the ⋯ menu of the plan and pick the item. */
async function planAction(name: string): Promise<void> {
  fireEvent.click(await screen.findByRole("button", { name: "Plan actions" }));
  fireEvent.click(screen.getByRole("menuitem", { name }));
}

/** The items of the plan's ⋯ menu, or none with no menu. */
function planActions(): string[] {
  const button = screen.queryByRole("button", { name: "Plan actions" });
  if (button === null) return [];
  fireEvent.click(button);
  const items = screen.getAllByRole("menuitem").map((item) => item.textContent);
  fireEvent.click(button);
  return items;
}

/** Open the details of the session whose row has the name, for example "Lift A Thu 12/3". */
async function openSession(name: string | RegExp): Promise<HTMLElement> {
  fireEvent.click(await screen.findByRole("button", { name }));
  return screen.getByRole("dialog");
}

/** Pick a week of the skeleton, and return the numbers of the week picked. */
async function pickWeek(number: number): Promise<HTMLElement> {
  fireEvent.click(
    await screen.findByRole("button", {
      name: new RegExp(`^Week ${String(number)}, `),
    }),
  );
  return screen.getByRole("region", { name: "Week picked" });
}

/** The tune-up races of the week picked, with their buttons. */
function tuneUpRows(readout: HTMLElement): string[] {
  return within(readout)
    .queryAllByRole("listitem")
    .map((item) => item.textContent)
    .filter((text) => text.startsWith("Tune-up"));
}

/** The names of the week buttons of the skeleton. */
function skeletonWeeks(): string[] {
  return within(screen.getByRole("region", { name: "Skeleton" }))
    .getAllByRole("button", { name: /^Week \d+, / })
    .map((week) => week.getAttribute("aria-label") ?? "");
}

describe("Plan", () => {
  function banner(): HTMLElement {
    return screen.getByRole("region", { name: "New plan" });
  }

  it("shows the event, the goal, the plan type, the weeks to go and a row for each week", async () => {
    const pending = { ...PLAN, planTypeName: "Hal Higdon Intermediate 1" };
    renderAt("/plan", { plans: plansWith({ active: null, pending }) });

    expect(
      await screen.findByRole("heading", { level: 1, name: "Spring Half" }),
    ).toBeInTheDocument();
    expect(
      screen.getByText("Follows Hal Higdon Intermediate 1"),
    ).toBeInTheDocument();
    expect(
      screen.getByText("New event plan · 16 weeks · starts Nov 30, 2026"),
    ).toBeInTheDocument();
    expect(screen.getByText("1:39:00")).toBeInTheDocument();
    expect(screen.getByText("7:33 /mi")).toBeInTheDocument();
    expect(screen.getByText("Mar 20, 2027")).toBeInTheDocument();
    expect(screen.queryByText("Predicted")).toBeNull();
    expect(screen.getByText("To go").parentElement).toHaveTextContent(
      "To go16 weeks",
    );
    expect(screen.queryByRole("button", { name: "Add an event" })).toBeNull();
    const weeks = skeletonWeeks();
    expect(weeks).toHaveLength(16);
    expect(weeks[0]).toBe("Week 1, Base, 26 miles");
    expect(weeks[11]).toBe("Week 12, Peak, 42 miles");
    expect(weeks[15]).toBe("Week 16, Taper, 18 miles");
    expect(
      screen.getByRole("group", {
        name: "Weekly miles across 16 weeks, peaking at 42 in week 12. Pick a week to see its numbers.",
      }),
    ).toBeInTheDocument();
    // The week of today, or the first week, is picked first.
    const first = screen.getByRole("region", { name: "Week picked" });
    expect(first).toHaveTextContent(
      "Week 1 · Mon 11/30 – Sun 12/6BaseVolume26 miLong run8.0 miWed 12/2 · 2 x 2 mi · 6.0 miSat 12/5 · Long run · 8.0 miIn the detail window.",
    );
    expect(
      screen.getByRole("button", { name: "Week 1, Base, 26 miles" }),
    ).toHaveAttribute("aria-pressed", "true");
    expect(await pickWeek(12)).toHaveTextContent(
      "Week 12 · Mon 2/15 – Sun 2/21PeakVolume42 miLong run14.0 miSkeleton week: miles and long run only.",
    );
    expect(
      screen.getByRole("button", { name: "Week 1, Base, 26 miles" }),
    ).toHaveAttribute("aria-pressed", "false");
    expect(await pickWeek(16)).toHaveTextContent(
      /Long run13\.1 miEvent week\. Spring Half, Sat, Mar 20\.$/,
    );
  });

  it("labels the weeks of the detail window that the plan stores", async () => {
    const plan = { ...PLAN, detailThrough: 4 };
    renderAt("/plan", { plans: plansWith({ active: null, pending: plan }) });

    expect(await pickWeek(4)).toHaveTextContent(/In the detail window\.$/);
    expect(await pickWeek(5)).toHaveTextContent(/^Week 5.*Skeleton week/);
  });

  it("shows the sessions of the detail weeks alone, in kilometers", async () => {
    renderAt("/plan", {
      paceZones: paceZonesWith(ZONES_10K),
      plans: plansWith({ active: PLAN, pending: null }),
      settings: settingsWith({ distance: "km", weight: "kg" }),
    });
    const detail = await screen.findByRole("region", { name: "Detail window" });

    const weeks = within(detail).getAllByRole("region");
    expect(weeks.map((week) => week.getAttribute("aria-label"))).toEqual([
      "Week 1",
      "Week 2",
    ]);
    expect(within(weeks[0] ?? detail).getAllByRole("listitem")).toHaveLength(7);
    expect(weeks[0]).toHaveTextContent("Week 130.6 km");
    expect(weeks[0]).toHaveTextContent("Tue 12/1EASYEasy run8.0 km");
    const easy = await openSession("Easy run Tue 12/1");
    await waitFor(() => {
      expect(easy).toHaveTextContent("8.0 kmPace zoneE 5:12–6:14 /km");
    });
    fireEvent.keyDown(document, { key: "Escape" });

    const card = await openSession("Lift A Thu 12/3");
    expect(within(card).getAllByRole("listitem")[0]).toHaveTextContent(
      "Goblet squat3 × 101:00 rest timer22.5 kg",
    );
    expect(within(card).getAllByRole("listitem")[1]).toHaveTextContent(
      "Romanian deadlift3 × 81:00 rest timer18 kg",
    );
  });

  it("shows the next session in a Next up card that opens its details, beside 2 weeks of full sessions", async () => {
    const active: Plan = {
      ...PLAN,
      state: "active",
      approvedAt: "2026-11-29T17:00:00",
      sessions: [...PLAN.sessions, run("2026-12-16", "easy", 5, "easy")],
      detailThrough: 3,
    };
    renderAt("/plan", {
      paceZones: paceZonesWith(ZONES_10K),
      plans: plansWith({ active, pending: null }),
    });

    const next = await screen.findByRole("button", { name: /^Next up/ });
    await waitFor(() => {
      expect(next).toHaveTextContent(
        "Next up · Tue 12/15.0 miEasy runPace zone E · 8:23–10:02 /miabout 46 minThen Tue · Lift B 10 min",
      );
    });
    const detail = screen.getByRole("region", { name: "Detail window" });
    expect(detail).toHaveTextContent(
      "Detail window · 2 weeks of full sessions",
    );
    expect(
      within(detail)
        .getAllByRole("region")
        .map((week) => week.getAttribute("aria-label")),
    ).toEqual(["Week 1", "Week 2"]);
    fireEvent.click(next);
    expect(
      screen.getByRole("dialog", { name: "Easy run" }),
    ).toBeInTheDocument();
  });

  it("hides Next up while sick, and dims the sessions from the first sick day on", async () => {
    renderAt("/plan", { plans: plansWith(PLAN_PLANS), sick: sickWith(SICK) });

    expect(
      await screen.findByRole("region", { name: "Sick entry" }),
    ).toBeInTheDocument();
    const easy = await screen.findByRole("button", {
      name: "Easy run Tue 12/1",
    });
    await waitFor(() => {
      expect(easy).toHaveClass("session--sick");
    });
    expect(screen.queryByRole("button", { name: /^Next up/ })).toBeNull();
  });

  it("shows each tune-up race in the skeleton, the detail window and its card, with no pace", async () => {
    renderAt("/plan", {
      paceZones: paceZonesWith(ZONES_10K),
      plans: plansWith(RACE_PLANS),
    });
    const detail = await screen.findByRole("region", { name: "Detail window" });
    const weeks = within(detail).getAllByRole("region");
    expect(weeks.map((week) => week.getAttribute("aria-label"))).toEqual([
      "Week 1",
      "Week 2",
    ]);
    expect(
      within(weeks[0] ?? detail).getAllByRole("listitem")[6],
    ).toHaveTextContent(/^Sun 12\/6RACEParkrun3\.1 mi$/);
    expect(await openSession("Parkrun Sun 12/6")).toHaveTextContent(
      "Distance3.1 miPace zoneFixed sessionAbout—",
    );
    fireEvent.keyDown(document, { key: "Escape" });
    // A week with a tune-up race carries a flag.
    const flagged = within(screen.getByRole("region", { name: "Skeleton" }))
      .getAllByRole("button", { name: /^Week \d+, / })
      .filter((week) => week.querySelector(".skeleton__flag path") !== null)
      .map((week) => week.getAttribute("aria-label"));
    expect(flagged).toEqual([
      "Week 1, Base, 26 miles",
      "Week 12, Peak, 42 miles",
    ]);
    expect(tuneUpRows(await pickWeek(1))).toEqual([
      "Tune-up: Parkrun · 5K · Sun Dec 6 · fixed sessionRemove",
    ]);
    expect(tuneUpRows(await pickWeek(12))).toEqual([
      "Tune-up: City 10K · 10K · Sat Feb 20 · fixed sessionRemove",
    ]);
    expect(tuneUpRows(await pickWeek(11))).toEqual([]);
    cleanup();

    // On Sunday of week 1, the parkrun is in a week that has started: it stays.
    renderAt("/plan", {
      plans: plansWith(RACE_PLANS),
      now: new Date(2026, 11, 6, 7),
    });
    expect(
      tuneUpRows(await screen.findByRole("region", { name: "Week picked" })),
    ).toEqual(["Tune-up: Parkrun · 5K · Sun Dec 6 · fixed session"]);
    expect(tuneUpRows(await pickWeek(12))).toEqual([
      "Tune-up: City 10K · 10K · Sat Feb 20 · fixed sessionRemove",
    ]);
  });

  it("removes a tune-up race once the runner confirms, and keeps it with Keep", async () => {
    const saved: TuneUpRace[][] = [];
    renderAt("/plan", {
      plans: plansWith(RACE_PLANS),
      builds: buildsWith([null], [], [], saved),
    });
    const card = await pickWeek(12);
    const row = () => within(card).getAllByRole("listitem")[0] ?? card;

    fireEvent.click(within(row()).getByRole("button", { name: "Remove" }));
    fireEvent.click(within(row()).getByRole("button", { name: "Keep" }));
    expect(
      within(row()).queryByRole("button", { name: "Remove and rebuild" }),
    ).toBeNull();
    expect(saved).toEqual([]);
    fireEvent.click(within(row()).getByRole("button", { name: "Remove" }));
    fireEvent.click(
      within(row()).getByRole("button", { name: "Remove and rebuild" }),
    );

    expect(
      await screen.findByRole("dialog", { name: "Building your event plan" }),
    ).toBeInTheDocument();
    expect(saved).toEqual([[PARKRUN]]);
  });

  it("shows why a tune-up race cannot be removed, and the rest of the page", async () => {
    const reason = "A plan build is already running.";
    renderAt("/plan", {
      plans: plansWith(RACE_PLANS),
      builds: {
        ...buildsWith([null]),
        saveTuneUps: () => Promise.reject(new PlansError(reason)),
      },
    });
    const card = await pickWeek(1);

    fireEvent.click(within(card).getByRole("button", { name: "Remove" }));
    fireEvent.click(
      within(card).getByRole("button", { name: "Remove and rebuild" }),
    );

    expect(await within(card).findByRole("alert")).toHaveTextContent(reason);
    expect(
      screen.getByRole("region", { name: "Skeleton" }),
    ).toBeInTheDocument();
    expect(
      screen.getByRole("region", { name: "Detail window" }),
    ).toBeInTheDocument();
  });

  it("shows the proposed weeks over the active plan's skeleton, and not over a new plan", async () => {
    const waiting = waitingWith([WEEK_2]);
    renderAt("/plan", { plans: plansWith(PLAN_PLANS), waiting });
    const week = await screen.findByRole("button", {
      name: "Week 2, Base, 28 miles",
    });
    await waitFor(() => {
      expect(week).toHaveClass("skeleton__col--proposed");
    });
    expect(week).toHaveTextContent(/^28→242$/);
    expect(screen.getByText("Proposal")).toBeInTheDocument();
    expect(await pickWeek(2)).toHaveTextContent(
      /Proposal waits for approval: 28 → 24 mi, long run/,
    );
    cleanup();

    renderAt("/plan", {
      plans: plansWith({ active: PLAN_PLANS.active, pending: PLAN }),
      waiting,
    });
    await screen.findByRole("button", { name: "Show the active plan" });
    expect(document.querySelector(".skeleton__col--proposed")).toBeNull();
    fireEvent.click(
      screen.getByRole("button", { name: "Show the active plan" }),
    );
    await waitFor(() => {
      expect(document.querySelector(".skeleton__col--proposed")).not.toBeNull();
    });
  });

  it("lists no tune-up race, and offers no Remove beside a plan that waits", async () => {
    renderAt("/plan", { plans: plansWith(PLAN_PLANS) });
    expect(tuneUpRows(await pickWeek(1))).toEqual([]);
    cleanup();

    renderAt("/plan", {
      plans: plansWith({ active: RACE_PLANS.active, pending: PLAN }),
    });
    fireEvent.click(
      await screen.findByRole("button", { name: "Show the active plan" }),
    );
    const card = await pickWeek(12);
    expect(tuneUpRows(card)).toEqual([
      "Tune-up: City 10K · 10K · Sat Feb 20 · fixed session",
    ]);
    expect(within(card).queryByRole("button")).toBeNull();
  });

  it("shows each lifting session on its day, and the exercises of the one picked", async () => {
    renderAt("/plan", { plans: plansWith({ active: PLAN, pending: null }) });
    const detail = await screen.findByRole("region", { name: "Detail window" });
    const days = within(
      within(detail).getByRole("region", { name: "Week 1" }),
    ).getAllByRole("listitem");

    expect(days[0]).toHaveTextContent("Mon 11/30Rest");
    expect(days[1]).toHaveTextContent(
      "Tue 12/1EASYEasy run5.0 miLIFTLift B10 min",
    );
    expect(days[3]).toHaveTextContent("Thu 12/3LIFTLift A20 min");
    let card = await openSession("Lift B Tue 12/1");
    expect(card).toHaveTextContent(
      "Lifting · Tue 12/1 · week 1Lift BPlannedlegs + core · 10 min · home gym",
    );
    expect(
      within(card)
        .getAllByRole("listitem")
        .map((row) => row.textContent),
    ).toEqual([
      "Reverse lunge2 × 81:00 rest timerbody",
      "Side plank2 × 30 s1:00 rest timerbody",
    ]);
    fireEvent.keyDown(document, { key: "Escape" });

    card = await openSession("Lift A Thu 12/3");
    expect(card).toHaveTextContent(
      "Lifting · Thu 12/3 · week 1Lift APlannedlegs + upper · 20 min",
    );
    expect(
      within(card)
        .getAllByRole("listitem")
        .map((row) => row.textContent),
    ).toEqual([
      "Goblet squat3 × 101:00 rest timer50 lb",
      "Romanian deadlift3 × 81:00 rest timer40 lb",
      "Push-up2 × 121:00 rest timerbody",
    ]);
  });

  it("switches one lifting session to the gym and shows its new exercises", async () => {
    let finish = (): void => undefined;
    const plans = plansWith(PLAN_PLANS);
    const setProfile = vi.fn((liftId: number) => {
      const gym = [exercise("Leg press", "legs", 2, 8, 90)];
      const changed = changeLift(PLAN_PLANS, liftId, {
        profile: "gym",
        exercises: gym,
      });
      return new Promise<Plans>((resolve) => {
        finish = () => {
          resolve(changed);
        };
      });
    });
    renderAt("/plan", { plans: { ...plans, setProfile } });
    const card = await openSession("Lift B Tue 12/1");
    const equipment = within(card).getByLabelText("Equipment");

    fireEvent.change(equipment, { target: { value: "gym" } });

    expect(setProfile).toHaveBeenCalledWith(11, "gym");
    expect(within(card).getByRole("status")).toHaveTextContent(
      "Rebuilding the exercises…",
    );
    expect(equipment).toBeDisabled();
    expect(
      within(card).getByRole("button", { name: "Mark completed" }),
    ).toBeDisabled();
    await act(() => {
      finish();
      return Promise.resolve();
    });
    expect(
      within(card)
        .getAllByRole("listitem")
        .map((row) => row.textContent),
    ).toEqual(["Leg press2 × 81:00 rest timer90 lb"]);
    expect(equipment).toHaveValue("gym");
    expect(equipment).toBeEnabled();
    expect(card).toHaveTextContent("legs + core · 10 min · gym");
    fireEvent.keyDown(document, { key: "Escape" });
    expect(await openSession("Lift A Thu 12/3")).toHaveTextContent(
      "20 min · home gym",
    );
  });

  it("keeps the exercises and shows why when the switch fails", async () => {
    const reason =
      "No valid lifting session after 2 tries. The exercises stay as they were.";
    const setProfile = () => Promise.reject(new PlansError(reason));
    renderAt("/plan", {
      plans: plansWith({ active: null, pending: PLAN }, { setProfile }),
    });
    const card = await openSession("Lift B Tue 12/1");
    const equipment = within(card).getByLabelText("Equipment");

    fireEvent.change(equipment, { target: { value: "gym" } });

    expect(await within(card).findByRole("alert")).toHaveTextContent(reason);
    expect(equipment).toHaveValue("home");
    expect(equipment).toBeEnabled();
    expect(within(card).getAllByRole("listitem")).toHaveLength(2);
    // A new plan takes no hand mark.
    expect(
      within(card).queryByRole("button", { name: "Mark completed" }),
    ).toBeNull();
  });

  it("marks a lifting session completed with its duration, and undoes the mark", async () => {
    const plans = plansWith(PLAN_PLANS);
    const mark = vi.fn(plans.mark);
    renderAt("/plan", { plans: { ...plans, mark } });
    const card = await openSession("Lift B Tue 12/1");

    fireEvent.click(
      within(card).getByRole("button", { name: "Mark completed" }),
    );
    const dialog = screen.getByRole("dialog", {
      name: "Mark Lift B completed",
    });
    const duration = within(dialog).getByLabelText("Duration (min)");
    expect(duration).toHaveValue(10);
    const save = within(dialog).getByRole("button", { name: "Mark completed" });
    fireEvent.change(duration, { target: { value: "301" } });
    expect(save).toBeDisabled();
    fireEvent.change(duration, { target: { value: "38" } });
    fireEvent.click(save);

    expect(
      await within(card).findByText("Completed · marked by you · 38 min"),
    ).toBeInTheDocument();
    expect(mark).toHaveBeenCalledWith(11, 38);
    expect(screen.getAllByRole("dialog")).toEqual([card]);
    expect(within(card).getByLabelText("Equipment")).toBeDisabled();
    expect(
      within(card).queryByRole("button", { name: "Mark completed" }),
    ).toBeNull();
    const detail = screen.getByRole("region", { name: "Detail window" });
    const liftB = within(detail).getByRole("button", {
      name: "Lift B Tue 12/1",
    });
    expect(liftB).toHaveTextContent("10 minDone");

    fireEvent.click(within(card).getByRole("button", { name: "Undo" }));

    expect(
      await within(card).findByRole("button", { name: "Mark completed" }),
    ).toBeEnabled();
    expect(within(card).queryByText(/marked by you/)).toBeNull();
    expect(within(card).getByLabelText("Equipment")).toBeEnabled();
    expect(liftB).not.toHaveTextContent("Done");
  });

  it("switches no lifting session before today, and marks a missed one", async () => {
    renderAt("/plan", {
      plans: plansWith(changeLift(PLAN_PLANS, 11, { state: "missed" })),
      now: new Date("2026-12-02T16:00:00Z"),
    });
    const card = await openSession("Lift B Tue 12/1");

    expect(within(card).getByLabelText("Equipment")).toBeDisabled();
    expect(
      within(card).getByRole("button", { name: "Mark completed" }),
    ).toBeEnabled();
  });

  it("shows the guardrail values, with the taper weeks of the event", async () => {
    renderAt("/plan", { plans: plansWith({ active: PLAN, pending: null }) });
    const card = screen.getByRole("region", { name: "Guardrails" });

    expect(await within(card).findAllByRole("listitem")).toHaveLength(14);
    expect(card).toHaveTextContent(
      "Weekly increase limitmax +10% over the highest earlier week",
    );
    expect(card).toHaveTextContent(
      "Start volumeweek 1 ≥ 75% of the baseline, or of current fitness for a plan added during maintenance",
    );
    expect(card).toHaveTextContent(
      "Long run share of weekmax 33% · event week exempt",
    );
    expect(card).toHaveTextContent(
      "Taper before the eventwk 14–16 · each ≤ 85%",
    );
    expect(card).toHaveTextContent(
      "No heavy legs the day before a hard session or long runheavy = ≥ 6 loaded legs sets",
    );
    expect(card).toHaveTextContent(
      "Lifting exercisesthe session's equipment profile allows them",
    );
    expect(card).toHaveTextContent(
      "Lifting sessions on lifting daysat most 1 a day",
    );
    expect(card).toHaveTextContent(
      "Tune-up raceno hard run on the day before, no other session that day",
    );
    expect(card).toHaveTextContent(
      "After sick7 days of easy runs, ≤ 70% of the week before",
    );
    expect(card).toHaveTextContent(
      "Niggleno hills or strides, long run ≤ 75 min; from 6 of 10 no hard session, runs ≤ 45 min",
    );
    expect(card).toHaveTextContent(
      "Lifting session length2.5 min a set, within the maximum session length",
    );
    expect(card).toHaveTextContent(
      "Lifting load in peak and taper≤ 75% of the sets of the lowest build week with lifting",
    );
    expect(screen.queryByRole("region", { name: "New plan" })).toBeNull();
    expect(card).not.toHaveTextContent("Longest long run");
  });

  it("shows the runner's long run limits among the guardrail values", async () => {
    const limits = {
      ...LIMITS,
      longRunShareMax: 0.5,
      longRunMaxM: 20 * METERS_PER_MILE,
    };
    renderAt("/plan", {
      plans: plansWith(
        { active: PLAN, pending: null },
        { guardrails: () => Promise.resolve(limits) },
      ),
    });
    const card = screen.getByRole("region", { name: "Guardrails" });

    expect(await within(card).findAllByRole("listitem")).toHaveLength(15);
    expect(card).toHaveTextContent(
      "Long run share of weekmax 50% · event week exemptLongest long runmax 20.00 mi · your limit",
    );
  });

  it("shows an error in the guardrail card and the rest of the page", async () => {
    const guardrails = () => Promise.reject(new Error("No database."));
    renderAt("/plan", {
      plans: plansWith({ active: PLAN, pending: null }, { guardrails }),
    });
    const card = screen.getByRole("region", { name: "Guardrails" });

    expect(await within(card).findByRole("alert")).toHaveTextContent(
      "No database.",
    );
    expect(
      screen.getByRole("region", { name: "Skeleton" }),
    ).toBeInTheDocument();
  });

  it("shows the predicted range next to the goal, or none with no prediction", async () => {
    const plans = plansWith({ active: PLAN, pending: null });
    renderAt("/plan", { plans, predictions: predictionsWith(PREDICTION) });

    expect(
      (await screen.findByText("Predicted")).parentElement,
    ).toHaveTextContent("Predicted1:38:44–1:42:46 from your 10K");
    expect(screen.getByText("1:39:00")).not.toHaveClass("kpi__value--warn");
    cleanup();

    // A goal of exactly the fast end is in the range; one second faster is not.
    for (const [fastS, warn] of [
      [5940, false],
      [5941, true],
    ] as const) {
      renderAt("/plan", {
        plans,
        predictions: predictionsWith({ ...PREDICTION, fastS }),
      });
      await screen.findByText("Predicted");
      expect(
        screen.getByText("1:39:00").classList.contains("kpi__value--warn"),
      ).toBe(warn);
      cleanup();
    }

    const failed = vi.fn(() => Promise.reject(new Error("No database.")));
    renderAt("/plan", { plans, predictions: { get: failed } });
    await waitFor(() => {
      expect(failed).toHaveBeenCalledWith(21_097.5);
    });
    await act(() => Promise.resolve());
    expect(screen.getByText("Goal")).toBeInTheDocument();
    expect(screen.queryByText("Predicted")).toBeNull();
  });

  it("shows why the plans cannot load", async () => {
    const get = () => Promise.reject(new PlansError("Database unavailable"));
    renderAt("/plan", { plans: plansWith(NO_PLANS, { get }) });

    expect(await screen.findByText("Database unavailable")).toHaveAttribute(
      "role",
      "alert",
    );
    expect(screen.queryByRole("button", { name: "Add an event" })).toBeNull();
  });

  it("counts the weeks to go from this week's Monday", async () => {
    const monday = new Date("2026-11-30T12:00:00Z");
    renderAt("/plan", {
      plans: plansWith({ active: null, pending: PLAN }),
      now: monday,
    });

    expect((await screen.findByText("To go")).parentElement).toHaveTextContent(
      "To go15 weeks",
    );
  });

  it("approves the new plan and shows it as the active plan", async () => {
    let reads = 0;
    const plans = plansWith({ active: null, pending: PLAN });
    renderAt("/plan", {
      plans: {
        ...plans,
        get: () => {
          reads += 1;
          return plans.get();
        },
      },
    });

    fireEvent.click(await screen.findByRole("button", { name: "Approve" }));

    expect(
      await screen.findByText("Event plan · 16 weeks · starts Nov 30, 2026"),
    ).toBeInTheDocument();
    expect(screen.queryByRole("region", { name: "New plan" })).toBeNull();
    expect(reads).toBe(1);
  });

  it("rejects the new plan and shows the page with no plan", async () => {
    renderAt("/plan", { plans: plansWith({ active: null, pending: PLAN }) });

    fireEvent.click(await screen.findByRole("button", { name: "Reject" }));

    expect(
      await screen.findByRole("heading", { level: 1, name: "Plan" }),
    ).toBeInTheDocument();
    expect(screen.getByText(/^No event plan yet/)).toBeInTheDocument();
  });

  it("shows why the plan cannot become active and keeps it waiting", async () => {
    const detail =
      "The plan breaks the guardrails now.\nThe long run of week 9 is 34% of the week.";
    renderAt("/plan", {
      plans: plansWith(
        { active: null, pending: PLAN },
        { approve: () => Promise.reject(new PlansError(detail)) },
      ),
    });

    fireEvent.click(await screen.findByRole("button", { name: "Approve" }));

    expect(await within(banner()).findByRole("alert")).toHaveTextContent(
      "The long run of week 9 is 34% of the week.",
    );
    expect(
      within(banner()).getByRole("button", { name: "Approve" }),
    ).toBeEnabled();
  });

  it("shows the state of each run session, with what its activity did", async () => {
    const plans = changeRuns(PLAN_PLANS, {
      "2026-12-01": { state: "partial", activity: linkedRun(4) },
      "2026-12-02": { state: "missed" },
      "2026-12-05": { state: "completed", activity: linkedRun(8.05, 3864) },
      // The activity of this link is gone: the session shows its plan.
      "2026-12-09": { state: "completed" },
      "2026-12-12": { state: "partial", activity: linkedRun(7.1) },
    });
    renderAt("/plan", { plans: plansWith(plans) });

    const week1 = await screen.findByRole("region", { name: "Week 1" });
    const days = within(week1).getAllByRole("listitem");
    expect(days[1]).toHaveTextContent("EASYEasy run5.0 miPartial");
    expect(days[2]).toHaveTextContent("T2 x 2 mi6.0 miMissed");
    expect(days[5]).toHaveTextContent("LONGLong run8.0 miDone");
    const week2 = screen.getByRole("region", { name: "Week 2" });
    expect(within(week2).getAllByRole("listitem")[2]).toHaveTextContent(
      "I6 x 800 m6.0 miDone",
    );
    const state = async (name: string): Promise<string | null> => {
      const dialog = await openSession(name);
      const text = dialog.querySelector(".session-dialog__state")?.textContent;
      fireEvent.keyDown(document, { key: "Escape" });
      return text ?? null;
    };
    expect(await state("Easy run Tue 12/1")).toBe("Partial4.0 of 5.0 mi");
    expect(await state("2 x 2 mi Wed 12/2")).toBe("MissedNo activity");
    expect(await state("6 x 800 m Wed 12/9")).toBe("Done");
    const long = await openSession("Long run Sat 12/5");
    expect(long).toHaveTextContent("Done");
    expect(
      within(long).getByRole("link", { name: /Review run$/ }),
    ).toHaveTextContent("Linked · 8.05 mi · 1:04:24 · 8:00 /mi");
    fireEvent.keyDown(document, { key: "Escape" });
    cleanup();

    renderAt("/plan", {
      plans: plansWith(plans),
      settings: settingsWith({ distance: "km", weight: "kg" }),
    });
    expect(await state("Long run Sat 12/12")).toBe("Partial11.4 of 14.5 km");
  });

  it.each([
    ["completed", "Done"],
    ["partial", "Partial"],
    ["missed", "Missed"],
    ["skipped", "Skipped"],
  ] as const)(
    "shows a %s tune-up race and lifting session as %s on the Plan and Today pages",
    async (state, label) => {
      const raced = changeRuns(RACE_PLANS, { "2026-12-06": { state } });
      const plans = changeLift(raced, 11, { state });
      renderAt("/plan", { plans: plansWith(plans) });

      const week = await screen.findByRole("region", { name: "Week 1" });
      let days = within(week).getAllByRole("listitem");
      expect(days[6]).toHaveTextContent(new RegExp(`Parkrun.*${label}$`));
      expect(days[1]).toHaveTextContent(new RegExp(`Lift B10 min${label}$`));
      cleanup();

      renderAt("/", {
        plans: plansWith(plans),
        now: new Date(2026, 11, 6, 7),
      });
      const today = await screen.findByRole("region", {
        name: "Today's session",
      });
      expect(today).toHaveTextContent(new RegExp(`${label}$`));
      const strip = screen.getByRole("region", { name: "This week" });
      days = within(strip).getAllByRole("listitem");
      expect(days[6]).toHaveTextContent(new RegExp(`${label}$`));
      expect(days[1]).toHaveTextContent(new RegExp(`home gym${label}$`));
    },
  );

  it("shows a lifting session that a strength activity completed, and keeps it completed when the mark is undone", async () => {
    const strength: SessionActivity = {
      garminId: 2001,
      name: "Strength",
      distanceM: null,
      durationS: 2460,
    };
    const plans = changeLift(PLAN_PLANS, 11, {
      state: "completed",
      activity: strength,
      markedAt: "2026-12-01T18:30:00Z",
      markedMin: 38,
    });
    const unmark = (liftId: number) =>
      Promise.resolve(
        changeLift(plans, liftId, { markedAt: null, markedMin: null }),
      );
    renderAt("/plan", { plans: plansWith(plans, { unmark }) });
    const card = await openSession("Lift B Tue 12/1");
    expect(
      within(card).getByText("Completed · marked by you · 38 min"),
    ).toBeInTheDocument();

    fireEvent.click(within(card).getByRole("button", { name: "Undo" }));

    expect(
      await within(card).findByText("Completed · Garmin strength · 41 min"),
    ).toBeInTheDocument();
    expect(within(card).queryByText(/marked by you/)).toBeNull();
    expect(
      within(card).queryByRole("button", { name: "Mark completed" }),
    ).toBeNull();
    const detail = screen.getByRole("region", { name: "Detail window" });
    expect(
      within(detail).getByRole("button", { name: "Lift B Tue 12/1" }),
    ).toHaveTextContent(/10 minDone$/);
  });
});

describe("a move by hand", () => {
  /** Wednesday of week 1 of `PLAN`. */
  const WEDNESDAY = new Date(2026, 11, 2, 7);

  /**
   * The active `PLAN` with ids, an easy run on Thursday of week 2, a completed long run on
   * Saturday of week 1 and Parkrun on its Sunday. Friday of week 2 has no session.
   */
  const MOVE_PLAN: Plan = {
    ...PLAN,
    state: "active",
    approvedAt: "2026-11-29T17:00:00",
    sessions: [
      ...PLAN.sessions,
      run("2026-12-10", "easy", 4, "easy"),
      raceOf(PARKRUN),
    ].map((s, index) => ({
      ...s,
      id: 21 + index,
      state: s.on === "2026-12-05" ? "completed" : s.state,
    })),
  };
  const MOVE_PLANS: Plans = { active: MOVE_PLAN, pending: null };

  /** The rows of the sessions that can move by hand: they drag. */
  function moveNames(): string[] {
    return screen
      .queryAllByRole("button")
      .filter((button) => button.getAttribute("draggable") === "true")
      .map((button) => button.getAttribute("aria-label") ?? "");
  }

  /** The days of the session's Move section that it can move to. */
  function moveDays(dialog: HTMLElement): (string | null)[] {
    return within(within(dialog).getByRole("group", { name: "Day" }))
      .getAllByRole("button")
      .filter((button) => !button.hasAttribute("disabled"))
      .map((button) => button.getAttribute("aria-label"));
  }

  it("moves Thursday's easy run to Friday with its Move action, and offers the days of its week with no run", async () => {
    const calls: string[] = [];
    const plans = plansWith(MOVE_PLANS);
    renderAt("/plan", {
      plans: {
        ...plans,
        move: (id, fromOn, on) => {
          calls.push(`${String(id)} ${fromOn} ${on}`);
          return plans.move(id, fromOn, on);
        },
      },
      now: WEDNESDAY,
    });

    const week2 = await screen.findByRole("region", { name: "Week 2" });
    const dialog = await openSession("Easy run Thu 12/10");
    expect(moveDays(dialog)).toEqual([
      "Mon 12/7",
      "Tue 12/8",
      "Fri 12/11",
      "Sun 12/13",
    ]);
    expect(
      within(dialog).getByRole("group", { name: "Day" }),
    ).toHaveTextContent("MonRestTueRestWedHardThunowFriRestSatLongSunRest");
    expect(within(dialog).getByRole("button", { name: "Move" })).toBeDisabled();
    fireEvent.click(within(dialog).getByRole("button", { name: "Fri 12/11" }));
    fireEvent.click(
      within(dialog).getByRole("button", { name: "Move to Fri 12/11" }),
    );

    expect(await within(dialog).findByRole("status")).toHaveTextContent(
      "Moved Easy run to Fri 12/11.",
    );
    expect(dialog).toHaveTextContent("Easy run · Fri 12/11 · week 2");
    expect(calls).toEqual(["26 2026-12-10 2026-12-11"]);
    const days = within(week2).getAllByRole("listitem");
    expect(days[3]).not.toHaveTextContent("Easy run");
    expect(days[4]).toHaveTextContent("Fri 12/11EASYEasy run");
  });

  it("names the guardrail that a move breaks, keeps the dialog open, reads the plan again and moves the session anyway", async () => {
    const sentence =
      "The move breaks hard days in week 2: Hard sessions on consecutive days up to Thursday 2026-12-10. Nothing changed.";
    let loads = 0;
    const calls: string[] = [];
    const plans = plansWith(MOVE_PLANS);
    renderAt("/plan", {
      plans: {
        ...plans,
        get: () => {
          loads += 1;
          return plans.get();
        },
        move: (id, fromOn, on, force) => {
          calls.push(`${String(id)} ${fromOn} ${on} ${String(force)}`);
          return force === true
            ? plans.move(id, fromOn, on)
            : Promise.reject(new MoveBreaksError(sentence));
        },
      },
      now: WEDNESDAY,
    });

    const dialog = await openSession("6 x 800 m Wed 12/9");
    fireEvent.click(within(dialog).getByRole("button", { name: "Tue 12/8" }));
    fireEvent.click(
      within(dialog).getByRole("button", { name: "Move to Tue 12/8" }),
    );

    expect(await within(dialog).findByRole("alert")).toHaveTextContent(
      sentence,
    );
    expect(
      within(dialog).getByRole("button", { name: "Move to Tue 12/8" }),
    ).toBeEnabled();
    expect(screen.queryByRole("status")).toBeNull();
    // A refusal may come from a plan that changed since the page loaded.
    expect(loads).toBe(2);
    fireEvent.click(
      within(dialog).getByRole("button", { name: "Move to Tue 12/8 anyway" }),
    );

    expect(await within(dialog).findByRole("status")).toHaveTextContent(
      "Moved 6 x 800 m to Tue 12/8.",
    );
    expect(within(dialog).queryByRole("alert")).toBeNull();
    expect(within(dialog).getByRole("button", { name: "Move" })).toBeDisabled();
    const move = "24 2026-12-09 2026-12-08";
    expect(calls).toEqual([`${move} false`, `${move} true`]);
    fireEvent.keyDown(document, { key: "Escape" });
    expect(screen.queryByRole("dialog")).toBeNull();
  });

  it("offers no move on a past, completed, race or held session", async () => {
    const held: Adjustment = {
      ...WAITING,
      changes: [{ before: { ...LONG_RUN, id: 24 }, after: null }],
    };
    renderAt("/plan", {
      plans: plansWith(MOVE_PLANS),
      now: WEDNESDAY,
      waiting: waitingWith([held]),
    });

    await screen.findByRole("button", { name: "Lift A Thu 12/3" });
    await waitFor(() => {
      expect(moveNames()).toEqual([
        "2 x 2 mi Wed 12/2",
        "Lift A Thu 12/3",
        "Easy run Thu 12/10",
        "Long run Sat 12/12",
      ]);
    });
    const held6x800 = await openSession("6 x 800 m Wed 12/9");
    expect(within(held6x800).queryByRole("group", { name: "Day" })).toBeNull();
  });

  it("asks for an adjustment about a session from its details, and Escape closes the request alone", async () => {
    renderAt("/plan", { plans: plansWith(MOVE_PLANS), now: WEDNESDAY });
    const dialog = await openSession("Easy run Thu 12/10");
    fireEvent.click(
      within(dialog).getByRole("button", { name: "Ask for an adjustment" }),
    );

    expect(screen.getByLabelText("What should change?")).toHaveValue(
      "Easy run on Thu 12/10: ",
    );
    fireEvent.keyDown(document, { key: "Escape" });
    expect(screen.getByRole("dialog")).toHaveTextContent(
      "Easy run · Thu 12/10 · week 2",
    );
  });

  it("offers no move on a plan that waits for approval", async () => {
    renderAt("/plan", {
      plans: plansWith({
        active: null,
        pending: { ...MOVE_PLAN, state: "pending" },
      }),
      now: WEDNESDAY,
    });

    await screen.findByRole("region", { name: "Week 2" });
    expect(moveNames()).toEqual([]);
    const dialog = await openSession("Easy run Thu 12/10");
    expect(within(dialog).queryByRole("group", { name: "Day" })).toBeNull();
  });
  /** The row of the session with the name: the one that drags. */
  function dragged(name: string): HTMLElement {
    return screen.getByRole("button", { name });
  }

  function dragStart(element: HTMLElement): void {
    fireEvent.dragStart(element, {
      dataTransfer: { setData: vi.fn(), effectAllowed: "" },
    });
  }

  it("drags Thursday's easy run to Friday, with drop targets on the days of its week with no run", async () => {
    const calls: string[] = [];
    const plans = plansWith(MOVE_PLANS);
    renderAt("/plan", {
      plans: {
        ...plans,
        move: (id, fromOn, on) => {
          calls.push(`${String(id)} ${fromOn} ${on}`);
          return plans.move(id, fromOn, on);
        },
      },
      now: WEDNESDAY,
    });

    const week2 = await screen.findByRole("region", { name: "Week 2" });
    expect(
      screen.getByText("Open a session, or drag it inside its week"),
    ).toBeInTheDocument();
    const easy = dragged("Easy run Thu 12/10");
    expect(easy).toHaveAttribute("draggable", "true");
    dragStart(easy);
    const days = within(week2).getAllByRole("listitem");
    expect(days.map((d) => d.classList.contains("detail-day--drop"))).toEqual([
      true,
      true,
      false,
      false,
      true,
      false,
      true,
    ]);
    const week1 = screen.getByRole("region", { name: "Week 1" });
    expect(week1.querySelector(".detail-day--drop")).toBeNull();
    fireEvent.dragOver(days[4] ?? week2);
    fireEvent.drop(days[4] ?? week2);

    expect(await screen.findByRole("status")).toHaveTextContent(
      "Moved Easy run to Fri 12/11.",
    );
    expect(calls).toEqual(["26 2026-12-10 2026-12-11"]);
    expect(within(week2).getAllByRole("listitem")[4]).toHaveTextContent(
      "Fri 12/11EASYEasy run",
    );
    expect(week2.querySelector(".detail-day--drop")).toBeNull();
  });

  it("moves nothing on a drop on another week or a past day, and has no drag on a session that cannot move", async () => {
    const calls: string[] = [];
    renderAt("/plan", {
      plans: plansWith(MOVE_PLANS, {
        move: (id) => {
          calls.push(String(id));
          return Promise.resolve(MOVE_PLANS);
        },
      }),
      now: WEDNESDAY,
    });

    const week1 = await screen.findByRole("region", { name: "Week 1" });
    const week1Days = within(week1).getAllByRole("listitem");
    dragStart(dragged("Easy run Thu 12/10"));
    fireEvent.drop(week1Days[4] ?? week1);
    dragStart(dragged("Lift A Thu 12/3"));
    fireEvent.drop(week1Days[1] ?? week1);
    // A drop with no drag in progress moves nothing either.
    fireEvent.drop(week1Days[4] ?? week1);

    expect(calls).toEqual([]);
    expect(screen.queryByRole("status")).toBeNull();
    const completed = within(week1Days[5] ?? week1).getByText("Long run");
    expect(completed.closest("[draggable]")).toBeNull();
    const race = within(week1Days[6] ?? week1).getByText("Parkrun");
    expect(race.closest("[draggable]")).toBeNull();
    const past = within(week1Days[1] ?? week1).getByText("Easy run");
    expect(past.closest("[draggable]")).toBeNull();
  });

  it("names the guardrail of a refused drop, leaves the session on its day, and moves it anyway", async () => {
    const sentence =
      "The move breaks hard days in week 2: Hard sessions on consecutive days up to Tuesday 2026-12-08. Nothing changed.";
    const plans = plansWith(MOVE_PLANS);
    renderAt("/plan", {
      plans: {
        ...plans,
        move: (id, fromOn, on, force) =>
          force === true
            ? plans.move(id, fromOn, on)
            : Promise.reject(new MoveBreaksError(sentence)),
      },
      now: WEDNESDAY,
    });

    const week2 = await screen.findByRole("region", { name: "Week 2" });
    dragStart(dragged("6 x 800 m Wed 12/9"));
    const days = within(week2).getAllByRole("listitem");
    fireEvent.drop(days[1] ?? week2);

    expect(await screen.findByRole("alert")).toHaveTextContent(sentence);
    expect(days[2]).toHaveTextContent("6 x 800 m");
    expect(days[1]).not.toHaveTextContent("6 x 800 m");
    fireEvent.click(
      screen.getByRole("button", { name: "Move to Tue 12/8 anyway" }),
    );

    expect(await screen.findByRole("status")).toHaveTextContent(
      "Moved 6 x 800 m to Tue 12/8.",
    );
    expect(screen.queryByRole("alert")).toBeNull();
    expect(within(week2).getAllByRole("listitem")[1]).toHaveTextContent(
      "6 x 800 m",
    );
  });

  it("after a refusal, the dialog follows the session to its day as read again, or closes and keeps the sentence", async () => {
    const stale = "The plan changed since the page loaded. Nothing changed.";
    const calls: string[] = [];
    // Elsewhere, the easy run went to Friday, and then the runner finished it.
    let now = MOVE_PLANS;
    const at = (on: string, state: RunSession["state"]): Plans => ({
      active: {
        ...MOVE_PLAN,
        sessions: MOVE_PLAN.sessions.map((s) =>
          s.id === 26 ? { ...s, on, state } : s,
        ),
      },
      pending: null,
    });
    renderAt("/plan", {
      plans: plansWith(MOVE_PLANS, {
        get: () => Promise.resolve(now),
        move: (id, fromOn, on) => {
          calls.push(`${String(id)} ${fromOn} ${on}`);
          return Promise.reject(new PlansError(stale));
        },
      }),
      now: WEDNESDAY,
    });

    const dialog = await openSession("Easy run Thu 12/10");
    now = at("2026-12-11", "planned");
    fireEvent.click(within(dialog).getByRole("button", { name: "Tue 12/8" }));
    fireEvent.click(
      within(dialog).getByRole("button", { name: "Move to Tue 12/8" }),
    );
    expect(await within(dialog).findByRole("alert")).toHaveTextContent(stale);
    // Only a guardrail gives way to the runner.
    expect(within(dialog).queryByRole("button", { name: /anyway/ })).toBeNull();
    await waitFor(() => {
      expect(dialog).toHaveTextContent("Easy run · Fri 12/11 · week 2");
    });
    now = at("2026-12-11", "completed");
    fireEvent.click(
      within(dialog).getByRole("button", { name: "Move to Tue 12/8" }),
    );

    await waitFor(() => {
      expect(within(dialog).queryByRole("group", { name: "Day" })).toBeNull();
    });
    expect(within(dialog).getByRole("alert")).toHaveTextContent(stale);
    expect(calls).toEqual([
      "26 2026-12-10 2026-12-08",
      "26 2026-12-11 2026-12-08",
    ]);
  });

  it("sends one move at a time: no drag and no Move action while a move is sent", async () => {
    const calls: string[] = [];
    let answer = (): void => undefined;
    const plans = plansWith(MOVE_PLANS);
    renderAt("/plan", {
      plans: {
        ...plans,
        move: (id, fromOn, on) => {
          calls.push(`${String(id)} ${on}`);
          return new Promise<Plans>((resolve) => {
            answer = () => {
              resolve(plans.move(id, fromOn, on));
            };
          });
        },
      },
      now: WEDNESDAY,
    });

    const week2 = await screen.findByRole("region", { name: "Week 2" });
    const days = within(week2).getAllByRole("listitem");
    const easy = dragged("Easy run Thu 12/10");
    dragStart(easy);
    fireEvent.drop(days[4] ?? week2);
    dragStart(easy);
    fireEvent.drop(days[6] ?? week2);

    expect(calls).toEqual(["26 2026-12-11"]);
    expect(easy).not.toHaveAttribute("draggable");
    answer();
    expect(await screen.findByRole("status")).toHaveTextContent(
      "Moved Easy run to Fri 12/11.",
    );
  });
});

describe("Plan build", () => {
  afterEach(() => {
    vi.useRealTimers();
  });

  function enterEvent(goal: string): void {
    const dialog = screen.getByRole("dialog", { name: "Add an event" });
    const field = (label: string) => within(dialog).getByLabelText(label);
    fireEvent.change(field("Name"), { target: { value: " Spring Half " } });
    fireEvent.change(field("Distance"), { target: { value: "Half marathon" } });
    fireEvent.change(field("Date"), { target: { value: "2027-03-20" } });
    fireEvent.change(field("Goal time"), { target: { value: goal } });
  }

  /** Add an event on the Plan page, and wait for the dialog of its build. */
  async function startBuild(): Promise<void> {
    fireEvent.click(
      await screen.findByRole("button", { name: "Add an event" }),
    );
    enterEvent("1:39:00");
    fireEvent.click(screen.getByRole("button", { name: "Build my plan" }));
    await screen.findByRole("dialog", { name: "Building your event plan" });
  }

  async function tick(): Promise<void> {
    await act(() => vi.advanceTimersByTimeAsync(2000));
  }

  it("follows a running build try by try, then shows the new plan", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    const failure = { guardrail: "long_run_share", detail: "Long.", week: 9 };
    let reads = 0;
    renderAt("/plan", {
      plans: plansWith(NO_PLANS, {
        get: () =>
          Promise.resolve(reads++ ? { active: null, pending: PLAN } : NO_PLANS),
      }),
      builds: buildsWith([
        buildOf(EVENT),
        buildOf(EVENT, { tries: [{ number: 1, failures: [failure] }] }),
        buildOf(EVENT, { state: "ready", planId: 3 }),
      ]),
    });

    expect(await screen.findByRole("status")).toHaveTextContent(
      "Building your plan · try 1 of 3",
    );
    await tick();
    expect(screen.getByRole("status")).toHaveTextContent("try 2 of 3");
    await tick();
    expect(
      await screen.findByText("New plan waiting for your approval"),
    ).toBeInTheDocument();
    expect(screen.queryByRole("status")).toBeNull();
  });

  it("adds an event and starts a build of its plan", async () => {
    const started: GoalEvent[] = [];
    renderAt("/plan", { builds: buildsWith([null], started) });

    fireEvent.click(
      await screen.findByRole("button", { name: "Add an event" }),
    );
    enterEvent("1:39:00");
    expect(screen.getByText("Goal pace 7:33 /mi")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Build my plan" }));

    const dialog = await screen.findByRole("dialog", {
      name: "Building your event plan",
    });
    expect(started).toEqual([EVENT]);
    expect(dialog).toHaveTextContent("Claude drafts a proposalTry 1 of 3");
    fireEvent.click(
      within(dialog).getByRole("button", { name: "Run in background" }),
    );
    expect(screen.queryByRole("dialog")).toBeNull();
    expect(screen.getByRole("status")).toHaveTextContent(
      "Building your plan · try 1 of 3",
    );
    expect(screen.queryByRole("button", { name: "Add an event" })).toBeNull();
  });

  it("shows the new plan in the build dialog, then the Plan page to approve it", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    const failure = { guardrail: "long_run_share", detail: "Long.", week: 9 };
    let reads = 0;
    renderAt("/plan", {
      plans: plansWith(NO_PLANS, {
        get: () =>
          Promise.resolve(reads++ ? { active: null, pending: PLAN } : NO_PLANS),
      }),
      builds: buildsWith([
        null,
        buildOf(EVENT, {
          state: "ready",
          planId: 3,
          tries: [{ number: 1, failures: [failure] }],
        }),
      ]),
    });
    await startBuild();

    await tick();
    const dialog = await screen.findByRole("dialog", {
      name: "New plan ready to review",
    });
    expect(dialog).toHaveTextContent("Try 1 failedLong.");
    expect(dialog).toHaveTextContent("Claude drafted a proposalTry 2 of 3");
    expect(
      await within(dialog).findByText(
        "16 weeks · 514 mi · peak 42 mi in week 12",
      ),
    ).toBeInTheDocument();
    fireEvent.click(
      within(dialog).getByRole("button", { name: "Review and approve" }),
    );
    expect(screen.queryByRole("dialog")).toBeNull();
    expect(
      screen.getByText("New plan waiting for your approval"),
    ).toBeInTheDocument();
  });

  it("rejects the new plan from the build dialog", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    const rejected: number[] = [];
    renderAt("/plan", {
      plans: plansWith(NO_PLANS, {
        reject: (id) => {
          rejected.push(id);
          return Promise.resolve(NO_PLANS);
        },
      }),
      builds: buildsWith([null, buildOf(EVENT, { state: "ready", planId: 3 })]),
    });
    await startBuild();
    await tick();

    const dialog = await screen.findByRole("dialog", {
      name: "New plan ready to review",
    });
    fireEvent.click(within(dialog).getByRole("button", { name: "Reject" }));

    await waitFor(() => {
      expect(screen.queryByRole("dialog")).toBeNull();
    });
    expect(rejected).toEqual([3]);
    expect(screen.getByText(/^No event plan yet/)).toBeInTheDocument();
  });

  it("shows a failed build on the first load, until the runner closes it", async () => {
    const failures = [{ guardrail: "taper", detail: "No taper.", week: 16 }];
    const tries = [1, 2, 3].map((number) => ({ number, failures }));
    renderAt("/plan", {
      builds: buildsWith([buildOf(EVENT, { state: "failed", tries })]),
    });

    const status = await screen.findByRole("region", { name: "Plan build" });
    expect(status).toHaveTextContent("No valid plan after 3 tries");
    fireEvent.click(
      within(status).getByRole("button", { name: "Show each try" }),
    );
    const dialog = screen.getByRole("dialog", {
      name: "No valid plan after 3 tries",
    });
    expect(within(dialog).getAllByText("No taper.")).toHaveLength(3);
    fireEvent.click(within(dialog).getByRole("button", { name: "Close" }));

    expect(screen.queryByRole("dialog")).toBeNull();
    expect(screen.queryByRole("region", { name: "Plan build" })).toBeNull();
    expect(screen.getByRole("button", { name: "Add an event" })).toBeEnabled();
  });

  it("titles the dialog with the build error, and closes it with Escape", async () => {
    const error = "Claude is not logged in.";
    renderAt("/plan", {
      builds: buildsWith([buildOf(EVENT, { state: "failed", error })]),
    });

    const status = await screen.findByRole("region", { name: "Plan build" });
    fireEvent.click(
      within(status).getByRole("button", { name: "Show each try" }),
    );
    expect(screen.getByRole("dialog", { name: error })).toBeInTheDocument();
    fireEvent.keyDown(document, { key: "Escape" });

    expect(screen.queryByRole("dialog")).toBeNull();
  });

  it("does not show a failed build older than the new plan", async () => {
    renderAt("/plan", {
      plans: plansWith({ active: null, pending: PLAN }),
      builds: buildsWith([
        buildOf(EVENT, { state: "failed", startedAt: "2026-11-29T15:00:00" }),
      ]),
    });

    expect(
      await screen.findByText("New plan waiting for your approval"),
    ).toBeInTheDocument();
    expect(screen.queryByRole("region", { name: "Plan build" })).toBeNull();
  });

  it("shows each failed try in the dialog, and tries again with the same event", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    const tries = [1, 2, 3].map((number) => ({
      number,
      failures: [
        {
          guardrail: "long_run_share",
          detail: `Long ${String(number)}.`,
          week: 9,
        },
        {
          guardrail: "proposal_shape",
          detail: `weeks.${String(number)}\n  Bad`,
          week: null,
        },
      ],
    }));
    const started: GoalEvent[] = [];
    const types: (string | null)[] = [];
    const planType = "higdon_half_intermediate_1";
    renderAt("/plan", {
      builds: buildsWith(
        [null, buildOf(EVENT, { state: "failed", tries, planType })],
        started,
        [],
        [],
        [],
        [],
        [],
        types,
      ),
    });
    await startBuild();
    await tick();

    const dialog = await screen.findByRole("dialog", {
      name: "No valid plan after 3 tries",
    });
    for (const number of ["1", "2", "3"]) {
      const row = within(dialog)
        .getAllByRole("listitem")
        .find((item) => item.textContent.startsWith(`Try ${number} failed`));
      expect(row).toHaveTextContent(`Long ${number}.`);
      expect(within(row ?? dialog).getByText(/Bad/).textContent).toBe(
        `weeks.${number}\n  Bad`,
      );
    }
    expect(dialog).toHaveTextContent("Your current plan is kept.");
    fireEvent.click(within(dialog).getByRole("button", { name: "Try again" }));

    expect(
      await screen.findByRole("dialog", { name: "Building your event plan" }),
    ).toBeInTheDocument();
    expect(started).toEqual([EVENT, EVENT]);
    // Try again builds the plan of the failed build's plan type.
    expect(types).toEqual([null, planType]);
  });

  /** The active event plan with City 10K, and nothing pending. */
  const TUNE_UP_PLANS: Plans = {
    active: {
      ...PLAN,
      state: "active",
      event: { ...EVENT, tuneUps: [CITY_10K] },
      approvedAt: "2026-11-29T17:00:00",
    },
    pending: null,
  };

  it("offers a tune-up race and a change of the event on the Plan page beside the active event plan alone", async () => {
    renderAt("/plan", { plans: plansWith(TUNE_UP_PLANS) });
    await screen.findByRole("button", { name: "Plan actions" });
    expect(planActions()).toEqual([
      "Edit event or goal",
      "Add tune-up race",
      "Log a race or time trial",
      "Change plan",
    ]);
    cleanup();

    const active = TUNE_UP_PLANS.active;
    const maintenance = active && {
      ...active,
      kind: "maintenance" as const,
      event: null,
    };
    const idle = buildsWith([null]);
    for (const [path, plans, builds] of [
      ["/plan", { active, pending: PLAN }, idle],
      ["/plan", { active: maintenance, pending: null }, idle],
      ["/plan", TUNE_UP_PLANS, buildsWith([buildOf(EVENT)])],
      ["/", TUNE_UP_PLANS, idle],
    ] as const) {
      renderAt(path, { plans: plansWith(plans), builds });
      await screen.findByRole("heading", {
        level: 1,
        name: /^(Spring Half|Maintenance plan)$/,
      });
      if (builds !== idle) await screen.findByRole("status");
      expect(planActions()).not.toContain("Add tune-up race");
      expect(planActions()).not.toContain("Edit event or goal");
      cleanup();
    }
  });

  it("opens the plan's ⋯ menu from the keyboard, closes it with Escape, and logs a result or asks from it", async () => {
    renderAt("/plan", {
      plans: plansWith(TUNE_UP_PLANS),
      paceZones: paceZonesWith(ZONES_10K),
    });
    const button = await screen.findByRole("button", { name: "Plan actions" });
    expect(button).toHaveAttribute("aria-haspopup", "menu");
    expect(button).toHaveAttribute("aria-expanded", "false");

    fireEvent.keyDown(button, { key: "ArrowDown" });
    const menu = screen.getByRole("menu", { name: "Plan actions" });
    expect(button).toHaveAttribute("aria-expanded", "true");
    const items = within(menu).getAllByRole("menuitem");
    expect(items[0]).toHaveFocus();
    fireEvent.keyDown(menu, { key: "ArrowUp" });
    expect(items[3]).toHaveFocus();
    fireEvent.keyDown(menu, { key: "ArrowDown" });
    expect(items[0]).toHaveFocus();
    fireEvent.keyDown(menu, { key: "Escape" });
    expect(screen.queryByRole("menu")).toBeNull();
    expect(button).toHaveFocus();

    await planAction("Log a race or time trial");
    expect(
      screen.getByRole("dialog", { name: "Log a race or time trial" }),
    ).toBeInTheDocument();
    fireEvent.keyDown(document, { key: "Escape" });
    fireEvent.click(
      screen.getByRole("button", { name: "Ask for an adjustment" }),
    );
    expect(screen.getByLabelText("What should change?")).toHaveValue("");
  });

  it("adds a tune-up race with no goal time, saves it with the races of the plan and shows the rebuild", async () => {
    const saved: TuneUpRace[][] = [];
    renderAt("/plan", {
      plans: plansWith(TUNE_UP_PLANS),
      builds: buildsWith([null], [], [], saved),
    });

    await planAction("Add tune-up race");
    const dialog = screen.getByRole("dialog", { name: "Add a tune-up race" });
    expect(within(dialog).queryByLabelText("Goal time")).toBeNull();
    expect(dialog).toHaveTextContent(
      "The plan holds the tune-up race as a fixed session",
    );
    const save = within(dialog).getByRole("button", {
      name: "Save and rebuild",
    });
    const field = (label: string) => within(dialog).getByLabelText(label);
    fireEvent.change(field("Name"), { target: { value: " Parkrun " } });
    fireEvent.change(field("Distance"), { target: { value: "5K" } });
    expect(save).toBeDisabled();
    fireEvent.change(field("Date"), { target: { value: "2026-12-12" } });
    fireEvent.click(save);

    expect(
      await screen.findByRole("dialog", { name: "Building your event plan" }),
    ).toBeInTheDocument();
    expect(saved).toEqual([
      [CITY_10K, { name: "Parkrun", distanceM: 5000, runOn: "2026-12-12" }],
    ]);
  });

  it("keeps the tune-up race form open with the reason when the rebuild cannot start", async () => {
    const reason =
      "A new plan waits for your approval. Approve or reject it first.";
    renderAt("/plan", {
      plans: plansWith(TUNE_UP_PLANS),
      builds: {
        ...buildsWith([null]),
        saveTuneUps: () => Promise.reject(new PlansError(reason)),
      },
    });

    await planAction("Add tune-up race");
    const dialog = screen.getByRole("dialog", { name: "Add a tune-up race" });
    const field = (label: string) => within(dialog).getByLabelText(label);
    fireEvent.change(field("Name"), { target: { value: "Parkrun" } });
    fireEvent.change(field("Distance"), { target: { value: "5K" } });
    fireEvent.change(field("Date"), { target: { value: "2026-12-12" } });
    fireEvent.click(
      within(dialog).getByRole("button", { name: "Save and rebuild" }),
    );

    expect(await within(dialog).findByRole("alert")).toHaveTextContent(reason);
    expect(
      screen.getByRole("region", { name: "Skeleton" }),
    ).toBeInTheDocument();
    fireEvent.click(within(dialog).getByRole("button", { name: "Cancel" }));
    expect(screen.queryByRole("dialog")).toBeNull();
  });

  it("tries a failed build again: the same tune-up races or the changed event beside an event plan, a new event beside maintenance, and the target", async () => {
    // The active plan has City 10K. One failed build added a parkrun, four changed the goal, the
    // name, the distance or the date, and one removed the event. Beside an active maintenance
    // plan, the failed build was a new goal event, which starts again as one.
    const parkrun = { name: "Parkrun", distanceM: 5000, runOn: "2026-12-12" };
    const error = "Claude is not logged in.";
    const failed = buildOf(EVENT, {
      state: "failed",
      event: { ...EVENT, tuneUps: [CITY_10K, parkrun] },
      error,
    });
    const editOf = (event: GoalEvent) =>
      buildOf(event, {
        state: "failed",
        event: { ...event, tuneUps: [CITY_10K] },
        error,
      });
    const goal = { ...EVENT, goalS: 6120 };
    const name = { ...EVENT, name: "City Half" };
    const distance = { ...EVENT, distanceM: 42_195 };
    const date = { ...EVENT, runOn: "2027-04-04" };
    const removal = maintenanceBuild({ state: "failed", error });
    const active = TUNE_UP_PLANS.active;
    const maintenance = active && {
      ...active,
      kind: "maintenance" as const,
      event: null,
    };
    const none = {
      saved: [],
      started: [],
      changed: [],
      targets: [],
      removed: [],
    };
    for (const [plans, build, sent] of [
      [TUNE_UP_PLANS, failed, { ...none, saved: [[CITY_10K, parkrun]] }],
      [TUNE_UP_PLANS, editOf(goal), { ...none, changed: [goal] }],
      [TUNE_UP_PLANS, editOf(name), { ...none, changed: [name] }],
      [TUNE_UP_PLANS, editOf(distance), { ...none, changed: [distance] }],
      [TUNE_UP_PLANS, editOf(date), { ...none, changed: [date] }],
      [TUNE_UP_PLANS, removal, { ...none, targets: [20 * METERS_PER_MILE] }],
      [
        { active: maintenance, pending: null },
        failed,
        { ...none, started: [EVENT] },
      ],
    ] as const) {
      const calls = {
        saved: [] as TuneUpRace[][],
        started: [] as GoalEvent[],
        changed: [] as GoalEvent[],
        targets: [] as number[],
        removed: [] as number[],
      };
      renderAt("/plan", {
        plans: plansWith(plans),
        builds: buildsWith(
          [build],
          calls.started,
          calls.targets,
          calls.saved,
          calls.changed,
          calls.removed,
        ),
      });

      const status = await screen.findByRole("region", { name: "Plan build" });
      fireEvent.click(
        within(status).getByRole("button", { name: "Show each try" }),
      );
      const dialog = screen.getByRole("dialog", { name: error });
      fireEvent.click(
        within(dialog).getByRole("button", { name: "Try again" }),
      );

      const kind = build === removal ? "maintenance" : "event";
      expect(
        await screen.findByRole("dialog", {
          name: `Building your ${kind} plan`,
        }),
      ).toBeInTheDocument();
      expect(calls).toEqual(sent);
      cleanup();
    }
  });

  it("warns about a goal faster than the predicted range, and uses a goal in it or keeps the goal", async () => {
    const started: GoalEvent[] = [];
    renderAt("/plan", {
      builds: buildsWith([null], started),
      predictions: predictionsWith(PREDICTION),
    });
    fireEvent.click(
      await screen.findByRole("button", { name: "Add an event" }),
    );
    const dialog = screen.getByRole("dialog", { name: "Add an event" });
    const goal = within(dialog).getByLabelText("Goal time");
    const build = within(dialog).getByRole("button", { name: "Build my plan" });

    enterEvent("1:32:00");
    const warning = await within(dialog).findByRole("alert");
    expect(warning).toHaveTextContent(
      "This goal looks unrealistic" +
        "From your 10K (44:10) and a longest run of 6.2 mi, the predicted range is " +
        "1:38:44–1:42:46. A 1:32:00 is 6:44 faster than that.",
    );
    expect(build).toBeDisabled();
    fireEvent.click(
      within(warning).getByRole("button", { name: "Use 1:39:00" }),
    );
    expect(goal).toHaveValue("1:39:00");
    expect(within(dialog).queryByRole("alert")).toBeNull();
    expect(build).toBeEnabled();
    for (const inside of ["1:40:00", "1:45:00"]) {
      fireEvent.change(goal, { target: { value: inside } });
      expect(within(dialog).queryByRole("alert")).toBeNull();
    }

    fireEvent.change(goal, { target: { value: "1:32:00" } });
    fireEvent.click(
      within(dialog).getByRole("button", {
        name: "Keep 1:32:00 and continue",
      }),
    );
    expect(
      await screen.findByRole("dialog", { name: "Building your event plan" }),
    ).toBeInTheDocument();
    expect(started).toEqual([{ ...EVENT, goalS: 5520 }]);
  });

  it("shows the range of the chosen distance alone, whatever answers last", async () => {
    const answers = new Map<number, (prediction: Prediction) => void>();
    renderAt("/plan", {
      predictions: {
        get: (distanceM) =>
          new Promise((resolve) => answers.set(distanceM, resolve)),
      },
    });
    fireEvent.click(
      await screen.findByRole("button", { name: "Add an event" }),
    );
    const dialog = screen.getByRole("dialog", { name: "Add an event" });

    enterEvent("35:00");
    fireEvent.change(within(dialog).getByLabelText("Distance"), {
      target: { value: "10K" },
    });
    const ten = { ...PREDICTION, distanceM: 10_000, fastS: 2438, slowS: 2538 };
    await act(async () => {
      answers.get(10_000)?.(ten);
      await Promise.resolve();
      answers.get(21_097.5)?.(PREDICTION);
    });

    expect(within(dialog).getByRole("alert")).toHaveTextContent(
      "the predicted range is 40:38–42:18",
    );
  });

  it("keeps the form open while a build starts, and shows why it failed", async () => {
    let fail: (error: Error) => void = () => undefined;
    renderAt("/plan", {
      builds: {
        ...buildsWith([null]),
        start: () =>
          new Promise((_, reject) => {
            fail = reject;
          }),
      },
    });
    fireEvent.click(
      await screen.findByRole("button", { name: "Add an event" }),
    );
    enterEvent("1:39:00");
    fireEvent.click(screen.getByRole("button", { name: "Build my plan" }));

    fireEvent.keyDown(document, { key: "Escape" });
    fireEvent.click(screen.getByRole("button", { name: "Cancel" }));
    const dialog = screen.getByRole("dialog", { name: "Add an event" });
    act(() => {
      fail(new PlansError("A plan build is already running."));
    });
    expect(await within(dialog).findByRole("alert")).toHaveTextContent(
      "A plan build is already running.",
    );
  });

  it("keeps the form open with the reason when a build cannot start", async () => {
    const reason = "Log a race or time trial before you build a plan.";
    renderAt("/plan", {
      builds: {
        ...buildsWith([null]),
        start: () => Promise.reject(new PlansError(reason)),
      },
    });

    fireEvent.click(
      await screen.findByRole("button", { name: "Add an event" }),
    );
    enterEvent("1:39:00");
    fireEvent.click(screen.getByRole("button", { name: "Build my plan" }));

    const dialog = screen.getByRole("dialog", { name: "Add an event" });
    expect(await within(dialog).findByRole("alert")).toHaveTextContent(reason);
  });

  it("shows each failure of the last try, on as many lines as it has", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    const detail = "weeks.3.volume\n  Input should be greater than 0";
    const failures = [{ guardrail: "proposal_shape", detail, week: null }];
    renderAt("/plan", {
      builds: buildsWith([
        buildOf(EVENT),
        buildOf(EVENT, { state: "failed", tries: [{ number: 3, failures }] }),
      ]),
    });

    expect(await screen.findByRole("status")).toHaveTextContent("try 1 of 3");
    await tick();
    const status = screen.getByRole("region", { name: "Plan build" });
    expect(status).toHaveTextContent("No valid plan after 3 tries");
    expect(within(status).getByText(/weeks\.3\.volume/).textContent).toBe(
      detail,
    );
    expect(screen.getByRole("button", { name: "Add an event" })).toBeEnabled();
  });
});

describe("Maintenance plan", () => {
  afterEach(() => {
    vi.useRealTimers();
  });

  /** The ISO date of a day of week `index` (0 is the first) of a plan from Mon Nov 30. */
  const day = (index: number, offset: number) =>
    isoDate(new Date(2026, 10, 30 + 7 * index + offset));

  /** A maintenance plan of 4 weeks at 20 miles, with no event and full sessions in each week. */
  const MAINTENANCE: Plan = {
    ...PLAN,
    kind: "maintenance",
    state: "active",
    event: null,
    weeklyTargetM: 20 * METERS_PER_MILE,
    detailThrough: 4,
    weeks: PLAN.weeks.slice(0, 4).map((week) => ({ ...week, phase: "base" })),
    sessions: [0, 1, 2, 3].flatMap((index) => [
      run(day(index, 1), "easy", 5, "easy"),
      run(day(index, 2), "threshold", 4, "threshold", "Strides"),
      run(day(index, 3), "easy", 4, "easy"),
      run(day(index, 5), "long", 7, "easy"),
    ]),
    lifts: [0, 1, 2, 3].flatMap((index) =>
      LIFTS.map((lift, n) => ({
        ...lift,
        id: 20 + 2 * index + n,
        on: day(index, 1 + 2 * n),
      })),
    ),
    approvedAt: "2026-11-29T17:00:00",
  };

  it("says which weeks Sunday's weekly review adds and drops, from week 2 on", async () => {
    renderAt("/plan", {
      plans: plansWith({ active: MAINTENANCE, pending: null }),
      now: new Date(2026, 11, 9, 12),
    });

    expect(
      await screen.findByText(
        "Sunday's weekly review adds the week of Dec 28 and drops the week of Nov 30.",
      ),
    ).toBeInTheDocument();
  });

  it("says nothing of the weekly review in week 1 of a maintenance plan", async () => {
    renderAt("/plan", {
      plans: plansWith({ active: MAINTENANCE, pending: null }),
      now: new Date(2026, 11, 2, 12),
    });

    await screen.findByText("No event · rolls forward one week at a time");
    expect(screen.queryByText(/weekly review adds/)).toBeNull();
  });

  it.each(["/", "/plan"])(
    "shows an active maintenance plan at %s with its weekly target, and no goal, weeks to go or skeleton",
    async (path) => {
      renderAt(path, {
        plans: plansWith({ active: MAINTENANCE, pending: null }),
        builds: buildsWith([maintenanceBuild({ state: "ready", planId: 3 })]),
        predictions: predictionsWith(PREDICTION),
      });

      expect(
        await screen.findByRole("heading", {
          level: 1,
          name: "Maintenance plan",
        }),
      ).toBeInTheDocument();
      expect(screen.getByText("Weekly target").parentElement).toHaveTextContent(
        "Weekly target20 mi/week Change",
      );
      expect(screen.getByRole("link", { name: "Change" })).toHaveAttribute(
        "href",
        "/settings",
      );
      expect(screen.getByText("Starts").parentElement).toHaveTextContent(
        "StartsNov 30, 2026",
      );
      for (const text of [
        "Goal",
        "Predicted",
        "Event",
        "To go",
        /weeks? to go/i,
      ]) {
        expect(screen.queryByText(text)).toBeNull();
      }
      expect(screen.queryByRole("region", { name: "Skeleton" })).toBeNull();
      expect(
        screen.queryByRole("region", { name: "Skeleton by week" }),
      ).toBeNull();
      expect(screen.queryByRole("img", { name: /^Weekly miles/ })).toBeNull();
      expect(
        screen.queryByRole("region", { name: "Tune-up races" }),
      ).toBeNull();
      const offer = screen.getByRole("region", { name: "Add an event" });
      expect(offer).toHaveTextContent("Training for something?");
      expect(await within(offer).findByText("25 mi/wk")).toBeInTheDocument();
      expect(offer).toHaveTextContent(
        "Volume25 mi/wkLong run9 miT pace7:08 /miFrom your last 4 full weeks of runs.",
      );
    },
  );

  it("shows current fitness in kilometers from the baseline, and the reason when it cannot load", async () => {
    const fitness = () =>
      Promise.resolve({ ...FITNESS, source: "baseline" as const });
    renderAt("/plan", {
      plans: plansWith({ active: MAINTENANCE, pending: null }, { fitness }),
      settings: settingsWith({ distance: "km", weight: "kg" }),
    });
    const offer = await screen.findByRole("region", { name: "Add an event" });
    expect(await within(offer).findByText("40 km/wk")).toBeInTheDocument();
    expect(offer).toHaveTextContent(
      "Volume40 km/wkLong run14 kmT pace4:26 /kmFrom your baseline, as there are too few recent runs.",
    );
    cleanup();

    const reason = "Log a race or time trial first: there are no pace zones.";
    renderAt("/", {
      plans: plansWith(
        { active: MAINTENANCE, pending: null },
        { fitness: () => Promise.reject(new PlansError(reason)) },
      ),
    });
    const failed = await screen.findByRole("region", { name: "Add an event" });
    expect(await within(failed).findByText(reason)).toBeInTheDocument();
    expect(failed).not.toHaveTextContent("Volume");
    fireEvent.click(
      within(failed).getByRole("button", { name: "Add an event" }),
    );
    expect(
      screen.getByRole("dialog", { name: "Add an event" }),
    ).toHaveTextContent(
      "Claude drafts the plan from your baseline and pace zones",
    );
  });

  it("shows all 4 weeks with full sessions, and the guardrails of a maintenance plan", async () => {
    renderAt("/plan", {
      plans: plansWith({ active: MAINTENANCE, pending: null }),
    });

    expect(
      await screen.findByText("No event · rolls forward one week at a time"),
    ).toBeInTheDocument();
    const detail = screen.getByRole("region", { name: "Detail window" });
    expect(detail).toHaveTextContent(/^4 weeks · all full sessions/);
    const weeks = within(detail).getAllByRole("region");
    expect(weeks.map((week) => week.getAttribute("aria-label"))).toEqual([
      "Week 1",
      "Week 2",
      "Week 3",
      "Week 4",
    ]);
    for (const week of weeks) {
      expect(week).toHaveTextContent(/^Week \d20\.0 mi/);
      const tags = [...week.querySelectorAll(".session__tag")].map(
        (tag) => tag.textContent,
      );
      expect(tags.sort()).toEqual([
        "EASY",
        "EASY",
        "LIFT",
        "LIFT",
        "LONG",
        "T",
      ]);
    }

    const card = screen.getByRole("region", { name: "Guardrails" });
    expect(await within(card).findAllByRole("listitem")).toHaveLength(14);
    expect(card).toHaveTextContent(
      "Weekly volume target90% of each week's aim to 110% of the target",
    );
    expect(card).toHaveTextContent(
      "Long runone each week, on the long run day",
    );
    expect(card).toHaveTextContent(
      "Light quality sessionone threshold run each week · ≤ 20% of the week",
    );
    expect(card).toHaveTextContent(
      "Lifting sessions each week2, or one on each lifting day when there are fewer",
    );
    expect(card).toHaveTextContent("Long run share of weekmax 33%Hard days");
    expect(card).not.toHaveTextContent("Taper");
    expect(card).not.toHaveTextContent("Lifting load");
    expect(card).not.toHaveTextContent("event week");
    expect(card).not.toHaveTextContent("Start volume");
    expect(card).not.toHaveTextContent("Tune-up race");
    expect(card).toHaveTextContent("Lifting session length");
  });

  it("shows today's session, the week and its total on Today, with no phase", async () => {
    renderAt("/", {
      plans: plansWith({ active: MAINTENANCE, pending: null }),
      now: new Date(2026, 11, 2, 7),
    });

    expect(
      await screen.findByText(
        "Wednesday, Dec 2 · Maintenance plan · week 1 of 4",
      ),
    ).toBeInTheDocument();
    expect(
      screen.getByRole("region", { name: "Today's session" }),
    ).toHaveTextContent("Strides");
    expect(screen.getByRole("region", { name: "This week" })).toHaveTextContent(
      "/ 20.0",
    );
    expect(screen.getByText("Started").parentElement).toHaveTextContent(
      "StartedNov 30, 2026",
    );
  });

  it.each(["/", "/plan"])(
    "adds an event from the maintenance plan at %s",
    async (path) => {
      renderAt(path, {
        plans: plansWith({ active: MAINTENANCE, pending: null }),
      });
      const card = await screen.findByRole("region", { name: "Add an event" });

      await within(card).findByText("25 mi/wk");
      fireEvent.click(
        within(card).getByRole("button", { name: "Add an event" }),
      );

      expect(
        screen.getByRole("dialog", { name: "Add an event" }),
      ).toHaveTextContent(
        "The event plan starts from your current fitness (25 mi/week, long run 9 mi). The maintenance plan stays active until you approve the new plan.",
      );
    },
  );

  it.each(["/", "/plan"])(
    "offers no event at %s while a build runs or a new plan waits",
    async (path) => {
      renderAt(path, {
        plans: plansWith({ active: MAINTENANCE, pending: null }),
        builds: buildsWith([maintenanceBuild()]),
      });
      await screen.findByRole("heading", {
        level: 1,
        name: "Maintenance plan",
      });
      await waitFor(() => {
        expect(
          screen.queryByRole("region", { name: "Add an event" }),
        ).toBeNull();
      });
      cleanup();

      const pending = { ...MAINTENANCE, id: 4, state: "pending" as const };
      renderAt(path, { plans: plansWith({ active: MAINTENANCE, pending }) });
      await screen.findByRole("heading", {
        level: 1,
        name: "Maintenance plan",
      });
      expect(screen.queryByRole("region", { name: "Add an event" })).toBeNull();
    },
  );

  it("shows a new event plan beside the active maintenance plan, which Today keeps until approval", async () => {
    const plans = plansWith({
      active: MAINTENANCE,
      pending: { ...PLAN, id: 4 },
    });
    renderAt("/", { plans, now: new Date(2026, 11, 2, 7) });
    expect(
      await screen.findByText(/Maintenance plan · week 1 of 4/),
    ).toBeInTheDocument();
    expect(
      screen.getByRole("region", { name: "Today's session" }),
    ).toHaveTextContent("Strides");
    expect(
      screen.getByRole("link", { name: "Review the plan" }),
    ).toBeInTheDocument();
    cleanup();

    renderAt("/plan", { plans });
    const banner = await screen.findByRole("region", { name: "New plan" });
    expect(banner).toHaveTextContent(
      "New event plan waiting for your approvalIt passed the guardrails. Your maintenance plan stays active until you approve this one.",
    );
    expect(
      screen.getByRole("heading", { level: 1, name: "Spring Half" }),
    ).toBeInTheDocument();

    fireEvent.click(
      within(banner).getByRole("button", { name: "Show the active plan" }),
    );
    expect(
      screen.getByRole("heading", { level: 1, name: "Maintenance plan" }),
    ).toBeInTheDocument();
    expect(screen.queryByRole("region", { name: "Add an event" })).toBeNull();
    fireEvent.click(
      within(banner).getByRole("button", { name: "Show the new plan" }),
    );
    expect(
      screen.getByRole("heading", { level: 1, name: "Spring Half" }),
    ).toBeInTheDocument();

    fireEvent.click(
      within(banner).getByRole("button", { name: "Show the active plan" }),
    );
    fireEvent.click(within(banner).getByRole("button", { name: "Approve" }));
    expect(
      await screen.findByRole("heading", { level: 1, name: "Spring Half" }),
    ).toBeInTheDocument();
    expect(screen.queryByRole("region", { name: "New plan" })).toBeNull();
    expect(screen.queryByText("Maintenance plan")).toBeNull();
  });

  it("loads the plans again on Today when a build is ready, and points to the plan that waits", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    let reads = 0;
    const pending = { ...MAINTENANCE, id: 4, state: "pending" as const };
    renderAt("/", {
      plans: plansWith(NO_PLANS, {
        get: () =>
          Promise.resolve({
            active: MAINTENANCE,
            pending: reads++ ? pending : null,
          }),
      }),
      builds: buildsWith([
        maintenanceBuild(),
        maintenanceBuild({ state: "ready", planId: 4 }),
      ]),
      now: new Date(2026, 11, 2, 7),
    });
    await screen.findByText(/Maintenance plan · week 1 of 4/);

    await act(() => vi.advanceTimersByTimeAsync(2000));

    expect(
      await screen.findByRole("link", { name: "Review the plan" }),
    ).toBeInTheDocument();
    expect(screen.queryByRole("region", { name: "Add an event" })).toBeNull();
  });

  it("follows a running maintenance build, then shows its 4 weeks to review beside the event plan it replaces", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    let reads = 0;
    const pending = { ...MAINTENANCE, state: "pending" as const };
    renderAt("/plan", {
      plans: plansWith(NO_PLANS, {
        get: () =>
          Promise.resolve(
            reads++ ? { active: PLAN_PLANS.active, pending } : NO_PLANS,
          ),
      }),
      builds: buildsWith([
        maintenanceBuild(),
        maintenanceBuild({ state: "ready", planId: 3 }),
      ]),
    });
    expect(await screen.findByRole("status")).toHaveTextContent(
      "Building your plan · try 1 of 3",
    );
    fireEvent.click(screen.getByRole("button", { name: "Show each try" }));
    const running = screen.getByRole("dialog", {
      name: "Building your maintenance plan",
    });
    expect(running).toHaveTextContent("Maintenance plan");

    await act(() => vi.advanceTimersByTimeAsync(2000));

    const ready = await screen.findByRole("dialog", {
      name: "New plan ready to review",
    });
    expect(ready).toHaveTextContent("Review the 4 weeks of sessions");
    expect(
      await within(ready).findByText(
        /^4 weeks · \d+ mi · peak \d+ mi in week \d$/,
      ),
    ).toBeInTheDocument();
    fireEvent.click(
      within(ready).getByRole("button", { name: "Review and approve" }),
    );
    expect(screen.getByRole("region", { name: "New plan" })).toHaveTextContent(
      "New maintenance plan waiting for your approvalIt passed the guardrails. Your event plan stays active until you approve this one.",
    );
    expect(
      screen.getByText("New maintenance plan · no event"),
    ).toBeInTheDocument();
  });

  it("shows the failures of a maintenance build, and tries again with the same target", async () => {
    const failure = {
      guardrail: "weekly_target",
      detail: "Week 4 is 15 mi, under its aim.",
      week: 4,
    };
    const targets: number[] = [];
    renderAt("/plan", {
      builds: buildsWith(
        [
          maintenanceBuild({
            state: "failed",
            tries: [1, 2, 3].map((number) => ({ number, failures: [failure] })),
          }),
        ],
        [],
        targets,
      ),
    });
    const row = await screen.findByRole("region", { name: "Plan build" });
    expect(row).toHaveTextContent("No valid plan after 3 tries");
    expect(row).toHaveTextContent(failure.detail);
    fireEvent.click(screen.getByRole("button", { name: "Show each try" }));
    const dialog = screen.getByRole("dialog", {
      name: "No valid plan after 3 tries",
    });
    expect(dialog).toHaveTextContent("Try 3 failedWeek 4 is 15 mi");
    expect(dialog).toHaveTextContent("the same weekly volume target");

    fireEvent.click(within(dialog).getByRole("button", { name: "Try again" }));

    expect(
      await screen.findByRole("dialog", {
        name: "Building your maintenance plan",
      }),
    ).toBeInTheDocument();
    expect(targets).toEqual([20 * METERS_PER_MILE]);
  });

  it("tries a failed replan again from today, and shows its first day on the new plan", async () => {
    const replans: PlanBuild[] = [];
    const failed = buildOf(EVENT, {
      state: "failed",
      tries: [1, 2, 3].map((number) => ({
        number,
        failures: [{ guardrail: "start_volume", detail: "Low.", week: 1 }],
      })),
      reason: "template",
      replanFrom: "2026-11-30",
    });
    const builds = buildsWith([failed], [], [], [], [], [], replans);
    renderAt("/plan", { builds });
    fireEvent.click(
      await screen.findByRole("button", { name: "Show each try" }),
    );
    const dialog = screen.getByRole("dialog", {
      name: "No valid plan after 3 tries",
    });

    fireEvent.click(within(dialog).getByRole("button", { name: "Try again" }));

    expect(
      await screen.findByRole("dialog", { name: "Building your event plan" }),
    ).toBeInTheDocument();
    expect(replans.map((build) => build.replanFrom)).toEqual(["2026-12-02"]);
    cleanup();

    const ready = buildOf(EVENT, {
      state: "ready",
      planId: PLAN.id,
      reason: "template",
      replanFrom: "2026-12-02",
    });
    renderAt("/plan", {
      plans: plansWith({ active: { ...PLAN, state: "active" }, pending: PLAN }),
      builds: buildsWith([ready]),
    });
    const banner = await screen.findByRole("region", { name: "New plan" });
    expect(
      await within(banner).findByText(
        "From Wed, Dec 2: the days before it stay as they are.",
      ),
    ).toBeInTheDocument();
  });
});

describe("Settings", () => {
  /** Pick the option with this text in the select with this label. */
  function choose(label: string, option: string): void {
    const select = screen.getByLabelText(label);
    const { value } = within(select).getByRole<HTMLOptionElement>("option", {
      name: option,
    });
    fireEvent.change(select, { target: { value } });
  }

  function garminRow(): HTMLElement {
    const title = screen.getByText("Garmin Connect · Personal API");
    const row = title.closest(".row");
    if (!(row instanceof HTMLElement)) throw new Error("No Garmin row.");
    return row;
  }

  function claudeRow(): HTMLElement {
    const row = screen.getByText("Claude · Agent SDK").closest(".row");
    if (!(row instanceof HTMLElement)) throw new Error("No Claude row.");
    return row;
  }

  it("shows the connected state and the expiry date", async () => {
    renderAt("/settings", { garmin: garminWith(connectedFor(309)) });

    expect(
      await screen.findByText("Connected · key expires Oct 3, 2027"),
    ).toBeInTheDocument();
    expect(within(garminRow()).getByText("Connected")).toBeInTheDocument();
    expect(garminRow()).not.toHaveClass("row--warn");
    expect(
      await screen.findByText(
        "CLI login · expires Dec 18, 2026 · 3 calls this week · uses your subscription limits",
      ),
    ).toBeInTheDocument();
    expect(within(claudeRow()).getByText("Logged in")).toBeInTheDocument();
  });

  it("marks the Claude row when the CLI is not logged in", async () => {
    renderAt("/settings", {
      claude: claudeWith({
        loggedIn: false,
        method: null,
        expiresAt: null,
        calls7Days: 0,
      }),
    });

    expect(await screen.findByText("claude auth login")).toBeInTheDocument();
    expect(within(claudeRow()).getByText("Not logged in")).toBeInTheDocument();
    expect(claudeRow()).toHaveClass("row--warn");
  });

  it("marks the Garmin row when the key expires soon", async () => {
    renderAt("/settings", { garmin: garminWith(connectedFor(3)) });

    await screen.findByText("Connected · key expires Oct 3, 2027");
    expect(garminRow()).toHaveClass("row--warn");
  });

  it("shows the saved units and weekly template, with its long run limits", async () => {
    renderAt("/settings", {
      settings: settingsWith(
        { distance: "km", weight: "kg" },
        {
          ...TEMPLATE,
          longRunDay: "sunday",
          maxSessionMin: 45,
          longRunShareMax: 0.45,
          longRunMaxM: 32_000,
        },
      ),
    });

    expect(await screen.findByLabelText("Kilometers")).toBeChecked();
    expect(screen.getByLabelText("Kilograms")).toBeChecked();
    expect(await screen.findByLabelText("Long run day")).toHaveValue("sunday");
    expect(screen.getByLabelText("Max weekday session")).toHaveValue("45");
    expect(screen.getByLabelText("Long run share")).toHaveDisplayValue(
      "up to 45% of the week",
    );
    expect(screen.getByLabelText("Longest long run")).toHaveDisplayValue(
      "32 km",
    );
    expect(
      within(screen.getByRole("group", { name: "Tue" })).getByLabelText("Lift"),
    ).toBeChecked();
  });

  it("saves a change, says the plan is replanned, and Activities uses the new units", async () => {
    const settings = settingsWith(undefined, undefined, undefined, "started");
    renderAt("/settings", { settings });

    fireEvent.click(await screen.findByLabelText("Kilometers"));
    fireEvent.click(
      within(await screen.findByRole("group", { name: "Mon" })).getByLabelText(
        "Run",
      ),
    );
    choose("Long run share", "up to 50% of the week");
    choose("Longest long run", "20 mi");
    choose("Max long run", "4 h");
    fireEvent.click(screen.getByRole("button", { name: "Save changes" }));

    expect(await screen.findByRole("status")).toHaveTextContent(
      "Saved. Claude replans your plan from today with the new weekly template. The new plan waits for your approval on the Plan page.",
    );
    await expect(settings.getUnits()).resolves.toEqual({
      distance: "km",
      weight: "lb",
    });
    await expect(settings.getWeeklyTemplate()).resolves.toEqual({
      ...TEMPLATE,
      runDays: [
        "monday",
        "tuesday",
        "wednesday",
        "thursday",
        "friday",
        "saturday",
        "sunday",
      ],
      maxLongRunMin: 240,
      longRunShareMax: 0.5,
      longRunMaxM: 20 * METERS_PER_MILE,
    });
    fireEvent.click(
      within(nav("Main")).getByRole("link", { name: "Activities" }),
    );
    expect(
      await screen.findByRole("region", { name: "Weekly kilometers" }),
    ).toBeInTheDocument();
  });

  it("shows the number of approved exercises and what each one needs", async () => {
    const settings = settingsWith();
    await settings.saveHomeGym({
      catalog: GEAR,
      gear: ["kettlebell"],
      customGear: [],
    });
    await settings.saveApprovedExercises(["goblet_squat", "dead_bug"]);
    renderAt("/settings", { settings });

    expect(
      await screen.findByRole("heading", {
        name: "Exercise list · 2 approved",
      }),
    ).toBeInTheDocument();
    const goblet = screen.getByLabelText("Goblet squat").closest("li");
    if (goblet === null) throw new Error("No row.");
    expect(goblet).toHaveTextContent("Dumbbells or Kettlebell");
    expect(screen.getByLabelText("Kettlebell swing")).not.toBeChecked();
    expect(screen.getByRole("button", { name: "Suggest more" })).toBeDisabled();
  });

  it("saves the home gym, the exercise list and the rest timers, then shows the new suggestions", async () => {
    const settings = settingsWith();
    renderAt("/settings", { settings });

    fireEvent.click(await screen.findByLabelText("Dead bug"));
    expect(
      screen.getByRole("heading", { name: "Exercise list · 2 approved" }),
    ).toBeInTheDocument();
    fireEvent.click(screen.getByLabelText("Flat bench"));
    const rest = screen.getByRole("region", {
      name: "Rest timer between sets",
    });
    expect(within(rest).getByLabelText("Core")).toHaveDisplayValue("1:00");
    fireEvent.change(within(rest).getByLabelText("Legs"), {
      target: { value: "90" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Save changes" }));

    expect(await screen.findByRole("status")).toHaveTextContent("Saved");
    expect(screen.getByLabelText("Copenhagen plank")).not.toBeChecked();
    expect(screen.getByLabelText("Dead bug")).not.toBeChecked();
    await expect(settings.getHomeGym()).resolves.toEqual({
      catalog: GEAR,
      gear: ["bench"],
      customGear: [],
    });
    await expect(settings.getRestTimers()).resolves.toEqual({
      legsS: 90,
      coreS: 60,
      upperS: 60,
    });
  });

  it("shows why a weekly template with no run day does not save", async () => {
    const settings = settingsWith();
    renderAt("/settings", { settings });

    for (const day of ["Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]) {
      const group = await screen.findByRole("group", { name: day });
      fireEvent.click(within(group).getByLabelText("Run"));
    }
    fireEvent.click(screen.getByLabelText("Kilometers"));
    fireEvent.click(screen.getByRole("button", { name: "Save changes" }));

    expect(
      await screen.findByText("Pick at least one run day."),
    ).toBeInTheDocument();
    expect(screen.queryByRole("status")).not.toBeInTheDocument();
    await expect(settings.getWeeklyTemplate()).resolves.toEqual(TEMPLATE);
    await expect(settings.getUnits()).resolves.toEqual({
      distance: "mi",
      weight: "lb",
    });
  });

  it("shows an error when the connection cannot be read", async () => {
    const garmin: GarminClient = {
      ...garminWith(NOT_CONNECTED),
      get: () => Promise.reject(new GarminError("Database unavailable")),
    };

    renderAt("/settings", { garmin });

    expect(await screen.findByRole("alert")).toHaveTextContent(
      "Database unavailable",
    );
  });

  /** Settings with the saved target of 20 miles, and the targets sent in `sent`. */
  function renderTarget(
    rebuild: RebuildOutcome,
    sent: number[] = [],
    units: Units = { distance: "mi", weight: "lb" },
  ) {
    const plans = plansWith(NO_PLANS, {
      target: () => Promise.resolve(20 * METERS_PER_MILE),
      changeTarget: (weeklyTargetM) => {
        sent.push(weeklyTargetM);
        const build = rebuild === "started" ? maintenanceBuild() : null;
        return Promise.resolve({ weeklyTargetM, rebuild, build });
      },
    });
    renderAt("/settings", { plans, settings: settingsWith(units) });
    const section = screen.getByRole("region", { name: "Maintenance plan" });
    return {
      section,
      save: () => within(section).getByRole("button", { name: "Save target" }),
    };
  }

  it("shows the weekly volume target, and saves only a changed target within its limits", async () => {
    const sent: number[] = [];
    const { section, save } = renderTarget("no_maintenance_plan", sent);
    const field = await within(section).findByLabelText(
      "Weekly volume target (mi)",
    );

    expect(field).toHaveValue(20);
    expect(save()).toBeDisabled();
    fireEvent.change(field, { target: { value: "3" } });
    expect(section).toHaveTextContent(
      "Enter a weekly volume target from 5 to 99 mi.",
    );
    expect(save()).toBeDisabled();
    fireEvent.change(field, { target: { value: "22" } });
    fireEvent.click(save());

    expect(await within(section).findByRole("status")).toHaveTextContent(
      "Saved. Your next maintenance plan holds this target.",
    );
    expect(sent).toEqual([22 * METERS_PER_MILE]);
    expect(save()).toBeDisabled();
    cleanup();

    renderTarget("no_maintenance_plan", sent, { distance: "km", weight: "kg" });
    expect(
      await screen.findByLabelText("Weekly volume target (km)"),
    ).toHaveValue(32);
  });

  it.each([
    [
      "started",
      "Saved. Claude rebuilds the weeks that have not started. The new plan waits for your approval on the Plan page. Open the Plan page",
    ],
    [
      "plan_pending",
      "Saved. A new plan already waits for your approval, so your maintenance plan keeps its target for now. Approve or reject the new plan on the Plan page. Open the Plan page",
    ],
    [
      "build_running",
      "Saved. A plan build runs now, so your maintenance plan keeps its target for now. Follow the build on the Plan page. Open the Plan page",
    ],
  ] as const)(
    "says what a target change did when the outcome is %s",
    async (rebuild, text) => {
      const { section, save } = renderTarget(rebuild);
      fireEvent.change(await within(section).findByLabelText(/^Weekly/), {
        target: { value: "22" },
      });
      fireEvent.click(save());

      const status = await within(section).findByRole("status");
      expect(status).toHaveTextContent(text);
      expect(
        within(status).getByRole("link", { name: "Open the Plan page" }),
      ).toHaveAttribute("href", "/plan");
    },
  );

  it("says nothing for an unchanged target, and shows why a target does not save", async () => {
    const { section, save } = renderTarget("unchanged");
    const field = await within(section).findByLabelText(/^Weekly/);
    fireEvent.change(field, { target: { value: "21" } });
    fireEvent.click(save());
    await waitFor(() => {
      expect(save()).toBeDisabled();
    });
    expect(within(section).queryByRole("status")).toBeNull();
    cleanup();

    const changeTarget = () =>
      Promise.reject(new PlansError("A plan build is already running."));
    renderAt("/settings", { plans: plansWith(NO_PLANS, { changeTarget }) });
    const empty = screen.getByRole("region", { name: "Maintenance plan" });
    fireEvent.change(await within(empty).findByLabelText(/^Weekly/), {
      target: { value: "25" },
    });
    fireEvent.click(within(empty).getByRole("button", { name: "Save target" }));
    expect(await within(empty).findByRole("alert")).toHaveTextContent(
      "A plan build is already running.",
    );
  });

  it("selects the recovery block length, saves it on change, and shows why it does not save", async () => {
    const sent: RecoveryLength[] = [];
    let finish = (): void => undefined;
    const settings = settingsWith();
    const saveRecoveryLength = settings.saveRecoveryLength;
    renderAt("/settings", {
      settings: {
        ...settings,
        saveRecoveryLength: (length) => {
          sent.push(length);
          if (length === "two_weeks") {
            return Promise.reject(new SettingsError("Database unavailable"));
          }
          return new Promise<RecoveryLength>((resolve) => {
            finish = () => {
              resolve(saveRecoveryLength(length));
            };
          });
        },
      },
    });
    const section = screen.getByRole("region", { name: "Maintenance plan" });
    const field = await within(section).findByLabelText(
      "Recovery block after an event",
    );

    expect(field).toHaveDisplayValue("By distance");
    expect(section).toHaveTextContent(
      "By distance: 1 week up to 10K, 2 weeks for longer events.",
    );
    fireEvent.change(field, { target: { value: "one_week" } });
    expect(field).toBeDisabled();
    finish();
    expect(await within(section).findByRole("status")).toHaveTextContent(
      "Saved",
    );
    expect(field).toBeEnabled();
    expect(field).toHaveDisplayValue("1 week");
    fireEvent.change(field, { target: { value: "two_weeks" } });
    expect(await within(section).findByRole("alert")).toHaveTextContent(
      "Database unavailable",
    );
    expect(field).toHaveDisplayValue("1 week");
    expect(within(section).queryByRole("status")).toBeNull();
    expect(sent).toEqual(["one_week", "two_weeks"]);
  });

  it("saves the day a Records page week starts on", async () => {
    const settings = settingsWith();
    renderAt("/settings", { settings });
    const section = screen.getByRole("region", { name: "Units" });
    const field = await within(section).findByLabelText("Week starts on");

    expect(field).toHaveDisplayValue("Monday");
    fireEvent.change(field, { target: { value: "sunday" } });

    expect(await within(section).findByRole("status")).toHaveTextContent(
      "Saved",
    );
    await expect(settings.getWeekStart()).resolves.toBe("sunday");
  });

  it("shows a failed read of the recovery block length, and the rest of Settings still works", async () => {
    renderAt("/settings", {
      settings: {
        ...settingsWith(),
        getRecoveryLength: () =>
          Promise.reject(new SettingsError("Database unavailable")),
      },
    });
    const section = screen.getByRole("region", { name: "Maintenance plan" });

    expect(await within(section).findByRole("alert")).toHaveTextContent(
      "Database unavailable",
    );
    expect(
      within(section).queryByRole("combobox", {
        name: "Recovery block after an event",
      }),
    ).toBeNull();
    expect(await screen.findByLabelText("Miles")).toBeInTheDocument();
    expect(
      await within(section).findByLabelText("Weekly volume target (mi)"),
    ).toBeInTheDocument();
  });
});

describe("Adjustments", () => {
  afterEach(() => {
    vi.useRealTimers();
  });

  const easy: ActivitySession = {
    id: null,
    on: "2026-12-03",
    kind: "run",
    runType: "easy",
    description: "",
    distanceM: 8046.72,
    state: "planned",
    manualLink: false,
  };
  const APPLIED: Adjustment = {
    id: 3,
    at: "2026-12-03T07:02:00Z",
    kind: "minor",
    trigger: "missed",
    triggerOn: "2026-12-02",
    triggerRunType: "threshold",
    facts: {
      plannedM: 8046.72,
      doneM: null,
      pace: null,
      heartRate: null,
      sessions: null,
      completed: null,
    },
    status: "applied",
    reason:
      "Moved Thursday's easy run to Friday after the missed threshold run.",
    tries: 1,
    sessionsChanged: 1,
    changes: [{ before: easy, after: { ...easy, on: "2026-12-04" } }],
    failures: [],
    weeks: [],
    rules: [],
    note: null,
    followsId: null,
    rejectNote: null,
    expiresOn: null,
    undoesId: null,
    undoable: false,
    disruption: null,
  };
  const FAILED: Adjustment = {
    ...APPLIED,
    id: 2,
    at: "2026-12-01T18:30:00Z",
    kind: null,
    trigger: "heart_rate",
    triggerOn: "2026-11-30",
    triggerRunType: "easy",
    facts: {
      plannedM: 8046.72,
      doneM: 8100,
      pace: null,
      heartRate: {
        averageBpm: 158,
        ceilingBpm: 151,
        overBpm: 7,
        limitBpm: 5,
        fired: true,
      },
      sessions: null,
      completed: null,
    },
    status: "failed",
    reason: "No valid adjustment after 3 tries.",
    tries: 3,
    sessionsChanged: 0,
    changes: [],
    failures: [
      {
        number: 1,
        failures: [
          {
            guardrail: "hard_days",
            detail: "Hard days on Dec 2 and 3.",
            week: 1,
          },
        ],
      },
    ],
  };
  const RUNNING: Adjustment = {
    ...FAILED,
    id: 4,
    at: "2026-12-04T06:00:00Z",
    trigger: "pace",
    facts: {
      plannedM: 8046.72,
      doneM: 8100,
      pace: {
        basis: "average",
        zone: "easy",
        paceSPerKm: 290,
        offSPerKm: 16.5,
        direction: "fast",
        limitSPerKm: 15,
        fired: true,
      },
      heartRate: null,
      sessions: null,
      completed: null,
    },
    status: "running",
    reason: "",
    tries: 0,
    failures: [],
  };

  const REJECTED: Adjustment = {
    ...RUNNING,
    id: 1,
    triggerRunType: "threshold",
    facts: {
      plannedM: 8046.72,
      doneM: 8046.72,
      pace: {
        basis: "reps",
        zone: "threshold",
        paceSPerKm: 290,
        offSPerKm: 16.5,
        direction: "slow",
        limitSPerKm: 10,
        fired: true,
      },
      heartRate: null,
      sessions: null,
      completed: null,
    },
    status: "rejected",
    reason: "You rejected the change.",
  };
  const SKIPPED: Adjustment = {
    ...APPLIED,
    id: 5,
    kind: null,
    trigger: "partial",
    facts: {
      plannedM: 8046.72,
      doneM: 4828.03,
      pace: null,
      heartRate: null,
      sessions: null,
      completed: null,
    },
    status: "skipped",
    reason: "No session can move to a later day of its week.",
    tries: 0,
    sessionsChanged: 0,
    changes: [],
  };

  const REQUEST: Adjustment = {
    ...APPLIED,
    id: 6,
    at: "2026-12-05T18:40:00Z",
    trigger: "request",
    triggerOn: "2026-12-05",
    triggerRunType: null,
    facts: null,
    note: "Swap Thursday and Friday",
  };
  const DISRUPTION: Adjustment = {
    ...REQUEST,
    id: 8,
    trigger: "disruption",
    triggerOn: "2026-12-07",
    note: null,
  };
  const NIGGLE: Adjustment = {
    ...DISRUPTION,
    id: 9,
    trigger: "niggle",
    triggerOn: "2026-12-08",
  };
  const CANCELLED: Adjustment = {
    ...REQUEST,
    id: 7,
    kind: null,
    status: "cancelled",
    reason: "You cancelled the request. Nothing changed.",
    sessionsChanged: 0,
    changes: [],
  };

  async function table(): Promise<HTMLElement> {
    const log = screen.getByRole("region", { name: "Adjustment log" });
    return within(log).findByRole("list", { name: "Adjustments" });
  }

  /** The rows of the log, in order. */
  function rows(table: HTMLElement): HTMLElement[] {
    return Array.from(table.children, (child) => {
      if (!(child instanceof HTMLElement)) throw new Error("Not an element.");
      return child;
    });
  }

  /** The one row whose text matches. */
  function row(table: HTMLElement, name: RegExp): HTMLElement {
    const found = rows(table).filter((item) => name.test(item.textContent));
    const [first] = found;
    if (first === undefined || found.length > 1)
      throw new Error(`${String(found.length)} rows match ${String(name)}.`);
    return first;
  }

  /** The trigger of each row, without its day. */
  async function triggers(): Promise<string[]> {
    return rows(await table()).map(
      (item) =>
        item
          .querySelector(".adjustment-row__trigger")
          ?.textContent.split(" · ")[0] ?? "",
    );
  }

  it("shows each adjustment with its trigger, change, reason and sessions", async () => {
    renderAt("/adjustments", {
      adjustments: logWith(RUNNING, APPLIED, FAILED),
    });

    const applied = row(await table(), /Missed threshold run/);
    expect(Array.from(applied.children, (part) => part.textContent)).toEqual([
      "MINOR" + "Dec 3 · 7:02 AM" + "Missed threshold run · Wed Dec 2",
      "Thu Dec 3 Easy run → Fri Dec 4" + "5.0 mi planned" + APPLIED.reason,
      "Applied" + "1 session",
    ]);
    expect(screen.getByText(/Claude calls this week/)).toHaveTextContent(
      "Claude calls this week: 3",
    );
    // A running adjustment has no result yet.
    const running = row(await table(), /Pace off target/);
    expect(running).toHaveTextContent(
      "Averaged 7:47/mi, 27 s/mi fast of the easy zone (limit 24 s/mi)",
    );
    expect(within(running).getByText("Running")).toBeInTheDocument();
    expect(within(running).getByText("No change")).toBeInTheDocument();
    expect(within(running).getByText("0 sessions")).toBeInTheDocument();
  });

  it("shows a failed adjustment with its tries and the guardrails each broke", async () => {
    renderAt("/adjustments", { adjustments: logWith(FAILED) });

    const failed = row(await table(), /Heart rate off target/);
    // With no kind, the row names none.
    expect(failed.firstElementChild?.textContent).toBe(
      "Dec 1 · 6:30 PM" + "Heart rate off target · Mon Nov 30",
    );
    expect(failed).toHaveTextContent(
      "Average heart rate 158 bpm, 7 over the top of zone 3 (151; limit 5)",
    );
    expect(within(failed).getByText("No change")).toBeInTheDocument();
    expect(within(failed).getByText("Failed")).toBeInTheDocument();
    const details = within(failed).getByText("Details").closest("details");
    if (details === null) throw new Error("No details.");
    expect(details).toHaveTextContent("3 calls to Claude.");
    expect(details).toHaveTextContent(
      "Try 1: hard days · week 1 · Hard days on Dec 2 and 3.",
    );
  });

  it("shows an adjustment with no change as No change, never Skipped, and a rejected one with what their triggers measured", async () => {
    renderAt("/adjustments", { adjustments: logWith(SKIPPED, REJECTED) });

    const skipped = row(await table(), /Partial threshold run/);
    expect(skipped).toHaveTextContent("3.0 of 5.0 mi");
    expect(skipped).toHaveTextContent(SKIPPED.reason);
    const status = skipped.lastElementChild;
    if (!(status instanceof HTMLElement)) throw new Error("No status.");
    expect(within(status).getByText("No change")).toHaveClass(
      "chip",
      "adjustment-chip--nochange",
    );
    expect(skipped).not.toHaveTextContent(/skipped/i);
    // Claude made no call for it, so it points to no other plan.
    expect(
      within(skipped).queryByRole("button", { name: "Change plan" }),
    ).toBeNull();
    const rejected = row(await table(), /Pace off target/);
    expect(rejected).toHaveTextContent(
      "The reps averaged 7:47/mi, 27 s/mi slow of the threshold zone (limit 16 s/mi)",
    );
    expect(within(rejected).getByText("Rejected")).toBeInTheDocument();
  });

  it("points a request that Claude answered with no change to Change plan", async () => {
    const reason =
      "Claude made no change: I cannot lengthen your long runs. To change the shape of the plan, for example longer long runs, use Change plan on the Plan page.";
    const NO_CHANGE: Adjustment = {
      ...REQUEST,
      kind: null,
      status: "skipped",
      reason,
      tries: 1,
      sessionsChanged: 0,
      changes: [],
      note: "Get my long run to 14 miles by the end of December",
    };
    const changes: PlanChange[] = [];
    const active: Plan = { ...PLAN, state: "active" };
    renderAt("/adjustments", {
      adjustments: logWith(NO_CHANGE),
      plans: plansWith({ active, pending: null }),
      builds: buildsWith([null], [], [], [], [], [], [], [], changes),
    });

    const answered = row(await table(), /Your request/);
    const change = await within(answered).findByRole("button", {
      name: "Change plan",
    });
    expect(answered.children[1]?.textContent).toBe(
      '"Get my long run to 14 miles by the end of December"' +
        "No change" +
        reason +
        "Change plan",
    );
    expect(within(answered).getAllByText("No change")[1]).toHaveClass(
      "adjustment-chip--nochange",
    );
    expect(answered).toHaveTextContent("0 sessions");
    fireEvent.click(change);
    const dialog = screen.getByRole("dialog", { name: "Change plan" });
    fireEvent.change(await within(dialog).findByLabelText("Longest long run"), {
      target: { value: "2" },
    });
    fireEvent.click(
      within(dialog).getByRole("button", { name: "Save and replan" }),
    );

    // The Plan page follows the build.
    await waitFor(() => {
      expect(
        screen.queryByRole("region", { name: "Adjustment log" }),
      ).not.toBeInTheDocument();
    });
    expect(changes).toHaveLength(1);
  });

  it("offers no Change plan while a new plan waits for approval", async () => {
    const NO_CHANGE: Adjustment = {
      ...REQUEST,
      kind: null,
      status: "skipped",
      reason: "Claude made no change: I cannot lengthen your long runs.",
      tries: 1,
      sessionsChanged: 0,
      changes: [],
    };
    const active: Plan = { ...PLAN, state: "active" };
    const get = vi.fn(() => Promise.resolve({ active, pending: PLAN }));
    renderAt("/adjustments", {
      adjustments: logWith(NO_CHANGE),
      plans: plansWith({ active, pending: PLAN }, { get }),
    });

    const answered = row(await table(), /Your request/);
    await waitFor(() => {
      expect(get).toHaveBeenCalled();
    });
    expect(
      within(answered).queryByRole("button", { name: "Change plan" }),
    ).toBeNull();
  });

  it("shows a request with its quoted text as the reason, and a cancelled one", async () => {
    renderAt("/adjustments", { adjustments: logWith(REQUEST, CANCELLED) });

    const [applied, cancelled] = rows(await table());
    if (applied === undefined || cancelled === undefined)
      throw new Error("No rows.");
    expect(applied.firstElementChild?.textContent).toBe(
      "MINOR" + "Dec 5 · 6:40 PM" + "Your request · Sat Dec 5",
    );
    // The request in quotes comes before the change and the reason.
    expect(applied.children[1]?.textContent).toBe(
      '"Swap Thursday and Friday"' +
        "Thu Dec 3 Easy run → Fri Dec 4" +
        APPLIED.reason,
    );
    expect(within(cancelled).getByText("Cancelled")).toBeInTheDocument();
    expect(cancelled).toHaveTextContent(CANCELLED.reason);
  });

  it("filters requests and disruptions, and keeps a cancelled request with the failed", async () => {
    renderAt("/adjustments", {
      adjustments: logWith(
        REQUEST,
        CANCELLED,
        RUNNING,
        APPLIED,
        DISRUPTION,
        NIGGLE,
      ),
    });
    const ids = triggers;
    await table();

    fireEvent.change(screen.getByLabelText("Trigger"), {
      target: { value: "request" },
    });
    expect(await ids()).toEqual(["Your request", "Your request"]);
    fireEvent.change(screen.getByLabelText("Trigger"), {
      target: { value: "disruption" },
    });
    // The filter keeps the rule changes of a niggle too.
    expect(await ids()).toEqual(["Disruption", "Niggle"]);
    expect(
      within(await table()).getByText("Disruption · Mon Dec 7"),
    ).toBeTruthy();
    expect(within(await table()).getByText("Niggle · Tue Dec 8")).toBeTruthy();
    fireEvent.change(screen.getByLabelText("Trigger"), {
      target: { value: "target" },
    });
    expect(await ids()).toEqual(["Pace off target"]);
    fireEvent.change(screen.getByLabelText("Trigger"), {
      target: { value: "any" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Rejected or failed" }));
    expect(await ids()).toEqual(["Your request"]);
    expect(within(await table()).getByText("Cancelled")).toBeInTheDocument();
  });

  it("filters by kind, status and trigger", async () => {
    renderAt("/adjustments", {
      adjustments: logWith(RUNNING, APPLIED, FAILED, REJECTED),
    });
    const names = triggers;
    await table();

    fireEvent.click(screen.getByRole("button", { name: "Rejected or failed" }));
    expect(await names()).toEqual(["Heart rate off target", "Pace off target"]);
    fireEvent.click(screen.getByRole("button", { name: "Minor" }));
    expect(await names()).toEqual(["Missed threshold run"]);
    fireEvent.click(screen.getByRole("button", { name: "All" }));
    fireEvent.change(screen.getByLabelText("Trigger"), {
      target: { value: "target" },
    });
    expect(await names()).toEqual([
      "Pace off target",
      "Heart rate off target",
      "Pace off target",
    ]);
    fireEvent.change(screen.getByLabelText("Trigger"), {
      target: { value: "session" },
    });
    expect(await names()).toEqual(["Missed threshold run"]);
    fireEvent.click(screen.getByRole("button", { name: "Rejected or failed" }));
    expect(
      screen.getByText("No adjustments match the filters."),
    ).toBeInTheDocument();
  });

  it("shows a waiting proposal above the log, with its changes day by day", async () => {
    renderAt("/adjustments", { waiting: waitingWith([WAITING]) });

    const card = await screen.findByRole("region", {
      name: "Adjustment waiting for approval",
    });
    expect(card).toHaveTextContent(
      "Major adjustment · waiting for you · since Dec 3",
    );
    expect(
      within(card).getByRole("heading", {
        name: "Partial long run · Wed Dec 2",
      }),
    ).toBeInTheDocument();
    expect(card).toHaveTextContent(WAITING.reason);
    for (const tile of [
      "Week 3 · 18.0 → 17.0 mi",
      "Long run · 9.9 → 8.9 mi",
      "Goal chance · unchanged",
    ]) {
      expect(within(card).getByText(tile)).toBeInTheDocument();
    }
    expect(card).toHaveTextContent(
      "Major: it changes weekly volume and changes the long run progression.",
    );
    const changes = within(card).getByRole("list", {
      name: "Changed sessions",
    });
    expect(
      within(changes)
        .getAllByRole("listitem")
        .map((item) => item.textContent),
    ).toEqual(["Sat Dec 19 Long run 9.9 → 8.9 mi"]);
    expect(card).toHaveTextContent("Decide before Sat Dec 19");
    expect(
      within(card)
        .getAllByRole("button")
        .map((button) => button.textContent),
    ).toEqual(["Approve", "Reject"]);
  });

  /** Open the dialog of the card's button "Approve" or "Reject". */
  async function openDecision(button: string): Promise<HTMLElement> {
    const card = await screen.findByRole("region", {
      name: "Adjustment waiting for approval",
    });
    fireEvent.click(within(card).getByRole("button", { name: button }));
    return screen.getByRole("dialog");
  }

  it("approves a proposal after showing what changes, and the log shows it approved", async () => {
    const approved: Adjustment = {
      ...WAITING,
      status: "approved",
      expiresOn: null,
    };
    const log = vi
      .fn<AdjustmentsClient>(logWith(approved))
      .mockImplementationOnce(logWith());
    const waiting = waitingWith([WAITING], []);
    renderAt("/adjustments", { adjustments: log, waiting });

    const dialog = await openDecision("Approve");
    expect(dialog).toHaveAccessibleName("Approve and apply this change?");
    expect(dialog).toHaveTextContent("Trigger: Partial long run · Wed Dec 2");
    for (const tile of [
      "Week 3 · 18.0 → 17.0 mi",
      "Long run · 9.9 → 8.9 mi",
      "Goal chance · unchanged",
    ]) {
      expect(within(dialog).getByText(tile)).toBeInTheDocument();
    }
    expect(
      within(within(dialog).getByRole("list", { name: "Changed sessions" }))
        .getAllByRole("listitem")
        .map((item) => item.textContent),
    ).toEqual(["Sat Dec 19 Long run 9.9 → 8.9 mi"]);
    expect(dialog).toHaveTextContent(
      "Adds no guardrail failure · goal chance unchanged · you can undo from the adjustment log.",
    );
    const apply = within(dialog).getByRole("button", {
      name: "Approve and apply",
    });
    fireEvent.click(apply);
    fireEvent.click(apply);

    expect(
      await screen.findByText("Approved: the plan has the changes."),
    ).toBeInTheDocument();
    expect(waiting.approved).toEqual([6]);
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    expect(
      screen.queryByRole("region", { name: "Adjustment waiting for approval" }),
    ).not.toBeInTheDocument();
    expect(row(await table(), /Partial long run/)).toHaveTextContent(
      "Approved",
    );
    expect(document.querySelector(".nav-badge")).toBeNull();
  });

  it("shows the backend's refusal of an approval, and the card goes with the refresh", async () => {
    const sentence = "The plan changed since the proposal. Nothing changed.";
    const waiting = {
      ...waitingWith([WAITING], []),
      approve: () => Promise.reject(new DecisionError(sentence)),
    };
    renderAt("/adjustments", { waiting });

    const dialog = await openDecision("Approve");
    const apply = within(dialog).getByRole("button", {
      name: "Approve and apply",
    });
    fireEvent.click(apply);

    expect(await within(dialog).findByRole("alert")).toHaveTextContent(
      sentence,
    );
    await waitFor(() => {
      expect(
        screen.queryByRole("region", {
          name: "Adjustment waiting for approval",
        }),
      ).not.toBeInTheDocument();
    });
    expect(apply).toBeDisabled();
    expect(screen.queryByText(/Approved/)).not.toBeInTheDocument();
    fireEvent.click(within(dialog).getByRole("button", { name: "Cancel" }));
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
  });

  it("lets the runner approve again after an outage, while the proposal still waits", async () => {
    const outage = "The backend is not reachable.";
    const approve = vi
      .fn<WaitingClient["approve"]>()
      .mockRejectedValueOnce(new DecisionError(outage))
      .mockResolvedValue({ ...WAITING, status: "approved" });
    renderAt("/adjustments", {
      waiting: { ...waitingWith([WAITING], [WAITING], []), approve },
    });

    const dialog = await openDecision("Approve");
    const apply = within(dialog).getByRole("button", {
      name: "Approve and apply",
    });
    fireEvent.click(apply);

    expect(await within(dialog).findByRole("alert")).toHaveTextContent(outage);
    await waitFor(() => {
      expect(apply).toBeEnabled();
    });
    fireEvent.click(apply);
    expect(await screen.findByText(/^Approved/)).toBeInTheDocument();
    expect(approve).toHaveBeenCalledTimes(2);
  });

  it("keeps the dialog open while it saves, and Cancel or Escape sends nothing", async () => {
    const approve = vi.fn(() => new Promise<Adjustment>(() => undefined));
    const waiting = { ...waitingWith([WAITING]), approve };
    renderAt("/adjustments", { waiting });

    fireEvent.click(
      within(await openDecision("Approve")).getByRole("button", {
        name: "Cancel",
      }),
    );
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    await openDecision("Reject");
    fireEvent.keyDown(document, { key: "Escape" });
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    expect(approve).not.toHaveBeenCalled();
    expect(waiting.rejected).toEqual([]);

    const dialog = await openDecision("Approve");
    fireEvent.click(
      within(dialog).getByRole("button", { name: "Approve and apply" }),
    );
    fireEvent.keyDown(document, { key: "Escape" });
    fireEvent.click(within(dialog).getByRole("button", { name: "Close" }));
    expect(dialog).toBeInTheDocument();
    expect(approve).toHaveBeenCalledTimes(1);
  });

  it("rejects a proposal with no note, and nothing else happens", async () => {
    const waiting = waitingWith([WAITING], []);
    renderAt("/adjustments", { waiting });

    const dialog = await openDecision("Reject");
    expect(dialog).toHaveAccessibleName("Reject this change?");
    const note = within(dialog).getByRole("textbox", {
      name: "Why? (optional, sent with a new request)",
    });
    expect(note).toHaveFocus();
    expect(
      within(dialog).getByRole("checkbox", {
        name: "Ask Claude for a new proposal with my note",
      }),
    ).toBeDisabled();
    const reject = within(dialog).getByRole("button", { name: "Reject" });
    fireEvent.click(reject);
    fireEvent.click(reject);

    expect(
      await screen.findByText("Rejected: the plan stays as it was."),
    ).toBeInTheDocument();
    expect(waiting.rejected).toEqual([[6, null]]);
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
  });

  it("rejects a proposal with a note, and the new proposal shows on a later refresh", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    const typed = "<b>Keep</b> the long run";
    const answer: Adjustment = {
      ...WAITING,
      id: 9,
      at: "2026-12-04T07:02:00Z",
      note: typed,
      followsId: 6,
    };
    const waiting = waitingWith([WAITING], [], [answer]);
    renderAt("/adjustments", { waiting });

    const dialog = await openDecision("Reject");
    const note = within(dialog).getByRole("textbox", { name: /Why\?/ });
    expect(note).toHaveAttribute("maxlength", "300");
    fireEvent.change(note, { target: { value: typed } });
    expect(dialog).toHaveTextContent("24 of 300 characters");
    const ask = within(dialog).getByRole("checkbox", {
      name: "Ask Claude for a new proposal with my note",
    });
    expect(ask).toBeEnabled();
    expect(ask).toBeChecked();
    fireEvent.click(within(dialog).getByRole("button", { name: "Reject" }));

    expect(await screen.findByRole("status")).toHaveTextContent(
      "Claude is making a new proposal with your note.",
    );
    expect(waiting.rejected).toEqual([[6, typed]]);
    await waitFor(() => {
      expect(
        screen.queryByRole("region", {
          name: "Adjustment waiting for approval",
        }),
      ).not.toBeInTheDocument();
    });

    await act(() => vi.advanceTimersByTimeAsync(60_000));

    const card = await screen.findByRole("region", {
      name: "Adjustment waiting for approval",
    });
    // The note is text, never markup.
    expect(card).toHaveTextContent(`Your note: “${typed}”`);
    expect(card.querySelector("b")).toBeNull();
    expect(screen.getByRole("status")).toHaveTextContent(
      "The new proposal waits for you.",
    );
    // A dialog that opens clears the line.
    await openDecision("Approve");
    expect(screen.getByRole("status")).toBeEmptyDOMElement();
  });

  it.each([
    ["failed", "The new proposal failed. See the adjustment log."],
    ["applied", "The new proposal applied at once. See the adjustment log."],
  ] as const)(
    "says when the new proposal of a note %s, and points to the log",
    async (ended, text) => {
      vi.useFakeTimers({ shouldAdvanceTime: true });
      const status = vi
        .fn<WaitingClient["status"]>()
        .mockResolvedValueOnce("running")
        .mockResolvedValue(ended);
      const lists = [[WAITING]];
      const waiting = {
        ...waitingWith(),
        // Each load gives a new list, as the backend does.
        list: () => Promise.resolve([...(lists.shift() ?? [])]),
        status,
      };
      renderAt("/adjustments", { waiting });

      const dialog = await openDecision("Reject");
      fireEvent.change(within(dialog).getByRole("textbox", { name: /Why\?/ }), {
        target: { value: "Less" },
      });
      fireEvent.click(within(dialog).getByRole("button", { name: "Reject" }));
      expect(await screen.findByRole("status")).toHaveTextContent(
        "Claude is making a new proposal with your note.",
      );

      await act(() => vi.advanceTimersByTimeAsync(60_000));

      await waitFor(() => {
        expect(screen.getByRole("status")).toHaveTextContent(text);
      });
      expect(status).toHaveBeenCalledWith(9);
      expect(
        within(screen.getByRole("status")).getByRole("link", {
          name: "adjustment log",
        }),
      ).toHaveAttribute("href", "/adjustments");
    },
  );

  it("keeps the reject dialog open while it saves, and shows the backend's refusal", async () => {
    const sentence = "A note may hold 300 characters at most.";
    let refuse: (reason: Error) => void = () => undefined;
    const reject = vi.fn(
      () =>
        new Promise<RejectOutcome>((_, fail) => {
          refuse = fail;
        }),
    );
    renderAt("/adjustments", {
      waiting: { ...waitingWith([WAITING]), reject },
    });

    const dialog = await openDecision("Reject");
    fireEvent.click(within(dialog).getByRole("button", { name: "Reject" }));
    fireEvent.keyDown(document, { key: "Escape" });
    fireEvent.click(within(dialog).getByRole("button", { name: "Close" }));
    fireEvent.click(within(dialog).getByRole("button", { name: "Cancel" }));
    expect(dialog).toBeInTheDocument();

    await act(async () => {
      refuse(new DecisionError(sentence));
      await Promise.resolve();
    });
    expect(within(dialog).getByRole("alert")).toHaveTextContent(sentence);
    expect(screen.getByRole("status")).toBeEmptyDOMElement();
    expect(reject).toHaveBeenCalledTimes(1);
    fireEvent.keyDown(document, { key: "Escape" });
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
  });

  it("sends no note when the runner unticks the request for a new proposal", async () => {
    const waiting = waitingWith([WAITING], []);
    renderAt("/adjustments", { waiting });

    const dialog = await openDecision("Reject");
    fireEvent.change(within(dialog).getByRole("textbox"), {
      target: { value: "Keep the long run" },
    });
    fireEvent.click(within(dialog).getByRole("checkbox"));
    fireEvent.click(within(dialog).getByRole("button", { name: "Reject" }));

    expect(
      await screen.findByText("Rejected: the plan stays as it was."),
    ).toBeInTheDocument();
    expect(waiting.rejected).toEqual([[6, null]]);
  });

  it("reads the log again each minute while an adjustment runs", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    const running: Adjustment = {
      ...WAITING,
      id: 9,
      status: "running",
      kind: null,
      expiresOn: null,
    };
    const applied: Adjustment = { ...running, status: "applied" };
    const log = vi
      .fn<AdjustmentsClient>(logWith(applied))
      .mockImplementationOnce(logWith(running));
    renderAt("/adjustments", { adjustments: log });
    expect(row(await table(), /Partial long run/)).toHaveTextContent("Running");

    await act(() => vi.advanceTimersByTimeAsync(60_000));

    await waitFor(() => {
      expect(
        row(
          screen.getByRole("list", { name: "Adjustments" }),
          /Partial long run/,
        ),
      ).toHaveTextContent("Applied");
    });
    // With nothing running, the log reads again no more.
    await act(() => vi.advanceTimersByTimeAsync(3 * 60_000));
    expect(log).toHaveBeenCalledTimes(2);
  });

  it("shows a proposal that may change the goal, with the note it answers", async () => {
    const lift: ActivitySession = {
      ...LONG_RUN,
      id: 11,
      on: "2026-12-24",
      kind: "lift",
      runType: null,
      distanceM: null,
    };
    const threshold: ActivitySession = {
      ...LONG_RUN,
      id: 9,
      on: "2026-12-16",
      runType: "threshold",
      description: "Hill reps",
      distanceM: 8046.72,
    };
    const easier: Adjustment = {
      ...WAITING,
      changes: [
        {
          before: threshold,
          after: {
            ...threshold,
            on: "2026-12-17",
            runType: "easy",
            description: "",
          },
        },
        { before: LONG_RUN, after: { ...LONG_RUN, on: "2026-12-20" } },
        {
          before: { ...threshold, id: 10, on: "2026-12-23" },
          after: {
            ...threshold,
            id: 10,
            on: "2026-12-23",
            runType: "easy",
            description: "",
          },
        },
        { before: lift, after: { ...lift, state: "skipped" } },
      ],
      weeks: [],
      rules: ["goal"],
      note: "Keep the long run",
      followsId: 5,
    };
    renderAt("/adjustments", { waiting: waitingWith([easier]) });

    const card = await screen.findByRole("region", {
      name: "Adjustment waiting for approval",
    });
    expect(
      within(card).getByText("Goal chance · may change"),
    ).toBeInTheDocument();
    expect(card).toHaveTextContent("Your note: “Keep the long run”");
    expect(card).toHaveTextContent(
      "Major: it may change the chance of the goal.",
    );
    expect(
      within(within(card).getByRole("list", { name: "Changed sessions" }))
        .getAllByRole("listitem")
        .map((item) => item.textContent),
    ).toEqual([
      "Wed Dec 16 Hill reps 5.0 mi → Thu Dec 17 Easy run 5.0 mi",
      "Sat Dec 19 Long run → Sun Dec 20",
      "Wed Dec 23 Hill reps 5.0 mi → Easy run 5.0 mi",
      "Thu Dec 24 Lifting → Skipped",
    ]);
  });

  it("shows an approved edit in the log, and the Major chip shows only major ones", async () => {
    const approved: Adjustment = {
      ...WAITING,
      status: "approved",
      expiresOn: null,
    };
    renderAt("/adjustments", { adjustments: logWith(approved, APPLIED) });

    const major = row(await table(), /Partial long run/);
    expect(Array.from(major.children, (part) => part.textContent)).toEqual([
      "MAJOR" + "Dec 3 · 7:02 AM" + "Partial long run · Wed Dec 2",
      "Sat Dec 19 Long run 9.9 → 8.9 mi" + "9.3 of 12.4 mi" + WAITING.reason,
      "Approved" + "1 session",
    ]);
    fireEvent.click(screen.getByRole("button", { name: "Major" }));
    expect(rows(await table())).toHaveLength(1);
    expect(
      screen.queryByRole("region", { name: "Adjustment waiting for approval" }),
    ).not.toBeInTheDocument();
  });

  const UNDOABLE: Adjustment = {
    ...WAITING,
    status: "approved",
    expiresOn: null,
    undoable: true,
  };
  const UNDO_ROW: Adjustment = {
    ...UNDOABLE,
    id: 10,
    at: "2026-12-04T09:00:00Z",
    status: "applied",
    reason: "Put back 1 session(s) as they were before the adjustment.",
    tries: 0,
    changes: [{ before: { ...LONG_RUN, distanceM: 14_400 }, after: LONG_RUN }],
    weeks: [],
    rules: [],
    undoesId: 6,
    undoable: false,
  };

  it("undoes an approved adjustment from the log after showing what goes back", async () => {
    const log = vi
      .fn<AdjustmentsClient>(
        logWith(UNDO_ROW, { ...UNDOABLE, status: "undone", undoable: false }),
      )
      .mockImplementationOnce(logWith(UNDOABLE, APPLIED));
    const waiting = waitingWith([]);
    renderAt("/adjustments", { adjustments: log, waiting });

    // Only a row that the runner can undo has the button.
    const undo = "Undo Partial long run · Wed Dec 2";
    const major = row(await table(), /MAJOR/);
    expect(screen.getAllByRole("button", { name: /^Undo/ })).toHaveLength(1);
    expect(
      within(major).getByRole("button", { name: undo }),
    ).toBeInTheDocument();
    fireEvent.click(within(await table()).getByRole("button", { name: undo }));
    let dialog = screen.getByRole("dialog");
    expect(dialog).toHaveAccessibleName("Undo this adjustment?");
    expect(dialog).toHaveTextContent("Major adjustment");
    expect(dialog).toHaveTextContent("Trigger: Partial long run · Wed Dec 2.");
    for (const tile of ["Week 3 · 17.0 → 18.0 mi", "Long run · 8.9 → 9.9 mi"]) {
      expect(within(dialog).getByText(tile)).toBeInTheDocument();
    }
    // The undo does not work out the chance of the goal: no tile for it.
    expect(dialog).not.toHaveTextContent("Goal chance");
    expect(
      within(within(dialog).getByRole("list", { name: "Changed sessions" }))
        .getAllByRole("listitem")
        .map((item) => item.textContent),
    ).toEqual(["Sat Dec 19 Long run 8.9 → 9.9 mi"]);
    expect(dialog).toHaveTextContent(
      "The sessions go back as they were before. A session done since stays as it is. The guardrails check the result.",
    );
    fireEvent.keyDown(document, { key: "Escape" });
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    expect(waiting.undone).toEqual([]);

    fireEvent.click(within(await table()).getByRole("button", { name: undo }));
    dialog = screen.getByRole("dialog");
    // A double click sends one undo.
    fireEvent.click(within(dialog).getByRole("button", { name: "Undo" }));
    fireEvent.click(within(dialog).getByRole("button", { name: "Undo" }));

    expect(
      await screen.findByText("Undone: the sessions are back as they were."),
    ).toBeInTheDocument();
    expect(waiting.undone).toEqual([6]);
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    // The undo is its own row on top, and the adjustment shows undone, with no button.
    await waitFor(() => {
      expect(
        rows(screen.getByRole("list", { name: "Adjustments" })).map((item) => [
          item.querySelector(".adjustment-row__trigger")?.textContent,
          item.querySelector(".adjustment-chip")?.textContent,
        ]),
      ).toEqual([
        ["Undo · Partial long run · Wed Dec 2", "Applied"],
        ["Partial long run · Wed Dec 2", "Undone"],
      ]);
    });
    expect(screen.getAllByText("Undone")[0]).toHaveClass(
      "adjustment-chip--undone",
    );
    expect(
      screen.queryByRole("button", { name: /^Undo/ }),
    ).not.toBeInTheDocument();
  });

  it("names a minor adjustment in its undo dialog", async () => {
    const minor: Adjustment = { ...UNDOABLE, kind: "minor", weeks: [] };
    renderAt("/adjustments", {
      adjustments: logWith(minor),
      waiting: waitingWith([]),
    });

    fireEvent.click(
      within(await table()).getByRole("button", { name: /^Undo/ }),
    );

    const dialog = screen.getByRole("dialog");
    expect(dialog).toHaveTextContent("Minor adjustment");
    // No week changes and no goal chance: no tiles, only the changed session.
    expect(within(dialog).getAllByRole("list")).toHaveLength(1);
  });

  // Each sentence that the API can send with a refused undo.
  it.each([
    "No such adjustment.",
    "This adjustment cannot be undone.",
    "Another plan is active since this adjustment. Nothing changed.",
    "A later adjustment of Dec 5 changed the same sessions. Undo it first.",
    "A waiting proposal holds these sessions. Approve or reject it first.",
    "The plan changed since the adjustment. Nothing changed.",
    "A session would go back to a day that has passed. Nothing changed.",
    "Each session of this adjustment is done or its day has passed. Nothing changed.",
    "A run would go back to a day that has another run now. Nothing changed.",
    "No pace zones. Nothing changed.",
    "The undo would break hard days in week 3. Nothing changed.",
  ])(
    "shows the refusal of an undo, %s, and the dialog stays open",
    async (sentence) => {
      const waiting = {
        ...waitingWith([]),
        undo: () => Promise.reject(new DecisionError(sentence)),
      };
      renderAt("/adjustments", { adjustments: logWith(UNDOABLE), waiting });

      fireEvent.click(
        within(await table()).getByRole("button", { name: /^Undo/ }),
      );
      const dialog = screen.getByRole("dialog");
      fireEvent.click(within(dialog).getByRole("button", { name: "Undo" }));

      expect(await within(dialog).findByRole("alert")).toHaveTextContent(
        sentence,
      );
      expect(dialog).toBeInTheDocument();
      expect(screen.queryByText(/^Undone:/)).not.toBeInTheDocument();
      fireEvent.click(within(dialog).getByRole("button", { name: "Cancel" }));
      expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    },
  );

  it("shows the trigger limits", async () => {
    renderAt("/adjustments", { adjustments: logWith() });

    const card = await screen.findByRole("group", { name: "Trigger limits" });
    // The limits are a footnote, closed until the runner opens them.
    expect(card).not.toHaveAttribute("open");
    expect(
      within(card)
        .getAllByRole("listitem")
        .map((item) => item.textContent),
    ).toEqual([
      "Disruption of 4 days or moreClaude proposes the weeks near it (1 week each side)",
      "Health suggestionHRV under, or resting heart rate over, its normal range 3 days in a row, before a hard session tomorrow",
      "Suggested changean easy run, or 30% shorter when an easy run breaks a guardrail",
    ]);
  });

  it("says weeks for more than one week near a disruption", async () => {
    const limits = { ...TRIGGER_LIMITS, disruptionNearbyWeeks: 2 };
    renderAt("/adjustments", {
      adjustments: () =>
        Promise.resolve({
          adjustments: [],
          calls7Days: 3,
          limits,
          jobOn: true,
        }),
    });

    const card = await screen.findByRole("group", { name: "Trigger limits" });
    expect(
      within(card).getByText(
        "Claude proposes the weeks near it (2 weeks each side)",
      ),
    ).toBeInTheDocument();
  });

  it("says when there is no adjustment yet", async () => {
    renderAt("/adjustments", { adjustments: logWith() });

    expect(await screen.findByText("No adjustments yet.")).toBeInTheDocument();
    expect(
      screen.queryByText("This page comes in a later ticket."),
    ).not.toBeInTheDocument();
  });

  it("reads the log again after a sync", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    const read = vi.fn(logWith());
    let status = NEVER_SYNCED;
    renderAt("/adjustments", {
      adjustments: read,
      sync: { ...syncWith(NEVER_SYNCED), get: () => Promise.resolve(status) },
    });
    await screen.findByText(/No adjustments yet/);
    expect(read).toHaveBeenCalledTimes(1);

    // The status refreshes each minute.
    status = { ...NEVER_SYNCED, lastSyncedAt: "2026-12-04T07:00:00Z" };
    await act(() => vi.advanceTimersByTimeAsync(60_000));

    expect(read).toHaveBeenCalledTimes(2);
  });

  it("says when the health suggestion checks are off", async () => {
    const off = logWith();
    renderAt("/adjustments", {
      adjustments: async () => ({ ...(await off()), jobOn: false }),
    });

    expect(
      await screen.findByText(
        "No adjustments yet. Health suggestion checks are off.",
      ),
    ).toBeInTheDocument();
  });

  it("keeps the navigation when the log cannot load", async () => {
    renderAt("/adjustments", {
      adjustments: () => Promise.reject(new AdjustmentsError("Down.")),
    });

    expect(screen.getByText("Loading…")).toBeInTheDocument();
    expect(await screen.findByRole("alert")).toHaveTextContent(
      "The adjustment log could not load.",
    );
    expect(nav("Main")).toBeInTheDocument();
  });

  describe("weekly review", () => {
    const added = [21, 22, 23, 25, 26, 27].map((date) => ({
      before: null,
      after: { ...easy, on: `2026-12-${String(date)}` },
    }));
    const REVIEW: Adjustment = {
      ...APPLIED,
      id: 6,
      at: "2026-12-14T02:00:00Z",
      trigger: "weekly_review",
      triggerOn: "2026-12-13",
      triggerRunType: null,
      facts: {
        plannedM: 22 * 1609.344,
        doneM: 18.2 * 1609.344,
        pace: null,
        heartRate: null,
        sessions: 6,
        completed: 4,
      },
      reason: "Added the sessions of week 3: 4 runs and 2 lifting sessions.",
      sessionsChanged: 6,
      changes: added,
    };
    const FAILED_REVIEW: Adjustment = {
      ...REVIEW,
      id: 7,
      kind: null,
      status: "failed",
      reason: "No valid detail window after 3 tries. The plan did not change.",
      tries: 3,
      sessionsChanged: 0,
      changes: [],
      failures: FAILED.failures,
    };

    it("shows an applied review with the score of its week and the week it added", async () => {
      renderAt("/adjustments", { adjustments: logWith(REVIEW) });

      const review = row(await table(), /Weekly review/);
      expect(review.firstElementChild).toHaveTextContent(
        /^MINOR.*Weekly review · Sun Dec 13$/,
      );
      expect(
        Array.from(review.children, (part) => part.textContent).slice(1),
      ).toEqual([
        "Added the week of Mon Dec 21 (6 sessions)" +
          "4 of 6 sessions completed · 18.2 of 22.0 mi run" +
          REVIEW.reason,
        "Applied" + "6 sessions",
      ]);
    });

    it("shows a failed review with no kind and its details", async () => {
      renderAt("/adjustments", { adjustments: logWith(FAILED_REVIEW) });

      const failed = row(await table(), /Weekly review/);
      expect(failed.firstElementChild).not.toHaveTextContent(/MAJOR|MINOR/);
      expect(within(failed).getByText("No change")).toBeInTheDocument();
      expect(within(failed).getByText("Details")).toBeInTheDocument();
    });

    it("keeps reviews under their own trigger option only", async () => {
      const major: Adjustment = {
        ...WAITING,
        status: "approved",
        expiresOn: null,
      };
      renderAt("/adjustments", {
        adjustments: logWith(REVIEW, RUNNING, APPLIED, major),
      });
      const names = triggers;
      await table();

      fireEvent.change(screen.getByLabelText("Trigger"), {
        target: { value: "review" },
      });
      expect(await names()).toEqual(["Weekly review"]);
      fireEvent.change(screen.getByLabelText("Trigger"), {
        target: { value: "target" },
      });
      expect(await names()).toEqual(["Pace off target"]);
      // A review is never major, and never waits for approval.
      fireEvent.change(screen.getByLabelText("Trigger"), {
        target: { value: "any" },
      });
      fireEvent.click(screen.getByRole("button", { name: "Major" }));
      expect(await names()).toEqual(["Partial long run"]);
      expect(
        screen.queryByRole("region", {
          name: "Adjustment waiting for approval",
        }),
      ).not.toBeInTheDocument();
    });

    it("offers no undo of a review, and keeps an undo under the trigger of its adjustment", async () => {
      const next = { nextAt: "2026-12-13T20:00:00Z", waitingForPlan: false };
      renderAt("/adjustments", {
        adjustments: logWith(
          { ...REVIEW, id: 20 },
          UNDO_ROW,
          { ...UNDOABLE, status: "undone", undoable: false },
          { ...APPLIED, undoable: true },
        ),
        weeklyReview: () => Promise.resolve(next),
      });
      const shown = async (): Promise<(string | null)[]> =>
        rows(await table()).map(
          (item) =>
            item.querySelector(".adjustment-row__trigger")?.textContent ?? null,
        );

      expect(
        await screen.findByText("Next weekly review: Sun, Dec 13 · 8:00 PM"),
      ).toBeInTheDocument();
      const log = await table();
      expect(
        within(log)
          .getAllByRole("button", { name: /^Undo/ })
          .map((button) => button.getAttribute("aria-label")),
      ).toEqual(["Undo Missed threshold run · Wed Dec 2"]);
      expect(
        within(row(log, /Weekly review/)).queryByRole("button"),
      ).toBeNull();
      expect(row(log, /Undo · Partial long run/)).toHaveTextContent("Applied");
      expect(row(log, /[AP]MPartial long run/)).toHaveTextContent("Undone");

      fireEvent.change(screen.getByLabelText("Trigger"), {
        target: { value: "session" },
      });
      expect((await shown()).map((text) => text?.split(" · Wed")[0])).toEqual([
        "Undo · Partial long run",
        "Partial long run",
        "Missed threshold run",
      ]);
      fireEvent.change(screen.getByLabelText("Trigger"), {
        target: { value: "review" },
      });
      expect(await shown()).toHaveLength(1);
      expect(row(await table(), /Weekly review/)).toBeInTheDocument();
    });

    it("shows the time of the next weekly review, or why it waits", async () => {
      const next = { nextAt: "2026-12-13T20:00:00Z", waitingForPlan: false };
      renderAt("/adjustments", { weeklyReview: () => Promise.resolve(next) });
      expect(
        await screen.findByText("Next weekly review: Sun, Dec 13 · 8:00 PM"),
      ).toBeInTheDocument();
      cleanup();

      renderAt("/adjustments", {
        weeklyReview: () => Promise.resolve({ ...next, waitingForPlan: true }),
      });
      expect(
        await screen.findByText(
          "The weekly review waits until you approve or reject the new plan.",
        ),
      ).toBeInTheDocument();
      cleanup();

      // With the job off, no active plan or a recovery block, no review will run.
      renderAt("/adjustments", {
        adjustments: logWith(REVIEW),
        weeklyReview: () =>
          Promise.resolve({ nextAt: null, waitingForPlan: true }),
      });
      expect(row(await table(), /Weekly review/)).toBeInTheDocument();
      expect(screen.queryByText(/weekly review:|review waits/)).toBeNull();
    });

    it("shows the log with no review time when the review cannot load", async () => {
      renderAt("/adjustments", {
        adjustments: logWith(REVIEW),
        weeklyReview: () => Promise.reject(new WeeklyReviewError("Down.")),
      });

      expect(row(await table(), /Weekly review/)).toBeInTheDocument();
      expect(screen.queryByText(/Next weekly review/)).toBeNull();
    });
  });

  describe("ask for an adjustment", () => {
    const SWAP = "Swap Thursday and Friday";
    const ASKED: Adjustment = {
      ...REQUEST,
      id: 12,
      kind: null,
      status: "running",
      reason: "",
      tries: 0,
      sessionsChanged: 0,
      changes: [],
    };

    async function openAsk(): Promise<HTMLElement> {
      fireEvent.click(
        await screen.findByRole("button", { name: "Ask for an adjustment" }),
      );
      return screen.getByRole("dialog", { name: "Ask for an adjustment" });
    }

    function type(dialog: HTMLElement, text: string): void {
      fireEvent.change(
        within(dialog).getByRole("textbox", { name: "What should change?" }),
        { target: { value: text } },
      );
    }

    it("sends the request, shows Claude drafting, and cancels it", async () => {
      vi.useFakeTimers({ shouldAdvanceTime: true });
      const get = vi.fn(() => Promise.resolve(ASKED));
      const cancel = vi.fn(() =>
        Promise.resolve({ ...CANCELLED, id: 12 } satisfies Adjustment),
      );
      const waiting = { ...waitingWith([]), get, cancel };
      renderAt("/adjustments", { waiting });

      const dialog = await openAsk();
      const send = within(dialog).getByRole("button", { name: "Send" });
      expect(send).toBeDisabled();
      expect(within(dialog).getByRole("textbox")).toHaveAttribute(
        "maxLength",
        "300",
      );
      type(dialog, SWAP);
      expect(within(dialog).getByText("24 of 300 characters")).toBeVisible();
      fireEvent.click(send);

      const drafting = await screen.findByRole("dialog", {
        name: "Working on it",
      });
      expect(within(drafting).getByRole("status")).toHaveTextContent(
        `Claude is drafting a proposal. This can take a few minutes.Read: “${SWAP}”`,
      );
      expect(waiting.asked).toEqual([SWAP]);
      // It reads the request every 2 s while it runs.
      await act(() => vi.advanceTimersByTimeAsync(4000));
      expect(get.mock.calls).toEqual([[12], [12]]);

      fireEvent.click(
        within(drafting).getByRole("button", { name: "Cancel request" }),
      );
      const ended = await screen.findByRole("dialog", { name: "Cancelled" });
      expect(within(ended).getByRole("status")).toHaveTextContent(
        "Cancelled. Nothing changed.",
      );
      expect(cancel).toHaveBeenCalledWith(12);
      await act(() => vi.advanceTimersByTimeAsync(4000));
      expect(get).toHaveBeenCalledTimes(2);
      fireEvent.click(within(ended).getByRole("button", { name: "Done" }));
      expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    });

    it("shows a refusal, and the request stays to send again", async () => {
      const sentence = "A plan build is running. Ask again when it ends.";
      const ask = vi.fn(() => Promise.reject(new DecisionError(sentence)));
      renderAt("/adjustments", { waiting: { ...waitingWith([]), ask } });

      const dialog = await openAsk();
      type(dialog, SWAP);
      fireEvent.click(within(dialog).getByRole("button", { name: "Send" }));

      expect(await within(dialog).findByRole("alert")).toHaveTextContent(
        sentence,
      );
      expect(within(dialog).getByRole("textbox")).toHaveValue(SWAP);
      expect(
        within(dialog).getByRole("button", { name: "Send" }),
      ).toBeEnabled();
    });

    it("keeps reading after a failed read, and shows how the request ended", async () => {
      vi.useFakeTimers({ shouldAdvanceTime: true });
      const sentence = "Claude is not logged in. Log in under Settings.";
      const get = vi
        .fn<WaitingClient["get"]>()
        .mockRejectedValueOnce(new AdjustmentsError("Down."))
        .mockResolvedValue({ ...ASKED, status: "failed", reason: sentence });
      const read = vi.fn(logWith());
      renderAt("/adjustments", {
        adjustments: read,
        waiting: { ...waitingWith([]), get },
      });

      const dialog = await openAsk();
      type(dialog, SWAP);
      fireEvent.click(within(dialog).getByRole("button", { name: "Send" }));
      await screen.findByRole("dialog", { name: "Working on it" });
      await act(() => vi.advanceTimersByTimeAsync(4000));

      const ended = await screen.findByRole("dialog", { name: "No proposal" });
      expect(within(ended).getByRole("status")).toHaveTextContent(
        `Claude made no proposal. Nothing changed.${sentence}`,
      );
      // The send and the end each read the log again.
      expect(read).toHaveBeenCalledTimes(3);

      // Try again goes back to the request, with its text.
      fireEvent.click(within(ended).getByRole("button", { name: "Try again" }));
      const again = screen.getByRole("dialog", {
        name: "Ask for an adjustment",
      });
      expect(within(again).getByRole("textbox")).toHaveValue(SWAP);
    });

    async function ended(
      row: Adjustment,
      title: string,
      client: WaitingClient = waitingWith([], [row]),
      adjustments: AdjustmentsClient = logWith(),
    ): Promise<HTMLElement> {
      vi.useFakeTimers({ shouldAdvanceTime: true });
      const get = vi.fn<WaitingClient["get"]>().mockResolvedValueOnce(row);
      const waiting = { ...client, get: get.mockImplementation(client.get) };
      renderAt("/adjustments", { waiting, adjustments });
      const dialog = await openAsk();
      type(dialog, SWAP);
      fireEvent.click(within(dialog).getByRole("button", { name: "Send" }));
      await screen.findByRole("dialog", { name: "Working on it" });
      await act(() => vi.advanceTimersByTimeAsync(2000));
      return screen.findByRole("dialog", { name: title });
    }

    it("shows what an applied request changed", async () => {
      const dialog = await ended(
        { ...REQUEST, id: 12, reason: "Moved Thursday's easy run to Friday." },
        "Applied",
      );

      expect(within(dialog).getByRole("status")).toHaveTextContent(
        "Applied. The plan has the change.Moved Thursday's easy run to Friday.",
      );
      expect(
        within(dialog).getByRole("list", { name: "Changed sessions" }),
      ).toHaveTextContent("Thu Dec 3 Easy run → Fri Dec 4");
      expect(
        within(dialog).queryByRole("button", { name: "Try again" }),
      ).toBeNull();
    });

    it("shows a major result and leads to its waiting card", async () => {
      const row: Adjustment = {
        ...WAITING,
        id: 12,
        trigger: "request",
        note: SWAP,
      };
      const dialog = await ended(row, "Proposal ready");

      expect(within(dialog).getByRole("status")).toHaveTextContent(
        `Major adjustment · waits for your approval${WAITING.reason}`,
      );
      expect(dialog).toHaveTextContent("Long run · 9.9 → 8.9 mi");
      // The card of the waiting proposal shows after the end, with its Approve and Reject.
      const card = await screen.findByRole("region", {
        name: "Adjustment waiting for approval",
      });
      const link = within(dialog).getByRole("link", {
        name: "Go to the proposal",
      });
      expect(link).toHaveAttribute("href", "#waiting-12");
      expect(card).toHaveAttribute("id", "waiting-12");
      fireEvent.click(link);
      expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
      expect(
        within(card).getByRole("button", { name: "Approve" }),
      ).toBeInTheDocument();
    });

    const MAJOR: Adjustment = {
      ...WAITING,
      id: 12,
      trigger: "request",
      note: SWAP,
    };

    it("approves a major result in the dialog, and the pages read again", async () => {
      const waiting = waitingWith([], [MAJOR], []);
      const read = vi.fn(logWith());
      const dialog = await ended(MAJOR, "Proposal ready", waiting, read);
      const calls = read.mock.calls.length;

      fireEvent.click(
        within(dialog).getByRole("button", { name: "Approve and apply" }),
      );
      const approve = screen.getByRole("dialog", {
        name: "Approve and apply this change?",
      });
      expect(approve).toHaveTextContent("Long run · 9.9 → 8.9 mi");
      fireEvent.click(
        within(approve).getByRole("button", { name: "Approve and apply" }),
      );

      const approved = await screen.findByRole("dialog", { name: "Approved" });
      expect(within(approved).getByRole("status")).toHaveTextContent(
        "Approved. The plan has the changes.",
      );
      expect(waiting.approved).toEqual([12]);
      // The log is read again after the decision ends, which may come after the dialog's line.
      await waitFor(() => {
        expect(read.mock.calls.length).toBeGreaterThan(calls);
      });
    });

    it("shows a refusal of an approval, and the result stays to decide", async () => {
      const sentence = "The plan changed since the proposal. Nothing changed.";
      const waiting = {
        ...waitingWith([], [MAJOR]),
        approve: () => Promise.reject(new DecisionError(sentence)),
      };
      const dialog = await ended(MAJOR, "Proposal ready", waiting);

      fireEvent.click(
        within(dialog).getByRole("button", { name: "Approve and apply" }),
      );
      const approve = screen.getByRole("dialog", {
        name: "Approve and apply this change?",
      });
      fireEvent.click(
        within(approve).getByRole("button", { name: "Approve and apply" }),
      );

      expect(await within(approve).findByRole("alert")).toHaveTextContent(
        sentence,
      );
      fireEvent.click(within(approve).getByRole("button", { name: "Cancel" }));
      expect(
        screen.getByRole("dialog", { name: "Proposal ready" }),
      ).toBeInTheDocument();
    });

    it("rejects a major result in the dialog, and follows the new proposal of the note", async () => {
      const waiting = waitingWith([], [MAJOR]);
      const dialog = await ended(MAJOR, "Proposal ready", waiting);

      fireEvent.click(within(dialog).getByRole("button", { name: "Reject" }));
      const reject = screen.getByRole("dialog", {
        name: "Reject this change?",
      });
      fireEvent.change(within(reject).getByRole("textbox"), {
        target: { value: "Not Saturday" },
      });
      fireEvent.click(within(reject).getByRole("button", { name: "Reject" }));

      const drafting = await screen.findByRole("dialog", {
        name: "Working on it",
      });
      expect(waiting.rejected).toEqual([[12, "Not Saturday"]]);
      expect(drafting).toHaveTextContent("Read: “Not Saturday”");
    });

    it("says when no allowed change answers a request", async () => {
      const reason = "Claude made no change: Code cannot add a session.";
      const dialog = await ended(
        { ...CANCELLED, id: 12, status: "skipped", reason },
        "No change",
      );

      expect(within(dialog).getByRole("status")).toHaveTextContent(
        `No allowed change answers this.${reason}`,
      );
      expect(
        within(dialog).getByRole("button", { name: "Try again" }),
      ).toBeInTheDocument();
    });

    it("opens on a running request, and Escape closes it without a cancel", async () => {
      vi.useFakeTimers({ shouldAdvanceTime: true });
      const get = vi.fn(() => Promise.resolve(ASKED));
      const waiting = { ...waitingWith([]), get };
      const read = vi.fn<AdjustmentsClient>(logWith(ASKED));
      renderAt("/adjustments", { adjustments: read, waiting });
      await table();

      fireEvent.click(
        screen.getByRole("button", { name: "Ask for an adjustment" }),
      );
      const dialog = screen.getByRole("dialog", { name: "Working on it" });
      expect(dialog).toHaveTextContent(`Read: “${SWAP}”`);
      fireEvent.keyDown(document, { key: "Escape" });

      expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
      expect(waiting.cancelled).toEqual([]);
      expect(screen.getByRole("status")).toHaveTextContent(
        "Claude is still drafting your request. The result shows in the log.",
      );

      // The page reads the request every 2 s, and refreshes once it ends.
      get.mockResolvedValue({ ...ASKED, status: "applied" });
      read.mockImplementation(logWith({ ...ASKED, status: "applied" }));
      await act(() => vi.advanceTimersByTimeAsync(2000));
      expect(get).toHaveBeenCalledWith(12);
      await waitFor(() => {
        expect(screen.queryByText(/still drafting/)).toBeNull();
      });
    });

    it("opens from the phone menu on the Adjustments page, on a running request", async () => {
      renderAt("/", { adjustments: logWith(ASKED) });

      fireEvent.click(screen.getByRole("button", { name: "Open menu" }));
      fireEvent.click(
        screen.getByRole("button", { name: "Ask for an adjustment" }),
      );

      const dialog = await screen.findByRole("dialog", {
        name: "Working on it",
      });
      expect(
        within(dialog).getByRole("button", { name: "Cancel request" }),
      ).toBeInTheDocument();
      expect(
        screen.getByRole("heading", { level: 1, name: "Adjustments" }),
      ).toBeInTheDocument();
      expect(
        screen.queryByRole("navigation", { name: "Menu" }),
      ).not.toBeInTheDocument();
    });
  });

  it("shows a move by hand as Your change, with its Undo, under the Any trigger only", async () => {
    const thursday = { ...easy, id: 4, on: "2026-12-10" };
    const HAND: Adjustment = {
      ...APPLIED,
      id: 9,
      at: "2026-12-09T18:00:00Z",
      trigger: "hand_move",
      triggerOn: "2026-12-10",
      triggerRunType: "easy",
      facts: null,
      reason: "You moved this session from Thu Dec 10 to Fri Dec 11.",
      tries: 0,
      changes: [{ before: thursday, after: { ...thursday, on: "2026-12-11" } }],
      undoable: true,
    };
    renderAt("/adjustments", { adjustments: logWith(HAND, APPLIED, FAILED) });

    const hand = row(await table(), /Your change/);
    expect(hand.firstElementChild).toHaveTextContent(
      /^MINOR.*Your change · Thu Dec 10$/,
    );
    expect(
      Array.from(hand.children, (part) => part.textContent).slice(1),
    ).toEqual([
      "Thu Dec 10 Easy run → Fri Dec 11" + HAND.reason,
      "Applied" + "1 session" + "Undo",
    ]);
    expect(
      within(hand).getByRole("button", { name: /^Undo/ }),
    ).toBeInTheDocument();
    for (const option of ["session", "target", "review", "request"]) {
      fireEvent.change(screen.getByLabelText("Trigger"), {
        target: { value: option },
      });
      expect(screen.queryByText(/Your change/)).toBeNull();
    }
  });

  it("shows a suggestion as Health signals, with its values, Accepted or Dismissed, under its own trigger", async () => {
    const interval = {
      ...easy,
      id: 7,
      on: "2026-12-10",
      runType: "interval" as const,
    };
    const reason =
      "HRV was 40, 39 and 38 ms on Dec 7, Dec 8 and Dec 9, under its normal range of 55 to 58 ms. Suggested: an easy run in place of the interval run.";
    const ACCEPTED: Adjustment = {
      ...APPLIED,
      id: 11,
      at: "2026-12-09T08:00:00Z",
      kind: "major",
      trigger: "health",
      triggerOn: "2026-12-10",
      triggerRunType: "interval",
      facts: null,
      status: "approved",
      reason,
      tries: 0,
      changes: [{ before: interval, after: { ...interval, runType: "easy" } }],
      undoable: true,
    };
    const DISMISSED: Adjustment = {
      ...ACCEPTED,
      id: 10,
      at: "2026-12-08T08:00:00Z",
      status: "rejected",
      undoable: false,
    };
    renderAt("/adjustments", {
      adjustments: logWith(ACCEPTED, DISMISSED, APPLIED),
    });

    const accepted = row(await table(), /Accepted/);
    expect(
      accepted.querySelector(".adjustment-row__trigger")?.textContent,
    ).toBe("Health signals · Thu Dec 10");
    expect(accepted).toHaveTextContent(reason);
    expect(row(await table(), /Dismissed/)).toHaveTextContent(
      "Health signals · Thu Dec 10",
    );
    fireEvent.change(screen.getByLabelText("Trigger"), {
      target: { value: "health" },
    });
    expect(
      rows(await table()).map(
        (item) => item.querySelector(".adjustment-row__trigger")?.textContent,
      ),
    ).toEqual(["Health signals · Thu Dec 10", "Health signals · Thu Dec 10"]);
    expect(screen.queryByText(/Missed threshold run/)).toBeNull();
  });
});

const STEP_7 = "What are you training for?";

describe("Setup", () => {
  function enterEvent(goal = "1:39:00"): void {
    const field = (label: string) => screen.getByLabelText(label);
    fireEvent.change(field("Name"), { target: { value: "Spring Half" } });
    fireEvent.change(field("Distance"), { target: { value: "Half marathon" } });
    fireEvent.change(field("Date"), { target: { value: "2027-03-20" } });
    fireEvent.change(field("Goal time"), { target: { value: goal } });
  }

  it("builds a plan at step 7, and the Plan page follows it in the background", async () => {
    const started: GoalEvent[] = [];
    renderAt("/setup?step=7", {
      paceZones: paceZonesWith(ZONES_10K),
      builds: buildsWith([null, buildOf(EVENT)], started),
    });

    expect(
      await screen.findByRole("heading", { level: 1, name: STEP_7 }),
    ).toBeInTheDocument();
    enterEvent();
    const build = screen.getByRole("button", { name: "Build my plan" });
    await waitFor(() => {
      expect(build).toBeEnabled();
    });
    fireEvent.click(build);
    const dialog = await screen.findByRole("dialog", {
      name: "Building your event plan",
    });
    expect(started).toEqual([EVENT]);
    fireEvent.click(
      within(dialog).getByRole("button", { name: "Run in background" }),
    );

    expect(await screen.findByRole("status")).toHaveTextContent(
      "Building your plan · try 1 of 3",
    );
    expect(
      screen.getByRole("heading", { level: 1, name: "Plan" }),
    ).toBeInTheDocument();
  });

  it("asks for a result at step 7 before a plan build, or skips to Today", async () => {
    renderAt("/setup?step=7");

    const note = await screen.findByRole("region", { name: "Pace zones" });
    expect(note).toHaveTextContent("No pace zones yet");
    enterEvent();
    expect(
      screen.getByRole("button", { name: "Build my plan" }),
    ).toBeDisabled();
    fireEvent.click(
      screen.getByRole("button", { name: /^Just keep training/ }),
    );
    expect(
      await screen.findByLabelText("Weekly volume target (mi)"),
    ).toHaveValue(25);
    expect(
      screen.getByRole("region", { name: "Pace zones" }),
    ).toBeInTheDocument();
    expect(
      screen.getByRole("button", { name: "Build my plan" }),
    ).toBeDisabled();
    fireEvent.click(
      within(note).getByRole("button", { name: "Log a race or time trial" }),
    );
    const dialog = screen.getByRole("dialog", {
      name: "Log a race or time trial",
    });
    fireEvent.click(within(dialog).getByRole("button", { name: "Cancel" }));
    fireEvent.click(screen.getByRole("button", { name: "Skip for now" }));

    expect(
      await screen.findByRole("heading", { level: 1, name: "Today" }),
    ).toBeInTheDocument();
  });

  it("warns at step 7 with the range from a result logged there, and keeps the goal", async () => {
    const logged: ResultEntry[] = [];
    const started: GoalEvent[] = [];
    renderAt("/setup?step=7", {
      paceZones: paceZonesWith(null, logged),
      builds: buildsWith([null], started),
      predictions: {
        get: () => Promise.resolve(logged.length > 0 ? PREDICTION : null),
      },
    });
    const note = await screen.findByRole("region", { name: "Pace zones" });
    enterEvent("1:32:00");
    const build = screen.getByRole("button", { name: "Build my plan" });
    expect(build).toBeDisabled();

    fireEvent.click(
      within(note).getByRole("button", { name: "Log a race or time trial" }),
    );
    const dialog = screen.getByRole("dialog", {
      name: "Log a race or time trial",
    });
    const field = (label: string) => within(dialog).getByLabelText(label);
    fireEvent.change(field("Distance"), { target: { value: "5K" } });
    fireEvent.change(field("Time"), { target: { value: "20:00" } });
    fireEvent.change(field("Date"), { target: { value: "2026-11-20" } });
    await within(dialog).findByRole("region", { name: "New pace zones" });
    fireEvent.click(screen.getByRole("button", { name: "Update pace zones" }));

    const warning = await screen.findByRole("alert");
    expect(warning).toHaveTextContent("the predicted range is 1:38:44–1:42:46");
    expect(build).toBeDisabled();
    fireEvent.click(
      within(warning).getByRole("button", { name: "Use 1:39:00" }),
    );
    expect(build).toBeEnabled();
    enterEvent("1:32:00");
    fireEvent.click(
      screen.getByRole("button", { name: "Keep 1:32:00 and continue" }),
    );
    expect(
      await screen.findByRole("dialog", { name: "Building your event plan" }),
    ).toBeInTheDocument();
    expect(started).toEqual([{ ...EVENT, goalS: 5520 }]);
  });

  it("builds a maintenance plan at step 7 from the target in miles, and Escape on the new plan opens the Plan page", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    const targets: number[] = [];
    renderAt("/setup?step=7", {
      paceZones: paceZonesWith(ZONES_10K),
      builds: buildsWith(
        [null, maintenanceBuild({ state: "ready", planId: 3 })],
        [],
        targets,
      ),
    });
    const keepTraining = await screen.findByRole("button", {
      name: /^Just keep training/,
    });
    expect(keepTraining).toHaveAttribute("aria-pressed", "false");

    fireEvent.click(keepTraining);

    expect(keepTraining).toHaveAttribute("aria-pressed", "true");
    expect(screen.queryByLabelText("Goal time")).toBeNull();
    const field = screen.getByLabelText("Weekly volume target (mi)");
    await waitFor(() => {
      expect(field).toHaveValue(25);
    });
    expect(screen.getByText("Your baseline is 25 mi/week")).toBeInTheDocument();
    fireEvent.change(field, { target: { value: "20" } });
    fireEvent.click(screen.getByRole("button", { name: "Build my plan" }));
    expect(
      await screen.findByRole("dialog", {
        name: "Building your maintenance plan",
      }),
    ).toBeInTheDocument();
    expect(targets).toHaveLength(1);
    expect(targets[0]).toBeCloseTo(32_186.88);
    await act(() => vi.advanceTimersByTimeAsync(2000));
    await screen.findByRole("dialog", { name: "New plan ready to review" });
    fireEvent.keyDown(document, { key: "Escape" });

    expect(
      await screen.findByRole("heading", { level: 1, name: "Plan" }),
    ).toBeInTheDocument();
    vi.useRealTimers();
  });

  it("keeps Build off for a target out of its limits, shows why a build cannot start, and keeps the choice with Back", async () => {
    const reason = "A plan build is already running.";
    renderAt("/setup?step=7", {
      paceZones: paceZonesWith(ZONES_10K),
      settings: settingsWith({ distance: "km", weight: "kg" }),
      builds: {
        ...buildsWith([null]),
        startMaintenance: () => Promise.reject(new PlansError(reason)),
      },
    });
    fireEvent.click(
      await screen.findByRole("button", { name: /^Just keep training/ }),
    );
    const field = await screen.findByLabelText("Weekly volume target (km)");
    const build = screen.getByRole("button", { name: "Build my plan" });

    for (const text of ["", "7", "161"]) {
      fireEvent.change(field, { target: { value: text } });
      expect(build).toBeDisabled();
    }
    expect(
      screen.getByText("Enter a weekly volume target from 8 to 160 km."),
    ).toBeInTheDocument();
    fireEvent.change(field, { target: { value: "30" } });
    fireEvent.click(build);
    expect(await screen.findByRole("alert")).toHaveTextContent(reason);
    fireEvent.click(screen.getByRole("button", { name: /^A goal event/ }));
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
    fireEvent.click(
      screen.getByRole("button", { name: /^Just keep training/ }),
    );

    fireEvent.click(screen.getByRole("button", { name: "Back" }));
    await screen.findByRole("heading", {
      level: 1,
      name: "Check your baseline",
    });
    fireEvent.click(screen.getByRole("button", { name: "Continue" }));
    expect(
      await screen.findByLabelText("Weekly volume target (km)"),
    ).toHaveValue(30);
  });

  it("sends the runner to setup when no Garmin key is stored", async () => {
    renderAt("/activities", { garmin: garminWith(NOT_CONNECTED) });

    expect(
      await screen.findByRole("heading", { level: 1, name: "Connect Garmin" }),
    ).toBeInTheDocument();
    expect(screen.getByText("Setup · step 1 of 7")).toBeInTheDocument();
    expect(document.title).toBe("Setup · Homestretch");
    expect(
      screen.queryByRole("navigation", { name: "Main" }),
    ).not.toBeInTheDocument();
  });

  it("does not send the runner to setup when Garmin cannot be read", async () => {
    const garmin: GarminClient = {
      ...garminWith(NOT_CONNECTED),
      get: () => Promise.reject(new GarminError("Database unavailable")),
    };
    renderAt("/activities", { garmin });

    expect(
      await screen.findByText("No activities in this range."),
    ).toBeInTheDocument();
    expect(
      screen.getByRole("heading", { level: 1, name: "Activities" }),
    ).toBeInTheDocument();
  });

  it("lists the seven steps and opens only the built ones", async () => {
    renderAt("/setup?step=8");

    const steps = within(
      await screen.findByRole("navigation", { name: "Setup steps" }),
    ).getAllByRole("button");
    expect(steps.map((step) => step.textContent)).toEqual([
      "1Connect Garmin",
      "2Units",
      "3Weekly template",
      "4Home gym",
      "5Exercises",
      "6Baseline",
      "7Event or maintenance",
    ]);
    expect(steps[0]).toHaveAttribute("aria-current", "step");
    expect(steps.map((step) => step.hasAttribute("disabled"))).toEqual([
      false,
      false,
      false,
      false,
      false,
      false,
      false,
    ]);
    expect(screen.getByRole("button", { name: "Back" })).toBeDisabled();
  });

  it("keeps the values with Back and Continue and saves each step", async () => {
    const settings = settingsWith();
    renderAt("/setup?step=2", { settings });

    expect(await screen.findByLabelText("Miles")).toBeChecked();
    expect(screen.getByLabelText("Pounds")).toBeChecked();
    fireEvent.click(screen.getByLabelText("Kilometers"));
    fireEvent.click(screen.getByRole("button", { name: "Continue" }));

    expect(
      await screen.findByRole("heading", {
        level: 1,
        name: "Your normal week",
      }),
    ).toBeInTheDocument();
    const monday = screen.getByRole("group", { name: "Mon" });
    expect(within(monday).getByLabelText("Run")).not.toBeChecked();
    expect(within(monday).getByText("Rest")).toBeInTheDocument();
    fireEvent.click(within(monday).getByLabelText("Lift"));
    fireEvent.change(screen.getByLabelText("Long run day"), {
      target: { value: "sunday" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Back" }));

    expect(await screen.findByLabelText("Kilometers")).toBeChecked();
    fireEvent.click(screen.getByRole("button", { name: "Continue" }));
    const lift = within(
      await screen.findByRole("group", { name: "Mon" }),
    ).getByLabelText("Lift");
    expect(lift).toBeChecked();
    expect(screen.getByLabelText("Long run day")).toHaveValue("sunday");
    expect(screen.getByLabelText("Max weekday session")).toHaveValue("60");
    expect(screen.getByLabelText("Max long run")).toHaveValue("150");
    fireEvent.click(screen.getByRole("button", { name: "Continue" }));

    fireEvent.click(await screen.findByLabelText("Kettlebell"));
    fireEvent.change(screen.getByLabelText("Add equipment"), {
      target: { value: " Sled " },
    });
    fireEvent.click(screen.getByRole("button", { name: "Add" }));
    expect(screen.getByLabelText("Sled")).toBeChecked();
    fireEvent.click(screen.getByRole("button", { name: "Back" }));
    fireEvent.click(await screen.findByRole("button", { name: "Continue" }));
    expect(await screen.findByLabelText("Kettlebell")).toBeChecked();
    expect(screen.getByLabelText("Dumbbells")).not.toBeChecked();
    fireEvent.click(screen.getByRole("button", { name: "Continue" }));

    expect(await screen.findByLabelText("Kettlebell swing")).toBeChecked();
    expect(screen.queryByLabelText("Copenhagen plank")).not.toBeInTheDocument();
    fireEvent.click(screen.getByLabelText("Dead bug"));
    fireEvent.click(screen.getByRole("button", { name: "Back" }));
    fireEvent.click(await screen.findByLabelText("Flat bench"));
    fireEvent.click(screen.getByRole("button", { name: "Continue" }));
    expect(await screen.findByLabelText("Copenhagen plank")).toBeChecked();
    expect(screen.getByLabelText("Dead bug")).not.toBeChecked();
    fireEvent.click(screen.getByRole("button", { name: "Continue" }));

    fireEvent.change(await screen.findByLabelText("Runs per week"), {
      target: { value: "5" },
    });
    expect(screen.getByLabelText("Weekly volume (km)")).toHaveValue("40.2");
    fireEvent.click(screen.getByRole("button", { name: "Back" }));
    fireEvent.click(await screen.findByRole("button", { name: "Continue" }));
    expect(await screen.findByLabelText("Runs per week")).toHaveValue("5");
    fireEvent.click(screen.getByRole("button", { name: "Continue" }));

    expect(
      await screen.findByRole("heading", { level: 1, name: STEP_7 }),
    ).toBeInTheDocument();
    await expect(settings.getBaseline()).resolves.toMatchObject({
      corrections: { ...NO_CORRECTIONS, runsPerWeek: 5 },
    });
    await expect(settings.getUnits()).resolves.toEqual({
      distance: "km",
      weight: "lb",
    });
    await expect(settings.getWeeklyTemplate()).resolves.toEqual({
      ...TEMPLATE,
      longRunDay: "sunday",
      liftingDays: ["monday", "tuesday", "thursday"],
    });
    await expect(settings.getHomeGym()).resolves.toEqual({
      catalog: GEAR,
      gear: ["kettlebell", "bench"],
      customGear: ["Sled"],
    });
    const approved = (await settings.getExercises())
      .filter((exercise) => exercise.approved)
      .map((exercise) => exercise.key);
    expect(approved).toEqual([
      "goblet_squat",
      "reverse_lunge",
      "kettlebell_swing",
      "copenhagen_plank",
      "push_up",
    ]);
  });

  it("shows where each proposed value comes from and keeps a correction", async () => {
    const settings = settingsWith();
    renderAt("/setup?step=6", { settings });

    expect(
      await screen.findByRole("region", { name: "Weekly miles" }),
    ).toBeInTheDocument();
    const value = (label: string): [string, string | null | undefined] => {
      const input = screen.getByLabelText(label);
      return [
        (input as HTMLInputElement).value,
        input.nextElementSibling?.textContent,
      ];
    };
    expect(value("Weekly volume (mi)")).toEqual(["25.0", "5-week average"]);
    expect(value("Runs per week")).toEqual(["4.0", "5-week average"]);
    expect(value("Longest run (mi)")).toEqual(["10.2", "Oct 25, 2026"]);
    expect(value("Easy pace (/mi)")).toEqual([
      "9:15",
      "Median of the slower half of your runs",
    ]);

    fireEvent.change(screen.getByLabelText("Longest run (mi)"), {
      target: { value: "12" },
    });
    fireEvent.change(screen.getByLabelText("Easy pace (/mi)"), {
      target: { value: "9.30" },
    });
    expect(value("Longest run (mi)")).toEqual([
      "12",
      "Your value · proposed 10.2",
    ]);
    expect(screen.getByLabelText("Easy pace (/mi)")).toBeInvalid();
    expect(screen.getByRole("button", { name: "Continue" })).toBeDisabled();
    fireEvent.change(screen.getByLabelText("Easy pace (/mi)"), {
      target: { value: "9:30" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Continue" }));
    expect(
      await screen.findByRole("heading", { level: 1, name: STEP_7 }),
    ).toBeInTheDocument();

    cleanup();
    renderAt("/setup?step=6", { settings });
    await screen.findByRole("region", { name: "Weekly miles" });
    expect(value("Longest run (mi)")).toEqual([
      "12.0",
      "Your value · proposed 10.2",
    ]);
    expect(value("Easy pace (/mi)")).toEqual([
      "9:30",
      "Your value · proposed 9:15",
    ]);
    expect(value("Weekly volume (mi)")).toEqual(["25.0", "5-week average"]);
  });

  it("asks for each value by hand with under 4 weeks of runs", async () => {
    const settings = settingsWith(undefined, undefined, {
      ...BASELINE,
      historyWeeks: 2,
      proposed: null,
    });
    renderAt("/setup?step=6", { settings });

    expect(await screen.findByRole("status")).toHaveTextContent(
      "fewer than 4 weeks",
    );
    const values: [string, string][] = [
      ["Weekly volume (mi)", "20"],
      ["Runs per week", "3"],
      ["Longest run (mi)", "8"],
    ];
    for (const [label, text] of values) {
      expect(screen.getByLabelText(label)).toHaveValue("");
      fireEvent.change(screen.getByLabelText(label), {
        target: { value: text },
      });
    }
    expect(screen.getByRole("button", { name: "Continue" })).toBeDisabled();
    fireEvent.change(screen.getByLabelText("Easy pace (/mi)"), {
      target: { value: "10:00" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Continue" }));

    expect(
      await screen.findByRole("heading", { level: 1, name: STEP_7 }),
    ).toBeInTheDocument();
    const { corrections } = await settings.getBaseline();
    expect(corrections.runsPerWeek).toBe(3);
    expect(corrections.weeklyDistanceM).toBeCloseTo(20 * METERS_PER_MILE);
    expect(corrections.easyPaceSPerKm).toBeCloseTo(
      600 / (METERS_PER_MILE / 1000),
    );
  });

  it("suggests only the exercises that the gear allows, with their groups", async () => {
    renderAt("/setup?step=5");

    const rows = within(
      await screen.findByRole("list", { name: "Exercises" }),
    ).getAllByRole("listitem");
    expect(rows.map((row) => row.textContent)).toEqual([
      "Reverse lungeLegs",
      "Dead bugCore",
      "Push-upUpper",
    ]);
  });

  it("ticks gear from the catalog when the runner adds it by name", async () => {
    renderAt("/setup?step=4");

    fireEvent.change(await screen.findByLabelText("Add equipment"), {
      target: { value: "flat BENCH" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Add" }));

    expect(screen.getByLabelText("Flat bench")).toBeChecked();
    expect(screen.getAllByRole("checkbox")).toHaveLength(GEAR.length);
  });

  it("shows why a weekly template with no run day does not save", async () => {
    renderAt("/setup?step=3");

    for (const day of ["Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]) {
      const group = await screen.findByRole("group", { name: day });
      fireEvent.click(within(group).getByLabelText("Run"));
    }
    fireEvent.click(screen.getByRole("button", { name: "Continue" }));

    expect(await screen.findByRole("alert")).toHaveTextContent(
      "Pick at least one run day.",
    );
    expect(
      screen.getByRole("heading", { level: 1, name: "Your normal week" }),
    ).toBeInTheDocument();
  });
});

describe("Garmin key form", () => {
  it("connects in setup step 1 and shows the expiry date", async () => {
    const calls: [string, string][] = [];
    const garmin = garminWith(NOT_CONNECTED, (apiKey, expiresOn) => {
      calls.push([apiKey, expiresOn]);
      return Promise.resolve(connectedFor(309));
    });
    renderAt("/setup", { garmin });
    expect(
      screen.getByRole("heading", { level: 1, name: "Connect Garmin" }),
    ).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Continue" })).toBeDisabled();

    enterKey("my-key", "2027-10-03");

    expect(await screen.findByRole("status")).toHaveTextContent(
      "Connected · key expires Oct 3, 2027",
    );
    expect(calls).toEqual([["my-key", "2027-10-03"]]);
    expect(screen.getByLabelText("Personal API key")).toHaveValue("");
    expect(screen.getByRole("button", { name: "Continue" })).toBeEnabled();
  });

  it("shows the error text when Garmin rejects the key", async () => {
    renderAt("/setup", { garmin: garminWith(NOT_CONNECTED) });

    enterKey("bad-key", "2027-10-03");

    expect(await screen.findByRole("alert")).toHaveTextContent(REJECTED);
    expect(screen.queryByRole("status")).not.toBeInTheDocument();
  });

  it("replaces the key in Settings and updates the warning", async () => {
    const garmin = garminWith(connectedFor(3, "2026-12-01"), () =>
      Promise.resolve(connectedFor(309)),
    );
    renderAt("/settings", { garmin });
    expect(await screen.findByRole("alert")).toHaveTextContent(
      "Garmin key expires in 3 days",
    );

    fireEvent.click(screen.getByRole("button", { name: "Replace key" }));
    enterKey("new-key", "2027-10-03");

    expect(
      await screen.findByText("Connected · key expires Oct 3, 2027"),
    ).toBeInTheDocument();
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
    expect(screen.queryByLabelText("Personal API key")).not.toBeInTheDocument();
  });

  it("keeps the form open with the error when a replacement is rejected", async () => {
    renderAt("/settings", { garmin: garminWith(connectedFor(309)) });

    fireEvent.click(await screen.findByRole("button", { name: "Replace key" }));
    enterKey("bad-key", "2027-10-03");

    expect(await screen.findByRole("alert")).toHaveTextContent(REJECTED);
    expect(screen.getByLabelText("Personal API key")).toBeInTheDocument();
    expect(
      screen.getByText("Connected · key expires Oct 3, 2027"),
    ).toBeInTheDocument();
  });
});

describe("Activities", () => {
  const run: ListedActivity = {
    garminId: 2,
    type: "run",
    name: "Easy run",
    startedAt: "2026-11-25T06:30:00",
    durationS: 2227,
    distanceM: 6470,
    averageHr: 138,
    thumbnail: [
      [40, -74],
      [40.01, -74.01],
      [40.02, -74],
    ],
    session: null,
    unplanned: false,
  };
  const lift: ListedActivity = {
    garminId: 1,
    type: "strength",
    name: "Lift A · legs + core",
    startedAt: "2026-11-24T18:00:00",
    durationS: 2472,
    distanceM: null,
    averageHr: 112,
    thumbnail: null,
    session: null,
    unplanned: false,
  };
  const synced: SyncStatus = {
    lastSyncedAt: "2026-11-29T16:12:00Z",
    lastAttemptAt: "2026-11-29T16:12:00Z",
    failed: false,
    error: null,
    nextSyncAt: "2026-11-29T16:42:00Z",
  };

  function listing(): ActivitiesClient & { calls: (string | null)[] } {
    const calls: (string | null)[] = [];
    const client = (since: string | null) => {
      calls.push(since);
      return Promise.resolve([run, lift]);
    };
    return Object.assign(client, { calls });
  }

  function rows(): string[] {
    return within(screen.getByRole("table"))
      .getAllByRole("row")
      .slice(1)
      .map((row) => row.textContent);
  }

  it("shows distances in miles and paces in minutes per mile", async () => {
    renderAt("/activities", { activities: listing(), sync: syncWith(synced) });

    expect(await screen.findByRole("table")).toBeInTheDocument();
    expect(rows()).toEqual([
      "Wed 11/25RunEasy run4.0237:079:14138",
      "Tue 11/24StrengthLift A · legs + coreGarmin strength activity—41:12—112",
    ]);
    // The run shows its route thumbnail, and the lift its type icon.
    const [runRow, liftRow] = within(screen.getByRole("table"))
      .getAllByRole("row")
      .slice(1);
    expect(runRow?.querySelector(".route-thumbnail polyline")).not.toBeNull();
    expect(liftRow?.querySelector(".route-thumbnail")).toBeNull();
    expect(
      screen.getByText("Showing 2 in the last 12 weeks"),
    ).toBeInTheDocument();
    expect(
      screen.getByText("Garmin · last poll 4:12 PM · next about 4:42 PM"),
    ).toBeInTheDocument();
  });

  it("shows distances and paces in kilometers when the runner picked them", async () => {
    const earlier = { ...run, garminId: 3, startedAt: "2026-11-23T06:30:00" };
    renderAt("/activities", {
      activities: () => Promise.resolve([run, lift, earlier]),
      settings: settingsWith({ distance: "km", weight: "kg" }),
    });

    expect(
      await screen.findByRole("img", { name: /Weekly kilometers/ }),
    ).toHaveAccessibleName(
      "Weekly kilometers for 12 weeks. This week 12.9 kilometers.",
    );
    expect(rows()[0]).toBe("Wed 11/25RunEasy run6.4737:075:44138");
    expect(screen.getByText("November").nextSibling).toHaveTextContent(
      "12.9 km",
    );
    const thisWeek = screen.getByRole("region", {
      name: "This week · Nov 23–29",
    });
    expect(thisWeek).toHaveTextContent("12.9 km · 3 activities");
    expect(thisWeek).toHaveTextContent("5:44 /km · 138 bpm");
  });

  it.each([
    ["Runs", "Easy run"],
    ["Strength", "Lift A · legs + core"],
  ])("shows only that type with the %s filter", async (filter, name) => {
    renderAt("/activities", { activities: listing() });
    await screen.findByRole("table");

    fireEvent.click(screen.getByRole("button", { name: filter }));

    expect(screen.getByRole("button", { name: filter })).toHaveAttribute(
      "aria-pressed",
      "true",
    );
    expect(rows()).toHaveLength(1);
    expect(rows()[0]).toContain(name);
  });

  it("searches by name", async () => {
    renderAt("/activities", { activities: listing() });
    await screen.findByRole("table");

    fireEvent.change(screen.getByLabelText("Search"), {
      target: { value: "LIFT" },
    });

    expect(rows()).toHaveLength(1);
    expect(rows()[0]).toContain("Lift A");
  });

  it("reads 12 weeks from a Monday, or all time", async () => {
    const activities = listing();
    const missed: (string | null)[] = [];
    renderAt("/activities", {
      activities,
      missed: (since) => {
        missed.push(since);
        return Promise.resolve([]);
      },
    });
    await screen.findByRole("table");

    fireEvent.change(screen.getByLabelText("Range"), {
      target: { value: "all" },
    });

    expect(
      await screen.findByText("Showing 2 of all time"),
    ).toBeInTheDocument();
    expect(activities.calls).toEqual(["2026-09-07", null]);
    expect(missed).toEqual(["2026-09-07", null]);
  });

  it("shows that the sync failed and keeps the old data", async () => {
    const failed = {
      ...synced,
      lastAttemptAt: "2026-11-29T16:42:00Z",
      failed: true,
      error: "Garmin is not reachable.",
    };
    renderAt("/activities", { activities: listing(), sync: syncWith(failed) });

    expect(await screen.findByRole("alert")).toHaveTextContent(
      "The last sync failed. Garmin is not reachable. Showing activities from the sync at 4:12 PM.",
    );
    expect(await screen.findByRole("table")).toBeInTheDocument();
  });

  it("syncs now, then shows the new sync time and reads the list again", async () => {
    const activities = listing();
    const later = {
      ...synced,
      lastSyncedAt: "2026-11-29T16:24:00Z",
      lastAttemptAt: "2026-11-29T16:24:00Z",
      nextSyncAt: "2026-11-29T16:54:00Z",
    };
    const sync: SyncClient = {
      get: () => Promise.resolve(synced),
      syncNow: () => Promise.resolve(later),
    };
    renderAt("/activities", { activities, sync });
    await screen.findByText("Garmin · last poll 4:12 PM · next about 4:42 PM");

    fireEvent.click(screen.getByRole("button", { name: "Sync now" }));

    expect(
      await screen.findByText(
        "Garmin · last poll 4:24 PM · next about 4:54 PM",
      ),
    ).toBeInTheDocument();
    expect(
      within(nav("Main")).getByText(/Garmin synced just now/),
    ).toBeInTheDocument();
    expect(activities.calls.length).toBeGreaterThanOrEqual(2);
  });

  it("shows the weekly run miles, this month and the weeks on the phone", async () => {
    const earlier = { ...run, garminId: 3, startedAt: "2026-11-23T06:30:00" };
    const october = {
      ...run,
      garminId: 4,
      startedAt: "2026-10-26T07:00:00",
      distanceM: 16093.44,
    };
    const activities = () => Promise.resolve([run, lift, earlier, october]);
    renderAt("/activities", { activities });

    const chart = await screen.findByRole("img", { name: /Weekly miles/ });
    expect(chart).toHaveAccessibleName(
      "Weekly miles for 12 weeks. This week 8 miles.",
    );
    expect(
      within(chart)
        .getAllByText(/./)
        .map((value) => value.textContent),
    ).toEqual(["0", "0", "0", "0", "0", "0", "0", "10", "0", "0", "0", "8"]);
    expect(screen.getByText("November").nextSibling).toHaveTextContent(
      "8.0 mi",
    );
    expect(
      screen.getByText("Runs", { selector: "dt" }).nextSibling,
    ).toHaveTextContent("2");
    expect(screen.getByText("Lifting").nextSibling).toHaveTextContent("1");

    const thisWeek = screen.getByRole("region", {
      name: "This week · Nov 23–29",
    });
    expect(thisWeek).toHaveTextContent("8.0 mi · 3 activities");
    expect(thisWeek).toHaveTextContent("9:14 /mi · 138 bpm");
    expect(thisWeek).toHaveTextContent("Garmin strength · 41 min");
    expect(
      screen.getByRole("region", { name: "Oct 26–Nov 1" }),
    ).toHaveTextContent("10.0 mi · 1 activity");
  });

  describe("with links to sessions", () => {
    const longRun: ActivitySession = {
      id: 7,
      on: "2026-11-25",
      kind: "run",
      runType: "long",
      description: "",
      distanceM: 9 * METERS_PER_MILE,
      state: "partial",
      manualLink: false,
    };
    const activities: ListedActivity[] = [
      {
        ...run,
        garminId: 6,
        name: "Extra run",
        startedAt: "2026-11-27T06:30:00",
        distanceM: 3 * METERS_PER_MILE,
        unplanned: true,
      },
      {
        ...run,
        garminId: 5,
        name: "Steady run",
        startedAt: "2026-11-26T06:30:00",
        distanceM: 5 * METERS_PER_MILE,
        session: {
          ...longRun,
          id: 8,
          runType: "easy",
          description: "Steady 5",
          distanceM: 5 * METERS_PER_MILE,
          state: "completed",
        },
      },
      {
        ...run,
        name: "Long run",
        distanceM: 7.1 * METERS_PER_MILE,
        session: longRun,
      },
      // A strength activity with a distance, linked to a lift that the runner also marked.
      {
        ...lift,
        distanceM: 1000,
        session: {
          ...longRun,
          id: 9,
          kind: "lift",
          runType: null,
          distanceM: null,
          state: "completed",
        },
      },
      // From before the first plan: no link, and not unplanned.
      {
        ...run,
        garminId: 3,
        name: "Old run",
        startedAt: "2026-11-23T06:30:00",
        distanceM: 2 * METERS_PER_MILE,
      },
    ];
    /** A missed run of 9 mi on the day of the first activity. */
    const missedRun: ActivitySession = {
      ...longRun,
      id: 10,
      on: "2026-11-27",
      runType: "easy",
      state: "missed",
    };
    const withMissed = {
      activities: () => Promise.resolve(activities),
      missed: () => Promise.resolve([missedRun]),
    };

    function names(): (string | null | undefined)[] {
      return table().map(
        (row) => row.querySelector(".activity-name")?.textContent,
      );
    }

    function table(): HTMLElement[] {
      return within(screen.getByRole("table")).getAllByRole("row").slice(1);
    }

    it("shows each activity's session and state, or that it is unplanned, and a missed session first on its day", async () => {
      const missedLift: ActivitySession = {
        ...missedRun,
        id: 11,
        on: "2026-11-16",
        kind: "lift",
        runType: null,
        description: "",
        distanceM: null,
      };
      renderAt("/activities", {
        ...withMissed,
        missed: () => Promise.resolve([missedRun, missedLift]),
      });
      await screen.findAllByText("No activity");

      const [missed, extra, steady, long, strength, old, lifting] = table();
      expect(missed).toHaveTextContent(
        "Fri 11/27Missed sessionNo activityDay ended with no activity————Easy run · 9.0 miMissed",
      );
      expect(missed?.querySelector("a")).toBeNull();
      expect(extra).toHaveTextContent(/Extra run.*Unplanned$/);
      expect(steady).toHaveTextContent(/Steady 5 · 5\.0 miCompleted$/);
      expect(long).toHaveTextContent(
        /Long run7\.1 of 9\.0 mi.*Long run · 9\.0 miPartial$/,
      );
      expect(strength).toHaveTextContent(/LiftingCompleted$/);
      expect(old).toHaveTextContent(/Old run.*138$/);
      expect(lifting).toHaveTextContent(
        "Mon 11/16Missed sessionNo activityDay ended with no activity————LiftingMissed",
      );
      expect(
        within(
          screen.getByRole("region", { name: "Last week · Nov 16–22" }),
        ).getByRole("article"),
      ).toHaveTextContent("Mon, Nov 16Lifting · no activityLiftingMissed—");
      const thisWeek = screen.getByRole("region", {
        name: "This week · Nov 23–29",
      });
      const cards = within(thisWeek).getAllByRole("article");
      expect(cards[0]).toHaveTextContent(
        "Fri, Nov 27Easy run · no activityPlan 9.0 miMissed—",
      );
      expect(cards[1]).toHaveTextContent("Unplanned");
      expect(cards[3]).toHaveTextContent("7.1 of 9.0 miPartial");
      expect(cards[4]).toHaveTextContent("Garmin strength · 41 minCompleted");
      expect(cards[5]).not.toHaveTextContent(/Unplanned|Completed|Partial/);
      expect(
        screen.getByText(
          "Showing 5 and 2 missed sessions in the last 12 weeks",
        ),
      ).toBeInTheDocument();
    });

    it("counts each run once in the weekly miles, linked or unplanned, and no strength or missed session", async () => {
      renderAt("/activities", withMissed);
      await screen.findByText("No activity");

      // 3 + 5 + 7.1 + 2 miles: the activities alone, not the 9 + 5 miles of their sessions, nor
      // the 9 miles of the missed run.
      expect(
        screen.getByRole("img", { name: /Weekly miles/ }),
      ).toHaveAccessibleName(
        "Weekly miles for 12 weeks. This week 17.1 miles.",
      );
      expect(
        screen.getByRole("region", { name: "This week · Nov 23–29" }),
      ).toHaveTextContent("17.1 mi · 5 activities");
      expect(screen.getByText("November").nextSibling).toHaveTextContent(
        "17.1 mi",
      );
      expect(
        screen.getByText("Runs", { selector: "dt" }).nextSibling,
      ).toHaveTextContent("4");
    });

    it.each([
      ["Unplanned", ["Extra run"]],
      ["Strength", ["Lift A · legs + core"]],
      ["Runs", ["Extra run", "Steady run", "Long run", "Old run"]],
      ["Partial or missed", ["No activity", "Long run"]],
    ])("shows only the %s rows with that filter", async (filter, shown) => {
      renderAt("/activities", withMissed);
      await screen.findByText("No activity");

      fireEvent.click(screen.getByRole("button", { name: filter }));

      expect(names()).toEqual(shown);
      expect(
        within(screen.getByRole("table"))
          .queryAllByRole("link")
          .map((link) => link.textContent),
      ).toEqual(shown.filter((name) => name !== "No activity"));
    });

    it("shows the partial activities and the missed sessions on the phone with that filter", async () => {
      renderAt("/activities", withMissed);
      await screen.findByText("No activity");

      fireEvent.click(
        screen.getByRole("button", { name: "Partial or missed" }),
      );

      const cards = screen.getAllByRole("article");
      expect(
        cards.map((card) => card.querySelector(".activity-name")?.textContent),
      ).toEqual(["Easy run · no activity", "Long run"]);
      expect(
        screen.getByRole("region", { name: "This week · Nov 23–29" }),
      ).toHaveTextContent("7.1 mi · 1 activity");
    });

    it("says when no session is partial or missed", async () => {
      renderAt("/activities", {
        activities: () => Promise.resolve([run, lift]),
      });
      await screen.findByRole("table");

      fireEvent.click(
        screen.getByRole("button", { name: "Partial or missed" }),
      );

      expect(screen.queryByRole("table")).toBeNull();
      expect(screen.queryByRole("article")).toBeNull();
      expect(
        screen.getByText("No partial or missed sessions in this range."),
      ).toBeInTheDocument();
    });

    it("searches a missed session by the name of its session", async () => {
      renderAt("/activities", withMissed);
      await screen.findByText("No activity");

      fireEvent.change(screen.getByLabelText("Search"), {
        target: { value: "EASY" },
      });

      expect(names()).toEqual(["No activity"]);
      fireEvent.change(screen.getByLabelText("Search"), {
        target: { value: "steady" },
      });
      expect(names()).toEqual(["Steady run"]);
    });

    it("shows the activities when the missed sessions cannot be read", async () => {
      renderAt("/activities", {
        activities: () => Promise.resolve(activities),
        missed: () => Promise.reject(new Error("Database unavailable")),
      });

      expect(await screen.findByRole("alert")).toHaveTextContent(
        "Missed sessions are not shown. Database unavailable",
      );
      expect(table()).toHaveLength(5);
      expect(
        screen.getByRole("img", { name: /Weekly miles/ }),
      ).toBeInTheDocument();
    });

    it("reads the missed sessions again after a sync, so a run uploaded late takes its row away", async () => {
      let sessions = [missedRun];
      const sync: SyncClient = {
        get: () => Promise.resolve(synced),
        syncNow: () =>
          Promise.resolve({ ...synced, lastSyncedAt: "2026-11-29T16:24:00Z" }),
      };
      renderAt("/activities", {
        activities: () => Promise.resolve(activities),
        missed: () => Promise.resolve(sessions),
        sync,
      });
      await screen.findByText("No activity");

      sessions = [];
      fireEvent.click(screen.getByRole("button", { name: "Sync now" }));

      await waitFor(() => {
        expect(screen.queryByText("No activity")).toBeNull();
      });
      expect(table()).toHaveLength(5);
    });
  });
});

describe("Run review", () => {
  const run: Activity = {
    garminId: 24951635703,
    type: "run",
    name: "1 km repeats",
    startedAt: "2026-11-03T06:08:04",
    durationS: 2291,
    distanceM: 6946.71,
    averageHr: 153,
  };
  const intervals: RunReview = {
    activity: run,
    file: "read",
    totals: { maxHr: 175, ascentM: 26, cadenceSpm: 162 },
    laps: [
      {
        name: "Warm-up",
        distanceM: 1609.34,
        timerS: 576,
        averageHr: 131,
        score: null,
      },
      {
        name: "Rep 1",
        distanceM: 997.79,
        timerS: 286.7,
        averageHr: 161,
        score: null,
      },
      {
        name: "Cool-down",
        distanceM: 0,
        timerS: 2,
        averageHr: null,
        score: null,
      },
    ],
    splits: [
      {
        distanceM: 1609.344,
        timerS: 575,
        averageHr: 132,
        elevationChangeM: -2,
      },
      {
        distanceM: 1609.344,
        timerS: 483,
        averageHr: 163,
        elevationChangeM: 1.3,
      },
      {
        distanceM: 674.6,
        timerS: 233,
        averageHr: null,
        elevationChangeM: null,
      },
    ],
    kmSplits: [
      { distanceM: 1000, timerS: 330, averageHr: 131, elevationChangeM: -1.2 },
      { distanceM: 1000, timerS: 290, averageHr: 160, elevationChangeM: 0.8 },
      {
        distanceM: 420.5,
        timerS: 140,
        averageHr: null,
        elevationChangeM: null,
      },
    ],
    route: null,
    chart: [],
    hrZones: null,
    session: null,
    unplanned: false,
    repZone: null,
    linkable: false,
    lapSteps: null,
    efforts: [],
  };

  function reviewOf(review: RunReview): RunReviewClient & { ids: number[] } {
    const ids: number[] = [];
    const client = (garminId: number) => {
      ids.push(garminId);
      return Promise.resolve(review);
    };
    return Object.assign(client, { ids });
  }

  function summary(): string[] {
    return screen.getAllByRole("definition").map((value) => value.textContent);
  }

  it("shows the summary, the file totals, the laps and the mile splits", async () => {
    const review = reviewOf(intervals);
    renderAt("/activities/24951635703", { review });

    expect(
      await screen.findByRole("heading", { name: "1 km repeats" }),
    ).toBeInTheDocument();
    expect(review.ids).toEqual([24951635703]);
    expect(
      screen.getByText(/Tue Nov 3 · 6:08 AM · Garmin/),
    ).toBeInTheDocument();
    expect(summary()).toEqual([
      "4.32 mi",
      "38:11",
      "8:51 /mi",
      "153 bpm",
      "175 bpm",
      "85 ft",
      "162 spm",
    ]);
    expect(screen.queryByRole("tab")).not.toBeInTheDocument();
    expect(screen.getByText("This run has no GPS route.")).toBeInTheDocument();
    expect(
      screen.queryByRole("region", { name: "Best efforts" }),
    ).not.toBeInTheDocument();
    expect(screen.getByText("3 laps")).toBeInTheDocument();
    const laps = within(screen.getByRole("table"))
      .getAllByRole("row")
      .slice(1)
      .map((row) => row.textContent);
    expect(laps).toEqual([
      "Warm-up1.009:369:36131",
      "Rep 10.624:477:42161",
      "Cool-down0.000:02——",
    ]);
    const splits = within(screen.getByRole("region", { name: "Mile splits" }))
      .getAllByRole("listitem")
      .map((row) => row.textContent);
    expect(splits).toEqual(["19:35132−7", "28:03163+4", "0.429:16——"]);
    expect(
      screen.getByRole("link", { name: "Open in Garmin Connect" }),
    ).toHaveAttribute(
      "href",
      "https://connect.garmin.com/modern/activity/24951635703",
    );
    expect(
      screen.queryByRole("region", { name: "Route map" }),
    ).not.toBeInTheDocument();
  });

  it("shows the best efforts with a rank in the top 10 or an exclusion", async () => {
    const efforts: RunReview["efforts"] = [
      {
        distance: "quarter_mile",
        distanceM: 402.336,
        elapsedS: 81.4,
        excluded: true,
        rank: null,
      },
      {
        distance: "mile",
        distanceM: 1609.344,
        elapsedS: 483,
        excluded: false,
        rank: null,
      },
      {
        distance: "5k",
        distanceM: 5000,
        elapsedS: 1500,
        excluded: false,
        rank: 3,
      },
    ];
    renderAt("/activities/1", { review: reviewOf({ ...intervals, efforts }) });

    const section = await screen.findByRole("region", { name: "Best efforts" });
    const rows = within(section)
      .getAllByRole("listitem")
      .map((row) => row.textContent);
    expect(rows).toEqual([
      "¼ mi1:215:26 /miExcluded",
      "1 mi8:038:03 /mi",
      "5K25:008:03 /mi#3 all time",
    ]);
    expect(
      within(section).getByRole("link", { name: "All records" }),
    ).toHaveAttribute("href", "/records");
  });

  it("shows the summary, the laps and the splits in kilometers when the runner picked them", async () => {
    renderAt("/activities/24951635703", {
      review: reviewOf(intervals),
      settings: settingsWith({ distance: "km", weight: "kg" }),
    });

    await waitFor(() => {
      expect(summary()).toEqual([
        "6.95 km",
        "38:11",
        "5:30 /km",
        "153 bpm",
        "175 bpm",
        "26 m",
        "162 spm",
      ]);
    });
    const table = within(screen.getByRole("table"));
    expect(table.getByRole("columnheader", { name: "Km" })).toBeInTheDocument();
    expect(
      table
        .getAllByRole("row")
        .slice(1)
        .map((row) => row.textContent),
    ).toEqual([
      "Warm-up1.619:365:58131",
      "Rep 11.004:474:47161",
      "Cool-down0.000:02——",
    ]);
    const splits = within(
      screen.getByRole("region", { name: "Kilometer splits" }),
    )
      .getAllByRole("listitem")
      .map((row) => row.textContent);
    expect(splits).toEqual(["15:30131−1", "24:50160+1", "0.425:33——"]);
    expect(screen.queryByText("Mile splits")).not.toBeInTheDocument();
  });

  const route: Route = {
    points: [
      { lat: 40, lon: -74, band: 0 },
      { lat: 40.001, lon: -74, band: 1 },
      { lat: 40.002, lon: -74, band: 2 },
    ],
    paceBounds: [450 / METERS_PER_MILE, 540 / METERS_PER_MILE],
  };

  it("shows the route with the pace legend, the credit and zoom", async () => {
    zooms.length = 0;
    renderAt("/activities/1", { review: reviewOf({ ...intervals, route }) });

    const map = within(
      await screen.findByRole("region", { name: "Route map" }),
    );
    expect(map.getByText("Map of 3 points")).toBeInTheDocument();
    expect(
      within(map.getByRole("list", { name: "Pace" }))
        .getAllByRole("listitem")
        .map((item) => item.textContent),
    ).toEqual(["> 9:00", "7:30–9:00", "< 7:30 /mi"]);
    expect(map.getAllByRole("link").map((link) => link.textContent)).toEqual([
      "© OpenFreeMap",
      "© OpenMapTiles",
      "© OpenStreetMap",
    ]);
    // The buttons work once the map is ready.
    const zoomIn = map.getByRole("button", { name: "Zoom in" });
    await waitFor(() => {
      expect(zoomIn).toBeEnabled();
    });
    fireEvent.click(zoomIn);
    fireEvent.click(map.getByRole("button", { name: "Zoom out" }));
    expect(zooms).toEqual(["in", "out"]);
  });

  it("shows the pace legend in kilometers when the runner picked them", async () => {
    renderAt("/activities/1", {
      review: reviewOf({ ...intervals, route }),
      settings: settingsWith({ distance: "km", weight: "kg" }),
    });

    const legend = await screen.findByRole("list", { name: "Pace" });
    await waitFor(() => {
      expect(
        within(legend)
          .getAllByRole("listitem")
          .map((item) => item.textContent),
      ).toEqual(["> 5:36", "4:40–5:36", "< 4:40 /km"]);
    });
  });

  it("shows one pace range for a run at an even pace", async () => {
    renderAt("/activities/1", {
      review: reviewOf({ ...intervals, route: { ...route, paceBounds: null } }),
    });

    const legend = await screen.findByRole("list", { name: "Pace" });
    expect(legend).toHaveTextContent("Even pace");
    expect(within(legend).getAllByRole("listitem")).toHaveLength(1);
  });

  it("shows a strength activity with no lap table", async () => {
    const lift: Activity = {
      ...run,
      type: "strength",
      name: "Strength",
      distanceM: null,
    };
    renderAt("/activities/1", {
      review: reviewOf({
        activity: lift,
        file: "none",
        totals: null,
        laps: [],
        splits: [],
        kmSplits: [],
        route: null,
        chart: [],
        hrZones: null,
        session: null,
        unplanned: false,
        repZone: null,
        linkable: false,
        lapSteps: null,
        efforts: [],
      }),
    });

    expect(
      await screen.findByRole("heading", { name: "Strength" }),
    ).toBeInTheDocument();
    expect(summary()).toEqual(["38:11", "153 bpm"]);
    expect(screen.queryByRole("table")).not.toBeInTheDocument();
    expect(screen.queryByText(/no lap data/)).not.toBeInTheDocument();
    expect(screen.queryByText("Mile splits")).not.toBeInTheDocument();
  });

  it.each([
    ["none", "This activity has no lap data."],
    [
      "unavailable",
      "Garmin could not send the activity file. Open this activity again later.",
    ],
  ] as const)(
    "explains a run with no laps when the file is %s",
    async (file, text) => {
      renderAt("/activities/1", {
        review: reviewOf({
          activity: run,
          file,
          totals: null,
          laps: [],
          splits: [],
          kmSplits: [],
          route: null,
          chart: [],
          hrZones: null,
          session: null,
          unplanned: false,
          repZone: null,
          linkable: false,
          lapSteps: null,
          efforts: [],
        }),
      });

      expect(await screen.findByText(text)).toBeInTheDocument();
      expect(screen.queryByRole("table")).not.toBeInTheDocument();
      expect(summary()).toEqual(["4.32 mi", "38:11", "8:51 /mi", "153 bpm"]);
    },
  );

  it("opens from the activity list and links back", async () => {
    renderAt("/activities", {
      activities: () =>
        Promise.resolve([
          { ...run, thumbnail: null, session: null, unplanned: false },
        ]),
      review: reviewOf(intervals),
    });

    // The desktop table and the phone cards both link to it.
    const [link] = await screen.findAllByRole("link", { name: "1 km repeats" });
    if (link === undefined) throw new Error("No link to the review.");
    fireEvent.click(link);

    expect(
      await screen.findByRole("heading", { name: "1 km repeats" }),
    ).toBeInTheDocument();
    const main = within(screen.getByRole("main"));
    fireEvent.click(main.getByRole("link", { name: "Activities" }));
    expect(await screen.findByRole("table")).toBeInTheDocument();
  });

  it("shows every section on one page in order, with the full title in its tooltip", async () => {
    const long =
      "Cruise intervals 3 × 1.5 mi with a long name that Garmin keeps";
    renderAt("/activities/1", {
      review: reviewOf({
        ...scored,
        activity: { ...run, name: long },
        route,
        chart,
        hrZones,
      }),
    });

    const title = await screen.findByRole("heading", { level: 1 });
    expect(title).toHaveAttribute("title", long);
    expect(
      screen
        .getAllByRole("heading", { level: 2 })
        .map((heading) => heading.textContent),
    ).toEqual([
      "Reps vs pace zone",
      "Time in HR zones",
      "Laps & splits",
      "Laps · from activity file",
      "Mile splits",
      "Charts",
      "Pace · Heart rate · Elevation",
    ]);
    expect(
      screen.getByRole("region", { name: "Route map" }),
    ).toBeInTheDocument();
  });

  const chart = [0, 800, 1600, 2400].map((distanceM, index) => ({
    distanceM,
    paceSPerM: (480 - index * 10) / METERS_PER_MILE,
    heartRate: 140 + index * 10,
    altitudeM: 200 + index,
  }));
  const hrZones = [
    { zone: 1, floorBpm: null, ceilingBpm: 130, timeS: 0 },
    { zone: 2, floorBpm: 130, ceilingBpm: 145, timeS: 1000 },
    { zone: 3, floorBpm: 145, ceilingBpm: 160, timeS: 1000 },
    { zone: 4, floorBpm: 160, ceilingBpm: 170, timeS: 291 },
    { zone: 5, floorBpm: 170, ceilingBpm: null, timeS: 0 },
  ];

  it("reads pace, heart rate and elevation at the cursor on the Charts tab", async () => {
    renderAt("/activities/1", {
      review: reviewOf({ ...intervals, chart, hrZones }),
    });

    const charts = within(
      await screen.findByRole("region", {
        name: "Pace, heart rate and elevation",
      }),
    );
    expect(
      charts.getByText("Move along the chart to read the values."),
    ).toBeInTheDocument();
    const cursor = charts.getByRole("slider", { name: "Cursor along the run" });
    fireEvent.keyDown(cursor, { key: "ArrowRight" });
    fireEvent.keyDown(cursor, { key: "ArrowRight" });
    expect(
      charts.getByText("Cursor · mile 0.50 · 7:50 /mi · 150 bpm · 659 ft"),
    ).toBeInTheDocument();
    fireEvent.keyDown(cursor, { key: "End" });
    expect(cursor).toHaveAttribute(
      "aria-valuetext",
      "mile 1.49, 7:30 /mi, 170 bpm, 666 ft",
    );
    const rows = within(
      screen.getByRole("region", { name: "Heart rate zones" }),
    )
      .getAllByRole("listitem")
      .map((row) => row.textContent);
    expect(rows).toEqual([
      "Z1< 130 bpm0:000%",
      "Z2130–144 bpm16:4044%",
      "Z3145–159 bpm16:4043%",
      "Z4160–169 bpm4:5113%",
      "Z5170+ bpm0:000%",
    ]);
  });

  it("reads the charts in kilometers when the runner picked them", async () => {
    renderAt("/activities/1", {
      review: reviewOf({ ...intervals, chart, hrZones }),
      settings: settingsWith({ distance: "km", weight: "kg" }),
    });

    const charts = within(
      await screen.findByRole("region", {
        name: "Pace, heart rate and elevation",
      }),
    );
    await waitFor(() => {
      expect(charts.getByText("0 km")).toBeInTheDocument();
    });
    const cursor = charts.getByRole("slider", { name: "Cursor along the run" });
    fireEvent.keyDown(cursor, { key: "ArrowRight" });
    fireEvent.keyDown(cursor, { key: "ArrowRight" });
    expect(
      charts.getByText("Cursor · km 0.80 · 4:52 /km · 150 bpm · 201 m"),
    ).toBeInTheDocument();
    fireEvent.keyDown(cursor, { key: "End" });
    expect(cursor).toHaveAttribute(
      "aria-valuetext",
      "km 2.40, 4:40 /km, 170 bpm, 203 m",
    );
    expect(cursor).toHaveAttribute("aria-valuenow", "2.4");
  });

  it("shows pace and elevation for a run with no heart rate", async () => {
    const noHr = chart.map((point) => ({ ...point, heartRate: null }));
    renderAt("/activities/1", {
      review: reviewOf({ ...intervals, chart: noHr, hrZones: null }),
    });

    const cursor = await screen.findByRole("slider");
    fireEvent.keyDown(cursor, { key: "Home" });
    expect(cursor).toHaveAttribute(
      "aria-valuetext",
      "mile 0.00, 8:00 /mi, 656 ft",
    );
    expect(
      screen.getByRole("heading", { name: "Pace · Elevation" }),
    ).toBeInTheDocument();
    expect(
      screen.getByText("This run has no heart rate data."),
    ).toBeInTheDocument();
    expect(
      screen.queryByRole("region", { name: "Heart rate zones" }),
    ).not.toBeInTheDocument();
  });

  it("shows the error for an unknown activity", async () => {
    renderAt("/activities/3");

    expect(await screen.findByRole("alert")).toHaveTextContent(
      "No such activity.",
    );
  });

  const cruise: ActivitySession = {
    id: 7,
    on: "2026-11-03",
    kind: "run",
    runType: "threshold",
    description: "Cruise intervals",
    distanceM: 5 * METERS_PER_MILE,
    state: "completed",
    manualLink: false,
  };
  /**
   * Four 1 km reps: in zone, 5 s/mi (3.1 s/km) fast, 6 s/mi (3.7 s/km) slow and 0.3 s/mi
   * (0.2 s/km) fast.
   */
  const scored: RunReview = {
    ...intervals,
    laps: [
      { ...lap("Warm-up", 1609.34, 576), score: null },
      {
        ...lap("Rep 1", 1000, 275),
        score: { verdict: "in_zone", offSPerKm: 0 },
      },
      { ...lap("Recovery", 400, 150), score: null },
      {
        ...lap("Rep 2", 1000, 266.9),
        score: { verdict: "fast", offSPerKm: 3.107 },
      },
      {
        ...lap("Rep 3", 1000, 283.7),
        score: { verdict: "slow", offSPerKm: 3.728 },
      },
      {
        ...lap("Rep 4", 1000, 269.8),
        score: { verdict: "fast", offSPerKm: 0.2 },
      },
    ],
    session: cruise,
    repZone: { name: "threshold", slowSPerKm: 280, fastSPerKm: 270 },
  };

  function lap(name: string, distanceM: number, timerS: number): ReviewLap {
    return { name, distanceM, timerS, averageHr: 160, score: null };
  }

  function reps(): string[] {
    const region = screen.getByRole("region", {
      name: "Reps against the pace zone",
    });
    return within(region)
      .getAllByRole("listitem")
      .map((row) => row.textContent);
  }

  it("shows the linked session and each rep in zone, fast or slow", async () => {
    renderAt("/activities/1", { review: reviewOf(scored) });

    const card = await screen.findByRole("region", { name: "Linked session" });
    expect(card).toHaveTextContent(
      "CompletedTue · Cruise intervals · plan 5.0 mi · did 4.32 · auto link",
    );
    expect(screen.getByText("T · 7:15–7:31 /mi")).toBeInTheDocument();
    expect(reps()).toEqual([
      "Rep 17:23In zone",
      "Rep 27:105 s fast",
      "Rep 37:376 s slow",
      "Rep 47:14<1 s fast",
    ]);
    const table = within(screen.getByRole("table"));
    expect(
      table.getByRole("columnheader", { name: "Result" }),
    ).toBeInTheDocument();
    expect(
      table
        .getAllByRole("row")
        .slice(1)
        .map((row) => row.lastChild?.textContent),
    ).toEqual(["—", "In zone", "—", "5 s fast", "6 s slow", "<1 s fast"]);
  });

  const tempoLaps: ReviewLap[] = [
    lap("Lap 1", 804.67, 272),
    lap("Lap 2", 1609.34, 472),
    lap("Lap 3", 820.76, 240),
    lap("Lap 4", 1609.34, 566),
    lap("Lap 5", 64.37, 21),
  ];
  const tempoStep = (
    name: string,
    laps: number[],
    kind: ReviewStep["kind"],
  ): ReviewStep => ({
    kind,
    name,
    plannedM: 1207,
    zone: kind === "rep" ? "threshold" : "easy",
    laps,
    distanceM: laps.reduce((sum, i) => sum + (tempoLaps[i]?.distanceM ?? 0), 0),
    timerS: laps.reduce((sum, i) => sum + (tempoLaps[i]?.timerS ?? 0), 0),
    averageHr: 150,
    score: kind === "rep" ? { verdict: "in_zone", offSPerKm: 0 } : null,
  });
  const tempo: RunReview = {
    ...intervals,
    laps: tempoLaps,
    session: cruise,
    repZone: { name: "threshold", slowSPerKm: 315, fastSPerKm: 300 },
    lapSteps: {
      match: "automatic",
      steps: [
        tempoStep("Warm-up", [0], "warmup"),
        tempoStep("Threshold", [1, 2], "rep"),
        tempoStep("Cool-down", [3, 4], "cooldown"),
      ],
      matching: [0, 1, 1, 2, 2],
    },
  };

  function rowHeaders(region: HTMLElement): string[] {
    return within(region)
      .getAllByRole("rowheader")
      .map((cell) => cell.textContent);
  }

  it("shows the laps grouped by the steps they match and scores each rep", async () => {
    renderAt("/activities/1", { review: reviewOf(tempo) });

    const card = await screen.findByRole("region", { name: "Laps by step" });
    expect(card).toHaveTextContent("Matched automatically");
    expect(rowHeaders(card)).toEqual([
      "Warm-upLap 1 · E",
      "Lap 1",
      "ThresholdLaps 2–3 · T",
      "Lap 2",
      "Lap 3",
      "Cool-downLaps 4–5 · E",
      "Lap 4",
      "Lap 5",
    ]);
    expect(reps()).toEqual(["Threshold7:52In zone"]);
  });

  it("shows the plain laps and says so when they do not fit the steps", async () => {
    const lapSteps = tempo.lapSteps;
    if (lapSteps === null) throw new Error("tempo has steps");
    renderAt("/activities/1", {
      review: reviewOf({
        ...tempo,
        repZone: null,
        lapSteps: { ...lapSteps, match: "none" },
      }),
    });

    const card = await screen.findByRole("region", { name: "Laps by step" });
    expect(card).toHaveTextContent("Not matched");
    expect(within(card).getByRole("note")).toHaveTextContent(
      "These laps don't fit the steps",
    );
    expect(rowHeaders(card)).toEqual([
      "Lap 1",
      "Lap 2",
      "Lap 3",
      "Lap 4",
      "Lap 5",
    ]);
  });

  it("changes the laps of a step by hand and goes back to the review", async () => {
    const saved: number[][] = [];
    const lapSteps: LapStepsClient = {
      save: (_garminId, matching) => {
        saved.push(matching);
        return Promise.resolve(tempo);
      },
      reset: () => Promise.resolve(tempo),
    };
    renderAt("/activities/1", { review: reviewOf(tempo), lapSteps });

    fireEvent.click(
      await screen.findByRole("link", { name: "Change laps of steps" }),
    );
    expect(
      await screen.findByRole("heading", { name: "Change laps of steps" }),
    ).toBeInTheDocument();
    const lap2 = screen.getByRole("combobox", { name: "Step of Lap 2" });
    expect(
      within(lap2)
        .getAllByRole("option")
        .map((option) => option.textContent),
    ).toEqual(["Warm-up", "Threshold"]);
    expect(
      screen.queryByRole("button", { name: "Reset to automatic" }),
    ).not.toBeInTheDocument();
    fireEvent.change(screen.getByRole("combobox", { name: "Step of Lap 3" }), {
      target: { value: "2" },
    });
    expect(screen.getByRole("region", { name: "Threshold" })).toHaveTextContent(
      "1.00 of 0.75 mi · Lap 2",
    );
    fireEvent.click(screen.getByRole("button", { name: "Save" }));

    expect(
      await screen.findByRole("region", { name: "Laps by step" }),
    ).toBeInTheDocument();
    expect(saved).toEqual([[0, 1, 2, 2, 2]]);
  });

  it("resets a matching by hand to the automatic one", async () => {
    const lapSteps = tempo.lapSteps;
    if (lapSteps === null) throw new Error("tempo has steps");
    const resets: number[] = [];
    renderAt("/activities/1/lap-steps", {
      review: reviewOf({
        ...tempo,
        lapSteps: { ...lapSteps, match: "manual" },
      }),
      lapSteps: {
        save: () => Promise.resolve(tempo),
        reset: (garminId) => {
          resets.push(garminId);
          return Promise.resolve(tempo);
        },
      },
    });

    fireEvent.click(
      await screen.findByRole("button", { name: "Reset to automatic" }),
    );

    expect(
      await screen.findByRole("region", { name: "Laps by step" }),
    ).toBeInTheDocument();
    expect(resets).toEqual([1]);
  });

  it("shows the seconds off the zone per kilometer when the runner picked them", async () => {
    renderAt("/activities/1", {
      review: reviewOf(scored),
      settings: settingsWith({ distance: "km", weight: "kg" }),
    });

    await waitFor(() => {
      expect(screen.getByText("T · 4:30–4:40 /km")).toBeInTheDocument();
    });
    expect(reps()).toEqual([
      "Rep 14:35In zone",
      "Rep 24:273 s fast",
      "Rep 34:444 s slow",
      "Rep 44:30<1 s fast",
    ]);
    expect(
      screen.getByRole("region", { name: "Linked session" }),
    ).toHaveTextContent("plan 8.0 km · did 6.95");
  });

  it.each([
    [
      "an unplanned run",
      { ...intervals, unplanned: true },
      "UnplannedNo session · counts toward load",
    ],
    [
      "a run linked to an easy run",
      {
        ...intervals,
        session: { ...cruise, runType: "easy", description: "" },
      },
      "CompletedTue · Easy run · plan 5.0 mi · did 4.32 · auto link",
    ],
    [
      "a run whose file Garmin could not send",
      { ...intervals, file: "unavailable", laps: [], session: cruise },
      "CompletedTue · Cruise intervals · plan 5.0 mi · did 4.32 · auto link",
    ],
    [
      "a strength activity linked to a lift",
      {
        ...intervals,
        activity: { ...run, type: "strength", distanceM: null },
        file: "none",
        laps: [],
        session: { ...cruise, kind: "lift", runType: null, distanceM: null },
      },
      "CompletedTue · Lifting · did 38 min · auto link",
    ],
  ] satisfies [string, RunReview, string][])(
    "shows %s with no reps",
    async (_name, review, text) => {
      renderAt("/activities/1", { review: reviewOf(review) });

      expect(
        await screen.findByRole("region", { name: "Linked session" }),
      ).toHaveTextContent(text);
      expect(
        screen.queryByRole("region", { name: "Reps against the pace zone" }),
      ).not.toBeInTheDocument();
      expect(
        screen.queryByRole("columnheader", { name: "Result" }),
      ).not.toBeInTheDocument();
    },
  );

  it("shows no linked session for a run from before the first plan", async () => {
    renderAt("/activities/1", { review: reviewOf(intervals) });

    expect(
      await screen.findByRole("heading", { name: "1 km repeats" }),
    ).toBeInTheDocument();
    expect(
      screen.queryByRole("region", { name: "Linked session" }),
    ).not.toBeInTheDocument();
  });

  const linked: RunReview = { ...intervals, session: cruise, linkable: true };
  const removal: LinkPreview = {
    activities: [{ garminId: run.garminId, name: run.name, session: null }],
    sessions: [
      {
        before: "completed",
        session: { ...cruise, state: "missed" },
        activityName: null,
      },
    ],
  };

  function lines(dialog: HTMLElement): string[] {
    return within(dialog)
      .getAllByRole("listitem")
      .map((line) => line.textContent);
  }

  async function openRemoval(clients: Clients): Promise<HTMLElement> {
    renderAt("/activities/1", { review: reviewOf(linked), ...clients });
    fireEvent.click(await screen.findByRole("button", { name: "Change link" }));
    const dialog = screen.getByRole("dialog", { name: "Link to a session" });
    // The choices fail to load in these tests: the removal does not need them.
    await within(dialog).findByRole("alert");
    fireEvent.click(
      within(dialog).getByRole("button", { name: "Remove link" }),
    );
    return screen.findByRole("dialog", { name: "Remove this link?" });
  }

  it("removes a link after it shows what the removal changes, then shows what was saved", async () => {
    // Another run of that day took the freed session between the preview and the save.
    const saved: LinkPreview = {
      activities: [
        ...removal.activities,
        { garminId: 99, name: "Second run", session: cruise },
      ],
      sessions: [
        { before: "completed", session: cruise, activityName: "Second run" },
      ],
    };
    const links = linksWith({
      preview: () => Promise.resolve(removal),
      save: () => Promise.resolve(saved),
    });
    const dialog = await openRemoval({
      review: vi
        .fn<RunReviewClient>()
        .mockResolvedValueOnce({
          ...linked,
          session: { ...cruise, manualLink: true },
        })
        .mockResolvedValue({ ...linked, session: null, unplanned: true }),
      links,
    });

    expect(
      screen.getByRole("region", { name: "Linked session" }),
    ).toHaveTextContent("manual link");
    await waitFor(() => {
      expect(lines(dialog)).toEqual([
        "ActivityBecomes unplanned. It still counts toward your load.",
        "SessionTue · Cruise intervals becomes missed.",
      ]);
    });
    expect(links.saves).toEqual([]);
    fireEvent.click(
      within(dialog).getByRole("button", { name: "Remove link" }),
    );

    expect(
      await screen.findByRole("heading", { name: "Link removed" }),
    ).toBeInTheDocument();
    expect(links.saves).toEqual([[run.garminId, null]]);
    expect(lines(dialog)).toEqual([
      "ActivityBecomes unplanned. It still counts toward your load.",
      "ActivitySecond run links to Tue · Cruise intervals.",
      "SessionTue · Cruise intervals stays completed.",
    ]);
    const card = within(screen.getByRole("region", { name: "Linked session" }));
    expect(await card.findByText("Unplanned")).toBeInTheDocument();
    expect(card.getByRole("button")).toHaveAccessibleName("Link to a session");
    fireEvent.click(within(dialog).getByRole("button", { name: "Done" }));
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
  });

  it.each(["Close", "Escape"])(
    "closes the removal with %s and saves nothing",
    async (how) => {
      const links = linksWith({ preview: () => Promise.resolve(removal) });
      const dialog = await openRemoval({ links });

      if (how === "Escape") fireEvent.keyDown(document, { key: "Escape" });
      else fireEvent.click(within(dialog).getByRole("button", { name: how }));

      expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
      expect(links.saves).toEqual([]);
    },
  );

  it("goes back from the removal to the choice of a session", async () => {
    const links = linksWith({ preview: () => Promise.resolve(removal) });
    const dialog = await openRemoval({ links });

    fireEvent.click(within(dialog).getByRole("button", { name: "Back" }));

    expect(
      screen.getByRole("dialog", { name: "Link to a session" }),
    ).toBeInTheDocument();
    expect(links.saves).toEqual([]);
  });

  it("shows a refusal in the dialog and lets the runner try again", async () => {
    const links = linksWith({
      preview: () => Promise.resolve(removal),
      save: () =>
        Promise.reject(new Error("The plan changed. Open the link again.")),
    });
    const dialog = await openRemoval({ links });
    const remove = await within(dialog).findByRole("button", {
      name: "Remove link",
    });
    await waitFor(() => {
      expect(remove).toBeEnabled();
    });

    fireEvent.click(remove);

    expect(await within(dialog).findByRole("alert")).toHaveTextContent(
      "The plan changed. Open the link again.",
    );
    expect(remove).toBeEnabled();
    fireEvent.click(remove);
    expect(links.saves).toHaveLength(2);
  });

  it("saves a removal once and ignores a close while it saves", async () => {
    const links = linksWith({
      preview: () => Promise.resolve(removal),
      save: () => new Promise<LinkPreview>(() => undefined),
    });
    const dialog = await openRemoval({ links });
    const remove = within(dialog).getByRole("button", { name: "Remove link" });
    await waitFor(() => {
      expect(remove).toBeEnabled();
    });

    fireEvent.click(remove);
    fireEvent.click(remove);
    fireEvent.keyDown(document, { key: "Escape" });
    fireEvent.click(within(dialog).getByRole("button", { name: "Back" }));

    expect(remove).toBeDisabled();
    expect(links.saves).toHaveLength(1);
    expect(screen.getByRole("dialog")).toBeInTheDocument();
  });

  it.each([
    [
      "an error when the preview does not load",
      () => Promise.reject(new Error("The backend is not reachable.")),
      "The backend is not reachable.",
    ],
    [
      "that nothing changes",
      () => Promise.resolve({ activities: [], sessions: [] }),
      "Nothing changes.",
    ],
  ] as const)("shows %s", async (_name, preview, text) => {
    const dialog = await openRemoval({ links: linksWith({ preview }) });

    expect(await within(dialog).findByText(text)).toBeInTheDocument();
    expect(
      within(dialog).getByRole("button", { name: "Remove link" }),
    ).toHaveProperty("disabled", text !== "Nothing changes.");
  });

  it.each([
    ["a run outside the active plan", { ...linked, linkable: false }, []],
    ["a linked run", linked, ["Change link"]],
    [
      "an unplanned run",
      { ...intervals, unplanned: true, linkable: true },
      ["Link to a session"],
    ],
  ])("offers the link actions for %s", async (_name, review, actions) => {
    renderAt("/activities/1", { review: reviewOf(review) });

    const card = within(
      await screen.findByRole("region", { name: "Linked session" }),
    );
    expect(
      card
        .queryAllByRole("button")
        .map((button) => button.getAttribute("aria-label")),
    ).toEqual(actions);
  });

  const friday: ActivitySession = {
    ...cruise,
    id: 8,
    on: "2026-11-06",
    runType: "easy",
    description: "",
    distanceM: 3 * METERS_PER_MILE,
    state: "missed",
  };
  const saturday: ActivitySession = {
    ...friday,
    id: 9,
    on: "2026-11-07",
    runType: "long",
    distanceM: 10 * METERS_PER_MILE,
    state: "completed",
  };
  const week: LinkChoices = {
    weekStartsOn: "2026-11-02",
    currentSessionId: 7,
    sessions: [
      { session: cruise, activityName: "1 km repeats" },
      { session: friday, activityName: null },
      { session: saturday, activityName: "Seeded run" },
    ],
  };
  const toFriday = { ...friday, state: "completed", manualLink: true } as const;
  const linkFriday: LinkPreview = {
    activities: [{ garminId: run.garminId, name: run.name, session: toFriday }],
    sessions: [{ before: "missed", session: toFriday, activityName: run.name }],
  };

  async function openChange(
    review: RunReview,
    links: LinkClient,
  ): Promise<HTMLElement> {
    renderAt("/activities/1", { review: reviewOf(review), links });
    const card = within(
      await screen.findByRole("region", { name: "Linked session" }),
    );
    fireEvent.click(
      card.getByRole("button", { name: /Change link|Link to a session/ }),
    );
    return screen.getByRole("dialog", { name: "Link to a session" });
  }

  function radios(dialog: HTMLElement): string[] {
    return within(dialog)
      .getAllByRole("radio")
      .map((radio) => {
        const label = radio.closest("label");
        const mark = radio instanceof HTMLInputElement && radio.checked;
        return `${mark ? "(x) " : ""}${label?.textContent ?? ""}`;
      });
  }

  it("links an unplanned run to a session of its week, and the session becomes completed", async () => {
    const unplanned = { ...intervals, unplanned: true, linkable: true };
    const links = linksWith({
      choices: () =>
        Promise.resolve({
          ...week,
          currentSessionId: null,
          sessions: [
            { session: cruise, activityName: "Cruise run" },
            ...week.sessions.slice(1),
          ],
        }),
      preview: () => Promise.resolve(linkFriday),
      save: () => Promise.resolve(linkFriday),
    });
    renderAt("/activities/1", {
      review: vi
        .fn<RunReviewClient>()
        .mockResolvedValueOnce(unplanned)
        .mockResolvedValue({ ...unplanned, session: toFriday }),
      links,
    });
    fireEvent.click(
      await screen.findByRole("button", { name: "Link to a session" }),
    );
    const dialog = screen.getByRole("dialog", { name: "Link to a session" });
    expect(within(dialog).getByText("Loading…")).toBeInTheDocument();

    expect(
      await within(dialog).findByText("Run sessions from Nov 2 to Nov 8"),
    ).toBeInTheDocument();
    expect(
      within(dialog).getByText("Activity · Tue Nov 3 · 4.32 mi · 38:11"),
    ).toBeInTheDocument();
    expect(radios(dialog)).toEqual([
      "Tue, Nov 3 · Cruise intervals5.0 mi · Linked to Cruise runCOMPLETED",
      "Fri, Nov 6 · Easy run3.0 mi · No activityMISSED",
      "Sat, Nov 7 · Long run10.0 mi · Linked to Seeded runCOMPLETED",
      "No session · leave unplannedCounts toward load only",
    ]);
    const saveLink = within(dialog).getByRole("button", { name: "Save link" });
    expect(saveLink).toBeDisabled();
    expect(
      within(dialog).queryByRole("button", { name: "Remove link" }),
    ).not.toBeInTheDocument();

    fireEvent.click(within(dialog).getByRole("radio", { name: /Fri, Nov 6/ }));
    await waitFor(() => {
      expect(lines(dialog)).toEqual([
        "Activity1 km repeats links to Fri · Easy run.",
        "SessionFri · Easy run becomes completed.",
      ]);
    });
    fireEvent.click(saveLink);

    expect(
      await screen.findByRole("heading", { name: "Link saved" }),
    ).toBeInTheDocument();
    expect(links.saves).toEqual([[run.garminId, 8]]);
    const card = within(screen.getByRole("region", { name: "Linked session" }));
    expect(await card.findByText(/manual link/)).toBeInTheDocument();
    expect(card.getByText("Completed")).toBeInTheDocument();
  });

  it("shows the activity that a move displaces, a removal and the remove view before a save", async () => {
    const toSaturday = { ...saturday, manualLink: true };
    const previews: Record<string, LinkPreview> = {
      "9": {
        activities: [
          { garminId: run.garminId, name: run.name, session: toSaturday },
          { garminId: 5, name: "Seeded run", session: null },
        ],
        sessions: [
          {
            before: "completed",
            session: { ...cruise, state: "missed" },
            activityName: null,
          },
          { before: "completed", session: toSaturday, activityName: run.name },
        ],
      },
      null: removal,
    };
    const links = linksWith({
      choices: () => Promise.resolve(week),
      preview: (_id, sessionId) =>
        Promise.resolve(previews[String(sessionId)] ?? linkFriday),
    });
    const dialog = await openChange(linked, links);
    await waitFor(() => {
      expect(radios(dialog)[0]).toMatch(/^\(x\) Tue.*AUTO$/);
    });

    fireEvent.click(within(dialog).getByRole("radio", { name: /Sat, Nov 7/ }));
    await waitFor(() => {
      expect(lines(dialog)).toEqual([
        "Activity1 km repeats links to Sat · Long run.",
        "ActivitySeeded run becomes unplanned. It still counts toward your load.",
        "SessionTue · Cruise intervals becomes missed.",
        "SessionSat · Long run stays completed.",
      ]);
    });
    fireEvent.click(within(dialog).getByRole("radio", { name: /No session/ }));
    await waitFor(() => {
      expect(lines(dialog)).toEqual([
        "ActivityBecomes unplanned. It still counts toward your load.",
        "SessionTue · Cruise intervals becomes missed.",
      ]);
    });
    fireEvent.click(
      within(dialog).getByRole("button", { name: "Remove link" }),
    );
    expect(
      screen.getByRole("heading", { name: "Remove this link?" }),
    ).toBeInTheDocument();
    fireEvent.click(within(dialog).getByRole("button", { name: "Back" }));
    expect(radios(dialog)[3]).toMatch(/^\(x\) No session/);
    expect(links.saves).toEqual([]);
  });

  it("never shows the preview of a session that the runner left", async () => {
    let answerSaturday: (preview: LinkPreview) => void = () => undefined;
    const links = linksWith({
      choices: () => Promise.resolve(week),
      preview: (_id, sessionId) =>
        sessionId === 9
          ? new Promise((resolve) => {
              answerSaturday = resolve;
            })
          : Promise.resolve(linkFriday),
    });
    const dialog = await openChange(linked, links);
    fireEvent.click(
      await within(dialog).findByRole("radio", { name: /Fri, Nov 6/ }),
    );
    await waitFor(() => {
      expect(lines(dialog)[1]).toBe("SessionFri · Easy run becomes completed.");
    });

    fireEvent.click(within(dialog).getByRole("radio", { name: /Sat, Nov 7/ }));

    expect(within(dialog).queryByRole("listitem")).not.toBeInTheDocument();
    expect(within(dialog).getByText("Loading…")).toBeInTheDocument();
    expect(
      within(dialog).getByRole("button", { name: "Save link" }),
    ).toBeDisabled();
    fireEvent.click(within(dialog).getByRole("radio", { name: /Fri, Nov 6/ }));
    await waitFor(() => {
      expect(lines(dialog)[1]).toBe("SessionFri · Easy run becomes completed.");
    });
    answerSaturday(removal);
    await act(() => Promise.resolve());
    expect(lines(dialog)[1]).toBe("SessionFri · Easy run becomes completed.");
    expect(
      within(dialog).getByRole("button", { name: "Save link" }),
    ).toBeEnabled();

    fireEvent.click(within(dialog).getByRole("radio", { name: /Sat, Nov 7/ }));
    answerSaturday(removal);
    await waitFor(() => {
      expect(lines(dialog)[1]).toBe(
        "SessionTue · Cruise intervals becomes missed.",
      );
    });
  });

  it("shows a refusal of the choices in the dialog", async () => {
    const links = linksWith({
      choices: () =>
        Promise.reject(new Error("This activity is not in the active plan.")),
    });
    const dialog = await openChange(linked, links);

    expect(await within(dialog).findByRole("alert")).toHaveTextContent(
      "This activity is not in the active plan.",
    );
    fireEvent.click(within(dialog).getByRole("button", { name: "Cancel" }));
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
  });

  it.each([
    ["a linked run", linked, ["Remove link", "Cancel"]],
    ["an unplanned run", { ...intervals, unplanned: true }, ["Cancel"]],
  ])(
    "offers no session to %s whose type no session of the week fits",
    async (_name, review, buttons) => {
      const links = linksWith({
        choices: () =>
          Promise.resolve({ ...week, currentSessionId: null, sessions: [] }),
      });
      const dialog = await openChange({ ...review, linkable: true }, links);

      expect(
        await within(dialog).findByText(
          "No session of this week fits this activity.",
        ),
      ).toBeInTheDocument();
      expect(within(dialog).queryByRole("radio")).not.toBeInTheDocument();
      expect(
        within(dialog)
          .getAllByRole("button")
          .slice(1)
          .map((button) => button.textContent),
      ).toEqual(buttons);
    },
  );
});

const HEVY_NOT_CONNECTED: HevyConnection = {
  connected: false,
  connectedAt: null,
  workoutsReadAt: null,
  workoutsError: null,
};
const HEVY_CONNECTED: HevyConnection = {
  connected: true,
  connectedAt: "2026-11-30T20:00:00Z",
  workoutsReadAt: null,
  workoutsError: null,
};

/** A fake Hevy client that counts its calls. */
function hevyWith(
  connection: HevyConnection,
  {
    connect = () => Promise.resolve(HEVY_CONNECTED),
    routines = [],
    get = () => Promise.resolve(connection),
    review = () => Promise.reject(new Error("No lifting session page here.")),
    sendAgain = () =>
      Promise.resolve({ connected: connection.connected, routines: [] }),
    link = {},
  }: {
    connect?: HevyClient["connect"];
    routines?: RoutineStatus[] | (() => RoutineStatus[]);
    get?: HevyClient["get"];
    review?: HevyClient["review"];
    sendAgain?: HevyClient["sendAgain"];
    link?: Partial<
      Pick<HevyClient, "linkChoices" | "linkPreview" | "saveLink">
    >;
  } = {},
): HevyClient & { routineCalls: () => number; keys: string[]; sent: number[] } {
  let calls = 0;
  const keys: string[] = [];
  const sent: number[] = [];
  return {
    get,
    connect: (apiKey) => {
      keys.push(apiKey);
      return connect(apiKey);
    },
    routines: () => {
      calls += 1;
      return Promise.resolve({
        connected: connection.connected,
        routines: typeof routines === "function" ? routines() : routines,
      });
    },
    review,
    sendAgain: (sessionId) => {
      sent.push(sessionId);
      return sendAgain(sessionId);
    },
    linkChoices: () => Promise.reject(new Error("No Hevy link here.")),
    linkPreview: () => Promise.reject(new Error("No Hevy link here.")),
    saveLink: () => Promise.reject(new Error("No Hevy link here.")),
    ...link,
    routineCalls: () => calls,
    keys,
    sent,
  };
}

describe("the Hevy context", () => {
  afterEach(() => {
    vi.useRealTimers();
  });

  it("sends again and reads the routines until the send changed the session's routine", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    const sent: RoutineStatus = {
      sessionId: 11,
      state: "sent",
      sentAt: "2026-12-07T18:00:00Z",
      error: null,
      retryAt: null,
    };
    const again = { ...sent, sentAt: "2026-12-08T09:00:05Z" };
    const reads = [sent, sent, sent, again];
    const client = hevyWith(HEVY_CONNECTED, {
      routines: () => [reads.shift() ?? again],
    });
    client.sendAgain = () =>
      Promise.resolve({ connected: true, routines: [sent] });
    const { result } = renderHook(() => useHevy(), {
      wrapper: ({ children }) => (
        <HevyProvider client={client}>{children}</HevyProvider>
      ),
    });
    await waitFor(() => {
      expect(result.current.routines.get(11)).toEqual(sent);
    });
    let done = false;
    void result.current.sendAgain(11).then(() => {
      done = true;
    });

    await act(() => vi.advanceTimersByTimeAsync(2 * SEND_POLL_MS));
    expect(done).toBe(false);
    await act(() => vi.advanceTimersByTimeAsync(SEND_POLL_MS));
    await waitFor(() => {
      expect(done).toBe(true);
    });
    expect(result.current.routines.get(11)).toEqual(again);
  });
});

describe("Hevy in Settings", () => {
  afterEach(() => {
    vi.useRealTimers();
  });

  function hevyRow(): HTMLElement {
    const row = screen.getByText("· version 1.1").closest(".row");
    if (!(row instanceof HTMLElement)) throw new Error("No Hevy row.");
    return row;
  }

  function enterHevyKey(apiKey: string): void {
    fireEvent.change(screen.getByLabelText("Hevy API key"), {
      target: { value: apiKey },
    });
    fireEvent.click(screen.getByRole("button", { name: "Connect Hevy" }));
  }

  it("shows the key form when not connected, and never reads the routines", async () => {
    const hevy = hevyWith(HEVY_NOT_CONNECTED);
    renderAt("/settings", { hevy });

    const field = await screen.findByLabelText("Hevy API key");
    expect(field).toHaveAttribute("type", "password");
    expect(field).toHaveValue("");
    expect(within(hevyRow()).getByText("Not connected")).toBeInTheDocument();
    expect(hevyRow()).toHaveTextContent(
      "Send lifting sessions as routines and read completed workouts. Needs a Hevy Pro API key.",
    );
    expect(
      screen.getByRole("button", { name: "Connect Hevy" }),
    ).toBeInTheDocument();
    expect(hevy.routineCalls()).toBe(0);
  });

  it("disables the button while Hevy checks the key, so the key is sent once", async () => {
    const hevy = hevyWith(HEVY_NOT_CONNECTED, {
      connect: () => new Promise(() => undefined),
    });
    renderAt("/settings", { hevy });
    await screen.findByLabelText("Hevy API key");

    enterHevyKey("my-key");
    const button = screen.getByRole("button", { name: "Checking…" });
    expect(button).toBeDisabled();
    fireEvent.click(button);

    expect(hevy.keys).toEqual(["my-key"]);
  });

  it("connects with a good key, clears the field and starts reading the routines", async () => {
    const hevy = hevyWith(HEVY_NOT_CONNECTED);
    renderAt("/settings", { hevy });
    await screen.findByLabelText("Hevy API key");

    enterHevyKey("my-key");

    expect(await within(hevyRow()).findByText("Connected")).toBeInTheDocument();
    expect(hevyRow()).toHaveTextContent(
      "Connected Nov 30, 2026 · sends each planned lifting session as a routine",
    );
    expect(screen.queryByLabelText("Hevy API key")).not.toBeInTheDocument();
    expect(hevy.keys).toEqual(["my-key"]);
    await waitFor(() => {
      expect(hevy.routineCalls()).toBe(1);
    });
  });

  it.each([
    "Hevy rejected this key (401). Check that you copied all of it.",
    "This Hevy account has no Hevy Pro. The API key needs it.",
    "Hevy is not reachable. Try again later.",
  ])("shows %s, keeps the key and stays not connected", async (message) => {
    const hevy = hevyWith(HEVY_NOT_CONNECTED, {
      connect: () => Promise.reject(new HevyError(message)),
    });
    renderAt("/settings", { hevy });
    await screen.findByLabelText("Hevy API key");

    enterHevyKey("bad-key");

    expect(await within(hevyRow()).findByRole("alert")).toHaveTextContent(
      message,
    );
    expect(within(hevyRow()).getByText("Not connected")).toBeInTheDocument();
    expect(screen.getByLabelText("Hevy API key")).toHaveValue("bad-key");
    expect(screen.getByRole("button", { name: "Connect Hevy" })).toBeEnabled();
  });

  it("shows the connection date, never the key, and reads the routines once at mount", async () => {
    const hevy = hevyWith(HEVY_CONNECTED);
    renderAt("/settings", { hevy });

    expect(
      await screen.findByText(
        "Connected Nov 30, 2026 · sends each planned lifting session as a routine",
      ),
    ).toBeInTheDocument();
    expect(within(hevyRow()).getByText("Connected")).toBeInTheDocument();
    expect(screen.queryByLabelText("Hevy API key")).not.toBeInTheDocument();
    await waitFor(() => {
      expect(hevy.routineCalls()).toBe(1);
    });

    fireEvent.click(screen.getByRole("button", { name: "Replace Hevy key" }));
    expect(screen.getByLabelText("Hevy API key")).toHaveValue("");
    enterHevyKey("new-key");

    await waitFor(() => {
      expect(screen.queryByLabelText("Hevy API key")).not.toBeInTheDocument();
    });
    expect(hevy.keys).toEqual(["new-key"]);
    fireEvent.click(screen.getByRole("button", { name: "Replace Hevy key" }));
    expect(screen.getByLabelText("Hevy API key")).toHaveValue("");
  });

  it.each([
    [
      { workoutsReadAt: "2026-11-30T18:30:00Z", workoutsError: null },
      "Hevy workouts read Nov 30, 6:30 PM",
    ],
    [
      {
        workoutsReadAt: "2026-11-30T18:30:00Z",
        workoutsError: "Hevy's rate limit was reached (429).",
      },
      "Hevy workouts could not be read: Hevy's rate limit was reached (429).",
    ],
  ])(
    "says when the Hevy workouts were read, or why not",
    async (read, line) => {
      renderAt("/settings", {
        hevy: hevyWith({ ...HEVY_CONNECTED, ...read }),
      });

      expect(await within(hevyRow()).findByText(line)).toBeInTheDocument();
    },
  );

  it("reads the routines again each minute", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    const hevy = hevyWith(HEVY_CONNECTED);
    renderAt("/settings", { hevy });
    await waitFor(() => {
      expect(hevy.routineCalls()).toBe(1);
    });

    await act(() => vi.advanceTimersByTimeAsync(60_000));

    expect(hevy.routineCalls()).toBe(2);
  });

  it("shows a failed connection read in the row, and the rest of Settings still works", async () => {
    let reads = 0;
    renderAt("/settings", {
      hevy: hevyWith(HEVY_NOT_CONNECTED, {
        get: () => {
          reads += 1;
          return reads === 1
            ? Promise.reject(new HevyError("The backend is not reachable."))
            : Promise.resolve(HEVY_NOT_CONNECTED);
        },
      }),
    });

    expect(await within(hevyRow()).findByRole("alert")).toHaveTextContent(
      "The backend is not reachable.",
    );
    expect(screen.queryByLabelText("Hevy API key")).not.toBeInTheDocument();
    expect(
      await screen.findByText("Connected · key expires Oct 3, 2027"),
    ).toBeInTheDocument();
    expect(await screen.findByLabelText("Miles")).toBeInTheDocument();

    fireEvent.click(
      within(hevyRow()).getByRole("button", { name: "Try again" }),
    );

    expect(await screen.findByLabelText("Hevy API key")).toBeInTheDocument();
    expect(within(hevyRow()).queryByRole("alert")).not.toBeInTheDocument();
  });
});

describe("Hevy on the lifting card", () => {
  const ACTIVE: Plans = {
    active: { ...PLAN, state: "active", approvedAt: "2026-11-29T16:05:00" },
    pending: null,
  };

  /** The details of Lift B, from its row on the Plan page. */
  async function cardWith(routines: RoutineStatus[]): Promise<HTMLElement> {
    renderAt("/plan", {
      plans: plansWith(ACTIVE),
      hevy: hevyWith(HEVY_CONNECTED, { routines }),
    });
    return openSession("Lift B Tue 12/1");
  }

  it("says when the routine was sent, as a link to the lifting session page", async () => {
    const card = await cardWith([
      {
        sessionId: 11,
        state: "sent",
        sentAt: "2026-11-30T20:02:00Z",
        error: null,
        retryAt: null,
      },
    ]);

    const line = await within(card).findByRole("link", {
      name: "In Hevy as a routine · sent Nov 30, 8:02 PM",
    });
    expect(line).toHaveAttribute("href", "/lifts/11");
    expect(line.closest("p")).not.toHaveClass("hevy-line--warn");
  });

  it("reads the routines again after a profile switch, so the card says it waits", async () => {
    let sent = true;
    const hevy = hevyWith(HEVY_CONNECTED, {
      routines: () => [
        {
          sessionId: 11,
          state: sent ? "sent" : "waiting",
          sentAt: sent ? "2026-11-30T20:02:00Z" : null,
          error: null,
          retryAt: null,
        },
      ],
    });
    renderAt("/plan", { plans: plansWith(ACTIVE), hevy });
    const card = await openSession("Lift B Tue 12/1");
    await within(card).findByText(
      "In Hevy as a routine · sent Nov 30, 8:02 PM",
    );
    sent = false;

    fireEvent.change(within(card).getByLabelText("Equipment"), {
      target: { value: "gym" },
    });

    expect(await screen.findByText("Sending to Hevy…")).toBeInTheDocument();
    expect(hevy.routineCalls()).toBe(2);
  });

  it("marks a session done in Hevy, also recorded by Garmin, and links to its page (AC2)", async () => {
    const [first, second] = LIFTS;
    if (first === undefined || second === undefined)
      throw new Error("No lifts.");
    const lift = {
      ...first,
      state: "completed" as const,
      hevyWorkoutId: "w-1",
      activity: {
        garminId: 9001,
        name: "Strength",
        distanceM: null,
        durationS: 2700,
      },
    };
    renderAt("/plan", {
      plans: plansWith({
        ...ACTIVE,
        active: ACTIVE.active && { ...ACTIVE.active, lifts: [lift, second] },
      }),
      hevy: hevyWith(HEVY_CONNECTED),
    });
    const card = await openSession("Lift B Tue 12/1");

    expect(
      within(card).getByText(
        "Completed · Hevy · also Garmin strength · 45 min",
      ),
    ).toHaveClass("chip");
    expect(card).not.toHaveTextContent("Completed · Garmin strength");
    expect(
      within(card).getByRole("link", { name: "Open the session page" }),
    ).toHaveAttribute("href", "/lifts/11");
  });

  it("says when the routine waits to be sent", async () => {
    const card = await cardWith([
      {
        sessionId: 11,
        state: "waiting",
        sentAt: null,
        error: null,
        retryAt: null,
      },
    ]);

    expect(
      await within(card).findByText("Sending to Hevy…"),
    ).toBeInTheDocument();
  });

  it("shows why a send failed and when it retries, with no new alert", async () => {
    const card = await cardWith([
      {
        sessionId: 11,
        state: "failed",
        sentAt: null,
        error: "Hevy's limit for routines was reached (429).",
        retryAt: "2026-11-30T20:30:00Z",
      },
    ]);

    expect(
      await within(card).findByText(
        "Not in Hevy · Hevy's limit for routines was reached (429). · retries at 8:30 PM",
      ),
    ).toHaveClass("hevy-line--warn");
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
  });

  it("leaves out the retry time when there is none", async () => {
    const card = await cardWith([
      {
        sessionId: 11,
        state: "failed",
        sentAt: null,
        error: "Hevy is not reachable.",
        retryAt: null,
      },
    ]);

    expect(
      await within(card).findByText("Not in Hevy · Hevy is not reachable."),
    ).toBeInTheDocument();
  });

  it("shows nothing for a lifting session with no routine", async () => {
    await cardWith([
      {
        sessionId: 11,
        state: "waiting",
        sentAt: null,
        error: null,
        retryAt: null,
      },
    ]);
    fireEvent.keyDown(document, { key: "Escape" });
    const card = await openSession("Lift A Thu 12/3");
    expect(card).toHaveTextContent("Lifting · Thu 12/3 · week 1Lift A");
    expect(card).not.toHaveTextContent("Hevy");
  });

  it.each(["/plan", "/"])(
    "shows no Hevy text on %s with no key, and never reads the routines",
    async (path) => {
      const hevy = hevyWith(HEVY_NOT_CONNECTED, {
        routines: [
          {
            sessionId: 11,
            state: "sent",
            sentAt: "2026-11-30T20:02:00Z",
            error: null,
            retryAt: null,
          },
        ],
      });
      renderAt(path, { plans: plansWith(ACTIVE), hevy });

      expect(await screen.findAllByText(/Spring Half/)).not.toHaveLength(0);
      expect(document.body).not.toHaveTextContent("Hevy");
      expect(hevy.routineCalls()).toBe(0);
    },
  );
});

describe("lifting session page", () => {
  afterEach(() => {
    vi.useRealTimers();
  });

  const WORKOUT = {
    id: "w-1",
    title: "RUN · Lift A · Dec 3",
    startedAt: "2026-12-03T18:00:00Z",
    endedAt: "2026-12-03T18:40:00Z",
  };

  function activeWith(lift: Partial<LiftingSession> = {}): Plans {
    const lifts = LIFTS.map((l) => (l.id === 12 ? { ...l, ...lift } : l));
    return {
      active: { ...PLAN, state: "active", approvedAt: "x", lifts },
      pending: null,
    };
  }

  function sets(reps: number[], lb: number | null): DoneSet[] {
    return reps.map((count) => ({
      kind: "normal",
      reps: count,
      durationS: null,
      weightKg: lb === null ? null : lb * KG_PER_LB,
    }));
  }

  function planned(sets: number, reps: number, lb = 0) {
    return { sets, reps, loadKg: lb * KG_PER_LB };
  }

  const REVIEW: LiftReview = {
    sessionId: 12,
    on: "2026-12-03",
    description: "Lift A",
    state: "completed",
    profile: "home",
    workout: WORKOUT,
    garminId: null,
    garminDurationS: null,
    markedAt: null,
    exercises: [
      {
        title: "Goblet squat",
        exercise: "goblet_squat",
        timed: false,
        planned: planned(3, 10, 50),
        done: sets([10, 10, 10, 10], 50),
        outcome: "in_full",
      },
      {
        title: "Romanian deadlift",
        exercise: "romanian_deadlift",
        timed: false,
        planned: planned(3, 8, 40),
        done: sets([8, 8], 40),
        outcome: "partial",
      },
      {
        title: "Reverse lunge",
        exercise: "reverse_lunge",
        timed: false,
        planned: planned(3, 8, 25),
        done: [...sets([8, 8], 25), ...sets([6], 20)],
        outcome: "partial",
      },
      {
        title: "Push-up",
        exercise: "push_up",
        timed: false,
        planned: planned(2, 12),
        done: [],
        outcome: "not_done",
      },
      {
        title: "Diamond push-up",
        exercise: null,
        timed: false,
        planned: null,
        done: sets([12, 10], null),
        outcome: "not_planned",
      },
    ],
    unlinked: [],
  };

  function cells(): (string | null)[][] {
    return screen
      .getAllByRole("row")
      .map((row) =>
        Array.from(row.querySelectorAll("th, td"), (cell) => cell.textContent),
      );
  }

  it("shows planned against done for each exercise, with the extra and missing sets and the swap (AC3)", async () => {
    renderAt("/lifts/12", {
      plans: plansWith(
        activeWith({ state: "completed", hevyWorkoutId: "w-1" }),
      ),
      hevy: hevyWith(HEVY_CONNECTED, { review: () => Promise.resolve(REVIEW) }),
    });

    expect(
      await screen.findByRole("heading", {
        name: "Lift A · legs + upper · 20 min",
      }),
    ).toBeInTheDocument();
    expect(screen.getByText(/Thu Dec 3 · Lifting/)).toBeInTheDocument();
    expect(screen.getByText("Completed")).toHaveClass("chip");
    expect(cells()).toEqual([
      ["Exercise", "Planned", "Done", "Result"],
      [
        "Goblet squat",
        "3 × 10 @ 50 lb",
        "10 · 10 · 10 · 10 @ 50 lb",
        "In full · +1 set",
      ],
      ["Romanian deadlift", "3 × 8 @ 40 lb", "8 · 8 @ 40 lb", "1 set missing"],
      [
        "Reverse lunge",
        "3 × 8 @ 25 lb",
        "8 @ 25 lb · 8 @ 25 lb · 6 @ 20 lb",
        "2 reps short",
      ],
      ["Push-up", "2 × 12", "—", "Swapped for Diamond push-up"],
      ["Diamond push-up", "—", "12 · 10", "Done in place of Push-up"],
    ]);
    const recorded = screen.getByRole("region", { name: "Recorded by" });
    expect(recorded).toHaveTextContent(
      "Done in Hevy · RUN · Lift A · Dec 3Dec 3, 6:00 PM · 40 min",
    );
    expect(screen.getByRole("main")).not.toHaveTextContent(/key/i);
  });

  it("names no swap when two exercises could be the one", async () => {
    const extra = REVIEW.exercises[4];
    if (extra === undefined) throw new Error("No extra exercise.");
    renderAt("/lifts/12", {
      plans: plansWith(activeWith({ state: "completed" })),
      hevy: hevyWith(HEVY_CONNECTED, {
        review: () =>
          Promise.resolve({
            ...REVIEW,
            exercises: [
              ...REVIEW.exercises,
              {
                ...extra,
                title: "Pike push-up",
                done: [
                  {
                    kind: "normal",
                    reps: null,
                    durationS: null,
                    weightKg: null,
                  },
                ],
              },
            ],
          }),
      }),
    });

    await screen.findByRole("table");

    expect(cells().map((row) => row[3])).toEqual([
      "Result",
      "In full · +1 set",
      "1 set missing",
      "2 reps short",
      "Not done",
      "Not in the plan",
      "Not in the plan",
    ]);
    expect(cells()[6]?.[2]).toBe("—"); // a set with no reps is not "0"
  });

  it("shows the Hevy workout and the Garmin strength activity of one session (AC2)", async () => {
    renderAt("/lifts/12", {
      plans: plansWith(activeWith({ state: "completed" })),
      hevy: hevyWith(HEVY_CONNECTED, {
        review: () =>
          Promise.resolve({ ...REVIEW, garminId: 9001, garminDurationS: 2700 }),
      }),
    });

    const recorded = await screen.findByRole("region", { name: "Recorded by" });

    expect(recorded).toHaveTextContent("Done in Hevy · RUN · Lift A · Dec 3");
    expect(
      within(recorded).getByRole("link", { name: "Garmin strength activity" }),
    ).toHaveAttribute("href", "/activities/9001");
    expect(recorded).toHaveTextContent(
      "45 min · the same session, counted once",
    );
  });

  it("shows the plan only, in kilograms, for a session with no Hevy workout", async () => {
    renderAt("/lifts/12", {
      settings: settingsWith({ distance: "km", weight: "kg" }),
      plans: plansWith(activeWith()),
      hevy: hevyWith(HEVY_CONNECTED, {
        review: () =>
          Promise.resolve({
            ...REVIEW,
            state: "planned",
            workout: null,
            exercises: [],
          }),
      }),
    });

    const recorded = await screen.findByRole("region", { name: "Recorded by" });

    expect(recorded).toHaveTextContent(
      "Nothing has recorded this session yet.",
    );
    await waitFor(() => {
      expect(cells()).toEqual([
        ["Exercise", "Planned"],
        ["Goblet squat", "3 × 10 @ 22.5 kg"],
        ["Romanian deadlift", "3 × 8 @ 18 kg"],
        ["Push-up", "2 × 12"],
      ]);
    });
    expect(screen.queryByText("Completed")).not.toBeInTheDocument();
  });

  it("sends the routine again now, once, and is Sending… until the routine changed (AC5)", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    let answer: () => void = () => undefined;
    const hevy = hevyWith(HEVY_CONNECTED, {
      routines: [
        {
          sessionId: 12,
          state: "sent",
          sentAt: "2026-11-30T20:02:00Z",
          error: null,
          retryAt: null,
        },
      ],
      review: () =>
        Promise.resolve({ ...REVIEW, state: "planned", workout: null }),
      sendAgain: () =>
        new Promise((resolve) => {
          answer = () => {
            resolve({ connected: true, routines: [] });
          };
        }),
    });
    renderAt("/lifts/12", { plans: plansWith(activeWith()), hevy });
    const routine = await screen.findByRole("region", {
      name: "Routine in Hevy",
    });
    await within(routine).findByText(
      "In Hevy as a routine · sent Nov 30, 8:02 PM",
    );
    const reads = hevy.routineCalls();

    fireEvent.click(
      within(routine).getByRole("button", { name: "Send again now" }),
    );

    expect(
      within(routine).getByRole("button", { name: "Sending…" }),
    ).toBeDisabled();
    await act(async () => {
      answer();
      await Promise.resolve();
    });
    // The 202 came back, but the send runs in the background: a second click sends nothing.
    fireEvent.click(within(routine).getByRole("button", { name: "Sending…" }));
    await act(() => vi.advanceTimersByTimeAsync(SEND_POLL_MS));
    expect(await within(routine).findByRole("status")).toHaveTextContent(
      "Hevy gets the routine again now.",
    );
    expect(hevy.sent).toEqual([12]);
    expect(hevy.routineCalls()).toBe(reads + 1);
    expect(
      within(routine).getByRole("button", { name: "Send again now" }),
    ).toBeEnabled();
  });

  it("is still Sending… when the runner leaves the page and comes back within the wait", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    const hevy = hevyWith(HEVY_CONNECTED, {
      review: () =>
        Promise.resolve({ ...REVIEW, state: "planned", workout: null }),
    });
    renderAt("/lifts/11", { plans: plansWith(activeWith()), hevy });
    const before = await screen.findByRole("region", {
      name: "Routine in Hevy",
    });
    fireEvent.click(
      within(before).getByRole("button", { name: "Send again now" }),
    );

    fireEvent.click(within(nav("Main")).getByRole("link", { name: "Plan" }));
    await openSession("Lift B Tue 12/1");
    fireEvent.click(
      screen.getByRole("link", { name: "Open the session page" }),
    );
    const routine = await screen.findByRole("region", {
      name: "Routine in Hevy",
    });

    expect(
      within(routine).getByRole("button", { name: "Sending…" }),
    ).toBeDisabled();
    await act(() => vi.advanceTimersByTimeAsync(SEND_POLLS * SEND_POLL_MS));
    expect(
      within(routine).getByRole("button", { name: "Send again now" }),
    ).toBeEnabled();
    expect(hevy.sent).toEqual([11]);
  });

  it("shows only the failed routine line after a send that failed in the background", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    const failed: RoutineStatus = {
      sessionId: 12,
      state: "failed",
      sentAt: null,
      error: "Hevy is not reachable.",
      retryAt: null,
    };
    const hevy = hevyWith(HEVY_CONNECTED, {
      routines: [failed],
      review: () =>
        Promise.resolve({ ...REVIEW, state: "planned", workout: null }),
    });
    renderAt("/lifts/12", { plans: plansWith(activeWith()), hevy });
    const routine = await screen.findByRole("region", {
      name: "Routine in Hevy",
    });

    fireEvent.click(
      within(routine).getByRole("button", { name: "Send again now" }),
    );
    await act(() => vi.advanceTimersByTimeAsync(SEND_POLL_MS));

    expect(
      await within(routine).findByRole("button", { name: "Send again now" }),
    ).toBeEnabled();
    expect(routine).toHaveTextContent("Not in Hevy · Hevy is not reachable.");
    expect(within(routine).queryByRole("status")).not.toBeInTheDocument();
  });

  it("shows a busy Hevy as an alert, and the button works again", async () => {
    const hevy = hevyWith(HEVY_CONNECTED, {
      review: () =>
        Promise.resolve({ ...REVIEW, state: "planned", workout: null }),
      sendAgain: () =>
        Promise.reject(
          new HevyError("Hevy is busy sending. Try again in a minute."),
        ),
    });
    renderAt("/lifts/12", { plans: plansWith(activeWith()), hevy });
    const routine = await screen.findByRole("region", {
      name: "Routine in Hevy",
    });

    fireEvent.click(
      within(routine).getByRole("button", { name: "Send again now" }),
    );

    expect(await within(routine).findByRole("alert")).toHaveTextContent(
      "Hevy is busy sending. Try again in a minute.",
    );
    expect(
      within(routine).getByRole("button", { name: "Send again now" }),
    ).toBeEnabled();
  });

  it("has no Send again now for a completed session, and no routine with no key", async () => {
    renderAt("/lifts/12", {
      plans: plansWith(activeWith({ state: "completed" })),
      hevy: hevyWith(HEVY_CONNECTED, {
        review: () => Promise.resolve(REVIEW),
      }),
    });
    const routine = await screen.findByRole("region", {
      name: "Routine in Hevy",
    });

    expect(routine).toHaveTextContent("Not sent to Hevy.");
    expect(within(routine).queryByRole("button")).not.toBeInTheDocument();
    cleanup();

    renderAt("/lifts/12", {
      plans: plansWith(activeWith()),
      hevy: hevyWith(HEVY_NOT_CONNECTED, {
        review: () => Promise.resolve({ ...REVIEW, workout: null }),
      }),
    });
    await screen.findByRole("region", { name: "Recorded by" });
    expect(
      screen.queryByRole("region", { name: "Routine in Hevy" }),
    ).not.toBeInTheDocument();
  });

  const LIFT_A: ActivitySession = {
    id: 12,
    on: "2026-12-03",
    kind: "lift",
    runType: null,
    description: "Lift A",
    distanceM: null,
    state: "completed",
    manualLink: false,
  };
  const LIFT_B: ActivitySession = {
    ...LIFT_A,
    id: 11,
    on: "2026-12-01",
    description: "Lift B",
    state: "planned",
  };
  const CHOICES: LinkChoices = {
    weekStartsOn: "2026-11-30",
    currentSessionId: 12,
    sessions: [
      { session: LIFT_B, activityName: null },
      { session: LIFT_A, activityName: "RUN · Lift A · Dec 3" },
    ],
  };

  it("moves or removes the link of the Hevy workout with a preview, then loads the page again", async () => {
    const saved: (number | null)[] = [];
    const previews: (number | null)[] = [];
    let reviews = 0;
    let held = false; // the preview after the refusal answers once `release` is called
    let release: () => void = () => undefined;
    const lifted = { id: "w-1", title: "RUN · Lift A · Dec 3" };
    renderAt("/lifts/12", {
      plans: plansWith(activeWith({ state: "completed" })),
      hevy: hevyWith(HEVY_CONNECTED, {
        review: () => {
          reviews += 1;
          return Promise.resolve(REVIEW);
        },
        link: {
          linkChoices: () => Promise.resolve(CHOICES),
          linkPreview: (_, sessionId) => {
            previews.push(sessionId);
            const value: WorkoutLinkPreview = {
              workouts: [
                { ...lifted, session: sessionId === null ? null : LIFT_B },
              ],
              activities: [],
              sessions: [
                {
                  before: "completed",
                  session: { ...LIFT_A, state: "planned" },
                  activityName: null,
                },
              ],
            };
            if (!held) return Promise.resolve(value);
            return new Promise((resolve) => {
              release = () => {
                resolve(value);
              };
            });
          },
          saveLink: (_, sessionId) => {
            saved.push(sessionId);
            return sessionId === null
              ? Promise.reject(
                  new HevyError("The plan changed. Open the link again."),
                )
              : Promise.resolve({ workouts: [], activities: [], sessions: [] });
          },
        },
      }),
    });
    const change = await screen.findByRole("button", { name: "Change link" });

    fireEvent.click(change);
    let dialog = await screen.findByRole("dialog", {
      name: "Link to a session",
    });
    expect(dialog).toHaveTextContent(
      "Hevy workout · RUN · Lift A · Dec 3 · Dec 3, 6:00 PM · 40 min",
    );
    fireEvent.click(
      await within(dialog).findByRole("radio", { name: /Lift B/ }),
    );
    expect(
      await within(dialog).findByText(
        "RUN · Lift A · Dec 3 links to Tue · Lift B.",
      ),
    ).toBeInTheDocument();
    expect(dialog).toHaveTextContent("Thu · Lift A becomes planned.");
    fireEvent.click(within(dialog).getByRole("button", { name: "Save link" }));
    expect(
      await screen.findByRole("dialog", { name: "Link saved" }),
    ).toBeInTheDocument();
    await waitFor(() => {
      expect(reviews).toBe(2);
    });
    fireEvent.click(screen.getByRole("button", { name: "Done" }));
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();

    fireEvent.click(change);
    dialog = await screen.findByRole("dialog");
    fireEvent.click(
      await within(dialog).findByRole("radio", { name: /No session/ }),
    );
    expect(
      await within(dialog).findByText(
        "RUN · Lift A · Dec 3 becomes unplanned.",
      ),
    ).toBeInTheDocument();
    const read = previews.length;
    held = true;
    fireEvent.click(
      within(dialog).getByRole("button", { name: "Remove link" }),
    );
    expect(await within(dialog).findByRole("alert")).toHaveTextContent(
      "The plan changed. Open the link again.",
    );
    expect(saved).toEqual([11, null]);
    // The refusal reads the preview of the pick again: Remove waits for it; the alert stays.
    await waitFor(() => {
      expect(previews.slice(read)).toEqual([null]);
    });
    const remove = within(dialog).getByRole("button", { name: "Remove link" });
    expect(remove).toBeDisabled();
    act(() => {
      release();
    });
    await waitFor(() => {
      expect(remove).toBeEnabled();
    });
    expect(within(dialog).getByRole("alert")).toBeInTheDocument();
  });

  it("links a Hevy workout of the week with no link here, and Escape closes the dialog", async () => {
    const previews: [string, number | null][] = [];
    const other = { ...WORKOUT, id: "w-2", title: "Evening lift" };
    renderAt("/lifts/12", {
      plans: plansWith(activeWith()),
      hevy: hevyWith(HEVY_CONNECTED, {
        review: () =>
          Promise.resolve({
            ...REVIEW,
            state: "planned",
            workout: null,
            unlinked: [other],
          }),
        link: {
          linkChoices: () =>
            Promise.resolve({ ...CHOICES, currentSessionId: null }),
          linkPreview: (workoutId, sessionId) => {
            previews.push([workoutId, sessionId]);
            return Promise.resolve({
              workouts: [],
              activities: [],
              sessions: [],
            });
          },
        },
      }),
    });
    const recorded = await screen.findByRole("region", { name: "Recorded by" });
    expect(recorded).toHaveTextContent("Evening liftDec 3, 6:00 PM · 40 min");

    fireEvent.click(
      within(recorded).getByRole("button", { name: "Link here" }),
    );

    const dialog = await screen.findByRole("dialog");
    expect(
      await within(dialog).findByRole("radio", { name: /Lift A/ }),
    ).toBeChecked();
    expect(previews).toEqual([["w-2", 12]]);
    expect(
      within(dialog).queryByRole("button", { name: "Remove link" }),
    ).not.toBeInTheDocument();
    fireEvent.keyDown(document, { key: "Escape" });
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
  });

  it("says it loads until the session comes", async () => {
    renderAt("/lifts/12", {
      plans: plansWith(activeWith()),
      hevy: hevyWith(HEVY_CONNECTED, {
        review: () => new Promise<LiftReview>(() => undefined),
      }),
    });

    expect(await screen.findByText("Loading…")).toBeInTheDocument();
    expect(screen.queryByRole("table")).not.toBeInTheDocument();
  });

  it("says when the session is not in the plan any more", async () => {
    renderAt("/lifts/99", {
      plans: plansWith(activeWith()),
      hevy: hevyWith(HEVY_CONNECTED, {
        review: () =>
          Promise.reject(
            new HevyError("This lifting session is not in the plan any more."),
          ),
      }),
    });

    expect(await screen.findByRole("alert")).toHaveTextContent(
      "This lifting session is not in the plan any more.",
    );
    expect(
      within(screen.getByRole("main")).getByRole("link", { name: "Plan" }),
    ).toHaveAttribute("href", "/plan");
  });

  it("opens from the routine line of the lifting card", async () => {
    const asked: number[] = [];
    renderAt("/plan", {
      plans: plansWith(activeWith()),
      hevy: hevyWith(HEVY_CONNECTED, {
        routines: [
          {
            sessionId: 11,
            state: "sent",
            sentAt: "2026-11-30T20:02:00Z",
            error: null,
            retryAt: null,
          },
        ],
        review: (id) => {
          asked.push(id);
          return Promise.resolve({
            ...REVIEW,
            sessionId: id,
            workout: null,
            exercises: [],
          });
        },
      }),
    });

    await openSession("Lift B Tue 12/1");
    fireEvent.click(
      await screen.findByRole("link", {
        name: "In Hevy as a routine · sent Nov 30, 8:02 PM",
      }),
    );

    expect(
      await screen.findByRole("heading", {
        name: "Lift B · legs + core · 10 min",
      }),
    ).toBeInTheDocument();
    expect(asked).toEqual([11]);
  });
});

describe("Change plan", () => {
  it("opens with the plan type and the long run limits, and replans with new ones", async () => {
    const changes: PlanChange[] = [];
    const active: Plan = {
      ...PLAN,
      state: "active",
      planType: "higdon_half_intermediate_1",
    };
    renderAt("/plan", {
      plans: plansWith({ active, pending: null }),
      builds: buildsWith([null], [], [], [], [], [], [], [], changes),
    });

    await planAction("Change plan");
    const dialog = screen.getByRole("dialog", { name: "Change plan" });
    const type = await within(dialog).findByLabelText("Plan type");
    expect(type).toHaveValue("higdon_half_intermediate_1");
    // The plan's 16 weeks are too few for a plan type of 20.
    expect(
      within(dialog).getByRole("option", {
        name: "Hansons Beginner (needs 20 weeks)",
      }),
    ).toBeDisabled();
    expect(within(dialog).getByLabelText("Long run share")).toHaveValue("-1");
    fireEvent.change(within(dialog).getByLabelText("Long run share"), {
      target: { value: "3" },
    });
    fireEvent.change(within(dialog).getByLabelText("Longest long run"), {
      target: { value: "2" },
    });
    fireEvent.click(
      within(dialog).getByRole("button", { name: "Save and replan" }),
    );

    expect(
      await screen.findByRole("dialog", { name: /Building/ }),
    ).toBeInTheDocument();
    expect(changes).toEqual([
      {
        planType: "higdon_half_intermediate_1",
        longRunShareMax: 0.4,
        longRunMaxM: 14 * METERS_PER_MILE,
      },
    ]);
  });
});

describe("Edit the event", () => {
  const SAVE = { name: "Save and rebuild" };
  const field = (dialog: HTMLElement, label: string) =>
    within(dialog).getByLabelText(label);

  /** Open the edit of the event of the active event plan on the Plan page. */
  async function openEdit(clients: Clients = {}): Promise<HTMLElement> {
    renderAt("/plan", { plans: plansWith(RACE_PLANS), ...clients });
    await planAction("Edit event or goal");
    return screen.getByRole("dialog", { name: "Edit event and goal" });
  }

  /** The goal in the header, for example "1:39:00 7:33 /mi". */
  function headerGoal(): string {
    return screen.getByText("Goal").nextSibling?.textContent ?? "";
  }

  it("opens with the event and the goal, sends no unchanged event, and rebuilds with a new goal", async () => {
    const changed: GoalEvent[] = [];
    const dialog = await openEdit({
      builds: buildsWith([null], [], [], [], changed),
    });

    expect(field(dialog, "Name")).toHaveValue("Spring Half");
    expect(field(dialog, "Distance")).toHaveValue("Half marathon");
    expect(field(dialog, "Date")).toHaveValue("2027-03-20");
    expect(field(dialog, "Goal time")).toHaveValue("1:39:00");
    expect(dialog).toHaveTextContent(
      "Saving rebuilds the plan. Claude proposes a new skeleton and detail window, the guardrails check it, and you approve it. Your current plan stays active until then.",
    );
    const save = within(dialog).getByRole("button", SAVE);
    expect(save).toBeDisabled();
    fireEvent.change(field(dialog, "Name"), {
      target: { value: " Spring Half " },
    });
    expect(save).toBeDisabled();
    fireEvent.change(field(dialog, "Goal time"), {
      target: { value: "1:42:00" },
    });
    fireEvent.click(save);

    expect(
      await screen.findByRole("dialog", { name: "Building your event plan" }),
    ).toBeInTheDocument();
    expect(changed).toEqual([{ ...EVENT, goalS: 6120 }]);
  });

  it.each([
    "A new plan waits for your approval. Approve or reject it first.",
    "A plan build is already running.",
    "Pick a date from Monday March 1 on: the whole taper must be in weeks that have not started.",
    "Remove the tune-up race City 10K first: it is not before the new event week.",
    "The event and the goal did not change.",
  ])(
    "shows the refusal %s in the dialog, which stays usable",
    async (reason) => {
      let calls = 0;
      const dialog = await openEdit({
        builds: {
          ...buildsWith([null]),
          changeEvent: () => {
            calls += 1;
            return Promise.reject(new PlansError(reason));
          },
        },
      });
      fireEvent.change(field(dialog, "Date"), {
        target: { value: "2027-02-27" },
      });
      fireEvent.click(within(dialog).getByRole("button", SAVE));

      expect(await within(dialog).findByRole("alert")).toHaveTextContent(
        reason,
      );
      fireEvent.change(field(dialog, "Date"), {
        target: { value: "2027-04-03" },
      });
      fireEvent.click(within(dialog).getByRole("button", SAVE));
      await waitFor(() => {
        expect(calls).toBe(2);
      });
    },
  );

  it("sends once and ignores a close while it saves, shows no refusal in the removal, then closes with Escape", async () => {
    let calls = 0;
    let fail: (error: Error) => void = () => undefined;
    const dialog = await openEdit({
      builds: {
        ...buildsWith([null]),
        changeEvent: () => {
          calls += 1;
          return new Promise((_, reject) => {
            fail = reject;
          });
        },
      },
    });
    fireEvent.change(field(dialog, "Goal time"), {
      target: { value: "1:42:00" },
    });
    const save = within(dialog).getByRole("button", SAVE);
    fireEvent.click(save);
    fireEvent.click(save);
    fireEvent.keyDown(document, { key: "Escape" });
    fireEvent.click(within(dialog).getByRole("button", { name: "Cancel" }));
    fireEvent.click(within(dialog).getByRole("button", { name: "Close" }));

    expect(save).toBeDisabled();
    expect(
      within(dialog).getByRole("button", { name: "Remove event" }),
    ).toBeDisabled();
    expect(calls).toBe(1);
    act(() => {
      fail(new PlansError("A plan build is already running."));
    });
    expect(await within(dialog).findByRole("alert")).toHaveTextContent(
      "A plan build is already running.",
    );
    fireEvent.click(
      within(dialog).getByRole("button", { name: "Remove event" }),
    );
    expect(within(dialog).queryByRole("alert")).toBeNull();
    fireEvent.keyDown(document, { key: "Escape" });
    expect(screen.queryByRole("dialog")).toBeNull();
  });

  it("warns about a goal faster than the predicted range, and keeps an unchanged goal from being sent", async () => {
    const changed: GoalEvent[] = [];
    const fast = { ...EVENT, goalS: 5520, tuneUps: [] };
    const active = PLAN_PLANS.active && { ...PLAN_PLANS.active, event: fast };
    const dialog = await openEdit({
      plans: plansWith({ active, pending: null }),
      builds: buildsWith([null], [], [], [], changed),
      predictions: predictionsWith(PREDICTION),
    });

    const warning = await within(dialog).findByRole("alert");
    expect(warning).toHaveTextContent("the predicted range is 1:38:44–1:42:46");
    const keep = within(warning).getByRole("button", {
      name: "Keep 1:32:00 and continue",
    });
    expect(keep).toBeDisabled();
    fireEvent.click(keep);
    fireEvent.click(
      within(warning).getByRole("button", { name: "Use 1:39:00" }),
    );
    expect(field(dialog, "Goal time")).toHaveValue("1:39:00");
    expect(within(dialog).getByRole("button", SAVE)).toBeEnabled();
    fireEvent.change(field(dialog, "Goal time"), {
      target: { value: "1:35:00" },
    });
    fireEvent.click(
      within(dialog).getByRole("button", { name: "Keep 1:35:00 and continue" }),
    );

    expect(
      await screen.findByRole("dialog", { name: "Building your event plan" }),
    ).toBeInTheDocument();
    expect(changed).toEqual([{ ...EVENT, goalS: 5700 }]);
  });

  it("compares the new plan with the active one, shows an out-of-date approval, then approves it, and Today shows the new goal", async () => {
    const reason =
      "This plan is out of date: its taper starts in a week that has started. Change the event again.";
    const edited = {
      ...PLAN,
      id: 4,
      event: { ...EVENT, goalS: 6120, tuneUps: [] },
    };
    const base = plansWith({ active: PLAN_PLANS.active, pending: edited });
    let approvals = 0;
    const plans = {
      ...base,
      approve: (id: number) =>
        approvals++ === 0
          ? Promise.reject(new PlansError(reason))
          : base.approve(id),
    };
    renderAt("/plan", { plans });

    const banner = await screen.findByRole("region", { name: "New plan" });
    expect(banner).toHaveTextContent(
      "New event plan waiting for your approvalIt passed the guardrails. Your event plan stays active until you approve this one.",
    );
    expect(headerGoal()).toMatch(/^1:42:00/);
    fireEvent.click(
      within(banner).getByRole("button", { name: "Show the active plan" }),
    );
    expect(headerGoal()).toMatch(/^1:39:00/);
    fireEvent.click(within(banner).getByRole("button", { name: "Approve" }));
    expect(await within(banner).findByRole("alert")).toHaveTextContent(reason);
    fireEvent.click(within(banner).getByRole("button", { name: "Approve" }));

    await waitFor(() => {
      expect(screen.queryByRole("region", { name: "New plan" })).toBeNull();
    });
    expect(headerGoal()).toMatch(/^1:42:00/);
    expect(planActions()).toContain("Edit event or goal");
    cleanup();
    renderAt("/", { plans });
    await screen.findByRole("heading", { level: 1, name: "Spring Half" });
    expect(headerGoal()).toMatch(/^1:42:00/);
  });

  it("asks before it removes the event, with the saved target, keeps it with Keep, then builds a maintenance plan", async () => {
    const removed: number[] = [];
    const target = () => Promise.resolve(22.4 * METERS_PER_MILE);
    const dialog = await openEdit({
      plans: plansWith(RACE_PLANS, { target }),
      builds: buildsWith([null], [], [], [], [], removed),
    });
    const remove = { name: "Remove event" };
    fireEvent.click(within(dialog).getByRole("button", remove));

    expect(dialog).toHaveTextContent(
      "Remove Spring Half? Claude builds a maintenance plan from your current fitness. It starts next Monday. Your event plan stays active until you approve the new plan.",
    );
    const field = within(dialog).getByLabelText("Weekly volume target (mi)");
    await waitFor(() => {
      expect(field).toHaveValue(22);
    });
    expect(dialog).toHaveTextContent("Your baseline is 25 mi/week");
    fireEvent.click(within(dialog).getByRole("button", { name: "Keep" }));
    expect(within(dialog).getByLabelText("Goal time")).toHaveValue("1:39:00");
    fireEvent.click(within(dialog).getByRole("button", remove));
    await waitFor(() => {
      expect(
        within(dialog).getByLabelText("Weekly volume target (mi)"),
      ).toHaveValue(22);
    });
    fireEvent.click(
      within(dialog).getByRole("button", { name: "Remove and rebuild" }),
    );

    expect(
      await screen.findByRole("dialog", {
        name: "Building your maintenance plan",
      }),
    ).toBeInTheDocument();
    // The field shows whole miles, and an untouched target is sent as it was saved.
    expect(removed).toEqual([22.4 * METERS_PER_MILE]);
  });

  it("starts the target from current fitness with none saved, ignores a close while it removes, and shows a refusal", async () => {
    let calls = 0;
    let fail: (error: Error) => void = () => undefined;
    const dialog = await openEdit({
      builds: {
        ...buildsWith([null]),
        removeEvent: () => {
          calls += 1;
          return new Promise((_, reject) => {
            fail = reject;
          });
        },
      },
    });
    fireEvent.click(
      within(dialog).getByRole("button", { name: "Remove event" }),
    );
    const field = within(dialog).getByLabelText("Weekly volume target (mi)");
    await waitFor(() => {
      expect(field).toHaveValue(25);
    });
    const removeAndRebuild = within(dialog).getByRole("button", {
      name: "Remove and rebuild",
    });
    fireEvent.change(field, { target: { value: "2" } });
    expect(removeAndRebuild).toBeDisabled();
    fireEvent.change(field, { target: { value: "24" } });
    fireEvent.click(removeAndRebuild);
    fireEvent.click(removeAndRebuild);
    fireEvent.keyDown(document, { key: "Escape" });
    fireEvent.click(within(dialog).getByRole("button", { name: "Close" }));

    expect(within(dialog).getByRole("button", { name: "Keep" })).toBeDisabled();
    expect(calls).toBe(1);
    fail(new PlansError("There is no event to remove."));
    expect(await within(dialog).findByRole("alert")).toHaveTextContent(
      "There is no event to remove.",
    );
    expect(removeAndRebuild).toBeEnabled();
    fireEvent.keyDown(document, { key: "Escape" });
    expect(screen.queryByRole("dialog")).toBeNull();
  });

  it("starts the target empty when the target and current fitness cannot be read, and removes with a typed target", async () => {
    const removed: number[] = [];
    const fail = () => Promise.reject(new PlansError("Network error."));
    const dialog = await openEdit({
      plans: plansWith(RACE_PLANS, { target: fail, fitness: fail }),
      builds: buildsWith([null], [], [], [], [], removed),
    });
    fireEvent.click(
      within(dialog).getByRole("button", { name: "Remove event" }),
    );

    expect(
      await within(dialog).findByText(
        "Your saved target and current fitness could not be read. Enter a weekly volume target.",
      ),
    ).toBeInTheDocument();
    const field = within(dialog).getByLabelText("Weekly volume target (mi)");
    expect(field).toHaveValue(null);
    expect(within(dialog).queryByRole("alert")).toBeNull();
    fireEvent.change(field, { target: { value: "24" } });
    fireEvent.click(
      within(dialog).getByRole("button", { name: "Remove and rebuild" }),
    );

    expect(
      await screen.findByRole("dialog", {
        name: "Building your maintenance plan",
      }),
    ).toBeInTheDocument();
    expect(removed).toEqual([24 * METERS_PER_MILE]);
  });
});

describe("a recovery block", () => {
  type EventResult = NonNullable<
    Awaited<ReturnType<PlansClient["eventResult"]>>
  >;

  /**
   * The active block after a goal event: 2 easy weeks from Mon Nov 30, mobility on Tuesday of
   * week 1.
   */
  const BLOCK: Plan = {
    ...PLAN,
    kind: "recovery",
    state: "active",
    event: null,
    weeks: PLAN.weeks
      .slice(0, 2)
      .map((week) => ({ ...week, phase: "base", liftSets: 0 })),
    sessions: [
      run("2026-12-02", "easy", 4, "easy", "Optional · easy, by feel"),
      run("2026-12-04", "easy", 4, "easy", "Optional · easy, by feel"),
      run("2026-12-08", "easy", 5, "easy", "Easy"),
    ],
    lifts: [],
    mobility: [
      {
        id: 41,
        on: "2026-12-01",
        minutes: 20,
        description: "Mobility: hips, calves and ankles",
        state: "planned",
        markedAt: null,
      },
    ],
    approvedAt: "2026-11-30T05:00:00",
  };
  const RECOVERY_PLANS: Plans = { active: BLOCK, pending: null };

  const RACE = {
    garminId: 3001,
    name: "Spring Half",
    distanceM: 21_300,
    durationS: 5922,
    averageHr: 168,
  };

  /** The Spring Half on Sunday Nov 29 in 1:38:42, against a goal of 1:39:00. */
  const RESULT: EventResult = {
    planId: 3,
    event: {
      name: "Spring Half",
      distanceM: 21_097.5,
      runOn: "2026-11-29",
      goalS: 5940,
    },
    activity: RACE,
    met: true,
  };

  /** Tuesday of week 1 of the block. */
  const TUESDAY = new Date(2026, 11, 1, 7);

  function renderBlock(
    result: EventResult | null = RESULT,
    now = TUESDAY,
    plans = RECOVERY_PLANS,
  ): void {
    renderAt("/plan", {
      plans: plansWith(plans, {
        eventResult: () => Promise.resolve(result),
      }),
      now,
    });
  }

  it.each(["/", "/plan"])(
    "%s renders a recovery block with no event and mobility",
    async (path) => {
      renderAt(path, {
        plans: plansWith(RECOVERY_PLANS),
        now: TUESDAY,
      });

      expect(await screen.findAllByText(/Optional · easy/)).not.toHaveLength(0);
      expect(screen.queryByRole("alert")).not.toBeInTheDocument();
    },
  );

  it("shows the result of the goal event on the Plan page", async () => {
    renderBlock();

    expect(
      await screen.findByText("Tuesday, Dec 1 · after the Spring Half"),
    ).toBeInTheDocument();
    expect(
      screen.getByRole("heading", { level: 1, name: "Recovery block" }),
    ).toBeInTheDocument();
    const result = screen.getByRole("region", { name: "Event result" });
    expect(within(result).getByText("Goal event · Sun, Nov 29")).toBeVisible();
    expect(within(result).getByText("Goal met")).toBeVisible();
    expect(within(result).getByText("1:38:42")).toBeVisible();
    expect(within(result).getByText("goal 1:39:00")).toBeVisible();
    expect(within(result).getByText("7:32 /mi · HR 168")).toBeVisible();
    expect(within(result).queryByText(/slower than the goal/)).toBeNull();
    expect(
      within(result).getByRole("link", { name: "Review the race" }),
    ).toHaveAttribute("href", "/activities/3001");
  });

  it("shows the recovery block and its easy weeks on the Plan page", async () => {
    renderBlock();

    const block = await screen.findByRole("region", {
      name: "Recovery block",
    });
    expect(
      within(block).getByText("Recovery block · week 1 of 2"),
    ).toBeVisible();
    expect(within(block).getByText("Nov 30 – Dec 13")).toBeVisible();
    expect(
      within(block).getByText(
        "Easy runs only, no hard sessions, mobility in place of lifting in week 1. Every session of week 1 is optional.",
      ),
    ).toBeVisible();
    expect(within(block).getByText("Week 1 · 0 of 3 done")).toBeVisible();
    expect(within(block).getByText("Week 2 · 0 of 1 done")).toBeVisible();

    const detail = screen.getByRole("region", { name: "Detail window" });
    expect(
      within(detail).getByText("Recovery block · easy weeks"),
    ).toBeVisible();
    const tags = detail.querySelectorAll(".session__tag");
    expect(new Set([...tags].map((tag) => tag.textContent))).toEqual(
      new Set(["EASY", "MOB"]),
    );
    const week1 = within(detail).getByRole("region", { name: "Week 1" });
    expect(within(week1).getByText("8.0 mi · optional")).toBeVisible();
    expect(within(week1).getAllByText("Rest")).toHaveLength(4);
    expect(
      within(week1).getByRole("button", { name: /^Mobility / }),
    ).toHaveTextContent("MOBMobility20 min");
    expect(await openSession(/^Mobility /)).toHaveTextContent(
      "Mobility · 20 minPlannedMobility: hips, calves and ankles",
    );
    const week2 = within(detail).getByRole("region", { name: "Week 2" });
    expect(within(week2).getByText("Week 2").nextSibling).toHaveTextContent(
      "5.0 mi",
    );
    expect(within(week2).queryByText(/Mobility/)).toBeNull();
  });

  it("shows no part of an event plan or a maintenance plan", async () => {
    renderBlock();

    await screen.findByRole("region", { name: "Event result" });
    for (const name of ["Skeleton", "Tune-up races", "Guardrails"]) {
      expect(screen.queryByRole("region", { name })).toBeNull();
    }
    for (const name of [
      "Add tune-up race",
      "Edit event or goal",
      "Add an event",
    ]) {
      expect(screen.queryByRole("button", { name })).toBeNull();
    }
    for (const text of [
      "Goal",
      "Predicted",
      "Event",
      "To go",
      "Weekly target",
      "Training for something?",
      "Detail window · full sessions",
      "2 weeks · all full sessions",
    ]) {
      expect(screen.queryByText(text)).toBeNull();
    }
    expect(screen.queryByText(/rolls forward/)).toBeNull();
  });

  it("says by how much a finish missed the goal", async () => {
    renderBlock({
      ...RESULT,
      activity: { ...RACE, durationS: 6000 },
      met: false,
    });

    const result = await screen.findByRole("region", { name: "Event result" });
    expect(within(result).getByText("Goal missed")).toBeVisible();
    expect(within(result).getByText("1:40:00")).toBeVisible();
    expect(within(result).getByText("1:00 slower than the goal")).toBeVisible();
    expect(within(result).queryByText("Goal met")).toBeNull();
  });

  it("says the goal is met by a finish exactly at the goal", async () => {
    renderBlock({ ...RESULT, activity: { ...RACE, durationS: 5940 } });

    const result = await screen.findByRole("region", { name: "Event result" });
    expect(within(result).getByText("Goal met")).toBeVisible();
    expect(within(result).getByText("1:39:00")).toBeVisible();
    expect(within(result).queryByText(/slower than the goal/)).toBeNull();
  });

  it("with no finish yet, says a late upload becomes the result and shows no time", async () => {
    renderBlock({ ...RESULT, activity: null, met: null });

    const result = await screen.findByRole("region", { name: "Event result" });
    expect(
      within(result).getByText(
        "No finish found yet. A run of about 13.1 mi on Sun, Nov 29 becomes the result when it syncs.",
      ),
    ).toBeVisible();
    expect(within(result).getByText("goal 1:39:00")).toBeVisible();
    expect(within(result).queryByText(/Goal met|Goal missed/)).toBeNull();
    expect(within(result).queryByText(/slower/)).toBeNull();
    expect(within(result).queryByText("1:38:42")).toBeNull();
    expect(within(result).queryByRole("link")).toBeNull();
    expect(result.querySelector(".result__time")).toBeNull();
  });

  it("shows the finish with no chip when the event has no goal", async () => {
    renderBlock({ ...RESULT, event: { ...RESULT.event, goalS: 0 } });

    const result = await screen.findByRole("region", { name: "Event result" });
    expect(within(result).getByText("1:38:42")).toBeVisible();
    expect(within(result).queryByText(/Goal met|Goal missed/)).toBeNull();
    expect(within(result).queryByText(/goal/)).toBeNull();
  });

  it("shows why the result cannot load, and the rest of the block", async () => {
    renderAt("/plan", {
      plans: plansWith(RECOVERY_PLANS, {
        eventResult: () => Promise.reject(new PlansError("Network error.")),
      }),
      now: TUESDAY,
    });

    expect(await screen.findByRole("alert")).toHaveTextContent(
      "The event result cannot load. Network error.",
    );
    expect(screen.getByText("Recovery block", { selector: "p" })).toBeVisible();
    expect(screen.queryByText(/No finish found/)).toBeNull();
    expect(
      screen.getByRole("region", { name: "Recovery block" }),
    ).toBeVisible();
    expect(screen.getByRole("button", { name: /^Mobility / })).toBeVisible();
  });
  it("shows week 1 as skipped, not missed, in week 2", async () => {
    const skipped = { state: "skipped" as const };
    const plans = changeRuns(RECOVERY_PLANS, {
      "2026-12-02": { state: "completed", activity: linkedRun(4) },
      "2026-12-04": skipped,
    });
    const mobility = BLOCK.mobility.map((m) => ({ ...m, ...skipped }));
    renderBlock(RESULT, new Date(2026, 11, 9, 7), {
      active: plans.active && { ...plans.active, mobility },
      pending: null,
    });

    const block = await screen.findByRole("region", { name: "Recovery block" });
    expect(
      within(block).getByText("Recovery block · week 2 of 2"),
    ).toBeVisible();
    expect(
      within(block).getByText("Easy runs only, no hard sessions."),
    ).toBeVisible();
    expect(within(block).getByText("Week 1 · 1 of 3 done")).toBeVisible();
    const week1 = screen.getByRole("region", { name: "Week 1" });
    expect(within(week1).getAllByText("Skipped")).toHaveLength(2);
    expect(
      within(week1).getByText("Done", { selector: ".chip" }),
    ).toBeVisible();
    expect(within(week1).queryByText("Missed")).toBeNull();
  });

  it.each([
    [new Date(2026, 10, 28, 7), "Recovery block · starts Mon, Nov 30"],
    [new Date(2026, 11, 14, 7), "Recovery block · ended Sun, Dec 13"],
  ])("on %s, the block card reads %s", async (now, text) => {
    renderBlock(RESULT, now);

    const block = await screen.findByRole("region", { name: "Recovery block" });
    expect(within(block).getByText(text)).toBeVisible();
    expect(within(block).queryByText(/week \d of/)).toBeNull();
  });

  it("shows what comes next: the maintenance plan from the Monday after the block", async () => {
    renderBlock();

    const next = await screen.findByRole("region", { name: "What comes next" });
    expect(within(next).getByText("Next · from Mon, Dec 14")).toBeVisible();
    expect(
      await within(next).findByText("Maintenance plan · 25 mi/week"),
    ).toBeVisible();
    expect(
      within(next).getByText(
        "Starts on its own when the recovery block ends. Add an event now to build an event plan instead.",
      ),
    ).toBeVisible();
    expect(
      within(next).getByRole("link", { name: "Change target" }),
    ).toHaveAttribute("href", "/settings");

    fireEvent.click(
      within(next).getByRole("button", { name: "Add next event" }),
    );
    const dialog = await screen.findByRole("dialog", { name: "Add an event" });
    expect(
      within(dialog).getByText(
        "The event plan starts from your current fitness (25 mi/week, long run 9 mi). The recovery block stays active until you approve the new plan.",
      ),
    ).toBeVisible();
  });

  it("shows the saved weekly volume target as the next plan's target", async () => {
    renderAt("/plan", {
      plans: plansWith(RECOVERY_PLANS, {
        target: () => Promise.resolve(30 * METERS_PER_MILE),
      }),
      now: TUESDAY,
    });

    const next = await screen.findByRole("region", { name: "What comes next" });
    expect(
      await within(next).findByText("Maintenance plan · 30 mi/week"),
    ).toBeVisible();
  });

  it("shows no next plan while a build runs", async () => {
    renderAt("/plan", {
      plans: plansWith(RECOVERY_PLANS),
      builds: buildsWith([maintenanceBuild()]),
      now: TUESDAY,
    });

    expect(
      await screen.findByText("Building your plan · try 1 of 3"),
    ).toBeVisible();
    expect(
      screen.queryByRole("region", { name: "What comes next" }),
    ).toBeNull();
  });

  it("shows no next plan while a new plan waits, and keeps the block active", async () => {
    renderAt("/plan", {
      plans: plansWith({ active: BLOCK, pending: PLAN }),
      now: TUESDAY,
    });

    expect(
      await screen.findByText(
        "It passed the guardrails. Your recovery block stays active until you approve this one.",
      ),
    ).toBeVisible();
    expect(
      screen.queryByRole("region", { name: "What comes next" }),
    ).toBeNull();
  });

  it.each([
    ["no build", null],
    ["a failed event build", buildOf(EVENT, { state: "failed" })],
    ["a rejected event plan", buildOf(EVENT, { state: "ready" })],
  ])(
    "after the block with %s, says code builds the maintenance plan",
    async (_, latest) => {
      renderAt("/plan", {
        plans: plansWith(RECOVERY_PLANS, {
          eventResult: () => Promise.resolve(RESULT),
        }),
        builds: buildsWith([latest]),
        now: new Date(2026, 11, 14, 7),
      });

      const next = await screen.findByRole("region", {
        name: "What comes next",
      });
      expect(within(next).getByText("Next · now")).toBeVisible();
      expect(
        await within(next).findByText("Maintenance plan · 25 mi/week"),
      ).toBeVisible();
      expect(
        within(next).getByText(
          "The recovery block has ended. Code builds your maintenance plan now.",
        ),
      ).toBeVisible();
      expect(
        within(next).queryByRole("button", { name: "Try again" }),
      ).toBeNull();
    },
  );

  it.each([
    [
      "failed",
      "The recovery block has ended, and your maintenance plan could not be built. Code tries again once a day, or you can try again now.",
    ],
    [
      "ready",
      "The recovery block has ended, and no maintenance plan waits for your approval. You can build one now.",
    ],
  ] as const)(
    "after a %s maintenance build and no plan waiting, the runner tries again once",
    async (state, text) => {
      const targets: number[] = [];
      let finish = (): void => undefined;
      const builds = buildsWith(
        [maintenanceBuild({ state, error: "Claude is down." })],
        [],
        targets,
      );
      renderAt("/plan", {
        plans: plansWith(RECOVERY_PLANS),
        builds: {
          ...builds,
          startMaintenance: (weeklyTargetM) =>
            new Promise<PlanBuild>((resolve) => {
              finish = () => {
                resolve(builds.startMaintenance(weeklyTargetM));
              };
            }),
        },
        now: new Date(2026, 11, 14, 7),
      });

      const next = await screen.findByRole("region", {
        name: "What comes next",
      });
      expect(await within(next).findByText(text)).toBeVisible();
      expect(
        screen.queryByRole("region", { name: "Plan build" }) !== null,
      ).toBe(state === "failed");
      const again = within(next).getByRole("button", { name: "Try again" });
      fireEvent.click(again);
      fireEvent.click(again);
      expect(again).toBeDisabled();
      finish();

      expect(
        await screen.findByRole("dialog", {
          name: "Building your maintenance plan",
        }),
      ).toBeInTheDocument();
      expect(targets).toEqual([20 * METERS_PER_MILE]);
    },
  );

  it("shows why a new try cannot start", async () => {
    renderAt("/plan", {
      plans: plansWith(RECOVERY_PLANS),
      builds: {
        ...buildsWith([maintenanceBuild({ state: "failed" })]),
        startMaintenance: () =>
          Promise.reject(new PlansError("A plan build is running.")),
      },
      now: new Date(2026, 11, 14, 7),
    });

    const next = await screen.findByRole("region", { name: "What comes next" });
    fireEvent.click(within(next).getByRole("button", { name: "Try again" }));

    expect(await within(next).findByRole("alert")).toHaveTextContent(
      "A plan build is running.",
    );
  });

  it("marks a mobility session done, and undoes the mark", async () => {
    const calls: string[] = [];
    const plans = plansWith(RECOVERY_PLANS);
    renderAt("/plan", {
      plans: {
        ...plans,
        markMobility: (id) => {
          calls.push(`mark ${String(id)}`);
          return plans.markMobility(id);
        },
        unmarkMobility: (id) => {
          calls.push(`unmark ${String(id)}`);
          return plans.unmarkMobility(id);
        },
      },
      now: TUESDAY,
    });

    const dialog = await openSession(/^Mobility /);
    expect(
      within(dialog).queryByText("Done", { selector: ".chip" }),
    ).toBeNull();
    // No session of a recovery block moves by hand.
    expect(within(dialog).queryByText(/^Move/)).toBeNull();
    fireEvent.click(within(dialog).getByRole("button", { name: "Done" }));

    const undo = await within(dialog).findByRole("button", { name: "Undo" });
    expect(
      within(dialog).getByText("Done", { selector: ".chip" }),
    ).toBeVisible();
    fireEvent.click(undo);

    expect(
      await within(dialog).findByRole("button", { name: "Done" }),
    ).toBeVisible();
    expect(
      within(dialog).queryByText("Done", { selector: ".chip" }),
    ).toBeNull();
    expect(calls).toEqual(["mark 41", "unmark 41"]);
  });

  it("sends one mark for two clicks, and shows why a mark fails", async () => {
    let calls = 0;
    let fail: (error: Error) => void = () => undefined;
    renderAt("/plan", {
      plans: plansWith(RECOVERY_PLANS, {
        markMobility: () => {
          calls += 1;
          return new Promise((_, reject) => {
            fail = reject;
          });
        },
        eventResult: () => Promise.resolve(RESULT),
      }),
      now: TUESDAY,
    });

    const dialog = await openSession(/^Mobility /);
    const done = within(dialog).getByRole("button", { name: "Done" });
    fireEvent.click(done);
    fireEvent.click(done);
    expect(done).toBeDisabled();
    act(() => {
      fail(new PlansError("Only a session of the active plan can be marked."));
    });

    expect(await within(dialog).findByRole("alert")).toHaveTextContent(
      "Only a session of the active plan can be marked.",
    );
    expect(calls).toBe(1);
    expect(done).toBeEnabled();
    expect(screen.getByRole("region", { name: "Event result" })).toBeVisible();
  });

  it("offers no mark on a block that is not active", async () => {
    renderAt("/plan", {
      plans: plansWith({
        active: null,
        pending: { ...BLOCK, state: "pending" },
      }),
      now: TUESDAY,
    });

    const dialog = await openSession(/^Mobility /);
    expect(dialog).toHaveTextContent("Mobility · 20 min");
    expect(screen.queryByRole("button", { name: "Done" })).toBeNull();
  });

  it("shows today's mobility, the week with mobility and the last event on Today", async () => {
    renderAt("/", {
      plans: plansWith(RECOVERY_PLANS, {
        eventResult: () => Promise.resolve(RESULT),
      }),
      now: TUESDAY,
    });

    expect(
      await screen.findByText("Tuesday, Dec 1 · Recovery block · week 1 of 2"),
    ).toBeVisible();
    expect(
      screen.getByRole("heading", { level: 1, name: "Recovery block" }),
    ).toBeVisible();
    const today = screen.getByRole("region", { name: "Today's session" });
    expect(within(today).getByText("Today · Mobility session")).toBeVisible();
    expect(within(today).getByText("Mobility · 20 min")).toBeVisible();
    expect(within(today).queryByText("Rest day")).toBeNull();
    const week = screen.getByRole("region", { name: "This week" });
    expect(within(week).getByText("MOB")).toBeVisible();
    expect(within(week).getAllByText("Rest")).toHaveLength(4);
    const last = await screen.findByRole("region", { name: "Last event" });
    expect(within(last).getByText("Last event · Nov 29")).toBeVisible();
    expect(within(last).getByText("Spring Half")).toBeVisible();
    expect(within(last).getByText("1:38:42")).toBeVisible();
    expect(within(last).getByText("goal 1:39:00")).toBeVisible();
    expect(screen.queryByRole("region", { name: "Skeleton" })).toBeNull();
    expect(screen.queryByText(/Event plan/)).toBeNull();
  });

  it.each([
    [new Date(2026, 11, 2, 7), "Today · Easy run"],
    [new Date(2026, 11, 3, 7), "Rest day"],
  ])("on %s, today's session of the block is %s", async (now, text) => {
    renderAt("/", { plans: plansWith(RECOVERY_PLANS), now });

    const today = await screen.findByRole("region", {
      name: "Today's session",
    });
    expect(within(today).getByText(text)).toBeVisible();
    expect(within(today).queryByText(/Mobility/)).toBeNull();
  });

  it("before the block starts, Today says when", async () => {
    renderAt("/", { plans: plansWith(RECOVERY_PLANS) });

    expect(
      await screen.findByText(
        "Sunday, Nov 29 · Recovery block · starts Mon, Nov 30",
      ),
    ).toBeVisible();
  });

  it("shows the skipped sessions of week 1 as skipped on Today", async () => {
    const skipped = { state: "skipped" as const };
    const plans = changeRuns(RECOVERY_PLANS, {
      "2026-12-02": skipped,
      "2026-12-04": skipped,
    });
    const mobility = BLOCK.mobility.map((m) => ({ ...m, ...skipped }));
    renderAt("/", {
      plans: plansWith({
        active: plans.active && { ...plans.active, mobility },
        pending: null,
      }),
      now: new Date(2026, 11, 6, 7),
    });

    const week = await screen.findByRole("region", { name: "This week" });
    expect(within(week).getAllByText("Skipped")).toHaveLength(3);
    expect(within(week).queryByText("Missed")).toBeNull();
  });

  it.each([
    ["maintenance", RESULT, true],
    ["maintenance", null, false],
    ["event", RESULT, false],
  ] as const)(
    "with a %s plan and the result %o, Today shows the last event: %s",
    async (kind, result, shown) => {
      const plan: Plan = {
        ...BLOCK,
        kind,
        mobility: [],
        weeklyTargetM: 20 * METERS_PER_MILE,
      };
      renderAt("/", {
        plans: plansWith(
          { active: plan, pending: null },
          { eventResult: () => Promise.resolve(result) },
        ),
        now: TUESDAY,
      });

      await screen.findByRole("region", { name: "This week" });
      if (shown) {
        const last = await screen.findByRole("region", { name: "Last event" });
        expect(within(last).getByText("1:38:42")).toBeVisible();
      } else {
        await waitFor(() => {
          expect(
            screen.queryByRole("region", { name: "Last event" }),
          ).toBeNull();
        });
      }
    },
  );

  it("shows why the last event cannot load, and the rest of Today", async () => {
    renderAt("/", {
      plans: plansWith(RECOVERY_PLANS, {
        eventResult: () => Promise.reject(new PlansError("Network error.")),
      }),
      now: TUESDAY,
    });

    expect(
      await screen.findByText("The event result cannot load. Network error."),
    ).toBeVisible();
    expect(
      screen.getByRole("region", { name: "Today's session" }),
    ).toHaveTextContent("Mobility · 20 min");
    expect(screen.getByRole("region", { name: "This week" })).toBeVisible();
  });

  it.each([
    [
      null,
      "The recovery block has ended. Code builds your maintenance plan now.",
      "Open the plan",
    ],
    [
      maintenanceBuild({ state: "failed" }),
      "The recovery block has ended, and your maintenance plan could not be built. Code tries again once a day.",
      "Try again on the Plan page",
    ],
  ])(
    "after the block, with the build %o, Today says what comes next",
    async (build, text, link) => {
      renderAt("/", {
        plans: plansWith(RECOVERY_PLANS),
        builds: buildsWith([build]),
        now: new Date(2026, 11, 14, 7),
      });

      const next = await screen.findByRole("region", { name: "Next plan" });
      expect(await within(next).findByText(text)).toBeVisible();
      expect(within(next).getByRole("link", { name: link })).toHaveAttribute(
        "href",
        "/plan",
      );
    },
  );

  it.each([
    ["during the block", TUESDAY, null],
    ["after the block with a plan waiting", new Date(2026, 11, 14, 7), PLAN],
  ])("%s, Today says nothing of the next plan", async (_, now, pending) => {
    renderAt("/", { plans: plansWith({ active: BLOCK, pending }), now });

    await screen.findByRole("region", { name: "Today's session" });
    await screen.findByRole("region", { name: "This week" });
    expect(screen.queryByRole("region", { name: "Next plan" })).toBeNull();
    expect(screen.queryByText(/Code builds your maintenance plan/)).toBeNull();
    expect(screen.queryByRole("button", { name: "Add an event" })).toBeNull();
    expect(
      screen.queryByRole("region", { name: "Lifting session" }),
    ).toBeNull();
    expect(screen.queryByText(/Lifting session|Hevy/)).toBeNull();
  });
});

describe("Escape in a dialog", () => {
  it("reaches the close of the latest render, even before the effects run", () => {
    const closed: string[] = [];
    function Probe(): ReactElement {
      const [saving, setSaving] = useState(true);
      useEscape(() => {
        closed.push(saving ? "while saving" : "after saving");
      });
      // Escape right after the commit that ends the save, before the passive effects.
      useLayoutEffect(() => {
        if (!saving) {
          document.dispatchEvent(
            new KeyboardEvent("keydown", { key: "Escape" }),
          );
        }
      }, [saving]);
      return (
        <button
          type="button"
          onClick={() => {
            setSaving(false);
          }}
        >
          Done
        </button>
      );
    }
    render(<Probe />);

    fireEvent.click(screen.getByRole("button", { name: "Done" }));

    expect(closed).toEqual(["after saving"]);
  });
});

describe("Disruption dialog", () => {
  function renderDialog(
    client: DisruptionsClient,
    editing: Disruption | null = null,
  ): { onClose: () => void; onSaved: () => void } {
    const onClose = vi.fn();
    const onSaved = vi.fn();
    render(
      <SettingsProvider client={settingsWith()}>
        <SyncProvider client={syncWith(NEVER_SYNCED)} clock={() => NOW}>
          <DisruptionDialog
            client={client}
            limits={DISRUPTION_LIMITS}
            editing={editing}
            onClose={onClose}
            onSaved={onSaved}
          />
        </SyncProvider>
      </SettingsProvider>,
    );
    return { onClose, onSaved };
  }

  function enter(label: string, value: string): void {
    fireEvent.change(screen.getByLabelText(label), { target: { value } });
  }

  it("does not save an end date before the start date, and then adds the disruption", async () => {
    const add = vi.fn(() =>
      Promise.resolve({ id: 7, revision: 1, ruleRowId: 30, proposalId: 31 }),
    );
    const { onSaved } = renderDialog(disruptionsWith([], { add }));
    const dialog = screen.getByRole("dialog", { name: "Add a disruption" });
    const save = within(dialog).getByRole("button", { name: "Add disruption" });

    enter("From", "2026-12-14");
    enter("To", "2026-12-13");
    enter("Reason", "Travel");
    expect(within(dialog).getByRole("alert")).toHaveTextContent(
      "The end date is before the start date.",
    );
    expect(screen.getByLabelText("To")).toHaveAttribute("aria-invalid", "true");
    expect(save).toBeDisabled();
    expect(within(dialog).getByText("6 of 60 characters")).toBeVisible();
    expect(
      within(dialog).getByRole("radio", { name: /Reduced \(default\)/ }),
    ).toBeChecked();
    expect(
      within(dialog).getByText(
        "No lifting. Each run becomes an easy run of at most 30 minutes.",
      ),
    ).toBeVisible();

    enter("To", "2026-12-18");
    expect(within(dialog).queryByRole("alert")).toBeNull();
    await waitFor(() => {
      expect(save).toBeEnabled();
    });
    fireEvent.click(save);

    await waitFor(() => {
      expect(onSaved).toHaveBeenCalledWith({
        id: 7,
        revision: 1,
        ruleRowId: 30,
        proposalId: 31,
      });
    });
    expect(add).toHaveBeenCalledWith({
      startsOn: "2026-12-14",
      endsOn: "2026-12-18",
      mode: "reduced",
      reason: "Travel",
    });
  });

  it("shows the refusal of the server, stays open while it saves, and then closes with Escape", async () => {
    const sentence = "This range overlaps the disruption of Dec 13 to Dec 14.";
    let refuse: (reason: Error) => void = () => undefined;
    const add = vi.fn(
      () =>
        new Promise<never>((_, reject) => {
          refuse = reject;
        }),
    );
    const preview = vi.fn(() =>
      Promise.resolve({ changes: [], kept: [], proposes: false, empty: true }),
    );
    const { onClose } = renderDialog(disruptionsWith([], { add, preview }));
    enter("From", "2026-12-14");
    enter("To", "2026-12-18");
    enter("Reason", "Travel");
    const save = screen.getByRole("button", { name: "Add disruption" });
    await waitFor(() => {
      expect(save).toBeEnabled();
    });
    fireEvent.click(save);

    fireEvent.keyDown(document, { key: "Escape" });
    expect(onClose).not.toHaveBeenCalled();
    refuse(new DisruptionError(sentence));
    expect(await screen.findByRole("alert")).toHaveTextContent(sentence);
    expect(screen.getByRole("dialog")).toBeVisible();
    // The plan may have changed: Save waits for the preview to be read again.
    expect(save).toBeDisabled();
    await waitFor(() => {
      expect(save).toBeEnabled();
    });
    expect(preview).toHaveBeenCalledTimes(2);
    expect(screen.getByRole("alert")).toHaveTextContent(sentence);
    fireEvent.keyDown(document, { key: "Escape" });
    expect(onClose).toHaveBeenCalledTimes(1);
  });

  it("shows a refused preview and does not save", async () => {
    const sentence = "This range overlaps the disruption of Dec 13 to Dec 14.";
    const preview = vi.fn(() => Promise.reject(new DisruptionError(sentence)));
    renderDialog(disruptionsWith([], { preview }));
    enter("From", "2026-12-14");
    enter("To", "2026-12-18");
    enter("Reason", "Travel");

    expect(await screen.findByRole("alert")).toHaveTextContent(sentence);
    expect(
      screen.getByRole("button", { name: "Add disruption" }),
    ).toBeDisabled();
    expect(screen.getByRole("status", { name: "Preview" })).toBeVisible();
    expect(screen.queryByText("Loading each session change…")).toBeNull();
  });

  it("edits a started disruption: its start date stays, and the mode and end change", async () => {
    const edit = vi.fn(() =>
      Promise.resolve({ id: 7, revision: 2, ruleRowId: 32, proposalId: null }),
    );
    const preview = vi.fn(() =>
      Promise.resolve({ changes: [], kept: [], proposes: false, empty: false }),
    );
    renderDialog(disruptionsWith([], { edit, preview }), {
      ...TRAVEL,
      startsOn: "2026-11-27",
      state: "current",
    });
    const dialog = screen.getByRole("dialog", { name: "Edit the disruption" });

    expect(screen.getByLabelText("From")).toBeDisabled();
    expect(screen.getByLabelText("Reason")).toHaveValue("Travel");
    enter("To", "2026-12-01");
    fireEvent.click(within(dialog).getByRole("radio", { name: /Off/ }));
    const save = within(dialog).getByRole("button", { name: "Save" });
    await waitFor(() => {
      expect(save).toBeEnabled();
    });
    expect(preview).toHaveBeenLastCalledWith(
      {
        startsOn: "2026-11-27",
        endsOn: "2026-12-01",
        mode: "off",
        reason: "Travel",
      },
      7,
    );
    fireEvent.click(save);

    await waitFor(() => {
      expect(edit).toHaveBeenCalledWith(7, {
        startsOn: "2026-11-27",
        endsOn: "2026-12-01",
        mode: "off",
        reason: "Travel",
      });
    });
  });

  it("shows each session change before Save, and a new draft waits for its own preview", async () => {
    const threshold: ActivitySession = {
      ...LONG_RUN,
      id: 9,
      on: "2026-12-16",
      runType: "threshold",
      description: "Hill reps",
      distanceM: 8046.72,
    };
    const lift: ActivitySession = {
      ...LONG_RUN,
      id: 11,
      on: "2026-12-15",
      kind: "lift",
      runType: null,
      description: "",
      distanceM: null,
    };
    const done: ActivitySession = {
      ...LONG_RUN,
      id: 8,
      on: "2026-12-14",
      runType: "easy",
      distanceM: 8046.72,
      state: "completed",
    };
    const preview = vi.fn((draft: { mode: string }) =>
      draft.mode === "off"
        ? new Promise<never>(() => undefined)
        : Promise.resolve({
            changes: [
              { before: lift, after: { ...lift, state: "skipped" as const } },
              {
                before: threshold,
                after: {
                  ...threshold,
                  runType: "easy" as const,
                  description: "",
                  distanceM: 4506.16,
                },
              },
            ],
            kept: [done],
            proposes: true,
            empty: false,
          }),
    );
    renderDialog(disruptionsWith([], { preview }));
    const dialog = screen.getByRole("dialog", { name: "Add a disruption" });
    const save = within(dialog).getByRole("button", { name: "Add disruption" });
    expect(
      within(dialog).getByText(
        "Enter the dates and a reason to see each session change.",
      ),
    ).toBeVisible();

    enter("From", "2026-12-14");
    enter("To", "2026-12-18");
    enter("Reason", "Travel");
    const changes = await within(dialog).findByRole("list", {
      name: "Session changes",
    });
    expect(
      within(changes)
        .getAllByRole("listitem")
        .map((item) => item.textContent),
    ).toEqual([
      "Tue Dec 15 Lifting → Skipped",
      "Wed Dec 16 Hill reps 5.0 mi → Easy run 2.8 mi",
      "Mon Dec 14 Easy run stays: completed",
    ]);
    expect(
      within(dialog).getByText(
        "The plan does not make up skipped sessions. You can carry one long run or hard session over to an easy day just after. Claude will propose changes to the weeks near it. They wait for your approval.",
      ),
    ).toBeVisible();
    expect(preview).toHaveBeenCalledTimes(1);
    expect(save).toBeEnabled();

    fireEvent.click(within(dialog).getByRole("radio", { name: /Off/ }));
    expect(save).toBeDisabled();
    expect(
      within(dialog).getByText("Loading each session change…"),
    ).toBeVisible();
  });

  it("deletes a disruption that has not started, and shows a refusal", async () => {
    const sentence = "A plan build is running. Try again when it ends.";
    const remove = vi
      .fn<DisruptionsClient["remove"]>()
      .mockRejectedValueOnce(new DisruptionError(sentence))
      .mockResolvedValueOnce({ restored: 3, kept: 0 });
    const onDeleted = vi.fn();
    render(
      <SettingsProvider client={settingsWith()}>
        <DeleteDisruptionDialog
          client={disruptionsWith([], { remove })}
          disruption={TRAVEL}
          onClose={() => undefined}
          onDeleted={onDeleted}
        />
      </SettingsProvider>,
    );
    const dialog = screen.getByRole("dialog", {
      name: "Delete this disruption?",
    });
    expect(
      within(dialog).getByText(
        "The sessions in the range come back as they were. Claude's approved changes near it stay; undo them from the adjustment log.",
      ),
    ).toBeVisible();
    const button = within(dialog).getByRole("button", { name: "Delete" });

    fireEvent.click(button);
    expect(await within(dialog).findByRole("alert")).toHaveTextContent(
      sentence,
    );
    fireEvent.click(button);

    await waitFor(() => {
      expect(onDeleted).toHaveBeenCalledWith({ restored: 3, kept: 0 });
    });
    expect(remove.mock.calls).toEqual([[7], [7]]);
  });
});

describe("Carry dialog", () => {
  const mile = METERS_PER_MILE;
  const LONG: LostRun = {
    on: "2026-12-18",
    runType: "long",
    distanceM: 12 * mile,
    paceZone: "easy",
    description: "",
    steps: [],
  };
  const THRESHOLD: LostRun = {
    ...LONG,
    on: "2026-12-15",
    runType: "threshold",
    distanceM: 6 * mile,
  };
  const LOST: Disruption = {
    ...TRAVEL,
    lost: [THRESHOLD, LONG],
    canCarry: true,
  };

  function easy(id: number, on: string): ActivitySession {
    return {
      id,
      on,
      kind: "run",
      runType: "easy",
      description: "",
      distanceM: 3 * mile,
      state: "planned",
      manualLink: false,
    };
  }
  const SUNDAY = easy(21, "2026-12-20");
  const MONDAY = easy(22, "2026-12-21");
  const OPTIONS: CarryOptions = {
    runs: [
      {
        run: THRESHOLD,
        targets: [],
        reason: "Your run on Tue Dec 15 covered it.",
      },
      { run: LONG, targets: [SUNDAY, MONDAY], reason: null },
    ],
    reason: null,
  };

  function previewOf(
    target: ActivitySession,
    warnings: string[] = [],
  ): CarryPreview {
    return {
      change: {
        before: target,
        after: { ...target, runType: "long", distanceM: 12 * mile },
      },
      warnings,
      weekStartsOn: "2026-12-21",
      beforeM: 28 * mile,
      afterM: 37 * mile,
    };
  }

  it("offers only the days that can take a run, shows the trade and its warnings, and carries it", async () => {
    const warning = "The week of Mon Dec 21 then has two long runs.";
    const previewCarry = vi.fn<DisruptionsClient["previewCarry"]>((_, __, id) =>
      Promise.resolve(
        id === 22 ? previewOf(MONDAY, [warning]) : previewOf(SUNDAY),
      ),
    );
    const sentence = "A plan build is running. Try again when it ends.";
    const carry = vi
      .fn<DisruptionsClient["carry"]>()
      .mockRejectedValueOnce(new DisruptionError(sentence))
      .mockResolvedValueOnce(undefined);
    const carried: Disruption = {
      ...LOST,
      canCarry: false,
      carried: { ...LONG, on: "2026-12-21", carriedFrom: "2026-12-18" },
    };
    const list = vi
      .fn<DisruptionsClient["list"]>()
      .mockResolvedValueOnce({ disruptions: [LOST], limits: DISRUPTION_LIMITS })
      .mockResolvedValue({ disruptions: [carried], limits: DISRUPTION_LIMITS });
    renderAt("/disruptions", {
      disruptions: disruptionsWith([], {
        list,
        carryOptions: () => Promise.resolve(OPTIONS),
        previewCarry,
        carry,
      }),
    });

    fireEvent.click(
      await screen.findByRole("button", { name: "Carry a run over" }),
    );
    const dialog = screen.getByRole("dialog", { name: "Carry a run over" });
    expect(dialog).toHaveTextContent("1 to 3 days after the disruption");
    const covered = await within(dialog).findByRole("radio", {
      name: /Threshold run 6.0 mi/,
    });
    expect(covered).toBeDisabled();
    expect(dialog).toHaveTextContent(
      "Tue Dec 15 · Your run on Tue Dec 15 covered it.",
    );
    expect(
      within(dialog).getByRole("radio", { name: /Long run 12.0 mi/ }),
    ).toBeChecked();
    const save = within(dialog).getByRole("button", { name: "Carry over" });
    await waitFor(() => {
      expect(save).toBeEnabled();
    });
    expect(within(dialog).queryByRole("list", { name: "Warnings" })).toBeNull();

    fireEvent.click(within(dialog).getByRole("radio", { name: /Mon Dec 21/ }));
    expect(save).toBeDisabled();
    expect(
      await within(dialog).findByText(
        "Mon Dec 21 Easy run 3.0 mi → Long run 12.0 mi",
      ),
    ).toBeVisible();
    expect(dialog).toHaveTextContent("Week of Mon Dec 21: 28.0 → 37.0 mi");
    expect(
      within(dialog).getByRole("list", { name: "Warnings" }),
    ).toHaveTextContent(warning);

    // A refusal shows its sentence, and the dialog reads the trade again.
    fireEvent.click(save);
    expect(await within(dialog).findByRole("alert")).toHaveTextContent(
      sentence,
    );
    await waitFor(() => {
      expect(save).toBeEnabled();
    });
    fireEvent.click(save);

    const card = await screen.findByText(/^Carried over: /);
    expect(card).toHaveTextContent(
      "Carried over: Long run 12.0 mi from Fri Dec 18 to Mon Dec 21. See the adjustment log.",
    );
    expect(screen.queryByRole("dialog")).toBeNull();
    expect(
      screen.queryByRole("button", { name: "Carry a run over" }),
    ).toBeNull();
    expect(
      screen.getByText("Lost: Threshold run 6.0 mi on Tue Dec 15."),
    ).toBeVisible();
    expect(carry.mock.calls).toEqual([
      [7, "2026-12-18", 22],
      [7, "2026-12-18", 22],
    ]);
  });

  it("says why nothing can be carried, and shows a refused preview", async () => {
    const reason = "The days after this disruption have passed.";
    const client = (
      calls: Partial<DisruptionsClient>,
    ): { disruptions: DisruptionsClient } => ({
      // The disruption ended: its row in the history has the button.
      disruptions: disruptionsWith([{ ...LOST, state: "ended" }], calls),
    });
    const open = async (): Promise<HTMLElement> => {
      const history = await screen.findByRole("region", { name: "History" });
      fireEvent.click(
        await within(history).findByRole("button", {
          name: "Carry a run over",
        }),
      );
      return screen.getByRole("dialog");
    };
    renderAt(
      "/disruptions",
      client({ carryOptions: () => Promise.resolve({ runs: [], reason }) }),
    );
    let dialog = await open();
    expect(await within(dialog).findByText(reason)).toBeVisible();
    expect(
      within(dialog).getByRole("button", { name: "Carry over" }),
    ).toBeDisabled();
    cleanup();

    const refused = "A waiting proposal holds this run.";
    renderAt(
      "/disruptions",
      client({
        carryOptions: () => Promise.resolve(OPTIONS),
        previewCarry: () => Promise.reject(new DisruptionError(refused)),
      }),
    );
    dialog = await open();
    expect(await within(dialog).findByRole("alert")).toHaveTextContent(refused);
    expect(
      within(dialog).getByRole("button", { name: "Carry over" }),
    ).toBeDisabled();
  });
});

describe("Disruptions", () => {
  afterEach(() => {
    vi.useRealTimers();
  });

  // NOW is Sun Nov 29: travel starts in 15 days.
  const ACTIVE: Disruption = {
    ...TRAVEL,
    id: 5,
    startsOn: "2026-11-27",
    endsOn: "2026-12-01",
    mode: "off",
    reason: "Holiday",
    state: "current",
    skipped: 4,
  };
  const ENDED: Disruption = {
    ...TRAVEL,
    id: 3,
    startsOn: "2026-10-12",
    endsOn: "2026-10-14",
    reason: "Work trip",
    days: 3,
    state: "ended",
    shortened: 2,
    skipped: 1,
  };

  it("shows the active and the upcoming disruption, the timeline, the history and the limits", async () => {
    const mile = METERS_PER_MILE;
    const long = {
      on: "2026-12-18",
      runType: "long" as const,
      distanceM: 12 * mile,
      paceZone: "easy" as const,
      description: "",
      steps: [],
    };
    const threshold = {
      ...long,
      on: "2026-12-15",
      runType: "threshold" as const,
      distanceM: 6 * mile,
    };
    const waiting = {
      ...TRAVEL,
      lost: [threshold, long],
      shortened: 3,
      skipped: 2,
      proposal: { id: 31, status: "waiting" as const, kind: "major" as const },
    };
    const older = {
      ...ENDED,
      id: 2,
      startsOn: "2026-09-07",
      endsOn: "2026-09-08",
      lost: [{ ...long, on: "2026-09-08" }],
    };
    renderAt("/disruptions", {
      disruptions: disruptionsWith([older, ENDED, ACTIVE, waiting]),
    });

    const active = await screen.findByRole("region", {
      name: "Active disruption",
    });
    expect(active).toHaveTextContent("Active · Off");
    expect(active).toHaveTextContent("Day 3 of 5");
    expect(active).toHaveTextContent("Holiday · Fri Nov 27 to Tue Dec 1");
    expect(active).toHaveTextContent("5 days · 4 sessions skipped.");
    const upcoming = screen.getByRole("region", {
      name: "Upcoming disruption",
    });
    expect(upcoming).toHaveTextContent("Upcoming · Reduced");
    expect(upcoming).toHaveTextContent("Starts in 15 days");
    expect(upcoming).toHaveTextContent(
      "3 runs made short and easy, 2 sessions skipped.",
    );
    expect(upcoming).toHaveTextContent(
      "Lost: Threshold run 6.0 mi on Tue Dec 15, Long run 12.0 mi on Fri Dec 18.",
    );
    expect(active).not.toHaveTextContent("Lost");
    expect(
      within(upcoming).getByRole("link", { name: "waiting for your approval" }),
    ).toHaveAttribute("href", "/adjustments#waiting-31");
    expect(
      screen.getByRole("img", {
        name: /^Timeline of 12 weeks from Mon Nov 23\./,
      }),
    ).toHaveAccessibleName(
      "Timeline of 12 weeks from Mon Nov 23. Holiday, off, Fri Nov 27 to Tue Dec 1. Travel, reduced, Mon Dec 14 to Fri Dec 18.",
    );
    const history = screen.getByRole("region", { name: "History" });
    // Newest first.
    expect(
      within(history)
        .getAllByRole("listitem")
        .map((item) => item.textContent),
    ).toEqual([
      "Reduced Mon Oct 12 to Wed Oct 14 · Work trip · 2 runs made short and easy, 1 session skipped",
      "Reduced Mon Sep 7 to Tue Sep 8 · Work trip · 2 runs made short and easy, 1 session skippedLost: Long run 12.0 mi on Tue Sep 8",
    ]);
    expect(
      screen.getByText(/A disruption lasts 28 days at most. From 4 days on/),
    ).toBeVisible();
  });

  it("leaves out of the timeline a disruption that starts after its 12 weeks", async () => {
    const later = {
      ...TRAVEL,
      id: 8,
      startsOn: "2027-02-15",
      endsOn: "2027-02-16",
    };
    renderAt("/disruptions", { disruptions: disruptionsWith([TRAVEL, later]) });

    expect(
      await screen.findByRole("img", { name: /^Timeline of 12 weeks/ }),
    ).toHaveAccessibleName(
      "Timeline of 12 weeks from Mon Nov 23. Travel, reduced, Mon Dec 14 to Fri Dec 18.",
    );
  });

  it("adds a disruption with none yet, and not before the list loads", async () => {
    renderAt("/disruptions", { disruptions: disruptionsWith([]) });

    const add = screen.getByRole("button", { name: "Add disruption" });
    expect(add).toBeDisabled();
    expect(add).toHaveAccessibleDescription("Loading the disruptions.");
    expect(
      await screen.findByText("No disruption is active or upcoming."),
    ).toBeVisible();
    fireEvent.click(add);
    expect(
      screen.getByRole("dialog", { name: "Add a disruption" }),
    ).toBeVisible();
  });

  it("does not add a disruption when the list does not load", async () => {
    renderAt("/disruptions", {
      disruptions: disruptionsWith([], {
        list: () => Promise.reject(new DisruptionError("Database unavailable")),
      }),
    });

    expect(await screen.findByRole("alert")).toHaveTextContent(
      "Database unavailable",
    );
    const add = screen.getByRole("button", { name: "Add disruption" });
    expect(add).toBeDisabled();
    expect(add).toHaveAccessibleDescription(
      "The list did not load. Reload the page to add a disruption.",
    );
  });

  it("says 1 day for a disruption of one day", async () => {
    const today = {
      ...ACTIVE,
      startsOn: "2026-11-29",
      endsOn: "2026-11-29",
      days: 1,
    };
    renderAt("/disruptions", { disruptions: disruptionsWith([today]) });

    const active = await screen.findByRole("region", {
      name: "Active disruption",
    });
    expect(active).toHaveTextContent("1 day · 4 sessions skipped.");
  });

  it("keeps the cards and an open dialog when a poll fails, and polls on", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    const running = {
      ...TRAVEL,
      proposal: { id: 31, status: "running" as const, kind: null },
    };
    const waiting = {
      ...TRAVEL,
      proposal: { id: 31, status: "waiting" as const, kind: "major" as const },
    };
    const list = vi
      .fn<DisruptionsClient["list"]>()
      .mockResolvedValueOnce({
        disruptions: [running],
        limits: DISRUPTION_LIMITS,
      })
      .mockRejectedValueOnce(new DisruptionError("Database unavailable"))
      .mockResolvedValue({ disruptions: [waiting], limits: DISRUPTION_LIMITS });
    renderAt("/disruptions", { disruptions: disruptionsWith([], { list }) });
    await screen.findByRole("region", { name: "Upcoming disruption" });
    fireEvent.click(screen.getByRole("button", { name: "Add disruption" }));

    await act(() => vi.advanceTimersByTimeAsync(2000));
    expect(list).toHaveBeenCalledTimes(2);
    expect(
      screen.getByRole("dialog", { name: "Add a disruption" }),
    ).toBeVisible();
    expect(screen.queryByRole("alert")).toBeNull();
    await act(() => vi.advanceTimersByTimeAsync(2000));

    expect(
      await screen.findByRole("link", { name: "waiting for your approval" }),
    ).toBeVisible();
    expect(
      screen.getByRole("dialog", { name: "Add a disruption" }),
    ).toBeVisible();
  });

  it("adds a disruption from the `?add=1` link, and follows Claude's proposal until it waits", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    let listed: Disruption[] = [];
    const running = {
      ...TRAVEL,
      proposal: { id: 31, status: "running" as const, kind: null },
    };
    const list = vi.fn(() =>
      Promise.resolve({ disruptions: listed, limits: DISRUPTION_LIMITS }),
    );
    const add = vi.fn(() => {
      listed = [running];
      return Promise.resolve({
        id: 7,
        revision: 1,
        ruleRowId: 30,
        proposalId: 31,
      });
    });
    const waiting = waitingWith([]);
    const refresh = vi.spyOn(waiting, "list");
    renderAt("/disruptions?add=1", {
      disruptions: disruptionsWith([], { list, add }),
      waiting,
    });

    const dialog = await screen.findByRole("dialog", {
      name: "Add a disruption",
    });
    fireEvent.change(within(dialog).getByLabelText("From"), {
      target: { value: "2026-12-14" },
    });
    fireEvent.change(within(dialog).getByLabelText("To"), {
      target: { value: "2026-12-18" },
    });
    fireEvent.change(within(dialog).getByLabelText("Reason"), {
      target: { value: "Travel" },
    });
    const save = within(dialog).getByRole("button", { name: "Add disruption" });
    await waitFor(() => {
      expect(save).toBeEnabled();
    });
    fireEvent.click(save);

    expect(
      await screen.findByText(
        "Claude is drafting changes to the weeks near it.",
      ),
    ).toBeVisible();
    expect(screen.queryByRole("dialog")).toBeNull();
    const upcoming = screen.getByRole("region", {
      name: "Upcoming disruption",
    });
    const reads = refresh.mock.calls.length;
    listed = [
      {
        ...running,
        proposal: { ...running.proposal, status: "waiting", kind: "major" },
      },
    ];
    await act(() => vi.advanceTimersByTimeAsync(2000));

    expect(
      await within(upcoming).findByRole("link", {
        name: "waiting for your approval",
      }),
    ).toBeVisible();
    // The page reads the waiting proposals again, so Today and the badge show this one.
    await waitFor(() => {
      expect(refresh).toHaveBeenCalledTimes(reads + 1);
    });
    // Once nothing runs, the page reads neither list again.
    await act(() => vi.advanceTimersByTimeAsync(4000));
    expect(list).toHaveBeenCalledTimes(3);
    expect(refresh).toHaveBeenCalledTimes(reads + 1);
  });

  it("edits an active disruption but deletes only one that has not started, and shows the sick entry as its own card", async () => {
    let listed = [
      ACTIVE,
      TRAVEL,
      {
        ...TRAVEL,
        id: 9,
        mode: "sick" as const,
        reason: "",
        startsOn: "2026-11-27",
        endsOn: null,
        state: "current" as const,
      },
    ];
    const remove = vi.fn(() => {
      listed = [ACTIVE];
      return Promise.resolve({ restored: 3, kept: 1 });
    });
    const list = vi.fn(() =>
      Promise.resolve({ disruptions: listed, limits: DISRUPTION_LIMITS }),
    );
    renderAt("/disruptions", {
      disruptions: disruptionsWith([], { list, remove }),
      sick: sickWith(SICK),
    });

    const active = await screen.findByRole("region", {
      name: "Active disruption",
    });
    const upcoming = screen.getByRole("region", {
      name: "Upcoming disruption",
    });
    expect(
      within(active)
        .getAllByRole("button")
        .map((b) => b.textContent),
    ).toEqual(["Edit"]);
    expect(
      within(upcoming)
        .getAllByRole("button")
        .map((b) => b.textContent),
    ).toEqual(["Edit", "Delete"]);
    // The sick entry has no Edit or Delete: well again ends it.
    const sick = await screen.findByRole("region", { name: "Sick entry" });
    expect(sick).toHaveTextContent("Sick · Day 3Since Fri Nov 27");
    expect(
      within(sick)
        .getAllByRole("button")
        .map((b) => b.textContent),
    ).toEqual(["I'm well again"]);
    expect(screen.queryByRole("button", { name: "Log sick" })).toBeNull();

    fireEvent.click(within(active).getByRole("button", { name: "Edit" }));
    const edit = screen.getByRole("dialog", { name: "Edit the disruption" });
    expect(within(edit).getByLabelText("From")).toBeDisabled();
    expect(within(edit).getByRole("radio", { name: /Off/ })).toBeChecked();
    fireEvent.click(within(edit).getByRole("button", { name: "Cancel" }));

    fireEvent.click(within(upcoming).getByRole("button", { name: "Delete" }));
    const dialog = screen.getByRole("dialog", {
      name: "Delete this disruption?",
    });
    fireEvent.click(within(dialog).getByRole("button", { name: "Delete" }));

    expect(
      await screen.findByText(
        "Deleted: 3 sessions came back as they were, 1 changed since stays as before.",
      ),
    ).toBeVisible();
    expect(remove).toHaveBeenCalledWith(7);
    expect(screen.queryByRole("dialog")).toBeNull();
    await waitFor(() => {
      expect(screen.queryByText(/Travel/)).toBeNull();
    });
  });

  it("opens the dialog from the phone menu", async () => {
    renderAt("/");

    fireEvent.click(screen.getByRole("button", { name: "Open menu" }));
    fireEvent.click(screen.getByRole("button", { name: "Add a disruption" }));

    expect(
      await screen.findByRole("dialog", { name: "Add a disruption" }),
    ).toBeVisible();
    expect(
      screen.getByRole("heading", { level: 1, name: "Disruptions" }),
    ).toBeVisible();
  });

  it("titles the waiting proposal near a disruption by it, and says on reject that the rule changes stay", async () => {
    const near: Adjustment = {
      ...WAITING,
      trigger: "disruption",
      triggerOn: "2026-12-14",
      triggerRunType: null,
      facts: null,
      disruption: {
        startsOn: "2026-12-14",
        endsOn: "2026-12-18",
        mode: "reduced",
        reason: "Travel",
      },
    };
    renderAt("/adjustments", { waiting: waitingWith([near]) });

    const card = await screen.findByRole("region", {
      name: "Adjustment waiting for approval",
    });
    expect(
      within(card).getByRole("heading", {
        name: "Disruption added: Mon Dec 14 to Fri Dec 18, Travel (reduced)",
      }),
    ).toBeVisible();
    fireEvent.click(within(card).getByRole("button", { name: "Reject" }));

    expect(
      screen.getByRole("dialog", { name: "Reject this change?" }),
    ).toHaveTextContent(
      "The rule changes in the range stay. Only Claude's changes to the weeks near it go.",
    );
  });
});

const HEALTH_TODAY = "2026-11-29";

/** The value of each signal on every day, in SI units: sleep 7:12, weight 172.4 lb. */
const HEALTH_VALUES: Record<HealthSignal, number | null> = {
  sleep: 25920,
  hrv: 51,
  resting_hr: 48,
  body_battery: 74,
  stress: 28,
  steps: 6210,
  vo2_max: 52,
  weight: 78.2,
  bmi: 24.1,
};

const NO_HEALTH_VALUES: Partial<Record<HealthSignal, null>> =
  Object.fromEntries(HEALTH_SIGNALS.map((signal) => [signal, null]));

const HEALTH_SYNCED: HealthSyncStatus = {
  state: "ok",
  lastSyncedAt: "2026-11-29T12:00:00Z",
  error: null,
};

interface HealthFixture {
  values?: Partial<Record<HealthSignal, number | null>>;
  /** The days with no value of a signal, in days before today. */
  gaps?: Partial<Record<HealthSignal, number[]>>;
  sync?: HealthSyncStatus;
}

/** `days` days of health signals that end on HEALTH_TODAY, as the server sends them. */
function healthOf(
  days: number,
  { values = {}, gaps = {}, sync = HEALTH_SYNCED }: HealthFixture = {},
): HealthSignals {
  const today = Date.parse(`${HEALTH_TODAY}T00:00:00Z`);
  const signals = HEALTH_SIGNALS.map((signal) => {
    const value =
      values[signal] === undefined ? HEALTH_VALUES[signal] : values[signal];
    const points = Array.from({ length: days }, (_, index) => {
      const ago = days - 1 - index;
      const day = new Date(today - ago * 86_400_000).toISOString().slice(0, 10);
      const shown = gaps[signal]?.includes(ago) ? null : value;
      return { day, value: shown, average: shown };
    });
    const found = points.slice(-7).findLast((point) => point.value !== null);
    return {
      signal,
      latest:
        found?.value === undefined || found.value === null
          ? null
          : { day: found.day, value: found.value },
      normalRange: value === null ? null : { low: value - 1, high: value + 1 },
      points,
    };
  });
  return { today: HEALTH_TODAY, days, sync, signals };
}

/** A health signals client that records the range of each request. */
function healthSignalsWith(
  fixture: HealthFixture = {},
  calls: number[] = [],
): HealthSignalsClient {
  return (days) => {
    calls.push(days);
    return Promise.resolve(healthOf(days, fixture));
  };
}

function region(name: string): HTMLElement {
  return screen.getByRole("region", { name });
}

/** The tile of a signal in a region. */
function tile(container: HTMLElement, label: string): HTMLElement {
  const item = within(container).getByText(label).closest("li");
  if (item === null) throw new Error(`No tile for ${label}`);
  return item;
}

describe("Health page", () => {
  it("shows today's value and the chart of each signal over 90 days", async () => {
    const calls: number[] = [];
    renderAt("/health", { healthSignals: healthSignalsWith({}, calls) });

    expect(
      await screen.findAllByRole("img", { name: /over 90 days$/ }),
    ).toHaveLength(8);
    expect(within(region("Today")).getAllByRole("listitem")).toHaveLength(8);
    expect(tile(region("Today"), "HRV")).toHaveTextContent(
      "HRV51 ms7-day avg 51",
    );
    expect(tile(region("Today"), "Sleep")).toHaveTextContent("7:12 h");
    expect(tile(region("Today"), "Steps")).toHaveTextContent("6,210");
    expect(calls).toEqual([90]);
    expect(screen.getByRole("button", { name: "90 d" })).toHaveAttribute(
      "aria-pressed",
      "true",
    );
    expect(region("HRV · ms")).toHaveTextContent("Avg 51");
    expect(region("Sleep · hours")).toHaveTextContent("Avg 7:12");
    expect(region("Steps")).toHaveTextContent("Avg 6,210");
    expect(
      screen.getByText("Garmin health signals · soft inputs"),
    ).toBeInTheDocument();
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
  });

  it("shows weight in the runner's unit to one decimal, and BMI only when Garmin returns it", async () => {
    renderAt("/health", { healthSignals: healthSignalsWith() });

    expect(
      await screen.findByRole("region", { name: "Weight · lb" }),
    ).toHaveTextContent("Avg 172.4 · BMI 24.1");
    const weight = tile(region("Today"), "Weight");
    expect(within(weight).getByText("172.4")).toBeInTheDocument();
    expect(within(weight).getByText("lb")).toBeInTheDocument();
    expect(weight).toHaveTextContent("7-day avg 172.4 · BMI 24.1");
    cleanup();

    renderAt("/health", {
      healthSignals: healthSignalsWith({ values: { bmi: null } }),
      settings: settingsWith({ distance: "km", weight: "kg" }),
    });

    const chart = await screen.findByRole("region", { name: "Weight · kg" });
    expect(chart).toHaveTextContent("Avg 78.2");
    expect(chart).not.toHaveTextContent("BMI");
    const kg = tile(region("Today"), "Weight");
    expect(within(kg).getByText("78.2")).toBeInTheDocument();
    expect(within(kg).getByText("kg")).toBeInTheDocument();
    expect(kg).not.toHaveTextContent("BMI");
  });

  it("shows a day with no value as a gap, and a signal with no value in 7 days as —", async () => {
    renderAt("/health", {
      healthSignals: healthSignalsWith({
        values: { vo2_max: null },
        gaps: { hrv: [0] },
      }),
    });

    expect(
      await screen.findByRole("img", {
        name: "HRV · ms over 90 days, 1 day with no value",
      }),
    ).toBeInTheDocument();
    expect(region("HRV · ms")).toHaveTextContent("Avg 51");
    // Today has no HRV, so the tile shows yesterday's, a Saturday.
    expect(tile(region("Today"), "HRV")).toHaveTextContent(
      "51 ms7-day avg 51 · Sat",
    );
    expect(tile(region("Today"), "VO2 max")).toHaveTextContent(
      "VO2 max—No value in 7 days",
    );
    expect(
      screen.getByRole("img", {
        name: "VO2 max over 90 days, 90 days with no value",
      }),
    ).toBeInTheDocument();
    expect(region("VO2 max")).toHaveTextContent("No values");
  });

  it("changes every chart to the range that the runner picks", async () => {
    const calls: number[] = [];
    renderAt("/health", { healthSignals: healthSignalsWith({}, calls) });
    await screen.findAllByRole("img", { name: /over 90 days$/ });

    fireEvent.click(screen.getByRole("button", { name: "14 d" }));

    await waitFor(() => {
      expect(
        screen.getAllByRole("img", { name: /over 14 days$/ }),
      ).toHaveLength(8);
    });
    expect(calls).toEqual([90, 14]);
    expect(screen.getByRole("button", { name: "14 d" })).toHaveAttribute(
      "aria-pressed",
      "true",
    );
    expect(screen.getByRole("button", { name: "90 d" })).toHaveAttribute(
      "aria-pressed",
      "false",
    );
  });

  it("shows the range that the runner picked last, whatever answers last", async () => {
    let answer14: (signals: HealthSignals) => void = () => undefined;
    renderAt("/health", {
      healthSignals: (days) =>
        days === 14
          ? new Promise((resolve) => (answer14 = resolve))
          : Promise.resolve(healthOf(days, {})),
    });
    await screen.findAllByRole("img", { name: /over 90 days$/ });

    fireEvent.click(screen.getByRole("button", { name: "14 d" }));
    fireEvent.click(screen.getByRole("button", { name: "1 y" }));
    await screen.findAllByRole("img", { name: /over 365 days$/ });
    await act(async () => {
      answer14(healthOf(14, {}));
      await Promise.resolve();
    });

    expect(screen.getAllByRole("img", { name: /over 365 days$/ })).toHaveLength(
      8,
    );
  });

  it("says when no health signals have synced yet", async () => {
    renderAt("/health", {
      healthSignals: healthSignalsWith({
        values: NO_HEALTH_VALUES,
        sync: { state: "never", lastSyncedAt: null, error: null },
      }),
    });

    expect(
      await screen.findByText(
        "No health signals yet. They appear after the next Garmin sync.",
      ),
    ).toBeInTheDocument();
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
  });

  it("shows a failed read with its error and the last good read, never as no data", async () => {
    const error = "Garmin rejected the key (401).";
    renderAt("/health", {
      healthSignals: healthSignalsWith({
        sync: { state: "failed", lastSyncedAt: "2026-11-23T12:00:00Z", error },
      }),
    });

    expect(await screen.findByRole("alert")).toHaveTextContent(
      `Health signals could not sync: ${error} Last synced Mon, Nov 23.`,
    );
    expect(screen.getAllByRole("img", { name: /over 90 days$/ })).toHaveLength(
      8,
    );
    expect(within(region("Today")).getAllByRole("listitem")).toHaveLength(8);
    cleanup();

    renderAt("/health", {
      healthSignals: healthSignalsWith({
        values: NO_HEALTH_VALUES,
        sync: { state: "failed", lastSyncedAt: null, error },
      }),
    });

    expect(await screen.findByRole("alert")).toHaveTextContent(
      `Health signals could not sync: ${error}`,
    );
    expect(screen.queryByText(/Last synced/)).not.toBeInTheDocument();
    expect(screen.queryByText(/No health signals yet/)).not.toBeInTheDocument();
  });

  it("shows Loading…, and an error keeps the header and the range", async () => {
    renderAt("/health");

    expect(screen.getByText("Loading…")).toBeInTheDocument();
    cleanup();

    renderAt("/health", {
      healthSignals: () =>
        Promise.reject(new HealthSignalsError("The server is not reachable.")),
    });

    expect(await screen.findByRole("alert")).toHaveTextContent(
      "The server is not reachable.",
    );
    expect(
      screen.getByRole("heading", { level: 1, name: "Health" }),
    ).toBeInTheDocument();
    expect(screen.getByRole("group", { name: "Range" })).toBeInTheDocument();
    expect(screen.queryAllByRole("img")).toHaveLength(0);
  });
});

describe("Health page suggestions", () => {
  it("shows a suggestion with its values and change, and Accept approves it", async () => {
    // The list still holds the suggestion after the accept, as while it loads again.
    const waiting = waitingWith([SUGGESTION]);
    renderAt("/health", { healthSignals: healthSignalsWith(), waiting });

    const card = await screen.findByRole("region", { name: "Suggestion" });
    expect(card).toHaveTextContent("Suggestion · from your health signals");
    expect(
      within(card).getByRole("heading", {
        name: "Health signals · Thu Dec 10",
      }),
    ).toBeInTheDocument();
    expect(card).toHaveTextContent(SUGGESTION.reason);
    expect(
      within(card).getByRole("list", { name: "Changed sessions" }),
    ).toHaveTextContent(/^Thu Dec 10 .+ → Easy run 5\.0 mi$/);
    expect(card).toHaveTextContent(
      "Decide before Thu Dec 10: on that day the suggestion expires and nothing changes.",
    );
    fireEvent.click(within(card).getByRole("button", { name: "Accept" }));

    expect(await screen.findByRole("status")).toHaveTextContent(
      "Accepted: the session is easier.",
    );
    expect(waiting.approved).toEqual([21]);
    expect(screen.queryByRole("region", { name: "Suggestion" })).toBeNull();
  });

  it("dismisses a suggestion with no note, and it does not come back", async () => {
    const waiting = waitingWith([SUGGESTION], []);
    renderAt("/health", { healthSignals: healthSignalsWith(), waiting });

    const card = await screen.findByRole("region", { name: "Suggestion" });
    expect(screen.queryByRole("textbox")).toBeNull();
    fireEvent.click(within(card).getByRole("button", { name: "Dismiss" }));

    expect(await screen.findByRole("status")).toHaveTextContent(
      "Dismissed: the plan stays as it was.",
    );
    expect(waiting.rejected).toEqual([[21, null]]);
    expect(screen.queryByRole("region", { name: "Suggestion" })).toBeNull();
  });

  it("shows the backend's sentence when it refuses, and no card with no suggestion", async () => {
    const sentence =
      "The suggestion was not accepted before its day. Nothing changed.";
    const waiting = {
      ...waitingWith([SUGGESTION]),
      approve: () => Promise.reject(new DecisionError(sentence)),
    };
    renderAt("/health", { healthSignals: healthSignalsWith(), waiting });

    fireEvent.click(
      within(
        await screen.findByRole("region", { name: "Suggestion" }),
      ).getByRole("button", { name: "Accept" }),
    );

    expect(await screen.findByRole("alert")).toHaveTextContent(sentence);
    cleanup();
    // A waiting proposal is no suggestion: once it shows in the badge, no card shows.
    renderAt("/health", {
      healthSignals: healthSignalsWith(),
      waiting: waitingWith([WAITING]),
    });
    expect(
      await within(nav("Main")).findByRole("link", {
        name: "Adjustments, 1 waiting for approval",
      }),
    ).toBeInTheDocument();
    expect(screen.queryByRole("region", { name: "Suggestion" })).toBeNull();
  });
});

describe("Health strip", () => {
  it.each([
    ["no plan", NO_PLANS, "Today"],
    ["an active plan", PLAN_PLANS, "Spring Half"],
  ])(
    "shows the latest health signals on Today with %s",
    async (_, plans, title) => {
      const calls: number[] = [];
      renderAt("/", {
        plans: plansWith(plans),
        healthSignals: healthSignalsWith({}, calls),
      });

      const strip = await screen.findByRole("region", {
        name: "Health signals",
      });
      expect(
        await screen.findByRole("heading", { level: 1, name: title }),
      ).toBeInTheDocument();
      expect(strip).toHaveTextContent("Health signals · last 14 days");
      expect(within(strip).getAllByRole("listitem")).toHaveLength(6);
      expect(tile(strip, "Weight")).toHaveTextContent(
        "Weight172.4 lb7-day avg 172.4 · BMI 24.1",
      );
      expect(calls).toEqual([14]);

      fireEvent.click(
        within(strip).getByRole("link", { name: "All health signals" }),
      );
      expect(
        await screen.findByRole("heading", { level: 1, name: "Health" }),
      ).toBeInTheDocument();
    },
  );

  it("shows weight in kilograms when the runner set them", async () => {
    renderAt("/", {
      healthSignals: healthSignalsWith(),
      settings: settingsWith({ distance: "km", weight: "kg" }),
    });

    const strip = await screen.findByRole("region", { name: "Health signals" });
    await waitFor(() => {
      expect(within(tile(strip, "Weight")).getByText("kg")).toBeInTheDocument();
    });
    expect(within(tile(strip, "Weight")).getByText("78.2")).toBeInTheDocument();
  });

  it("breaks a line at a day with no value, and shows — with no value in 7 days", async () => {
    renderAt("/", {
      healthSignals: healthSignalsWith({
        values: { hrv: null },
        gaps: { resting_hr: [5], weight: [1, 3, 5, 7, 9, 11, 13] },
      }),
    });

    const strip = await screen.findByRole("region", { name: "Health signals" });
    expect(tile(strip, "HRV")).toHaveTextContent("HRV—No value in 7 days");
    const line = tile(strip, "Resting HR").querySelector("path");
    expect(line?.getAttribute("d")?.match(/M/g)).toHaveLength(2);
    // A weight every other day has no line, so each value is a dot.
    const [, dots] = tile(strip, "Weight").querySelectorAll("path");
    expect(dots?.getAttribute("d")?.match(/M/g)).toHaveLength(7);
  });

  it("says when no health signals have synced yet, and when a read failed, with no alert", async () => {
    renderAt("/", {
      healthSignals: healthSignalsWith({
        values: NO_HEALTH_VALUES,
        sync: { state: "never", lastSyncedAt: null, error: null },
      }),
    });

    const strip = await screen.findByRole("region", { name: "Health signals" });
    expect(strip).toHaveTextContent(
      "No health signals yet. They appear after the next Garmin sync.",
    );
    expect(within(strip).queryAllByRole("listitem")).toHaveLength(0);
    cleanup();

    renderAt("/", {
      healthSignals: healthSignalsWith({
        sync: {
          state: "failed",
          lastSyncedAt: "2026-11-23T12:00:00Z",
          error: "Garmin rejected the key (401).",
        },
      }),
    });

    const failed = await screen.findByRole("region", {
      name: "Health signals",
    });
    expect(failed).toHaveTextContent(
      "Health signals could not sync: Garmin rejected the key (401). Last synced Mon, Nov 23.",
    );
    expect(within(failed).getAllByRole("listitem")).toHaveLength(6);
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
  });

  it("leaves the rest of Today as it is while loading and when the request fails", async () => {
    renderAt("/");

    expect(
      await screen.findByRole("region", { name: "No active plan" }),
    ).toBeInTheDocument();
    expect(
      screen.queryByRole("region", { name: "Health signals" }),
    ).not.toBeInTheDocument();
    cleanup();

    let failed = false;
    renderAt("/", {
      healthSignals: () => {
        failed = true;
        return Promise.reject(new HealthSignalsError("Not reachable."));
      },
    });

    expect(
      await screen.findByRole("region", { name: "No active plan" }),
    ).toBeInTheDocument();
    expect(failed).toBe(true);
    expect(
      screen.queryByRole("region", { name: "Health signals" }),
    ).not.toBeInTheDocument();
    expect(screen.queryByText("Not reachable.")).not.toBeInTheDocument();
  });
});

describe("Sick entry dialog", () => {
  const easy: ActivitySession = {
    id: 3,
    on: "2026-11-29",
    kind: "run",
    runType: "easy",
    description: "",
    distanceM: 5 * METERS_PER_MILE,
    state: "planned",
    manualLink: false,
  };

  function renderEntry(
    view: "sick" | "well",
    client: SickClient,
  ): { onClose: () => void; onSaved: () => void } {
    const onClose = vi.fn();
    const onSaved = vi.fn();
    render(
      <SettingsProvider client={settingsWith()}>
        <SyncProvider client={syncWith(NEVER_SYNCED)} clock={() => NOW}>
          <EntryDialog
            view={view}
            client={client}
            limits={SICK_LIMITS}
            onClose={onClose}
            onSaved={onSaved}
          />
        </SyncProvider>
      </SettingsProvider>,
    );
    return { onClose, onSaved };
  }

  it("shows what logging sick skips, checks the start date, and saves it", async () => {
    const previews: string[] = [];
    const sick = sickWith(null, {
      preview: (startsOn) => {
        previews.push(startsOn);
        return Promise.resolve([
          { before: easy, after: { ...easy, state: "skipped" } },
        ]);
      },
    });
    const { onSaved } = renderEntry("sick", sick);

    const dialog = screen.getByRole("dialog", { name: "I'm sick" });
    const since = within(dialog).getByLabelText("Sick since");
    expect(since).toHaveValue("2026-11-29");
    expect(since).toHaveAttribute("min", "2026-11-22");
    expect(
      await within(dialog).findByRole("list", { name: "Session changes" }),
    ).toHaveTextContent("Sun Nov 29 Easy run → Skipped");
    expect(dialog).toHaveTextContent(
      "Today's sessions are skipped now, and each later day's when it comes. Later sessions stay planned.",
    );
    const save = within(dialog).getByRole("button", { name: "Save" });
    fireEvent.change(since, { target: { value: "2026-11-20" } });
    expect(within(dialog).getByRole("alert")).toHaveTextContent(
      "Pick a start date in the last 7 days.",
    );
    expect(save).toBeDisabled();
    fireEvent.change(since, { target: { value: "2026-11-30" } });
    expect(within(dialog).getByRole("alert")).toHaveTextContent(
      "Pick a start date up to today.",
    );
    fireEvent.change(since, { target: { value: "2026-11-27" } });
    await waitFor(() => {
      expect(save).toBeEnabled();
    });
    fireEvent.click(save);

    await waitFor(() => {
      expect(onSaved).toHaveBeenCalledTimes(1);
    });
    expect(previews).toEqual(["2026-11-29", "2026-11-27"]);
    expect(sick.entry.open?.startsOn).toBe("2026-11-27");
  });

  it("shows the backend's refusal to log sick, and stays open while it saves", async () => {
    const sentence = "You are sick since Nov 27. Mark well again first.";
    let refuse: (error: Error) => void = () => undefined;
    let [reads, arrive] = [0, (): void => undefined];
    const { onClose, onSaved } = renderEntry(
      "sick",
      sickWith(null, {
        preview: () =>
          new Promise((resolve) => {
            reads += 1;
            arrive = () => {
              resolve([]);
            };
          }),
        start: () =>
          new Promise((_, reject) => {
            refuse = reject;
          }),
      }),
    );
    const save = screen.getByRole("button", { name: "Save" });
    arrive();
    await waitFor(() => {
      expect(save).toBeEnabled();
    });

    fireEvent.click(save);
    fireEvent.keyDown(document, { key: "Escape" });
    expect(onClose).not.toHaveBeenCalled();
    refuse(new SickError(sentence));

    expect(await screen.findByRole("alert")).toHaveTextContent(sentence);
    expect(onSaved).not.toHaveBeenCalled();
    // The preview reads again, in an effect after the alert shows: Save waits for it, and the
    // alert stays.
    await waitFor(() => {
      expect(reads).toBe(2);
    });
    expect(save).toBeDisabled();
    arrive();
    await waitFor(() => {
      expect(save).toBeEnabled();
    });
    expect(screen.getByRole("alert")).toHaveTextContent(sentence);
    fireEvent.keyDown(document, { key: "Escape" });
    expect(onClose).toHaveBeenCalledTimes(1);
  });

  it("shows the ramp before well again, and keeps a refusal in the dialog", async () => {
    const sentence =
      "The ramp would break hard days in week 2. Nothing changed.";
    let answer: () => Promise<WellAgain> = () =>
      Promise.reject(new SickError(sentence));
    const threshold = {
      ...easy,
      on: "2026-12-01",
      runType: "threshold" as const,
    };
    let [reads, arrive] = [0, (): void => undefined];
    const { onSaved } = renderEntry(
      "well",
      sickWith(SICK, {
        ramp: () =>
          new Promise((resolve) => {
            reads += 1;
            arrive = () => {
              resolve({
                levelM: 24 * METERS_PER_MILE,
                rampM: 16.5 * METERS_PER_MILE,
                refused: null,
                changes: [
                  {
                    before: threshold,
                    after: {
                      ...threshold,
                      runType: "easy",
                      distanceM: 3.5 * METERS_PER_MILE,
                    },
                  },
                ],
              });
            };
          }),
        well: () => answer(),
      }),
    );

    arrive();
    const dialog = screen.getByRole("dialog", { name: "I'm well again" });
    expect(
      await within(dialog).findByRole("list", { name: "Session changes" }),
    ).toHaveTextContent("Tue Dec 1 Threshold run 5.0 mi → Easy run 3.5 mi");
    expect(dialog).toHaveTextContent(
      "16.5 mi in the next 7 days, against 24.0 mi the week before.",
    );
    const save = within(dialog).getByRole("button", { name: "Save" });
    fireEvent.click(save);
    expect(await within(dialog).findByRole("alert")).toHaveTextContent(
      sentence,
    );
    expect(onSaved).not.toHaveBeenCalled();
    // The ramp reads again: Save waits for it, and the alert stays.
    expect([reads, save.hasAttribute("disabled")]).toEqual([2, true]);
    arrive();
    await waitFor(() => {
      expect(save).toBeEnabled();
    });
    expect(within(dialog).getByRole("alert")).toHaveTextContent(sentence);

    answer = () =>
      Promise.resolve({
        sick: { ...SICK, endsOn: "2026-11-29" },
        changed: 1,
        refused: null,
      });
    fireEvent.click(within(dialog).getByRole("button", { name: "Save" }));
    await waitFor(() => {
      expect(onSaved).toHaveBeenCalledTimes(1);
    });
  });

  it.each([
    null,
    "The ramp would break session length, so well again eases no run.",
  ])(
    "says why no run eases (refused: %s), and Cancel closes the dialog",
    async (refused) => {
      const { onClose } = renderEntry(
        "well",
        sickWith(SICK, {
          ramp: () =>
            Promise.resolve({ levelM: 0, rampM: 0, changes: [], refused }),
        }),
      );

      const dialog = screen.getByRole("dialog", { name: "I'm well again" });
      const none = "No run to ease in the next 7 days.";
      expect(await within(dialog).findByText(refused ?? none)).toBeVisible();
      // A refused ramp promises no easy run.
      expect(dialog.textContent.includes(none)).toBe(refused === null);
      expect(dialog.textContent.includes("easy run")).toBe(refused === null);
      fireEvent.click(screen.getByRole("button", { name: "Cancel" }));
      expect(onClose).toHaveBeenCalledTimes(1);
    },
  );
});

describe("Sick pages", () => {
  /** Wed Dec 2 of week 1 of PLAN. */
  const WEDNESDAY = new Date("2026-12-02T16:00:00Z");

  it("logs sick from Today, and Today, the log and the badge read again", async () => {
    const waiting = waitingWith([]);
    const badge = vi.spyOn(waiting, "list");
    const get = vi.fn(() => Promise.resolve(PLAN_PLANS));
    renderAt("/", {
      plans: plansWith(PLAN_PLANS, { get }),
      waiting,
      now: WEDNESDAY,
    });

    fireEvent.click(await screen.findByRole("button", { name: "Log sick" }));
    const dialog = screen.getByRole("dialog", { name: "I'm sick" });
    const save = within(dialog).getByRole("button", { name: "Save" });
    await waitFor(() => {
      expect(save).toBeEnabled();
    });
    const [gets, reads] = [get.mock.calls.length, badge.mock.calls.length];
    fireEvent.click(save);

    const card = await screen.findByRole("region", { name: "Sick entry" });
    expect(card).toHaveTextContent("Sick · Day 1Since Wed Dec 2");
    expect(card).toHaveTextContent("All sessions stopped");
    expect(screen.queryByRole("button", { name: "Log sick" })).toBeNull();
    await waitFor(() => {
      expect(get.mock.calls.length).toBeGreaterThan(gets);
    });
    expect(badge.mock.calls.length).toBeGreaterThan(reads);
  });

  it("shows the banner on the Plan page, and reads the plan again after well again", async () => {
    const get = vi.fn(() => Promise.resolve(PLAN_PLANS));
    renderAt("/plan", {
      plans: plansWith(PLAN_PLANS, { get }),
      sick: sickWith(SICK),
      now: WEDNESDAY,
    });

    const banner = await screen.findByRole("region", { name: "Sick entry" });
    expect(banner).toHaveTextContent("Sick · Day 6Since Fri Nov 27");
    fireEvent.click(
      within(banner).getByRole("button", { name: "I'm well again" }),
    );
    const dialog = screen.getByRole("dialog", { name: "I'm well again" });
    await within(dialog).findByText("No run to ease in the next 7 days.");
    const gets = get.mock.calls.length;
    fireEvent.click(within(dialog).getByRole("button", { name: "Save" }));

    await waitFor(() => {
      expect(screen.queryByRole("region", { name: "Sick entry" })).toBeNull();
    });
    expect(get.mock.calls.length).toBeGreaterThan(gets);
  });

  it("marks the sessions that sick days skipped, and the runs of the ramp while it lasts", async () => {
    const plans = changeRuns(PLAN_PLANS, {
      "2026-12-01": { state: "skipped" },
      "2026-12-02": { id: 21 },
      "2026-12-05": { id: 22 },
    });
    // Sick Monday and Tuesday, well again Tuesday: the ramp runs to Tue Dec 8. It eased
    // Wednesday's run only: Saturday's long run, which it left as it was, is no ramp run.
    const last = {
      ...SICK,
      startsOn: "2026-11-30",
      endsOn: "2026-12-01",
      eased: [21],
    };
    renderAt("/plan", {
      plans: plansWith(plans),
      sick: {
        ...sickWith(),
        current: () =>
          Promise.resolve({ open: null, last, limits: SICK_LIMITS }),
      },
      now: WEDNESDAY,
    });

    const week1 = await screen.findByRole("region", { name: "Week 1" });
    await waitFor(() => {
      expect(within(week1).getAllByText("Ramp")).toHaveLength(1);
    });
    expect(
      within(week1).getByText("Sick", { selector: ".chip" }),
    ).toBeVisible();
    expect(within(week1).queryByText("Skipped")).toBeNull();
    const week2 = screen.getByRole("region", { name: "Week 2" });
    expect(within(week2).queryByText("Ramp")).toBeNull();
  });

  it("marks only the run that the ramp eased in Today's week strip", async () => {
    const plans = changeRuns(PLAN_PLANS, {
      "2026-12-02": { id: 21 },
      "2026-12-05": { id: 22 },
    });
    const last = {
      ...SICK,
      startsOn: "2026-11-30",
      endsOn: "2026-12-01",
      eased: [21],
    };
    renderAt("/", {
      plans: plansWith(plans),
      sick: {
        ...sickWith(),
        current: () =>
          Promise.resolve({ open: null, last, limits: SICK_LIMITS }),
      },
      now: WEDNESDAY,
    });

    const strip = await screen.findByRole("region", { name: "This week" });
    await waitFor(() => {
      expect(within(strip).getAllByText("Ramp")).toHaveLength(1);
    });
  });

  it("logs sick from the Disruptions page, and the list reads again", async () => {
    const list = vi.fn(() =>
      Promise.resolve({ disruptions: [], limits: DISRUPTION_LIMITS }),
    );
    renderAt("/disruptions", {
      disruptions: disruptionsWith([], { list }),
      now: WEDNESDAY,
    });

    fireEvent.click(await screen.findByRole("button", { name: "Log sick" }));
    const dialog = screen.getByRole("dialog", { name: "I'm sick" });
    const save = within(dialog).getByRole("button", { name: "Save" });
    await waitFor(() => {
      expect(save).toBeEnabled();
    });
    const lists = list.mock.calls.length;
    fireEvent.click(save);

    const card = await screen.findByRole("region", { name: "Sick entry" });
    expect(card).toHaveTextContent("Sick · Day 1");
    expect(screen.queryByRole("button", { name: "Log sick" })).toBeNull();
    await waitFor(() => {
      expect(list.mock.calls.length).toBeGreaterThan(lists);
    });
  });

  it("logs sick from the phone menu, and names a sick row in the log", async () => {
    renderAt("/", { now: WEDNESDAY });

    fireEvent.click(screen.getByRole("button", { name: "Open menu" }));
    const menu = screen.getByRole("navigation", { name: "Menu" });
    fireEvent.click(
      await within(menu.parentElement ?? menu).findByRole("button", {
        name: "Log sick",
      }),
    );

    expect(
      await screen.findByRole("dialog", { name: "I'm sick" }),
    ).toBeVisible();
    expect(screen.queryByRole("navigation", { name: "Menu" })).toBeNull();
    cleanup();

    const skips: Adjustment = {
      ...WAITING,
      id: 41,
      status: "applied",
      trigger: "disruption",
      triggerOn: "2026-11-27",
      disruption: {
        startsOn: "2026-11-27",
        endsOn: null,
        mode: "sick",
        reason: "",
      },
    };
    renderAt("/adjustments", { adjustments: logWith(skips) });
    const log = screen.getByRole("region", { name: "Adjustment log" });
    expect(await within(log).findByText("Sick · Fri Nov 27")).toBeVisible();
  });
});

describe("Niggle entry", () => {
  const easy: ActivitySession = {
    id: 3,
    on: "2026-12-09",
    kind: "run",
    runType: "easy",
    description: "Easy with 6 strides",
    distanceM: 8047,
    state: "planned",
    manualLink: false,
  };
  const flat = { ...easy, description: "Flat and even, for the niggle" };
  const LEFT_ACHILLES: Niggle = {
    id: 4,
    name: "Left Achilles",
    bodyPart: "achilles",
    side: "left",
    severity: 3,
    startsOn: "2026-11-25",
    resolvedOn: null,
    days: 3,
    limits: ["No hills and no strides"],
  };

  function renderNiggle(
    view: NiggleView,
    client: NigglesClient,
  ): { onClose: () => void; onSaved: () => void } {
    const onClose = vi.fn();
    const onSaved = vi.fn();
    render(
      <SettingsProvider client={settingsWith()}>
        <SyncProvider client={syncWith(NEVER_SYNCED)} clock={() => NOW}>
          <NiggleDialog
            view={view}
            client={client}
            onClose={onClose}
            onSaved={onSaved}
          />
        </SyncProvider>
      </SettingsProvider>,
    );
    return { onClose, onSaved };
  }

  const linesOf = (draft: NiggleDraft): string[] =>
    draft.severity >= 6
      ? [
          "No hills and no strides",
          "No hard session",
          "Each run at most 45 min",
        ]
      : ["No hills and no strides", "Long run at most 75 min"];

  it("shows the limits and each change before Save, and the limits follow the severity", async () => {
    const drafts: NiggleDraft[] = [];
    const add = vi.fn((draft: NiggleDraft) => {
      drafts.push(draft);
      return Promise.resolve({ niggle: LEFT_ACHILLES, ruleRowId: 7 });
    });
    const { onSaved } = renderNiggle(
      { niggle: null },
      nigglesWith([], {
        preview: (draft) =>
          Promise.resolve({
            limits: linesOf(draft),
            changes: [{ before: easy, after: flat }],
            kept: [],
            empty: false,
          }),
        add,
      }),
    );
    const save = screen.getByRole("button", { name: "Save" });
    expect(save).toBeDisabled();

    const limits = await screen.findByRole("list", { name: "Limits" });
    expect(limits).toHaveTextContent("Long run at most 75 min");
    expect(
      screen.getByRole("list", { name: "Session changes" }),
    ).toHaveTextContent(
      "Wed Dec 9 Easy with 6 strides 5.0 mi → Flat and even, for the niggle 5.0 mi",
    );
    const severity = screen.getByLabelText("Severity: 3 of 10");
    fireEvent.change(severity, { target: { value: "5" } });
    fireEvent.change(screen.getByLabelText("Severity: 5 of 10"), {
      target: { value: "6" },
    });
    await waitFor(() => {
      expect(screen.getByRole("list", { name: "Limits" })).toHaveTextContent(
        "No hard session",
      );
    });
    fireEvent.change(screen.getByLabelText("Body part"), {
      target: { value: "knee" },
    });
    fireEvent.click(screen.getByLabelText("Right"));
    await waitFor(() => {
      expect(screen.getByRole("button", { name: "Save" })).toBeEnabled();
    });
    fireEvent.click(screen.getByRole("button", { name: "Save" }));

    await waitFor(() => {
      expect(onSaved).toHaveBeenCalledTimes(1);
    });
    expect(drafts).toEqual([
      {
        bodyPart: "knee",
        side: "right",
        severity: 6,
        startsOn: isoDate(NOW),
      },
    ]);
  });

  it("keeps a refused update in the alert and reads the preview again", async () => {
    const sentence =
      "The niggle would break volume match in week 3. Nothing changed.";
    let reads = 0;
    const { onSaved } = renderNiggle(
      { niggle: LEFT_ACHILLES },
      nigglesWith([], {
        preview: (draft) => {
          reads += 1;
          expect(draft.editingId).toBe(4);
          return Promise.resolve({
            limits: linesOf(draft),
            changes: [],
            kept: [],
            empty: true,
          });
        },
        update: () => Promise.reject(new NiggleError(sentence)),
      }),
    );
    expect(screen.queryByLabelText("Body part")).not.toBeInTheDocument();
    const save = screen.getByRole("button", { name: "Save" });
    await waitFor(() => {
      expect(save).toBeEnabled();
    });

    fireEvent.click(save);

    expect(await screen.findByRole("alert")).toHaveTextContent(sentence);
    await waitFor(() => {
      expect(reads).toBe(2);
    });
    await waitFor(() => {
      expect(save).toBeEnabled();
    });
    expect(screen.getByRole("alert")).toHaveTextContent(sentence);
    expect(onSaved).not.toHaveBeenCalled();
  });

  it("clears a refused preview when the body part or side changes", async () => {
    const sentence = "Your left Achilles niggle is open since Nov 25.";
    renderNiggle(
      { niggle: null },
      nigglesWith([], {
        preview: (draft) =>
          draft.bodyPart === "achilles"
            ? Promise.reject(new NiggleError(sentence))
            : Promise.resolve({
                limits: linesOf(draft),
                changes: [],
                kept: [],
                empty: true,
              }),
      }),
    );
    expect(await screen.findByRole("alert")).toHaveTextContent(sentence);

    fireEvent.change(screen.getByLabelText("Body part"), {
      target: { value: "knee" },
    });

    await screen.findByRole("list", { name: "Limits" });
    expect(screen.queryByRole("alert")).toBeNull();
  });

  it("reads the severity, the severe threshold and the start dates from the backend", async () => {
    renderNiggle(
      { niggle: null },
      nigglesWith([], {
        list: () =>
          Promise.resolve({
            niggles: [],
            limits: {
              ...NIGGLE_LIMITS,
              severityMax: 8,
              hardSeverity: 5,
              backdateDays: 14,
            },
          }),
      }),
    );

    const severity = await screen.findByLabelText("Severity: 3 of 8");
    expect(severity).toHaveAttribute("max", "8");
    expect(screen.getByText("Severe from 5: no hard session.")).toBeVisible();
    const first = new Date(NOW);
    first.setDate(first.getDate() - 14);
    expect(screen.getByLabelText("Since")).toHaveAttribute(
      "min",
      isoDate(first),
    );
  });

  it("keeps a failed read of the limits in the alert, and Save waits for them", async () => {
    const sentence = "The niggles did not load.";
    renderNiggle(
      { niggle: null },
      nigglesWith([], {
        list: () => Promise.reject(new NiggleError(sentence)),
        preview: (draft) =>
          Promise.resolve({
            limits: linesOf(draft),
            changes: [],
            kept: [],
            empty: true,
          }),
      }),
    );
    expect(await screen.findByRole("alert")).toHaveTextContent(sentence);
    await screen.findByRole("list", { name: "Limits" });

    fireEvent.change(screen.getByLabelText("Body part"), {
      target: { value: "knee" },
    });

    await screen.findByRole("list", { name: "Limits" });
    expect(screen.getByRole("alert")).toHaveTextContent(sentence);
    expect(screen.getByLabelText("Severity: 3 of …")).toBeDisabled();
    expect(screen.getByRole("button", { name: "Save" })).toBeDisabled();
  });

  it("marks a niggle resolved after saying what that means", async () => {
    const resolve = vi.fn(() =>
      Promise.resolve({ ...LEFT_ACHILLES, resolvedOn: isoDate(NOW) }),
    );
    const { onSaved } = renderNiggle(
      { niggle: LEFT_ACHILLES, resolve: true },
      nigglesWith([], { resolve }),
    );

    expect(
      screen.getByText(/New plan changes have no limit from this niggle/),
    ).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Mark resolved" }));

    await waitFor(() => {
      expect(onSaved).toHaveBeenCalledTimes(1);
    });
    expect(resolve).toHaveBeenCalledWith(4);
  });
});

describe("Niggles on the Disruptions page", () => {
  const open: Niggle = {
    id: 4,
    name: "Left Achilles",
    bodyPart: "achilles",
    side: "left",
    severity: 3,
    startsOn: "2026-11-25",
    resolvedOn: null,
    days: 3,
    limits: ["No hills and no strides", "Long run at most 75 min"],
  };
  const resolved: Niggle = {
    ...open,
    id: 2,
    name: "Right knee",
    bodyPart: "knee",
    side: "right",
    severity: 2,
    startsOn: "2026-11-10",
    resolvedOn: "2026-11-14",
    days: 5,
  };

  it("shows each open niggle with its day count and limits, updates and resolves it without a reload", async () => {
    const rows = [open, resolved];
    const client = nigglesWith(rows, {
      list: () =>
        Promise.resolve({ niggles: [...rows], limits: NIGGLE_LIMITS }),
      preview: () =>
        Promise.resolve({ limits: [], changes: [], kept: [], empty: true }),
      update: (_, severity) => {
        rows[0] = { ...open, severity, limits: ["No hard session"] };
        return Promise.resolve({ niggle: rows[0], ruleRowId: 9 });
      },
      resolve: () => {
        rows[0] = { ...open, severity: 7, resolvedOn: "2026-11-27" };
        return Promise.resolve(rows[0]);
      },
    });
    renderAt("/disruptions", {
      niggles: client,
      disruptions: disruptionsWith([]),
    });

    const card = await screen.findByRole("region", {
      name: "Left Achilles niggle",
    });
    expect(card).toHaveTextContent("Niggle · Day 3");
    expect(card).toHaveTextContent("Left Achilles · 3 of 10");
    expect(card).toHaveTextContent("Long run at most 75 min");
    const history = screen.getByRole("region", { name: "History" });
    expect(history).toHaveTextContent("Right knee, 2 of 10");
    expect(history).toHaveTextContent("5 days");

    fireEvent.click(
      within(card).getByRole("button", { name: "Update severity" }),
    );
    const dialog = await screen.findByRole("dialog");
    fireEvent.change(within(dialog).getByLabelText("Severity: 3 of 10"), {
      target: { value: "7" },
    });
    await waitFor(() => {
      expect(
        within(dialog).getByRole("button", { name: "Save" }),
      ).toBeEnabled();
    });
    fireEvent.click(within(dialog).getByRole("button", { name: "Save" }));
    await waitFor(() => {
      expect(
        screen.getByRole("region", { name: "Left Achilles niggle" }),
      ).toHaveTextContent("Left Achilles · 7 of 10");
    });
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: "Mark resolved" }));
    fireEvent.click(
      within(await screen.findByRole("dialog")).getByRole("button", {
        name: "Mark resolved",
      }),
    );
    await waitFor(() => {
      expect(
        screen.queryByRole("region", { name: "Left Achilles niggle" }),
      ).not.toBeInTheDocument();
    });
    expect(screen.getByRole("region", { name: "History" })).toHaveTextContent(
      "Left Achilles, 7 of 10",
    );
  });

  it("says that deleted sessions come back with the limits of an open niggle", async () => {
    renderAt("/disruptions", {
      niggles: nigglesWith([open]),
      disruptions: disruptionsWith([TRAVEL]),
    });
    await screen.findByRole("region", { name: "Left Achilles niggle" });

    fireEvent.click(await screen.findByRole("button", { name: "Delete" }));

    const dialog = screen.getByRole("dialog", {
      name: "Delete this disruption?",
    });
    expect(dialog).toHaveTextContent(
      "Sessions come back with the limits of your open niggle.",
    );
  });

  it("shows why the niggles did not load, not that nothing is upcoming", async () => {
    renderAt("/disruptions", {
      niggles: nigglesWith([], {
        list: () => Promise.reject(new NiggleError("The database is busy.")),
      }),
      disruptions: disruptionsWith([]),
    });

    const card = await screen.findByRole("region", { name: "Niggles" });
    expect(within(card).getByRole("alert")).toHaveTextContent(
      "The database is busy.",
    );
    expect(
      screen.queryByText("No disruption is active or upcoming."),
    ).toBeNull();
  });

  it("logs a niggle from the Disruptions page and from the phone menu", async () => {
    renderAt("/disruptions", { disruptions: disruptionsWith([]) });

    fireEvent.click(
      await screen.findByRole("button", { name: "Log a niggle" }),
    );
    expect(
      await screen.findByRole("dialog", { name: "Log a niggle" }),
    ).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Cancel" }));
    fireEvent.click(screen.getByRole("button", { name: "Open menu" }));
    const menu = document.getElementById(PHONE_MENU_ID);
    expect(menu).not.toBeNull();
    fireEvent.click(
      within(menu ?? document.body).getByRole("button", {
        name: "Log a niggle",
      }),
    );
    expect(
      await screen.findByRole("dialog", { name: "Log a niggle" }),
    ).toBeInTheDocument();
  });
});

describe("Next week proposal", () => {
  const TREND: FitnessTrend = {
    currentVdot: 47.2,
    vdot: 48.4,
    step: 0.6,
    runs: 14,
    runWeeks: 5,
    weeks: [
      { monday: "2026-11-30", vdot: 48.2, runs: 3 },
      { monday: "2026-12-07", vdot: 48.4, runs: 3 },
    ],
    easyFasterSPerKm: 4.4,
    thresholdFasterSPerKm: -2.5,
  };

  const PROPOSAL: NextWeek = {
    id: 12,
    status: "waiting",
    startsOn: "2026-12-14",
    reason: "Week 7 as planned, with paces from the fitness trend.",
    sessions: 6,
    weeks: [7, 8],
    vdot: 47.2,
    nextVdot: 47.8,
    trend: TREND,
    zones: [
      {
        name: "easy",
        slowSPerKm: 354,
        fastSPerKm: 335,
        nextSlowSPerKm: 350,
        nextFastSPerKm: 331,
      },
    ],
    predictions: [{ distanceM: 21_097.5, timeS: 5775, nextTimeS: 5709 }],
    lastWeek: { plannedM: 51_500, doneM: 50_200, sessions: 5, completed: 5 },
    week: [
      {
        on: "2026-12-15",
        kind: "run",
        runType: "threshold",
        distanceM: 12_875,
        paceZone: "threshold",
        description: "",
      },
      {
        on: "2026-12-16",
        kind: "lift",
        runType: null,
        distanceM: null,
        paceZone: null,
        description: "",
      },
    ],
  };

  it("shows a banner on Today that leads to the proposal", async () => {
    renderAt("/", { nextWeek: nextWeekWith(PROPOSAL) });

    const banner = await screen.findByRole("status", {
      name: "Next week waiting",
    });
    expect(banner).toHaveTextContent(
      "Faster paces from your fitness trend (+0.6 VDOT). Approve before Tue Dec 15 or the plan stays as it is.",
    );
    fireEvent.click(
      within(banner).getByRole("link", { name: "Review next week" }),
    );
    expect(
      await screen.findByRole("heading", {
        level: 1,
        name: "Next week · Dec 14–20",
      }),
    ).toBeInTheDocument();
  });

  it("shows no banner without a waiting proposal", async () => {
    renderAt("/plan", {
      nextWeek: nextWeekWith({ ...PROPOSAL, status: "expired" }),
    });

    await screen.findByRole("heading", { level: 1, name: "Plan" });
    expect(
      screen.queryByRole("status", { name: "Next week waiting" }),
    ).not.toBeInTheDocument();
  });

  it("shows the trend, the changes and the week, and approves it", async () => {
    const nextWeek = nextWeekWith(PROPOSAL);
    renderAt("/plan/next-week", { nextWeek });

    const waiting = await screen.findByRole("status", {
      name: "Waiting for approval",
    });
    expect(waiting).toHaveTextContent("first session (Tue Dec 15)");
    expect(screen.getByLabelText("Last week")).toHaveTextContent(
      "Last week31.2 miof 32.0 mi plannedSessions5 / 5completed",
    );
    const trend = screen.getByRole("region", { name: "Fitness trend" });
    expect(trend).toHaveTextContent("47.2 → 47.8 +0.6");
    expect(trend).toHaveTextContent(
      "From 14 runs over 5 weeks: easy and long runs 7 s/mi faster at the same heart rate (zones 1–3), and threshold reps 4 s/mi slower while holding zone 4. The trend says +1.2; the plan takes half, capped at 1 a week.",
    );
    expect(
      screen.getByRole("region", { name: "Pace zones · /mi" }),
    ).toHaveTextContent("Easy8:59–9:30 → 8:53–9:23");
    expect(
      screen.getByRole("region", { name: "Predicted race times" }),
    ).toHaveTextContent("Half marathon1:36:15 → 1:35:09");
    const sessions = screen.getByRole("region", { name: "Sessions" });
    expect(sessions).toHaveTextContent("Week 7 · Dec 14–20");
    expect(sessions).toHaveTextContent("Threshold run · 8.0 mi · Threshold");
    expect(sessions).toHaveTextContent("Lifting");
    expect(sessions).toHaveTextContent("Approving also applies week 8");

    fireEvent.click(screen.getByRole("button", { name: "Approve next week" }));

    expect(
      await screen.findByText("Approved. Next week is in your plan.", {
        exact: false,
      }),
    ).toHaveRole("status");
    expect(nextWeek.decided).toEqual(["approved 12"]);
    expect(
      screen.queryByRole("button", { name: "Keep current plan" }),
    ).not.toBeInTheDocument();
  });

  it("keeps the current plan, and says why a short trend moves nothing", async () => {
    const nextWeek = nextWeekWith({
      ...PROPOSAL,
      nextVdot: 47.2,
      trend: {
        ...TREND,
        vdot: null,
        step: 0,
        runs: 4,
        runWeeks: 2,
      },
    });
    renderAt("/plan/next-week", { nextWeek });

    const trend = await screen.findByRole("region", { name: "Fitness trend" });
    expect(trend).toHaveTextContent("47.2 unchanged");
    expect(trend).toHaveTextContent(
      "Not enough of a trend yet: 4 of 6 qualifying runs, over 2 of 3 weeks.",
    );
    expect(
      screen.queryByRole("region", { name: "Pace zones · /mi" }),
    ).not.toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: "Keep current plan" }));

    expect(
      await screen.findByText("Kept the current plan.", { exact: false }),
    ).toHaveRole("status");
    expect(nextWeek.decided).toEqual(["declined 12"]);
  });

  it("says when no proposal waits", async () => {
    renderAt("/plan/next-week");

    expect(
      await screen.findByText(
        "No next week proposal waits. The weekly review makes one each Sunday.",
      ),
    ).toBeInTheDocument();
  });
});

function effortOf(garminId: number, elapsedS: number, name = "Tempo"): Effort {
  return {
    activity: {
      garminId,
      type: "run",
      name,
      startedAt: `2025-11-${String(garminId).padStart(2, "0")}T08:00:00`,
      durationS: 3000,
      distanceM: 10_000,
      averageHr: null,
    },
    elapsedS,
  };
}

const RECORDS: Records = {
  efforts: [
    {
      distance: "mile",
      distanceM: METERS_PER_MILE,
      top: [effortOf(3, 352)],
      excluded: [],
    },
    {
      distance: "5k",
      distanceM: 5000,
      top: [effortOf(27, 1188, "Turkey Trot 5K"), effortOf(8, 1201)],
      excluded: [effortOf(5, 1062, "Trail run")],
    },
    { distance: "marathon", distanceM: 42_195, top: [], excluded: [] },
  ],
  longestByDistance: [
    {
      ...effortOf(22, 0, "Long run").activity,
      distanceM: 32_670,
      durationS: 11_352,
    },
  ],
  longestByDuration: [
    {
      ...effortOf(9, 0, "Trail run").activity,
      distanceM: 27_040,
      durationS: 12_000,
    },
  ],
  weeks: [{ startsOn: "2025-10-06", distanceM: 74_190, runs: 6 }],
  months: [{ startsOn: "2025-10-01", distanceM: 277_450, runs: 24 }],
  years: [{ startsOn: "2025-01-01", distanceM: 2_643_500, runs: 280 }],
  scannedRuns: 312,
  runs: 636,
};

/** A records client that shows `records` and records the excluded and restored efforts. */
function recordsWith(records: Records = RECORDS): RecordsClient & {
  calls: string[];
} {
  const calls: string[] = [];
  return {
    get: () => Promise.resolve(records),
    exclude: (garminId, distance) => {
      calls.push(`exclude ${String(garminId)} ${distance}`);
      return Promise.resolve(records);
    },
    restore: (garminId, distance) => {
      calls.push(`restore ${String(garminId)} ${distance}`);
      return Promise.resolve(records);
    },
    calls,
  };
}

describe("Records", () => {
  it("shows the 5K best efforts first, with the pace in the runner's unit", async () => {
    renderAt("/records", { records: recordsWith() });

    const list = await screen.findByRole("list", { name: "Best efforts, 5K" });
    const rows = within(list).getAllByRole("listitem");
    expect(rows[0]).toHaveTextContent(
      "119:486:22 /miNov 27, 2025Turkey Trot 5K",
    );
    expect(
      within(rows[0] ?? list).getByRole("link", { name: "Turkey Trot 5K" }),
    ).toHaveAttribute("href", "/activities/27");
    expect(screen.getByRole("button", { name: /^5K/ })).toHaveAttribute(
      "aria-pressed",
      "true",
    );
    expect(screen.getByRole("button", { name: /^1 mi/ })).toHaveTextContent(
      "1 mi5:52",
    );
    expect(screen.getByRole("status")).toHaveTextContent(
      "Records from 312 of 636 runs.",
    );
    expect(
      screen.getByRole("region", { name: "Longest runs · by distance" }),
    ).toHaveTextContent("20.3 mi3:09:12");
    expect(screen.getByRole("region", { name: "Weeks" })).toHaveTextContent(
      "Week of Oct 6, 202546.1",
    );
    expect(screen.getByRole("region", { name: "Months" })).toHaveTextContent(
      "October 2025172.4",
    );
    expect(screen.getByRole("region", { name: "Years" })).toHaveTextContent(
      "20251,642.6",
    );
  });

  it("excludes and restores a best effort", async () => {
    const records = recordsWith();
    renderAt("/records", { records });

    fireEvent.click(
      await screen.findByRole("button", {
        name: "Exclude 19:48 from Nov 27, 2025",
      }),
    );
    fireEvent.click(
      screen.getByRole("button", { name: "Restore 17:42 from Nov 5, 2025" }),
    );

    expect(records.calls).toEqual(["exclude 27 5k", "restore 5 5k"]);
    expect(
      screen.getByRole("list", { name: "Excluded, 5K" }),
    ).toHaveTextContent("17:42");
  });

  it("names the longest run when a distance has no best effort, in km", async () => {
    renderAt("/records", {
      records: recordsWith({ ...RECORDS, scannedRuns: 636 }),
      settings: settingsWith({ distance: "km", weight: "kg" }),
    });

    fireEvent.click(await screen.findByRole("button", { name: /^Marathon/ }));

    expect(screen.getByText("No marathon yet")).toBeInTheDocument();
    expect(
      screen.getByText(
        "A best effort needs a run of at least 42.2 km. Your longest run is 32.7 km.",
      ),
    ).toBeInTheDocument();
    expect(
      screen.getByText("Nothing excluded for Marathon."),
    ).toBeInTheDocument();
    expect(screen.queryByRole("status")).not.toBeInTheDocument();
    expect(screen.getByText(/Weeks begin on Monday/)).toBeInTheDocument();
    expect(
      screen.getByRole("link", { name: "change in Settings" }),
    ).toHaveAttribute("href", "/settings");
  });
});
