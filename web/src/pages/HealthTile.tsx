import type { ReactElement, ReactNode } from "react";

import type { WeightUnit } from "../api";
import {
  SIGNAL_LABELS,
  bmiOn,
  formatSignal,
  signalUnit,
} from "../healthSignals";
import type { HealthSeries, HealthSignals } from "../healthSignalsApi";

const WEEKDAY = new Intl.DateTimeFormat("en-US", {
  weekday: "short",
  timeZone: "UTC",
});

/** The note under a latest value: its 7-day average, its weekday when not today, and the BMI. */
function tileNote(
  series: HealthSeries,
  signals: HealthSignals,
  unit: WeightUnit,
): string {
  const { latest, signal } = series;
  if (latest === null) return "No value in 7 days";
  const parts: string[] = [];
  const average = series.points.find((p) => p.day === latest.day)?.average;
  if (average !== undefined && average !== null) {
    parts.push(`7-day avg ${formatSignal(signal, average, unit)}`);
  }
  if (latest.day !== signals.today) {
    parts.push(WEEKDAY.format(new Date(`${latest.day}T00:00:00Z`)));
  }
  const bmi = signal === "weight" ? bmiOn(signals, latest.day) : null;
  if (bmi !== null) parts.push(`BMI ${formatSignal("bmi", bmi, unit)}`);
  return parts.join(" · ");
}

/** The latest value of one signal, with its unit and note. A strip tile adds its sparkline. */
export function HealthTile({
  series,
  signals,
  unit,
  children,
}: {
  series: HealthSeries;
  signals: HealthSignals;
  unit: WeightUnit;
  children?: ReactNode;
}): ReactElement {
  const { latest, signal } = series;
  const suffix = signalUnit(signal, unit);
  return (
    <li className="health-tile">
      <span className="label health-tile__label">{SIGNAL_LABELS[signal]}</span>
      <span className="health-tile__value">
        {latest === null ? "—" : formatSignal(signal, latest.value, unit)}
        {latest !== null && suffix !== "" && (
          <span className="health-tile__unit"> {suffix}</span>
        )}
      </span>
      {children}
      <span className="health-tile__note">
        {tileNote(series, signals, unit)}
      </span>
    </li>
  );
}
