import { useEffect, useState } from "react";
import type { ReactElement } from "react";
import { Link, useParams } from "react-router";

import type {
  DistanceUnit,
  LinkClient,
  PaceZone,
  ReviewLap,
  RunEffort,
  RunReview,
  RunReviewClient,
  Split,
} from "../api";
import { DISTANCE_NAMES } from "../efforts";
import {
  elevationIn,
  elevationUnit,
  formatDay,
  formatDistance,
  formatElevationChange,
  formatDuration,
  formatPace,
  formatStart,
  formatVerdict,
  metersPer,
} from "../format";
import { HrZones } from "../charts/HrZones";
import { RunCharts } from "../charts/RunCharts";
import type { MapViewComponent } from "../map/MapView";
import { useSettings } from "../settings";
import { ChangeLinkDialog } from "./ChangeLinkDialog";
import { LapStepsCard } from "./LapSteps";
import { RUN_TYPES, inUnit } from "./DetailWindow";
import { ZONE_LABELS, formatZone } from "./PaceZone";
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
}

export function RunReviewPage({
  getReview,
  links,
  MapView,
}: RunReviewProps): ReactElement {
  const { garminId: param } = useParams();
  const garminId = Number(param);
  const [state, setState] = useState<ReviewState>({ kind: "loading" });
  const { distance } = useSettings().units;
  const [linking, setLinking] = useState(false);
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
      <header className="review-summary">
        <p className="label">
          <BackLink /> / {formatStart(activity.startedAt)} · Garmin
        </p>
        <p className="label review-type">{run ? "Run" : "Strength"}</p>
        <h1 className="page-title review-title" title={activity.name}>
          {activity.name}
        </h1>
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
        onOpen={() => {
          setLinking(true);
        }}
      />
      {linking && (
        <ChangeLinkDialog
          activity={activity}
          linked={state.review.session !== null}
          links={links}
          onClose={() => {
            setLinking(false);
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
        <ReviewBody review={state.review} MapView={MapView} unit={distance} />
      )}
      <a
        href={`https://connect.garmin.com/modern/activity/${String(activity.garminId)}`}
      >
        Open in Garmin Connect
      </a>
    </>
  );
}

/**
 * The sections of a run with an activity file, in one scrolling page: the map, the reps, the
 * laps and splits, the best efforts, then the charts. On a desk the reps and the heart rate zones sit beside the
 * map; on a phone the heart rate zones follow the charts.
 */
function ReviewBody({
  review: {
    activity,
    laps,
    splits,
    kmSplits,
    route,
    chart,
    hrZones,
    repZone,
    lapSteps,
    efforts,
  },
  MapView,
  unit,
}: {
  review: RunReview;
  MapView: MapViewComponent;
  unit: DistanceUnit;
}): ReactElement {
  const unitSplits = unit === "km" ? kmSplits : splits;
  const side = repZone !== null || hrZones !== null;
  const hasHr = chart.some((point) => point.heartRate !== null);
  return (
    <div className="review-body">
      <div className={`review-top${side ? " review-top--split" : ""}`}>
        <div className="review-map">
          {route === null ? (
            <p className="muted">This run has no GPS route.</p>
          ) : (
            <RouteMap route={route} MapView={MapView} unit={unit} />
          )}
        </div>
        {side && (
          <div className="review-side">
            {repZone !== null && (
              <Reps
                laps={
                  lapSteps !== null && lapSteps.match !== "none"
                    ? lapSteps.steps
                    : laps
                }
                zone={repZone}
                unit={unit}
              />
            )}
            {hrZones !== null && <HrZones zones={hrZones} />}
          </div>
        )}
      </div>
      {(laps.length > 0 || unitSplits.length > 0) && (
        <section
          aria-labelledby="review-laps"
          className="review-section review-laps"
        >
          <h2 id="review-laps" className="label review-section__title">
            Laps &amp; splits
          </h2>
          <div className="review-grid">
            {laps.length > 0 &&
              (lapSteps === null ? (
                <LapTable laps={laps} unit={unit} />
              ) : (
                <LapStepsCard
                  lapSteps={lapSteps}
                  laps={laps}
                  unit={unit}
                  action={
                    <Link
                      to={`/activities/${String(activity.garminId)}/lap-steps`}
                      className={
                        lapSteps.match === "none"
                          ? "button button--primary"
                          : "button"
                      }
                    >
                      {lapSteps.match === "none"
                        ? "Match laps to steps"
                        : "Change laps of steps"}
                    </Link>
                  }
                />
              ))}
            {unitSplits.length > 0 && (
              <Splits splits={unitSplits} unit={unit} />
            )}
          </div>
        </section>
      )}
      {efforts.length > 0 && <BestEfforts efforts={efforts} unit={unit} />}
      {chart.length > 0 && (
        <section
          aria-labelledby="review-charts"
          className="review-section review-charts"
        >
          <h2 id="review-charts" className="label review-section__title">
            Charts
          </h2>
          <RunCharts points={chart} unit={unit} />
          {hrZones === null && (
            <p className="muted">
              {hasHr
                ? "The heart rate zones come with the next Garmin sync."
                : "This run has no heart rate data."}
            </p>
          )}
        </section>
      )}
    </div>
  );
}

/** The run's best effort over each standard distance, with its place in the records. */
function BestEfforts({
  efforts,
  unit,
}: {
  efforts: RunEffort[];
  unit: DistanceUnit;
}): ReactElement {
  return (
    <section
      aria-labelledby="review-efforts"
      className="review-section review-efforts"
    >
      <div className="review-efforts__head">
        <h2 id="review-efforts" className="label review-section__title">
          Best efforts
        </h2>
        <span className="muted">
          <span className="review-efforts__note">
            Elapsed time, so pauses count ·{" "}
          </span>
          <Link to="/records">All records</Link>
        </span>
      </div>
      <ol className="review-efforts__list">
        {efforts.map(({ distance, distanceM, elapsedS, excluded, rank }) => {
          const time = formatDuration(elapsedS);
          return (
            <li key={distance} className="review-effort">
              <span className="review-effort__name">
                {DISTANCE_NAMES[distance]}
              </span>
              {excluded ? (
                <s className="review-effort__time">{time}</s>
              ) : (
                <span className="review-effort__time">{time}</span>
              )}
              <span className="review-effort__pace">
                {formatPace(elapsedS, distanceM, unit)} /{unit}
              </span>
              {rank !== null && (
                <span className="review-effort__tag">#{rank} all time</span>
              )}
              {excluded && (
                <span className="review-effort__tag review-effort__tag--excluded">
                  Excluded
                </span>
              )}
            </li>
          );
        })}
      </ol>
    </section>
  );
}

/**
 * The session the activity links to, on one line: "Tue · Cruise intervals · plan 7.5 mi · did
 * 7.42 · auto". An unplanned activity says so. An activity from before the first plan has no
 * row. In a week of the active plan, the row opens the dialog that changes or removes the link.
 */
function LinkedSession({
  review: { activity, session, unplanned, linkable },
  unit,
  onOpen,
}: {
  review: RunReview;
  unit: DistanceUnit;
  onOpen: () => void;
}): ReactElement | null {
  if (session === null && !unplanned) return null;
  let name = "No session";
  let detail = "counts toward load";
  if (session !== null) {
    const runType = session.runType;
    const plannedM = session.distanceM;
    name = `${formatDay(session.on).slice(0, 3)} · ${runType === null ? "Lifting" : session.description || RUN_TYPES[runType][1]}`;
    const parts: string[] = [];
    if (runType !== null && plannedM !== null) {
      parts.push(`plan ${inUnit(plannedM, unit)}`);
      if (activity.distanceM !== null) {
        parts.push(`did ${formatDistance(activity.distanceM, unit)}`);
      }
    } else {
      parts.push(`did ${String(Math.round(activity.durationS / 60))} min`);
    }
    parts.push(session.manualLink ? "manual link" : "auto link");
    detail = parts.join(" · ");
  }
  return (
    <section aria-label="Linked session" className="linked-row">
      <ActivityChip session={session} unplanned={unplanned} />
      <span className="linked-row__text">
        {name} <span className="muted">· {detail}</span>
      </span>
      {linkable && (
        <button
          type="button"
          className="linked-row__action"
          aria-label={session === null ? "Link to a session" : "Change link"}
          onClick={onOpen}
        >
          {session === null ? "Link" : "Change"}
        </button>
      )}
    </section>
  );
}

function Reps({
  laps,
  zone,
  unit,
}: {
  /** The laps of a workout on the watch, or the steps that laps are matched to. */
  laps: Pick<ReviewLap, "name" | "timerS" | "distanceM" | "score">[];
  zone: PaceZone;
  unit: DistanceUnit;
}): ReactElement {
  return (
    <section
      aria-label="Reps against the pace zone"
      className="card review-reps"
    >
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
                  {formatVerdict(lap.score, unit)}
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
                <td>
                  {lap.score === null ? "—" : formatVerdict(lap.score, unit)}
                </td>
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
