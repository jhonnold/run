import { useState } from "react";
import type { ReactElement } from "react";

import type { Adjustment } from "../api";
import { formatDay } from "../format";
import { useWaiting } from "../waiting";
import { waitingTitle } from "./Adjustments";
import { WaitingChanges } from "./WaitingCard";

const DONE = {
  accepted: "Accepted: the session is easier.",
  dismissed: "Dismissed: the plan stays as it was.",
};

interface SuggestionCardProps {
  adjustment: Adjustment;
  busy: boolean;
  onAccept: () => void;
  onDismiss: () => void;
}

/** A suggestion from the health signals: the signals and values that caused it, the easier
 * session, when it expires, and Accept or Dismiss. Code made it, not Claude. */
export function SuggestionCard({
  adjustment,
  busy,
  onAccept,
  onDismiss,
}: SuggestionCardProps): ReactElement {
  const { expiresOn } = adjustment;
  return (
    <section className="card waiting-card" aria-label="Suggestion">
      <span className="label waiting-card__label">
        Suggestion · from your health signals
      </span>
      <h2 className="waiting-card__title">{waitingTitle(adjustment)}</h2>
      <p className="waiting-card__reason">{adjustment.reason}</p>
      <WaitingChanges adjustment={adjustment} />
      {expiresOn !== null && (
        <p className="muted">
          Decide before {formatDay(expiresOn).replace(",", "")}: on that day the
          suggestion expires and nothing changes.
        </p>
      )}
      <div className="waiting-card__actions">
        <button
          type="button"
          className="button button--primary"
          disabled={busy}
          onClick={onAccept}
        >
          Accept
        </button>
        <button
          type="button"
          className="button"
          disabled={busy}
          onClick={onDismiss}
        >
          Dismiss
        </button>
      </div>
    </section>
  );
}

/** Every waiting suggestion, oldest first. Accept is an approve and Dismiss a reject with no
 * note, so a dismissed suggestion never asks Claude for anything. */
export function SuggestionCards(): ReactElement | null {
  const { suggestions, approve, reject } = useWaiting();
  const [done, setDone] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  // A decided suggestion stays hidden while the list loads again, so it is not decided twice.
  const [decided, setDecided] = useState<ReadonlySet<number>>(new Set());
  const shown = suggestions.filter((a) => !decided.has(a.id));
  if (shown.length === 0 && done === null && error === null) return null;
  const decide = (
    id: number,
    action: () => Promise<unknown>,
    text: string,
  ): void => {
    setBusy(true);
    setDone(null);
    setError(null);
    action().then(
      () => {
        setDecided((ids) => new Set(ids).add(id));
        setDone(text);
        setBusy(false);
      },
      (failure: unknown) => {
        setError(failure instanceof Error ? failure.message : "Unknown error.");
        setBusy(false);
      },
    );
  };
  return (
    <>
      {/* There with the first card, so that the text of a decision is announced. */}
      <p
        role="status"
        className={done === null ? "visually-hidden" : "card waiting-asked"}
      >
        {done}
      </p>
      {error !== null && (
        <p role="alert" className="banner banner--warn">
          {error}
        </p>
      )}
      {shown.map((adjustment) => (
        <SuggestionCard
          key={adjustment.id}
          adjustment={adjustment}
          busy={busy}
          onAccept={() => {
            decide(adjustment.id, () => approve(adjustment.id), DONE.accepted);
          }}
          onDismiss={() => {
            decide(
              adjustment.id,
              () => reject(adjustment.id, null),
              DONE.dismissed,
            );
          }}
        />
      ))}
    </>
  );
}
