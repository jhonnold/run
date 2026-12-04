import { useEffect, useId, useState } from "react";
import type { ReactElement } from "react";

import type { LiftingSession, Plans } from "../api";
import { formatShortDate } from "../format";
import { Icon } from "../shell/Icon";

const MAX_MINUTES = 300;

const NOTHING = (): void => undefined;

interface MarkLiftDialogProps {
  lift: LiftingSession;
  mark: (minutes: number) => Promise<Plans>;
  onClose: () => void;
  onSaved: (plans: Plans) => void;
}

/** Mark a lifting session completed by hand, with its duration in whole minutes. */
export function MarkLiftDialog({
  lift,
  mark,
  onClose,
  onSaved,
}: MarkLiftDialogProps): ReactElement {
  const id = useId();
  const [duration, setDuration] = useState(String(Math.round(lift.minutes)));
  const [error, setError] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);
  const minutes = Number(duration);
  const valid =
    Number.isInteger(minutes) && minutes >= 1 && minutes <= MAX_MINUTES;
  // While the mark is saved, the dialog stays open to show a failure.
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
    setSaving(true);
    setError(null);
    mark(minutes).then(onSaved, (failure: unknown) => {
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
            <p className="label">
              Lifting session · {formatShortDate(lift.on)}
            </p>
            <h2 id={`${id}-title`} className="dialog__title">
              Mark {lift.description || "lifting session"} completed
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
        <div className="field">
          <label htmlFor={`${id}-duration`}>Duration (min)</label>
          <input
            id={`${id}-duration`}
            className="input"
            type="number"
            min={1}
            max={MAX_MINUTES}
            value={duration}
            onChange={(event) => {
              setDuration(event.target.value);
            }}
          />
          {!valid && (
            <span className="hint">
              Enter a duration of 1 to {MAX_MINUTES} min.
            </span>
          )}
        </div>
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
            disabled={!valid || saving}
            onClick={save}
          >
            Mark completed
          </button>
        </div>
      </div>
    </div>
  );
}
