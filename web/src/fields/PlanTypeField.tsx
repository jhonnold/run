import { useEffect, useId, useState } from "react";
import type { ReactElement } from "react";

import type { BuildsClient, PlanTypeChoice, PlanTypes } from "../api";
import { metersPer } from "../format";
import { useSettings } from "../settings";

interface PlanTypeFieldProps {
  builds: BuildsClient;
  /** The distance of the event in meters, or null before one is chosen. */
  distanceM: number | null;
  /** The ISO date of the event, or "" before one is chosen. */
  runOn: string;
  /** The key of the chosen plan type, or null for a plan from scratch. */
  value: string | null;
  onChange: (planType: string | null) => void;
  /** The weeks of the plan, for a change to an active plan; by default, from next Monday. */
  weeks?: number | undefined;
}

/** The share as a whole percentage, for example "47%". */
function percent(share: number): string {
  return `${String(Math.round(share * 100))}%`;
}

/** What the chosen plan type is, and what may keep the plan from following it. */
function PlanTypeNotes({
  choice,
  types,
}: {
  choice: PlanTypeChoice;
  types: PlanTypes;
}): ReactElement {
  const { units } = useSettings();
  const unit = units.distance;
  const text = (meters: number): string =>
    `${(meters / metersPer(unit)).toFixed(1)} ${unit}`;
  const hard =
    choice.hardSessions === 0
      ? "no hard sessions"
      : `up to ${String(choice.hardSessions)} hard session${choice.hardSessions === 1 ? "" : "s"} a week`;
  const warnings: string[] = [];
  // The estimate is rough, so only a clear shortfall warns.
  if (choice.reachableLongRunM < choice.longRunMaxM * 0.95) {
    warnings.push(
      `Your weekly template reaches a long run of about ${text(choice.reachableLongRunM)}, not ${text(choice.longRunMaxM)}. Raise the longest long run time, the long run share or the run days in Settings.`,
    );
  }
  if (types.baselineWeeklyM < choice.startM * 0.75) {
    warnings.push(
      `Week 1 of the published plan is ${text(choice.startM)}, and you run about ${text(types.baselineWeeklyM)} a week. The plan starts from your volume and may not reach the plan type's peak.`,
    );
  }
  return (
    <>
      <p className="dialog__note">
        {choice.weeks} weeks published. Longest long run{" "}
        {text(choice.longRunMaxM)}
        {choice.peakLongRuns > 1 ? ` ×${String(choice.peakLongRuns)}` : ""}, up
        to {percent(choice.longRunShareMax)} of its week; {hard};{" "}
        {choice.taperWeeks}-week taper; biggest week {text(choice.peakM)}.{" "}
        <a href={choice.source} target="_blank" rel="noreferrer">
          Source
        </a>
      </p>
      {warnings.map((warning) => (
        <div key={warning} role="alert" className="goal-warning">
          <p className="goal-warning__text">{warning}</p>
        </div>
      ))}
    </>
  );
}

/**
 * The published plan that a new event plan follows, for the event's distance. A plan type
 * needs enough weeks for its peak and taper; a plan from scratch has none.
 */
export function PlanTypeField({
  builds,
  distanceM,
  runOn,
  value,
  onChange,
  weeks,
}: PlanTypeFieldProps): ReactElement | null {
  const id = useId();
  // The answer for one distance and date: a new distance or date waits for its own answer.
  const key =
    distanceM === null || runOn === "" ? null : `${String(distanceM)} ${runOn}`;
  const [loaded, setLoaded] = useState<{
    key: string;
    types: PlanTypes | null;
    error: string | null;
  } | null>(null);
  const current = loaded !== null && loaded.key === key ? loaded : null;
  const types = current?.types ?? null;
  const error = current?.error ?? null;

  useEffect(() => {
    if (key === null || distanceM === null) return;
    let live = true;
    builds.planTypes(distanceM, runOn).then(
      (next) => {
        if (live) setLoaded({ key, types: next, error: null });
      },
      (failure: unknown) => {
        if (live)
          setLoaded({
            key,
            types: null,
            error:
              failure instanceof Error ? failure.message : "Unknown error.",
          });
      },
    );
    return () => {
      live = false;
    };
  }, [builds, key, distanceM, runOn]);

  const offered = types?.planTypes ?? [];
  const planWeeks = weeks ?? types?.weeks ?? 0;
  const choice = offered.find((t) => t.planType === value) ?? null;

  // A new distance or date can drop the chosen plan type.
  useEffect(() => {
    if (types === null || value === null) return;
    const kept = types.planTypes.find((t) => t.planType === value);
    if (kept === undefined || kept.minWeeks > planWeeks) onChange(null);
  }, [types, value, onChange, planWeeks]);

  if (error !== null) {
    return (
      <p role="alert" className="form-error">
        {error}
      </p>
    );
  }
  if (types === null || offered.length === 0) return null;
  return (
    <>
      <div className="field">
        <label htmlFor={`${id}-plan-type`}>Plan type</label>
        <select
          id={`${id}-plan-type`}
          className="input"
          value={value ?? ""}
          onChange={(change) => {
            onChange(change.target.value === "" ? null : change.target.value);
          }}
        >
          <option value="">None: Claude plans from scratch</option>
          {offered.map((t) => (
            <option
              key={t.planType}
              value={t.planType}
              disabled={t.minWeeks > planWeeks}
            >
              {t.name}
              {t.minWeeks > planWeeks
                ? ` (needs ${String(t.minWeeks)} weeks)`
                : ""}
            </option>
          ))}
        </select>
      </div>
      {choice !== null && <PlanTypeNotes choice={choice} types={types} />}
    </>
  );
}
