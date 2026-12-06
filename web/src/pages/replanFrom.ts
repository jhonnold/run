import { useEffect, useState } from "react";

import type { BuildsClient } from "../api";

/**
 * The first day of the replan that built the pending plan, an ISO date; null when that plan is
 * not a replan or no plan waits. The days before it stay as they are.
 */
export function useReplanFrom(
  builds: BuildsClient,
  pendingId: number | null,
): string | null {
  const [replan, setReplan] = useState<{ planId: number; from: string } | null>(
    null,
  );
  useEffect(() => {
    if (pendingId === null) return;
    let active = true;
    builds.latest().then(
      (build) => {
        const planId = build?.planId ?? null;
        const from = build?.replanFrom ?? null;
        if (active && planId !== null && from !== null) {
          setReplan({ planId, from });
        }
      },
      () => undefined,
    );
    return () => {
      active = false;
    };
  }, [builds, pendingId]);
  return replan !== null && replan.planId === pendingId ? replan.from : null;
}
