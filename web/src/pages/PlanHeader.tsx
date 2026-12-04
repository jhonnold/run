import type { ReactElement } from "react";
import { Link } from "react-router";

import type { Plan, PredictionsClient } from "../api";
import { targetText } from "../fields/TargetField";
import { formatDate, formatDuration, formatPace } from "../format";
import { usePrediction } from "../prediction";
import { useSettings } from "../settings";
import { useSync } from "../sync";
import { isoDate, weeksToGo } from "../weeks";

interface PlanHeaderProps {
  plan: Plan;
  predictions: PredictionsClient;
  /** The line above the event name. */
  label: string;
  /** Opens the event dialog; with none, a maintenance plan offers no event. */
  onAddEvent?: (() => void) | undefined;
}

/**
 * The event name, the goal, the predicted range, the event date and the weeks to go. A
 * maintenance plan has no goal and no weeks to go: it shows its weekly volume target instead.
 */
export function PlanHeader({
  plan,
  predictions,
  label,
  onAddEvent,
}: PlanHeaderProps): ReactElement {
  const { units } = useSettings();
  const { now } = useSync();
  const event = plan.event;
  const prediction = usePrediction(predictions, event?.distanceM ?? null);
  // A goal faster than the predicted range is kept, and the goal shows in the warning color.
  const tooFast =
    event !== null && prediction !== null && event.goalS < prediction.fastS;
  const toGo = event === null ? 0 : weeksToGo(event.runOn, now);
  if (plan.kind === "maintenance") {
    const unit = units.distance;
    const target = plan.weeklyTargetM;
    return (
      <>
        <div>
          <p className="label">{label}</p>
          <h1 className="page-title">Maintenance plan</h1>
        </div>
        <dl className="kpis kpis--2">
          <div className="kpi">
            <dt className="label">Weekly target</dt>
            <dd className="kpi__value">
              {target === null ? "—" : targetText(target, unit)}{" "}
              <span className="kpi__unit">{unit}/week</span>{" "}
              <Link className="kpi__link" to="/settings">
                Change
              </Link>
            </dd>
          </div>
          <div className="kpi">
            <dt className="label">
              {isoDate(now) < plan.startsOn ? "Starts" : "Started"}
            </dt>
            <dd className="kpi__value">{formatDate(plan.startsOn)}</dd>
          </div>
        </dl>
        {onAddEvent !== undefined && (
          <section className="card add-event" aria-label="Add an event">
            <span className="row__title">Training for something?</span>
            <p className="muted">
              Add an event, and Claude drafts an event plan from your current
              fitness. This plan stays active until you approve the new one.
            </p>
            <button
              type="button"
              className="button button--primary plan-add"
              onClick={onAddEvent}
            >
              Add an event
            </button>
          </section>
        )}
      </>
    );
  }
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
