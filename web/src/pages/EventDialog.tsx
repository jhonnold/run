import { useEffect, useId, useState } from "react";
import type { ReactElement } from "react";

import type {
  BuildsClient,
  CurrentFitness,
  PlanBuild,
  PredictionsClient,
} from "../api";
import {
  EMPTY_EVENT,
  EventFields,
  distanceOf,
  goalTooFast,
  toGoalEvent,
} from "../fields/EventFields";
import { targetText } from "../fields/TargetField";
import { usePrediction } from "../prediction";
import { useSettings } from "../settings";
import { Icon } from "../shell/Icon";

interface EventDialogProps {
  builds: BuildsClient;
  predictions: PredictionsClient;
  /** Current fitness, when the event plan replaces a maintenance plan. */
  fitness?: CurrentFitness | null;
  onClose: () => void;
  onStarted: (build: PlanBuild) => void;
}

const NOTHING = (): void => undefined;

/** Add a goal event and start a plan build for it. */
export function EventDialog({
  builds,
  predictions,
  fitness = null,
  onClose,
  onStarted,
}: EventDialogProps): ReactElement {
  const id = useId();
  const unit = useSettings().units.distance;
  const [draft, setDraft] = useState(EMPTY_EVENT);
  const [error, setError] = useState<string | null>(null);
  const [starting, setStarting] = useState(false);
  const event = toGoalEvent(draft);
  const prediction = usePrediction(predictions, distanceOf(draft));
  // While the start request runs, the dialog stays open to show a failure.
  const close = starting ? NOTHING : onClose;

  useEffect(() => {
    function closeOnEscape(key: KeyboardEvent): void {
      if (key.key === "Escape") close();
    }
    document.addEventListener("keydown", closeOnEscape);
    return () => {
      document.removeEventListener("keydown", closeOnEscape);
    };
  }, [close]);

  function start(): void {
    if (event === null) return;
    setStarting(true);
    setError(null);
    builds.start(event).then(onStarted, (failure: unknown) => {
      setStarting(false);
      setError(failure instanceof Error ? failure.message : "Unknown error.");
    });
  }

  return (
    <div className="dialog-backdrop">
      <div
        role="dialog"
        aria-modal="true"
        aria-labelledby={`${id}-title`}
        className="dialog"
      >
        <div className="dialog__head">
          <div>
            <p className="label">Event plan</p>
            <h2 id={`${id}-title`} className="dialog__title">
              Add an event
            </h2>
          </div>
          <button
            type="button"
            className="icon-button"
            aria-label="Close"
            onClick={close}
          >
            <Icon path="M6 6l12 12M18 6L6 18" size={20} />
          </button>
        </div>
        <EventFields
          value={draft}
          onChange={setDraft}
          prediction={prediction}
          onKeep={start}
          busy={starting}
        />
        <p className="dialog__note">
          {fitness === null
            ? "Claude drafts the plan from your baseline and pace zones, and the guardrails check it. The new plan waits for your approval."
            : `The event plan starts from your current fitness (${targetText(fitness.weeklyDistanceM, unit)} ${unit}/week, long run ${targetText(fitness.longestRunM, unit)} ${unit}). The maintenance plan stays active until you approve the new plan.`}
        </p>
        {error !== null && (
          <p role="alert" className="form-error plan-error">
            {error}
          </p>
        )}
        <div className="dialog__actions">
          <button type="button" className="button" onClick={close}>
            Cancel
          </button>
          <button
            type="button"
            className="button button--primary"
            disabled={
              event === null || starting || goalTooFast(event, prediction)
            }
            onClick={start}
          >
            Build my plan
          </button>
        </div>
      </div>
    </div>
  );
}
