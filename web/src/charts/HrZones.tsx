import type { ReactElement } from "react";

import type { HrZoneTime } from "../api";
import { formatDuration } from "../format";

const COLORS = ["#5b6573", "#4c82ff", "#34d0e8", "#ff9f5a", "#ff5c7a"];

/** Whole percentages that add up to 100, each rounded down or up by its remainder. */
export function percentages(times: readonly number[]): number[] {
  const total = times.reduce((sum, time) => sum + time, 0);
  if (total <= 0) return times.map(() => 0);
  const exact = times.map((time) => (time / total) * 100);
  const whole = exact.map(Math.floor);
  const order = exact
    .map((value, index) => ({ index, remainder: value - (whole[index] ?? 0) }))
    .sort((a, b) => b.remainder - a.remainder);
  const missing = 100 - whole.reduce((sum, value) => sum + value, 0);
  for (const { index } of order.slice(0, missing)) {
    whole[index] = (whole[index] ?? 0) + 1;
  }
  return whole;
}

function range({ floorBpm, ceilingBpm }: HrZoneTime): string {
  if (floorBpm === null) return `< ${String(ceilingBpm ?? 0)} bpm`;
  if (ceilingBpm === null) return `${String(floorBpm)}+ bpm`;
  return `${String(floorBpm)}–${String(ceilingBpm - 1)} bpm`;
}

/** The time of the run in each heart rate zone, as a bar and a row per zone. */
export function HrZones({ zones }: { zones: HrZoneTime[] }): ReactElement {
  const shares = percentages(zones.map((zone) => zone.timeS));
  return (
    <section aria-label="Heart rate zones" className="card hr-zones">
      <h2 className="label">Time in HR zones</h2>
      <div className="hr-zones__bar" aria-hidden="true">
        {zones.map((zone, index) => (
          <span
            key={zone.zone}
            style={{
              width: `${String(shares[index] ?? 0)}%`,
              background: COLORS[index],
            }}
          />
        ))}
      </div>
      <ul className="hr-zones__list">
        {zones.map((zone, index) => (
          <li key={zone.zone} className="hr-zones__row">
            <span
              className="hr-zones__swatch"
              style={{ background: COLORS[index] }}
              aria-hidden="true"
            />
            <span className="hr-zones__name">Z{zone.zone}</span>
            <span className="muted">{range(zone)}</span>
            <span>{formatDuration(zone.timeS)}</span>
            <span className="muted">{shares[index] ?? 0}%</span>
          </li>
        ))}
      </ul>
    </section>
  );
}
