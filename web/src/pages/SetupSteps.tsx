import type { ReactElement } from "react";

import type { Units } from "../api";
import { UnitsFields } from "../fields/UnitsFields";
import { useSave, useSettings } from "../settings";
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
