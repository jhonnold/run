import { useId } from "react";
import type { ReactElement } from "react";

import type { DistanceUnit } from "../api";
import { metersPer } from "../format";

/** The limits of the weekly volume target, as the server checks them: 8 to 160 km. */
const MIN_TARGET_M = 8_000;
const MAX_TARGET_M = 160_000;

/** The target in whole units, for example "25" for 25 miles. */
export function targetText(meters: number, unit: DistanceUnit): string {
  return String(Math.round(meters / metersPer(unit)));
}

/** The target in meters, or null when the text is not a number within the limits. */
export function parseTarget(text: string, unit: DistanceUnit): number | null {
  const meters = Number(text.trim()) * metersPer(unit);
  return text.trim() !== "" && meters >= MIN_TARGET_M && meters <= MAX_TARGET_M
    ? meters
    : null;
}

interface TargetFieldProps {
  text: string;
  onChange: (text: string) => void;
  unit: DistanceUnit;
  /** The weekly volume of the baseline in meters, or null when there is none. */
  baselineM: number | null;
}

/** The weekly volume target of a maintenance plan, in the runner's unit. */
export function TargetField({
  text,
  onChange,
  unit,
  baselineM,
}: TargetFieldProps): ReactElement {
  const id = useId();
  const outside = text.trim() !== "" && parseTarget(text, unit) === null;
  const per = metersPer(unit);
  return (
    <div className="field target-field">
      <label htmlFor={id}>Weekly volume target ({unit})</label>
      <input
        id={id}
        className="input"
        type="number"
        inputMode="decimal"
        value={text}
        onChange={(change) => {
          onChange(change.target.value);
        }}
      />
      {outside ? (
        <span className="form-error">
          Enter a weekly volume target from {(MIN_TARGET_M / per).toFixed(0)} to{" "}
          {(MAX_TARGET_M / per).toFixed(0)} {unit}.
        </span>
      ) : (
        baselineM !== null && (
          <span className="hint">
            Your baseline is {targetText(baselineM, unit)} {unit}/week
          </span>
        )
      )}
    </div>
  );
}
