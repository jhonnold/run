import { useId, useState } from "react";
import type { ReactElement, SubmitEvent } from "react";

import { formatDate, formatDateClock } from "../format";
import type { HevyState } from "../hevy";
import { useHevy } from "../hevy";
import { isoDate } from "../weeks";

/** The Hevy row of the Connections card: the connection, and a form for the key. */
export function HevyRow(): ReactElement {
  const { state, retry } = useHevy();
  const [replacing, setReplacing] = useState(false);
  const connected = state.kind === "ready" && state.connection.connected;
  return (
    <div className="row">
      <div className="row__text">
        <span className="row__title">
          Hevy <span className="muted">· version 1.1</span>
        </span>
        <HevySummary state={state} />
      </div>
      {state.kind === "ready" && (
        <div className="row__actions">
          <span className="chip">
            {connected ? "Connected" : "Not connected"}
          </span>
          {connected && !replacing && (
            <button
              type="button"
              className="button"
              onClick={() => {
                setReplacing(true);
              }}
            >
              Replace Hevy key
            </button>
          )}
        </div>
      )}
      {state.kind === "error" && (
        <div className="row__actions">
          <button type="button" className="button" onClick={retry}>
            Try again
          </button>
        </div>
      )}
      {state.kind === "ready" && (!connected || replacing) && (
        <HevyKeyForm
          onConnected={() => {
            setReplacing(false);
          }}
        />
      )}
    </div>
  );
}

function HevySummary({ state }: { state: HevyState }): ReactElement {
  switch (state.kind) {
    case "loading":
      return <span className="muted">Checking the connection…</span>;
    case "error":
      return <span role="alert">{state.message}</span>;
    case "ready": {
      const { connectedAt } = state.connection;
      if (connectedAt === null) {
        return (
          <span className="muted">
            Send lifting sessions as routines and read completed workouts. Needs
            a Hevy Pro API key.
          </span>
        );
      }
      const { workoutsReadAt, workoutsError } = state.connection;
      return (
        <>
          <span className="muted">
            Connected {formatDate(isoDate(new Date(connectedAt)))} · sends each
            planned lifting session as a routine
          </span>
          {workoutsReadAt !== null && (
            <span className="muted">
              Hevy workouts read {formatDateClock(workoutsReadAt)}
            </span>
          )}
          {workoutsError !== null && (
            <span className="hevy-line--warn">
              Hevy workouts could not be read: {workoutsError}
            </span>
          )}
        </>
      );
    }
  }
}

function HevyKeyForm({
  onConnected,
}: {
  onConnected: () => void;
}): ReactElement {
  const { connect } = useHevy();
  const id = useId();
  const [apiKey, setApiKey] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  function submit(event: SubmitEvent<HTMLFormElement>): void {
    event.preventDefault();
    setBusy(true);
    setError(null);
    connect(apiKey).then(
      () => {
        setBusy(false);
        onConnected();
      },
      (failure: unknown) => {
        setBusy(false);
        setError(failure instanceof Error ? failure.message : "Unknown error.");
      },
    );
  }

  return (
    <form className="key-form" onSubmit={submit}>
      <div className="field">
        <label htmlFor={`${id}-key`}>Hevy API key</label>
        <input
          id={`${id}-key`}
          className="input"
          type="password"
          autoComplete="off"
          required
          value={apiKey}
          onChange={(event) => {
            setApiKey(event.target.value);
          }}
        />
      </div>
      <div className="key-form__actions">
        <button type="submit" className="button" disabled={busy}>
          {busy ? "Checking…" : "Connect Hevy"}
        </button>
        {error !== null && (
          <span role="alert" className="key-form__error">
            {error}
          </span>
        )}
      </div>
    </form>
  );
}
