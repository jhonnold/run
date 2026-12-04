import { useId } from "react";
import type { ReactElement } from "react";

import type { GoalEvent, Prediction, TuneUpRace } from "../api";
import {
  RESULT_DISTANCES,
  formatDuration,
  formatPace,
  parseDuration,
} from "../format";
import { useSettings } from "../settings";
import { GoalWarning } from "./GoalWarning";

/** The text of each field of the event form. */
export interface EventDraft {
  name: string;
  /** The name of a distance, for example "Half marathon". */
  distance: string;
  runOn: string;
  goal: string;
}

export const EMPTY_EVENT: EventDraft = {
  name: "",
  distance: "",
  runOn: "",
  goal: "",
};

/** A goal event is 5K or longer. */
const EVENT_DISTANCES = RESULT_DISTANCES.filter(([, meters]) => meters >= 5000);

/** The distance of a draft in meters, or null before one is chosen. */
export function distanceOf(draft: EventDraft): number | null {
  const chosen = EVENT_DISTANCES.find(([name]) => name === draft.distance);
  return chosen === undefined ? null : chosen[1];
}

/** The goal event of a draft, or null while a field is empty or not valid. */
export function toGoalEvent(draft: EventDraft): GoalEvent | null {
  const distanceM = distanceOf(draft);
  const goalS = parseDuration(draft.goal);
  const name = draft.name.trim();
  if (name === "" || distanceM === null || draft.runOn === "") return null;
  return goalS === null ? null : { name, distanceM, runOn: draft.runOn, goalS };
}

/** The draft of a goal event, to change it: its distance by name, and its goal as h:mm:ss. */
export function toDraft(event: GoalEvent): EventDraft {
  const named = EVENT_DISTANCES.find(
    ([, meters]) => Math.abs(meters - event.distanceM) <= 1,
  );
  return {
    name: event.name,
    distance: named?.[0] ?? "",
    runOn: event.runOn,
    goal: formatDuration(event.goalS),
  };
}

/** The tune-up race of a draft, which has no goal, or null while a field is empty. */
export function toTuneUpRace(draft: EventDraft): TuneUpRace | null {
  const distanceM = distanceOf(draft);
  const name = draft.name.trim();
  if (name === "" || distanceM === null || draft.runOn === "") return null;
  return { name, distanceM, runOn: draft.runOn };
}

/** Whether the goal of the event is faster than the predicted range. A slower goal is safe. */
export function goalTooFast(
  event: GoalEvent | null,
  prediction: Prediction | null,
): boolean {
  return (
    event !== null && prediction !== null && event.goalS < prediction.fastS
  );
}

interface EventFieldsProps {
  value: EventDraft;
  onChange: (draft: EventDraft) => void;
  /** The predicted range for the distance of the draft, if any. */
  prediction: Prediction | null;
  /** Keep a goal faster than the predicted range and start the plan build. */
  onKeep: () => void;
  /** A plan build is starting. */
  busy: boolean;
  /** Ask for a goal time; a tune-up race has none. */
  withGoal?: boolean;
}

/** The name, distance, date and goal time of a goal event. */
export function EventFields({
  value,
  onChange,
  prediction,
  onKeep,
  busy,
  withGoal = true,
}: EventFieldsProps): ReactElement {
  const id = useId();
  const { units } = useSettings();
  const event = toGoalEvent(value);
  const distanceM = distanceOf(value);
  const goalS = parseDuration(value.goal);

  function edit(key: keyof EventDraft) {
    return (change: { target: { value: string } }): void => {
      onChange({ ...value, [key]: change.target.value });
    };
  }

  return (
    <>
      <div className="field">
        <label htmlFor={`${id}-name`}>Name</label>
        <input
          id={`${id}-name`}
          className="input"
          maxLength={60}
          placeholder="Spring Half Marathon"
          value={value.name}
          onChange={edit("name")}
        />
      </div>
      <div className="dialog__fields">
        <div className="field">
          <label htmlFor={`${id}-distance`}>Distance</label>
          <select
            id={`${id}-distance`}
            className="input"
            value={value.distance}
            onChange={edit("distance")}
          >
            <option value="">Choose</option>
            {EVENT_DISTANCES.map(([name]) => (
              <option key={name}>{name}</option>
            ))}
          </select>
        </div>
        <div className="field">
          <label htmlFor={`${id}-date`}>Date</label>
          <input
            id={`${id}-date`}
            className="input"
            type="date"
            value={value.runOn}
            onChange={edit("runOn")}
          />
        </div>
        {withGoal && (
          <div className="field">
            <label htmlFor={`${id}-goal`}>Goal time</label>
            <input
              id={`${id}-goal`}
              className="input"
              placeholder="1:39:00"
              value={value.goal}
              onChange={edit("goal")}
            />
          </div>
        )}
      </div>
      {withGoal && (
        <p className="hint">
          {goalS === null
            ? "Enter the goal time as h:mm:ss or mm:ss."
            : distanceM !== null &&
              `Goal pace ${formatPace(goalS, distanceM, units.distance)} /${units.distance}`}
        </p>
      )}
      {event !== null &&
        prediction !== null &&
        goalTooFast(event, prediction) && (
          <GoalWarning
            prediction={prediction}
            goalS={event.goalS}
            onUse={() => {
              onChange({ ...value, goal: formatDuration(prediction.goalS) });
            }}
            onKeep={onKeep}
            busy={busy}
          />
        )}
    </>
  );
}
