import { useEffect, useState } from "react";

import type { Prediction, PredictionsClient } from "./api";

/**
 * The predicted range for an event distance, or null while it loads, with no distance, with no
 * prediction or when the request fails. A change of `refresh` reads it again. A range never shows
 * for a distance other than `distanceM`, even when an older request answers last.
 */
export function usePrediction(
  client: PredictionsClient,
  distanceM: number | null,
  refresh?: unknown,
): Prediction | null {
  const [state, setState] = useState<{
    distanceM: number;
    prediction: Prediction | null;
  } | null>(null);

  useEffect(() => {
    if (distanceM === null) return;
    let active = true;
    client.get(distanceM).then(
      (prediction) => {
        if (active) setState({ distanceM, prediction });
      },
      () => {
        if (active) setState({ distanceM, prediction: null });
      },
    );
    return () => {
      active = false;
    };
  }, [client, distanceM, refresh]);

  return state !== null && state.distanceM === distanceM
    ? state.prediction
    : null;
}
