import type { ReactElement } from "react";

import type { DistanceUnit } from "../api";
import {
  distanceName,
  formatDuration,
  formatMonthDay,
  formatPacePerKm,
  metersPer,
} from "../format";
import type { FitnessTrend, NextWeek, ZoneChange } from "../nextWeekApi";
import { ZONE_LABELS } from "./PaceZone";

/** "7 s/mi faster", "3 s/km slower", or "the same" from seconds per kilometer faster. */
function faster(sPerKm: number, unit: DistanceUnit): string {
  const s = Math.round((Math.abs(sPerKm) * metersPer(unit)) / 1000);
  if (s === 0) return "the same";
  return `${String(s)} s/${unit} ${sPerKm > 0 ? "faster" : "slower"}`;
}

export function signed(step: number): string {
  return `${step > 0 ? "+" : "−"}${Math.abs(step).toFixed(1)}`;
}

/** Why the trend moves the plan, or why it doesn't. */
function trendText(trend: FitnessTrend, unit: DistanceUnit): string {
  if (trend.vdot === null) {
    return `Not enough of a trend yet: ${String(trend.runs)} of 6 qualifying runs, over ${String(trend.runWeeks)} of 3 weeks. Runs with no heart rate don't count.`;
  }
  const parts = [
    trend.easyFasterSPerKm !== null &&
      `easy and long runs ${faster(trend.easyFasterSPerKm, unit)} at the same heart rate (zones 1–3)`,
    trend.thresholdFasterSPerKm !== null &&
      `threshold reps ${faster(trend.thresholdFasterSPerKm, unit)} while holding zone 4`,
  ].filter((part) => part !== false);
  const from = `From ${String(trend.runs)} runs over ${String(trend.runWeeks)} weeks: ${parts.join(", and ")}.`;
  if (trend.step === 0) return `${from} The trend matches the plan.`;
  const gap = trend.vdot - trend.currentVdot;
  return `${from} The trend says ${signed(gap)}; the plan takes half, capped at 1 a week.`;
}

export function TrendSection({
  nextWeek,
  unit,
}: {
  nextWeek: NextWeek;
  unit: DistanceUnit;
}): ReactElement {
  const { trend, vdot, nextVdot } = nextWeek;
  const weeks = trend?.weeks ?? [];
  return (
    <section className="card" aria-label="Fitness trend">
      <span className="label">
        Fitness trend · {String(weeks.length)} weeks · VDOT
      </span>
      {nextVdot === vdot ? (
        <p className="kpi__value">
          {vdot.toFixed(1)} <span className="muted">unchanged</span>
        </p>
      ) : (
        <p className="kpi__value">
          {vdot.toFixed(1)} → {nextVdot.toFixed(1)}{" "}
          <span className="muted">{signed(nextVdot - vdot)}</span>
        </p>
      )}
      {weeks.length > 0 && (
        <ul
          className="next-week__bars"
          aria-label={`Implied VDOT per week: ${weeks.map((w) => (w.vdot === null ? "none" : w.vdot.toFixed(1))).join(", ")}. Current ${vdot.toFixed(1)}.`}
        >
          {weeks.map((w) => (
            <li key={w.monday}>
              <span>{w.vdot === null ? "–" : w.vdot.toFixed(1)}</span>
              <span className="muted">{formatMonthDay(w.monday)}</span>
            </li>
          ))}
        </ul>
      )}
      {trend !== null && <p className="muted">{trendText(trend, unit)}</p>}
    </section>
  );
}

function zoneText(slow: number, fast: number, unit: DistanceUnit): string {
  return `${formatPacePerKm(fast, unit)}–${formatPacePerKm(slow, unit)}`;
}

export function Changes({
  nextWeek,
  unit,
}: {
  nextWeek: NextWeek;
  unit: DistanceUnit;
}): ReactElement {
  const zone = (z: ZoneChange) => [
    ZONE_LABELS[z.name][1],
    zoneText(z.slowSPerKm, z.fastSPerKm, unit),
    zoneText(z.nextSlowSPerKm, z.nextFastSPerKm, unit),
  ];
  const rows: [string, string[][]][] = [
    [`Pace zones · /${unit}`, nextWeek.zones.map(zone)],
    [
      "Predicted race times",
      nextWeek.predictions.map((p) => [
        distanceName(p.distanceM, unit),
        formatDuration(p.timeS),
        formatDuration(p.nextTimeS),
      ]),
    ],
  ];
  return (
    <>
      {rows.map(([label, lines]) => (
        <section key={label} className="card" aria-label={label}>
          <span className="label">{label}</span>
          {lines.map(([name = "", now = "", next = ""]) => (
            <p key={name} className="next-week__row">
              <span>{name}</span>
              <span>
                <span className="muted">{now}</span> → <b>{next}</b>
              </span>
            </p>
          ))}
        </section>
      ))}
    </>
  );
}
