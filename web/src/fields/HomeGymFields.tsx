import { useId, useState } from "react";
import type { ReactElement, SubmitEvent } from "react";

import type { HomeGym } from "../api";

interface HomeGymFieldsProps {
  value: HomeGym;
  onChange: (homeGym: HomeGym) => void;
}

/**
 * A checkbox for each item of gear in the catalog and each item that the runner added, then a
 * field to add gear. Unticking added gear takes it out of the list.
 */
export function HomeGymFields({
  value,
  onChange,
}: HomeGymFieldsProps): ReactElement {
  const id = useId();
  const [name, setName] = useState("");

  function toggle(key: string): void {
    const gear = value.gear.includes(key)
      ? value.gear.filter((each) => each !== key)
      : [...value.gear, key];
    onChange({ ...value, gear });
  }

  function add(event: SubmitEvent<HTMLFormElement>): void {
    event.preventDefault();
    const trimmed = name.trim();
    if (trimmed === "") return;
    const same = (other: string): boolean =>
      other.toLowerCase() === trimmed.toLowerCase();
    const listed = value.catalog.find((gear) => same(gear.name));
    if (listed !== undefined) {
      if (!value.gear.includes(listed.key)) toggle(listed.key);
    } else if (!value.customGear.some(same)) {
      onChange({ ...value, customGear: [...value.customGear, trimmed] });
    }
    setName("");
  }

  return (
    <>
      <div className="gear-grid">
        {value.catalog.map((gear) => (
          <label
            key={gear.key}
            className={value.gear.includes(gear.key) ? "gear gear--on" : "gear"}
          >
            <input
              type="checkbox"
              checked={value.gear.includes(gear.key)}
              onChange={() => {
                toggle(gear.key);
              }}
            />
            {gear.name}
          </label>
        ))}
        {value.customGear.map((custom) => (
          <label key={custom} className="gear gear--on">
            <input
              type="checkbox"
              checked
              onChange={() => {
                onChange({
                  ...value,
                  customGear: value.customGear.filter(
                    (each) => each !== custom,
                  ),
                });
              }}
            />
            {custom}
          </label>
        ))}
      </div>
      <form className="gear-add" onSubmit={add}>
        <div className="field">
          <label htmlFor={`${id}-name`}>Add equipment</label>
          <input
            id={`${id}-name`}
            className="input"
            maxLength={60}
            value={name}
            onChange={(event) => {
              setName(event.target.value);
            }}
          />
        </div>
        <button type="submit" className="button button--dashed">
          Add
        </button>
      </form>
    </>
  );
}
