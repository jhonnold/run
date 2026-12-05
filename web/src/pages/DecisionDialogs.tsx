import { useEffect, useId, useState } from "react";
import type { ReactElement, ReactNode } from "react";

import type { Adjustment } from "../api";
import { Icon } from "../shell/Icon";
import { useWaiting } from "../waiting";

const NOTHING = (): void => undefined;

function messageOf(failure: unknown): string {
  return failure instanceof Error ? failure.message : "Unknown error.";
}

/** Escape closes the dialog, unless `close` does nothing while it saves. */
function useEscape(close: () => void): void {
  useEffect(() => {
    function closeOnEscape(key: KeyboardEvent): void {
      if (key.key === "Escape") close();
    }
    document.addEventListener("keydown", closeOnEscape);
    return () => {
      document.removeEventListener("keydown", closeOnEscape);
    };
  }, [close]);
}

interface FrameProps {
  title: string;
  close: () => void;
  children: ReactNode;
}

/** A dialog over the page, and a sheet from the bottom on a phone. */
function Frame({ title, close, children }: FrameProps): ReactElement {
  const id = useId();
  return (
    <div className="dialog-backdrop">
      <div
        role="dialog"
        aria-modal="true"
        aria-labelledby={`${id}-title`}
        className="dialog dialog--sheet"
      >
        <div className="dialog__head">
          <div>
            <p className="label">Major adjustment</p>
            <h2 id={`${id}-title`} className="dialog__title">
              {title}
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
        {children}
      </div>
    </div>
  );
}

interface ApproveDialogProps {
  adjustment: Adjustment;
  /** What fired, for example "Partial long run · Wed Dec 2". */
  title: string;
  /** The totals and the changed sessions, as the card shows them. */
  children: ReactNode;
  onClose: () => void;
  onApproved: () => void;
}

/** Approve a waiting proposal: the backend applies exactly the changes shown, or nothing. */
export function ApproveDialog({
  adjustment,
  title,
  children,
  onClose,
  onApproved,
}: ApproveDialogProps): ReactElement {
  const { approve, waiting } = useWaiting();
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);
  // The proposals load again after each decision: one that still waits may be tried again.
  const ended = !waiting.some((w) => w.id === adjustment.id);
  // While the approval is saved, the dialog stays open to show a refusal.
  const close = saving ? NOTHING : onClose;
  useEscape(close);

  function save(): void {
    setSaving(true);
    setError(null);
    approve(adjustment.id).then(onApproved, (failure: unknown) => {
      setSaving(false);
      setError(messageOf(failure));
    });
  }

  const goal = adjustment.rules.includes("goal") ? "may change" : "unchanged";
  return (
    <Frame title="Approve and apply this change?" close={close}>
      <p className="muted">Trigger: {title}. Proposed by Claude.</p>
      {children}
      <p className="muted">
        Adds no guardrail failure · goal chance {goal}. If the plan changed
        since, nothing changes.
      </p>
      {error !== null && (
        <p role="alert" className="form-error">
          {error}
        </p>
      )}
      <div className="dialog__actions">
        <button type="button" className="button" onClick={close}>
          Cancel
        </button>
        {/* A final refusal ends the proposal; after an outage it still waits. */}
        <button
          type="button"
          className="button button--primary"
          disabled={saving || (error !== null && ended)}
          onClick={save}
        >
          Approve and apply
        </button>
      </div>
    </Frame>
  );
}
