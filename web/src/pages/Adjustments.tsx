import { useEffect, useState } from "react";
import type { ReactElement } from "react";

import type {
  Adjustment,
  AdjustmentLog,
  AdjustmentStatus,
  AdjustmentsClient,
} from "../api";
import { formatClock, formatDay, formatMonthDay } from "../format";
import { useSync } from "../sync";
import { isoDate } from "../weeks";
import { sessionName } from "./ChangeLinkDialog";
import { RUN_TYPES } from "./DetailWindow";

/** "Thu Dec 10". */
function day(on: string): string {
  return formatDay(on).replace(",", "");
}

/** The local time of a UTC time, for example "Dec 10 · 7:02 AM". */
function when(at: string): string {
  return `${formatMonthDay(isoDate(new Date(at)))} · ${formatClock(at)}`;
}

/** "Missed threshold run · Wed Dec 9", "Pace off target · Tue Dec 8". */
export function triggerText(adjustment: Adjustment): string {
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
  }[trigger];
  return triggerOn === null ? name : `${name} · ${day(triggerOn)}`;
}

/** "Thu Dec 10 Easy run → Fri Dec 11", joined by "; ", or "No change". */
function changeText(adjustment: Adjustment): string {
  if (adjustment.changes.length === 0) return "No change";
  return adjustment.changes
    .map(({ before, after }) => {
      const from =
        before === null ? "New" : `${day(before.on)} ${sessionName(before)}`;
      return `${from} → ${after === null ? "removed" : day(after.on)}`;
    })
    .join("; ");
}

/** The status of an adjustment as a chip, for example "Applied". */
export function StatusChip({
  status,
}: {
  status: AdjustmentStatus;
}): ReactElement {
  const label = status.charAt(0).toUpperCase() + status.slice(1);
  return (
    <span className={`chip adjustment-chip adjustment-chip--${status}`}>
      {label}
    </span>
  );
}

function Row({ adjustment }: { adjustment: Adjustment }): ReactElement {
  return (
    <tr>
      <td className="muted">{when(adjustment.at)}</td>
      <td className="adjustment-kind">
        {adjustment.kind?.toUpperCase() ?? "—"}
      </td>
      <td>{triggerText(adjustment)}</td>
      <td>
        <span className="activity-name">{changeText(adjustment)}</span>
        <span className="activity-sub">{adjustment.reason}</span>
      </td>
      <td className="num">{adjustment.sessionsChanged}</td>
      <td>
        <StatusChip status={adjustment.status} />
      </td>
    </tr>
  );
}

function Card({ adjustment }: { adjustment: Adjustment }): ReactElement {
  return (
    <article className="activity-card adjustment-card">
      <div className="activity-card__text">
        <span className="muted">
          <b>{adjustment.kind?.toUpperCase() ?? "—"}</b> · {when(adjustment.at)}
        </span>
        <span className="activity-name">{changeText(adjustment)}</span>
        <span className="activity-sub">
          {triggerText(adjustment)} · {adjustment.reason}
        </span>
      </div>
      <StatusChip status={adjustment.status} />
    </article>
  );
}

function AdjustmentList({
  adjustments,
}: {
  adjustments: Adjustment[];
}): ReactElement {
  return (
    <>
      <div className="table-scroll desk-only">
        <table className="activity-table">
          <thead>
            <tr>
              <th scope="col">When</th>
              <th scope="col">Kind</th>
              <th scope="col">Trigger</th>
              <th scope="col">Change</th>
              <th scope="col" className="num">
                Sessions
              </th>
              <th scope="col">Status</th>
            </tr>
          </thead>
          <tbody>
            {adjustments.map((adjustment) => (
              <Row key={adjustment.id} adjustment={adjustment} />
            ))}
          </tbody>
        </table>
      </div>
      <div className="adjustment-cards">
        {adjustments.map((adjustment) => (
          <Card key={adjustment.id} adjustment={adjustment} />
        ))}
      </div>
    </>
  );
}

type LogState =
  | { kind: "loading" }
  | { kind: "ready"; log: AdjustmentLog }
  | { kind: "error" };

/** The adjustment log: each change to the active plan, with its trigger and reason. */
export function Adjustments({
  client,
}: {
  client: AdjustmentsClient;
}): ReactElement {
  const sync = useSync();
  const [state, setState] = useState<LogState>({ kind: "loading" });
  const lastSyncedAt =
    sync.state.kind === "ready" ? sync.state.status.lastSyncedAt : null;

  // Read the log again after each sync, which checks the triggers.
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
  }, [client, lastSyncedAt]);

  const shown = state.kind === "ready" ? state.log.adjustments : [];

  return (
    <>
      <header className="page-header">
        <div>
          <p className="label">
            Every change to the active plan, with its trigger and reason
          </p>
          <h1 className="page-title">Adjustments</h1>
        </div>
        {state.kind === "ready" && (
          <p className="muted">
            Claude calls this week: <b>{state.log.calls7Days}</b>
          </p>
        )}
      </header>

      <section aria-label="Adjustment log" className="card card--flush">
        <div className="toolbar adjustment-toolbar">
          <span className="label">Log</span>
        </div>
        {state.kind === "loading" && <p className="list-note">Loading…</p>}
        {state.kind === "error" && (
          <p role="alert" className="list-note">
            The adjustment log could not load.
          </p>
        )}
        {state.kind === "ready" && shown.length > 0 && (
          <AdjustmentList adjustments={shown} />
        )}
        {state.kind === "ready" && shown.length === 0 && (
          <p className="list-note">
            No adjustments yet: no trigger has fired. Code checks the triggers
            after each sync and each morning.
          </p>
        )}
      </section>
    </>
  );
}
