import { useCallback, useEffect, useState } from "react";
import type { ReactElement } from "react";

import type {
  ActivitiesClient,
  BuildsClient,
  EventResult,
  PaceZonesClient,
  Plan as PlanModel,
  Plans,
  PlansClient,
  PredictionsClient,
} from "../api";
import { useFitness } from "../fitness";
import {
  formatDate,
  formatDay,
  formatFullDay,
  formatMonthDay,
} from "../format";
import { useHevy } from "../hevy";
import { useSettings } from "../settings";
import { useSick } from "../sick";
import { useSync } from "../sync";
import { useWaiting } from "../waiting";
import { fromIsoDate, isoDate, planWeek } from "../weeks";
import { AskDialog } from "./AskDialog";
import { BuildStatus, useBuild, useReplanFrom } from "./BuildStatus";
import { DetailWindow } from "./DetailWindow";
import type { SessionKey } from "./DetailWindow";
import { EventDialog } from "./EventDialog";
import { EventResultCard, useEventResult } from "./EventResultCard";
import { GuardrailCard } from "./GuardrailCard";
import { LogResultDialog } from "./LogResultDialog";
import { NextUpCard } from "./NextUpCard";
import { NextPlanCard } from "./NextPlanCard";
import { PaceZonesPanel, usePaceZones } from "./PaceZonesPanel";
import { ChangePlanDialog } from "./ChangePlanDialog";
import { PlanBuildDialog } from "./PlanBuildDialog";
import { PlanHeader } from "./PlanHeader";
import { RecoveryCard } from "./RecoveryCard";
import { SessionDialog } from "./SessionDialog";
import { SickCard } from "./SickCard";
import { Skeleton } from "./Skeleton";
import { TuneUpCard } from "./TuneUpCard";
import { TuneUpDialog } from "./TuneUpDialog";

type PlansState =
  | { kind: "loading" }
  | { kind: "ready"; plans: Plans }
  | { kind: "error"; message: string };

function messageOf(error: unknown): string {
  return error instanceof Error ? error.message : "Unknown error.";
}

interface PlanProps {
  paceZones: PaceZonesClient;
  activities: ActivitiesClient;
  plans: PlansClient;
  builds: BuildsClient;
  predictions: PredictionsClient;
}

/**
 * The line above the plan's name: its kind, and whether it waits for approval. A recovery block
 * names its goal event once the event result is read.
 */
function planLabel(
  plan: PlanModel,
  result: EventResult | null,
  now: Date,
): string {
  if (plan.kind === "recovery") {
    return result === null
      ? "Recovery block"
      : `${formatFullDay(isoDate(now))} · after the ${result.event.name}`;
  }
  const pending = plan.state === "pending";
  if (plan.kind === "maintenance") {
    return pending
      ? "New maintenance plan · no event"
      : "No event · rolls forward one week at a time";
  }
  return `${pending ? "New event plan" : "Event plan"} · ${String(plan.weeks.length)} weeks · starts ${formatDate(plan.startsOn)}`;
}

/**
 * "Sunday's weekly review adds the week of Dec 28 and drops the week of Nov 30.", from week 2 of
 * an active maintenance plan on, else null.
 */
function rollNote(plan: PlanModel, now: Date): string | null {
  const week = planWeek(plan, now);
  const last = plan.weeks.at(-1);
  if (plan.kind !== "maintenance" || plan.state !== "active") return null;
  if (week === null || week.number < 2 || last === undefined) return null;
  const monday = fromIsoDate(last.startsOn);
  monday.setDate(monday.getDate() + 7);
  return `Sunday's weekly review adds the week of ${formatMonthDay(isoDate(monday))} and drops the week of ${formatMonthDay(plan.startsOn)}.`;
}

/**
 * The plan: the new plan that waits for approval, else the active plan. While a new plan waits
 * beside the active plan, the runner can switch between the two.
 */
export function Plan({
  paceZones,
  activities,
  plans,
  builds,
  predictions,
}: PlanProps): ReactElement {
  const { units } = useSettings();
  const { now } = useSync();
  const { refresh } = useHevy();
  const [state, setState] = useState<PlansState>({ kind: "loading" });
  const [zones, setZones] = usePaceZones(paceZones);
  const [adding, setAdding] = useState(false);
  const closeDialog = useCallback(() => {
    setAdding(false);
  }, []);
  const [addingTuneUp, setAddingTuneUp] = useState(false);
  const closeTuneUp = useCallback(() => {
    setAddingTuneUp(false);
  }, []);
  const [editing, setEditing] = useState(false);
  const [changing, setChanging] = useState(false);
  const closeChange = useCallback(() => {
    setChanging(false);
  }, []);
  const replanFrom = useReplanFrom(
    builds,
    state.kind === "ready" ? (state.plans.pending?.id ?? null) : null,
  );
  const closeEdit = useCallback(() => {
    setEditing(false);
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
  // The dialog of a new result, or of a request for an adjustment, is open.
  const [logging, setLogging] = useState(false);
  const [asking, setAsking] = useState(false);
  // The session whose details are open.
  const [opened, setOpened] = useState<SessionKey | null>(null);
  // The active plan is on view in place of the new plan that waits.
  const [showActive, setShowActive] = useState(false);

  // A sick entry logged or ended changes the plan's sessions.
  const { version: sickVersion, sick } = useSick();
  useEffect(reload, [reload, sickVersion]);

  const active = state.kind === "ready" ? state.plans.active : null;
  const shown =
    state.kind === "ready"
      ? ((showActive ? active : state.plans.pending) ?? active)
      : null;
  const pending = state.kind === "ready" ? state.plans.pending : null;
  const running = build?.state === "running";
  const maintenance = shown?.kind === "maintenance";
  const recovery = shown?.kind === "recovery";
  const eventResult = useEventResult(plans, active?.kind === "recovery");
  const shownEvent = shown?.event ?? null;
  // The waiting proposals change the active plan: the skeleton shows them over it.
  const { waiting } = useWaiting();
  const proposed = waiting.flatMap((a) => a.weeks);
  // A session that a waiting proposal changes does not move by hand.
  const held = new Set(
    waiting
      .flatMap((a) =>
        a.changes.flatMap((c) => [c.before?.id ?? null, c.after?.id ?? null]),
      )
      .filter((id) => id !== null),
  );
  const canAdd = (maintenance || recovery) && pending === null && !running;
  const note = shown === null ? null : rollNote(shown, now);
  const fitness = useFitness(plans, canAdd);
  // A change to the tune-up races rebuilds the active event plan.
  const tuneUps =
    active?.kind === "event" && pending === null && !running
      ? (active.event?.tuneUps ?? null)
      : null;
  // A change to the event or the goal rebuilds the active event plan too.
  const canChange = active?.kind === "event" && pending === null && !running;
  const editable = canChange ? active.event : null;
  // Change plan replans the active event or maintenance plan from today.
  const changeable =
    (active?.kind === "event" || active?.kind === "maintenance") &&
    pending === null &&
    !running
      ? active
      : null;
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

  // An adjustment is asked of the active event plan alone.
  const canAsk =
    shown === active && shown?.kind === "event" && pending === null;
  const openAsk = () => {
    setAsking(true);
  };
  // An open sickness: the plan's sessions from its first day on wait on it.
  const sickFrom = sick?.open?.startsOn ?? null;
  // The event plan on view shows the next session and 2 weeks of full sessions.
  const event = shown?.kind === "event";

  /** The move by hand of the active plan on view; none on a plan that waits or a recovery block. */
  const moveOf = (plan: PlanModel) =>
    plan === active && plan.state === "active" && plan.kind !== "recovery"
      ? (sessionId: number, fromOn: string, on: string) =>
          plans.move(sessionId, fromOn, on).then(
            (next) => {
              setState({ kind: "ready", plans: next });
              refresh();
            },
            (failure: unknown) => {
              // A refusal may come from a plan that changed: show it as it is now.
              reload();
              throw failure;
            },
          )
      : undefined;

  return (
    <>
      <SickCard />
      {shown === null ? (
        <h1 className="page-title">Plan</h1>
      ) : (
        <PlanHeader
          plan={shown}
          predictions={predictions}
          label={planLabel(
            shown,
            eventResult.kind === "ready" ? eventResult.result : null,
            now,
          )}
          onAddEvent={
            canAdd
              ? () => {
                  setAdding(true);
                }
              : undefined
          }
          fitness={fitness}
          onAddTuneUp={
            tuneUps === null
              ? undefined
              : () => {
                  setAddingTuneUp(true);
                }
          }
          onEditEvent={
            editable === null
              ? undefined
              : () => {
                  setEditing(true);
                }
          }
          onChangePlan={
            changeable === null
              ? undefined
              : () => {
                  setChanging(true);
                }
          }
          onLogResult={
            zones.kind === "ready"
              ? () => {
                  setLogging(true);
                }
              : undefined
          }
          onAsk={canAsk ? openAsk : undefined}
        />
      )}
      {logging && zones.kind === "ready" && (
        <LogResultDialog
          client={paceZones}
          activities={activities}
          current={zones.zones}
          onClose={() => {
            setLogging(false);
          }}
          onSaved={(next) => {
            setZones(next);
            setLogging(false);
          }}
        />
      )}
      {asking && (
        <AskDialog
          running={null}
          onClose={() => {
            setAsking(false);
          }}
        />
      )}
      {state.kind === "loading" && <p className="muted">Loading…</p>}
      {state.kind === "error" && <p role="alert">{state.message}</p>}
      {state.kind === "ready" && state.plans.pending !== null && (
        <PendingBanner
          client={plans}
          plan={state.plans.pending}
          replanFrom={replanFrom}
          active={active}
          showActive={showActive}
          onSwitch={() => {
            setShowActive(!showActive);
          }}
          onDecided={(next) => {
            setShowActive(false);
            setState({ kind: "ready", plans: next });
            refresh();
          }}
        />
      )}
      {state.kind === "ready" && shown === null && (
        <p className="muted">
          No event plan yet. Plans for a goal event come from Claude, and the
          guardrails check each one.
        </p>
      )}
      {state.kind === "ready" && shown === null && !running && (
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
            setShowActive(false);
            setState({ kind: "ready", plans: next });
            setOpen(false);
          }}
        />
      )}
      {adding && (
        <EventDialog
          builds={builds}
          predictions={predictions}
          fitness={
            (maintenance || recovery) && fitness.kind === "ready"
              ? fitness.fitness
              : null
          }
          active={recovery ? "recovery block" : undefined}
          onClose={closeDialog}
          onStarted={(next) => {
            started(next);
            setAdding(false);
            setOpen(true);
          }}
        />
      )}
      {addingTuneUp && tuneUps !== null && (
        <TuneUpDialog
          builds={builds}
          races={tuneUps}
          onClose={closeTuneUp}
          onStarted={(next) => {
            started(next);
            setAddingTuneUp(false);
            setOpen(true);
          }}
        />
      )}
      {editing && editable !== null && (
        <EventDialog
          builds={builds}
          predictions={predictions}
          editing={editable}
          plans={plans}
          onClose={closeEdit}
          onStarted={(next) => {
            started(next);
            setEditing(false);
            setOpen(true);
          }}
        />
      )}
      {changing && changeable !== null && (
        <ChangePlanDialog
          builds={builds}
          plan={changeable}
          onClose={closeChange}
          onStarted={(next) => {
            started(next);
            setChanging(false);
            setOpen(true);
          }}
        />
      )}
      {shown !== null && recovery && (
        <>
          <EventResultCard state={eventResult} unit={units.distance} />
          <RecoveryCard plan={shown} />
        </>
      )}
      {shown !== null && (
        <div className="plan-now">
          {event && shown.state === "active" && sickFrom === null && (
            <NextUpCard
              plan={shown}
              zones={zones.kind === "ready" ? zones.zones : null}
              unit={units.distance}
              today={isoDate(now)}
              onOpen={setOpened}
            />
          )}
          <DetailWindow
            plan={shown}
            unit={units.distance}
            onOpen={setOpened}
            today={isoDate(now)}
            held={held}
            onMove={moveOf(shown)}
            sickFrom={sickFrom}
            {...(event ? { limit: 2 } : {})}
          />
        </div>
      )}
      {canAsk && (
        <button type="button" className="plan-ask-field" onClick={openAsk}>
          Ask for an adjustment…
        </button>
      )}
      {shown !== null && !maintenance && !recovery && (
        <Skeleton
          plan={shown}
          unit={units.distance}
          proposed={shown === active ? proposed : undefined}
        />
      )}
      {shown !== null && opened !== null && (
        <SessionDialog
          plan={shown}
          at={opened}
          zones={zones.kind === "ready" ? zones.zones : null}
          client={plans}
          onChanged={(next) => {
            setState({ kind: "ready", plans: next });
            refresh();
          }}
          onMove={moveOf(shown)}
          onMarkMobility={
            shown.state === "active"
              ? (sessionId, done) =>
                  (done
                    ? plans.markMobility(sessionId)
                    : plans.unmarkMobility(sessionId)
                  ).then((next) => {
                    setState({ kind: "ready", plans: next });
                  })
              : undefined
          }
          held={held}
          onClose={() => {
            setOpened(null);
          }}
        />
      )}
      {note !== null && <p className="muted">{note}</p>}
      {shown !== null && recovery && canAdd && (
        <NextPlanCard
          plan={shown}
          plans={plans}
          builds={builds}
          build={build}
          onAddEvent={() => {
            setAdding(true);
          }}
          onTryAgain={(targetM) => {
            return builds.startMaintenance(targetM).then((next) => {
              started(next);
              setOpen(true);
            });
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
        {!recovery && <GuardrailCard client={plans} plan={shown} />}
        {shownEvent !== null && (
          <TuneUpCard
            races={shownEvent.tuneUps}
            builds={builds}
            editable={tuneUps !== null}
            onStarted={(next) => {
              started(next);
              setOpen(true);
            }}
          />
        )}
      </div>
    </>
  );
}

interface PendingBannerProps {
  client: PlansClient;
  plan: PlanModel;
  /** The first day of a replan, an ISO date: the active plan keeps the days before it. */
  replanFrom: string | null;
  /** The active plan, which stays active until the runner approves the new plan. */
  active: PlanModel | null;
  showActive: boolean;
  onSwitch: () => void;
  onDecided: (plans: Plans) => void;
}

/**
 * Approve or reject the new plan. A plan that breaks the guardrails now does not become active.
 * Beside an active plan, the banner switches between the new plan and the active one.
 */
function PendingBanner({
  client,
  plan,
  replanFrom,
  active,
  showActive,
  onSwitch,
  onDecided,
}: PendingBannerProps): ReactElement {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  function decide(decision: "approve" | "reject"): void {
    setBusy(true);
    setError(null);
    client[decision](plan.id).then(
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
        <span className="row__title">
          {`New ${plan.kind === "maintenance" ? "maintenance plan" : active === null ? "plan" : "event plan"} waiting for your approval`}
        </span>
        <span className="muted">
          {active === null
            ? "It passed the guardrails. Approve it to make it your active plan."
            : `It passed the guardrails. Your ${active.kind === "maintenance" ? "maintenance plan" : active.kind === "recovery" ? "recovery block" : "event plan"} stays active until you approve this one.`}
        </span>
        {replanFrom !== null && (
          <span className="muted">
            {`From ${formatDay(replanFrom)}: the days before it stay as they are.`}
          </span>
        )}
      </div>
      <div className="row__actions">
        {active !== null && (
          <button type="button" className="button" onClick={onSwitch}>
            {showActive ? "Show the new plan" : "Show the active plan"}
          </button>
        )}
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
