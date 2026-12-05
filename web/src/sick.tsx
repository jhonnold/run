import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useState,
} from "react";
import type { ReactElement, ReactNode } from "react";

import type { SickClient, SickState } from "./api";
import type { EntryView } from "./pages/EntryDialog";
import { useWaiting } from "./waiting";

interface SickContextValue {
  client: SickClient;
  /** The open sick entry and the limits. Null while they load, or when they fail to load. */
  sick: SickState | null;
  /** Counts the sick entries logged and ended, so that a page can read its data again. */
  version: number;
  /** The view of the open dialog, or null. */
  view: EntryView | null;
  /** Open the dialog: log sick, or be well again. */
  open: (view: EntryView) => void;
  close: () => void;
  saved: () => void;
}

const SickContext = createContext<SickContextValue | null>(null);

interface SickProviderProps {
  client: SickClient;
  children: ReactNode;
}

/** Load the sick entry for every page. After a save, the entry, the proposals that wait and
 * the pages that read the plan load again. */
export function SickProvider({
  client,
  children,
}: SickProviderProps): ReactElement {
  const { refresh } = useWaiting();
  const [sick, setSick] = useState<SickState | null>(null);
  const [version, setVersion] = useState(0);
  const [view, setView] = useState<EntryView | null>(null);

  useEffect(() => {
    let active = true;
    client.current().then(
      (loaded) => {
        if (active) setSick(loaded);
      },
      () => {
        if (active) setSick(null);
      },
    );
    return () => {
      active = false;
    };
  }, [client, version]);

  const close = useCallback(() => {
    setView(null);
  }, []);
  const saved = useCallback(() => {
    setView(null);
    setVersion((v) => v + 1);
    refresh();
  }, [refresh]);
  const value = useMemo(
    () => ({ client, sick, version, view, open: setView, close, saved }),
    [client, sick, version, view, close, saved],
  );
  return <SickContext.Provider value={value}>{children}</SickContext.Provider>;
}

export function useSick(): SickContextValue {
  const value = useContext(SickContext);
  if (value === null) {
    throw new Error("useSick needs a SickProvider.");
  }
  return value;
}
