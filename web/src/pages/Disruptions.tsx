import { useEffect, useState } from "react";
import type { ReactElement, ReactNode } from "react";
import { Link, useSearchParams } from "react-router";

import type { Disruption, DisruptionList, DisruptionsClient } from "../api";
import { formatDay } from "../format";
import { useSync } from "../sync";
import { useWaiting } from "../waiting";
import { fromIsoDate, isoDate } from "../weeks";
import { DisruptionDialog } from "./DisruptionDialog";
import { waitingCardId } from "./WaitingCard";

/** How often the page reads the disruptions while Claude drafts a proposal for one. */
export const DISRUPTION_POLL_MS = 2000;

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
      return (
        <>
          Claude&apos;s proposal for the weeks near it ended: see the{" "}
          <Link to="/adjustments">adjustment log</Link>.
        </>
      );
  }
}

function DisruptionCard({
  disruption,
  today,
}: {
  disruption: Disruption;
  today: string;
}): ReactElement {
  const mode = MODE_NAMES[disruption.mode];
  const status = proposalText(disruption);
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
      {status !== null && <p role="status">{status}</p>}
    </section>
  );
}

/** The disruptions: the active and upcoming ones as cards, and the
 * dialog to add one, from the header or from the phone menu's `?add=1`. */
export function Disruptions({
  client,
}: {
  client: DisruptionsClient;
}): ReactElement {
  const today = isoDate(useSync().now);
  const { refresh } = useWaiting();
  const [state, setState] = useState<State>({ kind: "loading" });
  const [version, setVersion] = useState(0);
  const [params, setParams] = useSearchParams();
  const [clicked, setClicked] = useState(false);
  const adding = clicked || params.get("add") === "1";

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
  }, [client, version]);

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

  const open = all.filter((d) => d.state !== "ended");
  return (
    <>
      <header className="page-header">
        <div>
          <p className="label">Hard inputs · the plan must obey these</p>
          <h1 className="page-title">Disruptions</h1>
        </div>
        {/* Room for the entries of other hard inputs, such as a sick entry or a niggle. */}
        <div className="disruption-actions">
          <button
            type="button"
            className="button button--primary"
            onClick={() => {
              setClicked(true);
            }}
          >
            Add disruption
          </button>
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
            to the weeks near it ({state.list.limits.nearbyWeeks} week each
            side), and they wait for your approval.
          </p>
          {/* Other hard inputs (a sick entry, a niggle) put their cards first in this row. */}
          <div className="disruption-cards">
            {open.map((d) => (
              <DisruptionCard key={d.id} disruption={d} today={today} />
            ))}
            {open.length === 0 && (
              <section className="card" aria-label="Upcoming disruption">
                <span className="label">Upcoming</span>
                <p className="muted">No disruption is active or upcoming.</p>
              </section>
            )}
          </div>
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
        </>
      )}
    </>
  );
}
