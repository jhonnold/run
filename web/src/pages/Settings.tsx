import type { ReactElement } from "react";

import { formatDate } from "../format";
import type { GarminState } from "../garmin";

interface SettingsProps {
  garmin: GarminState;
}

export function Settings({ garmin }: SettingsProps): ReactElement {
  return (
    <>
      <h1 className="page-title">Settings</h1>
      <section className="card" aria-labelledby="connections">
        <h2 id="connections" className="label">
          Connections
        </h2>
        <GarminRow state={garmin} />
      </section>
    </>
  );
}

function GarminRow({ state }: { state: GarminState }): ReactElement {
  const warn = state.kind === "ready" && state.connection.expiresSoon;
  return (
    <div className={warn ? "row row--warn" : "row"}>
      <div className="row__text">
        <span className="row__title">Garmin Connect · Personal API</span>
        <GarminSummary state={state} />
      </div>
      {state.kind === "ready" && (
        <span className={warn ? "chip chip--warn" : "chip"}>
          {state.connection.connected ? "Connected" : "Not connected"}
        </span>
      )}
    </div>
  );
}

function GarminSummary({ state }: { state: GarminState }): ReactElement {
  switch (state.kind) {
    case "loading":
      return <span className="muted">Checking the connection…</span>;
    case "error":
      return <span role="alert">{state.message}</span>;
    case "ready": {
      const { expiresOn } = state.connection;
      if (expiresOn === null) {
        return <span className="muted">No API key yet.</span>;
      }
      return (
        <span className="muted">
          Connected · key expires {formatDate(expiresOn)}
        </span>
      );
    }
  }
}
