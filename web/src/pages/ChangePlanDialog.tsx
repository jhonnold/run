import { useId, useState } from "react";
import type { ReactElement } from "react";

import type { BuildsClient, Plan, PlanBuild } from "../api";
import { PlanTypeField } from "../fields/PlanTypeField";
import { LongRunLimitFields } from "../fields/WeeklyTemplateFields";
import { useWeeklyTemplateDraft } from "../settings";
import { Icon } from "../shell/Icon";
import { useEscape } from "./DecisionDialogs";

interface ChangePlanDialogProps {
  builds: BuildsClient;
  /** The active event or maintenance plan. */
  plan: Plan;
  onClose: () => void;
  onStarted: (build: PlanBuild) => void;
}

const NOTHING = (): void => undefined;

/**
 * Change the shape of the active plan: the plan type of an event plan, and the runner's long run
 * limits, which apply to every plan. Saving replans the plan from today.
 */
export function ChangePlanDialog({
  builds,
  plan,
  onClose,
  onStarted,
}: ChangePlanDialogProps): ReactElement {
  const id = useId();
  const [template, setTemplate] = useWeeklyTemplateDraft();
  const [planType, setPlanType] = useState(plan.planType);
  const [error, setError] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);
  const event = plan.event;
  // While the save runs, the dialog stays open to show a failure.
  const close = saving ? NOTHING : onClose;

  useEscape(close);

  function save(): void {
    if (template.kind !== "ready") return;
    setSaving(true);
    setError(null);
    builds
      .changePlan({
        planType: event === null ? null : planType,
        longRunShareMax: template.value.longRunShareMax,
        longRunMaxM: template.value.longRunMaxM,
      })
      .then(onStarted, (failure: unknown) => {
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
            <p className="label">Plan</p>
            <h2 id={`${id}-title`} className="dialog__title">
              Change plan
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
        {event !== null && (
          <PlanTypeField
            builds={builds}
            distanceM={event.distanceM}
            runOn={event.runOn}
            value={planType}
            onChange={setPlanType}
            weeks={plan.weeks.length}
          />
        )}
        {template.kind === "loading" && <p className="muted">Loading…</p>}
        {template.kind === "error" && (
          <p role="alert" className="form-error">
            {template.message}
          </p>
        )}
        {template.kind === "ready" && (
          <LongRunLimitFields value={template.value} onChange={setTemplate} />
        )}
        <p className="dialog__note">
          Claude replans your plan from today, and the guardrails check it. The
          long run limits apply to every plan, as in Settings. Your plan stays
          active until you approve the new one.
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
            disabled={template.kind !== "ready" || saving}
            onClick={save}
          >
            Save and replan
          </button>
        </div>
      </div>
    </div>
  );
}
