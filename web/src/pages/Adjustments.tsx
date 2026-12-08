import { useEffect, useId, useState } from "react";
import type { ReactElement } from "react";
import { useNavigate, useSearchParams } from "react-router";

import type {
  Adjustment,
  AdjustmentLog,
  AdjustmentStatus,
  AdjustmentsClient,
  BuildsClient,
  DistanceUnit,
  Plan,
  PlansClient,
  TriggerFacts,
  TriggerKind,
  TriggerLimits,
  WeeklyReview,
  WeeklyReviewClient,
} from "../api";
import {
  formatClock,
  formatDay,
  formatMonthDay,
  formatPacePerKm,
  metersPer,
} from "../format";
import { useSettings } from "../settings";
import { Icon } from "../shell/Icon";
import { useSync } from "../sync";
import { REFRESH_MS, useWaiting } from "../waiting";
import { fromIsoDate, isoDate, weekStart } from "../weeks";
import { ASK_POLL_MS, AskDialog } from "./AskDialog";
import { ChangePlanDialog } from "./ChangePlanDialog";
import { RUN_TYPES, inUnit, shortOf } from "./DetailWindow";
import { UndoDialog } from "./DecisionDialogs";
import { WaitingCards, WaitingChanges, changeLine } from "./WaitingCard";

type Filter = "all" | "major" | "minor" | "failed";
type TriggerFilter =
  "any" | "session" | "target" | "review" | "request" | "disruption" | "health";

const FILTERS: readonly [Filter, string][] = [
  ["all", "All"],
  ["major", "Major"],
  ["minor", "Minor"],
  ["failed", "Rejected or failed"],
];

/** Whether the filters keep the adjustment. */
function keeps(
  filter: Filter,
  trigger: TriggerFilter,
  adjustment: Adjustment,
): boolean {
  const kind =
    filter === "all" ||
    (filter === "failed"
      ? adjustment.status === "failed" ||
        adjustment.status === "rejected" ||
        adjustment.status === "cancelled"
      : adjustment.kind === filter);
  return (
    kind &&
    (trigger === "any" || TRIGGER_FILTERS[trigger].includes(adjustment.trigger))
  );
}

/** The trigger kinds that each option of the Trigger filter keeps. */
const TRIGGER_FILTERS: Record<
  Exclude<TriggerFilter, "any">,
  readonly TriggerKind[]
> = {
  session: ["missed", "partial"],
  target: ["pace", "heart_rate"],
  review: ["weekly_review"],
  request: ["request"],
  disruption: ["disruption", "niggle"],
  health: ["health"],
};

/** "Thu Dec 10". */
function day(on: string): string {
  return formatDay(on).replace(",", "");
}

/** The local time of a UTC time, for example "Dec 10 · 7:02 AM". */
function when(at: string): string {
  return `${formatMonthDay(isoDate(new Date(at)))} · ${formatClock(at)}`;
}

/** "Missed threshold run · Wed Dec 9", "Pace off target · Tue Dec 8", and "Undo · …" on the
 * row of an undo, which keeps the trigger of the adjustment that it puts back. */
export function triggerText(adjustment: Adjustment): string {
  const text = firedText(adjustment);
  return adjustment.undoesId === null ? text : `Undo · ${text}`;
}

/** The title of a waiting proposal: "Disruption added: Mon Dec 14 to Fri Dec 18, Travel
 * (reduced)" for one near a disruption, else what fired. */
export function waitingTitle(adjustment: Adjustment): string {
  const { disruption } = adjustment;
  if (adjustment.trigger !== "disruption" || disruption === null) {
    return triggerText(adjustment);
  }
  const end = disruption.endsOn === null ? "" : ` to ${day(disruption.endsOn)}`;
  return `Disruption added: ${day(disruption.startsOn)}${end}, ${disruption.reason} (${disruption.mode})`;
}

function firedText(adjustment: Adjustment): string {
  const { trigger, triggerOn, triggerRunType } = adjustment;
  const run =
    triggerRunType === null
      ? "session"
      : RUN_TYPES[triggerRunType][1].toLowerCase();
  const name = {
    missed: `Missed ${run}`,
    partial: `Partial ${run}`,
    pace: "Pace off target",
    heart_rate: "Heart rate off target",
    weekly_review: "Weekly review",
    request: "Your request",
    hand_move: "Your change",
    disruption: adjustment.disruption?.mode === "sick" ? "Sick" : "Disruption",
    niggle: "Niggle",
    health: "Health signals",
  }[trigger];
  return triggerOn === null ? name : `${name} · ${day(triggerOn)}`;
}

/** A pace difference in s/km as whole seconds per mile or per kilometer. */
export function seconds(sPerKm: number, unit: DistanceUnit): string {
  return `${String(Math.round((sPerKm * metersPer(unit)) / 1000))} s/${unit}`;
}

/** What the trigger measured, in the runner's unit, or null with nothing to say. */
export function factsText(
  adjustment: Adjustment,
  unit: DistanceUnit,
): string | null {
  const facts: TriggerFacts | null = adjustment.facts;
  if (facts === null) return null;
  const { pace, heartRate, doneM, plannedM } = facts;
  switch (adjustment.trigger) {
    case "missed":
      return `${inUnit(plannedM, unit)} planned`;
    case "partial":
      return doneM === null ? null : shortOf(doneM, plannedM, unit);
    case "pace": {
      if (pace === null) return null;
      const what = pace.basis === "reps" ? "The reps averaged" : "Averaged";
      return `${what} ${formatPacePerKm(pace.paceSPerKm, unit)}/${unit}, ${seconds(pace.offSPerKm, unit)} ${pace.direction} of the ${pace.zone} zone (limit ${seconds(pace.limitSPerKm, unit)})`;
    }
    case "heart_rate":
      return heartRate === null
        ? null
        : `Average heart rate ${String(heartRate.averageBpm)} bpm, ${String(heartRate.overBpm)} over the top of zone 3 (${String(heartRate.ceilingBpm)}; limit ${String(heartRate.limitBpm)})`;
    case "weekly_review":
      return facts.sessions === null || facts.completed === null
        ? null
        : `${String(facts.completed)} of ${String(facts.sessions)} sessions completed · ${shortOf(doneM ?? 0, plannedM, unit)} run`;
    case "request":
    case "hand_move":
    case "disruption":
    case "niggle":
    case "health":
      return null;
  }
}

/** "Added the week of Mon Dec 21 (6 sessions)", one phrase a week, joined by "; ". */
function addedText(adjustment: Adjustment): string {
  const weeks = new Map<string, number>();
  for (const { after } of adjustment.changes) {
    if (after === null) continue;
    const monday = isoDate(weekStart(fromIsoDate(after.on)));
    weeks.set(monday, (weeks.get(monday) ?? 0) + 1);
  }
  return [...weeks]
    .map(([monday, count]) => {
      const sessions = count === 1 ? "session" : "sessions";
      return `Added the week of ${day(monday)} (${String(count)} ${sessions})`;
    })
    .join("; ");
}

/** The runner's words of a request, in quotes, or null for any other adjustment. */
function quoteText(adjustment: Adjustment): string | null {
  const { trigger, note } = adjustment;
  return trigger === "request" && note !== null ? `"${note}"` : null;
}

/**
 * Whether Claude answered a request with no change, and the log points to Change plan: the
 * shape of the plan does not allow what it asks. A request that nothing could answer, for
 * example with no session left to move, ends with no call to Claude.
 */
export function pointsToChangePlan(adjustment: Adjustment): boolean {
  return (
    adjustment.trigger === "request" &&
    adjustment.status === "skipped" &&
    adjustment.tries > 0
  );
}

/** "Thu Dec 10 Easy run → Fri Dec 11; Sat Dec 12 Long run 9.9 → 8.9 mi", or "No change". */
function changeText(adjustment: Adjustment, unit: DistanceUnit): string {
  if (adjustment.changes.length === 0) return NO_CHANGE;
  if (adjustment.trigger === "weekly_review") return addedText(adjustment);
  return adjustment.changes.map((c) => changeLine(c, unit)).join("; ");
}

/** The words of a suggestion's statuses: it is code's, not a proposal. */
const SUGGESTION_STATUSES: Partial<Record<AdjustmentStatus, string>> = {
  waiting: "Suggested",
  approved: "Accepted",
  rejected: "Dismissed",
};

/** An adjustment that ended with no change. "Skipped" is a session state, not an adjustment's. */
const NO_CHANGE = "No change";

/** The status of an adjustment as a chip, for example "Applied", "No change", or "Accepted" for
 * a suggestion. */
export function StatusChip({
  status,
  trigger,
}: {
  status: AdjustmentStatus;
  trigger?: TriggerKind;
}): ReactElement {
  if (status === "skipped") {
    return (
      <span className="chip adjustment-chip adjustment-chip--nochange">
        {NO_CHANGE}
      </span>
    );
  }
  const label =
    (trigger === "health" ? SUGGESTION_STATUSES[status] : undefined) ??
    status.charAt(0).toUpperCase() + status.slice(1);
  return (
    <span className={`chip adjustment-chip adjustment-chip--${status}`}>
      {label}
    </span>
  );
}

/** The tries of a failed adjustment and the guardrails that each broke. */
function Details({ adjustment }: { adjustment: Adjustment }): ReactElement {
  const { tries, failures } = adjustment;
  return (
    <details className="adjustment-details">
      <summary>Details</summary>
      <p>
        {String(tries)} {tries === 1 ? "call" : "calls"} to Claude.
      </p>
      <ul>
        {failures.flatMap(({ number, failures: broken }) =>
          broken.map((failure, index) => (
            <li key={`${String(number)}-${String(index)}`}>
              Try {String(number)}: {failure.guardrail.replaceAll("_", " ")}
              {failure.week === null ? "" : ` · week ${String(failure.week)}`}
              {` · ${failure.detail}`}
            </li>
          )),
        )}
      </ul>
    </details>
  );
}

interface RowProps {
  adjustment: Adjustment;
  onUndo: (adjustment: Adjustment) => void;
  /** Open Change plan, or undefined when no plan can change now. */
  onChangePlan: (() => void) | undefined;
}

/** The Undo button of a row that the runner can undo, or nothing. */
function UndoButton({
  adjustment,
  onUndo,
}: Pick<RowProps, "adjustment" | "onUndo">): ReactElement | null {
  if (!adjustment.undoable) return null;
  return (
    <button
      type="button"
      className="link-button adjustment-undo"
      aria-label={`Undo ${triggerText(adjustment)}`}
      onClick={() => {
        onUndo(adjustment);
      }}
    >
      Undo
    </button>
  );
}

/**
 * One adjustment: when, the trigger and kind; the request in quotes, the change in plain words,
 * what the trigger measured and the reason; the status and the number of sessions changed.
 */
function Row({ adjustment, onUndo, onChangePlan }: RowProps): ReactElement {
  const { distance } = useSettings().units;
  const facts = factsText(adjustment, distance);
  const quote = quoteText(adjustment);
  const { kind, reason, sessionsChanged, status } = adjustment;
  return (
    <li
      className={`adjustment-row${status === "waiting" ? " adjustment-row--waiting" : ""}`}
    >
      <div className="adjustment-row__meta">
        {kind !== null && (
          <span className={`adjustment-kind adjustment-kind--${kind}`}>
            {kind.toUpperCase()}
          </span>
        )}
        <span className="muted">{when(adjustment.at)}</span>
        <span className="adjustment-row__trigger">
          {triggerText(adjustment)}
        </span>
      </div>
      <div className="adjustment-row__body">
        {quote !== null && <span className="adjustment-quote">{quote}</span>}
        <span className="adjustment-row__what">
          {changeText(adjustment, distance)}
        </span>
        {facts !== null && <span className="activity-sub">{facts}</span>}
        {reason !== "" && <span className="activity-sub">{reason}</span>}
        {status === "failed" && <Details adjustment={adjustment} />}
        {onChangePlan !== undefined && pointsToChangePlan(adjustment) && (
          <button
            type="button"
            className="button adjustment-row__action"
            onClick={onChangePlan}
          >
            Change plan
          </button>
        )}
      </div>
      <div className="adjustment-row__status">
        <StatusChip status={status} trigger={adjustment.trigger} />
        <span className="muted num">
          {sessionsChanged} {sessionsChanged === 1 ? "session" : "sessions"}
        </span>
        <UndoButton adjustment={adjustment} onUndo={onUndo} />
      </div>
    </li>
  );
}

/** The limits of the triggers, from the backend, in the runner's unit. */
function TriggerLimitsCard({
  limits,
}: {
  limits: TriggerLimits;
}): ReactElement {
  const { distance } = useSettings().units;
  const hour = String(limits.lateUploadHour).padStart(2, "0");
  const rows: [string, string][] = [
    [
      "Missed hard session or long run",
      `counts from ${hour}:00 the morning after its day`,
    ],
    [
      "Partial hard session or long run",
      `under ${String(Math.round(limits.partialShare * 100))}% of the planned distance`,
    ],
    [
      "Easy run or long run pace",
      `more than ${seconds(limits.easyFastLimitSPerKm, distance)} faster than the easy zone`,
    ],
    [
      "Reps of a hard session",
      `together more than ${seconds(limits.repLimitSPerKm, distance)} off their zone, either way`,
    ],
    [
      "Heart rate on an easy run or long run",
      `more than ${String(limits.hrLimitBpm)} bpm over the top of zone 3`,
    ],
    ["Sessions that count", `the last ${String(limits.lookbackDays)} days`],
    [
      `Disruption of ${String(limits.disruptionProposalMinDays)} days or more`,
      `Claude proposes the weeks near it (${String(limits.disruptionNearbyWeeks)} week${limits.disruptionNearbyWeeks === 1 ? "" : "s"} each side)`,
    ],
    [
      "Health suggestion",
      `HRV under, or resting heart rate over, its normal range ${String(limits.suggestionDays)} days in a row, before a hard session tomorrow`,
    ],
    [
      "Suggested change",
      `an easy run, or ${String(Math.round((1 - limits.suggestionShorterShare) * 100))}% shorter when an easy run breaks a guardrail`,
    ],
  ];
  return (
    <details className="card adjustment-limits" aria-label="Trigger limits">
      <summary>
        <span className="label">Trigger limits</span>
        <span className="muted">When code asks Claude for a change</span>
      </summary>
      <ul className="zones__list">
        {rows.map(([name, value]) => (
          <li key={name} className="zone guardrail">
            <Icon path="M5 12l5 5 9-10" size={16} />
            <span className="zone__name">{name}</span>
            <span className="muted">{value}</span>
          </li>
        ))}
      </ul>
    </details>
  );
}

/** "Next weekly review: Sun, Dec 13 · 8:00 PM", or why the review waits; null when no review
 * will run. */
function reviewText({ nextAt, waitingForPlan }: WeeklyReview): string | null {
  if (nextAt === null) return null;
  if (waitingForPlan)
    return "The weekly review waits until you approve or reject the new plan.";
  return `Next weekly review: ${formatDay(isoDate(new Date(nextAt)))} · ${formatClock(nextAt)}`;
}

/** The changes that an undo makes: each change and week of the adjustment, the other way. */
function reversed(adjustment: Adjustment): Adjustment {
  return {
    ...adjustment,
    changes: adjustment.changes.map(({ before, after }) => ({
      before: after,
      after: before,
    })),
    weeks: adjustment.weeks.map((w) => ({
      number: w.number,
      volumeBeforeM: w.volumeAfterM,
      volumeAfterM: w.volumeBeforeM,
      longRunBeforeM: w.longRunAfterM,
      longRunAfterM: w.longRunBeforeM,
    })),
  };
}

type LogState =
  | { kind: "loading" }
  | { kind: "ready"; log: AdjustmentLog }
  | { kind: "error" };

/** The adjustment log: each change to the active plan, with its trigger and reason. */
export function Adjustments({
  client,
  weeklyReview,
  plans,
  builds,
}: {
  client: AdjustmentsClient;
  weeklyReview: WeeklyReviewClient;
  plans: PlansClient;
  builds: BuildsClient;
}): ReactElement {
  const id = useId();
  const navigate = useNavigate();
  const sync = useSync();
  const { revision, get, refresh } = useWaiting();
  const [state, setState] = useState<LogState>({ kind: "loading" });
  const [filter, setFilter] = useState<Filter>("all");
  const [trigger, setTrigger] = useState<TriggerFilter>("any");
  // With no answer, the line is left out and the log still shows.
  const [review, setReview] = useState<WeeklyReview | null>(null);
  const [undoing, setUndoing] = useState<Adjustment | null>(null);
  const [undone, setUndone] = useState<boolean | null>(null);
  const lastSyncedAt =
    sync.state.kind === "ready" ? sync.state.status.lastSyncedAt : null;

  const all = state.kind === "ready" ? state.log.adjustments : [];
  // While an adjustment runs, for example the new proposal of a note, the log reads again
  // every minute, as the waiting proposals do.
  const running = all.some((a) => a.status === "running");
  const [polls, setPolls] = useState(0);
  useEffect(() => {
    if (!running) return;
    const timer = setInterval(() => {
      setPolls((count) => count + 1);
    }, REFRESH_MS);
    return () => {
      clearInterval(timer);
    };
  }, [running]);

  // Read the log again after each sync, which checks the triggers, and each decision.
  useEffect(() => {
    let active = true;
    client().then(
      (log) => {
        if (active) setState({ kind: "ready", log });
      },
      () => {
        if (active) setState({ kind: "error" });
      },
    );
    return () => {
      active = false;
    };
  }, [client, lastSyncedAt, revision, polls]);

  useEffect(() => {
    let active = true;
    weeklyReview().then(
      (next) => {
        if (active) setReview(next);
      },
      () => undefined,
    );
    return () => {
      active = false;
    };
  }, [weeklyReview, lastSyncedAt]);

  // Change plan, from a request that Claude answered with no change: the active event or
  // maintenance plan, while no new plan waits.
  const pointed = all.some(pointsToChangePlan);
  const [changeable, setChangeable] = useState<Plan | null>(null);
  const [changing, setChanging] = useState(false);
  useEffect(() => {
    if (!pointed) return;
    let active = true;
    plans.get().then(
      (loaded) => {
        const plan = loaded.active;
        const shaped = plan?.kind === "event" || plan?.kind === "maintenance";
        if (active)
          setChangeable(shaped && loaded.pending === null ? plan : null);
      },
      () => undefined,
    );
    return () => {
      active = false;
    };
  }, [plans, pointed, revision]);

  const shown = all.filter((a) => keeps(filter, trigger, a));

  // The dialog to ask for an adjustment, from the header or from the phone menu's `?ask=1`.
  const [params, setParams] = useSearchParams();
  const [clicked, setClicked] = useState(false);
  const asking = clicked || params.get("ask") === "1";
  const [drafting, setDrafting] = useState(false);
  const request =
    all.find((a) => a.trigger === "request" && a.status === "running") ?? null;
  // With the dialog closed, read the request still drafting, and refresh the pages at its end.
  const watched = drafting && !asking ? (request?.id ?? null) : null;
  useEffect(() => {
    if (watched === null) return;
    const timer = setInterval(() => {
      get(watched).then(
        (a) => {
          if (a.status !== "running") refresh();
        },
        () => undefined,
      );
    }, ASK_POLL_MS);
    return () => {
      clearInterval(timer);
    };
  }, [watched, get, refresh]);

  return (
    <>
      <header className="page-header">
        <div>
          <p className="label">
            Every change to the active plan, with its trigger and reason
          </p>
          <h1 className="page-title">Adjustments</h1>
        </div>
        <div>
          {state.kind === "ready" && (
            <p className="muted">
              Claude calls this week: <b>{state.log.calls7Days}</b>
            </p>
          )}
          {review !== null && reviewText(review) !== null && (
            <p className="muted">{reviewText(review)}</p>
          )}
        </div>
        <button
          type="button"
          className="button button--primary"
          onClick={() => {
            setClicked(true);
          }}
        >
          Ask for an adjustment
        </button>
      </header>

      {drafting && request !== null && !asking && (
        <p role="status" className="card waiting-asked">
          Claude is still drafting your request. The result shows in the log.
        </p>
      )}
      {/* Once the log is read, so that a running request opens as it runs. */}
      {asking && state.kind !== "loading" && (
        <AskDialog
          running={request}
          onClose={(stillDrafting) => {
            setClicked(false);
            setParams({}, { replace: true });
            setDrafting(stillDrafting);
          }}
        />
      )}

      <WaitingCards titleOf={waitingTitle} />

      <section aria-label="Adjustment log" className="card card--flush">
        <div className="toolbar adjustment-toolbar">
          <span className="label">Log</span>
          <div role="group" aria-label="Filter by kind" className="filters">
            {FILTERS.map(([value, label]) => (
              <button
                key={value}
                type="button"
                className="filter"
                aria-pressed={filter === value}
                onClick={() => {
                  setFilter(value);
                }}
              >
                {label}
              </button>
            ))}
          </div>
          <div className="field">
            <label htmlFor={`${id}-trigger`}>Trigger</label>
            <select
              id={`${id}-trigger`}
              className="input"
              value={trigger}
              onChange={(event) => {
                const value = event.target.value;
                setTrigger(
                  value === "session" ||
                    value === "target" ||
                    value === "review" ||
                    value === "request" ||
                    value === "disruption" ||
                    value === "health"
                    ? value
                    : "any",
                );
              }}
            >
              <option value="any">Any</option>
              <option value="session">Missed or partial session</option>
              <option value="target">Pace or HR off target</option>
              <option value="review">Weekly review</option>
              <option value="request">Your request</option>
              <option value="disruption">Disruption, sick or niggle</option>
              <option value="health">Health signals</option>
            </select>
          </div>
        </div>
        {state.kind === "loading" && <p className="list-note">Loading…</p>}
        {state.kind === "error" && (
          <p role="alert" className="list-note">
            The adjustment log could not load.
          </p>
        )}
        {/* There from the first undo on, so that the text is announced. */}
        {undone !== null && (
          <p role="status" className={undone ? "list-note" : "visually-hidden"}>
            {undone ? "Undone: the sessions are back as they were." : ""}
          </p>
        )}
        {state.kind === "ready" && shown.length > 0 && (
          <ol className="adjustment-log" aria-label="Adjustments">
            {shown.map((adjustment) => (
              <Row
                key={adjustment.id}
                adjustment={adjustment}
                onUndo={(undo) => {
                  setUndone(false);
                  setUndoing(undo);
                }}
                onChangePlan={
                  changeable === null
                    ? undefined
                    : () => {
                        setChanging(true);
                      }
                }
              />
            ))}
          </ol>
        )}
        {state.kind === "ready" && shown.length === 0 && (
          <p className="list-note">
            {all.length > 0
              ? "No adjustments match the filters."
              : state.log.jobOn
                ? "No adjustments yet: no trigger has fired. Code checks the triggers after each sync and each morning."
                : "No adjustments yet. Trigger checks are off."}
          </p>
        )}
      </section>
      {state.kind === "ready" && (
        <TriggerLimitsCard limits={state.log.limits} />
      )}
      {changing && changeable !== null && (
        <ChangePlanDialog
          builds={builds}
          plan={changeable}
          onClose={() => {
            setChanging(false);
          }}
          onStarted={() => {
            // The Plan page follows the build.
            void navigate("/plan");
          }}
        />
      )}
      {undoing !== null && (
        <UndoDialog
          adjustment={undoing}
          title={triggerText(undoing)}
          onClose={() => {
            setUndoing(null);
          }}
          onUndone={() => {
            setUndone(true);
            setUndoing(null);
          }}
        >
          <WaitingChanges adjustment={reversed(undoing)} goal={false} />
        </UndoDialog>
      )}
    </>
  );
}
