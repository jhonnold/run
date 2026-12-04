import { useEffect, useState } from "react";
import type { ReactElement } from "react";
import { Link } from "react-router";

import type { Plan, PlanBuild, PlansClient } from "../api";
import { targetText } from "../fields/TargetField";
import { formatDay } from "../format";
import { useSettings } from "../settings";
import { useSync } from "../sync";
import { fromIsoDate, isoDate } from "../weeks";
import { blockEnd } from "./RecoveryCard";

interface NextPlanCardProps {
  /** The active recovery block. */
  plan: Plan;
  plans: PlansClient;
  /** The latest plan build that is not ready, if any. */
  build: PlanBuild | null;
  onAddEvent: () => void;
  /** Start the failed maintenance build again. */
  onTryAgain: () => Promise<void>;
}

/**
 * What follows the recovery block: the maintenance plan, which code starts on the day after the
 * block with the saved weekly volume target, else with current fitness. When that build failed,
 * the runner can start it again.
 */
export function NextPlanCard({
  plan,
  plans,
  build,
  onAddEvent,
  onTryAgain,
}: NextPlanCardProps): ReactElement {
  const unit = useSettings().units.distance;
  const { now } = useSync();
  const [targetM, setTargetM] = useState<number | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const end = blockEnd(plan);
  const ended = isoDate(now) > end;
  const failed = build?.state === "failed" && build.kind === "maintenance";
  const last = fromIsoDate(end);
  const next = isoDate(
    new Date(last.getFullYear(), last.getMonth(), last.getDate() + 1),
  );

  useEffect(() => {
    let live = true;
    void plans
      .target()
      .catch(() => null)
      .then(
        (saved) =>
          saved ??
          plans.fitness().then(
            (fitness) => fitness.weeklyDistanceM,
            () => null,
          ),
      )
      .then((meters) => {
        if (live) setTargetM(meters);
      });
    return () => {
      live = false;
    };
  }, [plans]);

  return (
    <section className="card" aria-label="What comes next">
      <span className="label">
        {ended ? "Next · now" : `Next · from ${formatDay(next)}`}
      </span>
      <span className="row__title">
        Maintenance plan · {targetM === null ? "—" : targetText(targetM, unit)}{" "}
        {unit}/week
      </span>
      <p className="muted">
        {!ended
          ? "Starts on its own when the recovery block ends. Add an event now to build an event plan instead."
          : failed
            ? "The recovery block has ended, and your maintenance plan could not be built. Code tries again once a day, or you can try again now."
            : "The recovery block has ended. Code builds your maintenance plan now."}
      </p>
      <div className="row__actions">
        {ended && failed && (
          <button
            type="button"
            className="button button--primary"
            disabled={busy}
            onClick={() => {
              setBusy(true);
              setError(null);
              onTryAgain().then(
                () => {
                  setBusy(false);
                },
                (failure: unknown) => {
                  setBusy(false);
                  setError(
                    failure instanceof Error
                      ? failure.message
                      : "Unknown error.",
                  );
                },
              );
            }}
          >
            Try again
          </button>
        )}
        <button type="button" className="button" onClick={onAddEvent}>
          Add next event
        </button>
        <Link to="/settings">Change target</Link>
      </div>
      {error !== null && (
        <p role="alert" className="form-error plan-error">
          {error}
        </p>
      )}
    </section>
  );
}
