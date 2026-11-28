import { createContext, useContext, useEffect, useState } from "react";
import type { ReactElement, ReactNode } from "react";

import type { GarminClient, GarminConnection } from "./api";

export type GarminState =
  | { kind: "loading" }
  | { kind: "ready"; connection: GarminConnection }
  | { kind: "error"; message: string };

interface GarminContextValue {
  state: GarminState;
}

const GarminContext = createContext<GarminContextValue | null>(null);

interface GarminProviderProps {
  client: GarminClient;
  children: ReactNode;
}

/** Load the Garmin connection once and share it with every page. */
export function GarminProvider({
  client,
  children,
}: GarminProviderProps): ReactElement {
  const [state, setState] = useState<GarminState>({ kind: "loading" });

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
  }, [client]);

  return <GarminContext value={{ state }}>{children}</GarminContext>;
}

export function useGarmin(): GarminContextValue {
  const value = useContext(GarminContext);
  if (value === null) {
    throw new Error("useGarmin needs a GarminProvider.");
  }
  return value;
}

export function expiryWarning(daysLeft: number): string {
  if (daysLeft < 0) return "Garmin key expired";
  if (daysLeft === 0) return "Garmin key expires today";
  if (daysLeft === 1) return "Garmin key expires in 1 day";
  return `Garmin key expires in ${String(daysLeft)} days`;
}
