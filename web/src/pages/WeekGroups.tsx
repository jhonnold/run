import type { ReactElement } from "react";
import { Link } from "react-router";

import type { ActivitySession, ListedActivity } from "../api";
import { RouteThumbnail } from "../map/RouteThumbnail";
import { formatDistance, formatPace, metersPer } from "../format";
import { useSettings } from "../settings";
import { Icon } from "../shell/Icon";
import { fromIsoDate, isoDate, weekStart } from "../weeks";
import { sessionName } from "./ChangeLinkDialog";
import { inUnit, partialOf } from "./DetailWindow";
import { ActivityChip, SessionChip } from "./SessionChip";

/** A dash: the icon of a missed session, which has no activity. */
export const NO_ACTIVITY_ICON = "M8 12h8";

/** A row of the Activities list: an activity, or a missed session, which has no activity. */
export type ListRow =
  | { kind: "activity"; activity: ListedActivity }
  | { kind: "missed"; session: ActivitySession };

/** The local ISO date (YYYY-MM-DD) of the row. */
export function rowDate(row: ListRow): string {
  return row.kind === "activity"
    ? row.activity.startedAt.slice(0, 10)
    : row.session.on;
}

export function rowKey(row: ListRow): string {
  return row.kind === "activity"
    ? String(row.activity.garminId)
    : `missed-${row.session.on}-${String(row.session.id)}`;
}

const DAY = new Intl.DateTimeFormat("en-US", {
  weekday: "short",
  month: "short",
  day: "numeric",
});
const MONTH_DAY = new Intl.DateTimeFormat("en-US", {
  month: "short",
  day: "numeric",
});

interface Week {
  start: Date;
  rows: ListRow[];
}

/** Group rows, newest first, by the Monday of their week. */
function byWeek(rows: readonly ListRow[]): Week[] {
  const weeks = new Map<string, Week>();
  for (const row of rows) {
    const start = weekStart(fromIsoDate(rowDate(row)));
    const key = isoDate(start);
    const week = weeks.get(key) ?? { start, rows: [] };
    week.rows.push(row);
    weeks.set(key, week);
  }
  return [...weeks.values()];
}

function weekTitle(start: Date, now: Date): string {
  const end = new Date(
    start.getFullYear(),
    start.getMonth(),
    start.getDate() + 6,
  );
  const days =
    start.getMonth() === end.getMonth()
      ? `${MONTH_DAY.format(start)}–${String(end.getDate())}`
      : `${MONTH_DAY.format(start)}–${MONTH_DAY.format(end)}`;
  const weeksAgo = Math.round(
    (weekStart(now).getTime() - start.getTime()) / (7 * 86_400_000),
  );
  if (weeksAgo === 0) return `This week · ${days}`;
  if (weeksAgo === 1) return `Last week · ${days}`;
  return days;
}

interface WeekGroupsProps {
  rows: readonly ListRow[];
  now: Date;
}

/**
 * The phone layout of the list: one group of cards per week. The totals count the activities
 * alone, never a missed session.
 */
export function WeekGroups({ rows, now }: WeekGroupsProps): ReactElement {
  const { distance } = useSettings().units;
  return (
    <div className="week-groups">
      {byWeek(rows).map((week) => {
        const title = weekTitle(week.start, now);
        const activities = week.rows.flatMap((row) =>
          row.kind === "activity" ? [row.activity] : [],
        );
        const meters = activities.reduce(
          (sum, activity) =>
            sum + (activity.type === "run" ? (activity.distanceM ?? 0) : 0),
          0,
        );
        const count = activities.length;
        return (
          <section key={title} aria-label={title} className="week-group">
            <div className="week-group__head">
              <span className="label">{title}</span>
              <span className="muted">
                {(meters / metersPer(distance)).toFixed(1)} {distance} · {count}{" "}
                {count === 1 ? "activity" : "activities"}
              </span>
            </div>
            {week.rows.map((row) =>
              row.kind === "activity" ? (
                <ActivityCard key={rowKey(row)} activity={row.activity} />
              ) : (
                <MissedCard key={rowKey(row)} session={row.session} />
              ),
            )}
          </section>
        );
      })}
    </div>
  );
}

function ActivityCard({
  activity,
}: {
  activity: ListedActivity;
}): ReactElement {
  const { distance } = useSettings().units;
  const { distanceM, durationS, averageHr } = activity;
  const run = activity.type === "run";
  const hr = averageHr === null ? "" : ` · ${String(averageHr)} bpm`;
  const partial = partialOf(activity, distance);
  const meta =
    partial ??
    (run && distanceM !== null
      ? `${formatPace(durationS, distanceM, distance)} /${distance}${hr}`
      : `Garmin strength · ${String(Math.round(durationS / 60))} min`);
  const big =
    run && distanceM !== null
      ? formatDistance(distanceM, distance)
      : `${String(Math.round(durationS / 60))}m`;
  return (
    <article className="activity-card">
      {activity.thumbnail !== null && (
        <span className="activity-icon">
          <RouteThumbnail thumbnail={activity.thumbnail} />
        </span>
      )}
      <div className="activity-card__text">
        <span className="muted">
          {DAY.format(fromIsoDate(activity.startedAt))}
        </span>
        <Link
          to={`/activities/${String(activity.garminId)}`}
          className="activity-name"
        >
          {activity.name}
        </Link>
        <span className="activity-sub">{meta}</span>
        <ActivityChip
          session={activity.session}
          unplanned={activity.unplanned}
        />
      </div>
      <span className="activity-card__big">{big}</span>
    </article>
  );
}

/** A missed session: "Easy run · no activity", and its planned distance. */
function MissedCard({ session }: { session: ActivitySession }): ReactElement {
  const { distance } = useSettings().units;
  return (
    <article className="activity-card activity-card--missed">
      <span className="activity-icon activity-icon--missed">
        <Icon path={NO_ACTIVITY_ICON} size={26} />
      </span>
      <div className="activity-card__text">
        <span className="muted">{DAY.format(fromIsoDate(session.on))}</span>
        <span className="activity-name">
          {sessionName(session)} · no activity
        </span>
        <span className="activity-sub">
          {session.distanceM === null
            ? "Lifting"
            : `Plan ${inUnit(session.distanceM, distance)}`}
        </span>
        <SessionChip state={session.state} labels="activity" />
      </div>
      <span className="activity-card__big">—</span>
    </article>
  );
}
