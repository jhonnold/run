import type { ReactElement } from "react";

import type { DistanceUnit, ListedActivity, PaceZones, Plan } from "../api";
import { formatDay, formatShortDate, metersPer } from "../format";
import { useSync } from "../sync";
import {
  fromIsoDate,
  isoDate,
  planWeek,
  sessionsPending,
  weekDays,
  weekStart,
  weeklyDistance,
} from "../weeks";
import {
  RUN_TYPES,
  inUnit,
  liftDetail,
  runDetail,
  runName,
} from "./DetailWindow";
import type { SessionKey } from "./DetailWindow";
import { ZONE_LABELS } from "./PaceZone";
import { SessionChip } from "./SessionChip";
import { NOT_PLANNED } from "./TodaySession";

export type ActivitiesState =
  | { kind: "loading" }
  | { kind: "ready"; activities: ListedActivity[] }
  | { kind: "error"; message: string };

const MONTH = new Intl.DateTimeFormat("en-US", {
  month: "short",
  timeZone: "UTC",
});

/** The dates of a week, for example "Nov 23–29" or "Nov 30–Dec 6". */
function weekRange(first: string, last: string): string {
  const month = (day: string) => MONTH.format(new Date(`${day}T00:00:00Z`));
  const date = (day: string) => String(fromIsoDate(day).getDate());
  const end = month(first) === month(last) ? "" : `${month(last)} `;
  return `${month(first)} ${date(first)}–${end}${date(last)}`;
}

interface WeekStripProps {
  plan: Plan;
  activities: ActivitiesState;
  /** The pace zones now, or null before the first result. */
  zones: PaceZones | null;
  unit: DistanceUnit;
  /** Open the details of a session. */
  onOpen: (key: SessionKey) => void;
}

/** This calendar week from Monday: each day's sessions, and the run distance done against planned. */
export function WeekStrip({
  plan,
  activities,
  zones,
  unit,
  onOpen,
}: WeekStripProps): ReactElement {
  const { now } = useSync();
  const today = isoDate(now);
  const days = weekDays(isoDate(weekStart(now)));
  const pending = sessionsPending(plan, now);
  const runs = plan.sessions.filter((session) => days.includes(session.on));
  // A week with no sessions yet plans the volume of its skeleton week.
  const planned = pending
    ? (planWeek(plan, now)?.volumeM ?? 0)
    : runs.reduce((sum, session) => sum + session.distanceM, 0);
  const done =
    activities.kind === "ready"
      ? (weeklyDistance(activities.activities, now, 1)[0]?.meters ?? 0)
      : null;
  return (
    <section className="card week-strip" aria-label="This week">
      <div className="zones__head">
        <span className="label">
          This week · {weekRange(days[0] ?? today, days[6] ?? today)}
        </span>
        {done === null ? (
          <span className="muted">{inUnit(planned, unit)} planned</span>
        ) : (
          <span className="muted">
            <b className="week-strip__done">
              {(done / metersPer(unit)).toFixed(1)}
            </b>{" "}
            / {inUnit(planned, unit)}
          </span>
        )}
      </div>
      <div className="week-strip__bar" aria-hidden="true">
        <div
          style={{
            width: `${String(done === null || planned === 0 ? 0 : Math.min(100, (done / planned) * 100))}%`,
          }}
        />
      </div>
      {activities.kind === "error" && (
        <p role="alert">The activities cannot load. {activities.message}</p>
      )}
      {pending && <p className="muted">{NOT_PLANNED}</p>}
      {today < plan.startsOn && (
        <p className="muted">Your plan starts {formatDay(plan.startsOn)}.</p>
      )}
      <ol className="week-strip__days">
        {days.map((day) => {
          const lifts = plan.lifts.filter((lift) => lift.on === day);
          const dayRuns = runs.filter((session) => session.on === day);
          const mobility = plan.mobility.filter((item) => item.on === day);
          return (
            <li
              key={day}
              className="week-strip__day"
              aria-current={day === today ? "date" : undefined}
            >
              <span className="label">{formatDay(day).slice(0, 3)}</span>
              <span className="week-strip__date">
                {fromIsoDate(day).getDate()}
              </span>
              {day === today && <span className="chip">Today</span>}
              {!pending &&
                dayRuns.length === 0 &&
                lifts.length === 0 &&
                mobility.length === 0 && <span className="muted">Rest</span>}
              {dayRuns.map((session, index) => (
                <button
                  key={index}
                  type="button"
                  className="session"
                  aria-label={`${runName(session)} ${formatShortDate(day)}`}
                  onClick={() => {
                    onOpen({ kind: "run", id: session.id, on: session.on });
                  }}
                >
                  <span
                    className="session__tag"
                    style={{ color: ZONE_LABELS[session.paceZone][2] }}
                  >
                    {RUN_TYPES[session.runType][0]}{" "}
                    {(session.distanceM / metersPer(unit)).toFixed(1)}
                  </span>
                  <b>{session.description || RUN_TYPES[session.runType][1]}</b>
                  <span className="muted">
                    {runDetail(session, zones, unit)}
                  </span>
                  <SessionChip
                    state={session.state}
                    labels="plan"
                    on={session.on}
                    id={session.id}
                  />
                </button>
              ))}
              {lifts.map((lift) => (
                <button
                  key={lift.on}
                  type="button"
                  className="session week-strip__lift"
                  aria-label={`${lift.description || "Lifting"} ${formatShortDate(day)}`}
                  onClick={() => {
                    onOpen({ kind: "lift", id: lift.id, on: lift.on });
                  }}
                >
                  <span className="session__tag">LIFT</span>
                  <b>{lift.description || "Lifting"}</b>
                  <span className="muted">{liftDetail(lift)}</span>
                  <SessionChip state={lift.state} labels="plan" on={lift.on} />
                </button>
              ))}
              {mobility.map((item) => (
                <button
                  key={item.on}
                  type="button"
                  className="session week-strip__lift"
                  aria-label={`Mobility ${formatShortDate(day)}`}
                  onClick={() => {
                    onOpen({ kind: "mobility", id: item.id, on: item.on });
                  }}
                >
                  <span className="session__tag">MOB</span>
                  <b>Mobility · {item.minutes} min</b>
                  <SessionChip state={item.state} labels="plan" />
                </button>
              ))}
            </li>
          );
        })}
      </ol>
    </section>
  );
}
