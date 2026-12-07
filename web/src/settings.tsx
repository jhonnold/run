import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useState,
} from "react";
import type { ReactElement, ReactNode } from "react";

import type {
  Baseline,
  ExerciseChoice,
  HomeGym,
  RestTimers,
  SettingsClient,
  Units,
  WeeklyTemplate,
} from "./api";

export const DEFAULT_UNITS: Units = { distance: "mi", weight: "lb" };

interface SettingsContextValue {
  /** The runner's units. Until they load, or when they fail to load, the defaults. */
  units: Units;
  /** Save the units. On success every page sees them. */
  saveUnits: (units: Units) => Promise<Units>;
  client: SettingsClient;
}

const SettingsContext = createContext<SettingsContextValue | null>(null);

interface SettingsProviderProps {
  client: SettingsClient;
  children: ReactNode;
}

/** Load the units once and share them with every page. */
export function SettingsProvider({
  client,
  children,
}: SettingsProviderProps): ReactElement {
  const [units, setUnits] = useState<Units>(DEFAULT_UNITS);

  useEffect(() => {
    let active = true;
    client.getUnits().then(
      (loaded) => {
        if (active) setUnits(loaded);
      },
      () => {
        // Keep the defaults. The pages that edit settings show the error.
      },
    );
    return () => {
      active = false;
    };
  }, [client]);

  const saveUnits = useCallback(
    async (next: Units) => {
      const saved = await client.saveUnits(next);
      setUnits(saved);
      return saved;
    },
    [client],
  );
  const value = useMemo(
    () => ({ units, saveUnits, client }),
    [units, saveUnits, client],
  );

  return <SettingsContext value={value}>{children}</SettingsContext>;
}

export function useSettings(): SettingsContextValue {
  const value = useContext(SettingsContext);
  if (value === null) {
    throw new Error("useSettings needs a SettingsProvider.");
  }
  return value;
}

/** A value that the page loads once and can change before it saves. */
export type Draft<T> =
  | { kind: "loading" }
  | { kind: "ready"; value: T }
  | { kind: "error"; message: string };

/** Load a value once, as a draft. `load` must keep its identity between renders. */
export function useDraft<T>(
  load: () => Promise<T>,
): [Draft<T>, (value: T) => void] {
  const [state, setState] = useState<Draft<T>>({ kind: "loading" });

  useEffect(() => {
    let active = true;
    load().then(
      (value) => {
        if (active) setState({ kind: "ready", value });
      },
      (error: unknown) => {
        if (active) setState({ kind: "error", message: errorText(error) });
      },
    );
    return () => {
      active = false;
    };
  }, [load]);

  const change = useCallback((value: T) => {
    setState({ kind: "ready", value });
  }, []);
  return [state, change];
}

export function useWeeklyTemplateDraft(): [
  Draft<WeeklyTemplate>,
  (template: WeeklyTemplate) => void,
] {
  const { client } = useSettings();
  return useDraft(useCallback(() => client.getWeeklyTemplate(), [client]));
}

export function useHomeGymDraft(): [
  Draft<HomeGym>,
  (homeGym: HomeGym) => void,
] {
  const { client } = useSettings();
  return useDraft(useCallback(() => client.getHomeGym(), [client]));
}

export function useExerciseListDraft(): [
  Draft<ExerciseChoice[]>,
  (exercises: ExerciseChoice[]) => void,
] {
  const { client } = useSettings();
  return useDraft(useCallback(() => client.getExercises(), [client]));
}

export function useRestTimersDraft(): [
  Draft<RestTimers>,
  (timers: RestTimers) => void,
] {
  const { client } = useSettings();
  return useDraft(useCallback(() => client.getRestTimers(), [client]));
}

export function useBaselineDraft(): [
  Draft<Baseline>,
  (baseline: Baseline) => void,
] {
  const { client } = useSettings();
  return useDraft(useCallback(() => client.getBaseline(), [client]));
}

interface Save {
  busy: boolean;
  error: string | null;
  /** Run the work, then `done` when it succeeds. On a failure, keep its message. */
  save: (work: () => Promise<unknown>, done?: () => void) => void;
}

export function useSave(): Save {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const save = useCallback(
    (work: () => Promise<unknown>, done?: () => void) => {
      setBusy(true);
      setError(null);
      work().then(
        () => {
          setBusy(false);
          done?.();
        },
        (failure: unknown) => {
          setBusy(false);
          setError(errorText(failure));
        },
      );
    },
    [],
  );
  return { busy, error, save };
}

function errorText(error: unknown): string {
  return error instanceof Error ? error.message : "Unknown error.";
}
