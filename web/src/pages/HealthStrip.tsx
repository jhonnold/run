import type { ReactElement } from "react";
import { Link } from "react-router";

import { COLORS } from "../charts/HealthChart";
import {
  HEIGHT,
  LEFT,
  WIDTH,
  gapPath,
  healthScale,
  isolated,
  xAt,
  yAt,
} from "../charts/healthSeries";
import { seriesOf, useHealthSignals } from "../healthSignals";
import type { ChartSignal } from "../healthSignals";
import type { HealthSeries, HealthSignalsClient } from "../healthSignalsApi";
import { useSettings } from "../settings";
import { NO_SIGNALS_YET, syncFailure } from "./Health";
import { HealthTile } from "./HealthTile";

const STRIP_SIGNALS: readonly ChartSignal[] = [
  "hrv",
  "resting_hr",
  "sleep",
  "body_battery",
  "stress",
  "weight",
];

/** The values of one signal as a small line. A day with no value breaks it; a lone value is a dot. */
function Sparkline({
  signal,
  series,
}: {
  signal: ChartSignal;
  series: HealthSeries;
}): ReactElement {
  const { points } = series;
  const scale = healthScale(points, null);
  const dots = isolated(points).flatMap((index) => {
    const value = points[index]?.value;
    if (value === undefined || value === null) return [];
    return [
      `M${String(xAt(index, points.length))} ${String(yAt(value, scale))}h0`,
    ];
  });
  const line = {
    fill: "none",
    stroke: COLORS[signal],
    strokeLinecap: "round",
  } as const;
  return (
    <svg
      className="health-strip__spark"
      viewBox={`${String(LEFT)} 5 ${String(WIDTH - LEFT)} ${String(HEIGHT - 20)}`}
      preserveAspectRatio="none"
      aria-hidden="true"
    >
      <path
        d={gapPath(points, "value", scale)}
        {...line}
        strokeWidth={2}
        vectorEffect="non-scaling-stroke"
      />
      <path
        d={dots.join(" ")}
        {...line}
        strokeWidth={4}
        vectorEffect="non-scaling-stroke"
      />
    </svg>
  );
}

/** The latest health signals on Today, with a line of the last 14 days. They are soft inputs. */
export function HealthStrip({
  client,
}: {
  client: HealthSignalsClient;
}): ReactElement | null {
  const state = useHealthSignals(client, 14);
  const { units } = useSettings();
  // Loading or a failed request leaves the rest of Today as it is.
  if (state.kind !== "ready") return null;
  const { signals } = state;
  const { sync } = signals;
  return (
    <section aria-label="Health signals" className="health-strip">
      <div className="section-head section-head--inset">
        <span className="label">Health signals · last 14 days</span>
        <Link to="/health">All health signals</Link>
      </div>
      {sync.state === "never" && <p className="muted">{NO_SIGNALS_YET}</p>}
      {sync.state === "failed" && <p className="muted">{syncFailure(sync)}</p>}
      {sync.state !== "never" && (
        <ul className="health-strip__tiles">
          {STRIP_SIGNALS.map((signal) => {
            const series = seriesOf(signals, signal);
            return (
              series !== undefined && (
                <HealthTile
                  key={signal}
                  series={series}
                  signals={signals}
                  unit={units.weight}
                >
                  <Sparkline signal={signal} series={series} />
                </HealthTile>
              )
            );
          })}
        </ul>
      )}
    </section>
  );
}
