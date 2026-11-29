import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useState,
} from "react";
import type { ReactElement, ReactNode } from "react";

import type { SyncClient, SyncStatus } from "./api";
import { formatAge } from "./format";

export type SyncState =
  | { kind: "loading" }
  | { kind: "ready"; status: SyncStatus }
  | { kind: "error"; message: string };

interface SyncContextValue {
  state: SyncState;
  /** The time that ages are counted to. It moves on every minute. */
  now: Date;
  syncing: boolean;
  /** Why the last Sync now could not start, for example with no key. */
  syncNowError: string | null;
  syncNow: () => Promise<void>;
}

const SyncContext = createContext<SyncContextValue | null>(null);

/** How often the status and the clock refresh, so the poller's syncs show. */
const REFRESH_MS = 60_000;

interface SyncProviderProps {
  client: SyncClient;
  clock: () => Date;
  children: ReactNode;
}

function messageOf(error: unknown): string {
  return error instanceof Error ? error.message : "Unknown error.";
}

/** Load the Garmin sync status, refresh it every minute and share it with every page. */
export function SyncProvider({
  client,
  clock,
  children,
}: SyncProviderProps): ReactElement {
  const [state, setState] = useState<SyncState>({ kind: "loading" });
  const [now, setNow] = useState(clock);
  const [syncing, setSyncing] = useState(false);
  const [syncNowError, setSyncNowError] = useState<string | null>(null);

  useEffect(() => {
    let active = true;
    const load = (): void => {
      client.get().then(
        (status) => {
          if (active) setState({ kind: "ready", status });
        },
        (error: unknown) => {
          if (active) setState({ kind: "error", message: messageOf(error) });
        },
      );
    };
    load();
    const timer = setInterval(() => {
      setNow(clock());
      load();
    }, REFRESH_MS);
    return () => {
      active = false;
      clearInterval(timer);
    };
  }, [client, clock]);

  const syncNow = useCallback(async () => {
    setSyncing(true);
    setSyncNowError(null);
    try {
      const status = await client.syncNow();
      setState({ kind: "ready", status });
      setNow(clock());
    } catch (error) {
      setSyncNowError(messageOf(error));
    } finally {
      setSyncing(false);
    }
  }, [client, clock]);

  const value = useMemo(
    () => ({ state, now, syncing, syncNowError, syncNow }),
    [state, now, syncing, syncNowError, syncNow],
  );
  return <SyncContext value={value}>{children}</SyncContext>;
}

export function useSync(): SyncContextValue {
  const value = useContext(SyncContext);
  if (value === null) {
    throw new Error("useSync needs a SyncProvider.");
  }
  return value;
}

/** The sync line of the navigation, or null while it loads. */
export function syncSummary(state: SyncState, now: Date): string | null {
  if (state.kind === "loading") return null;
  if (state.kind === "error") return "Garmin sync status unavailable";
  const { failed, lastSyncedAt } = state.status;
  if (failed) return "Garmin sync failed";
  if (lastSyncedAt === null) return "Garmin not synced yet";
  const age = formatAge(lastSyncedAt, now);
  return age === "now" ? "Garmin synced just now" : `Garmin synced ${age} ago`;
}
