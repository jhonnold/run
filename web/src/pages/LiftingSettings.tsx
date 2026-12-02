import type { ReactElement } from "react";

import type { ExerciseChoice, HomeGym } from "../api";
import { ExerciseListFields } from "../fields/ExerciseListFields";
import { HomeGymFields } from "../fields/HomeGymFields";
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
