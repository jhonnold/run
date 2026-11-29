import { useEffect, useId, useState } from "react";
import type { ReactElement } from "react";

import type { ActivitiesClient, Activity } from "../api";
import {
  formatDuration,
  formatMiles,
  formatPace,
  formatShortDate,
} from "../format";
import { Icon } from "../shell/Icon";
import { useSync } from "../sync";
import { RANGE_WEEKS, isoDate, weekStart } from "../weeks";

const RUN_ICON = "M3 12h4l3-8 4 16 3-8h4";
const LIFT_ICON = "M6 9v6M9 7v10M15 7v10M18 9v6M9 12h6";

type Range = "weeks" | "all";

type ListState =
  | { kind: "loading" }
  | { kind: "ready"; activities: Activity[] }
  | { kind: "error"; message: string };

interface ActivitiesProps {
  getActivities: ActivitiesClient;
}

export function Activities({ getActivities }: ActivitiesProps): ReactElement {
  const id = useId();
  const sync = useSync();
  const [range, setRange] = useState<Range>("weeks");
  const [list, setList] = useState<ListState>({ kind: "loading" });

  const since =
    range === "weeks" ? isoDate(weekStart(sync.now, RANGE_WEEKS - 1)) : null;
  const lastSyncedAt =
    sync.state.kind === "ready" ? sync.state.status.lastSyncedAt : null;

  // Read the list again after each sync, from Sync now or from the poller.
  useEffect(() => {
    let active = true;
    getActivities(since).then(
      (activities) => {
        if (active) setList({ kind: "ready", activities });
      },
      (error: unknown) => {
        if (active) {
          const message =
            error instanceof Error ? error.message : "Unknown error.";
          setList({ kind: "error", message });
        }
      },
    );
    return () => {
      active = false;
    };
  }, [getActivities, since, lastSyncedAt]);

  const shown = list.kind === "ready" ? list.activities : [];

  return (
    <>
      <header className="page-header">
        <h1 className="page-title">Activities</h1>
        <div className="toolbar">
          <div className="field">
            <label htmlFor={`${id}-range`}>Range</label>
            <select
              id={`${id}-range`}
              className="input"
              value={range}
              onChange={(event) => {
                setRange(event.target.value === "all" ? "all" : "weeks");
              }}
            >
              <option value="weeks">Last 12 weeks</option>
              <option value="all">All time</option>
            </select>
          </div>
        </div>
      </header>

      <section aria-label="Activity list" className="card card--flush">
        {list.kind === "loading" && <p className="list-note">Loading…</p>}
        {list.kind === "error" && (
          <p role="alert" className="list-note">
            {list.message}
          </p>
        )}
        {list.kind === "ready" && (
          <>
            <ActivityTable activities={shown} />
            <p className="list-note">
              {shown.length === 0
                ? "No activities in this range."
                : `Showing ${String(shown.length)} ${range === "weeks" ? "in the last 12 weeks" : "of all time"}`}
            </p>
          </>
        )}
      </section>
    </>
  );
}

function ActivityTable({
  activities,
}: {
  activities: Activity[];
}): ReactElement | null {
  if (activities.length === 0) return null;
  return (
    <div className="table-scroll">
      <table className="activity-table">
        <thead>
          <tr>
            <th scope="col">Date</th>
            <th scope="col">
              <span className="visually-hidden">Type</span>
            </th>
            <th scope="col">Activity</th>
            <th scope="col" className="num">
              Dist
            </th>
            <th scope="col" className="num">
              Time
            </th>
            <th scope="col" className="num">
              Pace
            </th>
            <th scope="col" className="num">
              HR
            </th>
          </tr>
        </thead>
        <tbody>
          {activities.map((activity) => (
            <ActivityRow key={activity.garminId} activity={activity} />
          ))}
        </tbody>
      </table>
    </div>
  );
}

function ActivityRow({ activity }: { activity: Activity }): ReactElement {
  const { distanceM, durationS } = activity;
  const run = activity.type === "run";
  return (
    <tr>
      <td className="muted">{formatShortDate(activity.startedAt)}</td>
      <td>
        <span className="activity-icon">
          <Icon path={run ? RUN_ICON : LIFT_ICON} size={22} />
          <span className="visually-hidden">{run ? "Run" : "Strength"}</span>
        </span>
      </td>
      <td>
        <span className="activity-name">{activity.name}</span>
        {!run && <span className="activity-sub">Garmin strength activity</span>}
      </td>
      <td className="num activity-dist">
        {distanceM === null ? "—" : formatMiles(distanceM)}
      </td>
      <td className="num">{formatDuration(durationS)}</td>
      <td className="num">
        {run && distanceM !== null ? formatPace(durationS, distanceM) : "—"}
      </td>
      <td className="num">{activity.averageHr ?? "—"}</td>
    </tr>
  );
}
