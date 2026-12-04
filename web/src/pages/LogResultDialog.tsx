import { useEffect, useId, useMemo, useState } from "react";
import type { ReactElement } from "react";

import type { PaceZones, PaceZonesClient, ResultEntry } from "../api";
import { RESULT_DISTANCES, parseDuration } from "../format";
import { useSettings } from "../settings";
import { Icon } from "../shell/Icon";
import { ZoneCode, formatZone } from "./PaceZone";

type Preview =
  | { entry: ResultEntry; zones: PaceZones }
  | { entry: ResultEntry; error: string };

function messageOf(error: unknown): string {
  return error instanceof Error ? error.message : "Unknown error.";
}

interface LogResultDialogProps {
  client: PaceZonesClient;
  /** The pace zones now, or null before the first result. */
  current: PaceZones | null;
  onClose: () => void;
  onSaved: (zones: PaceZones) => void;
}

/** Log a race or time trial, with the old and new pace zones before the save. */
export function LogResultDialog({
  client,
  current,
  onClose,
  onSaved,
}: LogResultDialogProps): ReactElement {
  const id = useId();
  const { units } = useSettings();
  const [distance, setDistance] = useState("");
  const [time, setTime] = useState("");
  const [runOn, setRunOn] = useState("");
  const [preview, setPreview] = useState<Preview | null>(null);
  const [saveError, setSaveError] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);

  const durationS = parseDuration(time);
  const entry = useMemo((): ResultEntry | null => {
    const chosen = RESULT_DISTANCES.find(([name]) => name === distance);
    if (chosen === undefined || durationS === null || runOn === "") {
      return null;
    }
    return { distanceM: chosen[1], durationS, runOn, name: chosen[0] };
  }, [distance, durationS, runOn]);

  useEffect(() => {
    if (entry === null) return;
    let active = true;
    client.preview(entry).then(
      (zones) => {
        if (active) setPreview({ entry, zones });
      },
      (error: unknown) => {
        if (active) setPreview({ entry, error: messageOf(error) });
      },
    );
    return () => {
      active = false;
    };
  }, [client, entry]);

  useEffect(() => {
    function closeOnEscape(event: KeyboardEvent): void {
      if (event.key === "Escape") onClose();
    }
    document.addEventListener("keydown", closeOnEscape);
    return () => {
      document.removeEventListener("keydown", closeOnEscape);
    };
  }, [onClose]);

  // A preview of an earlier entry does not count.
  const shown = preview !== null && preview.entry === entry ? preview : null;
  const next = shown !== null && "zones" in shown ? shown.zones : null;

  function save(): void {
    if (entry === null) return;
    setSaving(true);
    setSaveError(null);
    client.log(entry).then(onSaved, (error: unknown) => {
      setSaving(false);
      setSaveError(messageOf(error));
    });
  }

  return (
    <div className="dialog-backdrop">
      <div
        role="dialog"
        aria-modal="true"
        aria-labelledby={`${id}-title`}
        className="dialog"
      >
        <div className="dialog__head">
          <div>
            <p className="label">Pace zones</p>
            <h2 id={`${id}-title`} className="dialog__title">
              Log a race or time trial
            </h2>
          </div>
          <button
            type="button"
            className="icon-button"
            aria-label="Close"
            onClick={onClose}
            autoFocus
          >
            <Icon path="M6 6l12 12M18 6L6 18" size={20} />
          </button>
        </div>
        <div className="dialog__fields">
          <div className="field">
            <label htmlFor={`${id}-distance`}>Distance</label>
            <select
              id={`${id}-distance`}
              className="input"
              value={distance}
              onChange={(event) => {
                setDistance(event.target.value);
              }}
            >
              <option value="">Choose</option>
              {RESULT_DISTANCES.map(([name]) => (
                <option key={name}>{name}</option>
              ))}
            </select>
          </div>
          <div className="field">
            <label htmlFor={`${id}-time`}>Time</label>
            <input
              id={`${id}-time`}
              className="input"
              placeholder="44:10"
              value={time}
              onChange={(event) => {
                setTime(event.target.value);
              }}
            />
          </div>
          <div className="field">
            <label htmlFor={`${id}-date`}>Date</label>
            <input
              id={`${id}-date`}
              className="input"
              type="date"
              value={runOn}
              onChange={(event) => {
                setRunOn(event.target.value);
              }}
            />
          </div>
        </div>
        {shown !== null && "error" in shown && (
          <p role="alert" className="form-error">
            {shown.error}
          </p>
        )}
        {next !== null && (
          <section className="zones-preview" aria-label="New pace zones">
            <p className="label">
              New pace zones · per{" "}
              {units.distance === "mi" ? "mile" : "kilometer"}
            </p>
            <ul className="zones__list">
              {next.zones.map((zone, index) => {
                const old = current?.zones[index];
                return (
                  <li key={zone.name} className="zone">
                    <ZoneCode name={zone.name} />
                    <s className="muted">
                      {old === undefined ? "" : formatZone(old, units.distance)}
                    </s>
                    <b>{formatZone(zone, units.distance)}</b>
                  </li>
                );
              })}
            </ul>
          </section>
        )}
        {saveError !== null && (
          <p role="alert" className="form-error">
            {saveError}
          </p>
        )}
        <div className="dialog__actions">
          <button type="button" className="button" onClick={onClose}>
            Cancel
          </button>
          <button
            type="button"
            className="button button--primary"
            disabled={next === null || saving}
            onClick={save}
          >
            Update pace zones
          </button>
        </div>
      </div>
    </div>
  );
}
