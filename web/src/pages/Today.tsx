import { useCallback, useEffect, useState } from "react";
import type { ReactElement } from "react";
import { Link, useNavigate } from "react-router";

import type {
  ActivitiesClient,
  BuildsClient,
  PaceZonesClient,
  Plan,
  Plans,
  PlansClient,
  PredictionsClient,
} from "../api";
import type { HealthSignalsClient } from "../healthSignalsApi";
import { useFitness } from "../fitness";
import { formatDay, formatFullDay } from "../format";
import { useSettings } from "../settings";
import { useSick } from "../sick";
import { useSync } from "../sync";
import { useWaiting } from "../waiting";
import { RANGE_WEEKS, isoDate, planWeek, weekStart } from "../weeks";
import { waitingTitle } from "./Adjustments";
import { useBuild, useReplanFrom } from "./BuildStatus";
import { EventDialog } from "./EventDialog";
import type { SessionKey } from "./DetailWindow";
import { EventResultCard, useEventResult } from "./EventResultCard";
import { HealthStrip } from "./HealthStrip";
import { LatestActivity, RecentActivities } from "./LatestActivity";
import { usePaceZones } from "./PaceZonesPanel";
import { PlanHeader } from "./PlanHeader";
import { blockEnd, blockWhere } from "./RecoveryCard";
import { NiggleCards, useNiggles } from "./NiggleCard";
import { SessionDialog } from "./SessionDialog";
import { SickCard } from "./SickCard";
import { PHASES, SkeletonChart } from "./Skeleton";
import { TodaySession } from "./TodaySession";
import { SuggestionCards } from "./SuggestionCard";
import { WaitingCards } from "./WaitingCard";
import { WeekStrip } from "./WeekStrip";
import type { ActivitiesState } from "./WeekStrip";

type PlansState =
  | { kind: "loading" }
  | { kind: "ready"; plans: Plans }
  | { kind: "error"; message: string };

interface TodayProps {
  plans: PlansClient;
  builds: BuildsClient;
  predictions: PredictionsClient;
  paceZones: PaceZonesClient;
  activities: ActivitiesClient;
  healthSignals: HealthSignalsClient;
}

/**
 * The line above the event: today, then the plan's kind, the phase and week of the plan, or
 * when it starts. A maintenance plan has no phase.
 */
function headerLabel(plan: Plan, now: Date): string {
  const today = isoDate(now);
  if (plan.kind === "recovery") {
    return `${formatFullDay(today)} · Recovery block · ${blockWhere(plan, now)}`;
  }
  const week = planWeek(plan, now);
  const maintenance = plan.kind === "maintenance";
  const phase = week === null || maintenance ? "" : ` · ${PHASES[week.phase]}`;
  const where =
    week !== null
      ? `${phase} · week ${String(week.number)} of ${String(plan.weeks.length)}`
      : today < plan.startsOn
        ? ` · starts ${formatDay(plan.startsOn)}`
        : "";
  return `${formatFullDay(today)} · ${maintenance ? "Maintenance plan" : "Event plan"}${where}`;
}

/** Today in the active plan. With no active plan, it leads to the plan that waits or to an event. */
export function Today({
  plans,
  builds,
  predictions,
  paceZones,
  activities,
  healthSignals,
}: TodayProps): ReactElement {
  const { now, state: sync } = useSync();
  const { units } = useSettings();
  const [zones] = usePaceZones(paceZones);
  const navigate = useNavigate();
  const [state, setState] = useState<PlansState>({ kind: "loading" });
  const [acts, setActs] = useState<ActivitiesState>({ kind: "loading" });
  const [adding, setAdding] = useState(false);
  // The session whose details are open.
  const [opened, setOpened] = useState<SessionKey | null>(null);
  const closeDialog = useCallback(() => {
    setAdding(false);
  }, []);
  // The plans load again when a build is ready: its plan waits for approval.
  const [loads, setLoads] = useState(0);
  const reload = useCallback(() => {
    setLoads((count) => count + 1);
  }, []);
  // A maintenance plan offers an event only while no build runs.
  const { build } = useBuild(builds, reload);
  const replanFrom = useReplanFrom(
    builds,
    state.kind === "ready" ? (state.plans.pending?.id ?? null) : null,
  );
  // A decision on a proposal may change the plan.
  const { revision, waiting } = useWaiting();
  const { sick, open } = useSick();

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
  }, [plans, loads, revision]);

  // The last 12 weeks, as the Activities page reads them, again after each sync.
  const since = isoDate(weekStart(now, RANGE_WEEKS - 1));
  const lastSyncedAt = sync.kind === "ready" ? sync.status.lastSyncedAt : null;
  useEffect(() => {
    let active = true;
    activities(since).then(
      (loaded) => {
        if (active) setActs({ kind: "ready", activities: loaded });
      },
      (error: unknown) => {
        if (active) {
          const message =
            error instanceof Error ? error.message : "Unknown error.";
          setActs({ kind: "error", message });
        }
      },
    );
    return () => {
      active = false;
    };
  }, [activities, since, lastSyncedAt]);

  const plan = state.kind === "ready" ? state.plans.active : null;
  const maintenance = plan?.kind === "maintenance";
  const canAdd =
    maintenance &&
    state.kind === "ready" &&
    state.plans.pending === null &&
    build?.state !== "running";
  const fitness = useFitness(plans, canAdd);
  // The goal event of the last recovery block, during the block and the maintenance plan after it.
  const recovery = plan?.kind === "recovery";
  const eventResult = useEventResult(plans, maintenance || recovery);
  // After the block, code builds the maintenance plan; a failed build waits for the next day.
  const ended =
    recovery &&
    state.kind === "ready" &&
    state.plans.pending === null &&
    isoDate(now) > blockEnd(plan);
  const failed = build?.state === "failed" && build.kind === "maintenance";
  // A session that a waiting proposal changes does not move by hand.
  const held = new Set(
    waiting
      .flatMap((a) =>
        a.changes.flatMap((c) => [c.before?.id ?? null, c.after?.id ?? null]),
      )
      .filter((id) => id !== null),
  );
  const ready = (next: Plans) => {
    setState({ kind: "ready", plans: next });
  };
  return (
    <div className="today">
      {plan === null ? (
        <h1 className="page-title">Today</h1>
      ) : (
        <PlanHeader
          plan={plan}
          predictions={predictions}
          label={headerLabel(plan, now)}
          onAddEvent={
            canAdd
              ? () => {
                  setAdding(true);
                }
              : undefined
          }
          fitness={fitness}
        />
      )}
      {state.kind === "loading" && <p className="muted">Loading…</p>}
      {/* The proposal that expires first, beside today's session on a desk. */}
      {plan !== null && <SuggestionCards />}
      {plan !== null && <WaitingCards titleOf={waitingTitle} max={1} />}
      {plan !== null && (
        <TodaySession
          plan={plan}
          zones={zones}
          unit={units.distance}
          weight={units.weight}
          onOpen={setOpened}
        />
      )}
      {plan !== null && opened !== null && (
        <SessionDialog
          plan={plan}
          at={opened}
          zones={zones.kind === "ready" ? zones.zones : null}
          client={plans}
          onChanged={ready}
          onMove={
            plan.kind === "recovery"
              ? undefined
              : (sessionId, fromOn, on, force) =>
                  plans.move(sessionId, fromOn, on, force).then(ready)
          }
          onMarkMobility={(sessionId, done) =>
            (done
              ? plans.markMobility(sessionId)
              : plans.unmarkMobility(sessionId)
            ).then(ready)
          }
          held={held}
          onClose={() => {
            setOpened(null);
          }}
        />
      )}
      {ended && (
        <section className="card" aria-label="Next plan">
          <span className="muted">
            {failed
              ? "The recovery block has ended, and your maintenance plan could not be built. Code tries again once a day."
              : "The recovery block has ended. Code builds your maintenance plan now."}
          </span>
          <Link to="/plan">
            {failed ? "Try again on the Plan page" : "Open the plan"}
          </Link>
        </section>
      )}
      <SickCard />
      <TodayNiggles />
      {plan !== null && (
        <WeekStrip
          plan={plan}
          activities={acts}
          zones={zones.kind === "ready" ? zones.zones : null}
          unit={units.distance}
          onOpen={setOpened}
        />
      )}
      {sick !== null && sick.open === null && (
        <button
          type="button"
          className="link-button today__sick"
          onClick={() => {
            open("sick");
          }}
        >
          Log sick
        </button>
      )}
      {plan !== null && (
        <EventResultCard state={eventResult} unit={units.distance} compact />
      )}
      {plan !== null && acts.kind === "ready" && (
        <>
          <LatestActivity activities={acts.activities} />
          <RecentActivities activities={acts.activities} />
        </>
      )}
      {plan !== null && !maintenance && !recovery && (
        <SkeletonChart
          plan={plan}
          unit={units.distance}
          current={planWeek(plan, now)?.number}
          proposed={waiting.flatMap((a) => a.weeks)}
        />
      )}
      {state.kind === "error" && <p role="alert">{state.message}</p>}
      {state.kind === "ready" &&
        (state.plans.pending !== null ? (
          <section className="card" aria-label="New plan">
            <span className="row__title">
              A new plan waits for your approval
            </span>
            {replanFrom !== null && (
              <span className="muted">{`From ${formatDay(replanFrom)}`}</span>
            )}
            <Link to="/plan">Review the plan</Link>
          </section>
        ) : (
          plan === null && (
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
          )
        ))}
      {adding && (
        <EventDialog
          builds={builds}
          predictions={predictions}
          fitness={
            maintenance && fitness.kind === "ready" ? fitness.fitness : null
          }
          onClose={closeDialog}
          onStarted={() => {
            // The Plan page follows the build.
            void navigate("/plan");
          }}
        />
      )}
      <HealthStrip client={healthSignals} />
    </div>
  );
}

/** The open niggles, with their actions. */
function TodayNiggles(): ReactElement | null {
  return <NiggleCards niggles={useNiggles()} />;
}
