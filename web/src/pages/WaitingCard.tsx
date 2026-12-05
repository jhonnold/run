import { useState } from "react";
import type { ReactElement } from "react";

import type {
  ActivitySession,
  Adjustment,
  AdjustmentChange,
  DistanceUnit,
  MajorRule,
} from "../api";
import { formatDay, formatMonthDay, metersPer } from "../format";
import { useSettings } from "../settings";
import { useWaiting } from "../waiting";
import { isoDate } from "../weeks";
import { sessionName } from "./ChangeLinkDialog";
import { ApproveDialog } from "./DecisionDialogs";
import { inUnit } from "./DetailWindow";

/** "Sat Dec 19". */
function day(on: string): string {
  return formatDay(on).replace(",", "");
}

/** A distance with 1 decimal and no unit, for example "9.9". */
function tenths(meters: number, unit: DistanceUnit): string {
  return (meters / metersPer(unit)).toFixed(1);
}

function distance(session: ActivitySession, unit: DistanceUnit): string {
  return session.distanceM === null
    ? ""
    : ` ${inUnit(session.distanceM, unit)}`;
}

/** One changed session: "Thu Dec 10 Easy run → Fri Dec 11" for a move, "Sat Dec 19 Long run
 * 9.9 → 8.9 mi" for a shorter run, and "Wed Dec 16 Hill reps 5.0 mi → Easy run 5.0 mi" for a
 * hard session made easy. */
export function changeLine(
  { before, after }: AdjustmentChange,
  unit: DistanceUnit,
): string {
  const from =
    before === null ? "New" : `${day(before.on)} ${sessionName(before)}`;
  if (before === null || after === null) {
    return `${from} → ${after === null ? "removed" : day(after.on)}`;
  }
  const sameKind = sessionName(before) === sessionName(after);
  if (sameKind && before.distanceM === after.distanceM) {
    return `${from} → ${day(after.on)}`;
  }
  const moved = before.on === after.on ? "" : `${day(after.on)} `;
  if (sameKind && moved === "" && before.distanceM !== null) {
    return `${from} ${tenths(before.distanceM, unit)} →${distance(after, unit)}`;
  }
  return `${from}${distance(before, unit)} → ${moved}${sessionName(after)}${distance(after, unit)}`;
}

const RULES: Record<MajorRule, string> = {
  volume: "changes weekly volume",
  long_run: "changes the long run progression",
  goal: "may change the chance of the goal",
};

/** "Major: it changes weekly volume and changes the long run progression." */
function rulesText(rules: MajorRule[]): string {
  if (rules.length === 0) {
    return "Major: it changes more than the days of sessions inside their week.";
  }
  const names = rules.map((rule) => RULES[rule]);
  const last = names.pop() ?? "";
  const list = names.length === 0 ? last : `${names.join(", ")} and ${last}`;
  return `Major: it ${list}.`;
}

/** The totals that change: each week's volume, the long runs and the chance of the goal. */
function tiles(adjustment: Adjustment, unit: DistanceUnit): string[] {
  const { weeks, rules } = adjustment;
  const longRuns = weeks.filter((w) => w.longRunBeforeM !== w.longRunAfterM);
  return [
    ...weeks.map(
      (w) =>
        `Week ${String(w.number)} · ${tenths(w.volumeBeforeM, unit)} → ${inUnit(w.volumeAfterM, unit)}`,
    ),
    ...longRuns.map(
      (w) =>
        `${longRuns.length === 1 ? "Long run" : `Long run, week ${String(w.number)}`} · ${tenths(w.longRunBeforeM, unit)} → ${inUnit(w.longRunAfterM, unit)}`,
    ),
    `Goal chance · ${rules.includes("goal") ? "may change" : "unchanged"}`,
  ];
}

/** The totals that change and each changed session day by day (the backend sends them by
 * date): the card and the approve dialog show the same. */
function WaitingChanges({
  adjustment,
}: {
  adjustment: Adjustment;
}): ReactElement {
  const unit = useSettings().units.distance;
  return (
    <>
      <ul className="waiting-card__tiles">
        {tiles(adjustment, unit).map((tile) => (
          <li key={tile}>{tile}</li>
        ))}
      </ul>
      <ul className="waiting-card__changes" aria-label="Changed sessions">
        {adjustment.changes.map((change, index) => (
          <li key={index}>{changeLine(change, unit)}</li>
        ))}
      </ul>
    </>
  );
}

interface WaitingCardProps {
  adjustment: Adjustment;
  /** What fired, for example "Partial long run · Wed Dec 2". */
  title: string;
  onApprove: () => void;
}

/** A major adjustment that waits for the runner: what fired, Claude's reason, why it is major,
 * the note it answers, the changes, when it expires, and the button to approve it. */
export function WaitingCard({
  adjustment,
  title,
  onApprove,
}: WaitingCardProps): ReactElement {
  const since = formatMonthDay(isoDate(new Date(adjustment.at)));
  return (
    <section
      className="card waiting-card"
      aria-label="Adjustment waiting for approval"
    >
      <span className="label waiting-card__label">
        Major adjustment · waiting for you · since {since}
      </span>
      <h2 className="waiting-card__title">{title}</h2>
      <p className="waiting-card__reason">{adjustment.reason}</p>
      {adjustment.note !== null && (
        <p className="muted">Your note: “{adjustment.note}”</p>
      )}
      <p className="muted">{rulesText(adjustment.rules)}</p>
      <WaitingChanges adjustment={adjustment} />
      {adjustment.expiresOn !== null && (
        <p className="muted">
          Decide before {day(adjustment.expiresOn)}: on that day the proposal
          expires and nothing changes.
        </p>
      )}
      <div className="waiting-card__actions">
        <button
          type="button"
          className="button button--primary"
          onClick={onApprove}
        >
          Approve
        </button>
      </div>
    </section>
  );
}

/** The waiting proposals as cards, and the dialog to approve one. The dialog keeps its
 * proposal, so a refusal still shows after the card goes. */
export function WaitingCards({
  titleOf,
}: {
  titleOf: (adjustment: Adjustment) => string;
}): ReactElement {
  const { waiting } = useWaiting();
  const [open, setOpen] = useState<Adjustment | null>(null);
  const [approved, setApproved] = useState(false);
  const close = (): void => {
    setOpen(null);
  };
  return (
    <>
      {approved && (
        <p role="status" className="card waiting-asked">
          Approved: the plan has the changes.
        </p>
      )}
      {waiting.map((adjustment) => (
        <WaitingCard
          key={adjustment.id}
          adjustment={adjustment}
          title={titleOf(adjustment)}
          onApprove={() => {
            setOpen(adjustment);
          }}
        />
      ))}
      {open !== null && (
        <ApproveDialog
          adjustment={open}
          title={titleOf(open)}
          onClose={close}
          onApproved={() => {
            setApproved(true);
            close();
          }}
        >
          <WaitingChanges adjustment={open} />
        </ApproveDialog>
      )}
    </>
  );
}
