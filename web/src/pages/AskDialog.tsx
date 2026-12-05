import { useEffect, useId, useState } from "react";
import type { ReactElement } from "react";

import type { Adjustment } from "../api";
import { useWaiting } from "../waiting";
import { Frame, useEscape } from "./DecisionDialogs";

/** The longest request that the backend takes. */
export const REQUEST_MAX = 300;

/** How often the dialog reads a running request. */
export const ASK_POLL_MS = 2000;

const EXAMPLES = ["Swap Thursday and Friday", "Less load this week"];

const NOTHING = (): void => undefined;

function messageOf(failure: unknown): string {
  return failure instanceof Error ? failure.message : "Unknown error.";
}

type Phase =
  | { kind: "compose" }
  | { kind: "drafting"; id: number; text: string }
  | { kind: "ended"; adjustment: Adjustment };

interface AskDialogProps {
  onClose: () => void;
}

/** Ask for an adjustment in plain text, watch Claude draft it, and cancel it. Closing the
 * dialog while Claude drafts does not cancel the request. */
export function AskDialog({ onClose }: AskDialogProps): ReactElement {
  const id = useId();
  const { ask, get, cancel, refresh } = useWaiting();
  const [text, setText] = useState("");
  const [phase, setPhase] = useState<Phase>({ kind: "compose" });
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);
  // While a request or a cancel is sent, the dialog stays open to show a refusal.
  const close = saving ? NOTHING : onClose;
  useEscape(close);

  // Read the running request every 2 s until it ends. A failed read reads again.
  const draftingId = phase.kind === "drafting" ? phase.id : null;
  useEffect(() => {
    if (draftingId === null) return;
    let active = true;
    const timer = setInterval(() => {
      get(draftingId).then(
        (adjustment) => {
          if (active && adjustment.status !== "running") {
            setPhase({ kind: "ended", adjustment });
            refresh();
          }
        },
        () => undefined,
      );
    }, ASK_POLL_MS);
    return () => {
      active = false;
      clearInterval(timer);
    };
  }, [draftingId, get, refresh]);

  function send(): void {
    const asked = text.trim();
    setSaving(true);
    setError(null);
    ask(asked).then(
      (newId) => {
        setSaving(false);
        setPhase({ kind: "drafting", id: newId, text: asked });
      },
      (failure: unknown) => {
        setSaving(false);
        setError(messageOf(failure));
      },
    );
  }

  function stop(requestId: number): void {
    setSaving(true);
    setError(null);
    // A request that has ended is refused: the next read shows its result.
    cancel(requestId).then(
      (adjustment) => {
        setSaving(false);
        setPhase({ kind: "ended", adjustment });
      },
      (failure: unknown) => {
        setSaving(false);
        setError(messageOf(failure));
      },
    );
  }

  const alert = error !== null && (
    <p role="alert" className="form-error">
      {error}
    </p>
  );
  const label = "Adjustment · your request";

  if (phase.kind === "drafting") {
    return (
      <Frame label={label} title="Working on it" close={close}>
        <div role="status" className="ask-drafting">
          <p className="ask-drafting__line">
            <span className="ask-spinner" aria-hidden="true" />
            Claude is drafting a proposal. This can take a few minutes.
          </p>
          <p className="muted">Read: “{phase.text}”</p>
          <p className="muted">Then the guardrails check it. Up to 3 tries.</p>
        </div>
        {alert}
        <div className="dialog__actions">
          <button
            type="button"
            className="button"
            disabled={saving}
            onClick={() => {
              stop(phase.id);
            }}
          >
            Cancel request
          </button>
        </div>
      </Frame>
    );
  }

  if (phase.kind === "ended") {
    return (
      <Frame label={label} title="Request ended" close={close}>
        <p role="status">{phase.adjustment.reason}</p>
        <p className="muted">See the adjustment log.</p>
        <div className="dialog__actions">
          <button type="button" className="button" onClick={close}>
            Done
          </button>
        </div>
      </Frame>
    );
  }

  return (
    <Frame label={label} title="Ask for an adjustment" close={close}>
      <div className="field">
        <label htmlFor={`${id}-text`}>What should change?</label>
        <textarea
          id={`${id}-text`}
          className="input decision-note"
          rows={4}
          maxLength={REQUEST_MAX}
          value={text}
          // The request is what the runner opened the dialog to write.
          autoFocus
          onChange={(event) => {
            setText(event.target.value);
          }}
        />
        <span className="hint">
          {text.length} of {REQUEST_MAX} characters
        </span>
      </div>
      <div className="ask-examples">
        <span className="hint">Try:</span>
        {EXAMPLES.map((example) => (
          <button
            key={example}
            type="button"
            className="filter"
            onClick={() => {
              setText(example);
            }}
          >
            {example}
          </button>
        ))}
      </div>
      <p className="muted">
        Claude proposes a change, and the guardrails check it, up to 3 tries. A
        move applies at once; a shorter or easier session waits for your
        approval.
      </p>
      {alert}
      <div className="dialog__actions">
        <button type="button" className="button" onClick={close}>
          Cancel
        </button>
        <button
          type="button"
          className="button button--primary"
          disabled={saving || text.trim() === ""}
          onClick={send}
        >
          Send
        </button>
      </div>
    </Frame>
  );
}
