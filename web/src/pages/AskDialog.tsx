import { useEffect, useId, useState } from "react";
import type { ReactElement } from "react";

import type { Adjustment, AdjustmentStatus } from "../api";
import { useSettings } from "../settings";
import { useWaiting } from "../waiting";
import {
  ApproveDialog,
  Frame,
  RejectDialog,
  useEscape,
} from "./DecisionDialogs";
import { WaitingChanges, changeLine, waitingCardId } from "./WaitingCard";

/** The longest request that the backend takes. */
export const REQUEST_MAX = 300;

/** How often the dialog reads a running request. */
export const ASK_POLL_MS = 2000;

const EXAMPLES = ["Swap Thursday and Friday", "Less load this week"];

const NOTHING = (): void => undefined;

function messageOf(failure: unknown): string {
  return failure instanceof Error ? failure.message : "Unknown error.";
}

/** The title and the first line of each end of a request. */
const ENDS: Partial<Record<AdjustmentStatus, [string, string]>> = {
  applied: ["Applied", "Applied. The plan has the change."],
  waiting: ["Proposal ready", "Major adjustment · waits for your approval"],
  skipped: ["No change", "No allowed change answers this."],
  failed: ["No proposal", "Claude made no proposal. Nothing changed."],
  cancelled: ["Cancelled", "Cancelled. Nothing changed."],
  approved: ["Approved", "Approved. The plan has the changes."],
  rejected: ["Rejected", "Rejected. The plan stays as it was."],
};

type Phase =
  | { kind: "compose" }
  | { kind: "drafting"; id: number; text: string }
  | { kind: "ended"; adjustment: Adjustment };

interface AskDialogProps {
  /** A request that runs already: the dialog opens on it. */
  running: Adjustment | null;
  /** Close the dialog. `drafting` says whether the request still runs. */
  onClose: (drafting: boolean) => void;
  /** The start of the request, for example the session that it is about. */
  initial?: string;
}

/** Ask for an adjustment in plain text, watch Claude draft it, and cancel it. Closing the
 * dialog while Claude drafts does not cancel the request. */
export function AskDialog({
  running,
  onClose,
  initial = "",
}: AskDialogProps): ReactElement {
  const id = useId();
  const { ask, get, cancel, refresh } = useWaiting();
  const [text, setText] = useState(initial);
  const [phase, setPhase] = useState<Phase>(
    running === null
      ? { kind: "compose" }
      : { kind: "drafting", id: running.id, text: running.note ?? "" },
  );
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);
  // Approve or reject a major result here, with #26's dialogs in place of this one.
  const [deciding, setDeciding] = useState<"approve" | "reject" | null>(null);
  // While a request or a cancel is sent, the dialog stays open to show a refusal.
  const close =
    saving || deciding !== null
      ? NOTHING
      : () => {
          onClose(phase.kind === "drafting");
        };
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

  if (phase.kind === "ended" && deciding !== null) {
    const { adjustment } = phase;
    const back = (): void => {
      setDeciding(null);
    };
    return deciding === "approve" ? (
      <ApproveDialog
        adjustment={adjustment}
        title="Your request"
        onClose={back}
        onApproved={() => {
          back();
          setPhase({
            kind: "ended",
            adjustment: { ...adjustment, status: "approved" },
          });
        }}
      >
        <WaitingChanges adjustment={adjustment} />
      </ApproveDialog>
    ) : (
      <RejectDialog
        adjustment={adjustment}
        onClose={back}
        onRejected={({ rejected, followUpId }) => {
          back();
          // A note asks Claude again: the dialog follows the new proposal.
          setPhase(
            followUpId === null
              ? { kind: "ended", adjustment: rejected }
              : {
                  kind: "drafting",
                  id: followUpId,
                  text: rejected.rejectNote ?? "",
                },
          );
        }}
      />
    );
  }

  if (phase.kind === "ended") {
    const { adjustment } = phase;
    const [title, line] = ENDS[adjustment.status] ?? [
      "Request ended",
      "See the adjustment log.",
    ];
    const again =
      adjustment.status === "skipped" || adjustment.status === "failed";
    return (
      <Frame label={label} title={title} close={close}>
        <div role="status" className="ask-drafting">
          <p className="ask-drafting__line">{line}</p>
          {adjustment.status !== "cancelled" && (
            <p className="muted">{adjustment.reason}</p>
          )}
        </div>
        <Changes adjustment={adjustment} />
        <div className="dialog__actions">
          {again && (
            <button
              type="button"
              className="button"
              onClick={() => {
                setText(adjustment.note ?? text);
                setPhase({ kind: "compose" });
              }}
            >
              Try again
            </button>
          )}
          {adjustment.status === "waiting" ? (
            <>
              {/* The card of the proposal, on this page, has the same decisions. */}
              <a
                className="button"
                href={`#${waitingCardId(adjustment.id)}`}
                onClick={() => {
                  onClose(false);
                }}
              >
                Go to the proposal
              </a>
              <button
                type="button"
                className="button button--danger"
                onClick={() => {
                  setDeciding("reject");
                }}
              >
                Reject
              </button>
              <button
                type="button"
                className="button button--primary"
                onClick={() => {
                  setDeciding("approve");
                }}
              >
                Approve and apply
              </button>
            </>
          ) : (
            <button type="button" className="button" onClick={close}>
              Done
            </button>
          )}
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

/** What a request changed: the changed sessions of an applied one, and the totals and the
 * sessions of a waiting one, as its card shows them. */
function Changes({
  adjustment,
}: {
  adjustment: Adjustment;
}): ReactElement | null {
  const unit = useSettings().units.distance;
  if (adjustment.status === "waiting") {
    return <WaitingChanges adjustment={adjustment} />;
  }
  if (adjustment.changes.length === 0) return null;
  return (
    <ul className="waiting-card__changes" aria-label="Changed sessions">
      {adjustment.changes.map((change, index) => (
        <li key={index}>{changeLine(change, unit)}</li>
      ))}
    </ul>
  );
}
