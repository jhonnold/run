import { useId } from "react";
import type { ReactElement } from "react";

import type {
  DistanceUnit,
  HeartRateTarget,
  PaceZones,
  RunSession,
  RunStep,
} from "../api";
import { metersPer } from "../format";
import { HeartRateChip } from "./HeartRateZone";
import { ZONE_LABELS, ZoneCode, formatZone } from "./PaceZone";

/** The word of a step: Warm-up, Cool-down, or the zone's name for a work step. */
function stepWord(step: RunStep): string {
  if (step.kind === "warmup") return "Warm-up";
  if (step.kind === "cooldown") return "Cool-down";
  return ZONE_LABELS[step.paceZone][1];
}

/** A step distance with two decimals less a trailing zero: "1.0 mi", "0.25 mi", "0.8 km". */
export function stepDistance(meters: number, unit: DistanceUnit): string {
  const fixed = (meters / metersPer(unit)).toFixed(2);
  return `${fixed.endsWith("0") ? fixed.slice(0, -1) : fixed} ${unit}`;
}

interface StepRow {
  /** "1.0 mi", or "6 × 0.5 mi" for a repeated step. */
  size: string;
  word: string;
  step: RunStep;
  /** The pace range of the step's zone now, "8:04–8:27 /mi", or null with no zones. */
  range: string | null;
  /** "0.25 mi easy between" for a repeated step with a recovery, else null. */
  between: string | null;
  /** The heart rate zones of the step's zone, or null with none. */
  heartRate: HeartRateTarget | null;
}

function rows(
  session: Pick<RunSession, "steps">,
  zones: PaceZones | null,
  unit: DistanceUnit,
): StepRow[] {
  return session.steps.map((step) => {
    const zone = zones?.zones.find((item) => item.name === step.paceZone);
    const one = stepDistance(step.distanceM, unit);
    const repeated = step.reps > 1;
    return {
      size: repeated ? `${String(step.reps)} × ${one}` : one,
      word: stepWord(step),
      step,
      range: zone === undefined ? null : `${formatZone(zone, unit)} /${unit}`,
      heartRate: zone?.heartRate ?? null,
      between:
        repeated && step.recoveryM > 0
          ? `${stepDistance(step.recoveryM, unit)} easy between`
          : null,
    };
  });
}

/** "1.0 mi warm-up E, 1.5 mi threshold T, 0.5 mi cool-down E", for a screen reader. */
export function stepsText(session: RunSession, unit: DistanceUnit): string {
  return rows(session, null, unit)
    .map(
      (row) =>
        `${row.size} ${row.word.toLowerCase()} ${ZONE_LABELS[row.step.paceZone][0]}`,
    )
    .join(", ");
}

/**
 * The minutes of a run with steps, each step and the recoveries between its reps at the middle
 * of their zone now; null with no steps or no zones.
 */
export function stepsMinutes(
  session: RunSession,
  zones: PaceZones | null,
): number | null {
  if (session.steps.length === 0 || zones === null) return null;
  const middle = (name: RunStep["paceZone"]): number | null => {
    const zone = zones.zones.find((item) => item.name === name);
    return zone === undefined ? null : (zone.slowSPerKm + zone.fastSPerKm) / 2;
  };
  const easy = middle("easy");
  let seconds = 0;
  for (const step of session.steps) {
    const pace = middle(step.paceZone);
    if (pace === null || easy === null) return null;
    seconds += (step.reps * step.distanceM * pace) / 1000;
    seconds += ((step.reps - 1) * step.recoveryM * easy) / 1000;
  }
  return Math.round(seconds / 60);
}

/**
 * The steps of a hard session in its dialog: distance, kind, zone with its pace range, and the
 * heart rate zones of that zone.
 */
export function RunSteps({
  session,
  zones,
  unit,
}: {
  session: Pick<RunSession, "steps">;
  zones: PaceZones | null;
  unit: DistanceUnit;
}): ReactElement | null {
  const id = useId();
  if (session.steps.length === 0) return null;
  return (
    <section className="steps" aria-labelledby={id}>
      <h3 id={id} className="steps__head label">
        Steps
      </h3>
      <ol className="steps__list">
        {rows(session, zones, unit).map((row, index) => (
          <li key={index} className="steps__row">
            <span className="steps__dist">{row.size}</span>
            <span className="steps__kind">{row.word}</span>
            <span className="steps__zone">
              <ZoneCode name={row.step.paceZone} />
              {row.range !== null && (
                <span className="steps__range"> {row.range}</span>
              )}
            </span>
            <span className="steps__hr">
              {row.heartRate !== null && (
                <HeartRateChip target={row.heartRate} />
              )}
            </span>
            {row.between !== null && (
              <span className="steps__between">{row.between}</span>
            )}
          </li>
        ))}
      </ol>
    </section>
  );
}

/** The steps of today's hard session on the Today card: spans, since the card is a button. */
export function TodaySteps({
  session,
  zones,
  unit,
}: {
  session: RunSession;
  zones: PaceZones | null;
  unit: DistanceUnit;
}): ReactElement | null {
  if (session.steps.length === 0) return null;
  return (
    <span className="today-session__steps">
      {rows(session, zones, unit).map((row, index) => (
        <span key={index} className="today-session__step">
          <span>{row.size}</span>
          <span>{row.word}</span>
          <span>
            <span className="today-session__code">
              <ZoneCode name={row.step.paceZone} />
            </span>
            {row.range !== null && ` ${row.range}`}
          </span>
          {row.between !== null && (
            <span className="today-session__between">{row.between}</span>
          )}
        </span>
      ))}
    </span>
  );
}
