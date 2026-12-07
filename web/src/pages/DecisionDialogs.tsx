import { useEffect, useId, useLayoutEffect, useRef, useState } from "react";
import type { ReactElement, ReactNode } from "react";

import type { Adjustment, RejectOutcome } from "../api";
import { Icon } from "../shell/Icon";
import { useWaiting } from "../waiting";

/** The longest note that the backend takes. */
export const NOTE_MAX = 300;

const NOTHING = (): void => undefined;

function messageOf(failure: unknown): string {
  return failure instanceof Error ? failure.message : "Unknown error.";
}

/** The open dialogs that Escape closes, the latest last: Escape closes the top one alone. */
const OPEN: object[] = [];

/** Escape closes the dialog, unless `close` does nothing while it saves. One listener calls
 * the `close` of the latest render, so an Escape pressed just after a commit, before the
 * effects run, still reaches it. Over another dialog, Escape closes this one alone. */
export function useEscape(close: () => void): void {
  const latest = useRef(close);
  useLayoutEffect(() => {
    latest.current = close;
  });
  useEffect(() => {
    const token = {};
    OPEN.push(token);
    function closeOnEscape(key: KeyboardEvent): void {
      if (key.key === "Escape" && OPEN.at(-1) === token) latest.current();
    }
    document.addEventListener("keydown", closeOnEscape);
    return () => {
      OPEN.splice(OPEN.indexOf(token), 1);
      document.removeEventListener("keydown", closeOnEscape);
    };
  }, []);
}

interface FrameProps {
  title: string;
  close: () => void;
  children: ReactNode;
  /** The line above the title. */
  label?: string;
}

/** A dialog over the page, and a sheet from the bottom on a phone. */
export function Frame({
  title,
  close,
  children,
  label = "Major adjustment",
}: FrameProps): ReactElement {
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
            <p className="label">{label}</p>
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
        Adds no guardrail failure · goal chance {goal} · you can undo from the
        adjustment log. If the plan changed since, nothing changes.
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

interface RejectDialogProps {
  adjustment: Adjustment;
  onClose: () => void;
  onRejected: (outcome: RejectOutcome) => void;
}

/** Reject a waiting proposal, with a note that asks Claude for a new one. */
export function RejectDialog({
  adjustment,
  onClose,
  onRejected,
}: RejectDialogProps): ReactElement {
  const id = useId();
  const { reject } = useWaiting();
  const [note, setNote] = useState("");
  const [ask, setAsk] = useState(true);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const close = saving ? NOTHING : onClose;
  useEscape(close);
  const text = note.trim();

  function save(): void {
    setSaving(true);
    setError(null);
    reject(adjustment.id, ask && text !== "" ? text : null).then(
      onRejected,
      (failure: unknown) => {
        setSaving(false);
        setError(messageOf(failure));
      },
    );
  }

  return (
    <Frame title="Reject this change?" close={close}>
      <p className="muted">
        {adjustment.trigger === "disruption"
          ? "The rule changes in the range stay. Only Claude's changes to the weeks near it go."
          : "The plan stays as it was."}
      </p>
      <div className="field">
        <label htmlFor={`${id}-note`}>
          Why? (optional, sent with a new request)
        </label>
        <textarea
          id={`${id}-note`}
          className="input decision-note"
          rows={3}
          maxLength={NOTE_MAX}
          value={note}
          // The note is what the runner opened the dialog to write.
          autoFocus
          onChange={(event) => {
            setNote(event.target.value);
          }}
        />
        <span className="hint">
          {note.length} of {NOTE_MAX} characters
        </span>
      </div>
      <label className="decision-ask">
        <input
          type="checkbox"
          checked={ask}
          disabled={text === ""}
          onChange={(event) => {
            setAsk(event.target.checked);
          }}
        />
        Ask Claude for a new proposal with my note
      </label>
      {error !== null && (
        <p role="alert" className="form-error">
          {error}
        </p>
      )}
      <div className="dialog__actions">
        <button type="button" className="button" onClick={close}>
          Cancel
        </button>
        <button
          type="button"
          className="button button--danger"
          disabled={saving}
          onClick={save}
        >
          Reject
        </button>
      </div>
    </Frame>
  );
}

interface UndoDialogProps {
  adjustment: Adjustment;
  /** What fired, for example "Partial long run · Wed Dec 2". */
  title: string;
  /** The changes that the undo makes, as the card shows them. */
  children: ReactNode;
  onClose: () => void;
  onUndone: () => void;
}

/** Undo an applied or approved adjustment: the backend puts the sessions back, or nothing. */
export function UndoDialog({
  adjustment,
  title,
  children,
  onClose,
  onUndone,
}: UndoDialogProps): ReactElement {
  const { undo } = useWaiting();
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);
  // While the undo is saved, the dialog stays open to show a refusal.
  const close = saving ? NOTHING : onClose;
  useEscape(close);

  function save(): void {
    setSaving(true);
    setError(null);
    undo(adjustment.id).then(onUndone, (failure: unknown) => {
      setSaving(false);
      setError(messageOf(failure));
    });
  }

  return (
    <Frame
      title="Undo this adjustment?"
      close={close}
      label={`${adjustment.kind === "major" ? "Major" : "Minor"} adjustment`}
    >
      <p className="muted">Trigger: {title}.</p>
      {children}
      <p className="muted">
        The sessions go back as they were before. A session done since stays as
        it is. The guardrails check the result.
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
        <button
          type="button"
          className="button button--primary"
          disabled={saving}
          onClick={save}
        >
          Undo
        </button>
      </div>
    </Frame>
  );
}
