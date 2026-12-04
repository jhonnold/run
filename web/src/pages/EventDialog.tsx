import { useEffect, useId, useState } from "react";
import type { ReactElement } from "react";

import type { BuildsClient, PlanBuild } from "../api";
import { EMPTY_EVENT, EventFields, toGoalEvent } from "../fields/EventFields";
import { Icon } from "../shell/Icon";

interface EventDialogProps {
  builds: BuildsClient;
  onClose: () => void;
  onStarted: (build: PlanBuild) => void;
}

/** Add a goal event and start a plan build for it. */
export function EventDialog({
  builds,
  onClose,
  onStarted,
}: EventDialogProps): ReactElement {
  const id = useId();
  const [draft, setDraft] = useState(EMPTY_EVENT);
  const [error, setError] = useState<string | null>(null);
  const [starting, setStarting] = useState(false);
  const event = toGoalEvent(draft);

  useEffect(() => {
    function closeOnEscape(key: KeyboardEvent): void {
      if (key.key === "Escape") onClose();
    }
    document.addEventListener("keydown", closeOnEscape);
    return () => {
      document.removeEventListener("keydown", closeOnEscape);
    };
  }, [onClose]);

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
            onClick={onClose}
          >
            <Icon path="M6 6l12 12M18 6L6 18" size={20} />
          </button>
        </div>
        <EventFields value={draft} onChange={setDraft} />
        <p className="dialog__note">
          Claude drafts the plan from your baseline and pace zones, and the
          guardrails check it. The new plan waits for your approval.
        </p>
        {error !== null && (
          <p role="alert" className="form-error plan-error">
            {error}
          </p>
        )}
        <div className="dialog__actions">
          <button type="button" className="button" onClick={onClose}>
            Cancel
          </button>
          <button
            type="button"
            className="button button--primary"
            disabled={event === null || starting}
            onClick={start}
          >
            Build my plan
          </button>
        </div>
      </div>
    </div>
  );
}
