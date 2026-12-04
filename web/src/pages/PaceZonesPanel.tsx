import { useCallback, useEffect, useState } from "react";
import type { ReactElement } from "react";

import type { ActivitiesClient, PaceZones, PaceZonesClient } from "../api";
import { formatDate, formatDuration } from "../format";
import { useSettings } from "../settings";
import { LogResultDialog } from "./LogResultDialog";
import { ZONE_LABELS, ZoneCode, formatZone } from "./PaceZone";

type ZonesState =
  | { kind: "loading" }
  | { kind: "ready"; zones: PaceZones | null }
  | { kind: "error"; message: string };

interface PaceZonesPanelProps {
  client: PaceZonesClient;
  activities: ActivitiesClient;
}

export function PaceZonesPanel({
  client,
  activities,
}: PaceZonesPanelProps): ReactElement {
  const { units } = useSettings();
  const [state, setState] = useState<ZonesState>({ kind: "loading" });
  const [logging, setLogging] = useState(false);
  const closeDialog = useCallback(() => {
    setLogging(false);
  }, []);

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
      <div className="zones__head">
        <span className="label">Pace zones</span>
        {state.kind === "ready" && (
          <button
            type="button"
            className="link-button"
            onClick={() => {
              setLogging(true);
            }}
          >
            Log a race or time trial
          </button>
        )}
      </div>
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
      {logging && state.kind === "ready" && (
        <LogResultDialog
          client={client}
          activities={activities}
          current={state.zones}
          onClose={closeDialog}
          onSaved={(zones) => {
            setState({ kind: "ready", zones });
            setLogging(false);
          }}
        />
      )}
    </section>
  );
}
