import { useEffect, useState } from "react";
import type { ReactElement } from "react";

import type { GoalEvent, PlansClient } from "../api";
import { TargetField, parseTarget, targetText } from "../fields/TargetField";
import { useSettings } from "../settings";

interface RemoveEventProps {
  event: GoalEvent;
  plans: PlansClient;
  /** The removal is starting. */
  busy: boolean;
  error: string | null;
  /** Keep the event: back to its fields, with nothing sent. */
  onKeep: () => void;
  /** Remove the event and build a maintenance plan with the weekly volume target in meters. */
  onRemove: (weeklyTargetM: number) => void;
}

/**
 * Ask before the event is removed, and for the weekly volume target of the maintenance plan that
 * replaces the event plan. The target starts as the saved one, else as current fitness.
 */
export function RemoveEvent({
  event,
  plans,
  busy,
  error,
  onKeep,
  onRemove,
}: RemoveEventProps): ReactElement {
  const unit = useSettings().units.distance;
  // What the runner typed; null shows the target that the field starts with, which is sent as
  // it is.
  const [draft, setDraft] = useState<string | null>(null);
  const [startM, setStartM] = useState<number | null>(null);
  const [fitnessM, setFitnessM] = useState<number | null>(null);
  // Neither a saved target nor current fitness came back, so the field starts empty.
  const [unread, setUnread] = useState(false);
  const text = draft ?? (startM === null ? "" : targetText(startM, unit));
  const parsed = parseTarget(text, unit);
  const targetM = draft === null && parsed !== null ? startM : parsed;

  useEffect(() => {
    let live = true;
    const fitness = plans.fitness().then(
      (read) => read.weeklyDistanceM,
      () => null,
    );
    void fitness.then((meters) => {
      if (live) setFitnessM(meters);
    });
    void plans
      .target()
      .catch(() => null)
      .then((saved) => saved ?? fitness)
      .then((meters) => {
        if (!live) return;
        setStartM(meters);
        setUnread(meters === null);
      });
    return () => {
      live = false;
    };
  }, [plans]);

  return (
    <>
      <p className="dialog__note">
        {`Remove ${event.name}? Claude builds a maintenance plan from your current fitness. It starts next Monday. Your event plan stays active until you approve the new plan.`}
      </p>
      {unread && (
        <p className="muted">
          Your saved target and current fitness could not be read. Enter a
          weekly volume target.
        </p>
      )}
      <TargetField
        text={text}
        onChange={setDraft}
        unit={unit}
        baselineM={fitnessM}
      />
      {error !== null && (
        <p role="alert" className="form-error plan-error">
          {error}
        </p>
      )}
      <div className="dialog__actions">
        <button
          type="button"
          className="button"
          disabled={busy}
          onClick={onKeep}
        >
          Keep
        </button>
        <button
          type="button"
          className="button button--primary"
          disabled={targetM === null || busy}
          onClick={() => {
            if (targetM !== null) onRemove(targetM);
          }}
        >
          Remove and rebuild
        </button>
      </div>
    </>
  );
}
