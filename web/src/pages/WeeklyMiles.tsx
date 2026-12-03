import type { ReactElement } from "react";

import type { Activity } from "../api";
import { WeekBars } from "../charts/WeekBars";
import { metersPer } from "../format";
import { useSettings } from "../settings";
import { fromIsoDate, weeklyDistance } from "../weeks";

const MONTH = new Intl.DateTimeFormat("en-US", { month: "long" });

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

/** The run distance of each of the last 12 weeks, this week last. */
export function WeeklyMilesChart({
  activities,
  now,
}: SummaryProps): ReactElement {
  return <WeekBars weeks={weeklyDistance(activities, now)} />;
}
