import type { ReactElement } from "react";

import type { DistanceUnit, Plan, SkeletonWeek } from "../api";
import { formatShortDate, metersPer } from "../format";

/** The weeks of the plan with full sessions. */
export const DETAIL_WEEKS = 2;

const PHASES = { base: "Base", build: "Build", peak: "Peak", taper: "Taper" };

function inUnit(meters: number, unit: DistanceUnit, digits: number): string {
  return (meters / metersPer(unit)).toFixed(digits);
}

function status(week: SkeletonWeek, last: number): string {
  if (week.number === last) return "Event week";
  return week.number <= DETAIL_WEEKS ? "Detail window" : "Skeleton";
}

/** The week-level outline: a row per week. */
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
                  <td className="num">{inUnit(week.longRunM, unit, 1)}</td>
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
