import { useEffect, useState } from "react";
import type { ReactElement } from "react";

import type { Health, HealthClient } from "../api";

type HealthState =
  | { kind: "loading" }
  | { kind: "ready"; health: Health }
  | { kind: "error"; message: string };

interface TodayProps {
  getHealth: HealthClient;
}

export function Today({ getHealth }: TodayProps): ReactElement {
  const [state, setState] = useState<HealthState>({ kind: "loading" });

  useEffect(() => {
    let active = true;
    getHealth().then(
      (health) => {
        if (active) setState({ kind: "ready", health });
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
  }, [getHealth]);

  return (
    <>
      <h1 className="page-title">Today</h1>
      <p className="muted">This page comes in a later ticket.</p>
      <HealthStatus state={state} />
    </>
  );
}

function HealthStatus({ state }: { state: HealthState }): ReactElement {
  switch (state.kind) {
    case "loading":
      return <p>Checking the backend…</p>;
    case "ready":
      return (
        <p>
          Backend: <strong>{state.health.status}</strong> (schema{" "}
          {state.health.schemaRevision})
        </p>
      );
    case "error":
      return <p role="alert">Backend unavailable. {state.message}</p>;
  }
}
