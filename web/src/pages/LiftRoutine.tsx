import { useState } from "react";
import type { ReactElement } from "react";

import type { LiftingSession } from "../api";
import { useHevy } from "../hevy";
import { useSync } from "../sync";
import { isoDate } from "../weeks";
import { lineText } from "./HevyRoutineLine";

function messageOf(failure: unknown): string {
  return failure instanceof Error ? failure.message : "Unknown error.";
}

/**
 * The routine of the lifting session in Hevy, and "Send again now" for a planned session from
 * today on. Nothing with no Hevy key.
 */
export function LiftRoutine({
  lift,
}: {
  lift: LiftingSession;
}): ReactElement | null {
  const { state, routines, sendAgain } = useHevy();
  const { now } = useSync();
  const [busy, setBusy] = useState(false);
  const [sent, setSent] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const { id } = lift;
  if (id === null || state.kind !== "ready" || !state.connection.connected) {
    return null;
  }
  const routine = routines.get(id);
  const sendable = lift.state === "planned" && lift.on >= isoDate(now);

  function send(sessionId: number): void {
    setBusy(true);
    setSent(false);
    setError(null);
    sendAgain(sessionId).then(
      () => {
        setBusy(false);
        setSent(true);
      },
      (failure: unknown) => {
        setBusy(false);
        setError(messageOf(failure));
      },
    );
  }

  return (
    <section aria-label="Routine in Hevy" className="card linked-session">
      <div className="section-head section-head--inset">
        <h2 className="label">Lifting session in Hevy</h2>
      </div>
      <p
        className={
          routine?.state === "failed" ? "hevy-line hevy-line--warn" : "muted"
        }
      >
        {routine === undefined ? "Not sent to Hevy." : lineText(routine)}
      </p>
      {sendable && (
        <div className="linked-session__actions">
          <button
            type="button"
            className="button"
            disabled={busy}
            onClick={() => {
              send(id);
            }}
          >
            {busy ? "Sending…" : "Send again now"}
          </button>
        </div>
      )}
      {sent && routine?.state !== "failed" && (
        <p className="muted" role="status">
          Hevy gets the routine again now.
        </p>
      )}
      {error !== null && (
        <p role="alert" className="form-error">
          {error}
        </p>
      )}
    </section>
  );
}
