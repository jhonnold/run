import type { ReactElement } from "react";
import { Link } from "react-router";

import type { ListedActivity } from "../api";
import { RouteThumbnail } from "../map/RouteThumbnail";
import { formatDistance, formatPace, metersPer } from "../format";
import { useSettings } from "../settings";
import { fromIsoDate, isoDate, weekStart } from "../weeks";
import { partialOf } from "./DetailWindow";
import { ActivityChip } from "./SessionChip";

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
  activities: ListedActivity[];
}

/** Group activities, newest first, by the Monday of their week. */
function byWeek(activities: readonly ListedActivity[]): Week[] {
  const weeks = new Map<string, Week>();
  for (const activity of activities) {
    const start = weekStart(fromIsoDate(activity.startedAt));
    const key = isoDate(start);
    const week = weeks.get(key) ?? { start, activities: [] };
    week.activities.push(activity);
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
  activities: readonly ListedActivity[];
  now: Date;
}

/** The phone layout of the list: one group of cards per week. */
export function WeekGroups({ activities, now }: WeekGroupsProps): ReactElement {
  const { distance } = useSettings().units;
  return (
    <div className="week-groups">
      {byWeek(activities).map((week) => {
        const title = weekTitle(week.start, now);
        const meters = week.activities.reduce(
          (sum, activity) =>
            sum + (activity.type === "run" ? (activity.distanceM ?? 0) : 0),
          0,
        );
        const count = week.activities.length;
        return (
          <section key={title} aria-label={title} className="week-group">
            <div className="week-group__head">
              <span className="label">{title}</span>
              <span className="muted">
                {(meters / metersPer(distance)).toFixed(1)} {distance} · {count}{" "}
                {count === 1 ? "activity" : "activities"}
              </span>
            </div>
            {week.activities.map((activity) => (
              <ActivityCard key={activity.garminId} activity={activity} />
            ))}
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
