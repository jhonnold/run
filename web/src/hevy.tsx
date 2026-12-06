import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useState,
} from "react";
import type { ReactElement, ReactNode } from "react";

import type { HevyClient, HevyConnection, RoutineStatus } from "./hevyApi";

/** How often the routines are read again: the backend sends about once a minute. */
export const ROUTINE_POLL_MS = 60_000;
/** After "send again", the routines are read this often, at most SEND_POLLS times, until the
 * routine of the session changes. */
export const SEND_POLL_MS = 2_000;
export const SEND_POLLS = 15;

function sameRoutine(
  before: RoutineStatus | undefined,
  after: RoutineStatus | undefined,
): boolean {
  return JSON.stringify(before) === JSON.stringify(after);
}

function wait(ms: number): Promise<void> {
  return new Promise((resolve) => setTimeout(resolve, ms));
}

export type HevyState =
  | { kind: "loading" }
  | { kind: "ready"; connection: HevyConnection }
  | { kind: "error"; message: string };

interface HevyContextValue {
  state: HevyState;
  /** The routine of each lifting session, by session id. Empty with no key. */
  routines: ReadonlyMap<number, RoutineStatus>;
  /** Check a key with Hevy and store it. On success every page sees the new connection. */
  connect: (apiKey: string) => Promise<HevyConnection>;
  /** Read the connection again, after a read that failed. */
  retry: () => void;
  /** Read the routines again now, after a change to the plan or the key. */
  refresh: () => void;
  /** Send the routine of a lifting session now. It resolves once the routines read again show
   * the session's routine changed by the send, or after SEND_POLLS reads. A refusal is
   * thrown. */
  sendAgain: (sessionId: number) => Promise<void>;
}

const HevyContext = createContext<HevyContextValue | null>(null);

interface HevyProviderProps {
  client: HevyClient;
  children: ReactNode;
}

/**
 * Load the Hevy connection once and, only with a key, the routines every minute. With no key
 * it makes one request and shows nothing new.
 */
export function HevyProvider({
  client,
  children,
}: HevyProviderProps): ReactElement {
  const [state, setState] = useState<HevyState>({ kind: "loading" });
  const [attempt, setAttempt] = useState(0);
  const [reads, setReads] = useState(0);
  const [routines, setRoutines] = useState<ReadonlyMap<number, RoutineStatus>>(
    new Map(),
  );
  const connected = state.kind === "ready" && state.connection.connected;

  useEffect(() => {
    let active = true;
    client.get().then(
      (connection) => {
        if (active) setState({ kind: "ready", connection });
      },
      (error: unknown) => {
        if (active) {
          const message =
            error instanceof Error ? error.message : "Unknown error.";
          setState({ kind: "error", message });
        }
      },
    );
    return () => {
      active = false;
    };
  }, [client, attempt]);

  useEffect(() => {
    if (!connected) return;
    let active = true;
    function load(): void {
      client.routines().then(
        (body) => {
          if (active) {
            setRoutines(
              new Map(body.routines.map((item) => [item.sessionId, item])),
            );
          }
        },
        () => {
          // Keep the last routines; the next read tries again.
        },
      );
    }
    load();
    const timer = setInterval(load, ROUTINE_POLL_MS);
    return () => {
      active = false;
      clearInterval(timer);
    };
  }, [client, connected, reads]);

  const refresh = useCallback(() => {
    setReads((count) => count + 1);
  }, []);

  const connect = useCallback(
    async (apiKey: string) => {
      const connection = await client.connect(apiKey);
      setState({ kind: "ready", connection });
      refresh();
      return connection;
    },
    [client, refresh],
  );
  const sendAgain = useCallback(
    async (sessionId: number) => {
      const find = (list: RoutineStatus[]): RoutineStatus | undefined =>
        list.find((item) => item.sessionId === sessionId);
      const before = find((await client.sendAgain(sessionId)).routines);
      for (let poll = 0; poll < SEND_POLLS; poll += 1) {
        await wait(SEND_POLL_MS);
        const body = await client.routines().catch(() => null);
        if (body === null) continue;
        setRoutines(
          new Map(body.routines.map((item) => [item.sessionId, item])),
        );
        if (!sameRoutine(before, find(body.routines))) return;
      }
    },
    [client],
  );
  const retry = useCallback(() => {
    setState({ kind: "loading" });
    setAttempt((count) => count + 1);
  }, []);
  const value = useMemo(
    () => ({ state, routines, connect, retry, refresh, sendAgain }),
    [state, routines, connect, retry, refresh, sendAgain],
  );

  return <HevyContext value={value}>{children}</HevyContext>;
}

export function useHevy(): HevyContextValue {
  const value = useContext(HevyContext);
  if (value === null) {
    throw new Error("useHevy needs a HevyProvider.");
  }
  return value;
}
