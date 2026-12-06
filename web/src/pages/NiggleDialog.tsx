import { useEffect, useId, useState } from "react";
import type { ReactElement } from "react";

import { BODY_PARTS, SIDES } from "../api";
import type {
  BodyPart,
  Niggle,
  NiggleDraft,
  NiggleLimits,
  NigglePreview,
  NigglesClient,
  Side,
} from "../api";
import { useSync } from "../sync";
import { fromIsoDate, isoDate } from "../weeks";
import { Frame, useEscape } from "./DecisionDialogs";
import { ChangeList } from "./DisruptionDialog";

/** The niggle view of the entry dialog: a new niggle, or the severity or resolve of `niggle`. */
export interface NiggleView {
  niggle: Niggle | null;
  resolve?: boolean;
}

const DEBOUNCE_MS = 300;
const RESOLVE_TEXT =
  "New plan changes have no limit from this niggle. Sessions it changed stay as they are.";
const NOTHING = (): void => undefined;

/** "Achilles", "Left". */
const capital = (word: string): string =>
  word.charAt(0).toUpperCase() + word.slice(1);

function messageOf(failure: unknown): string {
  return failure instanceof Error ? failure.message : "Unknown error.";
}

interface NiggleDialogProps {
  view: NiggleView;
  client: NigglesClient;
  onClose: () => void;
  onSaved: () => void;
}

/** Log a niggle, change its severity, or mark it resolved. The limits and each change show
 * before Save; a refusal of the backend shows in the dialog, and the preview reads again. */
export function NiggleDialog({
  view,
  client,
  onClose,
  onSaved,
}: NiggleDialogProps): ReactElement {
  const id = useId();
  const today = isoDate(useSync().now);
  const editing = view.niggle;
  // The limit values come from the backend: the severity waits for them.
  const [values, setValues] = useState<NiggleLimits | null>(null);
  const first = fromIsoDate(today);
  first.setDate(first.getDate() - (values?.backdateDays ?? 0));
  const [bodyPart, setBodyPart] = useState<BodyPart>(
    editing?.bodyPart ?? "achilles",
  );
  const [side, setSide] = useState<Side>(editing?.side ?? "left");
  const [severity, setSeverity] = useState(editing?.severity ?? 3);
  const [startsOn, setStartsOn] = useState(editing?.startsOn ?? today);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);
  // A failed read of the limits stays until the dialog closes: no change clears it.
  const [listError, setListError] = useState<string | null>(null);
  // A refused save reads the preview again: the plan may have changed since it was shown.
  const [reads, setReads] = useState(0);
  const [shown, setShown] = useState<{
    key: string;
    preview: NigglePreview;
  } | null>(null);
  const close = saving ? NOTHING : onClose;
  useEscape(close);
  const draft: NiggleDraft = {
    bodyPart,
    side,
    severity,
    startsOn,
    ...(editing === null ? {} : { editingId: editing.id }),
  };
  const key = `${JSON.stringify(draft)}:${String(reads)}`;
  const resolving = view.resolve === true && editing !== null;
  useEffect(() => {
    let active = true;
    client.list().then(
      (list) => {
        if (active) setValues(list.limits);
      },
      (failure: unknown) => {
        if (active) setListError(messageOf(failure));
      },
    );
    return () => {
      active = false;
    };
  }, [client]);
  useEffect(() => {
    if (resolving) return;
    let active = true;
    const timer = setTimeout(() => {
      client.preview(draft).then(
        (preview) => {
          if (active) setShown({ key, preview });
        },
        (failure: unknown) => {
          if (active) setError(messageOf(failure));
        },
      );
    }, DEBOUNCE_MS);
    return () => {
      active = false;
      clearTimeout(timer);
    };
    // The key holds the draft and the reads.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [client, key, resolving]);
  const preview = shown?.key === key ? shown.preview : null;

  function done(save: Promise<unknown>): void {
    setSaving(true);
    setError(null);
    save.then(onSaved, (failure: unknown) => {
      setSaving(false);
      setError(messageOf(failure));
      setReads((n) => n + 1);
    });
  }

  if (resolving) {
    return (
      <Frame title={`Resolve ${editing.name}`} close={close} label="Niggle">
        <p>{RESOLVE_TEXT}</p>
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
            disabled={saving}
            onClick={() => {
              done(client.resolve(editing.id));
            }}
          >
            Mark resolved
          </button>
        </div>
      </Frame>
    );
  }
  const title = editing === null ? "Log a niggle" : `Update ${editing.name}`;
  return (
    <Frame title={title} close={close} label="Niggle">
      {editing === null && (
        <>
          <div className="field">
            <label htmlFor={`${id}-part`}>Body part</label>
            <select
              id={`${id}-part`}
              className="input"
              value={bodyPart}
              onChange={(event) => {
                const part = BODY_PARTS.find((p) => p === event.target.value);
                if (part !== undefined) setBodyPart(part);
                setError(null);
              }}
            >
              {BODY_PARTS.map((part) => (
                <option key={part} value={part}>
                  {capital(part)}
                </option>
              ))}
            </select>
          </div>
          <fieldset className="field niggle-sides">
            <legend>Side</legend>
            {SIDES.map((s) => (
              <label key={s}>
                <input
                  type="radio"
                  name={`${id}-side`}
                  checked={side === s}
                  onChange={() => {
                    setSide(s);
                    setError(null);
                  }}
                />{" "}
                {capital(s)}
              </label>
            ))}
          </fieldset>
        </>
      )}
      <div className="field">
        <label htmlFor={`${id}-severity`}>
          Severity: {severity} of {values?.severityMax ?? "…"}
        </label>
        <input
          id={`${id}-severity`}
          type="range"
          min={1}
          max={values?.severityMax}
          disabled={values === null}
          value={severity}
          onChange={(event) => {
            setSeverity(Number(event.target.value));
            setError(null);
          }}
        />
        {values !== null && (
          <span className="hint">
            Severe from {values.hardSeverity}: no hard session.
          </span>
        )}
      </div>
      {editing === null && (
        <div className="field">
          <label htmlFor={`${id}-since`}>Since</label>
          <input
            id={`${id}-since`}
            className="input"
            type="date"
            value={startsOn}
            min={isoDate(first)}
            max={today}
            onChange={(event) => {
              setStartsOn(event.target.value);
              setError(null);
            }}
          />
        </div>
      )}
      <section
        className="disruption-preview"
        role="status"
        aria-label="Preview"
      >
        <span className="label">Limits</span>
        {preview === null ? (
          error === null && <p className="muted">Loading the limits…</p>
        ) : (
          <>
            <ul className="niggle-limits" aria-label="Limits">
              {preview.limits.map((line) => (
                <li key={line}>{line}</li>
              ))}
            </ul>
            <span className="label">Changes from today</span>
            {preview.changes.length === 0 && preview.kept.length === 0 ? (
              <p className="muted">No session changes.</p>
            ) : (
              <ChangeList changes={preview.changes} kept={preview.kept} />
            )}
          </>
        )}
        <p className="muted">
          Code applies the limits by rule, with no approval and no Claude call.
          A lower severity or a resolve changes no session back.
        </p>
      </section>
      {listError !== null && (
        <p role="alert" className="form-error">
          {listError}
        </p>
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
          disabled={values === null || preview === null || saving}
          onClick={() => {
            done(
              editing === null
                ? client.add(draft)
                : client.update(editing.id, severity),
            );
          }}
        >
          Save
        </button>
      </div>
    </Frame>
  );
}
