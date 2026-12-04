import { useEffect, useState } from "react";
import type { ReactElement } from "react";
import { Link, useParams } from "react-router";

import type {
  AdjustmentCheckClient,
  DistanceUnit,
  LinkClient,
  PaceZone,
  RepScore,
  ReviewLap,
  RunReview,
  RunReviewClient,
  Split,
} from "../api";
import {
  elevationIn,
  elevationUnit,
  formatDay,
  formatDistance,
  formatElevationChange,
  formatDuration,
  formatPace,
  formatStart,
  metersPer,
} from "../format";
import { HrZones } from "../charts/HrZones";
import { AdjustmentCheckCard } from "./AdjustmentCheck";
import { RunCharts } from "../charts/RunCharts";
import type { MapViewComponent } from "../map/MapView";
import { useSettings } from "../settings";
import { ChangeLinkDialog } from "./ChangeLinkDialog";
import { RUN_TYPES, inUnit } from "./DetailWindow";
import { ZONE_LABELS, formatZone } from "./PaceZone";
import { ReviewTabs } from "./ReviewTabs";
import type { ReviewTab } from "./ReviewTabs";
import { RouteMap } from "./RouteMap";
import { ActivityChip } from "./SessionChip";

type ReviewState =
  | { kind: "loading" }
  | { kind: "ready"; review: RunReview }
  | { kind: "error"; message: string };

interface RunReviewProps {
  getReview: RunReviewClient;
  links: LinkClient;
  MapView: MapViewComponent;
  getCheck: AdjustmentCheckClient;
}

export function RunReviewPage({
  getReview,
  links,
  MapView,
  getCheck,
}: RunReviewProps): ReactElement {
  const { garminId: param } = useParams();
  const garminId = Number(param);
  const [state, setState] = useState<ReviewState>({ kind: "loading" });
  const { distance } = useSettings().units;
  const [linkDialog, setLinkDialog] = useState<"change" | "remove" | null>(
    null,
  );
  // A saved link loads the review again. The old review shows until the new one comes.
  const [reloads, setReloads] = useState(0);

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
  }, [getReview, garminId, reloads]);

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
      <LinkedSession
        review={state.review}
        unit={distance}
        onOpen={setLinkDialog}
      />
      <AdjustmentCheckCard
        key={reloads}
        garminId={garminId}
        getCheck={getCheck}
        unit={distance}
      />
      {linkDialog !== null && (
        <ChangeLinkDialog
          activity={activity}
          linked={state.review.session !== null}
          start={linkDialog}
          links={links}
          onClose={() => {
            setLinkDialog(null);
          }}
          onSaved={() => {
            setReloads((count) => count + 1);
          }}
        />
      )}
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
  { laps, splits, kmSplits, route, chart, hrZones, repZone }: RunReview,
  MapView: MapViewComponent,
  unit: DistanceUnit,
): ReviewTab[] {
  const unitSplits = unit === "km" ? kmSplits : splits;
  const map =
    route === null ? (
      <p className="muted">This run has no GPS route.</p>
    ) : (
      <RouteMap route={route} MapView={MapView} unit={unit} />
    );
  const tabs: ReviewTab[] = [
    {
      id: "overview",
      label: "Overview",
      // On a wide screen the reps sit beside the map.
      panel:
        repZone === null ? (
          map
        ) : (
          <div className="review-grid">
            {map}
            <Reps laps={laps} zone={repZone} unit={unit} />
          </div>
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

/**
 * The session the activity links to: "Plan 7.5 mi · did 7.42" for a run. An unplanned activity
 * says so. An activity from before the first plan has no card. In a week of the active plan, the
 * runner may change or remove the link.
 */
function LinkedSession({
  review: { activity, session, unplanned, linkable },
  unit,
  onOpen,
}: {
  review: RunReview;
  unit: DistanceUnit;
  onOpen: (view: "change" | "remove") => void;
}): ReactElement | null {
  if (session === null && !unplanned) return null;
  let name = "Lifting";
  let detail = `did ${String(Math.round(activity.durationS / 60))} min`;
  const runType = session?.runType ?? null;
  const plannedM = session?.distanceM ?? null;
  if (session !== null && runType !== null && plannedM !== null) {
    name = session.description || RUN_TYPES[runType][1];
    detail = `Plan ${inUnit(plannedM, unit)}`;
    if (activity.distanceM !== null) {
      detail += ` · did ${formatDistance(activity.distanceM, unit)}`;
    }
  }
  return (
    <section aria-label="Linked session" className="card linked-session">
      <div className="section-head section-head--inset">
        <h2 className="label">
          {session === null
            ? "Linked session"
            : `Linked session · ${session.manualLink ? "manual" : "auto"}`}
        </h2>
        <ActivityChip session={session} unplanned={unplanned} />
      </div>
      {session === null ? (
        <p className="muted">No session · counts toward load</p>
      ) : (
        <>
          <p>
            {formatDay(session.on)} · {name}
          </p>
          <p className="muted">{detail}</p>
        </>
      )}
      {linkable && (
        <div className="linked-session__actions">
          <button
            type="button"
            className="button"
            onClick={() => {
              onOpen("change");
            }}
          >
            {session === null ? "Link to a session" : "Change link"}
          </button>
          {session !== null && (
            <button
              type="button"
              className="button"
              onClick={() => {
                onOpen("remove");
              }}
            >
              Remove link
            </button>
          )}
        </div>
      )}
    </section>
  );
}

/**
 * "In zone", or how far off the zone a rep was in the runner's unit, such as "6 s slow". Under
 * half a second off is "<1 s slow".
 */
function verdict(score: RepScore, unit: DistanceUnit): string {
  if (score.verdict === "in_zone") return "In zone";
  const seconds = Math.round((score.offSPerKm * metersPer(unit)) / 1000);
  return `${seconds < 1 ? "<1" : String(seconds)} s ${score.verdict}`;
}

function Reps({
  laps,
  zone,
  unit,
}: {
  laps: ReviewLap[];
  zone: PaceZone;
  unit: DistanceUnit;
}): ReactElement {
  return (
    <section aria-label="Reps against the pace zone" className="card">
      <div className="section-head section-head--inset">
        <h2 className="label">Reps vs pace zone</h2>
        <span className="muted">
          {ZONE_LABELS[zone.name][0]} · {formatZone(zone, unit)} /{unit}
        </span>
      </div>
      <ul className="reps">
        {laps.map(
          (lap, index) =>
            lap.score !== null && (
              // Lap names can repeat, so the position is the key.
              <li key={index} className="rep">
                <span className="rep__name">{lap.name}</span>
                <span className="rep__pace">
                  {formatPace(lap.timerS, lap.distanceM, unit)}
                </span>
                <span
                  className={`rep__verdict rep__verdict--${lap.score.verdict}`}
                >
                  {verdict(lap.score, unit)}
                </span>
              </li>
            ),
        )}
      </ul>
    </section>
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
  const scored = laps.some((lap) => lap.score !== null);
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
            {scored && <th scope="col">Result</th>}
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
              {scored && (
                <td>{lap.score === null ? "—" : verdict(lap.score, unit)}</td>
              )}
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
