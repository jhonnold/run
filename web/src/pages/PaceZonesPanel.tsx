import { useCallback, useEffect, useState } from "react";
import type { ReactElement } from "react";

import type { ActivitiesClient, PaceZones, PaceZonesClient } from "../api";
import { formatDate, formatDuration } from "../format";
import { useSettings } from "../settings";
import { LogResultDialog } from "./LogResultDialog";
import { ZONE_LABELS, ZoneCode, formatZone } from "./PaceZone";

export type ZonesState =
  | { kind: "loading" }
  | { kind: "ready"; zones: PaceZones | null }
  | { kind: "error"; message: string };

/** Load the pace zones once. The setter shows the zones after a new result. */
export function usePaceZones(
  client: PaceZonesClient,
): [ZonesState, (zones: PaceZones) => void] {
  const [state, setState] = useState<ZonesState>({ kind: "loading" });
  const setZones = useCallback((zones: PaceZones) => {
    setState({ kind: "ready", zones });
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
  return [state, setZones];
}

interface PaceZonesPanelProps {
  client: PaceZonesClient;
  activities: ActivitiesClient;
  state: ZonesState;
  onSaved: (zones: PaceZones) => void;
}

export function PaceZonesPanel({
  client,
  activities,
  state,
  onSaved,
}: PaceZonesPanelProps): ReactElement {
  const { units } = useSettings();
  const [logging, setLogging] = useState(false);
  const closeDialog = useCallback(() => {
    setLogging(false);
  }, []);

  return (
    <section className="card zones" aria-label="Pace zones">
      <details className="fold">
        <summary className="zones__head">
          <span className="label">Pace zones</span>
          {state.kind === "ready" && state.zones !== null && (
            <span className="muted zones__source">
              Calculated from {state.zones.result.name} ·{" "}
              {formatDate(state.zones.result.runOn)} ·{" "}
              {formatDuration(state.zones.result.durationS)}
            </span>
          )}
        </summary>
        {state.kind === "loading" && <p className="muted">Loading…</p>}
        {state.kind === "error" && <p role="alert">{state.message}</p>}
        {state.kind === "ready" && state.zones === null && (
          <p className="muted">
            Log a race or time trial to calculate your pace zones.
          </p>
        )}
        {state.kind === "ready" && state.zones !== null && (
          <>
            <ul className="zones__list">
              {state.zones.zones.map((zone) => (
                <li key={zone.name} className="zone">
                  <ZoneCode name={zone.name} />
                  <span className="zone__name">
                    {ZONE_LABELS[zone.name][1]}
                  </span>
                  <span className="zone__range">
                    {formatZone(zone, units.distance)} /{units.distance}
                  </span>
                </li>
              ))}
            </ul>
          </>
        )}
        {state.kind === "ready" && (
          <button
            type="button"
            className="link-button fold__action"
            onClick={() => {
              setLogging(true);
            }}
          >
            Log a race or time trial
          </button>
        )}
      </details>
      {logging && state.kind === "ready" && (
        <LogResultDialog
          client={client}
          activities={activities}
          current={state.zones}
          onClose={closeDialog}
          onSaved={(zones) => {
            onSaved(zones);
            setLogging(false);
          }}
        />
      )}
    </section>
  );
}
