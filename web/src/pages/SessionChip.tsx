import type { ReactElement } from "react";

import type { ListedActivity, SessionState } from "../api";

/**
 * The chip text of each session state: "plan" on the Plan and Today pages, "activity" on the
 * Activities page and the review. A planned session has no chip.
 */
const LABELS = {
  plan: {
    planned: null,
    completed: "Done",
    partial: "Partial",
    missed: "Missed",
    skipped: "Skipped",
  },
  activity: {
    planned: null,
    completed: "Completed",
    partial: "Partial",
    missed: "Missed",
    skipped: "Skipped",
  },
} as const satisfies Record<string, Record<SessionState, string | null>>;

interface SessionChipProps {
  state: SessionState;
  labels: keyof typeof LABELS;
}

/**
 * The state of the session an activity links to, or "Unplanned". An activity from before the
 * first plan has neither, so it shows no chip.
 */
export function ActivityChip({
  session,
  unplanned,
}: Pick<ListedActivity, "session" | "unplanned">): ReactElement | null {
  if (session !== null) {
    return <SessionChip state={session.state} labels="activity" />;
  }
  return unplanned ? (
    <span className="chip chip--unplanned">Unplanned</span>
  ) : null;
}

/** The state of a session as a chip, or nothing for a planned session. */
export function SessionChip({
  state,
  labels,
}: SessionChipProps): ReactElement | null {
  const label = LABELS[labels][state];
  return label === null ? null : (
    <span className={`chip chip--${state}`}>{label}</span>
  );
}
