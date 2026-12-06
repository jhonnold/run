import type { ReactElement } from "react";
import { Link } from "react-router";

import { formatClock, formatDateClock } from "../format";
import { useHevy } from "../hevy";
import type { RoutineStatus } from "../hevyApi";

/** "In Hevy as a routine · sent Nov 30, 8:02 PM", or why the routine is not in Hevy. */
export function lineText(routine: RoutineStatus): string {
  switch (routine.state) {
    case "sent":
      return routine.sentAt === null
        ? "In Hevy as a routine"
        : `In Hevy as a routine · sent ${formatDateClock(routine.sentAt)}`;
    case "waiting":
      return "Sending to Hevy…";
    case "failed": {
      const retry =
        routine.retryAt === null
          ? ""
          : ` · retries at ${formatClock(routine.retryAt)}`;
      return `Not in Hevy · ${routine.error ?? "The send failed."}${retry}`;
    }
  }
}

/**
 * Whether the routine of a lifting session is in Hevy. Once sent, the line links to the
 * session's page. Nothing with no Hevy key or for a session the app does not send.
 */
export function HevyRoutineLine({
  sessionId,
}: {
  sessionId: number;
}): ReactElement | null {
  const { routines } = useHevy();
  const routine = routines.get(sessionId);
  if (routine === undefined) return null;
  const warn = routine.state === "failed";
  return (
    <p className={warn ? "muted hevy-line hevy-line--warn" : "muted hevy-line"}>
      {routine.state === "sent" ? (
        <Link to={`/lifts/${String(sessionId)}`}>{lineText(routine)}</Link>
      ) : (
        lineText(routine)
      )}
    </p>
  );
}
