import type { ReactElement } from "react";

import { metersPer, unitName } from "../format";
import { useSettings } from "../settings";
import { fromIsoDate } from "../weeks";
import type { WeekDistance } from "../weeks";

/** A distance with at most one decimal, for example "18" or "16.4". */
function shortDistance(distance: number): string {
  return String(Number(distance.toFixed(1)));
}

/** A bar for the run distance of each week, oldest first, this week last and highlighted. */
export function WeekBars({
  weeks,
}: {
  weeks: readonly WeekDistance[];
}): ReactElement {
  const { distance } = useSettings().units;
  const name = unitName(distance);
  const values = weeks.map((week) => ({
    start: week.start,
    value: week.meters / metersPer(distance),
  }));
  const top = Math.max(...values.map((week) => week.value), 1);
  const thisWeek = values.at(-1)?.value ?? 0;
  return (
    <section aria-label={`Weekly ${name}`} className="card chart">
      <span className="label">Weekly {name} · 12 weeks</span>
      <div
        role="img"
        aria-label={`Weekly ${name} for 12 weeks. This week ${shortDistance(thisWeek)} ${name}.`}
        className="chart__bars"
      >
        {values.map((week, index) => (
          <div
            key={week.start}
            className={
              index === values.length - 1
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
        {values.map((week) => {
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
