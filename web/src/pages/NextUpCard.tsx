import type { ReactElement } from "react";

import type { DistanceUnit, PaceZones, Plan } from "../api";
import { formatShortDate } from "../format";
import { fromIsoDate, isoDate } from "../weeks";
import { RUN_TYPES, inUnit, paceRange, runName } from "./DetailWindow";
import type { SessionKey } from "./DetailWindow";
import { PROFILE_NAMES } from "./LiftingCard";
import { ZONE_LABELS } from "./PaceZone";
import { aboutMinutes } from "./SessionDialog";

/** A session that has not happened yet, in the order of the plan. */
interface Upcoming {
  key: SessionKey;
  name: string;
  /** "10.0 mi" or "40 min". */
  size: string;
}

/** The planned sessions from today on, by day: runs first, then lifting, then mobility. */
export function upcoming(
  plan: Plan,
  unit: DistanceUnit,
  today: string,
): Upcoming[] {
  const planned = (s: { on: string; state: string }) =>
    s.on >= today && s.state === "planned";
  return [
    ...plan.sessions.filter(planned).map((s) => ({
      key: { kind: "run" as const, id: s.id, on: s.on },
      name: runName(s),
      size: inUnit(s.distanceM, unit),
      rank: 0,
    })),
    ...plan.lifts.filter(planned).map((l) => ({
      key: { kind: "lift" as const, id: l.id, on: l.on },
      name: l.description || "Lifting",
      size: `${String(Math.round(l.minutes))} min`,
      rank: 1,
    })),
    ...plan.mobility.filter(planned).map((m) => ({
      key: { kind: "mobility" as const, id: m.id, on: m.on },
      name: "Mobility",
      size: `${String(m.minutes)} min`,
      rank: 2,
    })),
  ]
    .sort((a, b) => a.key.on.localeCompare(b.key.on) || a.rank - b.rank)
    .map(({ key, name, size }) => ({ key, name, size }));
}

/** "today, Sat 12/12", "tomorrow, Sun 12/13" or "Mon 12/14". */
export function whenText(on: string, today: string): string {
  const next = fromIsoDate(today);
  next.setDate(next.getDate() + 1);
  const prefix =
    on === today ? "today, " : on === isoDate(next) ? "tomorrow, " : "";
  return `${prefix}${formatShortDate(on)}`;
}

/** Minutes as "1:33" from an hour on, else "51 min". */
function clock(minutes: number): string {
  if (minutes < 60) return `${String(minutes)} min`;
  return `${String(Math.floor(minutes / 60))}:${String(minutes % 60).padStart(2, "0")}`;
}

interface NextUpCardProps {
  plan: Plan;
  /** The pace zones now, or null before the first result. */
  zones: PaceZones | null;
  unit: DistanceUnit;
  today: string;
  onOpen: (key: SessionKey) => void;
  /** The line at the top; "Next up" by default. */
  title?: string;
  /** The first day to look from; today by default. */
  from?: string;
}

/**
 * The next session that is not done, in the accent color: its day, distance or duration, pace
 * zone and time, then the session after it. It opens the session's details. Nothing when no
 * session is left.
 */
export function NextUpCard({
  plan,
  zones,
  unit,
  today,
  onOpen,
  title = "Next up",
  from = today,
}: NextUpCardProps): ReactElement | null {
  const [next, then] = upcoming(plan, unit, from);
  if (next === undefined) return null;
  const run =
    next.key.kind === "run"
      ? plan.sessions.find((s) =>
          next.key.id === null ? s.on === next.key.on : s.id === next.key.id,
        )
      : undefined;
  const lift =
    next.key.kind === "lift"
      ? plan.lifts.find((l) =>
          next.key.id === null ? l.on === next.key.on : l.id === next.key.id,
        )
      : undefined;
  const when = whenText(next.key.on, today);
  const range = run === undefined ? null : paceRange(run, zones, unit);
  const minutes = run === undefined ? null : aboutMinutes(run, zones);
  return (
    <button
      type="button"
      className="next-up"
      aria-label={`${title}: ${when}, ${next.name} ${next.size}. Open details`}
      onClick={() => {
        onOpen(next.key);
      }}
    >
      <span className="next-up__when">
        {title} · {when}
      </span>
      <span className="next-up__main">
        <span className="next-up__big">
          {run === undefined ? next.name : inUnit(run.distanceM, unit)}
        </span>
        <span className="next-up__type">
          {run !== undefined
            ? RUN_TYPES[run.runType][1]
            : lift !== undefined
              ? `${String(Math.round(lift.minutes))} min · ${PROFILE_NAMES[lift.profile].toLowerCase()}`
              : next.size}
        </span>
      </span>
      {run !== undefined && run.runType !== "race" && (
        <span className="next-up__facts">
          <span>
            Pace zone {ZONE_LABELS[run.paceZone][0]}
            {range === null ? "" : ` · ${range}`}
          </span>
          {minutes !== null && <span>about {clock(minutes)}</span>}
        </span>
      )}
      {then !== undefined && (
        <span className="next-up__then">
          Then {formatShortDate(then.key.on).slice(0, 3)} · {then.name}{" "}
          {then.size}
        </span>
      )}
    </button>
  );
}
