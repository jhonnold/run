import type { ReactElement } from "react";

import type { Units, WeeklyTemplate } from "../api";
import { UnitsFields } from "../fields/UnitsFields";
import { WeeklyTemplateFields } from "../fields/WeeklyTemplateFields";
import { useSave, useSettings } from "../settings";
import type { TemplateState } from "../settings";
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
  state: TemplateState;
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
        <WeeklyTemplateFields value={state.template} onChange={onChange} />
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
            save(() => client.saveWeeklyTemplate(state.template), moves.next);
          },
        }}
        canContinue={state.kind === "ready"}
        busy={busy}
      />
    </>
  );
}
