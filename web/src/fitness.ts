import { useEffect, useState } from "react";

import type { CurrentFitness, PlansClient } from "./api";

export type FitnessState =
  | { kind: "loading" }
  | { kind: "ready"; fitness: CurrentFitness }
  | { kind: "error"; message: string };

/** Current fitness, read while `enabled`, for example while the runner may add an event. */
export function useFitness(
  client: PlansClient,
  enabled: boolean,
): FitnessState {
  const [state, setState] = useState<FitnessState>({ kind: "loading" });

  useEffect(() => {
    if (!enabled) return;
    let active = true;
    client.fitness().then(
      (fitness) => {
        if (active) setState({ kind: "ready", fitness });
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
  }, [client, enabled]);

  return state;
}
