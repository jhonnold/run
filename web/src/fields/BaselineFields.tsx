import type { ReactElement } from "react";

import type {
  Baseline,
  BaselineCorrections,
  BaselineProposal,
  BaselineValues,
  DistanceUnit,
} from "../api";
import { formatDate, formatPacePerKm, metersPer, parsePace } from "../format";

export type BaselineField = keyof BaselineValues;

/** The text that the runner typed in each field. A field with no entry shows the saved value. */
export type BaselineEdits = Partial<Record<BaselineField, string>>;

interface FieldSpec {
  key: BaselineField;
  label: (unit: DistanceUnit) => string;
  format: (value: number, unit: DistanceUnit) => string;
  /** The value in meters, runs or seconds per kilometer, or null when the text is not valid. */
  parse: (text: string, unit: DistanceUnit) => number | null;
  invalid: string;
  source: (proposal: BaselineProposal, history: number) => string;
}

function positive(text: string): number | null {
  const value = Number(text.trim());
  return text.trim() !== "" && Number.isFinite(value) && value > 0
    ? value
    : null;
}

const distance = {
  format: (meters: number, unit: DistanceUnit) =>
    (meters / metersPer(unit)).toFixed(1),
  parse: (text: string, unit: DistanceUnit) => {
    const value = positive(text);
    return value === null ? null : value * metersPer(unit);
  },
  invalid: "Enter a distance, for example 25.5.",
};

const FIELDS: readonly FieldSpec[] = [
  {
    key: "weeklyDistanceM",
    label: (unit) => `Weekly volume (${unit})`,
    ...distance,
    source: (_, history) => `${String(history)}-week average`,
  },
  {
    key: "runsPerWeek",
    label: () => "Runs per week",
    format: (runs) => runs.toFixed(1),
    parse: positive,
    invalid: "Enter a number, for example 4.",
    source: (_, history) => `${String(history)}-week average`,
  },
  {
    key: "longestRunM",
    label: (unit) => `Longest run (${unit})`,
    ...distance,
    source: (proposal) => formatDate(proposal.longestRunOn),
  },
  {
    key: "easyPaceSPerKm",
    label: (unit) => `Easy pace (/${unit})`,
    format: formatPacePerKm,
    parse: parsePace,
    invalid: "Enter a pace, for example 9:15.",
    source: () => "Median of the slower half of your runs",
  },
];

export interface BaselineEntry {
  spec: FieldSpec;
  text: string;
  /** The value to save. Null keeps the proposal. Undefined when the text is not valid. */
  correction: number | null | undefined;
  note: string;
}

/** What each field shows, and what Continue would save. */
export function baselineEntries(
  baseline: Baseline,
  edits: BaselineEdits,
  unit: DistanceUnit,
): BaselineEntry[] {
  const { proposed, corrections, historyWeeks } = baseline;
  return FIELDS.map((spec) => {
    const saved = corrections[spec.key];
    const proposedText =
      proposed === null ? null : spec.format(proposed[spec.key], unit);
    const text =
      edits[spec.key] ??
      (saved === null ? (proposedText ?? "") : spec.format(saved, unit));
    if (text === proposedText && proposed !== null) {
      return {
        spec,
        text,
        correction: null,
        note: spec.source(proposed, historyWeeks),
      };
    }
    const value = spec.parse(text, unit);
    return {
      spec,
      text,
      correction: value ?? undefined,
      note:
        value === null
          ? text.trim() === ""
            ? "Enter your value."
            : spec.invalid
          : proposedText === null
            ? "Your value"
            : `Your value · proposed ${proposedText}`,
    };
  });
}

/** The corrections to save, or null while a field is not valid. */
export function baselineCorrections(
  entries: readonly BaselineEntry[],
): BaselineCorrections | null {
  const corrections: BaselineCorrections = {
    weeklyDistanceM: null,
    runsPerWeek: null,
    longestRunM: null,
    easyPaceSPerKm: null,
  };
  for (const { spec, correction } of entries) {
    if (correction === undefined) return null;
    corrections[spec.key] = correction;
  }
  return corrections;
}

interface BaselineFieldsProps {
  entries: readonly BaselineEntry[];
  unit: DistanceUnit;
  onChange: (key: BaselineField, text: string) => void;
}

/** A text field for each baseline value, with where the value comes from under it. */
export function BaselineFields({
  entries,
  unit,
  onChange,
}: BaselineFieldsProps): ReactElement {
  return (
    <div className="baseline-fields">
      {entries.map(({ spec, text, correction, note }) => {
        const id = `baseline-${spec.key}`;
        return (
          <div key={spec.key} className="field">
            <label htmlFor={id}>{spec.label(unit)}</label>
            <input
              id={id}
              className="input"
              inputMode={spec.key === "easyPaceSPerKm" ? "text" : "decimal"}
              value={text}
              aria-invalid={correction === undefined}
              aria-describedby={`${id}-note`}
              onChange={(event) => {
                onChange(spec.key, event.target.value);
              }}
            />
            <span
              id={`${id}-note`}
              className={
                correction === undefined && text.trim() !== ""
                  ? "hint hint--error"
                  : "hint"
              }
            >
              {note}
            </span>
          </div>
        );
      })}
    </div>
  );
}
