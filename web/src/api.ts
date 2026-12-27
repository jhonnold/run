import { EFFORT_DISTANCES } from "./efforts";
import type { EffortDistance } from "./efforts";

export interface Health {
  status: "ok";
  schemaRevision: string;
}

export type HealthClient = () => Promise<Health>;

export class HealthError extends Error {
  override name = "HealthError";
}

export interface GarminConnection {
  connected: boolean;
  /** The ISO date (YYYY-MM-DD) on which the key expires. */
  expiresOn: string | null;
  daysLeft: number | null;
  expiresSoon: boolean;
}

export type ConnectGarmin = (
  apiKey: string,
  expiresOn: string,
) => Promise<GarminConnection>;

export interface GarminClient {
  get: () => Promise<GarminConnection>;
  connect: ConnectGarmin;
}

export class GarminError extends Error {
  override name = "GarminError";
}

type ErrorClass = new (message: string, options?: ErrorOptions) => Error;

export const INVALID = "The backend returned an invalid response.";

function errorDetail(body: unknown): string | null {
  if (typeof body !== "object" || body === null || !("detail" in body)) {
    return null;
  }
  if (typeof body.detail === "string") return body.detail;
  if (!Array.isArray(body.detail)) return null;
  // A failed field validation: a list of {loc, msg, type}.
  const errors: unknown[] = body.detail;
  const messages = errors.flatMap((error) =>
    typeof error === "object" &&
    error !== null &&
    "msg" in error &&
    typeof error.msg === "string"
      ? [error.msg.replace(/^Value error, /, "")]
      : [],
  );
  return messages.length > 0 ? messages.join(" ") : null;
}

export async function requestJson(
  path: string,
  Fail: ErrorClass,
  init?: RequestInit,
): Promise<unknown> {
  let response: Response;
  try {
    response = await fetch(path, init);
  } catch (error) {
    throw new Fail("The backend is not reachable.", { cause: error });
  }
  let body: unknown;
  try {
    body = await response.json();
  } catch (error) {
    if (!response.ok) {
      throw new Fail(`The backend returned status ${String(response.status)}.`);
    }
    throw new Fail(INVALID, { cause: error });
  }
  if (!response.ok) {
    throw new Fail(
      errorDetail(body) ??
        `The backend returned status ${String(response.status)}.`,
      { cause: body },
    );
  }
  return body;
}

function parseHealth(body: unknown): Health {
  if (
    typeof body === "object" &&
    body !== null &&
    "status" in body &&
    body.status === "ok" &&
    "schema_revision" in body &&
    typeof body.schema_revision === "string"
  ) {
    return { status: "ok", schemaRevision: body.schema_revision };
  }
  throw new HealthError(INVALID);
}

export async function fetchHealth(): Promise<Health> {
  return parseHealth(await requestJson("/api/health", HealthError));
}

function parseGarminConnection(body: unknown): GarminConnection {
  if (
    typeof body === "object" &&
    body !== null &&
    "connected" in body &&
    typeof body.connected === "boolean" &&
    "expires_on" in body &&
    (typeof body.expires_on === "string" || body.expires_on === null) &&
    "days_left" in body &&
    (typeof body.days_left === "number" || body.days_left === null) &&
    "expires_soon" in body &&
    typeof body.expires_soon === "boolean"
  ) {
    return {
      connected: body.connected,
      expiresOn: body.expires_on,
      daysLeft: body.days_left,
      expiresSoon: body.expires_soon,
    };
  }
  throw new GarminError(INVALID);
}

export async function fetchGarminConnection(): Promise<GarminConnection> {
  return parseGarminConnection(
    await requestJson("/api/garmin/connection", GarminError),
  );
}

/** Test the key against Garmin. The backend stores it only when Garmin accepts it. */
export async function connectGarmin(
  apiKey: string,
  expiresOn: string,
): Promise<GarminConnection> {
  return parseGarminConnection(
    await requestJson("/api/garmin/connection", GarminError, {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ api_key: apiKey, expires_on: expiresOn }),
    }),
  );
}

export const garminClient: GarminClient = {
  get: fetchGarminConnection,
  connect: connectGarmin,
};

export interface SyncStatus {
  /** ISO times in UTC. */
  lastSyncedAt: string | null;
  lastAttemptAt: string | null;
  failed: boolean;
  error: string | null;
  nextSyncAt: string | null;
}

export interface SyncClient {
  get: () => Promise<SyncStatus>;
  /** Sync with Garmin now. A Garmin failure resolves with `failed` set. */
  syncNow: () => Promise<SyncStatus>;
}

export class SyncError extends Error {
  override name = "SyncError";
}

function isNullableString(value: unknown): value is string | null {
  return typeof value === "string" || value === null;
}

function parseSyncStatus(body: unknown): SyncStatus {
  if (
    typeof body === "object" &&
    body !== null &&
    "last_synced_at" in body &&
    isNullableString(body.last_synced_at) &&
    "last_attempt_at" in body &&
    isNullableString(body.last_attempt_at) &&
    "failed" in body &&
    typeof body.failed === "boolean" &&
    "error" in body &&
    isNullableString(body.error) &&
    "next_sync_at" in body &&
    isNullableString(body.next_sync_at)
  ) {
    return {
      lastSyncedAt: body.last_synced_at,
      lastAttemptAt: body.last_attempt_at,
      failed: body.failed,
      error: body.error,
      nextSyncAt: body.next_sync_at,
    };
  }
  throw new SyncError(INVALID);
}

export async function fetchSyncStatus(): Promise<SyncStatus> {
  return parseSyncStatus(await requestJson("/api/garmin/sync", SyncError));
}

export async function syncNow(): Promise<SyncStatus> {
  return parseSyncStatus(
    await requestJson("/api/garmin/sync", SyncError, { method: "POST" }),
  );
}

export const syncClient: SyncClient = { get: fetchSyncStatus, syncNow };

export interface Activity {
  garminId: number;
  type: "run" | "strength";
  name: string;
  /** Local time where the activity took place, ISO with no offset. */
  startedAt: string;
  durationS: number;
  distanceM: number | null;
  averageHr: number | null;
}

/** [latitude, longitude] pairs along a route. */
export type Thumbnail = [number, number][];

/** The session that an activity links to. A lifting session has no run type or distance. */
export interface ActivitySession {
  id: number | null;
  /** The ISO date (YYYY-MM-DD) of the session. */
  on: string;
  kind: "run" | "lift";
  runType: RunType | null;
  description: string;
  distanceM: number | null;
  state: SessionState;
  /** The runner set the link by hand. */
  manualLink: boolean;
}

/** An activity in the list, with its route thumbnail once its file has been read. */
export interface ListedActivity extends Activity {
  thumbnail: Thumbnail | null;
  /** The linked session: in the active plan, else in the replaced plan approved last. */
  session: ActivitySession | null;
  /** No session links to the activity, and it started on or after the first plan day. */
  unplanned: boolean;
}

/** Read the activities that started on or after an ISO date, or all of them. */
export type ActivitiesClient = (
  since: string | null,
) => Promise<ListedActivity[]>;

export class ActivitiesError extends Error {
  override name = "ActivitiesError";
}

/** An activity. A bad body throws `ActivitiesError`. */
export function parseActivity(item: unknown): Activity {
  if (
    typeof item === "object" &&
    item !== null &&
    "garmin_id" in item &&
    typeof item.garmin_id === "number" &&
    "type" in item &&
    (item.type === "run" || item.type === "strength") &&
    "name" in item &&
    typeof item.name === "string" &&
    "started_at" in item &&
    typeof item.started_at === "string" &&
    "duration_s" in item &&
    typeof item.duration_s === "number" &&
    "distance_m" in item &&
    (typeof item.distance_m === "number" || item.distance_m === null) &&
    "average_hr" in item &&
    (typeof item.average_hr === "number" || item.average_hr === null)
  ) {
    return {
      garminId: item.garmin_id,
      type: item.type,
      name: item.name,
      startedAt: item.started_at,
      durationS: item.duration_s,
      distanceM: item.distance_m,
      averageHr: item.average_hr,
    };
  }
  throw new ActivitiesError(INVALID);
}

function parseThumbnail(item: unknown): Thumbnail | null {
  if (item === null) return null;
  if (!Array.isArray(item)) throw new ActivitiesError(INVALID);
  const pairs: unknown[] = item;
  return pairs.map((pair) => {
    const values: unknown[] = Array.isArray(pair) ? pair : [];
    const [lat, lon] = values;
    if (
      values.length === 2 &&
      typeof lat === "number" &&
      typeof lon === "number"
    ) {
      return [lat, lon];
    }
    throw new ActivitiesError(INVALID);
  });
}

/** The linked session of an activity, or null. A bad body throws `Failure`. */
export function parseActivitySession(
  item: unknown,
  Failure: new (message: string) => Error,
): ActivitySession | null {
  if (item === null) return null;
  if (
    typeof item === "object" &&
    "id" in item &&
    isNumberOrNull(item.id) &&
    "on" in item &&
    typeof item.on === "string" &&
    "kind" in item &&
    (item.kind === "run" || item.kind === "lift") &&
    "run_type" in item &&
    (item.run_type === null || isOneOf(RUN_TYPES, item.run_type)) &&
    "description" in item &&
    typeof item.description === "string" &&
    "distance_m" in item &&
    isNumberOrNull(item.distance_m) &&
    "state" in item &&
    isOneOf(SESSION_STATES, item.state) &&
    "manual_link" in item &&
    typeof item.manual_link === "boolean"
  ) {
    return {
      id: item.id,
      on: item.on,
      kind: item.kind,
      runType: item.run_type,
      description: item.description,
      distanceM: item.distance_m,
      state: item.state,
      manualLink: item.manual_link,
    };
  }
  throw new Failure(INVALID);
}

function parseListedActivity(item: unknown): ListedActivity {
  if (
    typeof item === "object" &&
    item !== null &&
    "thumbnail" in item &&
    "session" in item &&
    "unplanned" in item &&
    typeof item.unplanned === "boolean"
  ) {
    return {
      ...parseActivity(item),
      thumbnail: parseThumbnail(item.thumbnail),
      session: parseActivitySession(item.session, ActivitiesError),
      unplanned: item.unplanned,
    };
  }
  throw new ActivitiesError(INVALID);
}

export async function fetchActivities(
  since: string | null,
): Promise<ListedActivity[]> {
  const query = since === null ? "" : `?since=${since}`;
  const body = await requestJson(`/api/activities${query}`, ActivitiesError);
  if (
    typeof body === "object" &&
    body !== null &&
    "activities" in body &&
    Array.isArray(body.activities)
  ) {
    return body.activities.map(parseListedActivity);
  }
  throw new ActivitiesError(INVALID);
}

/** Read the missed sessions of the active plan on or after an ISO date, or all of them. */
export type MissedSessionsClient = (
  since: string | null,
) => Promise<ActivitySession[]>;

function parseMissedSession(item: unknown): ActivitySession {
  const session = parseActivitySession(item, ActivitiesError);
  if (session === null) throw new ActivitiesError(INVALID);
  return session;
}

export async function fetchMissedSessions(
  since: string | null,
): Promise<ActivitySession[]> {
  const query = since === null ? "" : `?since=${since}`;
  const body = await requestJson(
    `/api/sessions/missed${query}`,
    ActivitiesError,
  );
  if (
    typeof body === "object" &&
    body !== null &&
    "sessions" in body &&
    Array.isArray(body.sessions)
  ) {
    return body.sessions.map(parseMissedSession);
  }
  throw new ActivitiesError(INVALID);
}

/** Where the pace of a rep fell against the pace zone of its hard session. */
export interface RepScore {
  verdict: "in_zone" | "fast" | "slow";
  /** The distance to the nearer bound of the zone. 0 in the zone. */
  offSPerKm: number;
}

export interface ReviewLap {
  name: string;
  distanceM: number;
  /** Timer time, which leaves out pauses. */
  timerS: number;
  averageHr: number | null;
  /** Only for a rep of an activity linked to a hard session. */
  score: RepScore | null;
}

/** One leg of a hard session in the run review, with the laps matched to it. */
export interface ReviewStep {
  kind: "warmup" | "rep" | "recovery" | "cooldown";
  name: string;
  plannedM: number;
  zone: PaceZoneName;
  /** The positions of its laps in the review's laps, from 0. */
  laps: number[];
  distanceM: number;
  timerS: number;
  averageHr: number | null;
  /** Only for a rep, with pace zones. */
  score: RepScore | null;
}

/** The laps of a run matched to the steps of its hard session. */
export interface LapSteps {
  /** None: the laps clearly do not fit the steps, and no step has laps. */
  match: "automatic" | "manual" | "none";
  steps: ReviewStep[];
  /** The step of each lap from the split nearest the steps. Empty with fewer laps than steps. */
  matching: number[];
}

/** One mile or kilometer of a run, or the part at the end. */
export interface Split {
  distanceM: number;
  timerS: number;
  averageHr: number | null;
  elevationChangeM: number | null;
}

/** Totals from the activity file. */
export interface SessionTotals {
  maxHr: number | null;
  ascentM: number | null;
  cadenceSpm: number | null;
}

/** Where the pace at a point falls among the paces of the run: 0 slow, 1 middle, 2 fast. */
export type PaceBand = 0 | 1 | 2;

export interface RoutePoint {
  lat: number;
  lon: number;
  band: PaceBand;
}

/** The GPS route of a run, each point with its pace band. */
export interface Route {
  points: RoutePoint[];
  /** Seconds per meter between the bands, faster first. Null means an even pace: one band. */
  paceBounds: [number, number] | null;
}

/** One point of the run charts. Null means the activity file has no value there. */
export interface ChartPoint {
  distanceM: number;
  paceSPerM: number | null;
  heartRate: number | null;
  altitudeM: number | null;
}

/** The time in one heart rate zone. Zone 1 has no floor and zone 5 no ceiling. */
export interface HrZoneTime {
  zone: number;
  floorBpm: number | null;
  ceilingBpm: number | null;
  timeS: number;
}

/** A best effort of the run: its elapsed time over the distance, pauses included. */
export interface RunEffort {
  distance: EffortDistance;
  distanceM: number;
  elapsedS: number;
  /** The runner left it out of the records. */
  excluded: boolean;
  /** Its place in the top 10 of the distance. Null outside it, or when excluded. */
  rank: number | null;
}

export interface RunReview {
  activity: Activity;
  /** Whether the laps could be read from the activity file. */
  file: "read" | "none" | "unavailable";
  totals: SessionTotals | null;
  laps: ReviewLap[];
  splits: Split[];
  kmSplits: Split[];
  route: Route | null;
  chart: ChartPoint[];
  /** Null when the run has no heart rate, or Garmin has sent no heart rate zones. */
  hrZones: HrZoneTime[] | null;
  session: ActivitySession | null;
  unplanned: boolean;
  /** The pace zone that the reps are scored against. Null when no lap has a score. */
  repZone: PaceZone | null;
  /** The activity is in a week of the active plan, so the runner may change its link. */
  linkable: boolean;
  /** Null for a run with no steps, or laps from a workout on the watch. */
  lapSteps: LapSteps | null;
  /** Shortest distance first. Empty with no GPS track, or before the run is scanned. */
  efforts: RunEffort[];
}

export type RunReviewClient = (garminId: number) => Promise<RunReview>;

export class RunReviewError extends Error {
  override name = "RunReviewError";
}

function isNumberOrNull(value: unknown): value is number | null {
  return typeof value === "number" || value === null;
}

function parseLap(item: unknown): ReviewLap {
  if (
    typeof item === "object" &&
    item !== null &&
    "name" in item &&
    typeof item.name === "string" &&
    "distance_m" in item &&
    typeof item.distance_m === "number" &&
    "timer_s" in item &&
    typeof item.timer_s === "number" &&
    "average_hr" in item &&
    isNumberOrNull(item.average_hr) &&
    "score" in item
  ) {
    return {
      name: item.name,
      distanceM: item.distance_m,
      timerS: item.timer_s,
      averageHr: item.average_hr,
      score: item.score === null ? null : parseRepScore(item.score),
    };
  }
  throw new RunReviewError(INVALID);
}

const LEG_KINDS = ["warmup", "rep", "recovery", "cooldown"] as const;

function isNumberList(value: unknown): value is number[] {
  return (
    Array.isArray(value) && value.every((item) => typeof item === "number")
  );
}

function parseReviewStep(item: unknown): ReviewStep {
  if (
    typeof item === "object" &&
    item !== null &&
    "kind" in item &&
    LEG_KINDS.some((kind) => kind === item.kind) &&
    "name" in item &&
    typeof item.name === "string" &&
    "planned_m" in item &&
    typeof item.planned_m === "number" &&
    "zone" in item &&
    "laps" in item &&
    isNumberList(item.laps) &&
    "distance_m" in item &&
    typeof item.distance_m === "number" &&
    "timer_s" in item &&
    typeof item.timer_s === "number" &&
    "average_hr" in item &&
    isNumberOrNull(item.average_hr) &&
    "score" in item
  ) {
    const kind = LEG_KINDS.find((known) => known === item.kind);
    const zone = PACE_ZONE_NAMES.find((name) => name === item.zone);
    if (kind !== undefined && zone !== undefined) {
      return {
        kind,
        name: item.name,
        plannedM: item.planned_m,
        zone,
        laps: item.laps,
        distanceM: item.distance_m,
        timerS: item.timer_s,
        averageHr: item.average_hr,
        score: item.score === null ? null : parseRepScore(item.score),
      };
    }
  }
  throw new RunReviewError(INVALID);
}

function parseLapSteps(item: unknown): LapSteps | null {
  if (item === null) return null;
  if (
    typeof item === "object" &&
    "match" in item &&
    (item.match === "automatic" ||
      item.match === "manual" ||
      item.match === "none") &&
    "steps" in item &&
    Array.isArray(item.steps) &&
    "matching" in item &&
    isNumberList(item.matching)
  ) {
    return {
      match: item.match,
      steps: item.steps.map(parseReviewStep),
      matching: item.matching,
    };
  }
  throw new RunReviewError(INVALID);
}

function parseRepScore(item: unknown): RepScore {
  if (
    typeof item === "object" &&
    item !== null &&
    "verdict" in item &&
    (item.verdict === "in_zone" ||
      item.verdict === "fast" ||
      item.verdict === "slow") &&
    "off_s_per_km" in item &&
    typeof item.off_s_per_km === "number"
  ) {
    return { verdict: item.verdict, offSPerKm: item.off_s_per_km };
  }
  throw new RunReviewError(INVALID);
}

function parseSplit(item: unknown): Split {
  if (
    typeof item === "object" &&
    item !== null &&
    "distance_m" in item &&
    typeof item.distance_m === "number" &&
    "timer_s" in item &&
    typeof item.timer_s === "number" &&
    "average_hr" in item &&
    isNumberOrNull(item.average_hr) &&
    "elevation_change_m" in item &&
    isNumberOrNull(item.elevation_change_m)
  ) {
    return {
      distanceM: item.distance_m,
      timerS: item.timer_s,
      averageHr: item.average_hr,
      elevationChangeM: item.elevation_change_m,
    };
  }
  throw new RunReviewError(INVALID);
}

function parseTotals(item: unknown): SessionTotals | null {
  if (item === null) return null;
  if (
    typeof item === "object" &&
    "max_hr" in item &&
    isNumberOrNull(item.max_hr) &&
    "ascent_m" in item &&
    isNumberOrNull(item.ascent_m) &&
    "cadence_spm" in item &&
    isNumberOrNull(item.cadence_spm)
  ) {
    return {
      maxHr: item.max_hr,
      ascentM: item.ascent_m,
      cadenceSpm: item.cadence_spm,
    };
  }
  throw new RunReviewError(INVALID);
}

function parseRoutePoint(item: unknown): RoutePoint {
  const values: unknown[] = Array.isArray(item) ? item : [];
  const [lat, lon, band] = values;
  if (
    values.length === 3 &&
    typeof lat === "number" &&
    typeof lon === "number" &&
    (band === 0 || band === 1 || band === 2)
  ) {
    return { lat, lon, band };
  }
  throw new RunReviewError(INVALID);
}

function parseRoute(item: unknown): Route | null {
  if (item === null) return null;
  if (
    typeof item === "object" &&
    "points" in item &&
    Array.isArray(item.points) &&
    "pace_bounds_s_per_m" in item
  ) {
    const bounds = item.pace_bounds_s_per_m;
    if (bounds === null) {
      return { points: item.points.map(parseRoutePoint), paceBounds: null };
    }
    if (
      Array.isArray(bounds) &&
      bounds.length === 2 &&
      typeof bounds[0] === "number" &&
      typeof bounds[1] === "number"
    ) {
      return {
        points: item.points.map(parseRoutePoint),
        paceBounds: [bounds[0], bounds[1]],
      };
    }
  }
  throw new RunReviewError(INVALID);
}

function parseChartPoint(item: unknown): ChartPoint {
  const values: unknown[] = Array.isArray(item) ? item : [];
  const [distanceM, paceSPerM, heartRate, altitudeM] = values;
  if (
    values.length === 4 &&
    typeof distanceM === "number" &&
    isNumberOrNull(paceSPerM) &&
    isNumberOrNull(heartRate) &&
    isNumberOrNull(altitudeM)
  ) {
    return { distanceM, paceSPerM, heartRate, altitudeM };
  }
  throw new RunReviewError(INVALID);
}

function parseHrZone(item: unknown): HrZoneTime {
  if (
    typeof item === "object" &&
    item !== null &&
    "zone" in item &&
    typeof item.zone === "number" &&
    "floor_bpm" in item &&
    isNumberOrNull(item.floor_bpm) &&
    "ceiling_bpm" in item &&
    isNumberOrNull(item.ceiling_bpm) &&
    "time_s" in item &&
    typeof item.time_s === "number"
  ) {
    return {
      zone: item.zone,
      floorBpm: item.floor_bpm,
      ceilingBpm: item.ceiling_bpm,
      timeS: item.time_s,
    };
  }
  throw new RunReviewError(INVALID);
}

function parseRunEffort(item: unknown): RunEffort {
  if (
    typeof item === "object" &&
    item !== null &&
    "distance" in item &&
    "distance_m" in item &&
    typeof item.distance_m === "number" &&
    "elapsed_s" in item &&
    typeof item.elapsed_s === "number" &&
    "excluded" in item &&
    typeof item.excluded === "boolean" &&
    "rank" in item &&
    isNumberOrNull(item.rank)
  ) {
    const distance = EFFORT_DISTANCES.find((d) => d === item.distance);
    if (distance !== undefined) {
      return {
        distance,
        distanceM: item.distance_m,
        elapsedS: item.elapsed_s,
        excluded: item.excluded,
        rank: item.rank,
      };
    }
  }
  throw new RunReviewError(INVALID);
}

export async function fetchRunReview(garminId: number): Promise<RunReview> {
  return parseRunReview(
    await requestJson(`/api/activities/${String(garminId)}`, RunReviewError),
  );
}

/** Saves or drops the runner's matching of the laps of a run to the steps of its session. */
export interface LapStepsClient {
  /** `matching` is the step of each lap, by its position in the review's steps. */
  save: (garminId: number, matching: number[]) => Promise<RunReview>;
  reset: (garminId: number) => Promise<RunReview>;
}

function lapStepsPath(garminId: number): string {
  return `/api/activities/${String(garminId)}/lap-steps`;
}

export const lapStepsClient: LapStepsClient = {
  save: async (garminId, matching) =>
    parseRunReview(
      await requestJson(
        lapStepsPath(garminId),
        RunReviewError,
        sendJson("PUT", { matching }),
      ),
    ),
  reset: async (garminId) =>
    parseRunReview(
      await requestJson(lapStepsPath(garminId), RunReviewError, {
        method: "DELETE",
      }),
    ),
};

function parseRunReview(body: unknown): RunReview {
  if (
    typeof body === "object" &&
    body !== null &&
    "activity" in body &&
    "file" in body &&
    (body.file === "read" ||
      body.file === "none" ||
      body.file === "unavailable") &&
    "totals" in body &&
    "laps" in body &&
    Array.isArray(body.laps) &&
    "splits" in body &&
    Array.isArray(body.splits) &&
    "km_splits" in body &&
    Array.isArray(body.km_splits) &&
    "route" in body &&
    "chart" in body &&
    Array.isArray(body.chart) &&
    "hr_zones" in body &&
    (body.hr_zones === null || Array.isArray(body.hr_zones)) &&
    "session" in body &&
    "unplanned" in body &&
    typeof body.unplanned === "boolean" &&
    "rep_zone" in body &&
    "linkable" in body &&
    typeof body.linkable === "boolean" &&
    "lap_steps" in body &&
    "efforts" in body &&
    Array.isArray(body.efforts)
  ) {
    return {
      activity: parseActivity(body.activity),
      file: body.file,
      totals: parseTotals(body.totals),
      laps: body.laps.map(parseLap),
      splits: body.splits.map(parseSplit),
      kmSplits: body.km_splits.map(parseSplit),
      route: parseRoute(body.route),
      chart: body.chart.map(parseChartPoint),
      hrZones: body.hr_zones === null ? null : body.hr_zones.map(parseHrZone),
      session: parseActivitySession(body.session, RunReviewError),
      unplanned: body.unplanned,
      repZone:
        body.rep_zone === null
          ? null
          : parsePaceZone(body.rep_zone, RunReviewError),
      linkable: body.linkable,
      lapSteps: parseLapSteps(body.lap_steps),
      efforts: body.efforts.map(parseRunEffort),
    };
  }
  throw new RunReviewError(INVALID);
}

/** A session that the activity may link to, and the name of the activity it links to now. */
export interface LinkChoice {
  session: ActivitySession;
  activityName: string | null;
}

/** The sessions of the activity's type in its plan week, by date. */
export interface LinkChoices {
  /** The ISO date (YYYY-MM-DD) of the Monday of the week. */
  weekStartsOn: string;
  currentSessionId: number | null;
  sessions: LinkChoice[];
}

/** An activity whose session changes. No session: it becomes unplanned. */
export interface ActivityMove {
  garminId: number;
  name: string;
  session: ActivitySession | null;
}

/** A session whose link or state changes: its state before, and the session after. */
export interface SessionChange {
  before: SessionState;
  session: ActivitySession;
  /** The name of the activity that the session links to after the change. */
  activityName: string | null;
}

/** What a change of link does to each activity and session. */
export interface LinkPreview {
  activities: ActivityMove[];
  sessions: SessionChange[];
}

/** List, preview and save a manual link. A null session removes the link. */
export interface LinkClient {
  choices: (garminId: number) => Promise<LinkChoices>;
  preview: (garminId: number, sessionId: number | null) => Promise<LinkPreview>;
  save: (garminId: number, sessionId: number | null) => Promise<LinkPreview>;
}

export class LinkError extends Error {
  override name = "LinkError";
}

function parseSession(item: unknown): ActivitySession {
  const session = parseActivitySession(item, LinkError);
  if (session === null) throw new LinkError(INVALID);
  return session;
}

function parseLinkChoice(item: unknown): LinkChoice {
  if (
    typeof item === "object" &&
    item !== null &&
    "session" in item &&
    "activity_name" in item &&
    isNullableString(item.activity_name)
  ) {
    return {
      session: parseSession(item.session),
      activityName: item.activity_name,
    };
  }
  throw new LinkError(INVALID);
}

export function parseLinkChoices(body: unknown): LinkChoices {
  if (
    typeof body === "object" &&
    body !== null &&
    "week_starts_on" in body &&
    typeof body.week_starts_on === "string" &&
    "current_session_id" in body &&
    isNumberOrNull(body.current_session_id) &&
    "sessions" in body &&
    Array.isArray(body.sessions)
  ) {
    return {
      weekStartsOn: body.week_starts_on,
      currentSessionId: body.current_session_id,
      sessions: body.sessions.map(parseLinkChoice),
    };
  }
  throw new LinkError(INVALID);
}

function parseActivityMove(item: unknown): ActivityMove {
  if (
    typeof item === "object" &&
    item !== null &&
    "garmin_id" in item &&
    typeof item.garmin_id === "number" &&
    "name" in item &&
    typeof item.name === "string" &&
    "session" in item
  ) {
    return {
      garminId: item.garmin_id,
      name: item.name,
      session: parseActivitySession(item.session, LinkError),
    };
  }
  throw new LinkError(INVALID);
}

function parseSessionChange(item: unknown): SessionChange {
  if (
    typeof item === "object" &&
    item !== null &&
    "before" in item &&
    isOneOf(SESSION_STATES, item.before) &&
    "session" in item &&
    "activity_name" in item &&
    isNullableString(item.activity_name)
  ) {
    return {
      before: item.before,
      session: parseSession(item.session),
      activityName: item.activity_name,
    };
  }
  throw new LinkError(INVALID);
}

export function parseLinkPreview(body: unknown): LinkPreview {
  if (
    typeof body === "object" &&
    body !== null &&
    "activities" in body &&
    Array.isArray(body.activities) &&
    "sessions" in body &&
    Array.isArray(body.sessions)
  ) {
    return {
      activities: body.activities.map(parseActivityMove),
      sessions: body.sessions.map(parseSessionChange),
    };
  }
  throw new LinkError(INVALID);
}

function linkPath(garminId: number): string {
  return `/api/activities/${String(garminId)}/link`;
}

export const linkClient: LinkClient = {
  choices: async (garminId) =>
    parseLinkChoices(await requestJson(linkPath(garminId), LinkError)),
  preview: async (garminId, sessionId) => {
    const query = sessionId === null ? "" : `?session_id=${String(sessionId)}`;
    return parseLinkPreview(
      await requestJson(`${linkPath(garminId)}/preview${query}`, LinkError),
    );
  },
  save: async (garminId, sessionId) =>
    parseLinkPreview(
      await requestJson(
        linkPath(garminId),
        LinkError,
        sendJson("PUT", { session_id: sessionId }),
      ),
    ),
};

export type DistanceUnit = "mi" | "km";
export type WeightUnit = "lb" | "kg";

export interface Units {
  distance: DistanceUnit;
  weight: WeightUnit;
}

export const WEEKDAYS = [
  "monday",
  "tuesday",
  "wednesday",
  "thursday",
  "friday",
  "saturday",
  "sunday",
] as const;

export type Weekday = (typeof WEEKDAYS)[number];

/** Your normal week. The long run may last up to `maxLongRunMin`, any other session `maxSessionMin`. */
export interface WeeklyTemplate {
  runDays: Weekday[];
  longRunDay: Weekday;
  liftingDays: Weekday[];
  maxSessionMin: number;
  maxLongRunMin: number;
  /** The runner's long run share, in place of the default; null keeps the default. */
  longRunShareMax: number | null;
  /** The runner's longest long run in meters; null sets none. */
  longRunMaxM: number | null;
}

/** An item of gear that the runner can select for the home gym. */
export interface Gear {
  key: string;
  name: string;
}

/** The home gym: the selected `gear` from the `catalog`, and the gear that the runner added. */
export interface HomeGym {
  catalog: Gear[];
  gear: string[];
  customGear: string[];
}

export const EXERCISE_GROUPS = ["legs", "core", "upper"] as const;

export type ExerciseGroup = (typeof EXERCISE_GROUPS)[number];

/** A suggested exercise. Each list in `needs` names gear of which one item is enough. */
export interface ExerciseChoice {
  key: string;
  name: string;
  group: ExerciseGroup;
  needs: string[][];
  approved: boolean;
}

/** The run distance of the week that starts on the Monday `start`, an ISO date. */
export interface BaselineWeek {
  start: string;
  meters: number;
}

/** The weekly volume and fitness at the start of a plan, in meters and seconds per kilometer. */
export interface BaselineValues {
  weeklyDistanceM: number;
  runsPerWeek: number;
  longestRunM: number;
  easyPaceSPerKm: number;
}

/** The proposed baseline. The easy pace is the median of `easyRuns` runs. */
export interface BaselineProposal extends BaselineValues {
  longestRunOn: string;
  easyRuns: number;
}

/** The values that the runner entered. Null keeps the proposed value. */
export type BaselineCorrections = {
  [Key in keyof BaselineValues]: number | null;
};

/** The chart weeks, this week last, and the proposal, which is null with under 4 weeks of runs. */
export interface Baseline {
  weeks: BaselineWeek[];
  historyWeeks: number;
  proposed: BaselineProposal | null;
  corrections: BaselineCorrections;
}

export interface SettingsClient {
  getUnits: () => Promise<Units>;
  saveUnits: (units: Units) => Promise<Units>;
  getWeeklyTemplate: () => Promise<WeeklyTemplate>;
  /**
   * Save the template. With an active event or maintenance plan, a replan from today starts.
   * Rejects with the reason when the template breaks a rule.
   */
  saveWeeklyTemplate: (template: WeeklyTemplate) => Promise<TemplateChange>;
  getHomeGym: () => Promise<HomeGym>;
  /** Rejects with the reason when added gear breaks a rule. */
  saveHomeGym: (homeGym: HomeGym) => Promise<HomeGym>;
  /** The exercises that the saved home gym gear allows. */
  getExercises: () => Promise<ExerciseChoice[]>;
  /** Approve these suggested exercises and remove the others. */
  saveApprovedExercises: (keys: string[]) => Promise<ExerciseChoice[]>;
  getBaseline: () => Promise<Baseline>;
  /** Rejects with the reason when a value is missing or out of range. */
  saveBaselineCorrections: (
    corrections: BaselineCorrections,
  ) => Promise<Baseline>;
  /** The length of the next recovery block. */
  getRecoveryLength: () => Promise<RecoveryLength>;
  saveRecoveryLength: (length: RecoveryLength) => Promise<RecoveryLength>;
  /** The first day of a week on the Records page. */
  getWeekStart: () => Promise<Weekday>;
  saveWeekStart: (day: Weekday) => Promise<Weekday>;
  /** The rest timer between sets of each exercise group. */
  getRestTimers: () => Promise<RestTimers>;
  saveRestTimers: (timers: RestTimers) => Promise<RestTimers>;
}

export class SettingsError extends Error {
  override name = "SettingsError";
}

function isWeekday(value: unknown): value is Weekday {
  return WEEKDAYS.some((day) => day === value);
}

function isWeekdays(value: unknown): value is Weekday[] {
  return Array.isArray(value) && value.every(isWeekday);
}

function parseUnits(body: unknown): Units {
  if (
    typeof body === "object" &&
    body !== null &&
    "distance" in body &&
    (body.distance === "mi" || body.distance === "km") &&
    "weight" in body &&
    (body.weight === "lb" || body.weight === "kg")
  ) {
    return { distance: body.distance, weight: body.weight };
  }
  throw new SettingsError(INVALID);
}

function parseWeeklyTemplate(body: unknown): WeeklyTemplate {
  if (
    typeof body === "object" &&
    body !== null &&
    "run_days" in body &&
    isWeekdays(body.run_days) &&
    "long_run_day" in body &&
    isWeekday(body.long_run_day) &&
    "lifting_days" in body &&
    isWeekdays(body.lifting_days) &&
    "max_session_min" in body &&
    typeof body.max_session_min === "number" &&
    "max_long_run_min" in body &&
    typeof body.max_long_run_min === "number" &&
    "long_run_share_max" in body &&
    isNumberOrNull(body.long_run_share_max) &&
    "long_run_max_m" in body &&
    isNumberOrNull(body.long_run_max_m)
  ) {
    return {
      runDays: body.run_days,
      longRunDay: body.long_run_day,
      liftingDays: body.lifting_days,
      maxSessionMin: body.max_session_min,
      maxLongRunMin: body.max_long_run_min,
      longRunShareMax: body.long_run_share_max,
      longRunMaxM: body.long_run_max_m,
    };
  }
  throw new SettingsError(INVALID);
}

function isStrings(value: unknown): value is string[] {
  return (
    Array.isArray(value) && value.every((item) => typeof item === "string")
  );
}

function parseGear(item: unknown): Gear {
  if (
    typeof item === "object" &&
    item !== null &&
    "key" in item &&
    typeof item.key === "string" &&
    "name" in item &&
    typeof item.name === "string"
  ) {
    return { key: item.key, name: item.name };
  }
  throw new SettingsError(INVALID);
}

function parseHomeGym(body: unknown): HomeGym {
  if (
    typeof body === "object" &&
    body !== null &&
    "catalog" in body &&
    Array.isArray(body.catalog) &&
    "gear" in body &&
    isStrings(body.gear) &&
    "custom_gear" in body &&
    isStrings(body.custom_gear)
  ) {
    return {
      catalog: body.catalog.map(parseGear),
      gear: body.gear,
      customGear: body.custom_gear,
    };
  }
  throw new SettingsError(INVALID);
}

function isExerciseGroup(value: unknown): value is ExerciseGroup {
  return EXERCISE_GROUPS.some((group) => group === value);
}

function parseExercise(item: unknown): ExerciseChoice {
  if (
    typeof item === "object" &&
    item !== null &&
    "key" in item &&
    typeof item.key === "string" &&
    "name" in item &&
    typeof item.name === "string" &&
    "group" in item &&
    isExerciseGroup(item.group) &&
    "needs" in item &&
    Array.isArray(item.needs) &&
    item.needs.every(isStrings) &&
    "approved" in item &&
    typeof item.approved === "boolean"
  ) {
    return {
      key: item.key,
      name: item.name,
      group: item.group,
      needs: item.needs,
      approved: item.approved,
    };
  }
  throw new SettingsError(INVALID);
}

function parseExercises(body: unknown): ExerciseChoice[] {
  if (
    typeof body === "object" &&
    body !== null &&
    "exercises" in body &&
    Array.isArray(body.exercises)
  ) {
    return body.exercises.map(parseExercise);
  }
  throw new SettingsError(INVALID);
}

function parseWeek(item: unknown): BaselineWeek {
  if (
    typeof item === "object" &&
    item !== null &&
    "start" in item &&
    typeof item.start === "string" &&
    "meters" in item &&
    typeof item.meters === "number"
  ) {
    return { start: item.start, meters: item.meters };
  }
  throw new SettingsError(INVALID);
}

function parseProposal(item: unknown): BaselineProposal | null {
  if (item === null) return null;
  if (
    typeof item === "object" &&
    "weekly_distance_m" in item &&
    typeof item.weekly_distance_m === "number" &&
    "runs_per_week" in item &&
    typeof item.runs_per_week === "number" &&
    "longest_run_m" in item &&
    typeof item.longest_run_m === "number" &&
    "easy_pace_s_per_km" in item &&
    typeof item.easy_pace_s_per_km === "number" &&
    "longest_run_on" in item &&
    typeof item.longest_run_on === "string" &&
    "easy_runs" in item &&
    typeof item.easy_runs === "number"
  ) {
    return {
      weeklyDistanceM: item.weekly_distance_m,
      runsPerWeek: item.runs_per_week,
      longestRunM: item.longest_run_m,
      easyPaceSPerKm: item.easy_pace_s_per_km,
      longestRunOn: item.longest_run_on,
      easyRuns: item.easy_runs,
    };
  }
  throw new SettingsError(INVALID);
}

function parseCorrections(item: unknown): BaselineCorrections {
  if (
    typeof item === "object" &&
    item !== null &&
    "weekly_distance_m" in item &&
    isNumberOrNull(item.weekly_distance_m) &&
    "runs_per_week" in item &&
    isNumberOrNull(item.runs_per_week) &&
    "longest_run_m" in item &&
    isNumberOrNull(item.longest_run_m) &&
    "easy_pace_s_per_km" in item &&
    isNumberOrNull(item.easy_pace_s_per_km)
  ) {
    return {
      weeklyDistanceM: item.weekly_distance_m,
      runsPerWeek: item.runs_per_week,
      longestRunM: item.longest_run_m,
      easyPaceSPerKm: item.easy_pace_s_per_km,
    };
  }
  throw new SettingsError(INVALID);
}

function parseBaseline(body: unknown): Baseline {
  if (
    typeof body === "object" &&
    body !== null &&
    "weeks" in body &&
    Array.isArray(body.weeks) &&
    "history_weeks" in body &&
    typeof body.history_weeks === "number" &&
    "proposed" in body &&
    "corrections" in body
  ) {
    return {
      weeks: body.weeks.map(parseWeek),
      historyWeeks: body.history_weeks,
      proposed: parseProposal(body.proposed),
      corrections: parseCorrections(body.corrections),
    };
  }
  throw new SettingsError(INVALID);
}

function putJson(body: unknown): RequestInit {
  return {
    method: "PUT",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  };
}

export const settingsClient: SettingsClient = {
  getUnits: async () =>
    parseUnits(await requestJson("/api/settings/units", SettingsError)),
  saveUnits: async (units) =>
    parseUnits(
      await requestJson("/api/settings/units", SettingsError, putJson(units)),
    ),
  getWeeklyTemplate: async () =>
    parseWeeklyTemplate(
      await requestJson("/api/settings/weekly-template", SettingsError),
    ),
  saveWeeklyTemplate: async (template) =>
    parseTemplateChange(
      await requestJson(
        "/api/settings/weekly-template",
        SettingsError,
        putJson({
          run_days: template.runDays,
          long_run_day: template.longRunDay,
          lifting_days: template.liftingDays,
          max_session_min: template.maxSessionMin,
          max_long_run_min: template.maxLongRunMin,
          long_run_share_max: template.longRunShareMax,
          long_run_max_m: template.longRunMaxM,
        }),
      ),
    ),
  getHomeGym: async () =>
    parseHomeGym(await requestJson("/api/settings/home-gym", SettingsError)),
  saveHomeGym: async (homeGym) =>
    parseHomeGym(
      await requestJson(
        "/api/settings/home-gym",
        SettingsError,
        putJson({ gear: homeGym.gear, custom_gear: homeGym.customGear }),
      ),
    ),
  getExercises: async () =>
    parseExercises(await requestJson("/api/settings/exercises", SettingsError)),
  saveApprovedExercises: async (keys) =>
    parseExercises(
      await requestJson(
        "/api/settings/exercises",
        SettingsError,
        putJson({ approved: keys }),
      ),
    ),
  getBaseline: async () =>
    parseBaseline(await requestJson("/api/settings/baseline", SettingsError)),
  saveBaselineCorrections: async (corrections) =>
    parseBaseline(
      await requestJson(
        "/api/settings/baseline",
        SettingsError,
        putJson({
          weekly_distance_m: corrections.weeklyDistanceM,
          runs_per_week: corrections.runsPerWeek,
          longest_run_m: corrections.longestRunM,
          easy_pace_s_per_km: corrections.easyPaceSPerKm,
        }),
      ),
    ),
  getRecoveryLength: async () =>
    parseRecoveryLength(
      await requestJson("/api/settings/recovery-length", SettingsError),
    ),
  saveRecoveryLength: async (length) =>
    parseRecoveryLength(
      await requestJson(
        "/api/settings/recovery-length",
        SettingsError,
        putJson({ length }),
      ),
    ),
  getWeekStart: async () =>
    parseWeekStart(
      await requestJson("/api/settings/week-start", SettingsError),
    ),
  saveWeekStart: async (day) =>
    parseWeekStart(
      await requestJson(
        "/api/settings/week-start",
        SettingsError,
        putJson({ day }),
      ),
    ),
  getRestTimers: async () =>
    parseRestTimers(
      await requestJson("/api/settings/rest-timers", SettingsError),
    ),
  saveRestTimers: async (timers) =>
    parseRestTimers(
      await requestJson(
        "/api/settings/rest-timers",
        SettingsError,
        putJson({
          legs_s: timers.legsS,
          core_s: timers.coreS,
          upper_s: timers.upperS,
        }),
      ),
    ),
};

export const PACE_ZONE_NAMES = [
  "easy",
  "threshold",
  "interval",
  "repetition",
] as const;

export type PaceZoneName = (typeof PACE_ZONE_NAMES)[number];

/** The heart rate zones that a pace zone aims at. A null bpm has no bound on that side. */
export interface HeartRateTarget {
  lowZone: number;
  highZone: number;
  lowBpm: number | null;
  highBpm: number | null;
}

export interface PaceZone {
  name: PaceZoneName;
  slowSPerKm: number;
  fastSPerKm: number;
  /** None for repetition, or before Garmin gives the heart rate zones. */
  heartRate?: HeartRateTarget | null;
}

/** A race or time trial that the runner logged. */
export interface Result {
  name: string;
  distanceM: number;
  durationS: number;
  /** The ISO date (YYYY-MM-DD) of the run. */
  runOn: string;
  garminId: number | null;
}

/** The pace zones from the most recent result, easy first. */
export interface PaceZones {
  result: Result;
  zones: PaceZone[];
}

/** A result to log: a Garmin run, or a distance, time, date and name by hand. */
export type ResultEntry =
  | { garminId: number }
  | { distanceM: number; durationS: number; runOn: string; name: string };

export interface PaceZonesClient {
  /** The pace zones, or null before the first result. */
  get: () => Promise<PaceZones | null>;
  /** The pace zones as they would be after a log. Saves nothing. */
  preview: (entry: ResultEntry) => Promise<PaceZones>;
  /** Rejects with the reason when the result breaks a rule. */
  log: (entry: ResultEntry) => Promise<PaceZones>;
}

export class PaceZonesError extends Error {
  override name = "PaceZonesError";
}

function isPaceZoneName(value: unknown): value is PaceZoneName {
  return PACE_ZONE_NAMES.some((name) => name === value);
}

function parseHeartRateTarget(
  item: unknown,
  Failure: new (message: string) => Error,
): HeartRateTarget | null {
  if (item === null || item === undefined) return null;
  if (
    typeof item === "object" &&
    "low_zone" in item &&
    typeof item.low_zone === "number" &&
    "high_zone" in item &&
    typeof item.high_zone === "number" &&
    "low_bpm" in item &&
    isNumberOrNull(item.low_bpm) &&
    "high_bpm" in item &&
    isNumberOrNull(item.high_bpm)
  ) {
    return {
      lowZone: item.low_zone,
      highZone: item.high_zone,
      lowBpm: item.low_bpm,
      highBpm: item.high_bpm,
    };
  }
  throw new Failure(INVALID);
}

function parsePaceZone(
  item: unknown,
  Failure: new (message: string) => Error = PaceZonesError,
): PaceZone {
  if (
    typeof item === "object" &&
    item !== null &&
    "name" in item &&
    isPaceZoneName(item.name) &&
    "slow_s_per_km" in item &&
    typeof item.slow_s_per_km === "number" &&
    "fast_s_per_km" in item &&
    typeof item.fast_s_per_km === "number"
  ) {
    return {
      name: item.name,
      slowSPerKm: item.slow_s_per_km,
      fastSPerKm: item.fast_s_per_km,
      heartRate: parseHeartRateTarget(
        "heart_rate" in item ? item.heart_rate : null,
        Failure,
      ),
    };
  }
  throw new Failure(INVALID);
}

function parseResult(item: unknown): Result {
  if (
    typeof item === "object" &&
    item !== null &&
    "name" in item &&
    typeof item.name === "string" &&
    "distance_m" in item &&
    typeof item.distance_m === "number" &&
    "duration_s" in item &&
    typeof item.duration_s === "number" &&
    "run_on" in item &&
    typeof item.run_on === "string" &&
    "garmin_id" in item &&
    isNumberOrNull(item.garmin_id)
  ) {
    return {
      name: item.name,
      distanceM: item.distance_m,
      durationS: item.duration_s,
      runOn: item.run_on,
      garminId: item.garmin_id,
    };
  }
  throw new PaceZonesError(INVALID);
}

function parsePaceZones(body: unknown): PaceZones {
  if (
    typeof body === "object" &&
    body !== null &&
    "result" in body &&
    "zones" in body &&
    Array.isArray(body.zones)
  ) {
    return {
      result: parseResult(body.result),
      zones: body.zones.map((zone) => parsePaceZone(zone)),
    };
  }
  throw new PaceZonesError(INVALID);
}

function postResult(entry: ResultEntry): RequestInit {
  const body =
    "garminId" in entry
      ? { garmin_id: entry.garminId }
      : {
          distance_m: entry.distanceM,
          duration_s: entry.durationS,
          run_on: entry.runOn,
          name: entry.name,
        };
  return {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  };
}

export const paceZonesClient: PaceZonesClient = {
  get: async () => {
    const body = await requestJson("/api/pace-zones", PaceZonesError);
    return body === null ? null : parsePaceZones(body);
  },
  preview: async (entry) =>
    parsePaceZones(
      await requestJson(
        "/api/pace-zones/preview",
        PaceZonesError,
        postResult(entry),
      ),
    ),
  log: async (entry) =>
    parsePaceZones(
      await requestJson("/api/results", PaceZonesError, postResult(entry)),
    ),
};

/** The predicted range of an event in whole seconds, from the most recent result. */
export interface Prediction {
  method: string;
  distanceM: number;
  /** The centre of the range. */
  timeS: number;
  fastS: number;
  slowS: number;
  /** A round goal time in the range. */
  goalS: number;
  result: Result;
  longestRunM: number;
}

export interface PredictionsClient {
  /** The predicted range for an event distance, or null with no result or no baseline. */
  get: (distanceM: number) => Promise<Prediction | null>;
}

export class PredictionError extends Error {
  override name = "PredictionError";
}

function parsePrediction(body: unknown): Prediction | null {
  if (body === null) return null;
  if (
    typeof body === "object" &&
    "method" in body &&
    typeof body.method === "string" &&
    "distance_m" in body &&
    typeof body.distance_m === "number" &&
    "time_s" in body &&
    typeof body.time_s === "number" &&
    "fast_s" in body &&
    Number.isInteger(body.fast_s) &&
    "slow_s" in body &&
    Number.isInteger(body.slow_s) &&
    "goal_s" in body &&
    Number.isInteger(body.goal_s) &&
    "result" in body &&
    "longest_run_m" in body &&
    typeof body.longest_run_m === "number"
  ) {
    return {
      method: body.method,
      distanceM: body.distance_m,
      timeS: body.time_s,
      fastS: Number(body.fast_s),
      slowS: Number(body.slow_s),
      goalS: Number(body.goal_s),
      result: parseResult(body.result),
      longestRunM: body.longest_run_m,
    };
  }
  throw new PredictionError(INVALID);
}

export const predictionsClient: PredictionsClient = {
  get: async (distanceM) =>
    parsePrediction(
      await requestJson(
        `/api/predictions?distance_m=${String(distanceM)}`,
        PredictionError,
      ),
    ),
};

/** The login of the Claude CLI on the host, and the calls to Claude in the last 7 days. */
export interface ClaudeStatus {
  loggedIn: boolean;
  /** How the CLI logged in, e.g. "claude.ai", or null. */
  method: string | null;
  /** The ISO time at which the login expires, or null. */
  expiresAt: string | null;
  calls7Days: number;
}

export interface ClaudeClient {
  get: () => Promise<ClaudeStatus>;
}

export class ClaudeError extends Error {
  override name = "ClaudeError";
}

function parseClaudeStatus(body: unknown): ClaudeStatus {
  if (
    typeof body === "object" &&
    body !== null &&
    "logged_in" in body &&
    typeof body.logged_in === "boolean" &&
    "method" in body &&
    isNullableString(body.method) &&
    "expires_at" in body &&
    isNullableString(body.expires_at) &&
    "calls_7_days" in body &&
    typeof body.calls_7_days === "number"
  ) {
    return {
      loggedIn: body.logged_in,
      method: body.method,
      expiresAt: body.expires_at,
      calls7Days: body.calls_7_days,
    };
  }
  throw new ClaudeError(INVALID);
}

export const claudeClient: ClaudeClient = {
  get: async () =>
    parseClaudeStatus(await requestJson("/api/claude", ClaudeError)),
};

export const ADJUSTMENT_STATUSES = [
  "running",
  "applied",
  "failed",
  "skipped",
  "waiting",
  "approved",
  "rejected",
  "undone",
  "cancelled",
  "proposed",
] as const;
export type AdjustmentStatus = (typeof ADJUSTMENT_STATUSES)[number];

export const TRIGGER_KINDS = [
  "missed",
  "partial",
  "pace",
  "heart_rate",
  "weekly_review",
  "request",
  "hand_move",
  "disruption",
  "niggle",
  "health",
] as const;
export type TriggerKind = (typeof TRIGGER_KINDS)[number];

const ADJUSTMENT_KINDS = ["minor", "major"] as const;
export type AdjustmentKind = (typeof ADJUSTMENT_KINDS)[number];

/** A session before and after an adjustment; null stays free for an added or removed one. */
export interface AdjustmentChange {
  before: ActivitySession | null;
  after: ActivitySession | null;
}

/** The pace of a run against its zone, in s/km: the "average", or the "reps" together. */
export interface PaceFacts {
  basis: "average" | "reps";
  zone: PaceZoneName;
  paceSPerKm: number;
  offSPerKm: number;
  direction: "in_zone" | "fast" | "slow";
  limitSPerKm: number;
  fired: boolean;
}

/** The average heart rate of a run against the top of heart rate zone 3. */
export interface HeartRateFacts {
  averageBpm: number;
  ceilingBpm: number;
  overBpm: number;
  limitBpm: number;
  fired: boolean;
}

/** What a trigger measured, in meters and s/km. */
export interface TriggerFacts {
  plannedM: number;
  doneM: number | null;
  pace: PaceFacts | null;
  heartRate: HeartRateFacts | null;
  /** The sessions of the week that a weekly review scored, and the completed ones. */
  sessions: number | null;
  completed: number | null;
}

/** One row of the adjustment log. `kind` is null with no result; `failures` lists failed tries. */
export interface Adjustment {
  id: number;
  /** The UTC time, with an offset. */
  at: string;
  kind: AdjustmentKind | null;
  trigger: TriggerKind;
  /** The ISO date of the trigger's session, or null. */
  triggerOn: string | null;
  triggerRunType: RunType | null;
  facts: TriggerFacts | null;
  status: AdjustmentStatus;
  reason: string;
  /** The calls to Claude. */
  tries: number;
  sessionsChanged: number;
  changes: AdjustmentChange[];
  failures: BuildTry[];
  /** The skeleton weeks that a major adjustment changes. */
  weeks: WeekChange[];
  /** The rules that make it major. */
  rules: MajorRule[];
  /** The runner's note that it answers, after `followsId` was rejected. */
  note: string | null;
  followsId: number | null;
  /** The note that the runner sent with its reject. */
  rejectNote: string | null;
  /** The ISO date on which a waiting proposal expires: its first changed day. */
  expiresOn: string | null;
  /** The adjustment that this undo row puts back, or null on any other row. */
  undoesId: number | null;
  /** Whether the runner can undo it now: only the log sets it, on a row of the active plan. */
  undoable: boolean;
  /** The disruption of a disruption row, while it exists, or null. */
  disruption: DisruptionSummary | null;
}

/** The limits of the triggers. A pace limit is in s/km. */
export interface TriggerLimits {
  /** Claude proposes the weeks near a disruption of this many days or more, */
  disruptionProposalMinDays: number;
  /** this many weeks each side of it. */
  disruptionNearbyWeeks: number;
  /** A health signal off its normal range this many days in a row causes a suggestion. */
  suggestionDays: number;
  /** The share of its distance that a suggested hard session keeps, when it is not easy. */
  suggestionShorterShare: number;
}

/** The last 100 adjustments, newest first, the calls to Claude in the last 7 days, the limits,
 * and whether the job checks for health suggestions. */
export interface AdjustmentLog {
  adjustments: Adjustment[];
  calls7Days: number;
  limits: TriggerLimits;
  jobOn: boolean;
}

export type AdjustmentsClient = () => Promise<AdjustmentLog>;

export class AdjustmentsError extends Error {
  override name = "AdjustmentsError";
}

function parsePaceFacts(item: unknown): PaceFacts | null {
  if (item === null) return null;
  if (
    typeof item === "object" &&
    "basis" in item &&
    (item.basis === "average" || item.basis === "reps") &&
    "zone" in item &&
    isPaceZoneName(item.zone) &&
    "pace_s_per_km" in item &&
    typeof item.pace_s_per_km === "number" &&
    "off_s_per_km" in item &&
    typeof item.off_s_per_km === "number" &&
    "direction" in item &&
    isOneOf(["in_zone", "fast", "slow"] as const, item.direction) &&
    "limit_s_per_km" in item &&
    typeof item.limit_s_per_km === "number" &&
    "fired" in item &&
    typeof item.fired === "boolean"
  ) {
    return {
      basis: item.basis,
      zone: item.zone,
      paceSPerKm: item.pace_s_per_km,
      offSPerKm: item.off_s_per_km,
      direction: item.direction,
      limitSPerKm: item.limit_s_per_km,
      fired: item.fired,
    };
  }
  throw new AdjustmentsError(INVALID);
}

function parseHeartRateFacts(item: unknown): HeartRateFacts | null {
  if (item === null) return null;
  if (
    typeof item === "object" &&
    "average_bpm" in item &&
    typeof item.average_bpm === "number" &&
    "ceiling_bpm" in item &&
    typeof item.ceiling_bpm === "number" &&
    "over_bpm" in item &&
    typeof item.over_bpm === "number" &&
    "limit_bpm" in item &&
    typeof item.limit_bpm === "number" &&
    "fired" in item &&
    typeof item.fired === "boolean"
  ) {
    return {
      averageBpm: item.average_bpm,
      ceilingBpm: item.ceiling_bpm,
      overBpm: item.over_bpm,
      limitBpm: item.limit_bpm,
      fired: item.fired,
    };
  }
  throw new AdjustmentsError(INVALID);
}

function parseTriggerFacts(item: unknown): TriggerFacts | null {
  if (item === null) return null;
  if (
    typeof item === "object" &&
    "planned_m" in item &&
    typeof item.planned_m === "number" &&
    "done_m" in item &&
    isNumberOrNull(item.done_m) &&
    "pace" in item &&
    "heart_rate" in item &&
    "sessions" in item &&
    isNumberOrNull(item.sessions) &&
    "completed" in item &&
    isNumberOrNull(item.completed)
  ) {
    return {
      plannedM: item.planned_m,
      doneM: item.done_m,
      pace: parsePaceFacts(item.pace),
      heartRate: parseHeartRateFacts(item.heart_rate),
      sessions: item.sessions,
      completed: item.completed,
    };
  }
  throw new AdjustmentsError(INVALID);
}

function parseAdjustmentChange(item: unknown): AdjustmentChange {
  if (
    typeof item === "object" &&
    item !== null &&
    "before" in item &&
    "after" in item
  ) {
    return {
      before: parseActivitySession(item.before, AdjustmentsError),
      after: parseActivitySession(item.after, AdjustmentsError),
    };
  }
  throw new AdjustmentsError(INVALID);
}

/** The failed tries, with a bad body as an `AdjustmentsError`. */
function parseFailedTries(items: unknown[]): BuildTry[] {
  try {
    return items.map(parseBuildTry);
  } catch {
    throw new AdjustmentsError(INVALID);
  }
}

function parseAdjustment(item: unknown): Adjustment {
  if (
    typeof item === "object" &&
    item !== null &&
    "id" in item &&
    typeof item.id === "number" &&
    "at" in item &&
    typeof item.at === "string" &&
    "kind" in item &&
    (item.kind === null || isOneOf(ADJUSTMENT_KINDS, item.kind)) &&
    "trigger" in item &&
    isOneOf(TRIGGER_KINDS, item.trigger) &&
    "trigger_on" in item &&
    isNullableString(item.trigger_on) &&
    "trigger_run_type" in item &&
    (item.trigger_run_type === null ||
      isOneOf(RUN_TYPES, item.trigger_run_type)) &&
    "facts" in item &&
    "status" in item &&
    isOneOf(ADJUSTMENT_STATUSES, item.status) &&
    "reason" in item &&
    typeof item.reason === "string" &&
    "tries" in item &&
    typeof item.tries === "number" &&
    "sessions_changed" in item &&
    typeof item.sessions_changed === "number" &&
    "changes" in item &&
    Array.isArray(item.changes) &&
    "failures" in item &&
    Array.isArray(item.failures) &&
    "weeks" in item &&
    Array.isArray(item.weeks) &&
    "rules" in item &&
    Array.isArray(item.rules) &&
    item.rules.every((rule) => isOneOf(MAJOR_RULES, rule)) &&
    "note" in item &&
    isNullableString(item.note) &&
    "follows_id" in item &&
    isNumberOrNull(item.follows_id) &&
    "reject_note" in item &&
    isNullableString(item.reject_note) &&
    "expires_on" in item &&
    isNullableString(item.expires_on) &&
    "undoes_id" in item &&
    isNumberOrNull(item.undoes_id) &&
    "undoable" in item &&
    typeof item.undoable === "boolean" &&
    "disruption" in item
  ) {
    return {
      id: item.id,
      at: item.at,
      kind: item.kind,
      trigger: item.trigger,
      triggerOn: item.trigger_on,
      triggerRunType: item.trigger_run_type,
      facts: parseTriggerFacts(item.facts),
      status: item.status,
      reason: item.reason,
      tries: item.tries,
      sessionsChanged: item.sessions_changed,
      changes: item.changes.map(parseAdjustmentChange),
      failures: parseFailedTries(item.failures),
      weeks: item.weeks.map(parseWeekChange),
      rules: item.rules,
      note: item.note,
      followsId: item.follows_id,
      rejectNote: item.reject_note,
      expiresOn: item.expires_on,
      undoesId: item.undoes_id,
      undoable: item.undoable,
      disruption:
        item.disruption === null
          ? null
          : parseDisruptionSummary(item.disruption, AdjustmentsError),
    };
  }
  throw new AdjustmentsError(INVALID);
}

function parseTriggerLimits(item: unknown): TriggerLimits {
  if (
    typeof item === "object" &&
    item !== null &&
    "disruption_proposal_min_days" in item &&
    typeof item.disruption_proposal_min_days === "number" &&
    "disruption_nearby_weeks" in item &&
    typeof item.disruption_nearby_weeks === "number" &&
    "suggestion_days" in item &&
    typeof item.suggestion_days === "number" &&
    "suggestion_shorter_share" in item &&
    typeof item.suggestion_shorter_share === "number"
  ) {
    return {
      disruptionProposalMinDays: item.disruption_proposal_min_days,
      disruptionNearbyWeeks: item.disruption_nearby_weeks,
      suggestionDays: item.suggestion_days,
      suggestionShorterShare: item.suggestion_shorter_share,
    };
  }
  throw new AdjustmentsError(INVALID);
}

/** The adjustment log. A bad body throws `AdjustmentsError`. */
export function parseAdjustmentLog(body: unknown): AdjustmentLog {
  if (
    typeof body === "object" &&
    body !== null &&
    "adjustments" in body &&
    Array.isArray(body.adjustments) &&
    "calls_7_days" in body &&
    typeof body.calls_7_days === "number" &&
    "limits" in body &&
    "job_on" in body &&
    typeof body.job_on === "boolean"
  ) {
    return {
      adjustments: body.adjustments.map(parseAdjustment),
      calls7Days: body.calls_7_days,
      limits: parseTriggerLimits(body.limits),
      jobOn: body.job_on,
    };
  }
  throw new AdjustmentsError(INVALID);
}

export async function fetchAdjustments(): Promise<AdjustmentLog> {
  return parseAdjustmentLog(
    await requestJson("/api/adjustments", AdjustmentsError),
  );
}

/** The rules that make an adjustment major: weekly volume, the long run progression, the goal. */
export const MAJOR_RULES = ["volume", "long_run", "goal"] as const;
export type MajorRule = (typeof MAJOR_RULES)[number];

/** A skeleton week before and after an adjustment, in meters. */
export interface WeekChange {
  number: number;
  volumeBeforeM: number;
  volumeAfterM: number;
  longRunBeforeM: number;
  longRunAfterM: number;
}

function parseWeekChange(item: unknown): WeekChange {
  if (
    typeof item === "object" &&
    item !== null &&
    "number" in item &&
    typeof item.number === "number" &&
    "volume_before_m" in item &&
    typeof item.volume_before_m === "number" &&
    "volume_after_m" in item &&
    typeof item.volume_after_m === "number" &&
    "long_run_before_m" in item &&
    typeof item.long_run_before_m === "number" &&
    "long_run_after_m" in item &&
    typeof item.long_run_after_m === "number"
  ) {
    return {
      number: item.number,
      volumeBeforeM: item.volume_before_m,
      volumeAfterM: item.volume_after_m,
      longRunBeforeM: item.long_run_before_m,
      longRunAfterM: item.long_run_after_m,
    };
  }
  throw new AdjustmentsError(INVALID);
}

/** The rejected proposal, and the id of the new one that its note started, or null. */
export interface RejectOutcome {
  rejected: Adjustment;
  followUpId: number | null;
}

/** The proposals that wait for approval, and the runner's decisions on them. */
export interface WaitingClient {
  list: () => Promise<Adjustment[]>;
  approve: (id: number) => Promise<Adjustment>;
  reject: (id: number, note: string | null) => Promise<RejectOutcome>;
  /** Undo an applied or approved adjustment, and read the undo row. */
  undo: (id: number) => Promise<Adjustment>;
  /** The status of one adjustment in the log, or null when the log has none with the id. */
  status: (id: number) => Promise<AdjustmentStatus | null>;
  /** Ask for an adjustment in plain text. It gives the id of the request's adjustment, which
   * runs in the background, and throws `DecisionError` with the sentence when refused. */
  ask: (text: string) => Promise<number>;
  /** One adjustment: poll a running request with it. */
  get: (id: number) => Promise<Adjustment>;
  /** Cancel a running request, and give it cancelled. It throws as `ask`. */
  cancel: (id: number) => Promise<Adjustment>;
}

/** A refused approve, reject or undo. The message is the backend's sentence. */
export class DecisionError extends Error {
  override name = "DecisionError";
}

/** The waiting proposals, oldest first. A row that does not wait throws `AdjustmentsError`. */
function parseWaiting(body: unknown): Adjustment[] {
  if (
    typeof body === "object" &&
    body !== null &&
    "adjustments" in body &&
    Array.isArray(body.adjustments)
  ) {
    const waiting = body.adjustments.map(parseAdjustment);
    if (waiting.every((a) => a.status === "waiting" && a.expiresOn !== null)) {
      return waiting;
    }
  }
  throw new AdjustmentsError(INVALID);
}

function parseRejectOutcome(body: unknown): RejectOutcome {
  if (
    typeof body === "object" &&
    body !== null &&
    "rejected" in body &&
    "follow_up_id" in body &&
    isNumberOrNull(body.follow_up_id)
  ) {
    return {
      rejected: parseAdjustment(body.rejected),
      followUpId: body.follow_up_id,
    };
  }
  throw new AdjustmentsError(INVALID);
}

function parseAskResponse(body: unknown): number {
  if (
    typeof body === "object" &&
    body !== null &&
    "id" in body &&
    typeof body.id === "number"
  ) {
    return body.id;
  }
  throw new AdjustmentsError(INVALID);
}

function decide(
  id: number,
  decision: "approve" | "reject" | "undo" | "cancel",
): string {
  return `/api/adjustments/${String(id)}/${decision}`;
}

export const waitingClient: WaitingClient = {
  list: async () =>
    parseWaiting(
      await requestJson("/api/adjustments/waiting", AdjustmentsError),
    ),
  approve: async (id) =>
    parseAdjustment(
      await requestJson(decide(id, "approve"), DecisionError, {
        method: "POST",
      }),
    ),
  reject: async (id, note) =>
    parseRejectOutcome(
      await requestJson(
        decide(id, "reject"),
        DecisionError,
        sendJson("POST", { note }),
      ),
    ),
  undo: async (id) =>
    parseAdjustment(
      await requestJson(decide(id, "undo"), DecisionError, {
        method: "POST",
      }),
    ),
  status: async (id) =>
    (await fetchAdjustments()).adjustments.find((a) => a.id === id)?.status ??
    null,
  ask: async (text) =>
    parseAskResponse(
      await requestJson(
        "/api/adjustments/requests",
        DecisionError,
        sendJson("POST", { text }),
      ),
    ),
  get: async (id) =>
    parseAdjustment(
      await requestJson(`/api/adjustments/${String(id)}`, AdjustmentsError),
    ),
  cancel: async (id) =>
    parseAdjustment(
      await requestJson(decide(id, "cancel"), DecisionError, {
        method: "POST",
      }),
    ),
};

/** The time of the next weekly review, and whether the review waits for the new plan. */
export interface WeeklyReview {
  /** A UTC time, or null when no review will run. */
  nextAt: string | null;
  waitingForPlan: boolean;
}

export type WeeklyReviewClient = () => Promise<WeeklyReview>;

export class WeeklyReviewError extends Error {
  override name = "WeeklyReviewError";
}

/** The next weekly review. A bad body throws `WeeklyReviewError`. */
export function parseWeeklyReview(body: unknown): WeeklyReview {
  if (
    typeof body === "object" &&
    body !== null &&
    "next_at" in body &&
    (typeof body.next_at === "string" || body.next_at === null) &&
    "waiting_for_plan" in body &&
    typeof body.waiting_for_plan === "boolean"
  ) {
    return { nextAt: body.next_at, waitingForPlan: body.waiting_for_plan };
  }
  throw new WeeklyReviewError(INVALID);
}

export async function fetchWeeklyReview(): Promise<WeeklyReview> {
  return parseWeeklyReview(
    await requestJson("/api/weekly-review", WeeklyReviewError),
  );
}

/** A reference to an adjustment: its id, status and kind. */
export interface AdjustmentRef {
  id: number;
  status: AdjustmentStatus;
  kind: AdjustmentKind | null;
}

function parseAdjustmentRef(item: unknown): AdjustmentRef | null {
  if (item === null) return null;
  if (
    typeof item === "object" &&
    "id" in item &&
    typeof item.id === "number" &&
    "status" in item &&
    isOneOf(ADJUSTMENT_STATUSES, item.status) &&
    "kind" in item &&
    (item.kind === null || isOneOf(ADJUSTMENT_KINDS, item.kind))
  ) {
    return { id: item.id, status: item.status, kind: item.kind };
  }
  throw new AdjustmentsError(INVALID);
}

/** A race with a distance, a date and a goal time. */
export interface GoalEvent {
  name: string;
  distanceM: number;
  /** The ISO date (YYYY-MM-DD) of the race. */
  runOn: string;
  goalS: number;
}

/** A tune-up race of a goal event: a fixed session of the event plan on its date. */
export interface TuneUpRace {
  name: string;
  distanceM: number;
  /** The ISO date (YYYY-MM-DD) of the race. */
  runOn: string;
}

/** The goal event of a plan or a build, with its tune-up races in date order. */
export type PlanEvent = GoalEvent & { tuneUps: TuneUpRace[] };

const PHASES = ["base", "build", "peak", "taper"] as const;

export type Phase = (typeof PHASES)[number];

export const RUN_TYPES = [
  "easy",
  "long",
  "threshold",
  "interval",
  "repetition",
  "race",
] as const;

export type RunType = (typeof RUN_TYPES)[number];

const PLAN_KINDS = ["event", "maintenance", "recovery"] as const;

/**
 * An event plan ends at a goal event; a maintenance plan holds a weekly volume target; a
 * recovery block holds the easy weeks after a goal event.
 */
export type PlanKind = (typeof PLAN_KINDS)[number];

const PLAN_STATES = ["pending", "active", "replaced", "rejected"] as const;

export type PlanState = (typeof PLAN_STATES)[number];

/** One week of the skeleton. Distances in meters. */
export interface SkeletonWeek {
  number: number;
  /** The ISO date (YYYY-MM-DD) of the week's Monday. */
  startsOn: string;
  phase: Phase;
  volumeM: number;
  longRunM: number;
  /** The lifting load: the sets of the lifting sessions of the week. */
  liftSets: number;
}

export const SESSION_STATES = [
  "planned",
  "completed",
  "partial",
  "missed",
  "skipped",
] as const;

/** A hand mark or a link completes a session. Partial: the linked run is well short of the plan. */
export type SessionState = (typeof SESSION_STATES)[number];

/** The activity linked to a session. A strength activity has no distance. */
export interface SessionActivity {
  garminId: number;
  name: string;
  distanceM: number | null;
  durationS: number;
}

const STEP_KINDS = ["warmup", "work", "cooldown"] as const;
export type StepKind = (typeof STEP_KINDS)[number];

/**
 * One step of a hard session. A work step runs `reps` times, with `recoveryM` of easy running
 * between the reps. Code sets its pace zone: the session's for work, easy for the rest.
 */
export interface RunStep {
  kind: StepKind;
  distanceM: number;
  reps: number;
  recoveryM: number;
  paceZone: PaceZoneName;
}

/** What a run is: its type, distance, pace zone, description and steps. */
export interface OriginalRun {
  runType: RunType;
  distanceM: number;
  paceZone: PaceZoneName;
  description: string;
  /** The steps of a hard session, in order; none for any other run. */
  steps: RunStep[];
}

/** A run session of the detail window. Its paces come from the pace zones. */
export interface RunSession extends OriginalRun {
  id: number | null;
  /** The ISO date (YYYY-MM-DD) of the run. */
  on: string;
  state: SessionState;
  /** The activity linked to the session; null with no link. */
  activity: SessionActivity | null;
  /** The run from before a disruption made it short and easy; null with none. */
  original: OriginalRun | null;
  /** The ISO date that a carried run comes from; null for any other run. */
  carriedFrom: string | null;
}

/** One exercise of a lifting session. The repetitions of a timed exercise are seconds. */
export interface LiftExercise {
  /** The catalog key of the exercise. */
  exercise: string;
  name: string;
  group: ExerciseGroup;
  timed: boolean;
  sets: number;
  reps: number;
  /** Kilograms per dumbbell, kettlebell or bar; 0 is body weight. */
  loadKg: number;
  /** The rest timer between sets, in seconds. */
  restS: number;
}

export const EQUIPMENT_PROFILES = ["home", "gym"] as const;

/** Home gym: the gear of the home gym. Gym: every gear in the catalog. */
export type EquipmentProfile = (typeof EQUIPMENT_PROFILES)[number];

/** A lifting session of the detail window, with its exercises in order. */
export interface LiftingSession {
  id: number | null;
  /** The ISO date (YYYY-MM-DD) of the session. */
  on: string;
  description: string;
  minutes: number;
  groups: ExerciseGroup[];
  heavyLegs: boolean;
  state: SessionState;
  profile: EquipmentProfile;
  /** The UTC time of the hand mark, with an offset; null with no hand mark. */
  markedAt: string | null;
  /** The minutes of the hand mark; null with no hand mark. */
  markedMin: number | null;
  exercises: LiftExercise[];
  /** The activity linked to the session; null with no link. */
  activity: SessionActivity | null;
  /** The Hevy id of the Hevy workout linked to the session; null with no link. */
  hevyWorkoutId: string | null;
}

export interface Plan {
  id: number;
  kind: PlanKind;
  state: PlanState;
  /** The goal event of an event plan; null in a maintenance plan. */
  event: PlanEvent | null;
  /** The weekly volume target of a maintenance plan, in meters; null in an event plan. */
  weeklyTargetM: number | null;
  /** The ISO date (YYYY-MM-DD) of the plan's first Monday. */
  startsOn: string;
  baselineWeeklyM: number;
  weeks: SkeletonWeek[];
  sessions: RunSession[];
  lifts: LiftingSession[];
  /** UTC times with no offset. */
  createdAt: string;
  approvedAt: string | null;
  /** The mobility sessions; only a recovery block has any. */
  mobility: MobilitySession[];
  /** The last week with full sessions: weeks 1 to it are the detail window. */
  detailThrough: number;
  /** The key and the name of the plan type that the plan follows, if one. */
  planType: string | null;
  planTypeName: string | null;
}

/** The active plan, and the new plan that waits for approval. */
export interface Plans {
  active: Plan | null;
  pending: Plan | null;
}

/** The taper weeks of an event up to `maxDistanceM`, the event week included. */
export interface TaperWeeks {
  maxDistanceM: number;
  weeks: number;
}

/** The values of the guardrails. Shares are fractions: 0.1 is 10%. */
export interface GuardrailLimits {
  weeklyIncreaseMax: number;
  /** The runner's long run share, or the default. */
  longRunShareMax: number;
  /** The runner's longest long run in meters, or null for none. */
  longRunMaxM: number | null;
  maxHardDaysInARow: number;
  /** The days before a tune-up race with no hard session. */
  tuneUpEasyDays: number;
  taperWeeks: TaperWeeks[];
  taperWeekMax: number;
  reducedRunMaxMin: number;
  /** The loaded legs sets that make a lifting session heavy legs. */
  heavyLegSets: number;
  /**
   * The most lifting load of a peak or taper week, as a share of the lowest build week with
   * lifting.
   */
  liftingDropMax: number;
  minutesPerSet: number;
  /** How far a maintenance week may be from its aim. */
  weeklyTargetMatch: number;
  /** The most volume of the light quality session, as a share of its week. */
  lightQualityShareMax: number;
  /** The lifting sessions of each maintenance week. */
  maintenanceLifts: number;
  /** The least volume of week 1 of an event plan, as a share of the baseline weekly volume. */
  startVolumeMin: number;
  /** After sick, the ramp days hold easy runs only, at most this share of the week before. */
  sickRampDays: number;
  sickRampShare: number;
  /** From this niggle severity, no hard session and each run at most `niggleSevereRunMaxMin`. */
  niggleHardSeverity: number;
  niggleLongRunMaxMin: number;
  niggleSevereRunMaxMin: number;
}

const FITNESS_SOURCES = ["runs", "baseline"] as const;

/** Where current fitness comes from: the last 4 full weeks of runs, or the baseline. */
export type FitnessSource = (typeof FITNESS_SOURCES)[number];

/** The weekly volume and longest run in meters, and the threshold pace in seconds per km. */
export interface CurrentFitness {
  weeklyDistanceM: number;
  longestRunM: number;
  thresholdSPerKm: number;
  source: FitnessSource;
}

const REBUILD_OUTCOMES = [
  "started",
  "unchanged",
  "no_maintenance_plan",
  "no_plan",
  "recovery",
  "plan_pending",
  "build_running",
] as const;

/**
 * What a change of the weekly volume target or the weekly template did. `started`: a rebuild,
 * or a replan from today, began.
 */
export type RebuildOutcome = (typeof REBUILD_OUTCOMES)[number];

/** A saved weekly template, and the build of the replan from today, when one started. */
export interface TemplateChange {
  template: WeeklyTemplate;
  rebuild: RebuildOutcome;
  build: PlanBuild | null;
}

function parseTemplateChange(body: unknown): TemplateChange {
  if (
    typeof body === "object" &&
    body !== null &&
    "template" in body &&
    "rebuild" in body &&
    isOneOf(REBUILD_OUTCOMES, body.rebuild) &&
    "build" in body
  ) {
    return {
      template: parseWeeklyTemplate(body.template),
      rebuild: body.rebuild,
      build: parsePlanBuild(body.build),
    };
  }
  throw new SettingsError(INVALID);
}

/** A saved weekly volume target in meters, and the build of the rebuild, when one started. */
export interface TargetChange {
  weeklyTargetM: number;
  rebuild: RebuildOutcome;
  build: PlanBuild | null;
}

export interface PlansClient {
  get: () => Promise<Plans>;
  /** Rejects with the failures when the plan no longer passes the guardrails. */
  approve: (planId: number) => Promise<Plans>;
  reject: (planId: number) => Promise<Plans>;
  guardrails: () => Promise<GuardrailLimits>;
  /** Claude rebuilds the exercises of the lifting session for the profile; this takes seconds. */
  setProfile: (liftId: number, profile: EquipmentProfile) => Promise<Plans>;
  /** Mark the lifting session completed by hand, with its duration in minutes. */
  mark: (liftId: number, minutes: number) => Promise<Plans>;
  /** Undo the hand mark: the lifting session is planned again. */
  unmark: (liftId: number) => Promise<Plans>;
  /** The weekly volume target in meters, or null before the first one. */
  target: () => Promise<number | null>;
  /**
   * Save the target. With an active maintenance plan, its weeks that have not started are
   * rebuilt. Rejects with the reason when the target is out of its limits.
   */
  changeTarget: (weeklyTargetM: number) => Promise<TargetChange>;
  /** Rejects with the reason when there are no pace zones or no baseline. */
  fitness: () => Promise<CurrentFitness>;
  /** The goal event of the last recovery block and its finish; null before the first block. */
  eventResult: () => Promise<EventResult | null>;
  /** Mark the mobility session done by hand, with its planned minutes. */
  markMobility: (sessionId: number) => Promise<Plans>;
  /** Undo the hand mark: the mobility session is planned, skipped or missed again. */
  unmarkMobility: (sessionId: number) => Promise<Plans>;
  /**
   * Move a planned session by hand from its day as the page showed it to another day of its
   * week (ISO dates). Rejects with the backend's sentence when the move is refused, for example
   * the guardrail that it breaks, or a plan that changed since the page loaded. With
   * `MoveBreaksError`, the same move with `force` applies.
   */
  move: (
    sessionId: number,
    fromOn: string,
    on: string,
    force?: boolean,
  ) => Promise<Plans>;
}

export class PlansError extends Error {
  override name = "PlansError";
}

/** A move by hand that only breaks guardrails: the runner may confirm it and force it. */
export class MoveBreaksError extends PlansError {
  override name = "MoveBreaksError";
}

export function isOneOf<T extends string>(
  values: readonly T[],
  value: unknown,
): value is T {
  return values.some((item) => item === value);
}

function parseTuneUpRace(item: unknown): TuneUpRace {
  if (
    typeof item === "object" &&
    item !== null &&
    "name" in item &&
    typeof item.name === "string" &&
    "distance_m" in item &&
    typeof item.distance_m === "number" &&
    "run_on" in item &&
    typeof item.run_on === "string"
  ) {
    return { name: item.name, distanceM: item.distance_m, runOn: item.run_on };
  }
  throw new PlansError(INVALID);
}

function parsePlanEvent(item: unknown): PlanEvent {
  if (
    typeof item === "object" &&
    item !== null &&
    "goal_s" in item &&
    typeof item.goal_s === "number" &&
    "tune_ups" in item &&
    Array.isArray(item.tune_ups)
  ) {
    return {
      ...parseTuneUpRace(item),
      goalS: item.goal_s,
      tuneUps: item.tune_ups.map(parseTuneUpRace),
    };
  }
  throw new PlansError(INVALID);
}

function parseSkeletonWeek(item: unknown): SkeletonWeek {
  if (
    typeof item === "object" &&
    item !== null &&
    "number" in item &&
    typeof item.number === "number" &&
    "starts_on" in item &&
    typeof item.starts_on === "string" &&
    "phase" in item &&
    isOneOf(PHASES, item.phase) &&
    "volume_m" in item &&
    typeof item.volume_m === "number" &&
    "long_run_m" in item &&
    typeof item.long_run_m === "number" &&
    "lift_sets" in item &&
    typeof item.lift_sets === "number"
  ) {
    return {
      number: item.number,
      startsOn: item.starts_on,
      phase: item.phase,
      volumeM: item.volume_m,
      longRunM: item.long_run_m,
      liftSets: item.lift_sets,
    };
  }
  throw new PlansError(INVALID);
}

function parseSessionActivity(item: unknown): SessionActivity | null {
  if (item === null) return null;
  if (
    typeof item === "object" &&
    "garmin_id" in item &&
    typeof item.garmin_id === "number" &&
    "name" in item &&
    typeof item.name === "string" &&
    "distance_m" in item &&
    isNumberOrNull(item.distance_m) &&
    "duration_s" in item &&
    typeof item.duration_s === "number"
  ) {
    return {
      garminId: item.garmin_id,
      name: item.name,
      distanceM: item.distance_m,
      durationS: item.duration_s,
    };
  }
  throw new PlansError(INVALID);
}

function parseRunSession(item: unknown): RunSession {
  if (
    typeof item === "object" &&
    item !== null &&
    "id" in item &&
    isNumberOrNull(item.id) &&
    "on" in item &&
    typeof item.on === "string" &&
    "state" in item &&
    isOneOf(SESSION_STATES, item.state) &&
    "activity" in item &&
    "original" in item &&
    "carried_from" in item &&
    isNullableString(item.carried_from)
  ) {
    return {
      ...parseOriginalRun(item, PlansError),
      id: item.id,
      on: item.on,
      state: item.state,
      activity: parseSessionActivity(item.activity),
      original:
        item.original === null
          ? null
          : parseOriginalRun(item.original, PlansError),
      carriedFrom: item.carried_from,
    };
  }
  throw new PlansError(INVALID);
}

function parseOriginalRun(
  item: unknown,
  Failure: new (message: string) => Error,
): OriginalRun {
  if (
    typeof item === "object" &&
    item !== null &&
    "run_type" in item &&
    isOneOf(RUN_TYPES, item.run_type) &&
    "distance_m" in item &&
    typeof item.distance_m === "number" &&
    "pace_zone" in item &&
    isPaceZoneName(item.pace_zone) &&
    "description" in item &&
    typeof item.description === "string" &&
    "steps" in item &&
    Array.isArray(item.steps)
  ) {
    return {
      runType: item.run_type,
      distanceM: item.distance_m,
      paceZone: item.pace_zone,
      description: item.description,
      steps: item.steps.map((step: unknown) => parseRunStep(step, Failure)),
    };
  }
  throw new Failure(INVALID);
}

function parseRunStep(
  item: unknown,
  Failure: new (message: string) => Error,
): RunStep {
  if (
    typeof item === "object" &&
    item !== null &&
    "kind" in item &&
    isOneOf(STEP_KINDS, item.kind) &&
    "distance_m" in item &&
    typeof item.distance_m === "number" &&
    "reps" in item &&
    typeof item.reps === "number" &&
    "recovery_m" in item &&
    typeof item.recovery_m === "number" &&
    "pace_zone" in item &&
    isPaceZoneName(item.pace_zone)
  ) {
    return {
      kind: item.kind,
      distanceM: item.distance_m,
      reps: item.reps,
      recoveryM: item.recovery_m,
      paceZone: item.pace_zone,
    };
  }
  throw new Failure(INVALID);
}

function parseLiftExercise(item: unknown): LiftExercise {
  if (
    typeof item === "object" &&
    item !== null &&
    "exercise" in item &&
    typeof item.exercise === "string" &&
    "name" in item &&
    typeof item.name === "string" &&
    "group" in item &&
    isExerciseGroup(item.group) &&
    "timed" in item &&
    typeof item.timed === "boolean" &&
    "sets" in item &&
    typeof item.sets === "number" &&
    "reps" in item &&
    typeof item.reps === "number" &&
    "load_kg" in item &&
    typeof item.load_kg === "number" &&
    "rest_s" in item &&
    typeof item.rest_s === "number"
  ) {
    return {
      exercise: item.exercise,
      name: item.name,
      group: item.group,
      timed: item.timed,
      sets: item.sets,
      reps: item.reps,
      loadKg: item.load_kg,
      restS: item.rest_s,
    };
  }
  throw new PlansError(INVALID);
}

function parseLiftingSession(item: unknown): LiftingSession {
  if (
    typeof item === "object" &&
    item !== null &&
    "id" in item &&
    isNumberOrNull(item.id) &&
    "on" in item &&
    typeof item.on === "string" &&
    "description" in item &&
    typeof item.description === "string" &&
    "minutes" in item &&
    typeof item.minutes === "number" &&
    "groups" in item &&
    Array.isArray(item.groups) &&
    item.groups.every(isExerciseGroup) &&
    "heavy_legs" in item &&
    typeof item.heavy_legs === "boolean" &&
    "state" in item &&
    isOneOf(SESSION_STATES, item.state) &&
    "profile" in item &&
    isOneOf(EQUIPMENT_PROFILES, item.profile) &&
    "marked_at" in item &&
    isNullableString(item.marked_at) &&
    "marked_min" in item &&
    isNumberOrNull(item.marked_min) &&
    "exercises" in item &&
    Array.isArray(item.exercises) &&
    "activity" in item &&
    "hevy_workout_id" in item &&
    isNullableString(item.hevy_workout_id)
  ) {
    return {
      id: item.id,
      on: item.on,
      description: item.description,
      minutes: item.minutes,
      groups: item.groups,
      heavyLegs: item.heavy_legs,
      state: item.state,
      profile: item.profile,
      markedAt: item.marked_at,
      markedMin: item.marked_min,
      exercises: item.exercises.map(parseLiftExercise),
      activity: parseSessionActivity(item.activity),
      hevyWorkoutId: item.hevy_workout_id,
    };
  }
  throw new PlansError(INVALID);
}

function parsePlan(item: unknown): Plan | null {
  if (item === null) return null;
  if (
    typeof item === "object" &&
    "id" in item &&
    typeof item.id === "number" &&
    "kind" in item &&
    isOneOf(PLAN_KINDS, item.kind) &&
    "state" in item &&
    isOneOf(PLAN_STATES, item.state) &&
    "event" in item &&
    "weekly_target_m" in item &&
    isNumberOrNull(item.weekly_target_m) &&
    "starts_on" in item &&
    typeof item.starts_on === "string" &&
    "baseline_weekly_m" in item &&
    typeof item.baseline_weekly_m === "number" &&
    "weeks" in item &&
    Array.isArray(item.weeks) &&
    "sessions" in item &&
    Array.isArray(item.sessions) &&
    "lifts" in item &&
    Array.isArray(item.lifts) &&
    "created_at" in item &&
    typeof item.created_at === "string" &&
    "approved_at" in item &&
    isNullableString(item.approved_at) &&
    (!("mobility" in item) || Array.isArray(item.mobility)) &&
    "detail_through" in item &&
    typeof item.detail_through === "number"
  ) {
    return {
      id: item.id,
      kind: item.kind,
      state: item.state,
      event: item.event === null ? null : parsePlanEvent(item.event),
      weeklyTargetM: item.weekly_target_m,
      startsOn: item.starts_on,
      baselineWeeklyM: item.baseline_weekly_m,
      weeks: item.weeks.map(parseSkeletonWeek),
      sessions: item.sessions.map(parseRunSession),
      lifts: item.lifts.map(parseLiftingSession),
      createdAt: item.created_at,
      approvedAt: item.approved_at,
      mobility:
        "mobility" in item && Array.isArray(item.mobility)
          ? item.mobility.map(parseMobilitySession)
          : [],
      detailThrough: item.detail_through,
      planType:
        "plan_type" in item && typeof item.plan_type === "string"
          ? item.plan_type
          : null,
      planTypeName:
        "plan_type_name" in item && typeof item.plan_type_name === "string"
          ? item.plan_type_name
          : null,
    };
  }
  throw new PlansError(INVALID);
}

function parsePlans(body: unknown): Plans {
  if (
    typeof body === "object" &&
    body !== null &&
    "active" in body &&
    "pending" in body
  ) {
    return { active: parsePlan(body.active), pending: parsePlan(body.pending) };
  }
  throw new PlansError(INVALID);
}

function parseTaperWeeks(item: unknown): TaperWeeks {
  if (
    typeof item === "object" &&
    item !== null &&
    "max_distance_m" in item &&
    typeof item.max_distance_m === "number" &&
    "weeks" in item &&
    typeof item.weeks === "number"
  ) {
    return { maxDistanceM: item.max_distance_m, weeks: item.weeks };
  }
  throw new PlansError(INVALID);
}

function parseGuardrailLimits(body: unknown): GuardrailLimits {
  if (
    typeof body === "object" &&
    body !== null &&
    "weekly_increase_max" in body &&
    typeof body.weekly_increase_max === "number" &&
    "long_run_share_max" in body &&
    typeof body.long_run_share_max === "number" &&
    "long_run_max_m" in body &&
    isNumberOrNull(body.long_run_max_m) &&
    "max_hard_days_in_a_row" in body &&
    typeof body.max_hard_days_in_a_row === "number" &&
    "tune_up_easy_days" in body &&
    typeof body.tune_up_easy_days === "number" &&
    "taper_weeks" in body &&
    Array.isArray(body.taper_weeks) &&
    "taper_week_max" in body &&
    typeof body.taper_week_max === "number" &&
    "reduced_run_max_min" in body &&
    typeof body.reduced_run_max_min === "number" &&
    "heavy_leg_sets" in body &&
    typeof body.heavy_leg_sets === "number" &&
    "lifting_drop_max" in body &&
    typeof body.lifting_drop_max === "number" &&
    "minutes_per_set" in body &&
    typeof body.minutes_per_set === "number" &&
    "weekly_target_match" in body &&
    typeof body.weekly_target_match === "number" &&
    "light_quality_share_max" in body &&
    typeof body.light_quality_share_max === "number" &&
    "maintenance_lifts" in body &&
    typeof body.maintenance_lifts === "number" &&
    "start_volume_min" in body &&
    typeof body.start_volume_min === "number" &&
    "sick_ramp_days" in body &&
    typeof body.sick_ramp_days === "number" &&
    "sick_ramp_share" in body &&
    typeof body.sick_ramp_share === "number" &&
    "niggle_hard_severity" in body &&
    typeof body.niggle_hard_severity === "number" &&
    "niggle_long_run_max_min" in body &&
    typeof body.niggle_long_run_max_min === "number" &&
    "niggle_severe_run_max_min" in body &&
    typeof body.niggle_severe_run_max_min === "number"
  ) {
    return {
      weeklyIncreaseMax: body.weekly_increase_max,
      longRunShareMax: body.long_run_share_max,
      longRunMaxM: body.long_run_max_m,
      maxHardDaysInARow: body.max_hard_days_in_a_row,
      tuneUpEasyDays: body.tune_up_easy_days,
      taperWeeks: body.taper_weeks.map(parseTaperWeeks),
      taperWeekMax: body.taper_week_max,
      reducedRunMaxMin: body.reduced_run_max_min,
      heavyLegSets: body.heavy_leg_sets,
      liftingDropMax: body.lifting_drop_max,
      minutesPerSet: body.minutes_per_set,
      weeklyTargetMatch: body.weekly_target_match,
      lightQualityShareMax: body.light_quality_share_max,
      maintenanceLifts: body.maintenance_lifts,
      startVolumeMin: body.start_volume_min,
      sickRampDays: body.sick_ramp_days,
      sickRampShare: body.sick_ramp_share,
      niggleHardSeverity: body.niggle_hard_severity,
      niggleLongRunMaxMin: body.niggle_long_run_max_min,
      niggleSevereRunMaxMin: body.niggle_severe_run_max_min,
    };
  }
  throw new PlansError(INVALID);
}

async function decidePlan(
  planId: number,
  decision: "approve" | "reject",
): Promise<Plans> {
  return parsePlans(
    await requestJson(`/api/plans/${String(planId)}/${decision}`, PlansError, {
      method: "POST",
    }),
  );
}

async function changeLift(
  liftId: number,
  path: "profile" | "mark",
  init: RequestInit,
): Promise<Plans> {
  return parsePlans(
    await requestJson(
      `/api/lifting-sessions/${String(liftId)}/${path}`,
      PlansError,
      init,
    ),
  );
}

function sendJson(method: "PUT" | "POST", body: object): RequestInit {
  return {
    method,
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  };
}

export const plansClient: PlansClient = {
  get: async () => parsePlans(await requestJson("/api/plans", PlansError)),
  approve: (planId) => decidePlan(planId, "approve"),
  reject: (planId) => decidePlan(planId, "reject"),
  guardrails: async () =>
    parseGuardrailLimits(await requestJson("/api/guardrails", PlansError)),
  setProfile: (liftId, profile) =>
    changeLift(liftId, "profile", sendJson("PUT", { profile })),
  mark: (liftId, minutes) =>
    changeLift(liftId, "mark", sendJson("POST", { minutes })),
  unmark: (liftId) => changeLift(liftId, "mark", { method: "DELETE" }),
  target: async () =>
    parseTarget(await requestJson("/api/maintenance-target", PlansError)),
  changeTarget: async (weeklyTargetM) =>
    parseTargetChange(
      await requestJson(
        "/api/maintenance-target",
        PlansError,
        sendJson("PUT", { weekly_target_m: weeklyTargetM }),
      ),
    ),
  fitness: async () =>
    parseFitness(await requestJson("/api/fitness", PlansError)),
  eventResult: async () =>
    parseEventResult(await requestJson("/api/event-result", PlansError)),
  markMobility: (sessionId) => changeMobility(sessionId, "POST"),
  unmarkMobility: (sessionId) => changeMobility(sessionId, "DELETE"),
  move: async (sessionId, fromOn, on, force = false) => {
    try {
      return parsePlans(
        await requestJson(
          `/api/sessions/${String(sessionId)}/move`,
          PlansError,
          sendJson("POST", { from_on: fromOn, on, force }),
        ),
      );
    } catch (error) {
      if (error instanceof PlansError && canForce(error.cause)) {
        throw new MoveBreaksError(error.message, { cause: error });
      }
      throw error;
    }
  },
};

function canForce(body: unknown): boolean {
  return (
    typeof body === "object" &&
    body !== null &&
    "can_force" in body &&
    body.can_force === true
  );
}

function parseFitness(body: unknown): CurrentFitness {
  if (
    typeof body === "object" &&
    body !== null &&
    "weekly_distance_m" in body &&
    typeof body.weekly_distance_m === "number" &&
    "longest_run_m" in body &&
    typeof body.longest_run_m === "number" &&
    "threshold_s_per_km" in body &&
    typeof body.threshold_s_per_km === "number" &&
    "source" in body &&
    isOneOf(FITNESS_SOURCES, body.source)
  ) {
    return {
      weeklyDistanceM: body.weekly_distance_m,
      longestRunM: body.longest_run_m,
      thresholdSPerKm: body.threshold_s_per_km,
      source: body.source,
    };
  }
  throw new PlansError(INVALID);
}

function parseTarget(body: unknown): number | null {
  if (
    typeof body === "object" &&
    body !== null &&
    "weekly_target_m" in body &&
    isNumberOrNull(body.weekly_target_m)
  ) {
    return body.weekly_target_m;
  }
  throw new PlansError(INVALID);
}

function parseTargetChange(body: unknown): TargetChange {
  if (
    typeof body === "object" &&
    body !== null &&
    "weekly_target_m" in body &&
    typeof body.weekly_target_m === "number" &&
    "rebuild" in body &&
    isOneOf(REBUILD_OUTCOMES, body.rebuild) &&
    "build" in body
  ) {
    return {
      weeklyTargetM: body.weekly_target_m,
      rebuild: body.rebuild,
      build: parsePlanBuild(body.build),
    };
  }
  throw new PlansError(INVALID);
}

const BUILD_STATES = ["running", "ready", "failed"] as const;

export type BuildState = (typeof BUILD_STATES)[number];

const BUILD_REASONS = [
  "new_event",
  "maintenance",
  "event_change",
  "tune_ups",
  "target",
  "event_removal",
  "after_recovery",
  "template",
  "plan_change",
] as const;

/** Why a plan build started. `template` and `plan_change` are replans from a day. */
export type BuildReason = (typeof BUILD_REASONS)[number];

/** A rule that a proposal broke. `week` is null for a rule of the whole plan. */
export interface GuardrailFailure {
  guardrail: string;
  /** The reason, for the runner. It can hold several lines. */
  detail: string;
  week: number | null;
}

/** A failed try of a plan build. */
export interface BuildTry {
  number: number;
  failures: GuardrailFailure[];
}

/** A plan build. `tries` lists the failed tries: while it runs, the current try is one more. */
export interface PlanBuild {
  id: number;
  kind: PlanKind;
  /** The goal event of an event build; null in a maintenance build. */
  event: PlanEvent | null;
  /** The weekly volume target of a maintenance build, in meters; null in an event build. */
  weeklyTargetM: number | null;
  state: BuildState;
  tries: BuildTry[];
  /** Why the build stopped early, for example no Claude login. */
  error: string | null;
  /** The pending plan of a ready build. */
  planId: number | null;
  /** UTC times with no offset. */
  startedAt: string;
  finishedAt: string | null;
  /** Null in a build stored before reasons were kept. */
  reason: BuildReason | null;
  /** The first day of a replan, an ISO date; the days before it stay. Null in other builds. */
  replanFrom: string | null;
  /** The plan type of an event build, which its plan follows; Try again keeps it. */
  planType: string | null;
}

/** A published plan for an event's distance. Distances are in meters; shares are fractions. */
export interface PlanTypeChoice {
  /** The key, e.g. "higdon_marathon_intermediate_1". */
  planType: string;
  name: string;
  /** The weeks of the published plan. */
  weeks: number;
  /** The fewest weeks of a plan of this type. */
  minWeeks: number;
  longRunMaxM: number;
  peakLongRuns: number;
  longRunShareMax: number;
  taperWeeks: number;
  hardSessions: number;
  /** The volume of week 1 and of the biggest week of the published plan. */
  startM: number;
  peakM: number;
  /** The plan's own page or sheet. */
  source: string;
  /** About the longest long run that your weekly template and baseline can reach with it. */
  reachableLongRunM: number;
}

/** The plan types for an event, with the weeks of a plan from next Monday. */
export interface PlanTypes {
  weeks: number;
  baselineWeeklyM: number;
  planTypes: PlanTypeChoice[];
}

function parsePlanTypeChoice(item: unknown): PlanTypeChoice {
  if (
    typeof item === "object" &&
    item !== null &&
    "plan_type" in item &&
    typeof item.plan_type === "string" &&
    "name" in item &&
    typeof item.name === "string" &&
    "source" in item &&
    typeof item.source === "string"
  ) {
    const numbers = [
      "weeks",
      "min_weeks",
      "long_run_max_m",
      "peak_long_runs",
      "long_run_share_max",
      "taper_weeks",
      "hard_sessions",
      "start_m",
      "peak_m",
      "reachable_long_run_m",
    ] as const;
    const values = new Map<string, number>();
    for (const key of numbers) {
      const value: unknown = (item as Record<string, unknown>)[key];
      if (typeof value !== "number") throw new PlansError(INVALID);
      values.set(key, value);
    }
    const n = (key: (typeof numbers)[number]): number => values.get(key) ?? 0;
    return {
      planType: item.plan_type,
      name: item.name,
      weeks: n("weeks"),
      minWeeks: n("min_weeks"),
      longRunMaxM: n("long_run_max_m"),
      peakLongRuns: n("peak_long_runs"),
      longRunShareMax: n("long_run_share_max"),
      taperWeeks: n("taper_weeks"),
      hardSessions: n("hard_sessions"),
      startM: n("start_m"),
      peakM: n("peak_m"),
      source: item.source,
      reachableLongRunM: n("reachable_long_run_m"),
    };
  }
  throw new PlansError(INVALID);
}

function parsePlanTypes(body: unknown): PlanTypes {
  if (
    typeof body === "object" &&
    body !== null &&
    "weeks" in body &&
    typeof body.weeks === "number" &&
    "baseline_weekly_m" in body &&
    typeof body.baseline_weekly_m === "number" &&
    "plan_types" in body &&
    Array.isArray(body.plan_types)
  ) {
    return {
      weeks: body.weeks,
      baselineWeeklyM: body.baseline_weekly_m,
      planTypes: body.plan_types.map(parsePlanTypeChoice),
    };
  }
  throw new PlansError(INVALID);
}

export interface BuildsClient {
  /**
   * Start a plan build for the event, of the plan type if one. Rejects with the reason, e.g. a
   * build already runs.
   */
  start: (event: GoalEvent, planType?: string | null) => Promise<PlanBuild>;
  /** The plan types for an event of the distance on the ISO date. */
  planTypes: (distanceM: number, runOn: string) => Promise<PlanTypes>;
  /** Save the full list of tune-up races of the active event plan and start its rebuild. */
  saveTuneUps: (races: TuneUpRace[]) => Promise<PlanBuild>;
  /** Save the weekly volume target in meters and start a maintenance plan build. */
  startMaintenance: (weeklyTargetM: number) => Promise<PlanBuild>;
  /** The latest plan build, or null before the first one. */
  latest: () => Promise<PlanBuild | null>;
  /** Change the event or the goal of the active event plan and start its rebuild. */
  changeEvent: (event: GoalEvent) => Promise<PlanBuild>;
  /** Remove the event: save the weekly volume target and start a maintenance plan build. */
  removeEvent: (weeklyTargetM: number) => Promise<PlanBuild>;
  /** Start the replan of the active plan from today again, e.g. after it failed. */
  replan: () => Promise<PlanBuild>;
  /** Replan the active plan from today with a new plan type and long run limits. */
  changePlan: (change: PlanChange) => Promise<PlanBuild>;
}

/**
 * A new plan type for the active event plan, and the runner's long run limits for every plan, a
 * share as a fraction and a distance in meters. Null clears each one.
 */
export interface PlanChange {
  planType: string | null;
  longRunShareMax: number | null;
  longRunMaxM: number | null;
}

function parseFailure(item: unknown): GuardrailFailure {
  if (
    typeof item === "object" &&
    item !== null &&
    "guardrail" in item &&
    typeof item.guardrail === "string" &&
    "detail" in item &&
    typeof item.detail === "string" &&
    "week" in item &&
    isNumberOrNull(item.week)
  ) {
    return { guardrail: item.guardrail, detail: item.detail, week: item.week };
  }
  throw new PlansError(INVALID);
}

function parseBuildTry(item: unknown): BuildTry {
  if (
    typeof item === "object" &&
    item !== null &&
    "number" in item &&
    typeof item.number === "number" &&
    "failures" in item &&
    Array.isArray(item.failures)
  ) {
    return { number: item.number, failures: item.failures.map(parseFailure) };
  }
  throw new PlansError(INVALID);
}

function parsePlanBuild(body: unknown): PlanBuild | null {
  if (body === null) return null;
  if (
    typeof body === "object" &&
    "id" in body &&
    typeof body.id === "number" &&
    "kind" in body &&
    isOneOf(PLAN_KINDS, body.kind) &&
    "event" in body &&
    "weekly_target_m" in body &&
    isNumberOrNull(body.weekly_target_m) &&
    "state" in body &&
    isOneOf(BUILD_STATES, body.state) &&
    "tries" in body &&
    Array.isArray(body.tries) &&
    "error" in body &&
    isNullableString(body.error) &&
    "plan_id" in body &&
    isNumberOrNull(body.plan_id) &&
    "started_at" in body &&
    typeof body.started_at === "string" &&
    "finished_at" in body &&
    isNullableString(body.finished_at) &&
    "reason" in body &&
    (body.reason === null || isOneOf(BUILD_REASONS, body.reason)) &&
    "replan_from" in body &&
    isNullableString(body.replan_from)
  ) {
    return {
      id: body.id,
      kind: body.kind,
      event: body.event === null ? null : parsePlanEvent(body.event),
      weeklyTargetM: body.weekly_target_m,
      state: body.state,
      tries: body.tries.map(parseBuildTry),
      error: body.error,
      planId: body.plan_id,
      startedAt: body.started_at,
      finishedAt: body.finished_at,
      reason: body.reason,
      replanFrom: body.replan_from,
      planType:
        "plan_type" in body && typeof body.plan_type === "string"
          ? body.plan_type
          : null,
    };
  }
  throw new PlansError(INVALID);
}

async function startBuild(path: string, body: object): Promise<PlanBuild> {
  const build = parsePlanBuild(
    await requestJson(path, PlansError, sendJson("POST", body)),
  );
  if (build === null) throw new PlansError(INVALID);
  return build;
}

export const buildsClient: BuildsClient = {
  start: (event, planType = null) =>
    startBuild("/api/plan-builds", {
      name: event.name,
      distance_m: event.distanceM,
      run_on: event.runOn,
      goal_s: event.goalS,
      plan_type: planType,
    }),
  planTypes: async (distanceM, runOn) =>
    parsePlanTypes(
      await requestJson(
        `/api/plan-types?${new URLSearchParams({ distance_m: String(distanceM), run_on: runOn }).toString()}`,
        PlansError,
      ),
    ),
  saveTuneUps: (races) =>
    startBuild("/api/plan-builds/tune-ups", {
      tune_ups: races.map((race) => ({
        name: race.name,
        distance_m: race.distanceM,
        run_on: race.runOn,
      })),
    }),
  startMaintenance: (weeklyTargetM) =>
    startBuild("/api/plan-builds/maintenance", {
      weekly_target_m: weeklyTargetM,
    }),
  latest: async () =>
    parsePlanBuild(await requestJson("/api/plan-builds/latest", PlansError)),
  changeEvent: (event) =>
    startBuild("/api/plan-builds/event-change", {
      name: event.name,
      distance_m: event.distanceM,
      run_on: event.runOn,
      goal_s: event.goalS,
    }),
  removeEvent: (weeklyTargetM) =>
    startBuild("/api/plan-builds/event-removal", {
      weekly_target_m: weeklyTargetM,
    }),
  replan: () => startBuild("/api/plan-builds/replan", {}),
  changePlan: (change) =>
    startBuild("/api/plan-builds/plan-change", {
      plan_type: change.planType,
      long_run_share_max: change.longRunShareMax,
      long_run_max_m: change.longRunMaxM,
    }),
};

export const RECOVERY_LENGTHS = [
  "by_distance",
  "one_week",
  "two_weeks",
] as const;

/** The length of the recovery block after a goal event: by the event distance, 1 or 2 weeks. */
export type RecoveryLength = (typeof RECOVERY_LENGTHS)[number];

function parseRecoveryLength(body: unknown): RecoveryLength {
  if (
    typeof body === "object" &&
    body !== null &&
    "length" in body &&
    isOneOf(RECOVERY_LENGTHS, body.length)
  ) {
    return body.length;
  }
  throw new SettingsError(INVALID);
}

function parseWeekStart(body: unknown): Weekday {
  if (
    typeof body === "object" &&
    body !== null &&
    "day" in body &&
    isOneOf(WEEKDAYS, body.day)
  ) {
    return body.day;
  }
  throw new SettingsError(INVALID);
}

/** The rest timer between sets of each exercise group, in seconds. Claude starts from them. */
export interface RestTimers {
  legsS: number;
  coreS: number;
  upperS: number;
}

/** The longest rest timer between sets, in seconds, as the server allows. */
export const MAX_REST_S = 300;

function parseRestTimers(body: unknown): RestTimers {
  if (
    typeof body === "object" &&
    body !== null &&
    "legs_s" in body &&
    typeof body.legs_s === "number" &&
    "core_s" in body &&
    typeof body.core_s === "number" &&
    "upper_s" in body &&
    typeof body.upper_s === "number"
  ) {
    return { legsS: body.legs_s, coreS: body.core_s, upperS: body.upper_s };
  }
  throw new SettingsError(INVALID);
}

/** A mobility session of a recovery block: a duration and no distance. A hand mark completes it. */
export interface MobilitySession {
  id: number | null;
  /** The ISO date (YYYY-MM-DD) of the session. */
  on: string;
  minutes: number;
  description: string;
  state: SessionState;
  /** The UTC time of the hand mark, with an offset; null with no hand mark. */
  markedAt: string | null;
}

function parseMobilitySession(item: unknown): MobilitySession {
  if (
    typeof item === "object" &&
    item !== null &&
    "id" in item &&
    isNumberOrNull(item.id) &&
    "on" in item &&
    typeof item.on === "string" &&
    "minutes" in item &&
    typeof item.minutes === "number" &&
    "description" in item &&
    typeof item.description === "string" &&
    "state" in item &&
    isOneOf(SESSION_STATES, item.state) &&
    "marked_at" in item &&
    isNullableString(item.marked_at)
  ) {
    return {
      id: item.id,
      on: item.on,
      minutes: item.minutes,
      description: item.description,
      state: item.state,
      markedAt: item.marked_at,
    };
  }
  throw new PlansError(INVALID);
}

/** The run that finished the goal event. */
export interface RaceActivity {
  garminId: number;
  name: string;
  distanceM: number | null;
  durationS: number;
  averageHr: number | null;
}

/**
 * The goal event of the last recovery block and its finish. With no activity, no run of about
 * the event distance was found on its date, and `met` is null.
 */
export interface EventResult {
  planId: number;
  event: { name: string; distanceM: number; runOn: string; goalS: number };
  activity: RaceActivity | null;
  met: boolean | null;
}

function parseRaceActivity(item: unknown): RaceActivity | null {
  if (item === null) return null;
  if (
    typeof item === "object" &&
    "garmin_id" in item &&
    typeof item.garmin_id === "number" &&
    "name" in item &&
    typeof item.name === "string" &&
    "distance_m" in item &&
    isNumberOrNull(item.distance_m) &&
    "duration_s" in item &&
    typeof item.duration_s === "number" &&
    "average_hr" in item &&
    isNumberOrNull(item.average_hr)
  ) {
    return {
      garminId: item.garmin_id,
      name: item.name,
      distanceM: item.distance_m,
      durationS: item.duration_s,
      averageHr: item.average_hr,
    };
  }
  throw new PlansError(INVALID);
}

function parseEventResult(body: unknown): EventResult | null {
  if (body === null) return null;
  if (
    typeof body === "object" &&
    "plan_id" in body &&
    typeof body.plan_id === "number" &&
    "event" in body &&
    typeof body.event === "object" &&
    body.event !== null &&
    "name" in body.event &&
    typeof body.event.name === "string" &&
    "distance_m" in body.event &&
    typeof body.event.distance_m === "number" &&
    "run_on" in body.event &&
    typeof body.event.run_on === "string" &&
    "goal_s" in body.event &&
    typeof body.event.goal_s === "number" &&
    "activity" in body &&
    "met" in body &&
    (body.met === null || typeof body.met === "boolean")
  ) {
    return {
      planId: body.plan_id,
      event: {
        name: body.event.name,
        distanceM: body.event.distance_m,
        runOn: body.event.run_on,
        goalS: body.event.goal_s,
      },
      activity: parseRaceActivity(body.activity),
      met: body.met,
    };
  }
  throw new PlansError(INVALID);
}

async function changeMobility(
  sessionId: number,
  method: "POST" | "DELETE",
): Promise<Plans> {
  return parsePlans(
    await requestJson(
      `/api/mobility-sessions/${String(sessionId)}/mark`,
      PlansError,
      { method },
    ),
  );
}

/** The modes of a disruption. The runner adds reduced and off; a sick entry is its own. */
export const DISRUPTION_MODES = ["reduced", "off", "sick"] as const;
export type DisruptionMode = (typeof DISRUPTION_MODES)[number];

const DISRUPTION_STATES = ["upcoming", "current", "ended"] as const;
export type DisruptionState = (typeof DISRUPTION_STATES)[number];

/** A disruption as a log row or a card names it. A range with no end has a null `endsOn`. */
export interface DisruptionSummary {
  /** ISO dates. */
  startsOn: string;
  endsOn: string | null;
  mode: DisruptionMode;
  reason: string;
}

/** A long run or hard session that a disruption took, as it was, with its ISO date. */
export interface LostRun extends OriginalRun {
  on: string;
}

/** The run of a disruption that the runner carried over: `on` is the day on which it is run. */
export interface CarriedRun extends LostRun {
  /** The ISO date that it comes from. */
  carriedFrom: string;
}

/** A disruption on the page: its days (to today with no end), where today is, what its rules
 * changed, and its newest proposal for the weeks near it: poll a running one by its id. */
export interface Disruption extends DisruptionSummary {
  id: number;
  revision: number;
  days: number;
  state: DisruptionState;
  shortened: number;
  skipped: number;
  proposal: AdjustmentRef | null;
  /** The long runs and hard sessions that its rules took, by date. */
  lost: LostRun[];
  /** Whether the runner can still carry one of them over. */
  canCarry: boolean;
  /** Its carried run, or null with none. */
  carried: CarriedRun | null;
}

/** The limits of a disruption, from the backend. */
export interface DisruptionLimits {
  maxDays: number;
  maxAheadDays: number;
  reasonMax: number;
  reducedRunMaxMin: number;
  proposalMinDays: number;
  nearbyWeeks: number;
  /** A run can be carried to this many days after a disruption at most. */
  carryDays: number;
}

export interface DisruptionList {
  disruptions: Disruption[];
  limits: DisruptionLimits;
}

/** What the runner enters: ISO dates, a mode and a reason. */
export interface DisruptionDraft {
  startsOn: string;
  endsOn: string;
  mode: Exclude<DisruptionMode, "sick">;
  reason: string;
}

/** What a save would change, the sessions in the range that stay, whether Claude would then
 * propose the weeks near it, and whether the range holds no session yet. */
export interface DisruptionPreview {
  changes: AdjustmentChange[];
  kept: ActivitySession[];
  proposes: boolean;
  empty: boolean;
}

/** A saved disruption, its rule row and its running proposal, or null. */
export interface SavedDisruption {
  id: number;
  revision: number;
  ruleRowId: number | null;
  proposalId: number | null;
}

/** The sessions that a delete put back, and those that stay. */
export interface DeletedDisruption {
  restored: number;
  kept: number;
}

/** A run that a disruption took, and the easy runs that it can take the place of. With none,
 * `reason` says why. */
export interface CarryOption {
  run: LostRun;
  targets: ActivitySession[];
  reason: string | null;
}

/** What the runner can carry over from a disruption. With no run, `reason` says why. */
export interface CarryOptions {
  runs: CarryOption[];
  reason: string | null;
}

/** The easy run before and the carried run after, what to know first, and the run distance of
 * that calendar week before and after, in meters. */
export interface CarryPreview {
  change: AdjustmentChange;
  warnings: string[];
  /** The ISO date of the week's Monday. */
  weekStartsOn: string;
  beforeM: number;
  afterM: number;
}

export interface DisruptionsClient {
  list: () => Promise<DisruptionList>;
  /** With `editingId`, the preview of an edit of that disruption. */
  preview: (
    draft: DisruptionDraft,
    editingId: number | null,
  ) => Promise<DisruptionPreview>;
  add: (draft: DisruptionDraft) => Promise<SavedDisruption>;
  edit: (id: number, draft: DisruptionDraft) => Promise<SavedDisruption>;
  remove: (id: number) => Promise<DeletedDisruption>;
  carryOptions: (id: number) => Promise<CarryOptions>;
  /** What the carry of the run of the day `lostOn` to an easy run would change. It writes
   * nothing. */
  previewCarry: (
    id: number,
    lostOn: string,
    sessionId: number,
  ) => Promise<CarryPreview>;
  carry: (id: number, lostOn: string, sessionId: number) => Promise<void>;
}

/** A refused or failed disruption request. The message is the backend's sentence. */
export class DisruptionError extends Error {
  override name = "DisruptionError";
}

function parseDisruptionSummary(
  item: unknown,
  Failure: new (message: string) => Error,
): DisruptionSummary {
  if (
    typeof item === "object" &&
    item !== null &&
    "starts_on" in item &&
    typeof item.starts_on === "string" &&
    "ends_on" in item &&
    isNullableString(item.ends_on) &&
    "mode" in item &&
    isOneOf(DISRUPTION_MODES, item.mode) &&
    "reason" in item &&
    typeof item.reason === "string"
  ) {
    return {
      startsOn: item.starts_on,
      endsOn: item.ends_on,
      mode: item.mode,
      reason: item.reason,
    };
  }
  throw new Failure(INVALID);
}

function parseLostRun(item: unknown): LostRun {
  if (
    typeof item === "object" &&
    item !== null &&
    "on" in item &&
    typeof item.on === "string"
  ) {
    return { ...parseOriginalRun(item, DisruptionError), on: item.on };
  }
  throw new DisruptionError(INVALID);
}

function parseCarriedRun(item: unknown): CarriedRun | null {
  if (item === null) return null;
  if (
    typeof item === "object" &&
    "carried_from" in item &&
    typeof item.carried_from === "string"
  ) {
    return { ...parseLostRun(item), carriedFrom: item.carried_from };
  }
  throw new DisruptionError(INVALID);
}

function parseDisruption(item: unknown): Disruption {
  if (
    typeof item === "object" &&
    item !== null &&
    "id" in item &&
    typeof item.id === "number" &&
    "revision" in item &&
    typeof item.revision === "number" &&
    "days" in item &&
    typeof item.days === "number" &&
    "state" in item &&
    isOneOf(DISRUPTION_STATES, item.state) &&
    "shortened" in item &&
    typeof item.shortened === "number" &&
    "skipped" in item &&
    typeof item.skipped === "number" &&
    "proposal" in item &&
    "lost" in item &&
    Array.isArray(item.lost) &&
    "can_carry" in item &&
    typeof item.can_carry === "boolean" &&
    "carried" in item
  ) {
    let proposal: Disruption["proposal"];
    try {
      proposal = parseAdjustmentRef(item.proposal);
    } catch {
      throw new DisruptionError(INVALID);
    }
    return {
      ...parseDisruptionSummary(item, DisruptionError),
      id: item.id,
      revision: item.revision,
      days: item.days,
      state: item.state,
      shortened: item.shortened,
      skipped: item.skipped,
      proposal,
      lost: item.lost.map(parseLostRun),
      canCarry: item.can_carry,
      carried: parseCarriedRun(item.carried),
    };
  }
  throw new DisruptionError(INVALID);
}

function parseDisruptionLimits(item: unknown): DisruptionLimits {
  if (
    typeof item === "object" &&
    item !== null &&
    "max_days" in item &&
    typeof item.max_days === "number" &&
    "max_ahead_days" in item &&
    typeof item.max_ahead_days === "number" &&
    "reason_max" in item &&
    typeof item.reason_max === "number" &&
    "reduced_run_max_min" in item &&
    typeof item.reduced_run_max_min === "number" &&
    "proposal_min_days" in item &&
    typeof item.proposal_min_days === "number" &&
    "nearby_weeks" in item &&
    typeof item.nearby_weeks === "number" &&
    "carry_days" in item &&
    typeof item.carry_days === "number"
  ) {
    return {
      maxDays: item.max_days,
      maxAheadDays: item.max_ahead_days,
      reasonMax: item.reason_max,
      reducedRunMaxMin: item.reduced_run_max_min,
      proposalMinDays: item.proposal_min_days,
      nearbyWeeks: item.nearby_weeks,
      carryDays: item.carry_days,
    };
  }
  throw new DisruptionError(INVALID);
}

/** The disruptions and their limits. A bad body throws `DisruptionError`. */
export function parseDisruptionList(body: unknown): DisruptionList {
  if (
    typeof body === "object" &&
    body !== null &&
    "disruptions" in body &&
    Array.isArray(body.disruptions) &&
    "limits" in body
  ) {
    return {
      disruptions: body.disruptions.map(parseDisruption),
      limits: parseDisruptionLimits(body.limits),
    };
  }
  throw new DisruptionError(INVALID);
}

function parseDisruptionSession(item: unknown): ActivitySession {
  const session = parseActivitySession(item, DisruptionError);
  if (session === null) throw new DisruptionError(INVALID);
  return session;
}

function parseDisruptionChange(item: unknown): AdjustmentChange {
  if (
    typeof item === "object" &&
    item !== null &&
    "before" in item &&
    "after" in item
  ) {
    return {
      before: parseDisruptionSession(item.before),
      after: parseDisruptionSession(item.after),
    };
  }
  throw new DisruptionError(INVALID);
}

/** A preview. A bad body throws `DisruptionError`. */
export function parseDisruptionPreview(body: unknown): DisruptionPreview {
  if (
    typeof body === "object" &&
    body !== null &&
    "changes" in body &&
    Array.isArray(body.changes) &&
    "kept" in body &&
    Array.isArray(body.kept) &&
    "proposes" in body &&
    typeof body.proposes === "boolean" &&
    "empty" in body &&
    typeof body.empty === "boolean"
  ) {
    return {
      changes: body.changes.map(parseDisruptionChange),
      kept: body.kept.map(parseDisruptionSession),
      proposes: body.proposes,
      empty: body.empty,
    };
  }
  throw new DisruptionError(INVALID);
}

function parseSavedDisruption(body: unknown): SavedDisruption {
  if (
    typeof body === "object" &&
    body !== null &&
    "id" in body &&
    typeof body.id === "number" &&
    "revision" in body &&
    typeof body.revision === "number" &&
    "rule_row_id" in body &&
    isNumberOrNull(body.rule_row_id) &&
    "proposal_id" in body &&
    isNumberOrNull(body.proposal_id)
  ) {
    return {
      id: body.id,
      revision: body.revision,
      ruleRowId: body.rule_row_id,
      proposalId: body.proposal_id,
    };
  }
  throw new DisruptionError(INVALID);
}

function parseDeletedDisruption(body: unknown): DeletedDisruption {
  if (
    typeof body === "object" &&
    body !== null &&
    "restored" in body &&
    typeof body.restored === "number" &&
    "kept" in body &&
    typeof body.kept === "number"
  ) {
    return { restored: body.restored, kept: body.kept };
  }
  throw new DisruptionError(INVALID);
}

function parseCarryOption(item: unknown): CarryOption {
  if (
    typeof item === "object" &&
    item !== null &&
    "run" in item &&
    "targets" in item &&
    Array.isArray(item.targets) &&
    "reason" in item &&
    isNullableString(item.reason)
  ) {
    return {
      run: parseLostRun(item.run),
      targets: item.targets.map(parseDisruptionSession),
      reason: item.reason,
    };
  }
  throw new DisruptionError(INVALID);
}

function parseCarryOptions(body: unknown): CarryOptions {
  if (
    typeof body === "object" &&
    body !== null &&
    "runs" in body &&
    Array.isArray(body.runs) &&
    "reason" in body &&
    isNullableString(body.reason)
  ) {
    return { runs: body.runs.map(parseCarryOption), reason: body.reason };
  }
  throw new DisruptionError(INVALID);
}

function parseCarryPreview(body: unknown): CarryPreview {
  if (
    typeof body === "object" &&
    body !== null &&
    "change" in body &&
    "warnings" in body &&
    Array.isArray(body.warnings) &&
    body.warnings.every((warning) => typeof warning === "string") &&
    "week_starts_on" in body &&
    typeof body.week_starts_on === "string" &&
    "before_m" in body &&
    typeof body.before_m === "number" &&
    "after_m" in body &&
    typeof body.after_m === "number"
  ) {
    return {
      change: parseDisruptionChange(body.change),
      warnings: body.warnings,
      weekStartsOn: body.week_starts_on,
      beforeM: body.before_m,
      afterM: body.after_m,
    };
  }
  throw new DisruptionError(INVALID);
}

function draftBody(draft: DisruptionDraft): object {
  return {
    starts_on: draft.startsOn,
    ends_on: draft.endsOn,
    mode: draft.mode,
    reason: draft.reason,
  };
}

const DISRUPTIONS = "/api/disruptions";

export const disruptionsClient: DisruptionsClient = {
  list: async () =>
    parseDisruptionList(await requestJson(DISRUPTIONS, DisruptionError)),
  preview: async (draft, editingId) =>
    parseDisruptionPreview(
      await requestJson(
        `${DISRUPTIONS}/preview`,
        DisruptionError,
        sendJson("POST", { ...draftBody(draft), editing_id: editingId }),
      ),
    ),
  add: async (draft) =>
    parseSavedDisruption(
      await requestJson(
        DISRUPTIONS,
        DisruptionError,
        sendJson("POST", draftBody(draft)),
      ),
    ),
  edit: async (id, draft) =>
    parseSavedDisruption(
      await requestJson(
        `${DISRUPTIONS}/${String(id)}`,
        DisruptionError,
        sendJson("PUT", draftBody(draft)),
      ),
    ),
  remove: async (id) =>
    parseDeletedDisruption(
      await requestJson(`${DISRUPTIONS}/${String(id)}`, DisruptionError, {
        method: "DELETE",
      }),
    ),
  carryOptions: async (id) =>
    parseCarryOptions(
      await requestJson(`${DISRUPTIONS}/${String(id)}/carry`, DisruptionError),
    ),
  previewCarry: async (id, lostOn, sessionId) =>
    parseCarryPreview(
      await requestJson(
        `${DISRUPTIONS}/${String(id)}/carry/preview`,
        DisruptionError,
        sendJson("POST", { lost_on: lostOn, session_id: sessionId }),
      ),
    ),
  carry: async (id, lostOn, sessionId) => {
    await requestJson(
      `${DISRUPTIONS}/${String(id)}/carry`,
      DisruptionError,
      sendJson("POST", { lost_on: lostOn, session_id: sessionId }),
    );
  },
};

/** The sick entry: `endsOn` is null while it is open, and `days` count to today. */
export interface SickEntry {
  id: number;
  /** ISO dates. */
  startsOn: string;
  endsOn: string | null;
  days: number;
  /** The ids of the runs that its ramp eased: none while it is open. */
  eased: number[];
}

/** The limits of a sick entry, from the backend. */
export interface SickLimits {
  /** A sick entry starts today or up to this many days back. */
  backdateDays: number;
  rampDays: number;
  /** The runs of the ramp add up to at most this share of the week before the entry. */
  rampShare: number;
}

/** The open sick entry, and the one that ended last: the days of its ramp follow it. */
export interface SickState {
  open: SickEntry | null;
  last: SickEntry | null;
  limits: SickLimits;
}

/** What well again writes besides the end of the entry today: each change of the ramp, the
 * volume of the week before the entry, and what the runs of the ramp days add up to, in meters. */
export interface SickRamp {
  levelM: number;
  rampM: number;
  changes: AdjustmentChange[];
  /** The sentence when the ramp would break a guardrail: then there is no change. */
  refused: string | null;
}

/** The entry, ended today, the number of sessions that the ramp changed, and the sentence of a
 * refused ramp. */
export interface WellAgain {
  sick: SickEntry;
  changed: number;
  refused: string | null;
}

export interface SickClient {
  current: () => Promise<SickState>;
  /** What logging sick from the date would skip now. It writes nothing. */
  preview: (startsOn: string) => Promise<AdjustmentChange[]>;
  start: (startsOn: string) => Promise<SickEntry>;
  /** What well again would write. It writes nothing. */
  ramp: () => Promise<SickRamp>;
  well: () => Promise<WellAgain>;
}

/** A refused or failed request of the sick entry. The message is the backend's sentence. */
export class SickError extends Error {
  override name = "SickError";
}

function parseSickEntry(item: unknown): SickEntry {
  if (
    typeof item === "object" &&
    item !== null &&
    "id" in item &&
    typeof item.id === "number" &&
    "starts_on" in item &&
    typeof item.starts_on === "string" &&
    "ends_on" in item &&
    isNullableString(item.ends_on) &&
    "days" in item &&
    typeof item.days === "number" &&
    "eased" in item &&
    Array.isArray(item.eased) &&
    item.eased.every((id: unknown) => typeof id === "number")
  ) {
    return {
      id: item.id,
      startsOn: item.starts_on,
      endsOn: item.ends_on,
      days: item.days,
      eased: item.eased,
    };
  }
  throw new SickError(INVALID);
}

/** The open sick entry and the last ended one, null with none, and the limits. A bad body
 * throws `SickError`. */
export function parseSickState(body: unknown): SickState {
  if (
    typeof body === "object" &&
    body !== null &&
    "open" in body &&
    "last" in body &&
    "limits" in body &&
    typeof body.limits === "object" &&
    body.limits !== null &&
    "backdate_days" in body.limits &&
    typeof body.limits.backdate_days === "number" &&
    "ramp_days" in body.limits &&
    typeof body.limits.ramp_days === "number" &&
    "ramp_share" in body.limits &&
    typeof body.limits.ramp_share === "number"
  ) {
    return {
      open: body.open === null ? null : parseSickEntry(body.open),
      last: body.last === null ? null : parseSickEntry(body.last),
      limits: {
        backdateDays: body.limits.backdate_days,
        rampDays: body.limits.ramp_days,
        rampShare: body.limits.ramp_share,
      },
    };
  }
  throw new SickError(INVALID);
}

/** Each change, a session before and after: neither may be missing. */
function parseSickChanges(changes: unknown): AdjustmentChange[] {
  if (!Array.isArray(changes)) throw new SickError(INVALID);
  return changes.map((change: unknown) => {
    if (
      typeof change === "object" &&
      change !== null &&
      "before" in change &&
      "after" in change
    ) {
      const before = parseActivitySession(change.before, SickError);
      const after = parseActivitySession(change.after, SickError);
      if (before !== null && after !== null) return { before, after };
    }
    throw new SickError(INVALID);
  });
}

function parseSkips(body: unknown): AdjustmentChange[] {
  if (typeof body === "object" && body !== null && "changes" in body) {
    return parseSickChanges(body.changes);
  }
  throw new SickError(INVALID);
}

function parseSickRamp(body: unknown): SickRamp {
  if (
    typeof body === "object" &&
    body !== null &&
    "level_m" in body &&
    typeof body.level_m === "number" &&
    "ramp_m" in body &&
    typeof body.ramp_m === "number" &&
    "changes" in body &&
    "refused" in body &&
    isNullableString(body.refused)
  ) {
    return {
      levelM: body.level_m,
      rampM: body.ramp_m,
      changes: parseSickChanges(body.changes),
      refused: body.refused,
    };
  }
  throw new SickError(INVALID);
}

function parseWellAgain(body: unknown): WellAgain {
  if (
    typeof body === "object" &&
    body !== null &&
    "sick" in body &&
    "changed" in body &&
    typeof body.changed === "number" &&
    "refused" in body &&
    isNullableString(body.refused)
  ) {
    return {
      sick: parseSickEntry(body.sick),
      changed: body.changed,
      refused: body.refused,
    };
  }
  throw new SickError(INVALID);
}

const SICK = "/api/sick";

export const sickClient: SickClient = {
  current: async () => parseSickState(await requestJson(SICK, SickError)),
  preview: async (startsOn) =>
    parseSkips(
      await requestJson(
        `${SICK}/preview`,
        SickError,
        sendJson("POST", { starts_on: startsOn }),
      ),
    ),
  start: async (startsOn) =>
    parseSickEntry(
      await requestJson(
        SICK,
        SickError,
        sendJson("POST", { starts_on: startsOn }),
      ),
    ),
  ramp: async () => parseSickRamp(await requestJson(`${SICK}/ramp`, SickError)),
  well: async () =>
    parseWellAgain(
      await requestJson(`${SICK}/well`, SickError, { method: "POST" }),
    ),
};

export const BODY_PARTS = [
  "foot",
  "ankle",
  "achilles",
  "calf",
  "shin",
  "knee",
  "hamstring",
  "quad",
  "hip",
  "back",
] as const;
export type BodyPart = (typeof BODY_PARTS)[number];
export const SIDES = ["left", "right", "both"] as const;
export type Side = (typeof SIDES)[number];

/** A niggle: `resolvedOn` is null while it is open, `days` count from its start to its resolve
 * or to today, and `limits` are its own limit lines. */
export interface Niggle {
  id: number;
  name: string;
  bodyPart: BodyPart;
  side: Side;
  severity: number;
  /** ISO dates. */
  startsOn: string;
  resolvedOn: string | null;
  days: number;
  limits: string[];
}

/** The limit values of a niggle, from the backend. */
export interface NiggleLimits {
  severityMax: number;
  /** From this severity, no hard session, and each run at most `severeRunMaxMin`. */
  hardSeverity: number;
  longRunMaxMin: number;
  severeRunMaxMin: number;
  /** A niggle starts today or up to this many days back. */
  backdateDays: number;
}

/** Every niggle, open and resolved, newest first, and the limits. */
export interface NiggleList {
  niggles: Niggle[];
  limits: NiggleLimits;
}

/** What a niggle would do before it is saved: the limit lines of the open niggles with it, each
 * session change, and the sessions that break them and stay. */
export interface NigglePreview {
  limits: string[];
  changes: AdjustmentChange[];
  kept: ActivitySession[];
  empty: boolean;
}

/** A new niggle, or the severity of the niggle `editingId`. */
export interface NiggleDraft {
  bodyPart: BodyPart;
  side: Side;
  severity: number;
  startsOn: string;
  editingId?: number;
}

/** The saved niggle and the log row of its rule changes, null with no change. */
export interface SavedNiggle {
  niggle: Niggle;
  ruleRowId: number | null;
}

export interface NigglesClient {
  list: () => Promise<NiggleList>;
  /** What saving the draft would change. It writes nothing. */
  preview: (draft: NiggleDraft) => Promise<NigglePreview>;
  add: (draft: NiggleDraft) => Promise<SavedNiggle>;
  update: (id: number, severity: number) => Promise<SavedNiggle>;
  resolve: (id: number) => Promise<Niggle>;
}

/** A refused or failed niggle request. The message is the backend's sentence. */
export class NiggleError extends Error {
  override name = "NiggleError";
}

/** A niggle. A bad body throws `NiggleError`. */
export function parseNiggle(item: unknown): Niggle {
  if (
    typeof item === "object" &&
    item !== null &&
    "id" in item &&
    typeof item.id === "number" &&
    "name" in item &&
    typeof item.name === "string" &&
    "body_part" in item &&
    isOneOf(BODY_PARTS, item.body_part) &&
    "side" in item &&
    isOneOf(SIDES, item.side) &&
    "severity" in item &&
    typeof item.severity === "number" &&
    "starts_on" in item &&
    typeof item.starts_on === "string" &&
    "resolved_on" in item &&
    isNullableString(item.resolved_on) &&
    "days" in item &&
    typeof item.days === "number" &&
    "limits" in item &&
    isStrings(item.limits)
  ) {
    return {
      id: item.id,
      name: item.name,
      bodyPart: item.body_part,
      side: item.side,
      severity: item.severity,
      startsOn: item.starts_on,
      resolvedOn: item.resolved_on,
      days: item.days,
      limits: item.limits,
    };
  }
  throw new NiggleError(INVALID);
}

/** Every niggle and the limits. A bad body throws `NiggleError`. */
export function parseNiggleList(body: unknown): NiggleList {
  if (
    typeof body === "object" &&
    body !== null &&
    "niggles" in body &&
    Array.isArray(body.niggles) &&
    "limits" in body &&
    typeof body.limits === "object" &&
    body.limits !== null
  ) {
    const l = body.limits;
    if (
      "severity_max" in l &&
      typeof l.severity_max === "number" &&
      "hard_severity" in l &&
      typeof l.hard_severity === "number" &&
      "long_run_max_min" in l &&
      typeof l.long_run_max_min === "number" &&
      "severe_run_max_min" in l &&
      typeof l.severe_run_max_min === "number" &&
      "backdate_days" in l &&
      typeof l.backdate_days === "number"
    ) {
      return {
        niggles: body.niggles.map(parseNiggle),
        limits: {
          severityMax: l.severity_max,
          hardSeverity: l.hard_severity,
          longRunMaxMin: l.long_run_max_min,
          severeRunMaxMin: l.severe_run_max_min,
          backdateDays: l.backdate_days,
        },
      };
    }
  }
  throw new NiggleError(INVALID);
}

function parseNiggleSession(item: unknown): ActivitySession {
  const session = parseActivitySession(item, NiggleError);
  if (session === null) throw new NiggleError(INVALID);
  return session;
}

/** A preview. A bad body throws `NiggleError`. */
export function parseNigglePreview(body: unknown): NigglePreview {
  if (
    typeof body === "object" &&
    body !== null &&
    "limits" in body &&
    isStrings(body.limits) &&
    "changes" in body &&
    Array.isArray(body.changes) &&
    "kept" in body &&
    Array.isArray(body.kept) &&
    "empty" in body &&
    typeof body.empty === "boolean"
  ) {
    const changes = body.changes.map((change: unknown) => {
      if (
        typeof change === "object" &&
        change !== null &&
        "before" in change &&
        "after" in change
      ) {
        return {
          before: parseNiggleSession(change.before),
          after: parseNiggleSession(change.after),
        };
      }
      throw new NiggleError(INVALID);
    });
    return {
      limits: body.limits,
      changes,
      kept: body.kept.map(parseNiggleSession),
      empty: body.empty,
    };
  }
  throw new NiggleError(INVALID);
}

/** A saved niggle. A bad body throws `NiggleError`. */
export function parseSavedNiggle(body: unknown): SavedNiggle {
  if (
    typeof body === "object" &&
    body !== null &&
    "niggle" in body &&
    "rule_row_id" in body &&
    (body.rule_row_id === null || typeof body.rule_row_id === "number")
  ) {
    return { niggle: parseNiggle(body.niggle), ruleRowId: body.rule_row_id };
  }
  throw new NiggleError(INVALID);
}

const NIGGLES = "/api/niggles";

function niggleBody(draft: NiggleDraft): object {
  return {
    body_part: draft.bodyPart,
    side: draft.side,
    severity: draft.severity,
    starts_on: draft.startsOn,
    ...(draft.editingId === undefined ? {} : { editing_id: draft.editingId }),
  };
}

export const nigglesClient: NigglesClient = {
  list: async () => parseNiggleList(await requestJson(NIGGLES, NiggleError)),
  preview: async (draft) =>
    parseNigglePreview(
      await requestJson(
        `${NIGGLES}/preview`,
        NiggleError,
        sendJson("POST", niggleBody(draft)),
      ),
    ),
  add: async (draft) =>
    parseSavedNiggle(
      await requestJson(
        NIGGLES,
        NiggleError,
        sendJson("POST", niggleBody(draft)),
      ),
    ),
  update: async (id, severity) =>
    parseSavedNiggle(
      await requestJson(
        `${NIGGLES}/${String(id)}`,
        NiggleError,
        sendJson("PUT", { severity }),
      ),
    ),
  resolve: async (id) =>
    parseNiggle(
      await requestJson(`${NIGGLES}/${String(id)}/resolve`, NiggleError, {
        method: "POST",
      }),
    ),
};
