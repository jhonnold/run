import { useEffect, useId, useState } from "react";
import type { ReactElement } from "react";

import type {
  AdjustmentChange,
  SickClient,
  SickLimits,
  SickRamp,
} from "../api";
import { useSettings } from "../settings";
import { useSick } from "../sick";
import { useSync } from "../sync";
import { fromIsoDate, isoDate } from "../weeks";
import { Frame, useEscape } from "./DecisionDialogs";
import { inUnit } from "./DetailWindow";
import { ChangeList } from "./DisruptionDialog";

/** The views of the entry dialog: log sick, or be well again. */
export type EntryView = "sick" | "well";

/** The local checks of the start date (S1 and S2 on the server), shown before any request. */
export const FUTURE_START = "Pick a start date up to today.";
export const oldStart = (days: number): string =>
  `Pick a start date in the last ${String(days)} days.`;

const NOTHING = (): void => undefined;

function messageOf(failure: unknown): string {
  return failure instanceof Error ? failure.message : "Unknown error.";
}

interface EntryDialogProps {
  view: EntryView;
  client: SickClient;
  limits: SickLimits;
  onClose: () => void;
  onSaved: () => void;
}

/** Log sick from a start date, or be well again: each shows what it changes before Save, and a
 * refusal of the backend in the dialog. */
export function EntryDialog({
  view,
  ...props
}: EntryDialogProps): ReactElement {
  return view === "sick" ? <SickView {...props} /> : <WellView {...props} />;
}

/** The dialog that a page or the phone menu opened, with the limits of the sick entry. */
export function SickDialog(): ReactElement | null {
  const { client, sick, view, close, saved } = useSick();
  if (view === null || sick === null) return null;
  return (
    <EntryDialog
      view={view}
      client={client}
      limits={sick.limits}
      onClose={close}
      onSaved={saved}
    />
  );
}

type ViewProps = Omit<EntryDialogProps, "view">;

function SickView({
  client,
  limits,
  onClose,
  onSaved,
}: ViewProps): ReactElement {
  const id = useId();
  const today = isoDate(useSync().now);
  const first = fromIsoDate(today);
  first.setDate(first.getDate() - limits.backdateDays);
  const earliest = isoDate(first);
  const [startsOn, setStartsOn] = useState(today);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [shown, setShown] = useState<{
    startsOn: string;
    changes: AdjustmentChange[];
  } | null>(null);
  // While the save runs, the dialog stays open to show a refusal.
  const close = saving ? NOTHING : onClose;
  useEscape(close);
  const local =
    startsOn === "" || startsOn > today
      ? FUTURE_START
      : startsOn < earliest
        ? oldStart(limits.backdateDays)
        : null;
  useEffect(() => {
    if (local !== null) return;
    let active = true;
    client.preview(startsOn).then(
      (changes) => {
        if (active) setShown({ startsOn, changes });
      },
      (failure: unknown) => {
        if (active) setError(messageOf(failure));
      },
    );
    return () => {
      active = false;
    };
  }, [client, startsOn, local]);
  const changes = shown?.startsOn === startsOn ? shown.changes : null;
  const alert = local ?? error;

  function save(): void {
    setSaving(true);
    setError(null);
    client.start(startsOn).then(onSaved, (failure: unknown) => {
      setSaving(false);
      setError(messageOf(failure));
    });
  }

  return (
    <Frame title="I'm sick" close={close} label="Sick entry">
      <div className="field">
        <label htmlFor={`${id}-since`}>Sick since</label>
        <input
          id={`${id}-since`}
          className="input"
          type="date"
          value={startsOn}
          min={earliest}
          max={today}
          aria-invalid={local !== null}
          onChange={(event) => {
            setStartsOn(event.target.value);
            setError(null);
          }}
        />
        <span className="hint">
          Today or up to {limits.backdateDays} days back. There is no end date:
          you say when you are well again.
        </span>
      </div>
      <section
        className="disruption-preview"
        role="status"
        aria-label="Preview"
      >
        <span className="label">Skipped now</span>
        {changes === null ? (
          alert === null && (
            <p className="muted">Loading the sessions to skip…</p>
          )
        ) : changes.length === 0 ? (
          <p className="muted">No session to skip so far.</p>
        ) : (
          <ChangeList changes={changes} kept={[]} />
        )}
        <p className="muted">
          Today&apos;s sessions are skipped now, and each later day&apos;s when
          it comes. Later sessions stay planned. A skipped session counts
          neither as planned nor as missed.
        </p>
      </section>
      {alert !== null && (
        <p role="alert" className="form-error">
          {alert}
        </p>
      )}
      <div className="dialog__actions">
        <button type="button" className="button" onClick={close}>
          Cancel
        </button>
        <button
          type="button"
          className="button button--primary"
          disabled={changes === null || local !== null || saving}
          onClick={save}
        >
          Save
        </button>
      </div>
    </Frame>
  );
}

function WellView({
  client,
  limits,
  onClose,
  onSaved,
}: ViewProps): ReactElement {
  const unit = useSettings().units.distance;
  const [ramp, setRamp] = useState<SickRamp | null>(null);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const close = saving ? NOTHING : onClose;
  useEscape(close);
  useEffect(() => {
    let active = true;
    client.ramp().then(
      (loaded) => {
        if (active) setRamp(loaded);
      },
      (failure: unknown) => {
        if (active) setError(messageOf(failure));
      },
    );
    return () => {
      active = false;
    };
  }, [client]);
  const days = `the next ${String(limits.rampDays)} days`;
  const refused = ramp?.refused ?? null;

  function save(): void {
    setSaving(true);
    setError(null);
    client.well().then(onSaved, (failure: unknown) => {
      setSaving(false);
      setError(messageOf(failure));
    });
  }

  return (
    <Frame title="I'm well again" close={close} label="Sick entry">
      <p className="muted">
        Your sick entry ends today.{" "}
        {refused === null && (
          <>
            To ramp back, each hard session of {days} becomes an easy run, and
            the runs add up to at most {Math.round(limits.rampShare * 100)}% of
            the week before you got sick.{" "}
          </>
        )}
        Then the plan continues as it was.
      </p>
      <section className="disruption-preview" role="status" aria-label="Ramp">
        <span className="label">Ramp</span>
        {ramp === null ? (
          error === null && <p className="muted">Loading the ramp…</p>
        ) : refused !== null ? (
          <p className="muted">{refused}</p>
        ) : ramp.changes.length === 0 ? (
          <p className="muted">No run to ease in {days}.</p>
        ) : (
          <>
            <ChangeList changes={ramp.changes} kept={[]} />
            <p>
              {inUnit(ramp.rampM, unit)} in {days}
              {ramp.levelM > 0 &&
                `, against ${inUnit(ramp.levelM, unit)} the week before`}
              .
            </p>
          </>
        )}
      </section>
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
          disabled={ramp === null || saving}
          onClick={save}
        >
          Save
        </button>
      </div>
    </Frame>
  );
}
