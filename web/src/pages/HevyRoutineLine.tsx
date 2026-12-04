import type { ReactElement } from "react";

import { formatClock } from "../format";
import { useHevy } from "../hevy";
import type { RoutineStatus } from "../hevyApi";

const SENT_AT = new Intl.DateTimeFormat("en-US", {
  month: "short",
  day: "numeric",
  hour: "numeric",
  minute: "2-digit",
});

function lineText(routine: RoutineStatus): string {
  switch (routine.state) {
    case "sent":
      return routine.sentAt === null
        ? "In Hevy as a routine"
        : `In Hevy as a routine · sent ${SENT_AT.format(new Date(routine.sentAt))}`;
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
 * Whether the routine of a lifting session is in Hevy, as plain text. Nothing with no Hevy key
 * or for a session the app does not send.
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
      {lineText(routine)}
    </p>
  );
}
