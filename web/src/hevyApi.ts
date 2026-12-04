import { INVALID, requestJson } from "./api";

/** Whether a Hevy key is stored. The key itself never comes back from the backend. */
export interface HevyConnection {
  connected: boolean;
  /** The ISO time in UTC at which the key was stored, or null. */
  connectedAt: string | null;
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

export interface HevyClient {
  get: () => Promise<HevyConnection>;
  /** Check the key with Hevy. The backend stores it only when Hevy accepts it. */
  connect: (apiKey: string) => Promise<HevyConnection>;
  routines: () => Promise<HevyRoutines>;
}

export class HevyError extends Error {
  override name = "HevyError";
}

const ROUTINE_STATES: readonly unknown[] = ["sent", "waiting", "failed"];

function isRoutineState(value: unknown): value is RoutineState {
  return ROUTINE_STATES.includes(value);
}

function isNullableString(value: unknown): value is string | null {
  return typeof value === "string" || value === null;
}

export function parseHevyConnection(body: unknown): HevyConnection {
  if (
    typeof body === "object" &&
    body !== null &&
    "connected" in body &&
    typeof body.connected === "boolean" &&
    "connected_at" in body &&
    isNullableString(body.connected_at)
  ) {
    return { connected: body.connected, connectedAt: body.connected_at };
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
};
