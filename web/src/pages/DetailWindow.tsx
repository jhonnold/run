import { useState } from "react";
import type { DragEvent, ReactElement } from "react";

import type {
  ActivitySession,
  DistanceUnit,
  ListedActivity,
  LiftingSession,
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
import { MoveRefused, moveSession, refusedMove } from "./MoveDialog";
import type { MoveSession, OnMove, RefusedMove } from "./MoveDialog";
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
  session: Pick<RunSession, "paceZone">,
  zones: PaceZones | null,
  unit: DistanceUnit,
): string | null {
  const zone = zones?.zones.find((item) => item.name === session.paceZone);
  return zone === undefined ? null : `${formatZone(zone, unit)} /${unit}`;
}

/** " · carried from Sun 12/27", or nothing for a run that is not carried. */
function carriedDetail({ carriedFrom }: RunSession): string {
  return carriedFrom === null
    ? ""
    : ` · carried from ${formatShortDate(carriedFrom)}`;
}

/**
 * The distance, zone code and pace range of a run session, for example "8.0 mi · E 9:05–9:35 /mi".
 * A tune-up race has no pace: "6.2 mi · fixed session". A carried run also says the day that it
 * comes from. A done or missed session says so instead.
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
  return `${inUnit(session.distanceM, unit)} · ${code}${range === null ? "" : ` ${range}`}${carriedDetail(session)}`;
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

/** The name of a run, for example "Easy run" or "2 x 2 mi". */
export function runName(session: RunSession): string {
  return session.description || RUN_TYPES[session.runType][1];
}

interface DetailWindowProps {
  plan: Plan;
  unit: DistanceUnit;
  /** Open the details of a session. */
  onOpen: (key: SessionKey) => void;
  /** Move a session by hand from its day to another day of its week; with none, none drags. */
  onMove?: OnMove | undefined;
  /** Today's ISO date: a session before it does not move. */
  today?: string;
  /** The ids of the sessions that a waiting proposal holds: they do not move. */
  held?: ReadonlySet<number>;
  /** Show only this many weeks, from the week of today on. */
  limit?: number;
  /** The first day of an open sickness: the sessions from it on are dimmed. */
  sickFrom?: string | null;
}

const NO_IDS: ReadonlySet<number> = new Set();

/** One row of a day: the session's kind, name and state, and what drags it. */
interface Row {
  key: SessionKey;
  tag: string;
  color: string | undefined;
  name: string;
  size: string;
  state: RunSession["state"];
  move: MoveSession | null;
}

/**
 * The weeks with full sessions, one compact row for each session: its day, kind, name, distance
 * or duration and state. A row opens the session's details. On a desktop, a session that can move
 * by hand drags to another day of its week. A tune-up race alone, in a skeleton week, does not
 * make a week of the detail window. Week 1 of a recovery block is optional.
 */
export function DetailWindow({
  plan,
  unit,
  onOpen,
  onMove,
  today = "",
  held = NO_IDS,
  limit,
  sickFrom = null,
}: DetailWindowProps): ReactElement {
  const [moved, setMoved] = useState<string | null>(null);
  // The session that the runner drags, and why a move did not apply.
  const [dragging, setDragging] = useState<MoveSession | null>(null);
  const [refused, setRefused] = useState<
    (RefusedMove & { move: MoveSession }) | null
  >(null);
  // While a move is sent, no other starts.
  const [pending, setPending] = useState(false);
  const runDays = new Set(plan.sessions.map((s) => s.on));
  const movable = (session: RunSession | LiftingSession, name: string) =>
    onMove === undefined
      ? null
      : moveSession(session, name, today, held, runDays);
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
    send(move, day, false);
  };
  const send = (move: MoveSession, day: string, force: boolean): void => {
    if (onMove === undefined) return;
    setPending(true);
    onMove(move.id, move.on, day, force)
      .then(
        () => {
          setRefused(null);
          setMoved(`Moved ${move.name} to ${formatShortDate(day)}.`);
        },
        (failure: unknown) => {
          setRefused({ ...refusedMove(day, failure), move });
        },
      )
      .finally(() => {
        setPending(false);
      });
  };
  const rowsOf = (day: string): Row[] => [
    ...plan.sessions
      .filter((s) => s.on === day)
      .map((s) => ({
        key: { kind: "run" as const, id: s.id, on: s.on },
        tag: RUN_TYPES[s.runType][0],
        color: ZONE_LABELS[s.paceZone][2],
        name: runName(s),
        size: `${inUnit(s.distanceM, unit)}${carriedDetail(s)}`,
        state: s.state,
        move: movable(s, runName(s)),
      })),
    ...plan.lifts
      .filter((l) => l.on === day)
      .map((l) => ({
        key: { kind: "lift" as const, id: l.id, on: l.on },
        tag: "LIFT",
        color: undefined,
        name: l.description || "Lifting",
        size: `${String(Math.round(l.minutes))} min`,
        state: l.state,
        move: movable(l, l.description || "Lifting"),
      })),
    ...plan.mobility
      .filter((m) => m.on === day)
      .map((m) => ({
        key: { kind: "mobility" as const, id: m.id, on: m.on },
        tag: "MOB",
        color: undefined,
        name: "Mobility",
        size: `${String(m.minutes)} min`,
        state: m.state,
        move: null,
      })),
  ];
  const full = plan.weeks
    .map((week) => ({ week, days: weekDays(week.startsOn) }))
    .filter(({ days }) =>
      [
        ...plan.sessions.filter((s) => s.runType !== "race"),
        ...plan.lifts,
        ...plan.mobility,
      ].some((s) => days.includes(s.on)),
    );
  const weeks =
    limit === undefined
      ? full
      : full.filter(({ days }) => (days.at(-1) ?? "") >= today).slice(0, limit);

  return (
    <section className="card detail" aria-label="Detail window">
      <div className="zones__head">
        <span className="label">
          {plan.kind === "maintenance"
            ? `${String(plan.weeks.length)} weeks · all full sessions`
            : plan.kind === "recovery"
              ? "Recovery block · easy weeks"
              : limit === undefined
                ? "Detail window · full sessions"
                : `Detail window · ${String(limit)} weeks of full sessions`}
        </span>
        <span className="muted detail-hint">
          {onMove === undefined
            ? "Open a session for its details"
            : "Open a session, or drag it inside its week"}
        </span>
      </div>
      {moved !== null && (
        <p role="status" className="muted">
          {moved}
        </p>
      )}
      {refused !== null && (
        <MoveRefused
          refused={refused}
          busy={pending}
          onForce={
            refused.canForce
              ? () => {
                  send(refused.move, refused.on, true);
                }
              : null
          }
        />
      )}
      <div className="detail__weeks">
        {weeks.map(({ week, days }) => {
          const total = plan.sessions
            .filter((s) => days.includes(s.on))
            .reduce((sum, s) => sum + s.distanceM, 0);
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
                  {plan.kind === "recovery" &&
                    week.number === 1 &&
                    " · optional"}
                </span>
              </div>
              <ol className="detail-week__days">
                {days.map((day) => {
                  const rows = rowsOf(day);
                  return (
                    <li
                      key={day}
                      className={`detail-day${rows.length === 0 ? " detail-day--rest" : ""}${dropsOn(day) ? " detail-day--drop" : ""}${day === today ? " detail-day--today" : ""}`}
                      onDragOver={(event) => {
                        if (dropsOn(day)) event.preventDefault();
                      }}
                      onDrop={(event) => {
                        event.preventDefault();
                        drop(day);
                      }}
                    >
                      <span className="label detail-day__date">
                        {formatShortDate(day)}
                      </span>
                      {rows.length === 0 && <span className="muted">Rest</span>}
                      {rows.map((row) => (
                        <button
                          key={`${row.key.kind}-${String(row.key.id)}`}
                          type="button"
                          className={`session${sickFrom !== null && day >= sickFrom ? " session--sick" : ""}`}
                          aria-label={`${row.name} ${formatShortDate(day)}`}
                          onClick={() => {
                            onOpen(row.key);
                          }}
                          {...dragOf(row.move)}
                        >
                          <span
                            className="session__tag"
                            style={{ color: row.color }}
                          >
                            {row.tag}
                          </span>
                          <b className="session__name">{row.name}</b>
                          <span className="muted">{row.size}</span>
                          <SessionChip
                            state={row.state}
                            labels="plan"
                            on={day}
                            id={row.key.kind === "run" ? row.key.id : null}
                          />
                        </button>
                      ))}
                    </li>
                  );
                })}
              </ol>
            </section>
          );
        })}
      </div>
    </section>
  );
}
