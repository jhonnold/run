import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useRef,
  useState,
} from "react";
import type { ReactElement, ReactNode } from "react";

import type {
  Adjustment,
  AdjustmentStatus,
  RejectOutcome,
  WaitingClient,
} from "./api";
import { useSync } from "./sync";

interface WaitingContextValue {
  /** The proposals that wait for approval, oldest first. Empty while they load or fail. */
  waiting: Adjustment[];
  /** The suggestions from the health signals that wait for the runner, oldest first. They are
   * not proposals: no badge counts them. */
  suggestions: Adjustment[];
  /** Counts the runner's decisions, so that a page can read its data again after one. */
  revision: number;
  /** Approve a proposal. It throws the backend's sentence when the backend refuses. */
  approve: (id: number) => Promise<Adjustment>;
  /** Reject a proposal, with a note for a new one or null. It throws as `approve`. */
  reject: (id: number, note: string | null) => Promise<RejectOutcome>;
  /** Undo an applied or approved adjustment. It throws as `approve`. */
  undo: (id: number) => Promise<Adjustment>;
  /** The status of one adjustment in the log, for example the new proposal of a note. */
  status: (id: number) => Promise<AdjustmentStatus | null>;
  /** Ask for an adjustment in plain text, and give its id. It throws as `approve`. */
  ask: (text: string) => Promise<number>;
  /** One adjustment, for a running request. It counts as no decision. */
  get: (id: number) => Promise<Adjustment>;
  /** Cancel a running request. It throws as `approve`. */
  cancel: (id: number) => Promise<Adjustment>;
  /** Read the proposals and the pages again, for example when a request has ended. */
  refresh: () => void;
}

const WaitingContext = createContext<WaitingContextValue | null>(null);

/** How often the proposals refresh, so that one from a check in the background shows. */
export const REFRESH_MS = 60_000;

interface WaitingProviderProps {
  client: WaitingClient;
  children: ReactNode;
}

/** Load the waiting proposals for the badge and the cards: at the start, every minute, after
 * each sync and after each decision. A failed load shows none, with no alert, and the pages
 * render at once, before the proposals load. */
export function WaitingProvider({
  client,
  children,
}: WaitingProviderProps): ReactElement {
  const sync = useSync();
  const [rows, setRows] = useState<Adjustment[]>([]);
  // One list from the backend: the suggestions apart from the proposals.
  const [waiting, suggestions] = useMemo(
    () => [
      rows.filter((a) => a.trigger !== "health"),
      rows.filter((a) => a.trigger === "health"),
    ],
    [rows],
  );
  const [revision, setRevision] = useState(0);
  // Only the answer of the last load counts.
  const latest = useRef(0);
  const synced = useRef<string | null | undefined>(undefined);

  const load = useCallback(() => {
    latest.current += 1;
    const call = latest.current;
    client.list().then(
      (list) => {
        if (call === latest.current) setRows(list);
      },
      () => {
        if (call === latest.current) setRows([]);
      },
    );
  }, [client]);

  useEffect(() => {
    load();
    const timer = setInterval(load, REFRESH_MS);
    return () => {
      clearInterval(timer);
      latest.current += 1;
    };
  }, [load]);

  // A sync checks the triggers, so read the proposals again when the last sync changes.
  const lastSyncedAt =
    sync.state.kind === "ready" ? sync.state.status.lastSyncedAt : undefined;
  useEffect(() => {
    if (lastSyncedAt === undefined) return;
    if (synced.current !== undefined && synced.current !== lastSyncedAt) load();
    synced.current = lastSyncedAt;
  }, [load, lastSyncedAt]);

  const decide = useCallback(
    async <T,>(decision: () => Promise<T>): Promise<T> => {
      try {
        return await decision();
      } finally {
        setRevision((count) => count + 1);
        load();
      }
    },
    [load],
  );
  const approve = useCallback(
    (id: number) => decide(() => client.approve(id)),
    [client, decide],
  );
  const reject = useCallback(
    (id: number, note: string | null) => decide(() => client.reject(id, note)),
    [client, decide],
  );
  const undo = useCallback(
    (id: number) => decide(() => client.undo(id)),
    [client, decide],
  );

  const ask = useCallback(
    (text: string) => decide(() => client.ask(text)),
    [client, decide],
  );
  const cancel = useCallback(
    (id: number) => decide(() => client.cancel(id)),
    [client, decide],
  );
  const refresh = useCallback(() => {
    void decide(() => Promise.resolve());
  }, [decide]);

  const status = useCallback((id: number) => client.status(id), [client]);
  const get = useCallback((id: number) => client.get(id), [client]);
  const value = useMemo(
    () => ({
      waiting,
      suggestions,
      revision,
      approve,
      reject,
      undo,
      status,
      ask,
      get,
      cancel,
      refresh,
    }),
    [
      waiting,
      suggestions,
      revision,
      approve,
      reject,
      undo,
      status,
      ask,
      get,
      cancel,
      refresh,
    ],
  );
  return <WaitingContext value={value}>{children}</WaitingContext>;
}

export function useWaiting(): WaitingContextValue {
  const value = useContext(WaitingContext);
  if (value === null) {
    throw new Error("useWaiting needs a WaitingProvider.");
  }
  return value;
}

/** The number of waiting proposals on the Adjustments entry, or nothing at zero. */
export function WaitingBadge(): ReactElement | null {
  const count = useWaiting().waiting.length;
  if (count === 0) return null;
  return (
    <span className="nav-badge">
      <span aria-hidden="true">{count}</span>
      <span className="visually-hidden">, {count} waiting for approval</span>
    </span>
  );
}
