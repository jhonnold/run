import { useEffect, useId, useState } from "react";
import type { ReactElement } from "react";

import type {
  CarryOptions,
  CarryPreview,
  Disruption,
  DisruptionsClient,
  DistanceUnit,
  LostRun,
} from "../api";
import { formatDay, metersPer } from "../format";
import { useSettings } from "../settings";
import { sessionName } from "./ChangeLinkDialog";
import { Frame, useEscape } from "./DecisionDialogs";
import { RUN_TYPES, inUnit } from "./DetailWindow";
import { changeLine } from "./WaitingCard";

const NOTHING = (): void => undefined;

function messageOf(failure: unknown): string {
  return failure instanceof Error ? failure.message : "Unknown error.";
}

/** "Mon Dec 14". */
function day(on: string): string {
  return formatDay(on).replace(",", "");
}

/** "Long run 12.0 mi". */
export function lostRunText(run: LostRun, unit: DistanceUnit): string {
  return `${RUN_TYPES[run.runType][1]} ${inUnit(run.distanceM, unit)}`;
}

/** The lost run, by its day, and the easy run that it takes the place of. */
interface Pick {
  lostOn: string;
  sessionId: number;
}

/** The first easy run that can take the lost run of the day, or null with none. */
function firstPick(options: CarryOptions, lostOn: string): Pick | null {
  const option = options.runs.find((o) => o.run.on === lostOn);
  const id = option?.targets[0]?.id ?? null;
  return id === null ? null : { lostOn, sessionId: id };
}

interface CarryDialogProps {
  client: DisruptionsClient;
  disruption: Disruption;
  /** The last day that can take a run is this many days after the disruption. */
  carryDays: number;
  onClose: () => void;
  onCarried: () => void;
}

/** Carry one run that the disruption took over to an easy day just after it. It offers only the
 * days that can take the run, and shows the trade and its warnings before the runner confirms. */
export function CarryDialog({
  client,
  disruption,
  carryDays,
  onClose,
  onCarried,
}: CarryDialogProps): ReactElement {
  const name = useId();
  const unit = useSettings().units.distance;
  const [options, setOptions] = useState<CarryOptions | null>(null);
  const [pick, setPick] = useState<Pick | null>(null);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);
  // The preview of the pick as it is: the button carries only a run whose trade is shown. A
  // refused carry reads it again: the plan may have changed since.
  const [reads, setReads] = useState(0);
  const [shown, setShown] = useState<{
    pick: Pick;
    reads: number;
    preview: CarryPreview;
  } | null>(null);
  const preview =
    shown !== null && shown.pick === pick && shown.reads === reads
      ? shown.preview
      : null;
  // While the save runs, the dialog stays open to show a refusal.
  const close = saving ? NOTHING : onClose;
  useEscape(close);

  useEffect(() => {
    let active = true;
    client.carryOptions(disruption.id).then(
      (loaded) => {
        if (!active) return;
        setOptions(loaded);
        const first = loaded.runs.find((o) => o.targets.length > 0);
        setPick(first === undefined ? null : firstPick(loaded, first.run.on));
      },
      (failure: unknown) => {
        if (active) setError(messageOf(failure));
      },
    );
    return () => {
      active = false;
    };
  }, [client, disruption.id]);

  useEffect(() => {
    if (pick === null) return;
    let active = true;
    client.previewCarry(disruption.id, pick.lostOn, pick.sessionId).then(
      (loaded) => {
        if (active) setShown({ pick, reads, preview: loaded });
      },
      (failure: unknown) => {
        if (active) setError(messageOf(failure));
      },
    );
    return () => {
      active = false;
    };
  }, [client, disruption.id, pick, reads]);

  function choose(next: Pick | null): void {
    setPick(next);
    setError(null);
  }

  function carry({ lostOn, sessionId }: Pick): void {
    setSaving(true);
    setError(null);
    client
      .carry(disruption.id, lostOn, sessionId)
      .then(onCarried, (failure: unknown) => {
        setSaving(false);
        setError(messageOf(failure));
        setReads((n) => n + 1);
      });
  }

  const reason = options?.reason ?? null;
  const targets =
    options?.runs.find((o) => o.run.on === pick?.lostOn)?.targets ?? [];
  return (
    <Frame title="Carry a run over" close={close} label="Your change">
      <p className="muted">
        One run of {disruption.reason} can take the place of an easy run, 1 to{" "}
        {carryDays} days after the disruption.
      </p>
      {options === null && error === null && (
        <p className="muted">Loading the runs…</p>
      )}
      {reason !== null && <p>{reason}</p>}
      {options !== null && options.runs.length > 0 && (
        <fieldset className="dialog__runs" disabled={saving}>
          <legend>Run</legend>
          {options.runs.map(({ run, targets: days, reason: why }) => (
            <label key={run.on} className="run-pick">
              <input
                type="radio"
                name={`${name}-run`}
                disabled={days.length === 0}
                checked={pick?.lostOn === run.on}
                onChange={() => {
                  choose(firstPick(options, run.on));
                }}
              />
              <span>
                <b>{lostRunText(run, unit)}</b>
                <span className="run-pick__sub">
                  {day(run.on)}
                  {why !== null && ` · ${why}`}
                </span>
              </span>
            </label>
          ))}
        </fieldset>
      )}
      {pick !== null && (
        <fieldset className="dialog__runs" disabled={saving}>
          <legend>Day</legend>
          {targets.map((target) => (
            <label key={target.id} className="run-pick">
              <input
                type="radio"
                name={`${name}-day`}
                checked={pick.sessionId === target.id}
                onChange={() => {
                  if (target.id === null) return;
                  choose({ lostOn: pick.lostOn, sessionId: target.id });
                }}
              />
              <span>
                <b>{day(target.on)}</b>
                <span className="run-pick__sub">
                  In place of {sessionName(target)}
                  {target.distanceM !== null &&
                    ` ${inUnit(target.distanceM, unit)}`}
                </span>
              </span>
            </label>
          ))}
        </fieldset>
      )}
      {pick !== null && (
        <section
          className="disruption-preview"
          role="status"
          aria-label="Preview"
        >
          <span className="label">Preview</span>
          {preview !== null ? (
            <PreviewLines preview={preview} unit={unit} />
          ) : (
            // A refused preview loads no more: the alert says why.
            error === null && <p className="muted">Loading the change…</p>
          )}
        </section>
      )}
      {error !== null && (
        <p role="alert" className="form-error">
          {error}
        </p>
      )}
      <div className="dialog__actions">
        <button type="button" className="button" onClick={close}>
          Cancel
        </button>
        <button
          type="button"
          className="button button--primary"
          disabled={pick === null || preview === null || saving}
          onClick={() => {
            if (pick !== null) carry(pick);
          }}
        >
          Carry over
        </button>
      </div>
    </Frame>
  );
}

function PreviewLines({
  preview,
  unit,
}: {
  preview: CarryPreview;
  unit: DistanceUnit;
}): ReactElement {
  const before = (preview.beforeM / metersPer(unit)).toFixed(1);
  return (
    <>
      <p>{changeLine(preview.change, unit)}</p>
      <p className="muted">
        Week of {day(preview.weekStartsOn)}: {before} →{" "}
        {inUnit(preview.afterM, unit)}
      </p>
      {preview.warnings.length > 0 && (
        <ul className="carry-warnings" aria-label="Warnings">
          {preview.warnings.map((warning) => (
            <li key={warning}>{warning}</li>
          ))}
        </ul>
      )}
    </>
  );
}
