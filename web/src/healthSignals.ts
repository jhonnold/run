import { useEffect, useState } from "react";

import type { WeightUnit } from "./api";
import { KG_PER_LB } from "./format";
import type {
  HealthSeries,
  HealthSignal,
  HealthSignals,
  HealthSignalsClient,
  RangeDays,
} from "./healthSignalsApi";

/** The signals that get a chart: every one but BMI, which shows as a note with weight. */
export type ChartSignal = Exclude<HealthSignal, "bmi">;

export const CHART_SIGNALS: readonly ChartSignal[] = [
  "hrv",
  "resting_hr",
  "sleep",
  "body_battery",
  "stress",
  "steps",
  "vo2_max",
  "weight",
];

export const SIGNAL_LABELS: Record<HealthSignal, string> = {
  sleep: "Sleep",
  hrv: "HRV",
  resting_hr: "Resting HR",
  body_battery: "Body battery",
  stress: "Stress",
  steps: "Steps",
  vo2_max: "VO2 max",
  weight: "Weight",
  bmi: "BMI",
};

export const CHART_LABELS: Record<ChartSignal, string> = {
  hrv: "HRV · ms",
  resting_hr: "Resting HR · bpm",
  sleep: "Sleep · hours",
  body_battery: "Body battery · highest",
  stress: "Stress · daily avg",
  steps: "Steps",
  vo2_max: "VO2 max",
  weight: "Weight",
};

/** The label of a chart. Weight shows in the runner's unit. */
export function chartLabel(signal: ChartSignal, unit: WeightUnit): string {
  const label = CHART_LABELS[signal];
  return signal === "weight" ? `${label} · ${unit}` : label;
}

/** The unit that follows a value on a tile, or "" for none. */
export function signalUnit(signal: HealthSignal, unit: WeightUnit): string {
  const units: Record<HealthSignal, string> = {
    sleep: "h",
    hrv: "ms",
    resting_hr: "bpm",
    body_battery: "",
    stress: "avg",
    steps: "",
    vo2_max: "",
    weight: unit,
    bmi: "",
  };
  return units[signal];
}

/** Format a value in SI units, as the Health page shows it, without its unit: sleep "7:12",
 * weight "172.4" (lb) or "78.2" (kg), steps "6,210", BMI "24.1", the rest whole numbers. */
export function formatSignal(
  signal: HealthSignal,
  value: number,
  unit: WeightUnit,
): string {
  switch (signal) {
    case "sleep": {
      const minutes = Math.round(value / 60);
      const hours = Math.floor(minutes / 60);
      return `${String(hours)}:${String(minutes % 60).padStart(2, "0")}`;
    }
    case "weight":
      return (unit === "lb" ? value / KG_PER_LB : value).toFixed(1);
    case "bmi":
      return value.toFixed(1);
    case "steps":
      return Math.round(value).toLocaleString("en-US");
    case "hrv":
    case "resting_hr":
    case "body_battery":
    case "stress":
    case "vo2_max":
      return String(Math.round(value));
  }
}

const MONTH_DAY = new Intl.DateTimeFormat("en-US", {
  month: "short",
  day: "numeric",
  timeZone: "UTC",
});

/** Format an ISO date as, for example, "Aug 31". */
export function formatMonthDay(isoDate: string): string {
  return MONTH_DAY.format(new Date(`${isoDate}T00:00:00Z`));
}

export type HealthSignalsState =
  | { kind: "loading" }
  | { kind: "ready"; signals: HealthSignals }
  | { kind: "error"; message: string };

/** The health signals over `days` days. A new range keeps the old values until it loads. */
export function useHealthSignals(
  client: HealthSignalsClient,
  days: RangeDays,
): HealthSignalsState {
  const [state, setState] = useState<HealthSignalsState>({ kind: "loading" });

  useEffect(() => {
    let active = true;
    client(days).then(
      (signals) => {
        if (active) setState({ kind: "ready", signals });
      },
      (error: unknown) => {
        if (active) {
          const message =
            error instanceof Error ? error.message : "Unknown error.";
          setState({ kind: "error", message });
        }
      },
    );
    return () => {
      active = false;
    };
  }, [client, days]);

  return state;
}

/** The series of one signal. */
export function seriesOf(
  signals: HealthSignals,
  signal: HealthSignal,
): HealthSeries | undefined {
  return signals.signals.find((series) => series.signal === signal);
}

/** The BMI that Garmin returned with the weight of a day, or null. */
export function bmiOn(signals: HealthSignals, day: string): number | null {
  const point = seriesOf(signals, "bmi")?.points.find((p) => p.day === day);
  return point?.value ?? null;
}
