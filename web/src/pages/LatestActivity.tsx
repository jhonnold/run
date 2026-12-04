import type { ReactElement } from "react";
import { Link } from "react-router";

import type { DistanceUnit, ListedActivity } from "../api";
import {
  formatDistance,
  formatDuration,
  formatPace,
  formatShortDate,
  formatStart,
} from "../format";
import { RouteThumbnail } from "../map/RouteThumbnail";
import { useSettings } from "../settings";

const EMPTY = "No activities in the last 12 weeks.";

/** The newest activities that the desktop lists. */
const RECENT = 6;

function distanceOf(activity: ListedActivity, unit: DistanceUnit): string {
  const { distanceM } = activity;
  return distanceM === null
    ? "—"
    : `${formatDistance(distanceM, unit)} ${unit}`;
}

function paceOf(activity: ListedActivity, unit: DistanceUnit): string {
  const { distanceM, durationS } = activity;
  return activity.type === "run" && distanceM !== null
    ? `${formatPace(durationS, distanceM, unit)} /${unit}`
    : "—";
}

interface ActivitiesProps {
  /** The activities of the last 12 weeks, newest first. */
  activities: readonly ListedActivity[];
}

/** The newest activity, with its route and a link to the review of a run. The phone shows it. */
export function LatestActivity({ activities }: ActivitiesProps): ReactElement {
  const { distance } = useSettings().units;
  const latest = activities[0];
  const stats: [string, string][] =
    latest === undefined
      ? []
      : [
          ["Dist", distanceOf(latest, distance)],
          ["Time", formatDuration(latest.durationS)],
          ["Pace", paceOf(latest, distance)],
          ["Avg HR", String(latest.averageHr ?? "—")],
        ];
  return (
    <section className="card today-latest" aria-label="Latest activity">
      <span className="label">Latest activity</span>
      {latest === undefined ? (
        <p className="muted">{EMPTY}</p>
      ) : (
        <>
          <div className="today-latest__head">
            {latest.thumbnail !== null && (
              <RouteThumbnail thumbnail={latest.thumbnail} />
            )}
            <div className="row__text">
              <span className="muted">{formatStart(latest.startedAt)}</span>
              <b>{latest.name}</b>
            </div>
          </div>
          <dl className="today-latest__stats">
            {stats.map(([label, value]) => (
              <div key={label}>
                <dt className="label">{label}</dt>
                <dd>{value}</dd>
              </div>
            ))}
          </dl>
          {latest.type === "run" && (
            <Link
              to={`/activities/${String(latest.garminId)}`}
              className="today-latest__review"
            >
              Review run
            </Link>
          )}
        </>
      )}
    </section>
  );
}

/** The newest activities, each a link to its review. The desktop shows them. */
export function RecentActivities({
  activities,
}: ActivitiesProps): ReactElement {
  const { distance } = useSettings().units;
  return (
    <section className="card today-recent" aria-label="Recent activities">
      <div className="zones__head">
        <span className="label">Recent activities</span>
        <Link to="/activities">All activities</Link>
      </div>
      {activities.length === 0 ? (
        <p className="muted">{EMPTY}</p>
      ) : (
        <ol className="today-recent__list">
          {activities.slice(0, RECENT).map((activity) => (
            <li key={activity.garminId}>
              <Link
                to={`/activities/${String(activity.garminId)}`}
                className="today-recent__row"
              >
                <span className="muted">
                  {formatShortDate(activity.startedAt)}
                </span>
                <b>{activity.name}</b>
                <span>{distanceOf(activity, distance)}</span>
                <span className="muted">{paceOf(activity, distance)}</span>
              </Link>
            </li>
          ))}
        </ol>
      )}
    </section>
  );
}
