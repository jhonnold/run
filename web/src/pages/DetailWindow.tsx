import type { ReactElement } from "react";

import type {
  DistanceUnit,
  PaceZones,
  Plan,
  RunSession,
  RunType,
} from "../api";
import { formatShortDate, metersPer } from "../format";
import { fromIsoDate, isoDate } from "../weeks";
import { ZONE_LABELS, formatZone } from "./PaceZone";

const RUN_TYPES: Record<RunType, [string, string]> = {
  easy: ["EASY", "Easy run"],
  long: ["LONG", "Long run"],
  threshold: ["T", "Threshold run"],
  interval: ["I", "Intervals"],
  repetition: ["R", "Repetitions"],
};

/** The 7 ISO dates of the week that starts on `monday`. */
function weekDays(monday: string): string[] {
  const start = fromIsoDate(monday);
  return Array.from({ length: 7 }, (_, index) =>
    isoDate(
      new Date(start.getFullYear(), start.getMonth(), start.getDate() + index),
    ),
  );
}

function inUnit(meters: number, unit: DistanceUnit): string {
  return `${(meters / metersPer(unit)).toFixed(1)} ${unit}`;
}

interface DetailWindowProps {
  plan: Plan;
  /** The pace zones now, or null before the first result. */
  zones: PaceZones | null;
  unit: DistanceUnit;
}

/** The weeks with full sessions. Each session's paces come from the pace zones now. */
export function DetailWindow({
  plan,
  zones,
  unit,
}: DetailWindowProps): ReactElement {
  const weeks = plan.weeks
    .map((week) => ({ week, days: weekDays(week.startsOn) }))
    .filter(({ days }) => plan.sessions.some((s) => days.includes(s.on)));

  function detail(session: RunSession): string {
    const zone = zones?.zones.find((item) => item.name === session.paceZone);
    const code = ZONE_LABELS[session.paceZone][0];
    const range =
      zone === undefined ? "" : ` ${formatZone(zone, unit)} /${unit}`;
    return `${inUnit(session.distanceM, unit)} · ${code}${range}`;
  }

  return (
    <section className="card" aria-label="Detail window">
      <span className="label">Detail window · full sessions</span>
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
              <span className="muted">{inUnit(total, unit)}</span>
            </div>
            <ol className="detail-week__days">
              {days.map((day) => (
                <li key={day} className="detail-day">
                  <span className="label">{formatShortDate(day)}</span>
                  {sessions
                    .filter((session) => session.on === day)
                    .map((session, index) => (
                      <div key={index} className="session">
                        <span
                          className="session__tag"
                          style={{ color: ZONE_LABELS[session.paceZone][2] }}
                        >
                          {RUN_TYPES[session.runType][0]}
                        </span>
                        <b>
                          {session.description || RUN_TYPES[session.runType][1]}
                        </b>
                        <span className="muted">{detail(session)}</span>
                      </div>
                    ))}
                </li>
              ))}
            </ol>
          </section>
        );
      })}
    </section>
  );
}
