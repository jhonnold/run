import type { ReactElement } from "react";
import { Link } from "react-router";

import type { DistanceUnit, Plan, SessionState, WeightUnit } from "../api";
import { formatDay, formatLoad } from "../format";
import { useSync } from "../sync";
import { fromIsoDate, isoDate, sessionsPending } from "../weeks";
import {
  RUN_TYPES,
  inUnit,
  liftDetail,
  paceRange,
  runName,
  stateDetail,
} from "./DetailWindow";
import type { SessionKey } from "./DetailWindow";
import { Icon } from "../shell/Icon";
import { setsText } from "./LiftingCard";
import { NextUpCard, upcoming } from "./NextUpCard";
import { carriedText, wasText } from "./OriginalRun";
import { TodaySteps, stepsText } from "./RunSteps";
import { ZONE_LABELS } from "./PaceZone";
import { SessionChip } from "./SessionChip";
import type { ZonesState } from "./PaceZonesPanel";

/** What a week of the plan with no sessions yet says, in place of rest days. */
export const NOT_PLANNED = "This week's sessions are not planned yet.";

interface TodaySessionProps {
  plan: Plan;
  zones: ZonesState;
  unit: DistanceUnit;
  weight: WeightUnit;
  /** Open the details of a session. */
  onOpen: (key: SessionKey) => void;
}

const CHECK = "M5 12l5 5 9-10";

/** A session that is done today: completed, or partly. */
const DONE: readonly SessionState[] = ["completed", "partial"];

/**
 * Today's run, lifting and mobility sessions, with the pace range of each run's zone now; each
 * opens its details. A planned hard session lists its steps, and a lifting session that is
 * today's alone lists its exercises. A run that a disruption changed says what it was, and a
 * carried run the day that it comes from. Once today's sessions are done, a row says so, and the
 * next session leads.
 */
export function TodaySession({
  plan,
  zones,
  unit,
  weight,
  onOpen,
}: TodaySessionProps): ReactElement {
  const { now } = useSync();
  const today = isoDate(now);
  const runs = plan.sessions.filter((session) => session.on === today);
  const lifts = plan.lifts.filter((lift) => lift.on === today);
  const mobility = plan.mobility.filter((item) => item.on === today);
  const current = zones.kind === "ready" ? zones.zones : null;
  const all = [...runs, ...lifts, ...mobility];
  const empty = all.length === 0;
  const pending = sessionsPending(plan, now);
  const done =
    !empty &&
    all.every((item) => item.state !== "planned") &&
    all.some((item) => DONE.includes(item.state));
  // The session after today's, for a run that is still planned.
  const then = upcoming(plan, unit, today).find((item) => item.key.on > today);
  const alert = zones.kind === "error" && (
    <p role="alert">The pace zones cannot load. {zones.message}</p>
  );
  if (done) {
    const tomorrow = fromIsoDate(today);
    tomorrow.setDate(tomorrow.getDate() + 1);
    return (
      <section
        className="today-session today-session--done"
        aria-label="Today's session"
      >
        <NextUpCard
          plan={plan}
          zones={current}
          unit={unit}
          today={today}
          from={isoDate(tomorrow)}
          onOpen={onOpen}
        />
        {runs.map((session) => (
          <div key={session.on} className="today-done">
            <span className="today-done__mark">
              <Icon path={CHECK} size={16} />
            </span>
            <span>
              <b>Today done</b> · {runName(session)}
              {stateDetail(session, unit) === null
                ? ""
                : ` · ${stateDetail(session, unit) ?? ""}`}{" "}
              <SessionChip state={session.state} labels="plan" />
              {session.carriedFrom !== null && (
                <span className="today-done__was">
                  {carriedText(session.carriedFrom)}
                </span>
              )}
              {session.original !== null && (
                <span className="today-done__was">
                  {wasText(session.original, unit)}
                </span>
              )}
            </span>
            {session.activity !== null && (
              <Link to={`/activities/${String(session.activity.garminId)}`}>
                Review
              </Link>
            )}
          </div>
        ))}
        {runs.length === 0 && (
          <div className="today-done">
            <span className="today-done__mark">
              <Icon path={CHECK} size={16} />
            </span>
            <span>
              <b>Today done</b>
            </span>
          </div>
        )}
        {alert}
      </section>
    );
  }
  return (
    <section className="card today-session" aria-label="Today's session">
      {runs.map((session, index) => {
        const range = paceRange(session, current, unit);
        const detail = stateDetail(session, unit);
        const steps = session.state === "planned" && session.steps.length > 0;
        return (
          <button
            key={index}
            type="button"
            className="today-session__item"
            aria-label={`Today: ${runName(session)} ${inUnit(session.distanceM, unit)}${
              steps ? `: ${stepsText(session, unit)}` : ""
            }. Open details`}
            onClick={() => {
              onOpen({ kind: "run", id: session.id, on: session.on });
            }}
          >
            <span className="label">
              Today · {RUN_TYPES[session.runType][1]}
            </span>
            {session.description !== "" && <b>{session.description}</b>}
            <span className="today-session__main">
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
            </span>
            {session.carriedFrom !== null && (
              <span>{carriedText(session.carriedFrom)}</span>
            )}
            {session.original !== null && (
              <span>{wasText(session.original, unit)}</span>
            )}
            {detail !== null && <span>{detail}</span>}
            <SessionChip state={session.state} labels="plan" />
            {steps && (
              <TodaySteps session={session} zones={current} unit={unit} />
            )}
            {session.state === "planned" && then !== undefined && (
              <span className="today-session__then">
                Then {formatDay(then.key.on).slice(0, 3)} · {then.name}{" "}
                {then.size}
              </span>
            )}
          </button>
        );
      })}
      {lifts.map((lift) => (
        <button
          key={lift.on}
          type="button"
          className="today-session__item"
          aria-label={`Today: ${lift.description || "Lifting"}. Open details`}
          onClick={() => {
            onOpen({ kind: "lift", id: lift.id, on: lift.on });
          }}
        >
          <span className="label">Today · Lifting session</span>
          <b>{lift.description || "Lifting"}</b>
          <span>{liftDetail(lift)}</span>
          <SessionChip state={lift.state} labels="plan" />
          {lift.state === "planned" && runs.length === 0 && (
            <span className="today-session__lifts">
              {lift.exercises.map((exercise, index) => (
                <span key={index} className="today-session__lift">
                  <span>{exercise.name}</span>
                  <b>{setsText(exercise)}</b>
                  <span>{formatLoad(exercise.loadKg, weight)}</span>
                </span>
              ))}
            </span>
          )}
        </button>
      ))}
      {mobility.map((item) => (
        <button
          key={item.on}
          type="button"
          className="today-session__item"
          aria-label="Today: Mobility. Open details"
          onClick={() => {
            onOpen({ kind: "mobility", id: item.id, on: item.on });
          }}
        >
          <span className="label">Today · Mobility session</span>
          <b>Mobility · {item.minutes} min</b>
          <span>{item.description}</span>
          <SessionChip state={item.state} labels="plan" />
        </button>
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
      {alert}
    </section>
  );
}
