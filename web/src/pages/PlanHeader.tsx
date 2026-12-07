import type { ReactElement } from "react";
import { Link } from "react-router";

import type {
  CurrentFitness,
  DistanceUnit,
  Plan,
  PredictionsClient,
} from "../api";
import { targetText } from "../fields/TargetField";
import type { FitnessState } from "../fitness";
import {
  formatDate,
  formatDuration,
  formatPace,
  formatPacePerKm,
} from "../format";
import { usePrediction } from "../prediction";
import { useSettings } from "../settings";
import { useSync } from "../sync";
import { isoDate, weeksToGo } from "../weeks";
import { PlanMenu } from "./PlanMenu";
import type { MenuItem } from "./PlanMenu";

interface PlanHeaderProps {
  plan: Plan;
  predictions: PredictionsClient;
  /** The line above the event name. */
  label: string;
  /** Opens the event dialog; with none, a maintenance plan offers no event. */
  onAddEvent?: (() => void) | undefined;
  /** Current fitness, which the offer of an event shows. */
  fitness?: FitnessState | undefined;
  /** Opens the tune-up race dialog; with none, an event plan offers no tune-up race. */
  onAddTuneUp?: (() => void) | undefined;
  /** Opens the event dialog to change the event; with none, an event plan offers no change. */
  onEditEvent?: (() => void) | undefined;
  /** Opens the Change plan dialog; with none, the plan offers no change. */
  onChangePlan?: (() => void) | undefined;
  /** Opens the dialog of a new result; with none, the menu has no such item. */
  onLogResult?: (() => void) | undefined;
  /** Opens a request for an adjustment; with none, an event plan offers none. */
  onAsk?: (() => void) | undefined;
}

/** The button that opens the Change plan dialog, if the plan offers one. */
function ChangePlan({
  onChangePlan,
}: {
  onChangePlan: (() => void) | undefined;
}): ReactElement | null {
  if (onChangePlan === undefined) return null;
  return (
    <button type="button" className="button plan-add" onClick={onChangePlan}>
      Change plan
    </button>
  );
}

/** The weekly volume, long run and threshold pace that an event plan starts from. */
function FitnessFigures({
  fitness,
  unit,
}: {
  fitness: CurrentFitness;
  unit: DistanceUnit;
}): ReactElement {
  return (
    <>
      <dl className="fitness">
        <div className="fitness__item">
          <dt className="label">Volume</dt>
          <dd>
            {targetText(fitness.weeklyDistanceM, unit)} {unit}/wk
          </dd>
        </div>
        <div className="fitness__item">
          <dt className="label">Long run</dt>
          <dd>
            {targetText(fitness.longestRunM, unit)} {unit}
          </dd>
        </div>
        <div className="fitness__item">
          <dt className="label">T pace</dt>
          <dd>
            {formatPacePerKm(fitness.thresholdSPerKm, unit)} /{unit}
          </dd>
        </div>
      </dl>
      <p className="muted">
        {fitness.source === "runs"
          ? "From your last 4 full weeks of runs."
          : "From your baseline, as there are too few recent runs."}
      </p>
    </>
  );
}

/**
 * The event name, the goal, the predicted range, the event date and the weeks to go. A
 * maintenance plan has no goal and no weeks to go: it shows its weekly volume target instead. A
 * recovery block shows its name only.
 */
export function PlanHeader({
  plan,
  predictions,
  label,
  onAddEvent,
  fitness,
  onAddTuneUp,
  onEditEvent,
  onChangePlan,
  onLogResult,
  onAsk,
}: PlanHeaderProps): ReactElement {
  const { units } = useSettings();
  const { now } = useSync();
  const event = plan.event;
  const prediction = usePrediction(predictions, event?.distanceM ?? null);
  // A goal faster than the predicted range is kept, and the goal shows in the warning color.
  const tooFast =
    event !== null && prediction !== null && event.goalS < prediction.fastS;
  const toGo = event === null ? 0 : weeksToGo(event.runOn, now);
  if (plan.kind === "recovery") {
    return (
      <div>
        <p className="label">{label}</p>
        <h1 className="page-title">Recovery block</h1>
      </div>
    );
  }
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
        <ChangePlan onChangePlan={onChangePlan} />
        {onAddEvent !== undefined && (
          <section className="card add-event" aria-label="Add an event">
            <span className="row__title">Training for something?</span>
            <p className="muted">
              Add an event, and Claude drafts an event plan from your current
              fitness. This plan stays active until you approve the new one.
            </p>
            {fitness?.kind === "ready" && (
              <FitnessFigures fitness={fitness.fitness} unit={unit} />
            )}
            {fitness?.kind === "error" && (
              <p className="muted">{fitness.message}</p>
            )}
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
  const items: MenuItem[] = [];
  if (onEditEvent !== undefined) {
    items.push({ label: "Edit event or goal", onSelect: onEditEvent });
  }
  if (onAddTuneUp !== undefined) {
    items.push({ label: "Add tune-up race", onSelect: onAddTuneUp });
  }
  if (onLogResult !== undefined) {
    items.push({ label: "Log a race or time trial", onSelect: onLogResult });
  }
  if (onChangePlan !== undefined) {
    items.push({ label: "Change plan", onSelect: onChangePlan });
  }
  return (
    <>
      <div className="plan-head">
        <div>
          <p className="label">{label}</p>
          <h1 className="page-title">{event?.name ?? "Plan"}</h1>
          {plan.planTypeName !== null && (
            <p className="muted">Follows {plan.planTypeName}</p>
          )}
        </div>
        <div className="plan-head__actions">
          {onAsk !== undefined && (
            <button type="button" className="button plan-ask" onClick={onAsk}>
              Ask for an adjustment
            </button>
          )}
          <PlanMenu label="Plan actions" items={items} />
        </div>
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
