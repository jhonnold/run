import {
  EQUIPMENT_PROFILES,
  INVALID,
  SESSION_STATES,
  isOneOf,
  parseActivitySession,
  parseLinkChoices,
  parseLinkPreview,
  requestJson,
} from "./api";
import type {
  ActivitySession,
  EquipmentProfile,
  LinkChoices,
  LinkPreview,
  SessionState,
} from "./api";

/** Whether a Hevy key is stored. The key itself never comes back from the backend. */
export interface HevyConnection {
  connected: boolean;
  /** The ISO time in UTC at which the key was stored, or null. */
  connectedAt: string | null;
  /** The ISO time in UTC of the last read of the Hevy workouts, or null. */
  workoutsReadAt: string | null;
  /** Why the last read of the Hevy workouts failed, in plain words; null when it did not. */
  workoutsError: string | null;
}

export type RoutineState = "sent" | "waiting" | "failed";

/** Whether the routine of one lifting session is in Hevy. */
export interface RoutineStatus {
  sessionId: number;
  state: RoutineState;
  /** ISO times in UTC. */
  sentAt: string | null;
  /** Why the last send failed, in plain words. */
  error: string | null;
  retryAt: string | null;
}

export interface HevyRoutines {
  connected: boolean;
  routines: RoutineStatus[];
}

/** One set done in Hevy. The weight is in kilograms per implement; null is body weight. */
export interface DoneSet {
  kind: string;
  reps: number | null;
  durationS: number | null;
  weightKg: number | null;
}

export type ExerciseOutcome =
  "in_full" | "partial" | "not_done" | "not_planned";

/** One exercise, planned against done. `planned` is null for an exercise not in the plan. */
export interface ExerciseResult {
  title: string;
  /** The catalog key, or null for a Hevy exercise that the app does not know. */
  exercise: string | null;
  /** The reps of a timed exercise are seconds. */
  timed: boolean;
  planned: { sets: number; reps: number; loadKg: number } | null;
  done: DoneSet[];
  outcome: ExerciseOutcome;
}

export interface HevyWorkoutSummary {
  id: string;
  title: string;
  /** ISO times in UTC. */
  startedAt: string;
  endedAt: string;
}

/** A lifting session with what recorded it, and the Hevy workouts of its week with no link. */
export interface LiftReview {
  sessionId: number;
  on: string;
  description: string;
  state: SessionState;
  profile: EquipmentProfile;
  workout: HevyWorkoutSummary | null;
  garminId: number | null;
  garminDurationS: number | null;
  markedAt: string | null;
  exercises: ExerciseResult[];
  unlinked: HevyWorkoutSummary[];
}

/** A Hevy workout whose lifting session a change of link changes. No session: unplanned. */
export interface WorkoutMove {
  id: string;
  title: string;
  session: ActivitySession | null;
}

/** What a change of the link of a Hevy workout does: the Hevy workouts first. */
export interface WorkoutLinkPreview extends LinkPreview {
  workouts: WorkoutMove[];
}

export interface HevyClient {
  get: () => Promise<HevyConnection>;
  /** Check the key with Hevy. The backend stores it only when Hevy accepts it. */
  connect: (apiKey: string) => Promise<HevyConnection>;
  routines: () => Promise<HevyRoutines>;
  /** The planned and the done sets of a lifting session. */
  review: (sessionId: number) => Promise<LiftReview>;
  /** Send the routine of a planned lifting session now. Gives the routines before the send. */
  sendAgain: (sessionId: number) => Promise<HevyRoutines>;
  /** The lifting sessions of the Hevy workout's week, as an activity's choices. */
  linkChoices: (workoutId: string) => Promise<LinkChoices>;
  /** What a manual link to the session, or a removal with null, would change. */
  linkPreview: (
    workoutId: string,
    sessionId: number | null,
  ) => Promise<WorkoutLinkPreview>;
  /** Link the Hevy workout by hand to the session, or remove its link with null. */
  saveLink: (
    workoutId: string,
    sessionId: number | null,
  ) => Promise<WorkoutLinkPreview>;
}

export class HevyError extends Error {
  override name = "HevyError";
}

const ROUTINE_STATES: readonly unknown[] = ["sent", "waiting", "failed"];
const OUTCOMES = ["in_full", "partial", "not_done", "not_planned"] as const;

function isRoutineState(value: unknown): value is RoutineState {
  return ROUTINE_STATES.includes(value);
}

function isNullableString(value: unknown): value is string | null {
  return typeof value === "string" || value === null;
}

function isNullableNumber(value: unknown): value is number | null {
  return typeof value === "number" || value === null;
}

export function parseHevyConnection(body: unknown): HevyConnection {
  if (
    typeof body === "object" &&
    body !== null &&
    "connected" in body &&
    typeof body.connected === "boolean" &&
    "connected_at" in body &&
    isNullableString(body.connected_at) &&
    "workouts_read_at" in body &&
    isNullableString(body.workouts_read_at) &&
    "workouts_error" in body &&
    isNullableString(body.workouts_error)
  ) {
    return {
      connected: body.connected,
      connectedAt: body.connected_at,
      workoutsReadAt: body.workouts_read_at,
      workoutsError: body.workouts_error,
    };
  }
  throw new HevyError(INVALID);
}

function parseRoutineStatus(item: unknown): RoutineStatus {
  if (
    typeof item === "object" &&
    item !== null &&
    "session_id" in item &&
    typeof item.session_id === "number" &&
    "state" in item &&
    isRoutineState(item.state) &&
    "sent_at" in item &&
    isNullableString(item.sent_at) &&
    "error" in item &&
    isNullableString(item.error) &&
    "retry_at" in item &&
    isNullableString(item.retry_at)
  ) {
    return {
      sessionId: item.session_id,
      state: item.state,
      sentAt: item.sent_at,
      error: item.error,
      retryAt: item.retry_at,
    };
  }
  throw new HevyError(INVALID);
}

export function parseHevyRoutines(body: unknown): HevyRoutines {
  if (
    typeof body === "object" &&
    body !== null &&
    "connected" in body &&
    typeof body.connected === "boolean" &&
    "routines" in body &&
    Array.isArray(body.routines)
  ) {
    const items: unknown[] = body.routines;
    return {
      connected: body.connected,
      routines: items.map(parseRoutineStatus),
    };
  }
  throw new HevyError(INVALID);
}

function parseDoneSet(item: unknown): DoneSet {
  if (
    typeof item === "object" &&
    item !== null &&
    "kind" in item &&
    typeof item.kind === "string" &&
    "reps" in item &&
    isNullableNumber(item.reps) &&
    "duration_s" in item &&
    isNullableNumber(item.duration_s) &&
    "weight_kg" in item &&
    isNullableNumber(item.weight_kg)
  ) {
    return {
      kind: item.kind,
      reps: item.reps,
      durationS: item.duration_s,
      weightKg: item.weight_kg,
    };
  }
  throw new HevyError(INVALID);
}

function parsePlanned(item: unknown): ExerciseResult["planned"] {
  if (item === null) return null;
  if (
    typeof item === "object" &&
    "sets" in item &&
    typeof item.sets === "number" &&
    "reps" in item &&
    typeof item.reps === "number" &&
    "load_kg" in item &&
    typeof item.load_kg === "number"
  ) {
    return { sets: item.sets, reps: item.reps, loadKg: item.load_kg };
  }
  throw new HevyError(INVALID);
}

function parseExerciseResult(item: unknown): ExerciseResult {
  if (
    typeof item === "object" &&
    item !== null &&
    "title" in item &&
    typeof item.title === "string" &&
    "exercise" in item &&
    isNullableString(item.exercise) &&
    "timed" in item &&
    typeof item.timed === "boolean" &&
    "planned" in item &&
    "done" in item &&
    Array.isArray(item.done) &&
    "outcome" in item &&
    isOneOf(OUTCOMES, item.outcome)
  ) {
    const done: unknown[] = item.done;
    return {
      title: item.title,
      exercise: item.exercise,
      timed: item.timed,
      planned: parsePlanned(item.planned),
      done: done.map(parseDoneSet),
      outcome: item.outcome,
    };
  }
  throw new HevyError(INVALID);
}

function parseWorkout(item: unknown): HevyWorkoutSummary {
  if (
    typeof item === "object" &&
    item !== null &&
    "id" in item &&
    typeof item.id === "string" &&
    "title" in item &&
    typeof item.title === "string" &&
    "started_at" in item &&
    typeof item.started_at === "string" &&
    "ended_at" in item &&
    typeof item.ended_at === "string"
  ) {
    return {
      id: item.id,
      title: item.title,
      startedAt: item.started_at,
      endedAt: item.ended_at,
    };
  }
  throw new HevyError(INVALID);
}

export function parseLiftReview(body: unknown): LiftReview {
  if (
    typeof body === "object" &&
    body !== null &&
    "session_id" in body &&
    typeof body.session_id === "number" &&
    "on" in body &&
    typeof body.on === "string" &&
    "description" in body &&
    typeof body.description === "string" &&
    "state" in body &&
    isOneOf(SESSION_STATES, body.state) &&
    "profile" in body &&
    isOneOf(EQUIPMENT_PROFILES, body.profile) &&
    "workout" in body &&
    "garmin_id" in body &&
    isNullableNumber(body.garmin_id) &&
    "garmin_duration_s" in body &&
    isNullableNumber(body.garmin_duration_s) &&
    "marked_at" in body &&
    isNullableString(body.marked_at) &&
    "exercises" in body &&
    Array.isArray(body.exercises) &&
    "unlinked" in body &&
    Array.isArray(body.unlinked)
  ) {
    const exercises: unknown[] = body.exercises;
    const unlinked: unknown[] = body.unlinked;
    return {
      sessionId: body.session_id,
      on: body.on,
      description: body.description,
      state: body.state,
      profile: body.profile,
      workout: body.workout === null ? null : parseWorkout(body.workout),
      garminId: body.garmin_id,
      garminDurationS: body.garmin_duration_s,
      markedAt: body.marked_at,
      exercises: exercises.map(parseExerciseResult),
      unlinked: unlinked.map(parseWorkout),
    };
  }
  throw new HevyError(INVALID);
}

function parseWorkoutMove(item: unknown): WorkoutMove {
  if (
    typeof item === "object" &&
    item !== null &&
    "id" in item &&
    typeof item.id === "string" &&
    "title" in item &&
    typeof item.title === "string" &&
    "session" in item
  ) {
    return {
      id: item.id,
      title: item.title,
      session: parseActivitySession(item.session, HevyError),
    };
  }
  throw new HevyError(INVALID);
}

export function parseWorkoutLinkPreview(body: unknown): WorkoutLinkPreview {
  if (
    typeof body === "object" &&
    body !== null &&
    "workouts" in body &&
    Array.isArray(body.workouts)
  ) {
    const workouts: unknown[] = body.workouts;
    return {
      ...parseLinkPreview(body),
      workouts: workouts.map(parseWorkoutMove),
    };
  }
  throw new HevyError(INVALID);
}

function workoutLinkPath(workoutId: string): string {
  return `/api/hevy/workouts/${encodeURIComponent(workoutId)}/link`;
}

export const hevyClient: HevyClient = {
  get: async () =>
    parseHevyConnection(await requestJson("/api/hevy/connection", HevyError)),
  connect: async (apiKey) =>
    parseHevyConnection(
      await requestJson("/api/hevy/connection", HevyError, {
        method: "PUT",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ api_key: apiKey }),
      }),
    ),
  routines: async () =>
    parseHevyRoutines(await requestJson("/api/hevy/routines", HevyError)),
  review: async (sessionId) =>
    parseLiftReview(
      await requestJson(`/api/hevy/lifts/${String(sessionId)}`, HevyError),
    ),
  sendAgain: async (sessionId) =>
    parseHevyRoutines(
      await requestJson(
        `/api/hevy/routines/${String(sessionId)}/send`,
        HevyError,
        { method: "POST" },
      ),
    ),
  linkChoices: async (workoutId) =>
    parseLinkChoices(await requestJson(workoutLinkPath(workoutId), HevyError)),
  linkPreview: async (workoutId, sessionId) => {
    const query = sessionId === null ? "" : `?session_id=${String(sessionId)}`;
    return parseWorkoutLinkPreview(
      await requestJson(
        `${workoutLinkPath(workoutId)}/preview${query}`,
        HevyError,
      ),
    );
  },
  saveLink: async (workoutId, sessionId) =>
    parseWorkoutLinkPreview(
      await requestJson(workoutLinkPath(workoutId), HevyError, {
        method: "PUT",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ session_id: sessionId }),
      }),
    ),
};
