import { useEffect, useId, useState } from "react";
import type { ReactElement } from "react";
import { Link } from "react-router";

import type { ActivitiesClient, Activity, ListedActivity } from "../api";
import { RouteThumbnail } from "../map/RouteThumbnail";
import {
  formatClock,
  formatDuration,
  formatDistance,
  formatPace,
  formatShortDate,
} from "../format";
import { useSettings } from "../settings";
import { Icon } from "../shell/Icon";
import type { SyncState } from "../sync";
import { useSync } from "../sync";
import { RANGE_WEEKS, isoDate, weekStart } from "../weeks";
import { linkedSessionName, partialOf } from "./DetailWindow";
import { ActivityChip } from "./SessionChip";
import { WeekGroups } from "./WeekGroups";
import { MonthKpis, WeeklyMilesChart } from "./WeeklyMiles";

const RUN_ICON = "M3 12h4l3-8 4 16 3-8h4";
const LIFT_ICON = "M6 9v6M9 7v10M15 7v10M18 9v6M9 12h6";

type Range = "weeks" | "all";
type Filter = "all" | Activity["type"] | "unplanned";

const FILTERS: readonly [Filter, string][] = [
  ["all", "All"],
  ["run", "Runs"],
  ["strength", "Strength"],
  ["unplanned", "Unplanned"],
];

type ListState =
  | { kind: "loading" }
  | { kind: "ready"; activities: ListedActivity[] }
  | { kind: "error"; message: string };

interface ActivitiesProps {
  getActivities: ActivitiesClient;
}

export function Activities({ getActivities }: ActivitiesProps): ReactElement {
  const id = useId();
  const sync = useSync();
  const [range, setRange] = useState<Range>("weeks");
  const [filter, setFilter] = useState<Filter>("all");
  const [search, setSearch] = useState("");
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

  const query = search.trim().toLowerCase();
  const shown =
    list.kind === "ready"
      ? list.activities.filter(
          (activity) =>
            (filter === "all" ||
              (filter === "unplanned"
                ? activity.unplanned
                : activity.type === filter)) &&
            activity.name.toLowerCase().includes(query),
        )
      : [];

  return (
    <>
      <header className="page-header">
        <div>
          <p className="label">{pollLine(sync.state)}</p>
          <h1 className="page-title">Activities</h1>
        </div>
        <div className="toolbar">
          <div className="field">
            <label htmlFor={`${id}-search`}>Search</label>
            <input
              id={`${id}-search`}
              className="input"
              type="search"
              placeholder="Name"
              value={search}
              onChange={(event) => {
                setSearch(event.target.value);
              }}
            />
          </div>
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
          <button
            type="button"
            className="button"
            disabled={sync.syncing}
            onClick={() => void sync.syncNow()}
          >
            {sync.syncing ? "Syncing…" : "Sync now"}
          </button>
        </div>
      </header>

      <SyncProblem state={sync.state} syncNowError={sync.syncNowError} />

      <div role="group" aria-label="Filter" className="filters">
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

      {list.kind === "ready" && (
        <>
          <MonthKpis activities={list.activities} now={sync.now} />
          <WeeklyMilesChart activities={list.activities} now={sync.now} />
        </>
      )}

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
            <WeekGroups activities={shown} now={sync.now} />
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

function pollLine(state: SyncState): string {
  if (state.kind !== "ready" || state.status.lastAttemptAt === null) {
    return "Garmin · not synced yet";
  }
  const { lastAttemptAt, nextSyncAt } = state.status;
  const next =
    nextSyncAt === null ? "" : ` · next about ${formatClock(nextSyncAt)}`;
  return `Garmin · last poll ${formatClock(lastAttemptAt)}${next}`;
}

interface SyncProblemProps {
  state: SyncState;
  syncNowError: string | null;
}

function SyncProblem({
  state,
  syncNowError,
}: SyncProblemProps): ReactElement | null {
  if (syncNowError !== null) {
    return (
      <p role="alert" className="banner banner--warn">
        {syncNowError}
      </p>
    );
  }
  if (state.kind !== "ready" || !state.status.failed) return null;
  const { error, lastSyncedAt } = state.status;
  const kept =
    lastSyncedAt === null
      ? ""
      : ` Showing activities from the sync at ${formatClock(lastSyncedAt)}.`;
  return (
    <p role="alert" className="banner banner--warn">
      The last sync failed. {error}
      {kept}
    </p>
  );
}

function ActivityTable({
  activities,
}: {
  activities: ListedActivity[];
}): ReactElement | null {
  if (activities.length === 0) return null;
  return (
    <div className="table-scroll desk-only">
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
            <th scope="col">Linked session</th>
            <th scope="col">State</th>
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

function ActivityRow({ activity }: { activity: ListedActivity }): ReactElement {
  const { distance } = useSettings().units;
  const { distanceM, durationS, session } = activity;
  const run = activity.type === "run";
  const partial = partialOf(activity, distance);
  return (
    <tr>
      <td className="muted">{formatShortDate(activity.startedAt)}</td>
      <td>
        <span className="activity-icon">
          {activity.thumbnail === null ? (
            <Icon path={run ? RUN_ICON : LIFT_ICON} size={22} />
          ) : (
            <RouteThumbnail thumbnail={activity.thumbnail} />
          )}
          <span className="visually-hidden">{run ? "Run" : "Strength"}</span>
        </span>
      </td>
      <td>
        <Link
          to={`/activities/${String(activity.garminId)}`}
          className="activity-name"
        >
          {activity.name}
        </Link>
        {!run && <span className="activity-sub">Garmin strength activity</span>}
        {partial !== null && <span className="activity-sub">{partial}</span>}
      </td>
      <td className="num activity-dist">
        {distanceM === null ? "—" : formatDistance(distanceM, distance)}
      </td>
      <td className="num">{formatDuration(durationS)}</td>
      <td className="num">
        {run && distanceM !== null
          ? formatPace(durationS, distanceM, distance)
          : "—"}
      </td>
      <td className="num">{activity.averageHr ?? "—"}</td>
      <td>{session !== null && linkedSessionName(session, distance)}</td>
      <td>
        <ActivityChip session={session} unplanned={activity.unplanned} />
      </td>
    </tr>
  );
}
