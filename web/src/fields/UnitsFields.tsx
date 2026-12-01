import { useId } from "react";
import type { ReactElement } from "react";

import type { DistanceUnit, Units, WeightUnit } from "../api";

const DISTANCES: readonly [DistanceUnit, string][] = [
  ["mi", "Miles"],
  ["km", "Kilometers"],
];
const WEIGHTS: readonly [WeightUnit, string][] = [
  ["lb", "Pounds"],
  ["kg", "Kilograms"],
];

interface UnitsFieldsProps {
  value: Units;
  onChange: (units: Units) => void;
}

/** The distance and weight units, each as a pair of radio buttons. */
export function UnitsFields({
  value,
  onChange,
}: UnitsFieldsProps): ReactElement {
  return (
    <div className="units-fields">
      <Segmented
        legend="Distance"
        options={DISTANCES}
        value={value.distance}
        onChange={(distance) => {
          onChange({ ...value, distance });
        }}
      />
      <Segmented
        legend="Weight"
        options={WEIGHTS}
        value={value.weight}
        onChange={(weight) => {
          onChange({ ...value, weight });
        }}
      />
    </div>
  );
}

interface SegmentedProps<T extends string> {
  legend: string;
  options: readonly [T, string][];
  value: T;
  onChange: (value: T) => void;
}

function Segmented<T extends string>({
  legend,
  options,
  value,
  onChange,
}: SegmentedProps<T>): ReactElement {
  const name = useId();
  return (
    <fieldset className="segmented">
      <legend>{legend}</legend>
      <div className="segmented__options">
        {options.map(([option, label]) => (
          <label key={option} className="segmented__option">
            <input
              type="radio"
              name={name}
              value={option}
              checked={value === option}
              onChange={() => {
                onChange(option);
              }}
            />
            {label}
          </label>
        ))}
      </div>
    </fieldset>
  );
}
