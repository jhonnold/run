import { useId } from "react";
import type { ReactElement } from "react";

import type { ExerciseChoice, HomeGym, RestTimers } from "../api";
import { MAX_REST_S } from "../api";
import { ExerciseListFields } from "../fields/ExerciseListFields";
import { HomeGymFields } from "../fields/HomeGymFields";
import { formatDuration } from "../format";
import type { Draft } from "../settings";

interface HomeGymSectionProps {
  state: Draft<HomeGym>;
  onChange: (homeGym: HomeGym) => void;
}

/** The gear of the home gym profile, the default equipment profile. */
export function HomeGymSection({
  state,
  onChange,
}: HomeGymSectionProps): ReactElement {
  return (
    <section className="card" aria-labelledby="home-gym">
      <div className="card__head">
        <h2 id="home-gym" className="label">
          Home gym · default equipment profile
        </h2>
        <span className="muted">
          The gym profile assumes a full commercial gym
        </span>
      </div>
      <DraftStatus state={state} />
      {state.kind === "ready" && (
        <HomeGymFields value={state.value} onChange={onChange} />
      )}
    </section>
  );
}

interface ExerciseListSectionProps {
  state: Draft<ExerciseChoice[]>;
  onChange: (exercises: ExerciseChoice[]) => void;
}

/** The suggested exercises, with the number approved and what each one needs. */
export function ExerciseListSection({
  state,
  onChange,
}: ExerciseListSectionProps): ReactElement {
  const approved =
    state.kind === "ready"
      ? state.value.filter((exercise) => exercise.approved).length
      : null;
  return (
    <section className="card" aria-labelledby="exercise-list">
      <div className="card__head">
        <div>
          <h2 id="exercise-list" className="label">
            Exercise list
            {approved !== null && ` · ${String(approved)} approved`}
          </h2>
          <p className="muted">
            Lifting sessions use only approved exercises. Legs and core come
            first.
          </p>
        </div>
        <button type="button" className="button" disabled>
          Suggest more
        </button>
      </div>
      <DraftStatus state={state} />
      {state.kind === "ready" && (
        <ExerciseListFields
          exercises={state.value}
          onToggle={(key, on) => {
            onChange(
              state.value.map((exercise) =>
                exercise.key === key ? { ...exercise, approved: on } : exercise,
              ),
            );
          }}
          showNeeds
        />
      )}
    </section>
  );
}

interface RestTimersSectionProps {
  state: Draft<RestTimers>;
  onChange: (timers: RestTimers) => void;
}

/** The rest timer choices, in seconds. */
const REST_CHOICES = [0, 30, 45, 60, 75, 90, 120, 150, 180, 240, MAX_REST_S];

/** The rest timer between sets of each exercise group, which Claude starts from. */
export function RestTimersSection({
  state,
  onChange,
}: RestTimersSectionProps): ReactElement {
  return (
    <section className="card" aria-labelledby="rest-timers">
      <h2 id="rest-timers" className="label">
        Rest timer between sets
      </h2>
      <p className="muted">
        Claude starts from these for each exercise, and the app sends each
        exercise's rest timer to Hevy. They apply to lifting sessions planned
        after you save.
      </p>
      <DraftStatus state={state} />
      {state.kind === "ready" && (
        <div className="rest-timers">
          <RestField
            label="Legs"
            value={state.value.legsS}
            onChange={(legsS) => {
              onChange({ ...state.value, legsS });
            }}
          />
          <RestField
            label="Core"
            value={state.value.coreS}
            onChange={(coreS) => {
              onChange({ ...state.value, coreS });
            }}
          />
          <RestField
            label="Upper"
            value={state.value.upperS}
            onChange={(upperS) => {
              onChange({ ...state.value, upperS });
            }}
          />
        </div>
      )}
    </section>
  );
}

/** "Off", or the rest timer as "1:30". */
export function restText(seconds: number): string {
  return seconds === 0 ? "Off" : formatDuration(seconds);
}

interface RestFieldProps {
  label: string;
  value: number;
  onChange: (seconds: number) => void;
}

function RestField({ label, value, onChange }: RestFieldProps): ReactElement {
  const id = useId();
  // A saved value that is not a choice stays a choice, so that it shows.
  const options = [...new Set([...REST_CHOICES, value])].sort((a, b) => a - b);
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
        {options.map((seconds) => (
          <option key={seconds} value={seconds}>
            {restText(seconds)}
          </option>
        ))}
      </select>
    </div>
  );
}

function DraftStatus<T>({ state }: { state: Draft<T> }): ReactElement | null {
  if (state.kind === "loading") return <p className="muted">Loading…</p>;
  if (state.kind === "error") {
    return (
      <p role="alert" className="form-error">
        {state.message}
      </p>
    );
  }
  return null;
}
