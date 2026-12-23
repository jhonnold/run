import { useEffect, useId, useState } from "react";
import type { ReactElement, ReactNode } from "react";
import { Link, useSearchParams } from "react-router";

import type {
  CarriedRun,
  DeletedDisruption,
  Disruption,
  DisruptionList,
  DisruptionsClient,
  DistanceUnit,
  Niggle,
} from "../api";
import { formatDay, formatMonthDay } from "../format";
import { useSettings } from "../settings";
import { useSick } from "../sick";
import { useSync } from "../sync";
import { useWaiting } from "../waiting";
import { fromIsoDate, isoDate, weekStart } from "../weeks";
import { CarryDialog, lostRunText } from "./CarryDialog";
import { DeleteDisruptionDialog, DisruptionDialog } from "./DisruptionDialog";
import { NiggleCards, useNiggles } from "./NiggleCard";
import { SickCard } from "./SickCard";
import { waitingCardId } from "./WaitingCard";

/** How often the page reads the disruptions while Claude drafts a proposal for one. */
export const DISRUPTION_POLL_MS = 2000;

/** The weeks that the timeline shows, from this Monday. */
const TIMELINE_WEEKS = 12;

const DAY_MS = 86_400_000;

type State =
  | { kind: "loading" }
  | { kind: "ready"; list: DisruptionList }
  | { kind: "error"; message: string };

function messageOf(failure: unknown): string {
  return failure instanceof Error ? failure.message : "Unknown error.";
}

/** "Mon Dec 14". */
function day(on: string): string {
  return formatDay(on).replace(",", "");
}

/** Whole days from `from` to `to`, ISO dates. */
function daysBetween(from: string, to: string): number {
  return Math.round(
    (fromIsoDate(to).getTime() - fromIsoDate(from).getTime()) / DAY_MS,
  );
}

const MODE_NAMES = { reduced: "Reduced", off: "Off", sick: "Sick" };

/** "Mon Dec 14 to Fri Dec 18", or "since Mon Dec 14" with no end. */
function datesText({ startsOn, endsOn }: Disruption): string {
  return endsOn === null
    ? `since ${day(startsOn)}`
    : `${day(startsOn)} to ${day(endsOn)}`;
}

/** "3 runs made short and easy, 2 sessions skipped", or "No session changed". */
function changedText({ shortened, skipped }: Disruption): string {
  const parts = [
    shortened > 0 &&
      `${String(shortened)} ${shortened === 1 ? "run" : "runs"} made short and easy`,
    skipped > 0 &&
      `${String(skipped)} ${skipped === 1 ? "session" : "sessions"} skipped`,
  ].filter((part) => part !== false);
  return parts.length === 0 ? "No session changed" : parts.join(", ");
}

/** "Lost: Long run 12.0 mi on Sun Dec 27, Threshold run 6.0 mi on Tue Dec 22", or null. A run
 * that the runner carried over is not lost. */
function lostText(
  { lost, carried }: Disruption,
  unit: DistanceUnit,
): string | null {
  const runs = lost
    .filter((run) => run.on !== carried?.carriedFrom)
    .map((run) => `${lostRunText(run, unit)} on ${day(run.on)}`);
  return runs.length === 0 ? null : `Lost: ${runs.join(", ")}`;
}

/** The carried run of a disruption, with its place in the log, which can undo it: "Carried over: Long run 12.0 mi from
 * Sun Dec 27 to Mon Dec 28". */
function CarriedLine({
  carried,
  unit,
}: {
  carried: CarriedRun;
  unit: DistanceUnit;
}): ReactElement {
  return (
    <p>
      Carried over: {lostRunText(carried, unit)} from {day(carried.carriedFrom)}{" "}
      to {day(carried.on)}. See the{" "}
      <Link to="/adjustments">adjustment log</Link>.
    </p>
  );
}

/** "Starts in 15 days", "Day 2 of 5", or "Day 2" with no end. */
function whenText(disruption: Disruption, today: string): string {
  if (disruption.state === "upcoming") {
    const k = daysBetween(today, disruption.startsOn);
    return `Starts in ${String(k)} ${k === 1 ? "day" : "days"}`;
  }
  const i = String(daysBetween(disruption.startsOn, today) + 1);
  return disruption.endsOn === null
    ? `Day ${i}`
    : `Day ${i} of ${String(disruption.days)}`;
}

/** Where Claude's proposal for the weeks near the disruption stands. */
function proposalText({ proposal }: Disruption): ReactNode {
  if (proposal === null) return null;
  switch (proposal.status) {
    case "running":
      return "Claude is drafting changes to the weeks near it.";
    case "waiting":
      return (
        <>
          Claude&apos;s changes to the weeks near it are{" "}
          <Link to={`/adjustments#${waitingCardId(proposal.id)}`}>
            waiting for your approval
          </Link>
          .
        </>
      );
    case "rejected":
      return "You rejected Claude's changes to the weeks near it. The rule changes in the range stay.";
    case "approved":
      return "You approved Claude's changes to the weeks near it.";
    case "skipped":
      return "Claude made no change to the weeks near it.";
    case "applied":
    case "failed":
    case "undone":
    case "cancelled":
    case "proposed":
      return (
        <>
          Claude&apos;s proposal for the weeks near it ended: see the{" "}
          <Link to="/adjustments">adjustment log</Link>.
        </>
      );
  }
}

/** "Deleted: 4 sessions came back as they were, 1 changed since stays as before." */
function deletedText({ restored, kept }: DeletedDisruption): string {
  const back = `${String(restored)} ${restored === 1 ? "session" : "sessions"} came back as they were`;
  return kept === 0
    ? `Deleted: ${back}.`
    : `Deleted: ${back}, ${String(kept)} changed since ${kept === 1 ? "stays" : "stay"} as before.`;
}

function DisruptionCard({
  disruption,
  today,
  unit,
  actions,
}: {
  disruption: Disruption;
  today: string;
  unit: DistanceUnit;
  actions: ReactNode;
}): ReactElement {
  const mode = MODE_NAMES[disruption.mode];
  const status = proposalText(disruption);
  const lost = lostText(disruption, unit);
  return (
    <section
      className="card disruption-card"
      aria-label={`${disruption.state === "current" ? "Active" : "Upcoming"} disruption`}
    >
      <div className="disruption-card__top">
        <span className="label">
          {disruption.state === "current" ? "Active" : "Upcoming"} · {mode}
        </span>
        <span className="muted">{whenText(disruption, today)}</span>
      </div>
      <h2 className="disruption-card__title">
        {disruption.reason} · {datesText(disruption)}
      </h2>
      <p className="muted">
        {String(disruption.days)} {disruption.days === 1 ? "day" : "days"} ·{" "}
        {changedText(disruption)}.
      </p>
      {lost !== null && <p>{lost}.</p>}
      {disruption.carried !== null && (
        <CarriedLine carried={disruption.carried} unit={unit} />
      )}
      {status !== null && <p role="status">{status}</p>}
      <div className="disruption-actions">{actions}</div>
    </section>
  );
}

/** The disruptions from this Monday on, as bars on a track of 12 weeks. */
function Timeline({
  disruptions,
  today,
}: {
  disruptions: Disruption[];
  today: string;
}): ReactElement {
  const monday = isoDate(weekStart(fromIsoDate(today)));
  const span = TIMELINE_WEEKS * 7;
  const at = (on: string): number =>
    Math.min(Math.max(daysBetween(monday, on), 0), span);
  const after = isoDate(
    new Date(fromIsoDate(monday).getTime() + span * DAY_MS),
  );
  const shown = disruptions.filter(
    (d) => (d.endsOn === null || d.endsOn >= monday) && d.startsOn < after,
  );
  const label = [
    `Timeline of ${String(TIMELINE_WEEKS)} weeks from ${day(monday)}.`,
    ...shown.map((d) => `${d.reason}, ${d.mode}, ${datesText(d)}.`),
  ].join(" ");
  const weeks = [0, 4, 8].map((w) =>
    isoDate(new Date(fromIsoDate(monday).getTime() + w * 7 * DAY_MS)),
  );
  return (
    <section className="card" aria-label="Timeline">
      <span className="label">Timeline</span>
      <div role="img" aria-label={label} className="disruption-track">
        {weeks.map((on) => (
          <span
            key={on}
            className="disruption-track__week"
            style={{ left: `${String((at(on) / span) * 100)}%` }}
          >
            {formatMonthDay(on)}
          </span>
        ))}
        {shown.map((d) => {
          const start = at(d.startsOn);
          const end = d.endsOn === null ? at(today) + 1 : at(d.endsOn) + 1;
          return (
            <span
              key={d.id}
              className={`disruption-track__bar disruption-track__bar--${d.mode}`}
              style={{
                left: `${String((start / span) * 100)}%`,
                width: `${String((Math.max(end - start, 1) / span) * 100)}%`,
              }}
            >
              {d.reason || MODE_NAMES[d.mode]}
            </span>
          );
        })}
        <span
          className="disruption-track__today"
          style={{ left: `${String((at(today) / span) * 100)}%` }}
        />
      </div>
    </section>
  );
}

/** A row of the history. Other entries (a sick entry, a niggle) add rows of their own. */
export interface HistoryRow {
  key: string;
  kind: string;
  dates: string;
  detail: string;
  changed: string;
  /** The long runs and hard sessions that a disruption took, or null with none. */
  lost: string | null;
  /** The carried run of a disruption, or the way to carry one over, or null. */
  carry: ReactNode;
}

function historyRow(
  d: Disruption,
  unit: DistanceUnit,
  carryButton: ReactNode,
): HistoryRow {
  // A sick entry has no reason, and its rule rows count the ramp too: its days say it.
  const sick = d.mode === "sick";
  return {
    key: `disruption-${String(d.id)}`,
    kind: MODE_NAMES[d.mode],
    dates: datesText(d),
    detail: sick ? "Sick entry" : d.reason,
    changed: sick
      ? `${String(d.days)} ${d.days === 1 ? "day" : "days"}`
      : changedText(d),
    lost: lostText(d, unit),
    carry:
      d.carried === null ? (
        carryButton
      ) : (
        <CarriedLine carried={d.carried} unit={unit} />
      ),
  };
}

function niggleRow(n: Niggle): HistoryRow {
  return {
    key: `niggle-${String(n.id)}`,
    kind: "Niggle",
    dates: `${day(n.startsOn)} to ${day(n.resolvedOn ?? n.startsOn)}`,
    detail: `${n.name}, ${String(n.severity)} of 10`,
    changed: `${String(n.days)} ${n.days === 1 ? "day" : "days"}`,
    lost: null,
    carry: null,
  };
}

function History({ rows }: { rows: HistoryRow[] }): ReactElement {
  return (
    <section className="card" aria-label="History">
      <span className="label">History</span>
      {rows.length === 0 ? (
        <p className="muted">No disruption has ended yet.</p>
      ) : (
        <ul className="disruption-history">
          {rows.map((row) => (
            <li key={row.key}>
              <span className="chip">{row.kind}</span> {row.dates} ·{" "}
              <b>{row.detail}</b>
              <span className="muted"> · {row.changed}</span>
              {row.lost !== null && <div>{row.lost}</div>}
              {row.carry}
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}

/** The disruptions: the active and upcoming ones as cards, a timeline and the history, and the
 * dialog to add one, from the header or from the phone menu's `?add=1`. */
export function Disruptions({
  client,
}: {
  client: DisruptionsClient;
}): ReactElement {
  const today = isoDate(useSync().now);
  const unit = useSettings().units.distance;
  const { refresh } = useWaiting();
  const { sick, version: sickVersion, open: openEntry } = useSick();
  const read = useNiggles();
  const niggles = read instanceof Error ? null : read;
  const niggleOpen = (niggles ?? []).some((n) => n.resolvedOn === null);
  const [state, setState] = useState<State>({ kind: "loading" });
  const [version, setVersion] = useState(0);
  const [params, setParams] = useSearchParams();
  const [clicked, setClicked] = useState(false);
  const waitId = useId();
  const adding = clicked || params.get("add") === "1";
  const [changing, setChanging] = useState<{
    kind: "edit" | "delete" | "carry";
    disruption: Disruption;
  } | null>(null);
  const [deleted, setDeleted] = useState<DeletedDisruption | null>(null);
  const changed = (): void => {
    setChanging(null);
    setVersion((v) => v + 1);
    refresh();
  };

  useEffect(() => {
    let active = true;
    client.list().then(
      (list) => {
        if (active) setState({ kind: "ready", list });
      },
      (failure: unknown) => {
        // A failed poll keeps the list it has, and the next poll tries again.
        if (active) {
          setState((now) =>
            now.kind === "ready"
              ? now
              : { kind: "error", message: messageOf(failure) },
          );
        }
      },
    );
    return () => {
      active = false;
    };
  }, [client, version, sickVersion]);

  // While Claude drafts a proposal, read the list again; at its end, read the proposals that wait.
  const all = state.kind === "ready" ? state.list.disruptions : [];
  const drafting = all.some((d) => d.proposal?.status === "running");
  useEffect(() => {
    if (!drafting) return;
    const timer = setInterval(() => {
      setVersion((v) => v + 1);
    }, DISRUPTION_POLL_MS);
    return () => {
      clearInterval(timer);
      refresh();
    };
  }, [drafting, refresh]);

  const carryButton = (d: Disruption): ReactNode =>
    d.canCarry && (
      <button
        type="button"
        className="button"
        onClick={() => {
          setDeleted(null);
          setChanging({ kind: "carry", disruption: d });
        }}
      >
        Carry a run over
      </button>
    );

  // The open sick entry shows as its own card.
  const open = all.filter((d) => d.state !== "ended" && d.mode !== "sick");
  const ended = all.filter((d) => d.state === "ended").reverse();
  return (
    <>
      <header className="page-header">
        <div>
          <p className="label">Hard inputs · the plan must obey these</p>
          <h1 className="page-title">Disruptions</h1>
        </div>
        {/* Room for the entries of other hard inputs, such as a sick entry or a niggle. */}
        <div className="disruption-actions">
          {sick !== null && sick.open === null && (
            <button
              type="button"
              className="button"
              onClick={() => {
                openEntry("sick");
              }}
            >
              Log sick
            </button>
          )}
          <button
            type="button"
            className="button"
            onClick={() => {
              openEntry({ niggle: null });
            }}
          >
            Log a niggle
          </button>
          <button
            type="button"
            className="button button--primary"
            disabled={state.kind !== "ready"}
            aria-describedby={state.kind === "ready" ? undefined : waitId}
            onClick={() => {
              setClicked(true);
            }}
          >
            Add disruption
          </button>
          {state.kind !== "ready" && (
            <span id={waitId} className="hint">
              {state.kind === "loading"
                ? "Loading the disruptions."
                : "The list did not load. Reload the page to add a disruption."}
            </span>
          )}
        </div>
      </header>
      {state.kind === "error" && (
        <p role="alert" className="form-error">
          {state.message}
        </p>
      )}
      {state.kind === "ready" && (
        <>
          <p className="muted">
            A disruption lasts {state.list.limits.maxDays} days at most. From{" "}
            {state.list.limits.proposalMinDays} days on, Claude proposes changes
            to the weeks near it ({state.list.limits.nearbyWeeks} week
            {state.list.limits.nearbyWeeks === 1 ? "" : "s"} each side), and
            they wait for your approval.
          </p>
          {/* Other hard inputs (a sick entry, a niggle) put their cards first in this row. */}
          <div className="disruption-cards">
            <SickCard />
            <NiggleCards niggles={read} />
            {open.map((d) => (
              <DisruptionCard
                key={d.id}
                disruption={d}
                today={today}
                unit={unit}
                actions={
                  <>
                    {carryButton(d)}
                    <button
                      type="button"
                      className="button"
                      onClick={() => {
                        setDeleted(null);
                        setChanging({ kind: "edit", disruption: d });
                      }}
                    >
                      Edit
                    </button>
                    {d.state === "upcoming" && (
                      <button
                        type="button"
                        className="button button--danger"
                        onClick={() => {
                          setDeleted(null);
                          setChanging({ kind: "delete", disruption: d });
                        }}
                      >
                        Delete
                      </button>
                    )}
                  </>
                }
              />
            ))}
            {open.length === 0 &&
              (sick?.open ?? null) === null &&
              !niggleOpen &&
              !(read instanceof Error) && (
                <section className="card" aria-label="Upcoming disruption">
                  <span className="label">Upcoming</span>
                  <p className="muted">No disruption is active or upcoming.</p>
                </section>
              )}
          </div>
          {deleted !== null && (
            <p role="status" className="card waiting-asked">
              {deletedText(deleted)}
            </p>
          )}
          <Timeline disruptions={all} today={today} />
          <History
            rows={[
              ...(niggles ?? [])
                .filter((n) => n.resolvedOn !== null)
                .map(niggleRow),
              ...ended.map((d) => historyRow(d, unit, carryButton(d))),
            ]}
          />
          {adding && (
            <DisruptionDialog
              client={client}
              limits={state.list.limits}
              editing={null}
              onClose={() => {
                setClicked(false);
                setParams({}, { replace: true });
              }}
              onSaved={() => {
                setClicked(false);
                setParams({}, { replace: true });
                setVersion((v) => v + 1);
                refresh();
              }}
            />
          )}
          {changing?.kind === "edit" && (
            <DisruptionDialog
              client={client}
              limits={state.list.limits}
              editing={changing.disruption}
              onClose={() => {
                setChanging(null);
              }}
              onSaved={changed}
            />
          )}
          {changing?.kind === "carry" && (
            <CarryDialog
              client={client}
              disruption={changing.disruption}
              carryDays={state.list.limits.carryDays}
              onClose={() => {
                setChanging(null);
              }}
              onCarried={changed}
            />
          )}
          {changing?.kind === "delete" && (
            <DeleteDisruptionDialog
              client={client}
              disruption={changing.disruption}
              niggleOpen={niggleOpen}
              onClose={() => {
                setChanging(null);
              }}
              onDeleted={(result) => {
                setDeleted(result);
                changed();
              }}
            />
          )}
        </>
      )}
    </>
  );
}
