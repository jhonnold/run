import { useEffect, useState } from "react";
import type { ReactElement, ReactNode } from "react";
import { Link } from "react-router";

import type {
  ActivitySession,
  Adjustment,
  AdjustmentChange,
  AdjustmentStatus,
  DistanceUnit,
  MajorRule,
} from "../api";
import { formatDay, formatMonthDay, metersPer } from "../format";
import { useSettings } from "../settings";
import { useWaiting } from "../waiting";
import { isoDate } from "../weeks";
import { sessionName } from "./ChangeLinkDialog";
import { ApproveDialog, RejectDialog } from "./DecisionDialogs";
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
 * 9.9 → 8.9 mi" for a shorter run, "Wed Dec 16 Hill reps 5.0 mi → Easy run 5.0 mi" for a
 * hard session made easy, and "Tue Dec 15 Lifting session → Skipped" for a skipped one. The
 * change lists of other pages reuse it. */
export function changeLine(
  { before, after }: AdjustmentChange,
  unit: DistanceUnit,
): string {
  const from =
    before === null ? "New" : `${day(before.on)} ${sessionName(before)}`;
  if (before === null || after === null) {
    return `${from} → ${after === null ? "removed" : day(after.on)}`;
  }
  if (after.state === "skipped" && before.state !== "skipped") {
    return `${from} → Skipped`;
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

/** The totals that change: each week's volume, the long runs and, with `goal`, the chance of
 * the goal. */
function tiles(
  adjustment: Adjustment,
  unit: DistanceUnit,
  goal: boolean,
): string[] {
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
    ...(goal
      ? [`Goal chance · ${rules.includes("goal") ? "may change" : "unchanged"}`]
      : []),
  ];
}

/** The totals that change and each changed session day by day (the backend sends them by
 * date): the card and the approve dialog show the same. An undo does not work out the chance
 * of the goal, so its dialog leaves that tile out (`goal={false}`). */
export function WaitingChanges({
  adjustment,
  goal = true,
}: {
  adjustment: Adjustment;
  goal?: boolean;
}): ReactElement {
  const unit = useSettings().units.distance;
  const shown = tiles(adjustment, unit, goal);
  return (
    <>
      {shown.length > 0 && (
        <ul className="waiting-card__tiles">
          {shown.map((tile) => (
            <li key={tile}>{tile}</li>
          ))}
        </ul>
      )}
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
  onReject: () => void;
}

/** The id of the card of a waiting proposal, for a link to it. */
export function waitingCardId(id: number): string {
  return `waiting-${String(id)}`;
}

/** A major adjustment that waits for the runner: what fired, Claude's reason, why it is major,
 * the note it answers, the changes, when it expires, and the buttons to decide. */
export function WaitingCard({
  adjustment,
  title,
  onApprove,
  onReject,
}: WaitingCardProps): ReactElement {
  const since = formatMonthDay(isoDate(new Date(adjustment.at)));
  return (
    <section
      id={waitingCardId(adjustment.id)}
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
        <button type="button" className="button" onClick={onReject}>
          Reject
        </button>
      </div>
    </section>
  );
}

type Open = { decision: "approve" | "reject"; adjustment: Adjustment } | null;

/** What the runner asked for, and then what came of a note's new proposal. */
type Asked =
  | { kind: "approved" | "rejected" }
  | { kind: "proposal"; rejectedId: number; followUpId: number }
  | { kind: "ended"; status: AdjustmentStatus; followUpId: number }
  | null;

const ASKED_TEXT = {
  approved: "Approved: the plan has the changes.",
  rejected: "Rejected: the plan stays as it was.",
  proposal:
    "Claude is making a new proposal with your note. This can take a few minutes. The page checks every minute: a proposal that waits for you shows here, and one that applies at once or fails shows in the adjustment log.",
};

/** What came of the new proposal of a note. */
function endedText(status: AdjustmentStatus, shown: boolean): ReactNode {
  if (status === "waiting" && shown) return "The new proposal waits for you.";
  if (status === "waiting") {
    return (
      <>
        The new proposal waits for you on the{" "}
        <Link to="/adjustments">Adjustments</Link> page.
      </>
    );
  }
  const what =
    status === "applied"
      ? "The new proposal applied at once"
      : status === "failed"
        ? "The new proposal failed"
        : status === "skipped"
          ? "Claude made no new proposal"
          : "The new proposal ended";
  return (
    <>
      {what}. See the <Link to="/adjustments">adjustment log</Link>.
    </>
  );
}

/** The waiting proposals as cards, and the dialogs to approve or reject them. A dialog keeps its
 * proposal, so a refusal still shows after the card goes. */
export function WaitingCards({
  titleOf,
  max,
}: {
  titleOf: (adjustment: Adjustment) => string;
  /** Show at most this many, the first to expire first, and a link to the rest. */
  max?: number;
}): ReactElement {
  const { waiting, status } = useWaiting();
  const shown =
    max === undefined
      ? waiting
      : waiting
          .toSorted((a, b) =>
            (a.expiresOn ?? "").localeCompare(b.expiresOn ?? ""),
          )
          .slice(0, max);
  const more = waiting.length - shown.length;
  const [open, setOpen] = useState<Open>(null);
  const [asked, setAsked] = useState<Asked>(null);
  const close = (): void => {
    setOpen(null);
  };
  const decide = (decision: Open): void => {
    setAsked(null);
    setOpen(decision);
  };
  // At each refresh of the proposals, look for the end of the new proposal of a note.
  useEffect(() => {
    if (asked?.kind !== "proposal") return;
    let active = true;
    const waits = waiting.some((a) => a.followsId === asked.rejectedId);
    (waits ? Promise.resolve("waiting" as const) : status(asked.followUpId))
      .then((now) => {
        if (active && now !== null && now !== "running") {
          setAsked({
            kind: "ended",
            status: now,
            followUpId: asked.followUpId,
          });
        }
      })
      .catch(() => undefined);
    return () => {
      active = false;
    };
  }, [asked, waiting, status]);
  const text =
    asked === null
      ? null
      : asked.kind === "ended"
        ? endedText(
            asked.status,
            shown.some((a) => a.id === asked.followUpId),
          )
        : ASKED_TEXT[asked.kind];
  return (
    <>
      {/* There from the first decision on, so that a new text is announced. */}
      {(open !== null || asked !== null) && (
        <p
          role="status"
          className={text === null ? "visually-hidden" : "card waiting-asked"}
        >
          {text}
        </p>
      )}
      {shown.map((adjustment) => (
        <WaitingCard
          key={adjustment.id}
          adjustment={adjustment}
          title={titleOf(adjustment)}
          onApprove={() => {
            decide({ decision: "approve", adjustment });
          }}
          onReject={() => {
            decide({ decision: "reject", adjustment });
          }}
        />
      ))}
      {more > 0 && (
        <p className="waiting-more">
          <Link to="/adjustments">
            {more} more {more === 1 ? "proposal waits" : "proposals wait"} for
            approval
          </Link>
        </p>
      )}
      {open?.decision === "approve" && (
        <ApproveDialog
          adjustment={open.adjustment}
          title={titleOf(open.adjustment)}
          onClose={close}
          onApproved={() => {
            setAsked({ kind: "approved" });
            close();
          }}
        >
          <WaitingChanges adjustment={open.adjustment} />
        </ApproveDialog>
      )}
      {open?.decision === "reject" && (
        <RejectDialog
          adjustment={open.adjustment}
          onClose={close}
          onRejected={({ followUpId }) => {
            setAsked(
              followUpId === null
                ? { kind: "rejected" }
                : {
                    kind: "proposal",
                    rejectedId: open.adjustment.id,
                    followUpId,
                  },
            );
            close();
          }}
        />
      )}
    </>
  );
}
