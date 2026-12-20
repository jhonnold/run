import { useEffect, useState } from "react";
import type { ReactElement } from "react";
import { Link } from "react-router";

import type { Activity, DistanceUnit, Weekday } from "../api";
import { formatDate, formatDuration, formatPace, metersPer } from "../format";
import type {
  DistanceTotal,
  Effort,
  EffortDistance,
  EffortRecords,
  Records,
  RecordsClient,
} from "../recordsApi";
import { useSettings } from "../settings";

const DISTANCE_NAMES: Record<EffortDistance, string> = {
  quarter_mile: "¼ mi",
  half_mile: "½ mi",
  mile: "1 mi",
  two_miles: "2 mi",
  "5k": "5K",
  "8k": "8K",
  "10k": "10K",
  "15k": "15K",
  half_marathon: "Half marathon",
  marathon: "Marathon",
};

const MONTH = new Intl.DateTimeFormat("en-US", {
  month: "long",
  year: "numeric",
  timeZone: "UTC",
});

type Period = "weeks" | "months" | "years";
type Longest = "distance" | "duration";

type State =
  | { kind: "loading" }
  | { kind: "ready"; records: Records }
  | { kind: "error"; message: string };

function messageOf(failure: unknown): string {
  return failure instanceof Error ? failure.message : "Records failed.";
}

function day(activity: Activity): string {
  return formatDate(activity.startedAt.slice(0, 10));
}

function inUnit(meters: number, unit: DistanceUnit): string {
  return (meters / metersPer(unit)).toLocaleString("en-US", {
    minimumFractionDigits: 1,
    maximumFractionDigits: 1,
  });
}

function periodName(period: Period, startsOn: string): string {
  if (period === "years") return startsOn.slice(0, 4);
  if (period === "months") {
    return MONTH.format(new Date(`${startsOn}T00:00:00Z`));
  }
  return `Week of ${formatDate(startsOn)}`;
}

function RunLink({ activity }: { activity: Activity }): ReactElement {
  return (
    <Link
      className="records__run"
      to={`/activities/${String(activity.garminId)}`}
    >
      {activity.name}
    </Link>
  );
}

function Switch<T extends string>({
  label,
  options,
  value,
  onChange,
}: {
  label: string;
  options: [T, string][];
  value: T;
  onChange: (value: T) => void;
}): ReactElement {
  return (
    <div role="group" aria-label={label} className="range records__switch">
      {options.map(([option, name]) => (
        <button
          key={option}
          type="button"
          className="range__button"
          aria-pressed={option === value}
          onClick={() => {
            onChange(option);
          }}
        >
          {name}
        </button>
      ))}
    </div>
  );
}

function BestEfforts({
  records,
  unit,
  onExclude,
  onRestore,
}: {
  records: Records;
  unit: DistanceUnit;
  onExclude: (effort: Effort, distance: EffortDistance) => void;
  onRestore: (effort: Effort, distance: EffortDistance) => void;
}): ReactElement {
  const [picked, setPicked] = useState<EffortDistance>("5k");
  const current: EffortRecords | undefined = records.efforts.find(
    (e) => e.distance === picked,
  );
  const name = DISTANCE_NAMES[picked];
  const longestM = records.longestByDistance[0]?.distanceM ?? null;
  const pace = (effort: Effort): string =>
    `${formatPace(effort.elapsedS, current?.distanceM ?? 1, unit)} /${unit}`;
  return (
    <section aria-labelledby="records-efforts" className="card records__card">
      <div className="section-head section-head--inset">
        <h2 id="records-efforts" className="label">
          Best efforts · top 10
        </h2>
        <span className="muted">
          The fastest stretch of each run. Elapsed time, so pauses count.
        </span>
      </div>
      <div role="group" aria-label="Distance" className="records__distances">
        {records.efforts.map((e) => (
          <button
            key={e.distance}
            type="button"
            className="records__distance"
            aria-pressed={e.distance === picked}
            onClick={() => {
              setPicked(e.distance);
            }}
          >
            <span className="records__distance-name">
              {DISTANCE_NAMES[e.distance]}
            </span>
            <span className="records__distance-best">
              {e.top[0] === undefined
                ? "None yet"
                : formatDuration(e.top[0].elapsedS)}
            </span>
          </button>
        ))}
      </div>
      {current !== undefined && current.top.length > 0 ? (
        <ol aria-label={`Best efforts, ${name}`} className="records__list">
          {current.top.map((effort, index) => (
            <li key={effort.activity.garminId} className="records__effort">
              <span className="records__rank">{index + 1}</span>
              <span className="records__time">
                {formatDuration(effort.elapsedS)}
              </span>
              <span className="records__pace">{pace(effort)}</span>
              <span className="records__date">{day(effort.activity)}</span>
              <RunLink activity={effort.activity} />
              <button
                type="button"
                className="records__action"
                aria-label={`Exclude ${formatDuration(effort.elapsedS)} from ${day(effort.activity)}`}
                onClick={() => {
                  onExclude(effort, picked);
                }}
              >
                Exclude
              </button>
            </li>
          ))}
        </ol>
      ) : (
        <div className="records__empty">
          <span className="records__empty-title">
            No {name.toLowerCase()} yet
          </span>
          <span className="muted">
            A best effort needs a run of at least{" "}
            {inUnit(current?.distanceM ?? 0, unit)} {unit}.
            {longestM !== null &&
              ` Your longest run is ${inUnit(longestM, unit)} ${unit}.`}
          </span>
        </div>
      )}
      <details className="records__excluded">
        <summary>Excluded ({current?.excluded.length ?? 0})</summary>
        {current?.excluded.length ? (
          <ul aria-label={`Excluded, ${name}`}>
            {current.excluded.map((effort) => (
              <li key={effort.activity.garminId} className="records__effort">
                <s className="records__time">
                  {formatDuration(effort.elapsedS)}
                </s>
                <span className="records__pace">{pace(effort)}</span>
                <span className="records__date">{day(effort.activity)}</span>
                <RunLink activity={effort.activity} />
                <button
                  type="button"
                  className="records__action"
                  aria-label={`Restore ${formatDuration(effort.elapsedS)} from ${day(effort.activity)}`}
                  onClick={() => {
                    onRestore(effort, picked);
                  }}
                >
                  Restore
                </button>
              </li>
            ))}
          </ul>
        ) : (
          <p className="muted">Nothing excluded for {name}.</p>
        )}
      </details>
    </section>
  );
}

function LongestRuns({
  records,
  unit,
}: {
  records: Records;
  unit: DistanceUnit;
}): ReactElement {
  const [shown, setShown] = useState<Longest>("distance");
  const lists: [Longest, string, Activity[]][] = [
    ["distance", "Longest runs · by distance", records.longestByDistance],
    ["duration", "Longest runs · by duration", records.longestByDuration],
  ];
  return (
    <div className="records__pair">
      <Switch
        label="Sort by"
        options={[
          ["distance", "Distance"],
          ["duration", "Duration"],
        ]}
        value={shown}
        onChange={setShown}
      />
      {lists.map(([kind, title, runs]) => (
        <section
          key={kind}
          aria-label={title}
          className={`card records__card${kind === shown ? "" : " records--off"}`}
        >
          <h2 className="label">{title}</h2>
          <ol className="records__list">
            {runs.map((run, index) => {
              const distance = `${inUnit(run.distanceM ?? 0, unit)} ${unit}`;
              const time = formatDuration(run.durationS);
              return (
                <li key={run.garminId} className="records__long">
                  <span className="records__rank">{index + 1}</span>
                  <span className="records__time">
                    {kind === "distance" ? distance : time}
                  </span>
                  <span className="records__pace">
                    {kind === "distance" ? time : distance}
                  </span>
                  <span className="records__date">{day(run)}</span>
                  <RunLink activity={run} />
                </li>
              );
            })}
          </ol>
        </section>
      ))}
    </div>
  );
}

function MostDistance({
  records,
  unit,
}: {
  records: Records;
  unit: DistanceUnit;
}): ReactElement {
  const [shown, setShown] = useState<Period>("weeks");
  const periods: [Period, string, DistanceTotal[]][] = [
    ["weeks", "Weeks", records.weeks],
    ["months", "Months", records.months],
    ["years", "Years", records.years],
  ];
  return (
    <section aria-labelledby="records-most" className="card records__card">
      <div className="section-head section-head--inset">
        <h2 id="records-most" className="label">
          Most distance · top 10
        </h2>
        <span className="muted">
          Calendar weeks, months and years · {unit === "mi" ? "miles" : "km"}
        </span>
      </div>
      <Switch
        label="Period"
        options={periods.map(([period, title]) => [period, title])}
        value={shown}
        onChange={setShown}
      />
      <div className="records__periods">
        {periods.map(([period, title, totals]) => {
          const most = totals[0]?.distanceM ?? 1;
          return (
            <section
              key={period}
              aria-label={title}
              className={period === shown ? undefined : "records--off"}
            >
              <h3 className="records__period">{title}</h3>
              <ol className="records__list">
                {totals.map((t, index) => (
                  <li key={t.startsOn} className="records__total">
                    <span className="records__rank">{index + 1}</span>
                    <span>{periodName(period, t.startsOn)}</span>
                    <span className="records__time">
                      {inUnit(t.distanceM, unit)}
                    </span>
                    <span className="records__bar" aria-hidden="true">
                      <span
                        style={{
                          width: `${String(Math.round((t.distanceM / most) * 100))}%`,
                        }}
                      />
                    </span>
                  </li>
                ))}
              </ol>
            </section>
          );
        })}
      </div>
    </section>
  );
}

/** The best efforts over standard distances, the longest runs and the most distance per period. */
export function RecordsPage({
  client,
}: {
  client: RecordsClient;
}): ReactElement {
  const [state, setState] = useState<State>({ kind: "loading" });
  const [failure, setFailure] = useState<string | null>(null);
  const [weekStart, setWeekStart] = useState<Weekday | null>(null);
  const { units, client: settings } = useSettings();

  useEffect(() => {
    let active = true;
    settings.getWeekStart().then(
      (day) => {
        if (active) setWeekStart(day);
      },
      () => {
        // The note only names the day; the records still show.
      },
    );
    return () => {
      active = false;
    };
  }, [settings]);

  useEffect(() => {
    let active = true;
    client.get().then(
      (records) => {
        if (active) setState({ kind: "ready", records });
      },
      (error: unknown) => {
        if (active) setState({ kind: "error", message: messageOf(error) });
      },
    );
    return () => {
      active = false;
    };
  }, [client]);

  const change = (call: Promise<Records>): void => {
    setFailure(null);
    call.then(
      (records) => {
        setState({ kind: "ready", records });
      },
      (error: unknown) => {
        setFailure(messageOf(error));
      },
    );
  };

  return (
    <div className="records">
      <header className="page-header">
        <div>
          {state.kind === "ready" && (
            <p className="label">{state.records.runs} runs</p>
          )}
          <h1 className="page-title">Records</h1>
        </div>
        {weekStart !== null && (
          <span className="muted">
            Weeks begin on {weekStart[0]?.toUpperCase()}
            {weekStart.slice(1)} ·{" "}
            <Link to="/settings">change in Settings</Link>
          </span>
        )}
      </header>
      {state.kind === "loading" && <p className="muted">Loading…</p>}
      {state.kind === "error" && (
        <p role="alert" className="banner banner--warn">
          {state.message}
        </p>
      )}
      {failure !== null && (
        <p role="alert" className="banner banner--warn">
          {failure}
        </p>
      )}
      {state.kind === "ready" && (
        <>
          {state.records.scannedRuns < state.records.runs && (
            <div role="status" className="card records__progress">
              <strong>
                Records from {state.records.scannedRuns} of {state.records.runs}{" "}
                runs.
              </strong>
              <span className="records__bar" aria-hidden="true">
                <span
                  style={{
                    width: `${String(Math.round((state.records.scannedRuns / state.records.runs) * 100))}%`,
                  }}
                />
              </span>
              <span className="muted">
                Older runs are still loading from Garmin. Records may change
                until it finishes.
              </span>
            </div>
          )}
          <BestEfforts
            records={state.records}
            unit={units.distance}
            onExclude={(effort, distance) => {
              change(client.exclude(effort.activity.garminId, distance));
            }}
            onRestore={(effort, distance) => {
              change(client.restore(effort.activity.garminId, distance));
            }}
          />
          <LongestRuns records={state.records} unit={units.distance} />
          <MostDistance records={state.records} unit={units.distance} />
        </>
      )}
    </div>
  );
}
