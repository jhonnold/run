import { useCallback, useEffect, useState } from "react";
import type { ReactElement } from "react";
import { Link, useNavigate } from "react-router";

import type {
  BuildsClient,
  PaceZonesClient,
  Plan,
  Plans,
  PlansClient,
  PredictionsClient,
} from "../api";
import { formatDay, formatFullDay } from "../format";
import { useSettings } from "../settings";
import { useSync } from "../sync";
import { isoDate, planWeek } from "../weeks";
import { EventDialog } from "./EventDialog";
import { usePaceZones } from "./PaceZonesPanel";
import { PlanHeader } from "./PlanHeader";
import { PHASES } from "./Skeleton";
import { TodaySession } from "./TodaySession";

type PlansState =
  | { kind: "loading" }
  | { kind: "ready"; plans: Plans }
  | { kind: "error"; message: string };

interface TodayProps {
  plans: PlansClient;
  builds: BuildsClient;
  predictions: PredictionsClient;
  paceZones: PaceZonesClient;
}

/** The line above the event: today, then the phase and week of the plan, or when it starts. */
function headerLabel(plan: Plan, now: Date): string {
  const today = isoDate(now);
  const week = planWeek(plan, now);
  const where =
    week !== null
      ? ` · ${PHASES[week.phase]} · week ${String(week.number)} of ${String(plan.weeks.length)}`
      : today < plan.startsOn
        ? ` · starts ${formatDay(plan.startsOn)}`
        : "";
  return `${formatFullDay(today)} · Event plan${where}`;
}

/** Today in the active plan. With no active plan, it leads to the plan that waits or to an event. */
export function Today({
  plans,
  builds,
  predictions,
  paceZones,
}: TodayProps): ReactElement {
  const { now } = useSync();
  const { units } = useSettings();
  const [zones] = usePaceZones(paceZones);
  const navigate = useNavigate();
  const [state, setState] = useState<PlansState>({ kind: "loading" });
  const [adding, setAdding] = useState(false);
  const closeDialog = useCallback(() => {
    setAdding(false);
  }, []);

  useEffect(() => {
    let active = true;
    plans.get().then(
      (loaded) => {
        if (active) setState({ kind: "ready", plans: loaded });
      },
      (error: unknown) => {
        if (active) {
          const message =
            error instanceof Error ? error.message : "Unknown error.";
          setState({ kind: "error", message });
        }
      },
    );
    return () => {
      active = false;
    };
  }, [plans]);

  const plan = state.kind === "ready" ? state.plans.active : null;
  return (
    <div className="today">
      {plan === null ? (
        <h1 className="page-title">Today</h1>
      ) : (
        <PlanHeader
          plan={plan}
          predictions={predictions}
          label={headerLabel(plan, now)}
        />
      )}
      {state.kind === "loading" && <p className="muted">Loading…</p>}
      {plan !== null && (
        <TodaySession plan={plan} zones={zones} unit={units.distance} />
      )}
      {/* The adjustment that waits for approval (#26) and the sick state (#32) go here. */}
      {state.kind === "error" && <p role="alert">{state.message}</p>}
      {state.kind === "ready" &&
        plan === null &&
        (state.plans.pending !== null ? (
          <section className="card" aria-label="New plan">
            <span className="row__title">
              A new plan waits for your approval
            </span>
            <Link to="/plan">Review the plan</Link>
          </section>
        ) : (
          <section className="card" aria-label="No active plan">
            <span className="row__title">No active plan</span>
            <p className="muted">
              Add a goal event, and Claude drafts a plan for it.
            </p>
            <button
              type="button"
              className="button button--primary plan-add"
              onClick={() => {
                setAdding(true);
              }}
            >
              Add an event
            </button>
          </section>
        ))}
      {adding && (
        <EventDialog
          builds={builds}
          predictions={predictions}
          onClose={closeDialog}
          onStarted={() => {
            // The Plan page follows the build.
            void navigate("/plan");
          }}
        />
      )}
    </div>
  );
}
