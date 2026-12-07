import { useState } from "react";
import type { ReactElement } from "react";

import type {
  BuildsClient,
  DistanceUnit,
  Plan,
  PlanBuild,
  SkeletonWeek,
  TuneUpRace,
  WeekChange,
} from "../api";
import {
  distanceName,
  formatDay,
  formatShortDate,
  metersPer,
  unitName,
} from "../format";
import { fromIsoDate, isoDate, weekDays, weekStart } from "../weeks";
import { runName } from "./DetailWindow";

/** The name of each phase. */
export const PHASES = {
  base: "Base",
  build: "Build",
  peak: "Peak",
  taper: "Taper",
};

function inUnit(meters: number, unit: DistanceUnit, digits: number): string {
  return (meters / metersPer(unit)).toFixed(digits);
}

/** A proposed week's volume before and after, whole, or with 1 decimal when whole reads the
 * same, so a change never reads "18→18". */
function volumes(change: WeekChange, unit: DistanceUnit): [string, string] {
  const digits =
    inUnit(change.volumeBeforeM, unit, 0) ===
    inUnit(change.volumeAfterM, unit, 0)
      ? 1
      : 0;
  return [
    inUnit(change.volumeBeforeM, unit, digits),
    inUnit(change.volumeAfterM, unit, digits),
  ];
}

interface SkeletonChartProps {
  plan: Plan;
  unit: DistanceUnit;
  /** The number of this week, if the plan holds it. */
  current?: number | undefined;
  /** The weeks that waiting proposals change, over the current ones. */
  proposed?: readonly WeekChange[] | undefined;
}

/** A bar per week with its long run. The current week, if any, is marked, and a week that a
 * proposal changes shows its proposed volume and long run. */
export function SkeletonChart({
  plan,
  unit,
  current,
  proposed = [],
}: SkeletonChartProps): ReactElement {
  const peak = Math.max(...plan.weeks.map((week) => week.volumeM));
  const top = plan.weeks.find((week) => week.volumeM === peak);
  const now =
    current === undefined ? "" : ` Week ${String(current)} is this week.`;
  // The backend lists only the weeks whose volume or long run changes. A later proposal of
  // the same week wins.
  const changes = new Map(proposed.map((w) => [w.number, w]));
  const proposals = [...changes.values()]
    .sort((a, b) => a.number - b.number)
    .map(
      (w) =>
        ` Week ${String(w.number)} has a proposal: ${volumes(w, unit).join(" to ")} ${unitName(unit)}, long run ${inUnit(w.longRunBeforeM, unit, 1)} to ${inUnit(w.longRunAfterM, unit, 1)}.`,
    )
    .join("");
  return (
    <section className="card skeleton" aria-label="Skeleton">
      <span className="label">Skeleton · weekly {unitName(unit)}</span>
      <div
        className="skeleton__bars"
        role="img"
        aria-label={`Weekly ${unitName(unit)} across ${String(plan.weeks.length)} weeks, peaking at ${inUnit(peak, unit, 0)} in week ${String(top?.number ?? 1)}.${now}${proposals}`}
      >
        {plan.weeks.map((week) => {
          const change = changes.get(week.number);
          const volume = change?.volumeAfterM ?? week.volumeM;
          const longRun = change?.longRunAfterM ?? week.longRunM;
          return (
            <div
              key={week.number}
              className={[
                "skeleton__col",
                week.number === current ? " skeleton__col--current" : "",
                change === undefined ? "" : " skeleton__col--proposed",
              ].join("")}
            >
              <span>
                {change === undefined
                  ? inUnit(week.volumeM, unit, 0)
                  : volumes(change, unit).join("→")}
              </span>
              <div className="skeleton__track">
                <div
                  className={`skeleton__bar phase--${week.phase}`}
                  style={{ height: `${String((volume / peak) * 100)}%` }}
                >
                  <span
                    className="skeleton__long"
                    style={{
                      bottom: `${String((longRun / volume) * 100)}%`,
                    }}
                  />
                </div>
              </div>
              <span>{week.number}</span>
            </div>
          );
        })}
      </div>
      {changes.size > 0 && (
        <p className="skeleton__legend" aria-hidden="true">
          <span className="skeleton__swatch" /> Proposal
        </p>
      )}
    </section>
  );
}

/** The path of the flag of a week with a tune-up race. */
const FLAG = "M1 12V1h7l-2 3 2 3H1";

interface SkeletonProps {
  plan: Plan;
  unit: DistanceUnit;
  /** Today's ISO date: its week is marked, and picked first. */
  today: string;
  /** The weeks that waiting proposals change, over the current ones. */
  proposed?: readonly WeekChange[] | undefined;
  builds: BuildsClient;
  /**
   * The runner can remove a tune-up race: the plan is the active event plan, and nothing is
   * pending. A race in a week that has started stays.
   */
  editable: boolean;
  onStarted: (build: PlanBuild) => void;
}

/**
 * The week-level outline: a bar per week in the color of its phase, with its long run and a flag
 * for a tune-up race. A week picked shows its phase, volume, long run, key sessions and tune-up
 * races, and a tune-up race can be removed there.
 */
export function Skeleton({
  plan,
  unit,
  today,
  proposed = [],
  builds,
  editable,
  onStarted,
}: SkeletonProps): ReactElement {
  const current = plan.weeks.find((week) => {
    const days = weekDays(week.startsOn);
    return (
      days[0] !== undefined && days[0] <= today && today <= (days.at(-1) ?? "")
    );
  });
  const [picked, setPicked] = useState(current?.number ?? 1);
  const peak = Math.max(...plan.weeks.map((week) => week.volumeM));
  const top = plan.weeks.find((week) => week.volumeM === peak);
  // A later proposal of the same week wins.
  const changes = new Map(proposed.map((w) => [w.number, w]));
  const racesIn = (week: SkeletonWeek) => {
    const days = weekDays(week.startsOn);
    return plan.sessions.filter(
      (s) => s.runType === "race" && days.includes(s.on),
    );
  };
  const week = plan.weeks.find((w) => w.number === picked) ?? plan.weeks[0];
  return (
    <section className="card skeleton" aria-label="Skeleton">
      <div className="zones__head">
        <span className="label">
          Skeleton · weekly {unitName(unit)} and long run · pick a week
        </span>
        {changes.size > 0 && (
          <p className="skeleton__legend" aria-hidden="true">
            <span className="skeleton__swatch" /> Proposal
          </p>
        )}
      </div>
      <div className="skeleton__pick">
        <div
          className="skeleton__bars"
          role="group"
          aria-label={`Weekly ${unitName(unit)} across ${String(plan.weeks.length)} weeks, peaking at ${inUnit(peak, unit, 0)} in week ${String(top?.number ?? 1)}. Pick a week to see its numbers.`}
        >
          {plan.weeks.map((w) => {
            const change = changes.get(w.number);
            const volume = change?.volumeAfterM ?? w.volumeM;
            const longRun = change?.longRunAfterM ?? w.longRunM;
            return (
              <button
                key={w.number}
                type="button"
                aria-label={`Week ${String(w.number)}, ${PHASES[w.phase]}, ${inUnit(w.volumeM, unit, 0)} ${unitName(unit)}`}
                aria-pressed={w.number === picked}
                className={[
                  "skeleton__col",
                  w === current ? " skeleton__col--current" : "",
                  change === undefined ? "" : " skeleton__col--proposed",
                ].join("")}
                onClick={() => {
                  setPicked(w.number);
                }}
              >
                <svg
                  className="skeleton__flag"
                  viewBox="0 0 10 12"
                  aria-hidden="true"
                >
                  {racesIn(w).length > 0 && <path d={FLAG} />}
                </svg>
                <span>
                  {change === undefined
                    ? inUnit(w.volumeM, unit, 0)
                    : volumes(change, unit).join("→")}
                </span>
                <span className="skeleton__track">
                  <span
                    className={`skeleton__bar phase--${w.phase}`}
                    style={{ height: `${String((volume / peak) * 100)}%` }}
                  >
                    <span
                      className="skeleton__long"
                      style={{ bottom: `${String((longRun / volume) * 100)}%` }}
                    />
                  </span>
                </span>
                <span>{w.number}</span>
              </button>
            );
          })}
        </div>
        {week !== undefined && (
          <Readout
            key={week.number}
            plan={plan}
            week={week}
            unit={unit}
            change={changes.get(week.number)}
            today={today}
            removableFrom={isoDate(weekStart(fromIsoDate(today), -1))}
            builds={builds}
            editable={editable}
            onStarted={onStarted}
          />
        )}
      </div>
    </section>
  );
}

interface ReadoutProps {
  plan: Plan;
  week: SkeletonWeek;
  unit: DistanceUnit;
  change: WeekChange | undefined;
  today: string;
  /** The Monday after this week: a tune-up race from it on can be removed. */
  removableFrom: string;
  builds: BuildsClient;
  editable: boolean;
  onStarted: (build: PlanBuild) => void;
}

/** The numbers of the week picked, its key sessions and its tune-up races. */
function Readout({
  plan,
  week,
  unit,
  change,
  today,
  removableFrom,
  builds,
  editable,
  onStarted,
}: ReadoutProps): ReactElement {
  const days = weekDays(week.startsOn);
  const tuneUps = plan.event?.tuneUps ?? [];
  const races = tuneUps.filter((race) => days.includes(race.runOn));
  const [asking, setAsking] = useState<TuneUpRace | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const key = plan.sessions.filter(
    (s) => days.includes(s.on) && s.runType !== "easy" && s.runType !== "race",
  );
  const last = week.number === plan.weeks.length;

  function remove(race: TuneUpRace): void {
    setBusy(true);
    setError(null);
    builds.saveTuneUps(tuneUps.filter((item) => item !== race)).then(
      (build) => {
        setBusy(false);
        setAsking(null);
        onStarted(build);
      },
      (failure: unknown) => {
        setBusy(false);
        setError(failure instanceof Error ? failure.message : "Unknown error.");
      },
    );
  }

  const note =
    change !== undefined
      ? `Proposal waits for approval: ${volumes(change, unit).join(" → ")} ${unit}, long run ${inUnit(change.longRunBeforeM, unit, 1)} → ${inUnit(change.longRunAfterM, unit, 1)} ${unit}.`
      : last && plan.event !== null
        ? `Event week. ${plan.event.name}, ${formatDay(plan.event.runOn)}.`
        : (days.at(-1) ?? "") < today
          ? "Done."
          : week.number <= plan.detailThrough
            ? "In the detail window."
            : "Skeleton week: miles and long run only. Sessions are written when it enters the detail window.";
  return (
    <section
      className="skeleton__readout"
      aria-label="Week picked"
      aria-live="polite"
    >
      <span className="label">
        Week {week.number} · {formatShortDate(week.startsOn)} –{" "}
        {formatShortDate(days.at(-1) ?? week.startsOn)}
      </span>
      <b className={`skeleton__phase phase--${week.phase}`}>
        {PHASES[week.phase]}
      </b>
      <dl className="skeleton__numbers">
        <div>
          <dt>Volume</dt>
          <dd>
            {inUnit(week.volumeM, unit, 0)} {unit}
          </dd>
        </div>
        <div>
          <dt>Long run</dt>
          <dd>
            {inUnit(week.longRunM, unit, 1)} {unit}
          </dd>
        </div>
      </dl>
      {key.length > 0 && (
        <ul className="skeleton__key">
          {key.map((s) => (
            <li key={`${s.on}-${s.runType}`}>
              {`${formatShortDate(s.on)} · ${runName(s)} · ${(s.distanceM / metersPer(unit)).toFixed(1)} ${unit}`}
            </li>
          ))}
        </ul>
      )}
      <p className="skeleton__note">{note}</p>
      {races.length > 0 && (
        <ul className="tune-ups">
          {races.map((race) => (
            <li key={race.runOn} className="row">
              <span className="row__text">
                {`Tune-up: ${race.name} · ${distanceName(race.distanceM, unit)} · ${formatDay(race.runOn).replace(",", "")} · fixed session`}
              </span>
              {editable && race.runOn >= removableFrom && (
                <span className="row__actions">
                  {asking === race ? (
                    <>
                      <button
                        type="button"
                        className="button"
                        disabled={busy}
                        onClick={() => {
                          setAsking(null);
                        }}
                      >
                        Keep
                      </button>
                      <button
                        type="button"
                        className="button button--primary"
                        disabled={busy}
                        onClick={() => {
                          remove(race);
                        }}
                      >
                        Remove and rebuild
                      </button>
                    </>
                  ) : (
                    <button
                      type="button"
                      className="button"
                      disabled={busy}
                      onClick={() => {
                        setAsking(race);
                        setError(null);
                      }}
                    >
                      Remove
                    </button>
                  )}
                </span>
              )}
            </li>
          ))}
        </ul>
      )}
      {error !== null && (
        <p role="alert" className="form-error plan-error">
          {error}
        </p>
      )}
    </section>
  );
}
