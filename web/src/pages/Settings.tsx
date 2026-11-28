import { useState } from "react";
import type { ReactElement } from "react";

import { formatDate } from "../format";
import type { GarminState } from "../garmin";
import { useGarmin } from "../garmin";
import { GarminKeyForm } from "../shell/GarminKeyForm";

export function Settings(): ReactElement {
  const { state } = useGarmin();
  return (
    <>
      <h1 className="page-title">Settings</h1>
      <section className="card" aria-labelledby="connections">
        <h2 id="connections" className="label">
          Connections
        </h2>
        <GarminRow state={state} />
      </section>
    </>
  );
}

function GarminRow({ state }: { state: GarminState }): ReactElement {
  const [replacing, setReplacing] = useState(false);
  const warn = state.kind === "ready" && state.connection.expiresSoon;
  const connected = state.kind === "ready" && state.connection.connected;
  return (
    <div className={warn ? "row row--warn" : "row"}>
      <div className="row__text">
        <span className="row__title">Garmin Connect · Personal API</span>
        <GarminSummary state={state} />
      </div>
      {state.kind === "ready" && (
        <div className="row__actions">
          <span className={warn ? "chip chip--warn" : "chip"}>
            {connected ? "Connected" : "Not connected"}
          </span>
          {!replacing && (
            <button
              type="button"
              className="button"
              onClick={() => {
                setReplacing(true);
              }}
            >
              {connected ? "Replace key" : "Add key"}
            </button>
          )}
        </div>
      )}
      {replacing && (
        <GarminKeyForm
          onConnected={() => {
            setReplacing(false);
          }}
        />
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
