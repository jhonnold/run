import type { ReactElement } from "react";

import type { WeightUnit } from "../api";
import type { HealthSeries } from "../healthSignalsApi";
import { chartLabel, formatMonthDay, formatSignal } from "../healthSignals";
import type { ChartSignal } from "../healthSignals";
import {
  HEIGHT,
  LEFT,
  WIDTH,
  gapPath,
  healthScale,
  isolated,
  xAt,
  yAt,
} from "./healthSeries";

export const COLORS: Record<ChartSignal, string> = {
  hrv: "#ff9f5a",
  resting_hr: "#ff7a93",
  sleep: "#34d0e8",
  body_battery: "#d4ff3a",
  stress: "#c9a0ff",
  steps: "#8fb4ff",
  vo2_max: "#34d0e8",
  weight: "#c9d0d8",
};
const BAND = "rgb(143 180 255 / 8%)";

/** The accessible name: the label, the range and the days with no value, so a gap can be read. */
export function chartName(
  label: string,
  points: HealthSeries["points"],
): string {
  const gaps = points.filter((point) => point.value === null).length;
  const days = `${label} over ${String(points.length)} days`;
  if (gaps === 0) return days;
  return `${days}, ${String(gaps)} ${gaps === 1 ? "day" : "days"} with no value`;
}

/** One signal over its days: the values, the 7-day average dashed, and the normal range shaded. */
export function HealthChart({
  signal,
  series,
  unit,
}: {
  signal: ChartSignal;
  series: HealthSeries;
  unit: WeightUnit;
}): ReactElement {
  const { points, normalRange } = series;
  const scale = healthScale(points, normalRange);
  const middle = (scale.min + scale.max) / 2;
  const last = points.length - 1;
  const dates = [...new Set([0, Math.floor(last / 2), last])];
  return (
    <svg
      role="img"
      aria-label={chartName(chartLabel(signal, unit), points)}
      viewBox={`0 0 ${String(WIDTH)} ${String(HEIGHT)}`}
      width="100%"
    >
      {normalRange !== null && (
        <rect
          x={LEFT}
          y={yAt(normalRange.high, scale)}
          width={WIDTH - LEFT}
          height={yAt(normalRange.low, scale) - yAt(normalRange.high, scale)}
          fill={BAND}
        />
      )}
      {[scale.max, middle, scale.min].map((value) => (
        <g key={value}>
          <line
            x1={LEFT}
            x2={WIDTH}
            y1={yAt(value, scale)}
            y2={yAt(value, scale)}
            className="run-charts__grid"
          />
          <text x={0} y={yAt(value, scale) + 4} className="run-charts__tick">
            {formatSignal(signal, value, unit)}
          </text>
        </g>
      ))}
      {dates.map((index) => {
        const point = points[index];
        if (point === undefined) return null;
        return (
          <text
            key={index}
            x={xAt(index, points.length)}
            y={HEIGHT - 3}
            textAnchor={
              index === 0 ? "start" : index === last ? "end" : "middle"
            }
            className="run-charts__tick"
          >
            {formatMonthDay(point.day)}
          </text>
        );
      })}
      <path
        d={gapPath(points, "value", scale)}
        fill="none"
        stroke={COLORS[signal]}
        strokeWidth={1.8}
        strokeLinejoin="round"
      />
      {isolated(points).map((index) => {
        const value = points[index]?.value;
        if (value === undefined || value === null) return null;
        return (
          <circle
            key={index}
            cx={xAt(index, points.length)}
            cy={yAt(value, scale)}
            r={2.5}
            fill={COLORS[signal]}
          />
        );
      })}
      <path
        d={gapPath(points, "average", scale)}
        fill="none"
        stroke="var(--text)"
        strokeWidth={1}
        strokeDasharray="3 3"
        opacity={0.6}
      />
    </svg>
  );
}
