import type { ReactElement } from "react";

import type { Prediction } from "../api";
import { formatDuration, metersPer } from "../format";
import { useSettings } from "../settings";

interface GoalWarningProps {
  prediction: Prediction;
  goalS: number;
  /** Set the goal to the round goal time in the predicted range. */
  onUse: () => void;
  /** Keep the goal and start the plan build. */
  onKeep: () => void;
  busy: boolean;
}

/** The warning for a goal faster than the predicted range, with its two choices. */
export function GoalWarning({
  prediction,
  goalS,
  onUse,
  onKeep,
  busy,
}: GoalWarningProps): ReactElement {
  const { units } = useSettings();
  const { result, fastS, slowS } = prediction;
  const range = `${formatDuration(fastS)}–${formatDuration(slowS)}`;
  const goal = formatDuration(goalS);
  const longest = (prediction.longestRunM / metersPer(units.distance)).toFixed(
    1,
  );
  // The bar runs from a little before the goal to a little after the slow end of the range.
  const pad = (slowS - goalS) / 8;
  const at = (seconds: number): string =>
    `${String(((seconds - goalS + pad) / (slowS - goalS + 2 * pad)) * 100)}%`;

  return (
    <div role="alert" className="goal-warning">
      <p className="goal-warning__title">This goal looks unrealistic</p>
      <p className="goal-warning__text">
        From your {result.name} ({formatDuration(result.durationS)}) and a
        longest run of {longest} {units.distance}, the predicted range is{" "}
        <b>{range}</b>. A {goal} is {formatDuration(fastS - goalS)} faster than
        that.
      </p>
      <div
        role="img"
        aria-label={`Predicted range ${range} against goal ${goal}`}
        className="goal-warning__bar"
      >
        <span
          className="goal-warning__band"
          style={{
            left: at(fastS),
            right: `calc(100% - ${at(slowS)})`,
          }}
        />
        <span className="goal-warning__goal" style={{ left: at(goalS) }} />
      </div>
      <div className="row__actions">
        <button type="button" className="button" onClick={onUse}>
          Use {formatDuration(prediction.goalS)}
        </button>
        <button
          type="button"
          className="button"
          disabled={busy}
          onClick={onKeep}
        >
          Keep {goal} and continue
        </button>
      </div>
    </div>
  );
}
