import { useCallback, useEffect, useState } from "react";
import type { ReactElement } from "react";
import { Link } from "react-router";

import type { DistanceUnit } from "../api";
import { formatDay, formatMonthDay } from "../format";
import type { NextWeek, NextWeekClient } from "../nextWeekApi";
import { useSettings } from "../settings";
import { fromIsoDate, isoDate } from "../weeks";
import { RUN_TYPES, inUnit } from "./DetailWindow";
import { Changes, TrendSection, signed } from "./NextWeekTrend";
import { ZONE_LABELS } from "./PaceZone";

/** Where the next week page lives. */
export const NEXT_WEEK_PATH = "/plan/next-week";

type State =
  | { kind: "loading" }
  | { kind: "ready"; nextWeek: NextWeek | null }
  | { kind: "error"; message: string };

function messageOf(failure: unknown): string {
  return failure instanceof Error ? failure.message : "Unknown error.";
}

/** The ISO date `days` after `on`. */
function plusDays(on: string, days: number): string {
  const date = fromIsoDate(on);
  date.setDate(date.getDate() + days);
  return isoDate(date);
}

/** "Dec 14–20", or "Dec 28–Jan 3" across months. */
function weekRange(startsOn: string): string {
  const endsOn = plusDays(startsOn, 6);
  const end = formatMonthDay(endsOn);
  return startsOn.slice(0, 7) === endsOn.slice(0, 7)
    ? `${formatMonthDay(startsOn)}–${end.split(" ")[1] ?? end}`
    : `${formatMonthDay(startsOn)}–${end}`;
}

/** "Tue Dec 15": the day of the week's first session, or the end of the week with none. */
function deadline({ startsOn, week }: NextWeek): string {
  return formatDay(week[0]?.on ?? plusDays(startsOn, 6)).replace(",", "");
}

function Sessions({
  nextWeek,
  unit,
}: {
  nextWeek: NextWeek;
  unit: DistanceUnit;
}): ReactElement {
  const total = nextWeek.week.reduce((sum, s) => sum + (s.distanceM ?? 0), 0);
  const [first, ...later] = nextWeek.weeks;
  return (
    <section className="card" aria-label="Sessions">
      <p className="next-week__row">
        <span className="label">
          {first === undefined ? "Next week" : `Week ${String(first)}`} ·{" "}
          {weekRange(nextWeek.startsOn)}
        </span>
        <span>{inUnit(total, unit)}</span>
      </p>
      {nextWeek.week.length === 0 && (
        <p className="muted">No sessions this week.</p>
      )}
      {nextWeek.week.map((s, i) => (
        <p key={`${s.on}-${String(i)}`} className="next-week__row">
          <span className="muted">{formatMonthDay(s.on)}</span>
          <span>
            {s.runType === null ? "Lifting" : RUN_TYPES[s.runType][1]}
            {s.description !== "" && ` · ${s.description}`}
            {s.distanceM !== null && ` · ${inUnit(s.distanceM, unit)}`}
            {s.paceZone !== null && ` · ${ZONE_LABELS[s.paceZone][1]}`}
          </span>
        </p>
      ))}
      {later.length > 0 && (
        <p className="muted">
          Approving also applies week {later.map(String).join(", ")}, written
          for the detail window. <Link to="/plan">See the plan</Link>
        </p>
      )}
    </section>
  );
}

const ENDED = {
  approved: "Approved. Next week is in your plan.",
  declined: "Kept the current plan. The trend keeps building for next Sunday.",
  expired: "This proposal expired. The plan stays as it is.",
};

/** The next week proposal of the weekly review, which waits for the runner's approval. */
export function NextWeekPage({
  client,
}: {
  client: NextWeekClient;
}): ReactElement {
  const { units } = useSettings();
  const unit = units.distance;
  const [state, setState] = useState<State>({ kind: "loading" });
  const [busy, setBusy] = useState(false);
  const [failure, setFailure] = useState<string | null>(null);

  useEffect(() => {
    let active = true;
    client.get().then(
      (nextWeek) => {
        if (active) setState({ kind: "ready", nextWeek });
      },
      (error: unknown) => {
        if (active) setState({ kind: "error", message: messageOf(error) });
      },
    );
    return () => {
      active = false;
    };
  }, [client]);

  const decide = useCallback(
    (call: (id: number) => Promise<NextWeek | null>, id: number) => {
      setBusy(true);
      setFailure(null);
      call(id).then(
        (nextWeek) => {
          setBusy(false);
          setState({ kind: "ready", nextWeek });
        },
        (error: unknown) => {
          setBusy(false);
          setFailure(messageOf(error));
        },
      );
    },
    [],
  );

  if (state.kind === "loading") return <p className="muted">Loading…</p>;
  if (state.kind === "error") return <p role="alert">{state.message}</p>;
  const { nextWeek } = state;
  if (nextWeek === null) {
    return (
      <div className="next-week">
        <h1 className="page-title">Next week</h1>
        <p className="muted">
          No next week proposal waits. The weekly review makes one each Sunday.
        </p>
      </div>
    );
  }
  const { lastWeek } = nextWeek;
  return (
    <div className="next-week">
      <header className="page-header">
        <div>
          <p className="label">Weekly review</p>
          <h1 className="page-title">
            Next week · {weekRange(nextWeek.startsOn)}
          </h1>
        </div>
      </header>
      {nextWeek.status === "waiting" ? (
        <section
          role="status"
          aria-label="Waiting for approval"
          className="card"
        >
          <span className="label">Waiting for your approval</span>
          <span>
            Nothing changes until you approve. If you haven&apos;t by the
            week&apos;s first session ({deadline(nextWeek)}), this proposal
            expires and the plan stays as it is.
          </span>
        </section>
      ) : (
        <p role="status" className="banner">
          {ENDED[nextWeek.status]}
        </p>
      )}
      <p>{nextWeek.reason}</p>
      {lastWeek !== null && (
        <dl aria-label="Last week" className="stats">
          <div className="stat">
            <dt className="label">Last week</dt>
            <dd className="kpi__value">
              {lastWeek.doneM === null ? "–" : inUnit(lastWeek.doneM, unit)}
            </dd>
            <dd className="muted">
              of {inUnit(lastWeek.plannedM, unit)} planned
            </dd>
          </div>
          <div className="stat">
            <dt className="label">Sessions</dt>
            <dd className="kpi__value">
              {String(lastWeek.completed ?? 0)} /{" "}
              {String(lastWeek.sessions ?? 0)}
            </dd>
            <dd className="muted">completed</dd>
          </div>
        </dl>
      )}
      <TrendSection nextWeek={nextWeek} unit={unit} />
      {nextWeek.nextVdot !== nextWeek.vdot && (
        <Changes nextWeek={nextWeek} unit={unit} />
      )}
      <Sessions nextWeek={nextWeek} unit={unit} />
      {failure !== null && <p role="alert">{failure}</p>}
      {nextWeek.status === "waiting" && (
        <div className="next-week__actions">
          <button
            type="button"
            className="button button--primary"
            disabled={busy}
            onClick={() => {
              decide(client.approve, nextWeek.id);
            }}
          >
            Approve next week
          </button>
          <button
            type="button"
            className="button"
            disabled={busy}
            onClick={() => {
              decide(client.decline, nextWeek.id);
            }}
          >
            Keep current plan
          </button>
          <span className="muted">
            Keep current plan: sessions and paces stay as they are. The trend
            keeps building for next Sunday.
          </span>
        </div>
      )}
    </div>
  );
}

/** A banner on Today and Plan while a next week proposal waits. */
export function NextWeekBanner({
  client,
}: {
  client: NextWeekClient;
}): ReactElement | null {
  const [nextWeek, setNextWeek] = useState<NextWeek | null>(null);
  useEffect(() => {
    let active = true;
    client.get().then(
      (loaded) => {
        if (active) setNextWeek(loaded);
      },
      () => {
        // The banner stays away. The next week page shows the error.
      },
    );
    return () => {
      active = false;
    };
  }, [client]);
  if (nextWeek?.status !== "waiting") return null;
  const step = nextWeek.nextVdot - nextWeek.vdot;
  const why =
    step === 0
      ? "Next week's sessions are ready."
      : `${step > 0 ? "Faster" : "Slower"} paces from your fitness trend (${signed(step)} VDOT).`;
  return (
    <section
      role="status"
      aria-label="Next week waiting"
      className="banner next-week__banner"
    >
      <span className="label">Next week is ready</span>
      <span>
        {why} Approve before {deadline(nextWeek)} or the plan stays as it is.
      </span>
      <Link to={NEXT_WEEK_PATH} className="button button--primary">
        Review next week
      </Link>
    </section>
  );
}
