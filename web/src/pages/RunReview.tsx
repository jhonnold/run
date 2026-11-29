import { useEffect, useState } from "react";
import type { ReactElement } from "react";
import { Link, useParams } from "react-router";

import type { RunReview, RunReviewClient } from "../api";
import {
  FEET_PER_METER,
  formatDuration,
  formatMiles,
  formatPace,
  formatStart,
} from "../format";

type ReviewState =
  | { kind: "loading" }
  | { kind: "ready"; review: RunReview }
  | { kind: "error"; message: string };

interface RunReviewProps {
  getReview: RunReviewClient;
}

export function RunReviewPage({ getReview }: RunReviewProps): ReactElement {
  const { garminId: param } = useParams();
  const garminId = Number(param);
  const [state, setState] = useState<ReviewState>({ kind: "loading" });

  useEffect(() => {
    let active = true;
    getReview(garminId).then(
      (review) => {
        if (active) setState({ kind: "ready", review });
      },
      (error: unknown) => {
        if (active) {
          const message =
            error instanceof Error ? error.message : "Unknown error.";
          setState({ kind: "error", message });
        }
      },
    );
    return () => {
      active = false;
    };
  }, [getReview, garminId]);

  if (state.kind !== "ready") {
    return (
      <>
        <BackLink />
        {state.kind === "loading" ? (
          <p className="muted">Loading…</p>
        ) : (
          <p role="alert">{state.message}</p>
        )}
      </>
    );
  }
  const { activity, file } = state.review;
  const run = activity.type === "run";
  return (
    <>
      <header>
        <p className="label">
          <BackLink /> / {formatStart(activity.startedAt)} · Garmin
        </p>
        <p className="label review-type">{run ? "Run" : "Strength"}</p>
        <h1 className="page-title">{activity.name}</h1>
      </header>
      <dl aria-label="Summary" className="stats">
        {stats(state.review).map((stat) => (
          <div key={stat.label} className="stat">
            <dt className="label">{stat.label}</dt>
            <dd className="kpi__value">
              {stat.value}
              {stat.unit !== "" && (
                <span className="kpi__unit"> {stat.unit}</span>
              )}
            </dd>
          </div>
        ))}
      </dl>
      {run && file === "none" && (
        <p className="muted">This activity has no lap data.</p>
      )}
      {file === "unavailable" && (
        <p className="banner banner--warn">
          Garmin could not send the activity file. Open this activity again
          later.
        </p>
      )}
      <a
        href={`https://connect.garmin.com/modern/activity/${String(activity.garminId)}`}
      >
        Open in Garmin Connect
      </a>
    </>
  );
}

function BackLink(): ReactElement {
  return <Link to="/activities">Activities</Link>;
}

interface Stat {
  label: string;
  value: string;
  unit: string;
}

function stats({ activity, totals }: RunReview): Stat[] {
  const { distanceM, durationS, averageHr } = activity;
  const list: Stat[] = [];
  if (distanceM !== null) {
    list.push({ label: "Distance", value: formatMiles(distanceM), unit: "mi" });
  }
  list.push({ label: "Time", value: formatDuration(durationS), unit: "" });
  if (activity.type === "run" && distanceM !== null) {
    list.push({
      label: "Avg pace",
      value: formatPace(durationS, distanceM),
      unit: "/mi",
    });
  }
  const bpm = (label: string, value: number | null): void => {
    if (value !== null) list.push({ label, value: String(value), unit: "bpm" });
  };
  bpm("Avg HR", averageHr);
  bpm("Max HR", totals?.maxHr ?? null);
  const ascentM = totals?.ascentM ?? null;
  if (ascentM !== null) {
    const feet = String(Math.round(ascentM * FEET_PER_METER));
    list.push({ label: "Elev gain", value: feet, unit: "ft" });
  }
  const cadence = totals?.cadenceSpm ?? null;
  if (cadence !== null) {
    list.push({ label: "Cadence", value: String(cadence), unit: "spm" });
  }
  return list;
}
