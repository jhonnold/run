import { useState } from "react";
import type { DragEvent, ReactElement } from "react";

import type {
  ActivitySession,
  DistanceUnit,
  ListedActivity,
  LiftingSession,
  MobilitySession,
  PaceZones,
  Plan,
  RunSession,
  RunType,
} from "../api";
import {
  formatDistance,
  formatPace,
  formatShortDate,
  metersPer,
} from "../format";
import { weekDays } from "../weeks";
import { PROFILE_NAMES, liftSummary } from "./LiftingCard";
import { MoveDialog, moveSession } from "./MoveDialog";
import type { MoveSession } from "./MoveDialog";
import { ZONE_LABELS, formatZone } from "./PaceZone";
import { SessionChip } from "./SessionChip";

/** The tag and name of each run type, for example ["LONG", "Long run"]. */
export const RUN_TYPES: Record<RunType, [string, string]> = {
  easy: ["EASY", "Easy run"],
  long: ["LONG", "Long run"],
  threshold: ["T", "Threshold run"],
  interval: ["I", "Intervals"],
  repetition: ["R", "Repetitions"],
  race: ["RACE", "Tune-up race"],
};

/** A distance with 1 decimal and the unit, for example "8.0 mi". */
export function inUnit(meters: number, unit: DistanceUnit): string {
  return `${(meters / metersPer(unit)).toFixed(1)} ${unit}`;
}

/** How far a run went against its plan, for example "7.1 of 9.0 mi". */
export function shortOf(
  doneM: number,
  plannedM: number,
  unit: DistanceUnit,
): string {
  return `${(doneM / metersPer(unit)).toFixed(1)} of ${inUnit(plannedM, unit)}`;
}

/** The session an activity links to, for example "Long run · 9.0 mi" or "Lifting". */
export function linkedSessionName(
  session: ActivitySession,
  unit: DistanceUnit,
): string {
  if (session.runType === null || session.distanceM === null) return "Lifting";
  const name = session.description || RUN_TYPES[session.runType][1];
  return `${name} · ${inUnit(session.distanceM, unit)}`;
}

/** How far a partial activity went against its session, for example "7.1 of 9.0 mi". */
export function partialOf(
  activity: ListedActivity,
  unit: DistanceUnit,
): string | null {
  const { session, distanceM } = activity;
  if (session?.state !== "partial") return null;
  if (distanceM === null || session.distanceM === null) return null;
  return shortOf(distanceM, session.distanceM, unit);
}

/**
 * What the linked run did, or that there was none: "did 7.42 mi · 7:55 /mi", "7.1 of 9.0 mi" or
 * "No activity". Null for a planned or skipped session, and for a link with no distance.
 */
export function stateDetail(
  session: RunSession,
  unit: DistanceUnit,
): string | null {
  if (session.state === "missed") return "No activity";
  const doneM = session.activity?.distanceM ?? null;
  if (session.activity === null || doneM === null) return null;
  if (session.state === "partial") {
    return shortOf(doneM, session.distanceM, unit);
  }
  if (session.state !== "completed") return null;
  const pace = formatPace(session.activity.durationS, doneM, unit);
  return `did ${formatDistance(doneM, unit)} ${unit} · ${pace} /${unit}`;
}

/** The pace range of the session's zone now, for example "9:05–9:35 /mi", or null with no zones. */
export function paceRange(
  session: RunSession,
  zones: PaceZones | null,
  unit: DistanceUnit,
): string | null {
  const zone = zones?.zones.find((item) => item.name === session.paceZone);
  return zone === undefined ? null : `${formatZone(zone, unit)} /${unit}`;
}

/**
 * The distance, zone code and pace range of a run session, for example "8.0 mi · E 9:05–9:35 /mi".
 * A tune-up race has no pace: "6.2 mi · fixed session". A done or missed session says so instead.
 */
export function runDetail(
  session: RunSession,
  zones: PaceZones | null,
  unit: DistanceUnit,
): string {
  const done = stateDetail(session, unit);
  if (done !== null) return done;
  if (session.runType === "race") {
    return `${inUnit(session.distanceM, unit)} · fixed session`;
  }
  const code = ZONE_LABELS[session.paceZone][0];
  const range = paceRange(session, zones, unit);
  return `${inUnit(session.distanceM, unit)} · ${code}${range === null ? "" : ` ${range}`}`;
}

/** The groups, minutes, legs load and profile of a lifting session. */
export function liftDetail(lift: LiftingSession): string {
  return `${liftSummary(lift)} · ${lift.heavyLegs ? "heavy legs" : "light"} · ${PROFILE_NAMES[lift.profile].toLowerCase()}`;
}

/** The session that a dialog shows: its kind, its id and its day. A session with no id, in a
 * plan that waits for approval, is the first of its kind on its day. */
export interface SessionKey {
  kind: "run" | "lift" | "mobility";
  id: number | null;
  on: string;
}

interface DetailWindowProps {
  plan: Plan;
  /** The pace zones now, or null before the first result. */
  zones: PaceZones | null;
  unit: DistanceUnit;
  /** The lifting session on view in the lifting card. */
  selected: LiftingSession | undefined;
  onSelect: (lift: LiftingSession) => void;
  /** Mark a mobility session done, or undo the mark; with none, a session takes no mark. */
  onMarkMobility?:
    ((sessionId: number, done: boolean) => Promise<void>) | undefined;
  /** Move a session by hand from its day to another day of its week; with none, none moves. */
  onMove?:
    | ((sessionId: number, fromOn: string, on: string) => Promise<void>)
    | undefined;
  /** Today's ISO date: a session before it does not move. */
  today?: string;
  /** The ids of the sessions that a waiting proposal holds: they do not move. */
  held?: ReadonlySet<number>;
}

const NO_IDS: ReadonlySet<number> = new Set();

/** The name of a run, for example "Easy run" or "2 x 2 mi". */
export function runName(session: RunSession): string {
  return session.description || RUN_TYPES[session.runType][1];
}

/** A mobility session: its minutes and description, and the hand mark of the active plan. */
function MobilityRow({
  mobility,
  onMark,
}: {
  mobility: MobilitySession;
  onMark: DetailWindowProps["onMarkMobility"];
}): ReactElement {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const id = mobility.id;
  const marked = mobility.markedAt !== null;
  return (
    <div className="session session--mobility">
      <span className="session__tag">MOB</span>
      <b>Mobility · {mobility.minutes} min</b>
      <span className="muted">{mobility.description}</span>
      <SessionChip state={mobility.state} labels="plan" />
      {onMark !== undefined && id !== null && (
        <button
          type="button"
          className="button"
          disabled={busy}
          onClick={() => {
            setBusy(true);
            setError(null);
            onMark(id, !marked).then(
              () => {
                setBusy(false);
              },
              (failure: unknown) => {
                setBusy(false);
                setError(
                  failure instanceof Error ? failure.message : "Unknown error.",
                );
              },
            );
          }}
        >
          {marked ? "Undo" : "Done"}
        </button>
      )}
      {error !== null && (
        <p role="alert" className="form-error plan-error">
          {error}
        </p>
      )}
    </div>
  );
}

/**
 * The weeks with full sessions. Each session's paces come from the pace zones now. A tune-up race
 * alone, in a skeleton week, does not make a week of the detail window. Week 1 of a recovery block
 * is optional, and its mobility sessions have a duration and no distance.
 */
export function DetailWindow({
  plan,
  zones,
  unit,
  selected,
  onSelect,
  onMarkMobility,
  onMove,
  today = "",
  held = NO_IDS,
}: DetailWindowProps): ReactElement {
  // The id of the session in the Move dialog: the dialog follows it when the plan is read again.
  const [movingId, setMovingId] = useState<number | null>(null);
  const [moved, setMoved] = useState<string | null>(null);
  // The session that the runner drags, and why a move did not apply.
  const [dragging, setDragging] = useState<MoveSession | null>(null);
  const [refused, setRefused] = useState<string | null>(null);
  // While a move is sent, no other starts.
  const [pending, setPending] = useState(false);
  const runDays = new Set(plan.sessions.map((s) => s.on));
  const movable = (session: RunSession | LiftingSession, name: string) =>
    onMove === undefined
      ? null
      : moveSession(session, name, today, held, runDays);
  const movingRun = plan.sessions.find(
    (s) => movingId !== null && s.id === movingId,
  );
  const movingLift = plan.lifts.find(
    (l) => movingId !== null && l.id === movingId,
  );
  const moving =
    movingRun !== undefined
      ? movable(movingRun, runName(movingRun))
      : movingLift !== undefined
        ? movable(movingLift, movingLift.description || "Lifting")
        : null;
  const send = (move: MoveSession, on: string): Promise<void> => {
    if (onMove === undefined) return Promise.resolve();
    setPending(true);
    return onMove(move.id, move.on, on).finally(() => {
      setPending(false);
    });
  };
  const refusal = (failure: unknown): string =>
    failure instanceof Error ? failure.message : "Unknown error.";
  /** A session that can move by hand drags on the desktop; any other has no drag. */
  const dragOf = (move: MoveSession | null) =>
    move === null || pending
      ? {}
      : {
          draggable: true,
          onDragStart: (event: DragEvent) => {
            // Firefox starts a drag only with data.
            event.dataTransfer.setData("text/plain", String(move.id));
            event.dataTransfer.effectAllowed = "move";
            setDragging(move);
            setRefused(null);
          },
          onDragEnd: () => {
            setDragging(null);
          },
        };
  /** Whether the dragged session can drop on the day: its own week, from today on, and no
   * other run's day for a run. */
  const dropsOn = (day: string): boolean =>
    dragging?.days.includes(day) ?? false;
  const drop = (day: string): void => {
    const move = dragging;
    setDragging(null);
    // The day is checked again: a drop event can come from any drag.
    if (move === null || pending || !dropsOn(day)) return;
    send(move, day).then(
      () => {
        setMoved(`Moved ${move.name} to ${formatShortDate(day)}.`);
      },
      (failure: unknown) => {
        setRefused(refusal(failure));
      },
    );
  };
  /** The Move action of a session that can move by hand, else nothing. */
  const moveButton = (move: MoveSession | null): ReactElement | null => {
    return move === null ? null : (
      <button
        type="button"
        className="button session__move"
        aria-label={`Move ${move.name} ${formatShortDate(move.on)}`}
        disabled={pending}
        onClick={() => {
          setMovingId(move.id);
          setRefused(null);
        }}
      >
        Move
      </button>
    );
  };
  /** What is on the day, for example "Fri 12/11 · Rest" or "Sat 12/12 · Long run, Lift A". */
  const dayText = (day: string): string => {
    const names = [
      ...plan.sessions.filter((s) => s.on === day).map(runName),
      ...plan.lifts
        .filter((l) => l.on === day)
        .map((l) => l.description || "Lifting"),
    ];
    return `${formatShortDate(day)} · ${names.length === 0 ? "Rest" : names.join(", ")}`;
  };
  const weeks = plan.weeks
    .map((week) => ({ week, days: weekDays(week.startsOn) }))
    .filter(({ days }) =>
      [
        ...plan.sessions.filter((s) => s.runType !== "race"),
        ...plan.lifts,
        ...plan.mobility,
      ].some((s) => days.includes(s.on)),
    );

  return (
    <section className="card" aria-label="Detail window">
      <span className="label">
        {plan.kind === "maintenance"
          ? `${String(plan.weeks.length)} weeks · all full sessions`
          : plan.kind === "recovery"
            ? "Recovery block · easy weeks"
            : "Detail window · full sessions"}
      </span>
      {onMove !== undefined && (
        <p className="muted detail-hint">
          Drag a session to move it inside its week
        </p>
      )}
      {moved !== null && (
        <p role="status" className="muted">
          {moved}
        </p>
      )}
      {refused !== null && moving === null && (
        <p role="alert" className="form-error plan-error">
          {refused}
        </p>
      )}
      {weeks.map(({ week, days }) => {
        const sessions = plan.sessions.filter((s) => days.includes(s.on));
        const total = sessions.reduce((sum, s) => sum + s.distanceM, 0);
        return (
          <section
            key={week.number}
            className="detail-week"
            aria-label={`Week ${String(week.number)}`}
          >
            <div className="zones__head">
              <b>Week {week.number}</b>
              <span className="muted">
                {inUnit(total, unit)}
                {plan.kind === "recovery" && week.number === 1 && " · optional"}
              </span>
            </div>
            <ol className="detail-week__days">
              {days.map((day) => (
                <li
                  key={day}
                  className={`detail-day${dropsOn(day) ? " detail-day--drop" : ""}`}
                  onDragOver={(event) => {
                    if (dropsOn(day)) event.preventDefault();
                  }}
                  onDrop={(event) => {
                    event.preventDefault();
                    drop(day);
                  }}
                >
                  <span className="label">{formatShortDate(day)}</span>
                  {!plan.sessions.some((s) => s.on === day) &&
                    !plan.lifts.some((l) => l.on === day) &&
                    !plan.mobility.some((m) => m.on === day) && (
                      <span className="muted">Rest</span>
                    )}
                  {sessions
                    .filter((session) => session.on === day)
                    .map((session, index) => (
                      <div
                        key={index}
                        className="session"
                        {...dragOf(movable(session, runName(session)))}
                      >
                        <span
                          className="session__tag"
                          style={{ color: ZONE_LABELS[session.paceZone][2] }}
                        >
                          {RUN_TYPES[session.runType][0]}
                        </span>
                        <b>{runName(session)}</b>
                        <span className="muted">
                          {runDetail(session, zones, unit)}
                        </span>
                        <SessionChip
                          state={session.state}
                          labels="plan"
                          on={session.on}
                          id={session.id}
                        />
                        {moveButton(movable(session, runName(session)))}
                      </div>
                    ))}
                  {plan.lifts
                    .filter((lift) => lift.on === day)
                    .map((lift) => (
                      // The action sits beside the lift's button: no button inside a button.
                      <div
                        key={lift.on}
                        className="session-move"
                        {...dragOf(
                          movable(lift, lift.description || "Lifting"),
                        )}
                      >
                        <button
                          type="button"
                          className="session session--lift"
                          aria-pressed={lift === selected}
                          onClick={() => {
                            onSelect(lift);
                          }}
                        >
                          <span className="session__tag">LIFT</span>
                          <b>{lift.description || "Lifting"}</b>
                          <span className="muted">{liftDetail(lift)}</span>
                          <SessionChip
                            state={lift.state}
                            labels="plan"
                            on={lift.on}
                          />
                        </button>
                        {moveButton(
                          movable(lift, lift.description || "Lifting"),
                        )}
                      </div>
                    ))}
                  {plan.mobility
                    .filter((mobility) => mobility.on === day)
                    .map((mobility) => (
                      <MobilityRow
                        key={mobility.on}
                        mobility={mobility}
                        onMark={onMarkMobility}
                      />
                    ))}
                </li>
              ))}
            </ol>
          </section>
        );
      })}
      {moving !== null && (
        <MoveDialog
          key={moving.id}
          session={moving}
          options={moving.days.map((day) => ({ day, text: dayText(day) }))}
          move={(on) =>
            // A refusal reads the plan again: the dialog follows the session, or closes when
            // it cannot move any more, and the window keeps the sentence.
            send(moving, on).catch((failure: unknown) => {
              setRefused(refusal(failure));
              throw failure;
            })
          }
          onClose={() => {
            setMovingId(null);
            setRefused(null);
          }}
          onMoved={(on) => {
            setMoved(`Moved ${moving.name} to ${formatShortDate(on)}.`);
            setMovingId(null);
          }}
        />
      )}
    </section>
  );
}
