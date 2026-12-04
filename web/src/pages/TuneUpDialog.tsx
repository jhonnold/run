import { useEffect, useId, useState } from "react";
import type { ReactElement } from "react";

import type { BuildsClient, PlanBuild, TuneUpRace } from "../api";
import { EMPTY_EVENT, EventFields, toTuneUpRace } from "../fields/EventFields";
import { Icon } from "../shell/Icon";

interface TuneUpDialogProps {
  builds: BuildsClient;
  /** The tune-up races of the active event plan, as the plan holds them. */
  races: TuneUpRace[];
  onClose: () => void;
  onStarted: (build: PlanBuild) => void;
}

const NOTHING = (): void => undefined;

/** Add a tune-up race to the active event plan and start the rebuild of the plan. */
export function TuneUpDialog({
  builds,
  races,
  onClose,
  onStarted,
}: TuneUpDialogProps): ReactElement {
  const id = useId();
  const [draft, setDraft] = useState(EMPTY_EVENT);
  const [error, setError] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);
  const race = toTuneUpRace(draft);
  // While the save runs, the dialog stays open to show a failure.
  const close = saving ? NOTHING : onClose;

  useEffect(() => {
    function closeOnEscape(key: KeyboardEvent): void {
      if (key.key === "Escape") close();
    }
    document.addEventListener("keydown", closeOnEscape);
    return () => {
      document.removeEventListener("keydown", closeOnEscape);
    };
  }, [close]);

  function save(): void {
    if (race === null) return;
    setSaving(true);
    setError(null);
    builds.saveTuneUps([...races, race]).then(onStarted, (failure: unknown) => {
      setSaving(false);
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
            <p className="label">Tune-up race</p>
            <h2 id={`${id}-title`} className="dialog__title">
              Add a tune-up race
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
          prediction={null}
          onKeep={save}
          busy={saving}
          withGoal={false}
        />
        <p className="dialog__note">
          The plan holds the tune-up race as a fixed session, and Claude fits
          the sessions near it. Your event plan stays active until you approve
          the new plan.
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
            disabled={race === null || saving}
            onClick={save}
          >
            Save and rebuild
          </button>
        </div>
      </div>
    </div>
  );
}
