import type { ReactElement } from "react";

import type { HomeGym, Units, WeeklyTemplate } from "../api";
import { HomeGymFields } from "../fields/HomeGymFields";
import { UnitsFields } from "../fields/UnitsFields";
import { WeeklyTemplateFields } from "../fields/WeeklyTemplateFields";
import { useSave, useSettings } from "../settings";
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
