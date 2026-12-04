import type { ReactElement } from "react";

import type { DistanceUnit, Plan, SkeletonWeek } from "../api";
import {
  distanceName,
  formatMonthDay,
  formatShortDate,
  metersPer,
  unitName,
} from "../format";
import { weekDays } from "../weeks";

/** The weeks of the plan with full sessions. */
export const DETAIL_WEEKS = 2;

/** The name of each phase. */
export const PHASES = {
  base: "Base",
  build: "Build",
  peak: "Peak",
  taper: "Taper",
};

function inUnit(meters: number, unit: DistanceUnit, digits: number): string {
  return (meters / metersPer(unit)).toFixed(digits);
}

function status(week: SkeletonWeek, last: number): string {
  if (week.number === last) return "Event week";
  return week.number <= DETAIL_WEEKS ? "Detail window" : "Skeleton";
}

interface SkeletonChartProps {
  plan: Plan;
  unit: DistanceUnit;
  /** The number of this week, if the plan holds it. */
  current?: number | undefined;
}

/** The long run of a week, with each tune-up race in it, for example "14.0 · 10K Feb 27". */
function longRunText(
  plan: Plan,
  week: SkeletonWeek,
  unit: DistanceUnit,
): string {
  const days = weekDays(week.startsOn);
  const races = plan.sessions
    .filter((s) => s.runType === "race" && days.includes(s.on))
    .map(
      (s) => ` · ${distanceName(s.distanceM, unit)} ${formatMonthDay(s.on)}`,
    );
  return inUnit(week.longRunM, unit, 1) + races.join("");
}

/** A bar per week with its long run. The current week, if any, is marked. */
export function SkeletonChart({
  plan,
  unit,
  current,
}: SkeletonChartProps): ReactElement {
  const peak = Math.max(...plan.weeks.map((week) => week.volumeM));
  const top = plan.weeks.find((week) => week.volumeM === peak);
  const now =
    current === undefined ? "" : ` Week ${String(current)} is this week.`;
  return (
    <section className="card skeleton" aria-label="Skeleton">
      <span className="label">Skeleton · weekly {unitName(unit)}</span>
      <div
        className="skeleton__bars"
        role="img"
        aria-label={`Weekly ${unitName(unit)} across ${String(plan.weeks.length)} weeks, peaking at ${inUnit(peak, unit, 0)} in week ${String(top?.number ?? 1)}.${now}`}
      >
        {plan.weeks.map((week) => (
          <div
            key={week.number}
            className={
              week.number === current
                ? "skeleton__col skeleton__col--current"
                : "skeleton__col"
            }
          >
            <span>{inUnit(week.volumeM, unit, 0)}</span>
            <div className="skeleton__track">
              <div
                className={`skeleton__bar phase--${week.phase}`}
                style={{ height: `${String((week.volumeM / peak) * 100)}%` }}
              >
                <span
                  className="skeleton__long"
                  style={{
                    bottom: `${String((week.longRunM / week.volumeM) * 100)}%`,
                  }}
                />
              </div>
            </div>
            <span>{week.number}</span>
          </div>
        ))}
      </div>
    </section>
  );
}

/** The week-level outline: the chart, then a table. */
export function Skeleton({
  plan,
  unit,
}: {
  plan: Plan;
  unit: DistanceUnit;
}): ReactElement {
  const last = plan.weeks.length;
  return (
    <>
      <SkeletonChart plan={plan} unit={unit} />
      <section className="card card--flush" aria-label="Skeleton by week">
        <div className="table-scroll">
          <table className="activity-table skeleton-table">
            <thead>
              <tr>
                <th scope="col">Wk</th>
                <th scope="col">Starts</th>
                <th scope="col">Phase</th>
                <th scope="col" className="num">
                  Volume ({unit})
                </th>
                <th scope="col" className="num">
                  Long run ({unit})
                </th>
                <th scope="col">Status</th>
              </tr>
            </thead>
            <tbody>
              {plan.weeks.map((week) => (
                <tr key={week.number}>
                  <th scope="row">{week.number}</th>
                  <td>{formatShortDate(week.startsOn)}</td>
                  <td className={`phase--${week.phase}`}>
                    {PHASES[week.phase]}
                  </td>
                  <td className="num">{inUnit(week.volumeM, unit, 0)}</td>
                  <td className="num">{longRunText(plan, week, unit)}</td>
                  <td>{status(week, last)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </section>
    </>
  );
}
