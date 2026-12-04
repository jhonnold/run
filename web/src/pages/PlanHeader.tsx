import type { ReactElement } from "react";

import type { Plan, PredictionsClient } from "../api";
import { formatDate, formatDuration, formatPace } from "../format";
import { usePrediction } from "../prediction";
import { useSettings } from "../settings";
import { useSync } from "../sync";
import { weeksToGo } from "../weeks";

interface PlanHeaderProps {
  plan: Plan;
  predictions: PredictionsClient;
  /** The line above the event name. */
  label: string;
}

/** The event name, the goal, the predicted range, the event date and the weeks to go. */
export function PlanHeader({
  plan,
  predictions,
  label,
}: PlanHeaderProps): ReactElement {
  const { units } = useSettings();
  const { now } = useSync();
  const event = plan.event;
  const prediction = usePrediction(predictions, event?.distanceM ?? null);
  // A goal faster than the predicted range is kept, and the goal shows in the warning color.
  const tooFast =
    event !== null && prediction !== null && event.goalS < prediction.fastS;
  const toGo = event === null ? 0 : weeksToGo(event.runOn, now);
  return (
    <>
      <div>
        <p className="label">{label}</p>
        <h1 className="page-title">{event?.name ?? "Plan"}</h1>
      </div>
      {event !== null && (
        <dl className={prediction === null ? "kpis" : "kpis kpis--4"}>
          <div className="kpi">
            <dt className="label">Goal</dt>
            <dd
              className={tooFast ? "kpi__value kpi__value--warn" : "kpi__value"}
            >
              {formatDuration(event.goalS)}{" "}
              <span className="kpi__unit">
                {formatPace(event.goalS, event.distanceM, units.distance)} /
                {units.distance}
              </span>
            </dd>
          </div>
          {prediction !== null && (
            <div className="kpi">
              <dt className="label">Predicted</dt>
              <dd className="kpi__value">
                {formatDuration(prediction.fastS)}–
                {formatDuration(prediction.slowS)}{" "}
                <span className="kpi__unit">
                  from your {prediction.result.name}
                </span>
              </dd>
            </div>
          )}
          <div className="kpi">
            <dt className="label">Event</dt>
            <dd className="kpi__value">{formatDate(event.runOn)}</dd>
          </div>
          <div className="kpi">
            <dt className="label">To go</dt>
            <dd className="kpi__value">
              {toGo} <span className="kpi__unit">weeks</span>
            </dd>
          </div>
        </dl>
      )}
    </>
  );
}
