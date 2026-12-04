import type { ReactElement } from "react";

import type { LiftExercise, LiftingSession, WeightUnit } from "../api";
import { formatLoad, formatShortDate } from "../format";

/** The groups and minutes of a lifting session, for example "legs + core · 40 min". */
export function liftSummary(lift: LiftingSession): string {
  return `${lift.groups.join(" + ")} · ${String(Math.round(lift.minutes))} min`;
}

function setsText(exercise: LiftExercise): string {
  const reps = exercise.timed
    ? `${String(exercise.reps)} s`
    : String(exercise.reps);
  return `${String(exercise.sets)} × ${reps}`;
}

interface LiftingCardProps {
  lift: LiftingSession;
  unit: WeightUnit;
}

/** One lifting session: its exercises in order, with sets, repetitions and loads. */
export function LiftingCard({ lift, unit }: LiftingCardProps): ReactElement {
  return (
    <section className="card zones" aria-label="Lifting session">
      <div>
        <span className="label">{formatShortDate(lift.on)} · Lifting</span>
        <h2 className="lift__title">
          {lift.description || "Lifting"} · {liftSummary(lift)}
        </h2>
      </div>
      <ul className="zones__list">
        {lift.exercises.map((exercise, index) => (
          <li key={index} className="lift__exercise">
            <span>{exercise.name}</span>
            <b>{setsText(exercise)}</b>
            <span className="muted">{formatLoad(exercise.loadKg, unit)}</span>
          </li>
        ))}
      </ul>
    </section>
  );
}
