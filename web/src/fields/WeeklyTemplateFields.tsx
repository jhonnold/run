import { useId } from "react";
import type { ReactElement } from "react";

import { WEEKDAYS } from "../api";
import type { DistanceUnit, Weekday, WeeklyTemplate } from "../api";
import { metersPer } from "../format";
import { useSettings } from "../settings";

const DAY_NAMES: Record<Weekday, string> = {
  monday: "Monday",
  tuesday: "Tuesday",
  wednesday: "Wednesday",
  thursday: "Thursday",
  friday: "Friday",
  saturday: "Saturday",
  sunday: "Sunday",
};

const SESSION_MINUTES = [30, 45, 60, 75, 90];
const LONG_RUN_MINUTES = [90, 120, 150, 180, 210, 240];
/** The long run shares the runner may pick in place of the default, from 25% to 50%. */
const LONG_RUN_SHARES = [0.25, 0.3, 0.35, 0.4, 0.45, 0.5];
/** The longest long runs the runner may pick, in the distance unit. */
const LONGEST_LONG_RUNS: Record<DistanceUnit, number[]> = {
  mi: [10, 12, 14, 16, 18, 20, 22, 24],
  km: [16, 20, 24, 28, 32, 35, 38],
};

/** Minutes as "45 min", "90 min", "2 h" or "2 h 30". */
function formatMinutes(minutes: number): string {
  if (minutes < 120) return `${String(minutes)} min`;
  const rest = minutes % 60;
  const hours = `${String(Math.floor(minutes / 60))} h`;
  return rest === 0 ? hours : `${hours} ${String(rest).padStart(2, "0")}`;
}

/** The days with `day` added or taken out, from Monday to Sunday. */
function toggle(days: readonly Weekday[], day: Weekday): Weekday[] {
  return WEEKDAYS.filter((each) =>
    each === day ? !days.includes(day) : days.includes(each),
  );
}

interface WeeklyTemplateFieldsProps {
  value: WeeklyTemplate;
  onChange: (template: WeeklyTemplate) => void;
}

/**
 * A card for each day with Run and Lift, then the long run day, the longest sessions and the
 * runner's long run limits.
 */
export function WeeklyTemplateFields({
  value,
  onChange,
}: WeeklyTemplateFieldsProps): ReactElement {
  const id = useId();
  return (
    <>
      <div className="week-days">
        {WEEKDAYS.map((day) => {
          const run = value.runDays.includes(day);
          const lift = value.liftingDays.includes(day);
          const note =
            day === value.longRunDay ? "Long run" : run || lift ? "" : "Rest";
          return (
            <fieldset
              key={day}
              className={run || lift ? "week-day week-day--on" : "week-day"}
            >
              <legend>{DAY_NAMES[day].slice(0, 3)}</legend>
              <label>
                <input
                  type="checkbox"
                  checked={run}
                  onChange={() => {
                    onChange({ ...value, runDays: toggle(value.runDays, day) });
                  }}
                />
                Run
              </label>
              <label>
                <input
                  type="checkbox"
                  checked={lift}
                  onChange={() => {
                    onChange({
                      ...value,
                      liftingDays: toggle(value.liftingDays, day),
                    });
                  }}
                />
                Lift
              </label>
              <span
                className={
                  note === "Long run" ? "week-day__note--long" : "muted"
                }
              >
                {note}
              </span>
            </fieldset>
          );
        })}
      </div>
      <div className="week-limits">
        <div className="field">
          <label htmlFor={`${id}-long`}>Long run day</label>
          <select
            id={`${id}-long`}
            className="input"
            value={value.longRunDay}
            onChange={(event) => {
              const day = WEEKDAYS.find((each) => each === event.target.value);
              if (day !== undefined) onChange({ ...value, longRunDay: day });
            }}
          >
            {WEEKDAYS.map((day) => (
              <option key={day} value={day}>
                {DAY_NAMES[day]}
              </option>
            ))}
          </select>
        </div>
        <MinutesField
          label="Max weekday session"
          choices={SESSION_MINUTES}
          value={value.maxSessionMin}
          onChange={(maxSessionMin) => {
            onChange({ ...value, maxSessionMin });
          }}
        />
        <MinutesField
          label="Max long run"
          choices={LONG_RUN_MINUTES}
          value={value.maxLongRunMin}
          onChange={(maxLongRunMin) => {
            onChange({ ...value, maxLongRunMin });
          }}
        />
        <LongRunLimitFields value={value} onChange={onChange} />
      </div>
    </>
  );
}

/** The runner's long run limits, for every plan: the long run share and the longest long run. */
export function LongRunLimitFields({
  value,
  onChange,
}: WeeklyTemplateFieldsProps): ReactElement {
  const unit = useSettings().units.distance;
  const per = metersPer(unit);
  return (
    <>
      <ChoiceField
        label="Long run share"
        empty="Default (33%)"
        choices={LONG_RUN_SHARES.map((share) => ({
          value: share,
          label: `up to ${String(Math.round(share * 100))}% of the week`,
        }))}
        value={value.longRunShareMax}
        onChange={(longRunShareMax) => {
          onChange({ ...value, longRunShareMax });
        }}
      />
      <ChoiceField
        label="Longest long run"
        empty="No limit"
        choices={LONGEST_LONG_RUNS[unit].map((distance) => ({
          value: distance * per,
          label: `${String(distance)} ${unit}`,
        }))}
        value={value.longRunMaxM}
        onChange={(longRunMaxM) => {
          onChange({ ...value, longRunMaxM });
        }}
      />
    </>
  );
}

interface ChoiceFieldProps {
  label: string;
  /** The text of the empty choice, null. */
  empty: string;
  choices: readonly { value: number; label: string }[];
  value: number | null;
  onChange: (value: number | null) => void;
}

/** A select of numbers, or none. A saved value that is not a choice shows as the nearest one. */
function ChoiceField({
  label,
  empty,
  choices,
  value,
  onChange,
}: ChoiceFieldProps): ReactElement {
  const id = useId();
  const index =
    value === null
      ? -1
      : choices.reduce(
          (best, choice, at) =>
            Math.abs(choice.value - value) <
            Math.abs((choices[best]?.value ?? Infinity) - value)
              ? at
              : best,
          0,
        );
  return (
    <div className="field">
      <label htmlFor={id}>{label}</label>
      <select
        id={id}
        className="input"
        value={String(index)}
        onChange={(event) => {
          onChange(choices[Number(event.target.value)]?.value ?? null);
        }}
      >
        <option value="-1">{empty}</option>
        {choices.map((choice, at) => (
          <option key={choice.label} value={String(at)}>
            {choice.label}
          </option>
        ))}
      </select>
    </div>
  );
}

interface MinutesFieldProps {
  label: string;
  choices: readonly number[];
  value: number;
  onChange: (minutes: number) => void;
}

function MinutesField({
  label,
  choices,
  value,
  onChange,
}: MinutesFieldProps): ReactElement {
  const id = useId();
  // A saved value that is not a choice stays a choice, so that it shows.
  const options = [...new Set([...choices, value])].sort((a, b) => a - b);
  return (
    <div className="field">
      <label htmlFor={id}>{label}</label>
      <select
        id={id}
        className="input"
        value={value}
        onChange={(event) => {
          onChange(Number(event.target.value));
        }}
      >
        {options.map((minutes) => (
          <option key={minutes} value={minutes}>
            {formatMinutes(minutes)}
          </option>
        ))}
      </select>
    </div>
  );
}
