import { useEffect, useId, useState } from "react";
import type { ReactElement } from "react";
import { Link } from "react-router";

import type {
  ActivitiesClient,
  Activity,
  ActivitySession,
  ListedActivity,
  MissedSessionsClient,
} from "../api";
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
import { sessionName } from "./ChangeLinkDialog";
import { linkedSessionName, partialOf } from "./DetailWindow";
import { ActivityChip, SessionChip } from "./SessionChip";
import { NO_ACTIVITY_ICON, WeekGroups, rowDate, rowKey } from "./WeekGroups";
import type { ListRow } from "./WeekGroups";
import { MonthKpis, WeeklyMilesChart } from "./WeeklyMiles";

const RUN_ICON = "M3 12h4l3-8 4 16 3-8h4";
const LIFT_ICON = "M6 9v6M9 7v10M15 7v10M18 9v6M9 12h6";

type Range = "weeks" | "all";
type Filter = "all" | Activity["type"] | "unplanned" | "partial-or-missed";

const FILTERS: readonly [Filter, string][] = [
  ["all", "All"],
  ["run", "Runs"],
  ["strength", "Strength"],
  ["unplanned", "Unplanned"],
  ["partial-or-missed", "Partial or missed"],
];

/** Whether the filter keeps the activity. */
function keeps(filter: Filter, activity: ListedActivity): boolean {
  if (filter === "all") return true;
  if (filter === "unplanned") return activity.unplanned;
  if (filter === "partial-or-missed")
    return activity.session?.state === "partial";
  return activity.type === filter;
}

/**
 * The activities, newest first as they come, with the missed sessions among them by date. On one
 * day the missed sessions come first.
 */
function merged(
  activities: readonly ListedActivity[],
  missed: readonly ActivitySession[],
): ListRow[] {
  const sessions = [...missed].sort((a, b) => b.on.localeCompare(a.on));
  const rows: ListRow[] = [];
  let next = 0;
  for (const activity of activities) {
    const row: ListRow = { kind: "activity", activity };
    for (; next < sessions.length; next += 1) {
      const session = sessions[next];
      if (session === undefined || session.on < rowDate(row)) break;
      rows.push({ kind: "missed", session });
    }
    rows.push(row);
  }
  for (const session of sessions.slice(next)) {
    rows.push({ kind: "missed", session });
  }
  return rows;
}

function errorText(error: unknown): string {
  return error instanceof Error ? error.message : "Unknown error.";
}

type ListState =
  | { kind: "loading" }
  | { kind: "ready"; activities: ListedActivity[] }
  | { kind: "error"; message: string };

type MissedState =
  | { kind: "ready"; sessions: ActivitySession[] }
  | { kind: "error"; message: string };

interface ActivitiesProps {
  getActivities: ActivitiesClient;
  getMissed: MissedSessionsClient;
}

export function Activities({
  getActivities,
  getMissed,
}: ActivitiesProps): ReactElement {
  const id = useId();
  const sync = useSync();
  const [range, setRange] = useState<Range>("weeks");
  const [filter, setFilter] = useState<Filter>("all");
  const [search, setSearch] = useState("");
  const [list, setList] = useState<ListState>({ kind: "loading" });
  const [missed, setMissed] = useState<MissedState>({
    kind: "ready",
    sessions: [],
  });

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
        if (active) setList({ kind: "error", message: errorText(error) });
      },
    );
    return () => {
      active = false;
    };
  }, [getActivities, since, lastSyncedAt]);

  // The missed sessions come apart, so that an error leaves the activities on the page.
  useEffect(() => {
    let active = true;
    getMissed(since).then(
      (sessions) => {
        if (active) setMissed({ kind: "ready", sessions });
      },
      (error: unknown) => {
        if (active) setMissed({ kind: "error", message: errorText(error) });
      },
    );
    return () => {
      active = false;
    };
  }, [getMissed, since, lastSyncedAt]);

  const query = search.trim().toLowerCase();
  const shown =
    list.kind === "ready"
      ? list.activities.filter(
          (activity) =>
            keeps(filter, activity) &&
            activity.name.toLowerCase().includes(query),
        )
      : [];
  // A missed session shows in All and in Partial or missed, and search matches its name.
  const shownMissed =
    missed.kind === "ready" &&
    (filter === "all" || filter === "partial-or-missed")
      ? missed.sessions.filter((session) =>
          sessionName(session).toLowerCase().includes(query),
        )
      : [];
  const rows = merged(shown, shownMissed);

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
            {missed.kind === "error" && (
              <p role="alert" className="list-note">
                Missed sessions are not shown. {missed.message}
              </p>
            )}
            <ActivityTable rows={rows} />
            <WeekGroups rows={rows} now={sync.now} />
            <p className="list-note">
              {listNote(shown.length, shownMissed.length, filter, range)}
            </p>
          </>
        )}
      </section>
    </>
  );
}

/** "Showing 5 in the last 12 weeks", with the missed sessions apart, or why the list is empty. */
function listNote(
  activities: number,
  missed: number,
  filter: Filter,
  range: Range,
): string {
  if (activities + missed === 0) {
    return filter === "partial-or-missed"
      ? "No partial or missed sessions in this range."
      : "No activities in this range.";
  }
  const sessions =
    missed === 0
      ? ""
      : ` and ${String(missed)} missed ${missed === 1 ? "session" : "sessions"}`;
  const when = range === "weeks" ? "in the last 12 weeks" : "of all time";
  return `Showing ${String(activities)}${sessions} ${when}`;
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

function ActivityTable({ rows }: { rows: ListRow[] }): ReactElement | null {
  if (rows.length === 0) return null;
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
          {rows.map((row) =>
            row.kind === "activity" ? (
              <ActivityRow key={rowKey(row)} activity={row.activity} />
            ) : (
              <MissedRow key={rowKey(row)} session={row.session} />
            ),
          )}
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

/** A missed session: no activity, its session and the Missed chip. It has no link. */
function MissedRow({ session }: { session: ActivitySession }): ReactElement {
  const { distance } = useSettings().units;
  return (
    <tr className="activity-row--missed">
      <td className="muted">{formatShortDate(session.on)}</td>
      <td>
        <span className="activity-icon activity-icon--missed">
          <Icon path={NO_ACTIVITY_ICON} size={22} />
          <span className="visually-hidden">Missed session</span>
        </span>
      </td>
      <td>
        <span className="activity-name">No activity</span>
        <span className="activity-sub">Day ended with no activity</span>
      </td>
      <td className="num activity-dist">—</td>
      <td className="num">—</td>
      <td className="num">—</td>
      <td className="num">—</td>
      <td>{linkedSessionName(session, distance)}</td>
      <td>
        <SessionChip state={session.state} labels="activity" />
      </td>
    </tr>
  );
}
