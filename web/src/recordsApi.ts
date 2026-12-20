import { INVALID, parseActivity, requestJson } from "./api";
import type { Activity } from "./api";

/** The standard distances of a best effort, shortest first. */
export const EFFORT_DISTANCES = [
  "quarter_mile",
  "half_mile",
  "mile",
  "two_miles",
  "5k",
  "8k",
  "10k",
  "15k",
  "half_marathon",
  "marathon",
] as const;
export type EffortDistance = (typeof EFFORT_DISTANCES)[number];

/** A best effort of a run: its elapsed time over the distance, pauses included. */
export interface Effort {
  activity: Activity;
  elapsedS: number;
}

/** The records of one distance: the fastest 10, fastest first, and the ones the runner excluded. */
export interface EffortRecords {
  distance: EffortDistance;
  distanceM: number;
  top: Effort[];
  excluded: Effort[];
}

/** The run distance of a calendar week, month or year that starts on an ISO date. */
export interface DistanceTotal {
  startsOn: string;
  distanceM: number;
  runs: number;
}

export interface Records {
  efforts: EffortRecords[];
  longestByDistance: Activity[];
  longestByDuration: Activity[];
  weeks: DistanceTotal[];
  months: DistanceTotal[];
  years: DistanceTotal[];
  /** The runs whose best efforts are found, of `runs`. Fewer while the first scan runs. */
  scannedRuns: number;
  runs: number;
}

export class RecordsError extends Error {
  override name = "RecordsError";
}

export interface RecordsClient {
  get: () => Promise<Records>;
  /** Leave a best effort out of the records, for example a GPS glitch. */
  exclude: (garminId: number, distance: EffortDistance) => Promise<Records>;
  restore: (garminId: number, distance: EffortDistance) => Promise<Records>;
}

type Body = Record<string, unknown>;

function isBody(value: unknown): value is Body {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

function num(body: Body, key: string): number {
  const value = body[key];
  if (typeof value !== "number") throw new RecordsError(INVALID);
  return value;
}

function list(body: Body, key: string): Body[] {
  const value = body[key];
  if (!Array.isArray(value) || !value.every(isBody)) {
    throw new RecordsError(INVALID);
  }
  return value;
}

function activity(item: unknown): Activity {
  try {
    return parseActivity(item);
  } catch (error) {
    throw new RecordsError(INVALID, { cause: error });
  }
}

function effort(body: Body): Effort {
  return {
    activity: activity(body["activity"]),
    elapsedS: num(body, "elapsed_s"),
  };
}

function total(body: Body): DistanceTotal {
  const startsOn = body["starts_on"];
  if (typeof startsOn !== "string") throw new RecordsError(INVALID);
  return {
    startsOn,
    distanceM: num(body, "distance_m"),
    runs: num(body, "runs"),
  };
}

/** The records. A bad body throws `RecordsError`. */
export function parseRecords(body: unknown): Records {
  if (!isBody(body)) throw new RecordsError(INVALID);
  return {
    efforts: list(body, "efforts").map((e) => {
      const distance = EFFORT_DISTANCES.find((d) => d === e["distance"]);
      if (distance === undefined) throw new RecordsError(INVALID);
      return {
        distance,
        distanceM: num(e, "distance_m"),
        top: list(e, "top").map(effort),
        excluded: list(e, "excluded").map(effort),
      };
    }),
    longestByDistance: list(body, "longest_by_distance").map(activity),
    longestByDuration: list(body, "longest_by_duration").map(activity),
    weeks: list(body, "weeks").map(total),
    months: list(body, "months").map(total),
    years: list(body, "years").map(total),
    scannedRuns: num(body, "scanned_runs"),
    runs: num(body, "runs"),
  };
}

function excludedPath(garminId: number, distance: EffortDistance): string {
  return `/api/records/efforts/${String(garminId)}/${distance}/excluded`;
}

export const recordsClient: RecordsClient = {
  get: async () =>
    parseRecords(await requestJson("/api/records", RecordsError)),
  exclude: async (garminId, distance) =>
    parseRecords(
      await requestJson(excludedPath(garminId, distance), RecordsError, {
        method: "PUT",
      }),
    ),
  restore: async (garminId, distance) =>
    parseRecords(
      await requestJson(excludedPath(garminId, distance), RecordsError, {
        method: "DELETE",
      }),
    ),
};
