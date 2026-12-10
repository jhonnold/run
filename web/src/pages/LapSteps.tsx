import type { ReactElement, ReactNode } from "react";

import type { DistanceUnit, LapSteps, ReviewLap, ReviewStep } from "../api";
import {
  formatDistance,
  formatDuration,
  formatPace,
  formatVerdict,
} from "../format";
import { ZONE_LABELS } from "./PaceZone";

const MATCH_CHIPS: Record<LapSteps["match"], string> = {
  automatic: "Matched automatically",
  manual: "Matched by you",
  none: "Not matched",
};

/** "Lap 3", "Laps 3–4" or "No laps", from positions counted from 0. */
export function lapNames(laps: number[]): string {
  const first = laps[0];
  const last = laps[laps.length - 1];
  if (first === undefined || last === undefined) return "No laps";
  if (first === last) return `Lap ${String(first + 1)}`;
  return `Laps ${String(first + 1)}–${String(last + 1)}`;
}

function pace(timerS: number, distanceM: number, unit: DistanceUnit): string {
  return distanceM > 0 ? formatPace(timerS, distanceM, unit) : "—";
}

/**
 * The laps of a hard session grouped by its steps: each step with its laps added up, then the
 * laps themselves (on a desk). When the laps do not fit the steps, a notice and the plain laps.
 */
export function LapStepsCard({
  lapSteps,
  laps,
  unit,
  action,
}: {
  lapSteps: LapSteps;
  laps: ReviewLap[];
  unit: DistanceUnit;
  action?: ReactNode;
}): ReactElement {
  const matched = lapSteps.match !== "none";
  return (
    <section aria-label="Laps by step" className="card card--flush lap-steps">
      <div className="section-head lap-steps__head">
        <h2 className="label">Laps by step · from activity file</h2>
        <span className={`chip${matched ? " chip--muted" : " chip--warn"}`}>
          {MATCH_CHIPS[lapSteps.match]}
        </span>
        {action}
      </div>
      {!matched && (
        <div className="lap-steps__notice" role="note">
          <strong>These laps don&apos;t fit the steps</strong>
          <p>
            A step change falls inside a lap, so no step can be scored. This
            happens when a lap wasn&apos;t pressed at the change. Match the laps
            yourself, or leave them as they are.
          </p>
        </div>
      )}
      <table className="lap-table lap-steps__table">
        <thead>
          <tr>
            <th scope="col">{matched ? "Step · laps" : "Lap"}</th>
            <th scope="col">{unit === "mi" ? "Mi" : "Km"}</th>
            {matched && (
              <th scope="col" className="lap-steps__plan">
                Plan
              </th>
            )}
            <th scope="col">Time</th>
            <th scope="col">Pace</th>
            <th scope="col">HR</th>
            {matched && <th scope="col">Result</th>}
          </tr>
        </thead>
        {matched ? (
          lapSteps.steps.map((step, index) => (
            // Steps have no id, and their order never changes.
            <StepRows key={index} step={step} laps={laps} unit={unit} />
          ))
        ) : (
          <tbody>
            {laps.map((lap, index) => (
              // Lap names repeat, so the position is the key.
              <tr key={index}>
                <th scope="row">{lap.name}</th>
                <td>{formatDistance(lap.distanceM, unit)}</td>
                <td>{formatDuration(lap.timerS)}</td>
                <td className="lap-table__pace">
                  {pace(lap.timerS, lap.distanceM, unit)}
                </td>
                <td>{lap.averageHr ?? "—"}</td>
              </tr>
            ))}
          </tbody>
        )}
      </table>
    </section>
  );
}

function StepRows({
  step,
  laps,
  unit,
}: {
  step: ReviewStep;
  laps: ReviewLap[];
  unit: DistanceUnit;
}): ReactElement {
  const work = step.kind === "rep";
  return (
    <tbody
      className={
        work ? "lap-steps__group lap-steps__group--rep" : "lap-steps__group"
      }
    >
      <tr className="lap-steps__step">
        <th scope="row">
          {step.name}
          <span className="lap-steps__laps">
            {lapNames(step.laps)} · {ZONE_LABELS[step.zone][0]}
          </span>
        </th>
        <td>{formatDistance(step.distanceM, unit)}</td>
        <td className="lap-steps__plan">
          {formatDistance(step.plannedM, unit)}
        </td>
        <td>{formatDuration(step.timerS)}</td>
        <td className="lap-table__pace">
          {pace(step.timerS, step.distanceM, unit)}
        </td>
        <td>{step.averageHr ?? "—"}</td>
        <td
          className={
            step.score === null
              ? undefined
              : `rep__verdict rep__verdict--${step.score.verdict}`
          }
        >
          {step.score === null ? "—" : formatVerdict(step.score, unit)}
        </td>
      </tr>
      {step.laps.map((position) => {
        const lap = laps[position];
        if (lap === undefined) return null;
        return (
          <tr key={position} className="lap-steps__lap">
            <th scope="row">{lap.name}</th>
            <td>{formatDistance(lap.distanceM, unit)}</td>
            <td className="lap-steps__plan" />
            <td>{formatDuration(lap.timerS)}</td>
            <td>{pace(lap.timerS, lap.distanceM, unit)}</td>
            <td>{lap.averageHr ?? "—"}</td>
            <td />
          </tr>
        );
      })}
    </tbody>
  );
}
