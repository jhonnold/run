import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useState,
} from "react";
import type { ReactElement, ReactNode } from "react";

import type { NigglesClient, SickClient, SickState } from "./api";
import type { EntryView } from "./pages/EntryDialog";
import { useSync } from "./sync";
import { useWaiting } from "./waiting";
import { fromIsoDate, isoDate } from "./weeks";

/** A day of a sick entry, a day of the ramp after one, or neither. */
export type SickDay = "sick" | "ramp" | null;

interface SickContextValue {
  client: SickClient;
  /** The niggles: their dialog and pages share the entry dialog and the version. */
  niggles: NigglesClient;
  /** The open sick entry and the limits. Null while they load, or when they fail to load. */
  sick: SickState | null;
  /** Counts the sick entries logged and ended, so that a page can read its data again. */
  version: number;
  /** What the day is, as of today: a day of a sick entry, or of the ramp while it lasts. */
  dayOf: (on: string) => SickDay;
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
  niggles: NigglesClient;
  children: ReactNode;
}

function addDays(on: string, days: number): string {
  const day = fromIsoDate(on);
  day.setDate(day.getDate() + days);
  return isoDate(day);
}

/** Load the sick entry for every page. After a save, the entry, the proposals that wait and
 * the pages that read the plan load again. */
export function SickProvider({
  client,
  niggles,
  children,
}: SickProviderProps): ReactElement {
  const { refresh } = useWaiting();
  const today = isoDate(useSync().now);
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

  const dayOf = useCallback(
    (on: string): SickDay => {
      if (sick === null) return null;
      const { open, last, limits } = sick;
      if (open !== null && open.startsOn <= on && on <= today) return "sick";
      const ended = last?.endsOn ?? null;
      if (last === null || ended === null) return null;
      if (last.startsOn <= on && on <= ended) return "sick";
      // The ramp days while they last.
      const end = addDays(ended, limits.rampDays);
      return ended < on && on <= end && today <= end ? "ramp" : null;
    },
    [sick, today],
  );
  const close = useCallback(() => {
    setView(null);
  }, []);
  const saved = useCallback(() => {
    setView(null);
    setVersion((v) => v + 1);
    refresh();
  }, [refresh]);
  const value = useMemo(
    () => ({
      client,
      niggles,
      sick,
      version,
      dayOf,
      view,
      open: setView,
      close,
      saved,
    }),
    [client, niggles, sick, version, dayOf, view, close, saved],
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

/** What the day of a plan session is; null outside a `SickProvider`. */
export function useSickDay(on: string | undefined): SickDay {
  const value = useContext(SickContext);
  return value === null || on === undefined ? null : value.dayOf(on);
}

/** Whether the ramp after the last sick entry eased the run `id`, while the ramp lasts; false
 * outside a `SickProvider`. A run that the ramp left as it is reads no "Ramp". */
export function useRampEased(
  id: number | null | undefined,
  on: string | undefined,
): boolean {
  const value = useContext(SickContext);
  if (value === null || on === undefined || id === null || id === undefined)
    return false;
  return (
    value.dayOf(on) === "ramp" &&
    (value.sick?.last?.eased.includes(id) ?? false)
  );
}
