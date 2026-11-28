import { useEffect, useState } from "react";

import type { GarminClient, GarminConnection } from "./api";

export type GarminState =
  | { kind: "loading" }
  | { kind: "ready"; connection: GarminConnection }
  | { kind: "error"; message: string };

/** Load the Garmin connection once. The setter replaces it, for example after a new key. */
export function useGarminConnection(
  client: GarminClient,
): [GarminState, (connection: GarminConnection) => void] {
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

  return [
    state,
    (connection) => {
      setState({ kind: "ready", connection });
    },
  ];
}

export function expiryWarning(daysLeft: number): string {
  if (daysLeft < 0) return "Garmin key expired";
  if (daysLeft === 0) return "Garmin key expires today";
  if (daysLeft === 1) return "Garmin key expires in 1 day";
  return `Garmin key expires in ${String(daysLeft)} days`;
}
