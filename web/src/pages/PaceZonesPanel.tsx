import { useEffect, useState } from "react";
import type { ReactElement } from "react";

import type {
  DistanceUnit,
  PaceZone,
  PaceZoneName,
  PaceZones,
  PaceZonesClient,
} from "../api";
import { formatDate, formatDuration, formatPacePerKm } from "../format";
import { useSettings } from "../settings";

type ZonesState =
  | { kind: "loading" }
  | { kind: "ready"; zones: PaceZones | null }
  | { kind: "error"; message: string };

/** The code, name and color of each zone. */
const ZONE_LABELS: Record<PaceZoneName, [string, string, string]> = {
  easy: ["E", "Easy", "#8fb4ff"],
  threshold: ["T", "Threshold", "var(--accent)"],
  interval: ["I", "Interval", "var(--warn)"],
  repetition: ["R", "Repetition", "var(--error)"],
};

/** Format a zone as its fast pace to its slow pace, for example "7:17–7:38". */
function formatZone(zone: PaceZone, unit: DistanceUnit): string {
  return `${formatPacePerKm(zone.fastSPerKm, unit)}–${formatPacePerKm(zone.slowSPerKm, unit)}`;
}

/** The code of a zone, such as "T", in the zone's color. */
function ZoneCode({ name }: { name: PaceZoneName }): ReactElement {
  return (
    <span className="zone__code" style={{ color: ZONE_LABELS[name][2] }}>
      {ZONE_LABELS[name][0]}
    </span>
  );
}

interface PaceZonesPanelProps {
  client: PaceZonesClient;
}

export function PaceZonesPanel({ client }: PaceZonesPanelProps): ReactElement {
  const { units } = useSettings();
  const [state, setState] = useState<ZonesState>({ kind: "loading" });

  useEffect(() => {
    let active = true;
    client.get().then(
      (zones) => {
        if (active) setState({ kind: "ready", zones });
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

  return (
    <section className="card zones" aria-label="Pace zones">
      <span className="label">Pace zones</span>
      {state.kind === "loading" && <p className="muted">Loading…</p>}
      {state.kind === "error" && <p role="alert">{state.message}</p>}
      {state.kind === "ready" && state.zones === null && (
        <p className="muted">
          Log a race or time trial to calculate your pace zones.
        </p>
      )}
      {state.kind === "ready" && state.zones !== null && (
        <>
          <p className="muted zones__source">
            Calculated from {state.zones.result.name} ·{" "}
            {formatDate(state.zones.result.runOn)} ·{" "}
            {formatDuration(state.zones.result.durationS)}
          </p>
          <ul className="zones__list">
            {state.zones.zones.map((zone) => (
              <li key={zone.name} className="zone">
                <ZoneCode name={zone.name} />
                <span className="zone__name">{ZONE_LABELS[zone.name][1]}</span>
                <span className="zone__range">
                  {formatZone(zone, units.distance)} /{units.distance}
                </span>
              </li>
            ))}
          </ul>
        </>
      )}
    </section>
  );
}
