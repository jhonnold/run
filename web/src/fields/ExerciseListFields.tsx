import type { ReactElement } from "react";

import type { ExerciseChoice, ExerciseGroup } from "../api";

const GROUP_NAMES: Record<ExerciseGroup, string> = {
  legs: "Legs",
  core: "Core",
  upper: "Upper",
};

/** What an exercise needs, as "Bench, Dumbbells or Kettlebell", or "No gear". */
export function formatNeeds(needs: string[][]): string {
  if (needs.length === 0) return "No gear";
  return needs.map((options) => options.join(" or ")).join(", ");
}

interface ExerciseListFieldsProps {
  exercises: ExerciseChoice[];
  onToggle: (key: string, approved: boolean) => void;
  /** Show what each exercise needs. */
  showNeeds?: boolean;
}

/** A row for each suggested exercise: a checkbox to approve it, its name and its group. */
export function ExerciseListFields({
  exercises,
  onToggle,
  showNeeds = false,
}: ExerciseListFieldsProps): ReactElement {
  return (
    <ul className="exercises" aria-label="Exercises">
      {exercises.map((exercise) => (
        <li
          key={exercise.key}
          className={
            exercise.approved ? "exercise" : "exercise exercise--removed"
          }
        >
          <label>
            <input
              type="checkbox"
              checked={exercise.approved}
              onChange={() => {
                onToggle(exercise.key, !exercise.approved);
              }}
            />
            {exercise.name}
          </label>
          <span
            className={`exercise__group exercise__group--${exercise.group}`}
          >
            {GROUP_NAMES[exercise.group]}
          </span>
          {showNeeds && (
            <span className="exercise__needs">
              {formatNeeds(exercise.needs)}
            </span>
          )}
        </li>
      ))}
    </ul>
  );
}
