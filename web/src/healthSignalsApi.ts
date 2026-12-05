import { INVALID, requestJson } from "./api";

/** The health signals, in the order the backend sends them. */
export const HEALTH_SIGNALS = [
  "sleep",
  "hrv",
  "resting_hr",
  "body_battery",
  "stress",
  "steps",
  "vo2_max",
  "weight",
  "bmi",
] as const;

export type HealthSignal = (typeof HEALTH_SIGNALS)[number];

/** The ranges of the Health page, in days that end today. */
export const RANGE_DAYS = [14, 30, 90, 365] as const;

export type RangeDays = (typeof RANGE_DAYS)[number];

/** A value in SI units: sleep in s, HRV in ms, weight in kg. */
export interface HealthValue {
  /** An ISO date (YYYY-MM-DD). */
  day: string;
  value: number;
}

/** One day of a chart. A null value or average is a gap, never 0. */
export interface HealthPoint {
  day: string;
  value: number | null;
  average: number | null;
}

/** The middle half of the values of the last 60 days. */
export interface NormalRange {
  low: number;
  high: number;
}

export interface HealthSeries {
  signal: HealthSignal;
  /** The most recent value in the last 7 days. */
  latest: HealthValue | null;
  normalRange: NormalRange | null;
  /** One point a day, oldest first, the last one today. */
  points: HealthPoint[];
}

const SYNC_STATES = ["never", "ok", "failed"] as const;

export type HealthSyncState = (typeof SYNC_STATES)[number];

export interface HealthSyncStatus {
  state: HealthSyncState;
  /** The end of the last good read, as an ISO time. */
  lastSyncedAt: string | null;
  error: string | null;
}

export interface HealthSignals {
  today: string;
  days: number;
  sync: HealthSyncStatus;
  signals: HealthSeries[];
}

export type HealthSignalsClient = (days: RangeDays) => Promise<HealthSignals>;

export class HealthSignalsError extends Error {
  override name = "HealthSignalsError";
}

function isNumberOrNull(value: unknown): value is number | null {
  return typeof value === "number" || value === null;
}

function isStringOrNull(value: unknown): value is string | null {
  return typeof value === "string" || value === null;
}

function isSignal(value: unknown): value is HealthSignal {
  return HEALTH_SIGNALS.some((signal) => signal === value);
}

function isSyncState(value: unknown): value is HealthSyncState {
  return SYNC_STATES.some((state) => state === value);
}

function invalid(): never {
  throw new HealthSignalsError(INVALID);
}

function parseValue(item: unknown): HealthValue | null {
  if (item === null) return null;
  if (
    typeof item === "object" &&
    "day" in item &&
    typeof item.day === "string" &&
    "value" in item &&
    typeof item.value === "number"
  ) {
    return { day: item.day, value: item.value };
  }
  return invalid();
}

function parseNormalRange(item: unknown): NormalRange | null {
  if (item === null) return null;
  if (
    typeof item === "object" &&
    "low" in item &&
    typeof item.low === "number" &&
    "high" in item &&
    typeof item.high === "number"
  ) {
    return { low: item.low, high: item.high };
  }
  return invalid();
}

function parsePoint(item: unknown): HealthPoint {
  if (
    typeof item === "object" &&
    item !== null &&
    "day" in item &&
    typeof item.day === "string" &&
    "value" in item &&
    isNumberOrNull(item.value) &&
    "average" in item &&
    isNumberOrNull(item.average)
  ) {
    return { day: item.day, value: item.value, average: item.average };
  }
  return invalid();
}

function parseSeries(item: unknown): HealthSeries {
  if (
    typeof item === "object" &&
    item !== null &&
    "signal" in item &&
    isSignal(item.signal) &&
    "latest" in item &&
    "normal_range" in item &&
    "points" in item &&
    Array.isArray(item.points)
  ) {
    const points: unknown[] = item.points;
    return {
      signal: item.signal,
      latest: parseValue(item.latest),
      normalRange: parseNormalRange(item.normal_range),
      points: points.map(parsePoint),
    };
  }
  return invalid();
}

function parseSync(item: unknown): HealthSyncStatus {
  if (
    typeof item === "object" &&
    item !== null &&
    "state" in item &&
    isSyncState(item.state) &&
    "last_synced_at" in item &&
    isStringOrNull(item.last_synced_at) &&
    "error" in item &&
    isStringOrNull(item.error)
  ) {
    return {
      state: item.state,
      lastSyncedAt: item.last_synced_at,
      error: item.error,
    };
  }
  return invalid();
}

export function parseHealthSignals(body: unknown): HealthSignals {
  if (
    typeof body === "object" &&
    body !== null &&
    "today" in body &&
    typeof body.today === "string" &&
    "days" in body &&
    typeof body.days === "number" &&
    "sync" in body &&
    "signals" in body &&
    Array.isArray(body.signals)
  ) {
    const signals: unknown[] = body.signals;
    return {
      today: body.today,
      days: body.days,
      sync: parseSync(body.sync),
      signals: signals.map(parseSeries),
    };
  }
  return invalid();
}

export const healthSignalsClient: HealthSignalsClient = async (days) =>
  parseHealthSignals(
    await requestJson(
      `/api/health-signals?days=${String(days)}`,
      HealthSignalsError,
    ),
  );
