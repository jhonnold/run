import { useId, useState } from "react";
import type { ReactElement } from "react";

import type { LiftingSession, Plan, RunSession } from "../api";
import { formatShortDate } from "../format";
import { fromIsoDate, isoDate, weekDays, weekStart } from "../weeks";
import { Frame, useEscape } from "./DecisionDialogs";

const NOTHING = (): void => undefined;

/** A session that the runner can move by hand: its id, its day, its name and its target days. */
export interface MoveSession {
  id: number;
  on: string;
  name: string;
  days: string[];
}

/** A day that a session can move to, and what is on it, for example "Fri 12/11 · Rest". */
export interface MoveOption {
  day: string;
  text: string;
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

interface MoveDialogProps {
  session: MoveSession;
  options: MoveOption[];
  /** Move the session to the day; it throws the backend's sentence on a refusal. */
  move: (on: string) => Promise<void>;
  onClose: () => void;
  onMoved: (on: string) => void;
}

/** Move a session by hand to another day of its week. A refusal names the guardrail. */
export function MoveDialog({
  session,
  options,
  move,
  onClose,
  onMoved,
}: MoveDialogProps): ReactElement {
  const id = useId();
  const [day, setDay] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);
  // While the move is saved, the dialog stays open to show a refusal.
  const close = saving ? NOTHING : onClose;

  useEscape(close);

  function save(on: string): void {
    setSaving(true);
    setError(null);
    move(on).then(
      () => {
        onMoved(on);
      },
      (failure: unknown) => {
        setSaving(false);
        setError(failure instanceof Error ? failure.message : "Unknown error.");
      },
    );
  }

  return (
    <Frame
      title={`Move ${session.name}`}
      close={close}
      label={formatShortDate(session.on)}
    >
      <fieldset className="dialog__runs">
        <legend>Another day of its week</legend>
        {options.map((option, index) => (
          <label key={option.day} className="run-pick">
            <input
              type="radio"
              name={`${id}-day`}
              checked={day === option.day}
              // The day is what the runner opened the dialog to pick.
              autoFocus={index === 0}
              onChange={() => {
                setDay(option.day);
              }}
            />
            <span>{option.text}</span>
          </label>
        ))}
      </fieldset>
      {error !== null && (
        <p role="alert" className="form-error plan-error">
          {error}
        </p>
      )}
      <div className="dialog__actions">
        <button type="button" className="button" onClick={close}>
          Cancel
        </button>
        <button
          type="button"
          className="button button--primary"
          disabled={
            day === null || saving || !options.some((o) => o.day === day)
          }
          onClick={() => {
            if (day !== null) save(day);
          }}
        >
          Move
        </button>
      </div>
    </Frame>
  );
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

interface MoveSectionProps {
  plan: Plan;
  session: MoveSession;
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
  move,
}: MoveSectionProps): ReactElement {
  const [day, setDay] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);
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
        disabled={day === null || saving || !session.days.includes(day)}
        onClick={() => {
          if (day !== null) save(day);
        }}
      >
        {day === null ? "Move" : `Move to ${formatShortDate(day)}`}
      </button>
    </details>
  );
}
