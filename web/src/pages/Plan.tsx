import type { ReactElement } from "react";

import type { PaceZonesClient } from "../api";
import { PaceZonesPanel } from "./PaceZonesPanel";

interface PlanProps {
  paceZones: PaceZonesClient;
}

/** The Plan route before the event plan: the pace zones only. */
export function Plan({ paceZones }: PlanProps): ReactElement {
  return (
    <>
      <h1 className="page-title">Plan</h1>
      <p className="muted">The full plan comes with the event plan.</p>
      <PaceZonesPanel client={paceZones} />
    </>
  );
}
