import { useEffect, useState } from "react";
import type { ReactElement } from "react";
import { Link, useParams } from "react-router";

import type {
  DistanceUnit,
  ReviewLap,
  RunReview,
  RunReviewClient,
  Split,
} from "../api";
import {
  elevationIn,
  elevationUnit,
  formatDistance,
  formatElevationChange,
  formatDuration,
  formatPace,
  formatStart,
  metersPer,
} from "../format";
import { HrZones } from "../charts/HrZones";
import { RunCharts } from "../charts/RunCharts";
import type { MapViewComponent } from "../map/MapView";
import { useSettings } from "../settings";
import { ReviewTabs } from "./ReviewTabs";
import type { ReviewTab } from "./ReviewTabs";
import { RouteMap } from "./RouteMap";

type ReviewState =
  | { kind: "loading" }
  | { kind: "ready"; review: RunReview }
  | { kind: "error"; message: string };

interface RunReviewProps {
  getReview: RunReviewClient;
  MapView: MapViewComponent;
}

export function RunReviewPage({
  getReview,
  MapView,
}: RunReviewProps): ReactElement {
  const { garminId: param } = useParams();
  const garminId = Number(param);
  const [state, setState] = useState<ReviewState>({ kind: "loading" });
  const { distance } = useSettings().units;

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
        {stats(state.review, distance).map((stat) => (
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
      {run && file === "read" && (
        <ReviewTabs tabs={reviewTabs(state.review, MapView, distance)} />
      )}
      <a
        href={`https://connect.garmin.com/modern/activity/${String(activity.garminId)}`}
      >
        Open in Garmin Connect
      </a>
    </>
  );
}

function reviewTabs(
  { laps, splits, kmSplits, route, chart, hrZones }: RunReview,
  MapView: MapViewComponent,
  unit: DistanceUnit,
): ReviewTab[] {
  const unitSplits = unit === "km" ? kmSplits : splits;
  const tabs: ReviewTab[] = [
    {
      id: "overview",
      label: "Overview",
      panel:
        route === null ? (
          <p className="muted">This run has no GPS route.</p>
        ) : (
          <RouteMap route={route} MapView={MapView} unit={unit} />
        ),
    },
    {
      id: "laps",
      label: "Laps",
      panel: (
        <div className="review-grid">
          {laps.length > 0 && <LapTable laps={laps} unit={unit} />}
          {unitSplits.length > 0 && <Splits splits={unitSplits} unit={unit} />}
        </div>
      ),
    },
  ];
  if (chart.length > 0) {
    tabs.push({
      id: "charts",
      label: "Charts",
      panel: <Charts chart={chart} hrZones={hrZones} unit={unit} />,
    });
  }
  return tabs;
}

function Charts({
  chart,
  hrZones,
  unit,
}: Pick<RunReview, "chart" | "hrZones"> & {
  unit: DistanceUnit;
}): ReactElement {
  const hasHr = chart.some((point) => point.heartRate !== null);
  return (
    <>
      <RunCharts points={chart} unit={unit} />
      {hrZones !== null ? (
        <HrZones zones={hrZones} />
      ) : (
        <p className="muted">
          {hasHr
            ? "The heart rate zones come with the next Garmin sync."
            : "This run has no heart rate data."}
        </p>
      )}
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

function stats({ activity, totals }: RunReview, unit: DistanceUnit): Stat[] {
  const { distanceM, durationS, averageHr } = activity;
  const list: Stat[] = [];
  if (distanceM !== null) {
    list.push({
      label: "Distance",
      value: formatDistance(distanceM, unit),
      unit,
    });
  }
  list.push({ label: "Time", value: formatDuration(durationS), unit: "" });
  if (activity.type === "run" && distanceM !== null) {
    list.push({
      label: "Avg pace",
      value: formatPace(durationS, distanceM, unit),
      unit: `/${unit}`,
    });
  }
  const bpm = (label: string, value: number | null): void => {
    if (value !== null) list.push({ label, value: String(value), unit: "bpm" });
  };
  bpm("Avg HR", averageHr);
  bpm("Max HR", totals?.maxHr ?? null);
  const ascentM = totals?.ascentM ?? null;
  if (ascentM !== null) {
    const height = String(Math.round(elevationIn(ascentM, unit)));
    list.push({ label: "Elev gain", value: height, unit: elevationUnit(unit) });
  }
  const cadence = totals?.cadenceSpm ?? null;
  if (cadence !== null) {
    list.push({ label: "Cadence", value: String(cadence), unit: "spm" });
  }
  return list;
}

function LapTable({
  laps,
  unit,
}: {
  laps: ReviewLap[];
  unit: DistanceUnit;
}): ReactElement {
  return (
    <section aria-label="Laps" className="card card--flush">
      <div className="section-head">
        <h2 className="label">Laps · from activity file</h2>
        <span className="muted">
          {laps.length} {laps.length === 1 ? "lap" : "laps"}
        </span>
      </div>
      <table className="lap-table">
        <thead>
          <tr>
            <th scope="col">Lap</th>
            <th scope="col">{unit === "mi" ? "Mi" : "Km"}</th>
            <th scope="col">Time</th>
            <th scope="col">Pace</th>
            <th scope="col">HR</th>
          </tr>
        </thead>
        <tbody>
          {laps.map((lap, index) => (
            // Lap names repeat, so the position is the key.
            <tr key={index}>
              <th scope="row">{lap.name}</th>
              <td>{formatDistance(lap.distanceM, unit)}</td>
              <td>{formatDuration(lap.timerS)}</td>
              <td className="lap-table__pace">
                {lap.distanceM > 0
                  ? formatPace(lap.timerS, lap.distanceM, unit)
                  : "—"}
              </td>
              <td>{lap.averageHr ?? "—"}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </section>
  );
}

function Splits({
  splits,
  unit,
}: {
  splits: Split[];
  unit: DistanceUnit;
}): ReactElement {
  const paces = splits.map((split) => split.timerS / split.distanceM);
  const fastest = Math.min(...paces);
  const title = unit === "mi" ? "Mile splits" : "Kilometer splits";
  return (
    <section aria-label={title} className="card splits">
      <div className="section-head section-head--inset">
        <h2 className="label">{title}</h2>
        <span className="muted">Pace · HR · elev</span>
      </div>
      <ol className="splits__list">
        {splits.map((split, index) => {
          const whole = split.distanceM >= metersPer(unit) - 1;
          return (
            // Splits have no id, and their order never changes.
            <li key={index} className="split">
              <span className="split__mi">
                {whole
                  ? String(index + 1)
                  : formatDistance(split.distanceM, unit)}
              </span>
              <span className="split__track" aria-hidden="true">
                <span
                  className="split__bar"
                  style={{
                    width: `${String((fastest / (paces[index] ?? fastest)) * 100)}%`,
                  }}
                />
              </span>
              <span className="split__pace">
                {formatPace(split.timerS, split.distanceM, unit)}
              </span>
              <span className="split__hr">{split.averageHr ?? "—"}</span>
              <span className="split__elev">
                {split.elevationChangeM === null
                  ? "—"
                  : formatElevationChange(split.elevationChangeM, unit)}
              </span>
            </li>
          );
        })}
      </ol>
    </section>
  );
}
