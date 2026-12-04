import { useEffect, useId, useState } from "react";
import type { ReactElement } from "react";
import { useNavigate } from "react-router";

import type {
  BuildsClient,
  DistanceUnit,
  Plan as EventPlan,
  PlanBuild,
  Plans,
  PlansClient,
} from "../api";
import { metersPer } from "../format";
import { useSettings } from "../settings";
import { Icon } from "../shell/Icon";
import { MAX_TRIES } from "./BuildStatus";

type Mark = "done" | "active" | "fail" | "wait";

interface Step {
  name: string;
  /** The lines under the name, for example each failure of a try. */
  lines: string[];
  mark: Mark;
}

const MARKS: Record<Mark, string> = {
  done: "Done",
  active: "In progress",
  fail: "Failed",
  wait: "Waiting",
};

function inUnit(meters: number, unit: DistanceUnit): string {
  return String(Math.round(meters / metersPer(unit)));
}

/** For example "16 weeks · 514 mi · peak 42 mi in week 12". A plan has 4 weeks or more. */
function summary(plan: EventPlan, unit: DistanceUnit): string {
  const total = plan.weeks.reduce((sum, week) => sum + week.volumeM, 0);
  const peak = plan.weeks.reduce((top, week) =>
    week.volumeM > top.volumeM ? week : top,
  );
  return `${String(plan.weeks.length)} weeks · ${inUnit(total, unit)} ${unit} · peak ${inUnit(peak.volumeM, unit)} ${unit} in week ${String(peak.number)}`;
}

function steps(build: PlanBuild, plan: string | null): Step[] {
  const tries = build.tries.map((failed): Step => ({
    name: `Try ${String(failed.number)} failed`,
    lines: failed.failures.map((failure) => failure.detail),
    mark: "fail",
  }));
  const done = [
    { name: "Read your baseline", lines: [], mark: "done" },
    { name: "Calculate pace zones", lines: [], mark: "done" },
    ...tries,
  ] satisfies Step[];
  const current = `Try ${String(Math.min(build.tries.length + 1, MAX_TRIES))} of ${String(MAX_TRIES)}`;
  if (build.state === "failed") {
    return build.error === null
      ? done
      : [
          ...done,
          { name: "The build stopped", lines: [build.error], mark: "fail" },
        ];
  }
  if (build.state === "running") {
    return [
      ...done,
      { name: "Claude drafts a proposal", lines: [current], mark: "active" },
      {
        name: "Guardrails check the proposal",
        lines: ["6 rules"],
        mark: "wait",
      },
      { name: "Your approval", lines: [], mark: "wait" },
    ];
  }
  return [
    ...done,
    { name: "Claude drafted a proposal", lines: [current], mark: "done" },
    { name: "Guardrails pass", lines: ["All 6 rules"], mark: "done" },
    {
      name: "Your approval",
      lines: plan === null ? [] : [plan],
      mark: "active",
    },
  ];
}

const TEXT = {
  running: {
    kicker: "Event plan",
    title: "Building your event plan",
    note: "This usually takes under a minute. Your current plan stays active until you approve the new one.",
  },
  failed: {
    kicker: "Build failed",
    title: `No valid plan after ${String(MAX_TRIES)} tries`,
    note: "Your current plan is kept. You can try again with the same event.",
  },
  ready: {
    kicker: "Build done",
    title: "New plan ready to review",
    note: "Review the skeleton and the 2-week detail window before you approve.",
  },
} as const;

/** The texts that differ for a maintenance build, which has no event and no skeleton. */
const MAINTENANCE_TEXT = {
  running: {
    ...TEXT.running,
    kicker: "Maintenance plan",
    title: "Building your maintenance plan",
  },
  failed: {
    ...TEXT.failed,
    note: "Your current plan is kept. You can try again with the same weekly volume target.",
  },
  ready: {
    ...TEXT.ready,
    note: "Review the 4 weeks of sessions before you approve.",
  },
} as const;

/**
 * Start a build of the same kind: the same event, or the same weekly volume target. Beside an
 * active event plan, a failed event build is a rebuild: with the active event and goal, for its
 * tune-up races, so it saves them again; else for a changed event or goal, so it changes it again.
 */
async function startAgain(
  builds: BuildsClient,
  plans: PlansClient,
  build: PlanBuild,
): Promise<PlanBuild> {
  if (build.event !== null) {
    const { active } = await plans.get();
    const { name, distanceM, runOn, goalS } = build.event;
    const event = { name, distanceM, runOn, goalS };
    if (active?.kind === "event" && active.event !== null) {
      const now = active.event;
      const same =
        now.name === name &&
        now.distanceM === distanceM &&
        now.runOn === runOn &&
        now.goalS === goalS;
      return same
        ? builds.saveTuneUps(build.event.tuneUps)
        : builds.changeEvent(event);
    }
    // A new goal event starts with no tune-up races.
    return builds.start(event);
  }
  if (build.weeklyTargetM !== null) {
    return builds.startMaintenance(build.weeklyTargetM);
  }
  throw new Error("This build has no event and no target.");
}

function StepMark({ mark }: { mark: Mark }): ReactElement {
  return (
    <span
      role="img"
      aria-label={MARKS[mark]}
      className={`build-step__mark build-step__mark--${mark}`}
    >
      {mark === "done" && <Icon path="M5 12l5 5 9-10" />}
      {mark === "fail" && <Icon path="M6 6l12 12M18 6L6 18" />}
    </span>
  );
}

interface PlanBuildDialogProps {
  build: PlanBuild;
  builds: BuildsClient;
  plans: PlansClient;
  /** Try again started a new build of the same event. */
  onStarted: (build: PlanBuild) => void;
  /** Run in background, or Close. */
  onClose: () => void;
  /** The runner rejected the new plan. */
  onRejected: (plans: Plans) => void;
}

/** The steps of a plan build, each failed try with its failures, and what the runner can do next. */
export function PlanBuildDialog({
  build,
  builds,
  plans,
  onStarted,
  onClose,
  onRejected,
}: PlanBuildDialogProps): ReactElement {
  const id = useId();
  const navigate = useNavigate();
  const { units } = useSettings();
  const [pending, setPending] = useState<EventPlan | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const text = (build.kind === "maintenance" ? MAINTENANCE_TEXT : TEXT)[
    build.state
  ];
  const planId = build.planId;

  useEffect(() => {
    if (build.state !== "ready") return;
    let active = true;
    plans.get().then(
      (loaded) => {
        if (active) setPending(loaded.pending);
      },
      () => undefined,
    );
    return () => {
      active = false;
    };
  }, [plans, build.state]);

  useEffect(() => {
    function closeOnEscape(key: KeyboardEvent): void {
      if (key.key === "Escape") onClose();
    }
    document.addEventListener("keydown", closeOnEscape);
    return () => {
      document.removeEventListener("keydown", closeOnEscape);
    };
  }, [onClose]);

  function act<T>(work: () => Promise<T>, done: (value: T) => void): void {
    setBusy(true);
    setError(null);
    work().then(
      (value) => {
        setBusy(false);
        done(value);
      },
      (failure: unknown) => {
        setBusy(false);
        setError(failure instanceof Error ? failure.message : "Unknown error.");
      },
    );
  }

  const plan = pending === null ? null : summary(pending, units.distance);
  return (
    <div className="dialog-backdrop">
      <div
        role="dialog"
        aria-modal="true"
        aria-labelledby={`${id}-title`}
        className="dialog"
      >
        <div>
          <p className="label">{text.kicker}</p>
          <h2 id={`${id}-title`} className="dialog__title">
            {build.error ?? text.title}
          </h2>
        </div>
        <ol className="build-steps" aria-label="Build steps" aria-live="polite">
          {steps(build, plan).map((step) => (
            <li
              key={step.name}
              className={`build-step build-step--${step.mark}`}
            >
              <StepMark mark={step.mark} />
              <span className="build-step__text">
                <span className="build-step__name">{step.name}</span>
                {step.lines.map((line, index) => (
                  <span key={index} className="muted plan-error">
                    {line}
                  </span>
                ))}
              </span>
            </li>
          ))}
        </ol>
        <p className="dialog__note">{text.note}</p>
        {error !== null && (
          <p role="alert" className="form-error plan-error">
            {error}
          </p>
        )}
        <div className="dialog__actions">
          {build.state === "running" && (
            <button type="button" className="button" onClick={onClose}>
              Run in background
            </button>
          )}
          {build.state === "failed" && (
            <>
              <button type="button" className="button" onClick={onClose}>
                Close
              </button>
              <button
                type="button"
                className="button button--primary"
                disabled={busy}
                onClick={() => {
                  act(() => startAgain(builds, plans, build), onStarted);
                }}
              >
                Try again
              </button>
            </>
          )}
          {build.state === "ready" && planId !== null && (
            <>
              <button
                type="button"
                className="button"
                disabled={busy}
                onClick={() => {
                  act(() => plans.reject(planId), onRejected);
                }}
              >
                Reject
              </button>
              <button
                type="button"
                className="button button--primary"
                onClick={() => {
                  onClose();
                  void navigate("/plan");
                }}
              >
                Review and approve
              </button>
            </>
          )}
        </div>
      </div>
    </div>
  );
}
