import { useState } from "react";
import type { ReactElement } from "react";

import { MoveBreaksError } from "../api";
import type { LiftingSession, Plan, RunSession } from "../api";
import { formatShortDate } from "../format";
import { fromIsoDate, isoDate, weekDays, weekStart } from "../weeks";

/** A session that the runner can move by hand: its id, its day, its name and its target days. */
export interface MoveSession {
  id: number;
  on: string;
  name: string;
  days: string[];
}

/**
 * The days of the session's own week, from today on, apart from its own day and the days in
 * `taken`: the days of the other runs, for a run.
 */
export function moveDays(
  on: string,
  today: string,
  taken: ReadonlySet<string> = new Set(),
): string[] {
  const days = weekDays(isoDate(weekStart(fromIsoDate(on))));
  return days.filter((day) => day >= today && day !== on && !taken.has(day));
}

/**
 * The session as it can move by hand, or null. Only a planned session from today on moves: not a
 * tune-up race, a done, linked or marked one, or one that a waiting proposal holds. A run does
 * not move onto a day of `runDays`, the days that hold a run.
 */
export function moveSession(
  session: RunSession | LiftingSession,
  name: string,
  today: string,
  held: ReadonlySet<number>,
  runDays: ReadonlySet<string> = new Set(),
): MoveSession | null {
  const { id } = session;
  if (id === null || held.has(id)) return null;
  if (session.state !== "planned" || session.activity !== null) return null;
  const fixed =
    "runType" in session
      ? session.runType === "race"
      : session.markedAt !== null;
  if (fixed || session.on < today) return null;
  const days = moveDays(
    session.on,
    today,
    "runType" in session ? runDays : undefined,
  );
  if (days.length === 0) return null;
  return { id, on: session.on, name, days };
}

/** What is on a day, in one short word: "Rest", "Easy", "Long", "Hard", "Race", "Lift" or "Mob". */
function dayNote(plan: Plan, day: string): string {
  const run = plan.sessions.find((s) => s.on === day);
  if (run !== undefined) {
    if (run.runType === "easy") return "Easy";
    if (run.runType === "long") return "Long";
    return run.runType === "race" ? "Race" : "Hard";
  }
  if (plan.lifts.some((l) => l.on === day)) return "Lift";
  return plan.mobility.some((m) => m.on === day) ? "Mob" : "Rest";
}

/** Move a session by hand from its day to another day of its week. `force` applies a move that
 * breaks a guardrail. */
export type OnMove = (
  sessionId: number,
  fromOn: string,
  on: string,
  force?: boolean,
) => Promise<void>;

/** A move that did not apply: its new day, why, and whether the runner may force it. */
export interface RefusedMove {
  on: string;
  message: string;
  canForce: boolean;
}

export function refusedMove(on: string, failure: unknown): RefusedMove {
  return {
    on,
    message: failure instanceof Error ? failure.message : "Unknown error.",
    canForce: failure instanceof MoveBreaksError,
  };
}

/** Why a move did not apply. With `onForce`, the runner can confirm it and apply it anyway. */
export function MoveRefused({
  refused,
  busy,
  onForce,
}: {
  refused: RefusedMove;
  busy: boolean;
  onForce: (() => void) | null;
}): ReactElement {
  return (
    <div className="move-refused">
      <p role="alert" className="form-error plan-error">
        {refused.message}
      </p>
      {onForce !== null && (
        <button
          type="button"
          className="button"
          disabled={busy}
          onClick={onForce}
        >
          Move to {formatShortDate(refused.on)} anyway
        </button>
      )}
    </div>
  );
}

interface MoveSectionProps {
  plan: Plan;
  session: MoveSession;
  /** While the runner forces a move, no other starts. */
  busy: boolean;
  /** Move the session to the day; the caller shows a refusal. */
  move: (on: string) => Promise<void>;
}

/**
 * Move a session by hand to another day of its week: the 7 days, with the days that it cannot
 * move to greyed out.
 */
export function MoveSection({
  plan,
  session,
  busy,
  move,
}: MoveSectionProps): ReactElement {
  const [picked, setDay] = useState<string | null>(null);
  const [sending, setSaving] = useState(false);
  const saving = sending || busy;
  // A forced move takes the session to the picked day: then no day is picked.
  const day = picked !== null && session.days.includes(picked) ? picked : null;
  const days = weekDays(isoDate(weekStart(fromIsoDate(session.on))));

  function save(on: string): void {
    setSaving(true);
    move(on).then(
      () => {
        setSaving(false);
        setDay(null);
      },
      () => {
        setSaving(false);
      },
    );
  }

  return (
    <details className="dialog__hand move">
      <summary>Move to another day this week</summary>
      <div role="group" aria-label="Day" className="move__days">
        {days.map((item) => (
          <button
            key={item}
            type="button"
            className="move__day"
            aria-label={formatShortDate(item)}
            aria-pressed={item === (day ?? session.on)}
            aria-current={item === session.on ? "true" : undefined}
            disabled={saving || !session.days.includes(item)}
            onClick={() => {
              setDay(item);
            }}
          >
            <span>{formatShortDate(item).slice(0, 3)}</span>
            <span className="move__note">
              {item === session.on ? "now" : dayNote(plan, item)}
            </span>
          </button>
        ))}
      </div>
      <p className="muted move__hint">
        Greyed out: days before today, and days that the move rules forbid.
      </p>
      <button
        type="button"
        className="button button--primary"
        disabled={day === null || saving}
        onClick={() => {
          if (day !== null) save(day);
        }}
      >
        {day === null ? "Move" : `Move to ${formatShortDate(day)}`}
      </button>
    </details>
  );
}
