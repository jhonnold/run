import { useId } from "react";
import type { ReactElement } from "react";

import type { GoalEvent } from "../api";
import { RESULT_DISTANCES, formatPace, parseDuration } from "../format";
import { useSettings } from "../settings";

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

/** The goal event of a draft, or null while a field is empty or not valid. */
export function toGoalEvent(draft: EventDraft): GoalEvent | null {
  const chosen = EVENT_DISTANCES.find(([name]) => name === draft.distance);
  const goalS = parseDuration(draft.goal);
  const name = draft.name.trim();
  if (name === "" || chosen === undefined || draft.runOn === "") return null;
  return goalS === null
    ? null
    : { name, distanceM: chosen[1], runOn: draft.runOn, goalS };
}

interface EventFieldsProps {
  value: EventDraft;
  onChange: (draft: EventDraft) => void;
}

/** The name, distance, date and goal time of a goal event. */
export function EventFields({
  value,
  onChange,
}: EventFieldsProps): ReactElement {
  const id = useId();
  const { units } = useSettings();
  const event = toGoalEvent(value);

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
      </div>
      <p className="hint">
        {event === null
          ? "Enter the goal time as h:mm:ss."
          : `Goal pace ${formatPace(event.goalS, event.distanceM, units.distance)} /${units.distance}`}
      </p>
    </>
  );
}
