import { useCallback } from "react";
import type { ReactElement } from "react";

import type { HomeGym, Units, WeeklyTemplate } from "../api";
import { WeekBars } from "../charts/WeekBars";
import {
  BaselineFields,
  baselineCorrections,
  baselineEntries,
} from "../fields/BaselineFields";
import type { BaselineEdits, BaselineField } from "../fields/BaselineFields";
import { ExerciseListFields } from "../fields/ExerciseListFields";
import { HomeGymFields } from "../fields/HomeGymFields";
import { UnitsFields } from "../fields/UnitsFields";
import { WeeklyTemplateFields } from "../fields/WeeklyTemplateFields";
import { useDraft, useSave, useSettings } from "../settings";
import type { Draft } from "../settings";
import { StepActions } from "./StepActions";
import type { StepMoves } from "./StepActions";

interface UnitsStepProps {
  units: Units;
  onChange: (units: Units) => void;
  moves: StepMoves;
}

/** Step 2. Continue saves the units. */
export function UnitsStep({
  units,
  onChange,
  moves,
}: UnitsStepProps): ReactElement {
  const { saveUnits } = useSettings();
  const { busy, error, save } = useSave();
  return (
    <>
      <UnitsFields value={units} onChange={onChange} />
      {error !== null && (
        <p role="alert" className="form-error">
          {error}
        </p>
      )}
      <StepActions
        moves={{
          back: moves.back,
          next: () => {
            save(() => saveUnits(units), moves.next);
          },
        }}
        canContinue
        busy={busy}
      />
    </>
  );
}

interface TemplateStepProps {
  state: Draft<WeeklyTemplate>;
  onChange: (template: WeeklyTemplate) => void;
  moves: StepMoves;
}

/** Step 3. Continue saves the weekly template, or shows why it cannot. */
export function TemplateStep({
  state,
  onChange,
  moves,
}: TemplateStepProps): ReactElement {
  const { client } = useSettings();
  const { busy, error, save } = useSave();
  const message = state.kind === "error" ? state.message : error;
  return (
    <>
      {state.kind === "loading" && <p className="muted">Loading…</p>}
      {state.kind === "ready" && (
        <WeeklyTemplateFields value={state.value} onChange={onChange} />
      )}
      {message !== null && (
        <p role="alert" className="form-error">
          {message}
        </p>
      )}
      <StepActions
        moves={{
          back: moves.back,
          next: () => {
            if (state.kind !== "ready") return;
            save(() => client.saveWeeklyTemplate(state.value), moves.next);
          },
        }}
        canContinue={state.kind === "ready"}
        busy={busy}
      />
    </>
  );
}

interface HomeGymStepProps {
  state: Draft<HomeGym>;
  onChange: (homeGym: HomeGym) => void;
  moves: StepMoves;
}

/** Step 4. Continue saves the gear of the home gym. */
export function HomeGymStep({
  state,
  onChange,
  moves,
}: HomeGymStepProps): ReactElement {
  const { client } = useSettings();
  const { busy, error, save } = useSave();
  const message = state.kind === "error" ? state.message : error;
  return (
    <>
      <p className="intro">
        Lifting sessions use only this gear by default. When you go to a
        commercial gym, pick the gym profile for that session.
      </p>
      {state.kind === "loading" && <p className="muted">Loading…</p>}
      {state.kind === "ready" && (
        <HomeGymFields value={state.value} onChange={onChange} />
      )}
      {message !== null && (
        <p role="alert" className="form-error">
          {message}
        </p>
      )}
      <StepActions
        moves={{
          back: moves.back,
          next: () => {
            if (state.kind !== "ready") return;
            save(() => client.saveHomeGym(state.value), moves.next);
          },
        }}
        canContinue={state.kind === "ready"}
        busy={busy}
      />
    </>
  );
}

interface ExercisesStepProps {
  /** The runner's ticks and unticks, by exercise key. They win over the saved list. */
  changes: ReadonlyMap<string, boolean>;
  onToggle: (key: string, approved: boolean) => void;
  moves: StepMoves;
}

/**
 * Step 5. The suggestions load each time the step opens, so that they follow the gear of
 * step 4. Continue saves the ticked exercises as the exercise list.
 */
export function ExercisesStep({
  changes,
  onToggle,
  moves,
}: ExercisesStepProps): ReactElement {
  const { client } = useSettings();
  const [state] = useDraft(useCallback(() => client.getExercises(), [client]));
  const { busy, error, save } = useSave();
  const message = state.kind === "error" ? state.message : error;
  const exercises =
    state.kind === "ready"
      ? state.value.map((exercise) => ({
          ...exercise,
          approved: changes.get(exercise.key) ?? exercise.approved,
        }))
      : [];
  return (
    <>
      <p className="intro">
        Suggested from your gear. Legs and core first, a little upper body.
        Untick anything you won&apos;t do.
      </p>
      {state.kind === "loading" && <p className="muted">Loading…</p>}
      {state.kind === "ready" && (
        <ExerciseListFields exercises={exercises} onToggle={onToggle} />
      )}
      {message !== null && (
        <p role="alert" className="form-error">
          {message}
        </p>
      )}
      <StepActions
        moves={{
          back: moves.back,
          next: () => {
            const approved = exercises
              .filter((exercise) => exercise.approved)
              .map((exercise) => exercise.key);
            save(() => client.saveApprovedExercises(approved), moves.next);
          },
        }}
        canContinue={state.kind === "ready"}
        busy={busy}
      />
    </>
  );
}

interface BaselineStepProps {
  edits: BaselineEdits;
  onEdit: (key: BaselineField, text: string) => void;
  moves: StepMoves;
}

/**
 * Step 6. The baseline loads each time the step opens. Continue saves each value that differs
 * from the proposal as a correction.
 */
export function BaselineStep({
  edits,
  onEdit,
  moves,
}: BaselineStepProps): ReactElement {
  const { client, units } = useSettings();
  const [state] = useDraft(useCallback(() => client.getBaseline(), [client]));
  const { busy, error, save } = useSave();
  const message = state.kind === "error" ? state.message : error;
  const entries =
    state.kind === "ready"
      ? baselineEntries(state.value, edits, units.distance)
      : [];
  const corrections = baselineCorrections(entries);
  return (
    <>
      {state.kind === "ready" && state.value.proposed === null ? (
        <p className="intro" role="status">
          Garmin has fewer than 4 weeks of your runs, so the app cannot propose
          a baseline. Enter your values by hand.
        </p>
      ) : (
        <p className="intro">
          Proposed from your last 12 weeks on Garmin. Correct anything that
          looks wrong; the plan starts from here.
        </p>
      )}
      {state.kind === "loading" && <p className="muted">Loading…</p>}
      {state.kind === "ready" && (
        <>
          <WeekBars weeks={state.value.weeks} />
          <BaselineFields
            entries={entries}
            unit={units.distance}
            onChange={onEdit}
          />
        </>
      )}
      {message !== null && (
        <p role="alert" className="form-error">
          {message}
        </p>
      )}
      <StepActions
        moves={{
          back: moves.back,
          next: () => {
            if (corrections === null) return;
            save(() => client.saveBaselineCorrections(corrections), moves.next);
          },
        }}
        canContinue={state.kind === "ready" && corrections !== null}
        busy={busy}
      />
    </>
  );
}
