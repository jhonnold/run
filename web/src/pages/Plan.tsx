import { useCallback, useEffect, useState } from "react";
import type { ReactElement } from "react";

import type {
  ActivitiesClient,
  BuildsClient,
  PaceZonesClient,
  Plan as EventPlan,
  Plans,
  PlansClient,
  PredictionsClient,
} from "../api";
import { formatDate, formatDuration, formatPace } from "../format";
import { usePrediction } from "../prediction";
import { useSettings } from "../settings";
import { useSync } from "../sync";
import { fromIsoDate, weekStart } from "../weeks";
import { BuildStatus, useBuild } from "./BuildStatus";
import { DetailWindow } from "./DetailWindow";
import { EventDialog } from "./EventDialog";
import { GuardrailCard } from "./GuardrailCard";
import { LiftingCard } from "./LiftingCard";
import { PaceZonesPanel, usePaceZones } from "./PaceZonesPanel";
import { PlanBuildDialog } from "./PlanBuildDialog";
import { Skeleton } from "./Skeleton";

type PlansState =
  | { kind: "loading" }
  | { kind: "ready"; plans: Plans }
  | { kind: "error"; message: string };

function messageOf(error: unknown): string {
  return error instanceof Error ? error.message : "Unknown error.";
}

const DAY_MS = 86_400_000;

interface PlanProps {
  paceZones: PaceZonesClient;
  activities: ActivitiesClient;
  plans: PlansClient;
  builds: BuildsClient;
  predictions: PredictionsClient;
}

/** The event plan: the new plan that waits for approval, else the active plan. */
export function Plan({
  paceZones,
  activities,
  plans,
  builds,
  predictions,
}: PlanProps): ReactElement {
  const { units } = useSettings();
  const [state, setState] = useState<PlansState>({ kind: "loading" });
  const [zones, setZones] = usePaceZones(paceZones);
  const [adding, setAdding] = useState(false);
  const closeDialog = useCallback(() => {
    setAdding(false);
  }, []);
  const reload = useCallback(() => {
    plans.get().then(
      (loaded) => {
        setState({ kind: "ready", plans: loaded });
      },
      (error: unknown) => {
        setState({ kind: "error", message: messageOf(error) });
      },
    );
  }, [plans]);
  const { build, started } = useBuild(builds, reload);
  // The build dialog is open, and the failed build that the runner closed.
  const [open, setOpen] = useState(false);
  const [dismissed, setDismissed] = useState<number | null>(null);
  // The date of the lifting session on view; the first one until the runner picks another.
  const [liftOn, setLiftOn] = useState<string | null>(null);

  useEffect(reload, [reload]);

  const shown =
    state.kind === "ready" ? (state.plans.pending ?? state.plans.active) : null;
  const lift =
    shown?.lifts.find((item) => item.on === liftOn) ?? shown?.lifts[0];
  const pending = state.kind === "ready" ? state.plans.pending : null;
  // A failed build stays on view until it is closed, or a newer plan waits for approval.
  const visible =
    build !== null &&
    build.id !== dismissed &&
    !(
      build.state === "failed" &&
      pending !== null &&
      pending.createdAt > build.startedAt
    )
      ? build
      : null;

  return (
    <>
      {shown === null ? (
        <h1 className="page-title">Plan</h1>
      ) : (
        <PlanHeader plan={shown} predictions={predictions} />
      )}
      {state.kind === "loading" && <p className="muted">Loading…</p>}
      {state.kind === "error" && <p role="alert">{state.message}</p>}
      {state.kind === "ready" && state.plans.pending !== null && (
        <PendingBanner
          client={plans}
          planId={state.plans.pending.id}
          onDecided={(next) => {
            setState({ kind: "ready", plans: next });
          }}
        />
      )}
      {state.kind === "ready" && shown === null && (
        <p className="muted">
          No event plan yet. Plans for a goal event come from Claude, and the
          guardrails check each one.
        </p>
      )}
      {state.kind === "ready" &&
        shown === null &&
        build?.state !== "running" && (
          <button
            type="button"
            className="button button--primary plan-add"
            onClick={() => {
              setAdding(true);
            }}
          >
            Add an event
          </button>
        )}
      {visible !== null && !open && (
        <BuildStatus
          build={visible}
          onOpen={() => {
            setOpen(true);
          }}
        />
      )}
      {visible !== null && open && (
        <PlanBuildDialog
          build={visible}
          builds={builds}
          plans={plans}
          onStarted={started}
          onClose={() => {
            if (visible.state === "failed") setDismissed(visible.id);
            setOpen(false);
          }}
          onRejected={(next) => {
            setState({ kind: "ready", plans: next });
            setOpen(false);
          }}
        />
      )}
      {adding && (
        <EventDialog
          builds={builds}
          predictions={predictions}
          onClose={closeDialog}
          onStarted={(next) => {
            started(next);
            setAdding(false);
            setOpen(true);
          }}
        />
      )}
      {shown !== null && <Skeleton plan={shown} unit={units.distance} />}
      {shown !== null && (
        <DetailWindow
          plan={shown}
          zones={zones.kind === "ready" ? zones.zones : null}
          unit={units.distance}
          selected={lift}
          onSelect={(item) => {
            setLiftOn(item.on);
          }}
        />
      )}
      <div className="plan-side">
        <PaceZonesPanel
          client={paceZones}
          activities={activities}
          state={zones}
          onSaved={setZones}
        />
        <GuardrailCard client={plans} plan={shown} />
        {shown !== null && lift !== undefined && (
          <LiftingCard
            key={lift.id ?? lift.on}
            lift={lift}
            plan={shown}
            unit={units.weight}
            client={plans}
            onChanged={(next) => {
              setState({ kind: "ready", plans: next });
            }}
          />
        )}
      </div>
    </>
  );
}

interface PlanHeaderProps {
  plan: EventPlan;
  predictions: PredictionsClient;
}

function PlanHeader({ plan, predictions }: PlanHeaderProps): ReactElement {
  const { units } = useSettings();
  const { now } = useSync();
  const event = plan.event;
  const prediction = usePrediction(predictions, event?.distanceM ?? null);
  // A goal faster than the predicted range is kept, and the goal shows in the warning color.
  const tooFast =
    event !== null && prediction !== null && event.goalS < prediction.fastS;
  // Whole weeks from this week's Monday to the event week's Monday.
  const weeksToGo =
    event === null
      ? 0
      : Math.max(
          0,
          Math.round(
            (weekStart(fromIsoDate(event.runOn)).getTime() -
              weekStart(now).getTime()) /
              (7 * DAY_MS),
          ),
        );
  return (
    <>
      <div>
        <p className="label">
          {plan.state === "pending" ? "New event plan" : "Event plan"} ·{" "}
          {plan.weeks.length} weeks · starts {formatDate(plan.startsOn)}
        </p>
        <h1 className="page-title">{event?.name ?? "Plan"}</h1>
      </div>
      {event !== null && (
        <dl className={prediction === null ? "kpis" : "kpis kpis--4"}>
          <div className="kpi">
            <dt className="label">Goal</dt>
            <dd
              className={tooFast ? "kpi__value kpi__value--warn" : "kpi__value"}
            >
              {formatDuration(event.goalS)}{" "}
              <span className="kpi__unit">
                {formatPace(event.goalS, event.distanceM, units.distance)} /
                {units.distance}
              </span>
            </dd>
          </div>
          {prediction !== null && (
            <div className="kpi">
              <dt className="label">Predicted</dt>
              <dd className="kpi__value">
                {formatDuration(prediction.fastS)}–
                {formatDuration(prediction.slowS)}{" "}
                <span className="kpi__unit">
                  from your {prediction.result.name}
                </span>
              </dd>
            </div>
          )}
          <div className="kpi">
            <dt className="label">Event</dt>
            <dd className="kpi__value">{formatDate(event.runOn)}</dd>
          </div>
          <div className="kpi">
            <dt className="label">To go</dt>
            <dd className="kpi__value">
              {weeksToGo} <span className="kpi__unit">weeks</span>
            </dd>
          </div>
        </dl>
      )}
    </>
  );
}

interface PendingBannerProps {
  client: PlansClient;
  planId: number;
  onDecided: (plans: Plans) => void;
}

/** Approve or reject the new plan. A plan that breaks the guardrails now does not become active. */
function PendingBanner({
  client,
  planId,
  onDecided,
}: PendingBannerProps): ReactElement {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  function decide(decision: "approve" | "reject"): void {
    setBusy(true);
    setError(null);
    client[decision](planId).then(
      (next) => {
        setBusy(false);
        onDecided(next);
      },
      (failure: unknown) => {
        setBusy(false);
        setError(messageOf(failure));
      },
    );
  }

  return (
    <section className="row row--warn" aria-label="New plan">
      <div className="row__text">
        <span className="row__title">New plan waiting for your approval</span>
        <span className="muted">
          It passed the guardrails. Approve it to make it your active plan.
        </span>
      </div>
      <div className="row__actions">
        <button
          type="button"
          className="button"
          disabled={busy}
          onClick={() => {
            decide("reject");
          }}
        >
          Reject
        </button>
        <button
          type="button"
          className="button button--primary"
          disabled={busy}
          onClick={() => {
            decide("approve");
          }}
        >
          Approve
        </button>
      </div>
      {error !== null && (
        <p role="alert" className="form-error plan-error">
          {error}
        </p>
      )}
    </section>
  );
}
