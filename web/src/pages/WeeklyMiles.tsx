import type { ReactElement } from "react";

import type { Activity } from "../api";
import { metersPer, unitName } from "../format";
import { useSettings } from "../settings";
import { fromIsoDate, weeklyDistance } from "../weeks";

const MONTH = new Intl.DateTimeFormat("en-US", { month: "long" });

/** A distance with at most one decimal, for example "18" or "16.4". */
function shortDistance(distance: number): string {
  return String(Number(distance.toFixed(1)));
}

interface SummaryProps {
  activities: readonly Activity[];
  now: Date;
}

/** This month's distance, runs and lifting. Session KPIs come with links. */
export function MonthKpis({ activities, now }: SummaryProps): ReactElement {
  const { distance } = useSettings().units;
  const month = activities.filter((activity) => {
    const day = fromIsoDate(activity.startedAt);
    return (
      day.getFullYear() === now.getFullYear() &&
      day.getMonth() === now.getMonth()
    );
  });
  const runs = month.filter((activity) => activity.type === "run");
  const meters = runs.reduce((sum, run) => sum + (run.distanceM ?? 0), 0);
  const kpis: [string, string, string][] = [
    [MONTH.format(now), (meters / metersPer(distance)).toFixed(1), distance],
    ["Runs", String(runs.length), ""],
    ["Lifting", String(month.length - runs.length), ""],
  ];
  return (
    <dl className="kpis">
      {kpis.map(([label, value, unit]) => (
        <div key={label} className="kpi">
          <dt className="label">{label}</dt>
          <dd className="kpi__value">
            {value}
            {unit && <span className="kpi__unit"> {unit}</span>}
          </dd>
        </div>
      ))}
    </dl>
  );
}

export function WeeklyMilesChart({
  activities,
  now,
}: SummaryProps): ReactElement {
  const { distance } = useSettings().units;
  const name = unitName(distance);
  const weeks = weeklyDistance(activities, now).map((week) => ({
    start: week.start,
    value: week.meters / metersPer(distance),
  }));
  const top = Math.max(...weeks.map((week) => week.value), 1);
  const thisWeek = weeks.at(-1)?.value ?? 0;
  return (
    <section aria-label={`Weekly ${name}`} className="card chart">
      <span className="label">Weekly {name} · 12 weeks</span>
      <div
        role="img"
        aria-label={`Weekly ${name} for 12 weeks. This week ${shortDistance(thisWeek)} ${name}.`}
        className="chart__bars"
      >
        {weeks.map((week, index) => (
          <div
            key={week.start}
            className={
              index === weeks.length - 1
                ? "chart__col chart__col--current"
                : "chart__col"
            }
          >
            <span className="chart__value">{shortDistance(week.value)}</span>
            <div
              className="chart__bar"
              style={{ height: `${String((week.value / top) * 100)}%` }}
            />
          </div>
        ))}
      </div>
      <div className="chart__weeks" aria-hidden="true">
        {weeks.map((week) => {
          const day = fromIsoDate(week.start);
          return (
            <span key={week.start}>
              {day.getMonth() + 1}/{day.getDate()}
            </span>
          );
        })}
      </div>
    </section>
  );
}
