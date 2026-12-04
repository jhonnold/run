import type { ReactElement } from "react";

import type { DistanceUnit, Plan } from "../api";
import { formatDay } from "../format";
import { useSync } from "../sync";
import { isoDate, sessionsPending } from "../weeks";
import {
  RUN_TYPES,
  inUnit,
  liftDetail,
  paceRange,
  stateDetail,
} from "./DetailWindow";
import { ZONE_LABELS } from "./PaceZone";
import { SessionChip } from "./SessionChip";
import type { ZonesState } from "./PaceZonesPanel";

/** What a week of the plan with no sessions yet says, in place of rest days. */
export const NOT_PLANNED = "This week's sessions are not planned yet.";

interface TodaySessionProps {
  plan: Plan;
  zones: ZonesState;
  unit: DistanceUnit;
}

/** The run, lifting and mobility sessions of today, with the pace range of each run's zone now. */
export function TodaySession({
  plan,
  zones,
  unit,
}: TodaySessionProps): ReactElement {
  const { now } = useSync();
  const today = isoDate(now);
  const runs = plan.sessions.filter((session) => session.on === today);
  const lifts = plan.lifts.filter((lift) => lift.on === today);
  const mobility = plan.mobility.filter((item) => item.on === today);
  const current = zones.kind === "ready" ? zones.zones : null;
  const empty =
    runs.length === 0 && lifts.length === 0 && mobility.length === 0;
  const pending = sessionsPending(plan, now);
  return (
    <section className="card today-session" aria-label="Today's session">
      {runs.map((session, index) => {
        const range = paceRange(session, current, unit);
        const done = stateDetail(session, unit);
        return (
          <div key={index} className="today-session__item">
            <span className="label">
              Today · {RUN_TYPES[session.runType][1]}
            </span>
            {session.description !== "" && <b>{session.description}</b>}
            <div className="today-session__main">
              <span className="today-session__big">
                {inUnit(session.distanceM, unit)}
              </span>
              {session.runType === "race" ? (
                <span className="today-session__zone">Fixed session</span>
              ) : (
                <span className="today-session__zone">
                  <span>Pace zone · {ZONE_LABELS[session.paceZone][1]}</span>
                  {range !== null && (
                    <span className="today-session__range">{range}</span>
                  )}
                </span>
              )}
            </div>
            {done !== null && <span>{done}</span>}
            <SessionChip state={session.state} labels="plan" />
          </div>
        );
      })}
      {lifts.map((lift) => (
        <div key={lift.on} className="today-session__item">
          <span className="label">Today · Lifting session</span>
          <b>{lift.description || "Lifting"}</b>
          <span>{liftDetail(lift)}</span>
          <SessionChip state={lift.state} labels="plan" />
        </div>
      ))}
      {mobility.map((item) => (
        <div key={item.on} className="today-session__item">
          <span className="label">Today · Mobility session</span>
          <b>Mobility · {item.minutes} min</b>
          <span>{item.description}</span>
          <SessionChip state={item.state} labels="plan" />
        </div>
      ))}
      {empty && pending && (
        <div className="today-session__item">
          <span className="label">Today</span>
          <span>{NOT_PLANNED}</span>
        </div>
      )}
      {empty && !pending && (
        <div className="today-session__item">
          <span className="label">Today</span>
          <span className="today-session__big">Rest day</span>
          {today < plan.startsOn && (
            <span>Your plan starts {formatDay(plan.startsOn)}</span>
          )}
        </div>
      )}
      {zones.kind === "error" && (
        <p role="alert">The pace zones cannot load. {zones.message}</p>
      )}
    </section>
  );
}
