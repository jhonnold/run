import { useState } from "react";
import type { ReactElement } from "react";

import type { WeightUnit } from "../api";
import { HealthChart } from "../charts/HealthChart";
import { formatDay } from "../format";
import {
  CHART_SIGNALS,
  bmiOn,
  chartLabel,
  formatSignal,
  seriesOf,
  useHealthSignals,
} from "../healthSignals";
import type { ChartSignal } from "../healthSignals";
import { RANGE_DAYS } from "../healthSignalsApi";
import type {
  HealthSeries,
  HealthSignals,
  HealthSignalsClient,
  HealthSyncStatus,
  RangeDays,
} from "../healthSignalsApi";
import { useSettings } from "../settings";
import { isoDate } from "../weeks";
import { HealthTile } from "./HealthTile";
import { SuggestionCards } from "./SuggestionCard";

const RANGE_LABELS: Record<RangeDays, string> = {
  14: "14 d",
  30: "30 d",
  90: "90 d",
  365: "1 y",
};

export const NO_SIGNALS_YET =
  "No health signals yet. They appear after the next Garmin sync.";

/** The text of a failed health read: its error and the time of the last good read. */
export function syncFailure(sync: HealthSyncStatus): string {
  const text = `Health signals could not sync: ${sync.error ?? "Unknown error."}`;
  if (sync.lastSyncedAt === null) return text;
  return `${text} Last synced ${formatDay(isoDate(new Date(sync.lastSyncedAt)))}.`;
}

function chartNote(
  signal: ChartSignal,
  series: HealthSeries,
  signals: HealthSignals,
  unit: WeightUnit,
): string {
  const values = series.points.flatMap((p) =>
    p.value === null ? [] : [p.value],
  );
  if (values.length === 0) return "No values";
  const mean = values.reduce((sum, value) => sum + value, 0) / values.length;
  const note = `Avg ${formatSignal(signal, mean, unit)}`;
  const bmi =
    signal === "weight" && series.latest !== null
      ? bmiOn(signals, series.latest.day)
      : null;
  return bmi === null
    ? note
    : `${note} · BMI ${formatSignal("bmi", bmi, unit)}`;
}

function HealthView({
  signals,
  unit,
}: {
  signals: HealthSignals;
  unit: WeightUnit;
}): ReactElement {
  const { sync } = signals;
  return (
    <>
      {sync.state === "never" && <p className="muted">{NO_SIGNALS_YET}</p>}
      {sync.state === "failed" && (
        <p role="alert" className="banner banner--warn">
          {syncFailure(sync)}
        </p>
      )}
      <section aria-label="Today">
        <ul className="health-tiles">
          {CHART_SIGNALS.map((signal) => {
            const series = seriesOf(signals, signal);
            return (
              series !== undefined && (
                <HealthTile
                  key={signal}
                  series={series}
                  signals={signals}
                  unit={unit}
                />
              )
            );
          })}
        </ul>
      </section>
      <div className="health-charts">
        {CHART_SIGNALS.map((signal) => {
          const series = seriesOf(signals, signal);
          if (series === undefined) return null;
          const label = chartLabel(signal, unit);
          return (
            <section
              key={signal}
              className="card health-chart"
              aria-label={label}
            >
              <div className="section-head section-head--inset">
                <span className="label">{label}</span>
                <span className="muted">
                  {chartNote(signal, series, signals, unit)}
                </span>
              </div>
              <HealthChart signal={signal} series={series} unit={unit} />
            </section>
          );
        })}
      </div>
      <p className="muted health-caption">
        Dashed line: 7-day average. Shaded band: your normal range. BMI shows
        when Garmin returns it with weight.
      </p>
    </>
  );
}

/** Today's health signals and their charts over a range of days. They are soft inputs. */
export function Health({
  client,
}: {
  client: HealthSignalsClient;
}): ReactElement {
  const [days, setDays] = useState<RangeDays>(90);
  const state = useHealthSignals(client, days);
  const { units } = useSettings();
  return (
    <div className="health">
      <header className="page-header">
        <div>
          <p className="label">Garmin health signals · soft inputs</p>
          <h1 className="page-title">Health</h1>
        </div>
        <div role="group" aria-label="Range" className="range">
          {RANGE_DAYS.map((range) => (
            <button
              key={range}
              type="button"
              className="range__button"
              aria-pressed={range === days}
              onClick={() => {
                setDays(range);
              }}
            >
              {RANGE_LABELS[range]}
            </button>
          ))}
        </div>
      </header>
      <SuggestionCards />
      {state.kind === "loading" && <p className="muted">Loading…</p>}
      {state.kind === "error" && (
        <p role="alert" className="banner banner--warn">
          {state.message}
        </p>
      )}
      {state.kind === "ready" && (
        <HealthView signals={state.signals} unit={units.weight} />
      )}
    </div>
  );
}
