import { useEffect, useState } from "react";
import type { ReactElement } from "react";
import { Link } from "react-router";

import type { DistanceUnit, EventResult, PlansClient } from "../api";
import {
  formatDay,
  formatDuration,
  formatMonthDay,
  formatPace,
} from "../format";
import { inUnit } from "./DetailWindow";

export type EventResultState =
  | { kind: "loading" }
  | { kind: "ready"; result: EventResult | null }
  | { kind: "error"; message: string };

/** The goal event of the last recovery block and its finish, read while `enabled`. */
export function useEventResult(
  client: PlansClient,
  enabled: boolean,
): EventResultState {
  const [state, setState] = useState<EventResultState>({ kind: "loading" });

  useEffect(() => {
    if (!enabled) return;
    let active = true;
    client.eventResult().then(
      (result) => {
        if (active) setState({ kind: "ready", result });
      },
      (error: unknown) => {
        if (active) {
          const message =
            error instanceof Error ? error.message : "Unknown error.";
          setState({ kind: "error", message });
        }
      },
    );
    return () => {
      active = false;
    };
  }, [client, enabled]);

  return state;
}

interface EventResultCardProps {
  state: EventResultState;
  unit: DistanceUnit;
  /** The short card of Today: the name, the finish time and the goal. */
  compact?: boolean;
}

/**
 * The finish time of the goal event against its goal. With no finish yet, the card says so: a
 * run of about the event distance on its date becomes the result when it syncs.
 */
export function EventResultCard({
  state,
  unit,
  compact = false,
}: EventResultCardProps): ReactElement | null {
  if (state.kind === "error") {
    return <p role="alert">The event result cannot load. {state.message}</p>;
  }
  if (state.kind === "loading" || state.result === null) return null;
  const { event, activity, met } = state.result;
  // A goal event always has a goal today; a result with none shows no goal and no chip.
  const goal = event.goalS > 0 ? event.goalS : null;
  const goalText = goal === null ? null : `goal ${formatDuration(goal)}`;
  if (compact) {
    return (
      <section className="card" aria-label="Last event">
        <span className="label">
          Last event · {formatMonthDay(event.runOn)}
        </span>
        <b>{event.name}</b>
        <div className="lift__mark">
          {activity === null ? (
            <span className="muted">No finish found.</span>
          ) : (
            <span className="result__time">
              {formatDuration(activity.durationS)}
            </span>
          )}
          {goalText !== null && <span className="muted">{goalText}</span>}
        </div>
      </section>
    );
  }
  const pace =
    activity === null
      ? null
      : `${formatPace(activity.durationS, event.distanceM, unit)} /${unit}`;
  return (
    <section className="card" aria-label="Event result">
      <div className="lift__mark">
        <span className="label">Goal event · {formatDay(event.runOn)}</span>
        {goal !== null && met !== null && (
          <span className={met ? "chip" : "chip chip--skipped"}>
            {met ? "Goal met" : "Goal missed"}
          </span>
        )}
      </div>
      {activity === null ? (
        <>
          <p className="muted">
            {`No finish found yet. A run of about ${inUnit(event.distanceM, unit)} on ${formatDay(event.runOn)} becomes the result when it syncs.`}
          </p>
          {goalText !== null && <span className="muted">{goalText}</span>}
        </>
      ) : (
        <>
          <span className="result__time">
            {formatDuration(activity.durationS)}
          </span>
          {goalText !== null && <span className="muted">{goalText}</span>}
          <span className="muted">
            {pace}
            {activity.averageHr !== null &&
              ` · HR ${String(Math.round(activity.averageHr))}`}
          </span>
          {goal !== null && activity.durationS > goal && (
            <span>
              {formatDuration(activity.durationS - goal)} slower than the goal
            </span>
          )}
          <Link to={`/activities/${String(activity.garminId)}`}>
            Review the race
          </Link>
        </>
      )}
    </section>
  );
}
