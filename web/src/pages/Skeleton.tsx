import type { ReactElement } from "react";

import type { DistanceUnit, Plan, SkeletonWeek, WeekChange } from "../api";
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

/** A proposed week's volume before and after, whole, or with 1 decimal when whole reads the
 * same, so a change never reads "18→18". */
function volumes(change: WeekChange, unit: DistanceUnit): [string, string] {
  const digits =
    inUnit(change.volumeBeforeM, unit, 0) ===
    inUnit(change.volumeAfterM, unit, 0)
      ? 1
      : 0;
  return [
    inUnit(change.volumeBeforeM, unit, digits),
    inUnit(change.volumeAfterM, unit, digits),
  ];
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
  /** The weeks that waiting proposals change, over the current ones. */
  proposed?: readonly WeekChange[] | undefined;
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

/** A bar per week with its long run. The current week, if any, is marked, and a week that a
 * proposal changes shows its proposed volume and long run. */
export function SkeletonChart({
  plan,
  unit,
  current,
  proposed = [],
}: SkeletonChartProps): ReactElement {
  const peak = Math.max(...plan.weeks.map((week) => week.volumeM));
  const top = plan.weeks.find((week) => week.volumeM === peak);
  const now =
    current === undefined ? "" : ` Week ${String(current)} is this week.`;
  // The backend lists only the weeks whose volume or long run changes. A later proposal of
  // the same week wins.
  const changes = new Map(proposed.map((w) => [w.number, w]));
  const proposals = [...changes.values()]
    .sort((a, b) => a.number - b.number)
    .map(
      (w) =>
        ` Week ${String(w.number)} has a proposal: ${volumes(w, unit).join(" to ")} ${unitName(unit)}, long run ${inUnit(w.longRunBeforeM, unit, 1)} to ${inUnit(w.longRunAfterM, unit, 1)}.`,
    )
    .join("");
  return (
    <section className="card skeleton" aria-label="Skeleton">
      <span className="label">Skeleton · weekly {unitName(unit)}</span>
      <div
        className="skeleton__bars"
        role="img"
        aria-label={`Weekly ${unitName(unit)} across ${String(plan.weeks.length)} weeks, peaking at ${inUnit(peak, unit, 0)} in week ${String(top?.number ?? 1)}.${now}${proposals}`}
      >
        {plan.weeks.map((week) => {
          const change = changes.get(week.number);
          const volume = change?.volumeAfterM ?? week.volumeM;
          const longRun = change?.longRunAfterM ?? week.longRunM;
          return (
            <div
              key={week.number}
              className={[
                "skeleton__col",
                week.number === current ? " skeleton__col--current" : "",
                change === undefined ? "" : " skeleton__col--proposed",
              ].join("")}
            >
              <span>
                {change === undefined
                  ? inUnit(week.volumeM, unit, 0)
                  : volumes(change, unit).join("→")}
              </span>
              <div className="skeleton__track">
                <div
                  className={`skeleton__bar phase--${week.phase}`}
                  style={{ height: `${String((volume / peak) * 100)}%` }}
                >
                  <span
                    className="skeleton__long"
                    style={{
                      bottom: `${String((longRun / volume) * 100)}%`,
                    }}
                  />
                </div>
              </div>
              <span>{week.number}</span>
            </div>
          );
        })}
      </div>
      {changes.size > 0 && (
        <p className="skeleton__legend" aria-hidden="true">
          <span className="skeleton__swatch" /> Proposal
        </p>
      )}
    </section>
  );
}

/** The week-level outline: the chart, then a table. */
export function Skeleton({
  plan,
  unit,
  proposed,
}: {
  plan: Plan;
  unit: DistanceUnit;
  proposed?: readonly WeekChange[] | undefined;
}): ReactElement {
  const last = plan.weeks.length;
  return (
    <>
      <SkeletonChart plan={plan} unit={unit} proposed={proposed} />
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
