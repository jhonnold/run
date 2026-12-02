import type { ReactElement } from "react";

/** Move to the step before, or to the next step once this one is done. */
export interface StepMoves {
  back?: (() => void) | undefined;
  next: () => void;
}

interface StepActionsProps {
  moves: StepMoves;
  canContinue: boolean;
  busy?: boolean;
}

/** Back and Continue at the foot of a step. */
export function StepActions({
  moves,
  canContinue,
  busy = false,
}: StepActionsProps): ReactElement {
  return (
    <div className="setup__actions">
      <button
        type="button"
        className="button"
        disabled={moves.back === undefined || busy}
        onClick={moves.back}
      >
        Back
      </button>
      <button
        type="button"
        className="button button--primary"
        disabled={!canContinue || busy}
        onClick={moves.next}
      >
        {busy ? "Saving…" : "Continue"}
      </button>
    </div>
  );
}
