import type { ReactElement } from "react";

import type { DistanceUnit, PaceZone, PaceZoneName } from "../api";
import { formatPacePerKm } from "../format";

/** The code, name and color of each zone. */
export const ZONE_LABELS: Record<PaceZoneName, [string, string, string]> = {
  easy: ["E", "Easy", "#8fb4ff"],
  threshold: ["T", "Threshold", "var(--accent)"],
  interval: ["I", "Interval", "var(--warn)"],
  repetition: ["R", "Repetition", "var(--error)"],
};

/** Format a zone as its fast pace to its slow pace, for example "7:17–7:38". */
export function formatZone(zone: PaceZone, unit: DistanceUnit): string {
  return `${formatPacePerKm(zone.fastSPerKm, unit)}–${formatPacePerKm(zone.slowSPerKm, unit)}`;
}

/** The code of a zone, such as "T", in the zone's color. */
export function ZoneCode({ name }: { name: PaceZoneName }): ReactElement {
  return (
    <span className="zone__code" style={{ color: ZONE_LABELS[name][2] }}>
      {ZONE_LABELS[name][0]}
    </span>
  );
}
