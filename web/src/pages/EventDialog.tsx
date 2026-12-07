import { useId, useState } from "react";
import type { ReactElement } from "react";

import type {
  BuildsClient,
  CurrentFitness,
  GoalEvent,
  PlanBuild,
  PlansClient,
  PredictionsClient,
} from "../api";
import {
  EMPTY_EVENT,
  EventFields,
  distanceOf,
  goalTooFast,
  toDraft,
  toGoalEvent,
} from "../fields/EventFields";
import { PlanTypeField } from "../fields/PlanTypeField";
import { targetText } from "../fields/TargetField";
import { usePrediction } from "../prediction";
import { useSettings } from "../settings";
import { Icon } from "../shell/Icon";
import { RemoveEvent } from "./RemoveEvent";
import { useEscape } from "./DecisionDialogs";

interface EventDialogProps {
  builds: BuildsClient;
  predictions: PredictionsClient;
  /** Current fitness, when the event plan replaces a maintenance plan. */
  fitness?: CurrentFitness | null;
  /** The name of the active plan that the event plan replaces. */
  active?: string | undefined;
  /** The event of the active event plan, to change it and rebuild the plan. */
  editing?: GoalEvent | undefined;
  /** With an event to change, the plans offer the removal of the event. */
  plans?: PlansClient | undefined;
  onClose: () => void;
  onStarted: (build: PlanBuild) => void;
}

const NOTHING = (): void => undefined;

/** Whether two drafts hold the same goal event, as the server compares them. */
function sameEvent(a: GoalEvent | null, b: GoalEvent | null): boolean {
  return JSON.stringify(a) === JSON.stringify(b);
}

/** Add a goal event and start a plan build for it, or change the event and rebuild its plan. */
export function EventDialog({
  builds,
  predictions,
  fitness = null,
  active = "maintenance plan",
  editing,
  plans,
  onClose,
  onStarted,
}: EventDialogProps): ReactElement {
  const id = useId();
  const unit = useSettings().units.distance;
  const [draft, setDraft] = useState(() =>
    editing === undefined ? EMPTY_EVENT : toDraft(editing),
  );
  const [error, setError] = useState<string | null>(null);
  const [starting, setStarting] = useState(false);
  const [planType, setPlanType] = useState<string | null>(null);
  // The runner asked to remove the event: the dialog asks first.
  const [removing, setRemoving] = useState(false);
  const event = toGoalEvent(draft);
  const prediction = usePrediction(predictions, distanceOf(draft));
  // An edit that changes nothing is not sent: the server refuses it.
  const unchanged =
    editing !== undefined && sameEvent(event, toGoalEvent(toDraft(editing)));
  // While the start request runs, the dialog stays open to show a failure.
  const close = starting ? NOTHING : onClose;

  useEscape(close);

  function run(request: Promise<PlanBuild>): void {
    setStarting(true);
    setError(null);
    request.then(onStarted, (failure: unknown) => {
      setStarting(false);
      setError(failure instanceof Error ? failure.message : "Unknown error.");
    });
  }

  function start(): void {
    if (event === null) return;
    run(
      editing === undefined
        ? builds.start(event, planType)
        : builds.changeEvent(event),
    );
  }

  function ask(asking: boolean): void {
    setRemoving(asking);
    setError(null);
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
              {editing === undefined ? "Add an event" : "Edit event and goal"}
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
        {removing && editing !== undefined && plans !== undefined ? (
          <RemoveEvent
            event={editing}
            plans={plans}
            busy={starting}
            error={error}
            onKeep={() => {
              ask(false);
            }}
            onRemove={(weeklyTargetM) => {
              run(builds.removeEvent(weeklyTargetM));
            }}
          />
        ) : (
          <>
            <EventFields
              value={draft}
              onChange={setDraft}
              prediction={prediction}
              onKeep={start}
              busy={starting || unchanged}
            />
            {editing === undefined && (
              <PlanTypeField
                builds={builds}
                distanceM={distanceOf(draft)}
                runOn={draft.runOn}
                value={planType}
                onChange={setPlanType}
              />
            )}
            <p className="dialog__note">
              {editing !== undefined
                ? "Saving rebuilds the plan. Claude proposes a new skeleton and detail window, the guardrails check it, and you approve it. Your current plan stays active until then."
                : fitness === null
                  ? "Claude drafts the plan from your baseline and pace zones, and the guardrails check it. The new plan waits for your approval."
                  : `The event plan starts from your current fitness (${targetText(fitness.weeklyDistanceM, unit)} ${unit}/week, long run ${targetText(fitness.longestRunM, unit)} ${unit}). The ${active} stays active until you approve the new plan.`}
            </p>
            {error !== null && (
              <p role="alert" className="form-error plan-error">
                {error}
              </p>
            )}
            <div className="dialog__actions">
              {editing !== undefined && plans !== undefined && (
                <button
                  type="button"
                  className="button link-dialog__remove"
                  disabled={starting}
                  onClick={() => {
                    ask(true);
                  }}
                >
                  Remove event
                </button>
              )}
              <button type="button" className="button" onClick={close}>
                Cancel
              </button>
              <button
                type="button"
                className="button button--primary"
                disabled={
                  event === null ||
                  starting ||
                  unchanged ||
                  goalTooFast(event, prediction)
                }
                onClick={start}
              >
                {editing === undefined ? "Build my plan" : "Save and rebuild"}
              </button>
            </div>
          </>
        )}
      </div>
    </div>
  );
}
