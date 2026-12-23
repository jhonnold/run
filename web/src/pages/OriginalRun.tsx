import { useId } from "react";
import type { ReactElement } from "react";

import type { DistanceUnit, OriginalRun as Original, PaceZones } from "../api";
import { formatDay } from "../format";
import { RUN_TYPES, inUnit, paceRange } from "./DetailWindow";
import { RunSteps } from "./RunSteps";
import { ZONE_LABELS, ZoneCode } from "./PaceZone";

/** "Was: Long run 12.0 mi": the run from before a disruption changed it. */
export function wasText(original: Original, unit: DistanceUnit): string {
  return `Was: ${RUN_TYPES[original.runType][1]} ${inUnit(original.distanceM, unit)}`;
}

/** "Carried from Sun Dec 27": the day that a carried run comes from. */
export function carriedText(from: string): string {
  return `Carried from ${formatDay(from).replace(",", "")}`;
}

/** The run from before a disruption, in the session dialog: its size, description, pace zone
 * with the range now, and steps. */
export function OriginalRun({
  original,
  zones,
  unit,
}: {
  original: Original;
  zones: PaceZones | null;
  unit: DistanceUnit;
}): ReactElement {
  const id = useId();
  const range = paceRange(original, zones, unit);
  return (
    <section className="original-run" aria-labelledby={id}>
      <h3 id={id} className="original-run__head">
        {wasText(original, unit)}
      </h3>
      {original.description !== "" && <p>{original.description}</p>}
      <p className="muted">
        <ZoneCode name={original.paceZone} />{" "}
        {range ?? ZONE_LABELS[original.paceZone][1]}
      </p>
      <RunSteps session={original} zones={zones} unit={unit} />
    </section>
  );
}
