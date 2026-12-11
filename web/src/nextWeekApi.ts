import { INVALID, PACE_ZONE_NAMES, RUN_TYPES, requestJson } from "./api";
import type { PaceZoneName, RunType } from "./api";

/** Where a next week proposal stands. */
export type NextWeekStatus = "waiting" | "approved" | "declined" | "expired";

/** The median VDOT of the runs of one week of the fitness trend. */
export interface TrendWeek {
  /** An ISO date. */
  monday: string;
  vdot: number | null;
  runs: number;
}

/** The fitness trend: `vdot` is null with too few runs, and `step` is 0 with no step. */
export interface FitnessTrend {
  currentVdot: number;
  vdot: number | null;
  step: number;
  runs: number;
  runWeeks: number;
  weeks: TrendWeek[];
  /** How much faster the middle of the zone runs, below 0 when slower. */
  easyFasterSPerKm: number | null;
  thresholdFasterSPerKm: number | null;
}

/** A pace zone before and after the step, in seconds per kilometer. */
export interface ZoneChange {
  name: PaceZoneName;
  slowSPerKm: number;
  fastSPerKm: number;
  nextSlowSPerKm: number;
  nextFastSPerKm: number;
}

/** The centre of the predicted range of a race distance, before and after the step. */
export interface PredictionChange {
  distanceM: number;
  timeS: number;
  nextTimeS: number;
}

/** The score of the reviewed week, distances in meters. */
export interface LastWeek {
  plannedM: number;
  doneM: number | null;
  sessions: number | null;
  completed: number | null;
}

/** A session of the proposed week. A lift has no run type, distance or pace zone. */
export interface WeekSession {
  on: string;
  kind: "run" | "lift";
  runType: RunType | null;
  distanceM: number | null;
  paceZone: PaceZoneName | null;
  description: string;
}

/** A next week proposal of the weekly review. */
export interface NextWeek {
  id: number;
  status: NextWeekStatus;
  /** The ISO date from which it holds. */
  startsOn: string;
  reason: string;
  /** The sessions that its approval adds, and the plan weeks they are in. */
  sessions: number;
  weeks: number[];
  vdot: number;
  nextVdot: number;
  trend: FitnessTrend | null;
  zones: ZoneChange[];
  predictions: PredictionChange[];
  lastWeek: LastWeek | null;
  week: WeekSession[];
}

export class NextWeekError extends Error {
  override name = "NextWeekError";
}

export interface NextWeekClient {
  /** The proposal that waits, or null. */
  get: () => Promise<NextWeek | null>;
  approve: (id: number) => Promise<NextWeek | null>;
  decline: (id: number) => Promise<NextWeek | null>;
}

type Body = Record<string, unknown>;

function isBody(value: unknown): value is Body {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

function num(body: Body, key: string): number {
  const value = body[key];
  if (typeof value !== "number") throw new NextWeekError(INVALID);
  return value;
}

function numOrNull(body: Body, key: string): number | null {
  const value = body[key];
  if (value === null) return null;
  return num(body, key);
}

function str(body: Body, key: string): string {
  const value = body[key];
  if (typeof value !== "string") throw new NextWeekError(INVALID);
  return value;
}

function list(body: Body, key: string): Body[] {
  const value = body[key];
  if (!Array.isArray(value) || !value.every(isBody)) {
    throw new NextWeekError(INVALID);
  }
  return value;
}

function oneOf<T extends string>(values: readonly T[], value: unknown): T {
  const found = values.find((v) => v === value);
  if (found === undefined) throw new NextWeekError(INVALID);
  return found;
}

const STATUSES: readonly NextWeekStatus[] = [
  "waiting",
  "approved",
  "declined",
  "expired",
];

function parseTrend(body: unknown): FitnessTrend | null {
  if (body === null) return null;
  if (!isBody(body)) throw new NextWeekError(INVALID);
  return {
    currentVdot: num(body, "current_vdot"),
    vdot: numOrNull(body, "vdot"),
    step: num(body, "step"),
    runs: num(body, "runs"),
    runWeeks: num(body, "run_weeks"),
    weeks: list(body, "weeks").map((w) => ({
      monday: str(w, "monday"),
      vdot: numOrNull(w, "vdot"),
      runs: num(w, "runs"),
    })),
    easyFasterSPerKm: numOrNull(body, "easy_faster_s_per_km"),
    thresholdFasterSPerKm: numOrNull(body, "threshold_faster_s_per_km"),
  };
}

function parseLastWeek(body: unknown): LastWeek | null {
  if (body === null) return null;
  if (!isBody(body)) throw new NextWeekError(INVALID);
  return {
    plannedM: num(body, "planned_m"),
    doneM: numOrNull(body, "done_m"),
    sessions: numOrNull(body, "sessions"),
    completed: numOrNull(body, "completed"),
  };
}

/** A proposal, or null. A bad body throws `NextWeekError`. */
export function parseNextWeek(body: unknown): NextWeek | null {
  if (body === null) return null;
  if (!isBody(body)) throw new NextWeekError(INVALID);
  const weeks = body["weeks"];
  if (!Array.isArray(weeks) || !weeks.every((w) => typeof w === "number")) {
    throw new NextWeekError(INVALID);
  }
  return {
    id: num(body, "id"),
    status: oneOf(STATUSES, body["status"]),
    startsOn: str(body, "starts_on"),
    reason: str(body, "reason"),
    sessions: num(body, "sessions"),
    weeks,
    vdot: num(body, "vdot"),
    nextVdot: num(body, "next_vdot"),
    trend: parseTrend(body["trend"]),
    zones: list(body, "zones").map((z) => ({
      name: oneOf(PACE_ZONE_NAMES, z["name"]),
      slowSPerKm: num(z, "slow_s_per_km"),
      fastSPerKm: num(z, "fast_s_per_km"),
      nextSlowSPerKm: num(z, "next_slow_s_per_km"),
      nextFastSPerKm: num(z, "next_fast_s_per_km"),
    })),
    predictions: list(body, "predictions").map((p) => ({
      distanceM: num(p, "distance_m"),
      timeS: num(p, "time_s"),
      nextTimeS: num(p, "next_time_s"),
    })),
    lastWeek: parseLastWeek(body["last_week"]),
    week: list(body, "week").map((s) => ({
      on: str(s, "on"),
      kind: oneOf(["run", "lift"] as const, s["kind"]),
      runType: s["run_type"] === null ? null : oneOf(RUN_TYPES, s["run_type"]),
      distanceM: numOrNull(s, "distance_m"),
      paceZone:
        s["pace_zone"] === null ? null : oneOf(PACE_ZONE_NAMES, s["pace_zone"]),
      description: str(s, "description"),
    })),
  };
}

const post = { method: "POST" };

export const nextWeekClient: NextWeekClient = {
  get: async () =>
    parseNextWeek(await requestJson("/api/next-week", NextWeekError)),
  approve: async (id) =>
    parseNextWeek(
      await requestJson(
        `/api/next-week/${String(id)}/approve`,
        NextWeekError,
        post,
      ),
    ),
  decline: async (id) =>
    parseNextWeek(
      await requestJson(
        `/api/next-week/${String(id)}/decline`,
        NextWeekError,
        post,
      ),
    ),
};
