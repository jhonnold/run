import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useState,
} from "react";
import type { ReactElement, ReactNode } from "react";

import type { SettingsClient, Units } from "./api";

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
