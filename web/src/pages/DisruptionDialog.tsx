import { useEffect, useId, useState } from "react";
import type { ReactElement } from "react";

import type {
  ActivitySession,
  AdjustmentChange,
  DeletedDisruption,
  Disruption,
  DisruptionDraft,
  DisruptionLimits,
  DisruptionPreview,
  DisruptionsClient,
  SavedDisruption,
} from "../api";
import { formatDay } from "../format";
import { useSettings } from "../settings";
import { useSync } from "../sync";
import { isoDate } from "../weeks";
import { sessionName } from "./ChangeLinkDialog";
import { Frame, useEscape } from "./DecisionDialogs";
import { changeLine } from "./WaitingCard";

/** The local check of the dates (V1 on the server), shown before any request. */
export const END_BEFORE_START = "The end date is before the start date.";

/** How long the dialog waits after the last keystroke before it asks for a preview. */
export const PREVIEW_MS = 300;

const NOTHING = (): void => undefined;

function messageOf(failure: unknown): string {
  return failure instanceof Error ? failure.message : "Unknown error.";
}

/** The draft of a disruption to edit, or of a new one from today. */
function firstDraft(
  editing: Disruption | null,
  today: string,
): DisruptionDraft {
  if (editing === null) {
    return { startsOn: today, endsOn: today, mode: "reduced", reason: "" };
  }
  return {
    startsOn: editing.startsOn,
    endsOn: editing.endsOn ?? today,
    mode: editing.mode === "off" ? "off" : "reduced",
    reason: editing.reason,
  };
}

interface DisruptionDialogProps {
  client: DisruptionsClient;
  limits: DisruptionLimits;
  /** The disruption to edit, or null to add one. */
  editing: Disruption | null;
  onClose: () => void;
  onSaved: (saved: SavedDisruption) => void;
}

/** Add or edit a disruption: its dates, its mode and its reason. The end date may not be before
 * the start date; the backend checks the rest, and its refusal shows in the dialog. */
export function DisruptionDialog({
  client,
  limits,
  editing,
  onClose,
  onSaved,
}: DisruptionDialogProps): ReactElement {
  const id = useId();
  const today = isoDate(useSync().now);
  const [draft, setDraft] = useState(() => firstDraft(editing, today));
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);
  // While the save runs, the dialog stays open to show a refusal.
  const close = saving ? NOTHING : onClose;
  useEscape(close);
  const started = editing !== null && editing.startsOn <= today;
  const datesSet = draft.startsOn !== "" && draft.endsOn !== "";
  const endBeforeStart = datesSet && draft.endsOn < draft.startsOn;
  const alert = endBeforeStart ? END_BEFORE_START : error;
  const ready = datesSet && !endBeforeStart && draft.reason.trim() !== "";
  // The preview of the draft as it is: Save sends only a draft whose changes are shown.
  // A refused save reads the preview again: the plan may have changed since it was shown.
  const [reads, setReads] = useState(0);
  const [shown, setShown] = useState<{
    draft: DisruptionDraft;
    reads: number;
    preview: DisruptionPreview;
  } | null>(null);
  const preview =
    shown?.draft === draft && shown.reads === reads ? shown.preview : null;
  const editingId = editing?.id ?? null;
  useEffect(() => {
    if (!ready) return;
    let active = true;
    const timer = setTimeout(() => {
      client.preview(draft, editingId).then(
        (loaded) => {
          if (active) setShown({ draft, reads, preview: loaded });
        },
        (failure: unknown) => {
          if (active) setError(messageOf(failure));
        },
      );
    }, PREVIEW_MS);
    return () => {
      active = false;
      clearTimeout(timer);
    };
  }, [client, draft, editingId, ready, reads]);

  function change(next: Partial<DisruptionDraft>): void {
    setDraft({ ...draft, ...next });
    setError(null);
  }

  function save(): void {
    setSaving(true);
    setError(null);
    const saved =
      editing === null ? client.add(draft) : client.edit(editing.id, draft);
    saved.then(onSaved, (failure: unknown) => {
      setSaving(false);
      setError(messageOf(failure));
      setReads((n) => n + 1);
    });
  }

  const modes: [DisruptionDraft["mode"], string, string][] = [
    [
      "reduced",
      "Reduced (default)",
      `No lifting. Each run becomes an easy run of at most ${String(limits.reducedRunMaxMin)} minutes.`,
    ],
    ["off", "Off", "No session: each one in the range is skipped."],
  ];
  return (
    <Frame
      title={editing === null ? "Add a disruption" : "Edit the disruption"}
      close={close}
      label="Hard input"
    >
      <div className="disruption-dates">
        <div className="field">
          <label htmlFor={`${id}-from`}>From</label>
          <input
            id={`${id}-from`}
            className="input"
            type="date"
            value={draft.startsOn}
            min={started ? undefined : today}
            disabled={started}
            onChange={(event) => {
              change({ startsOn: event.target.value });
            }}
          />
        </div>
        <div className="field">
          <label htmlFor={`${id}-to`}>To</label>
          <input
            id={`${id}-to`}
            className="input"
            type="date"
            value={draft.endsOn}
            aria-invalid={endBeforeStart}
            onChange={(event) => {
              change({ endsOn: event.target.value });
            }}
          />
        </div>
      </div>
      <p className="hint">
        {started
          ? "It has started: its start date stays. To end it early, move its end date."
          : `A disruption lasts ${String(limits.maxDays)} days at most.`}
      </p>
      <div className="field">
        <label htmlFor={`${id}-reason`}>Reason</label>
        <input
          id={`${id}-reason`}
          className="input"
          type="text"
          maxLength={limits.reasonMax}
          value={draft.reason}
          onChange={(event) => {
            change({ reason: event.target.value });
          }}
        />
        <span className="hint">
          {draft.reason.length} of {limits.reasonMax} characters
        </span>
      </div>
      <fieldset className="dialog__runs">
        <legend>Mode</legend>
        {modes.map(([mode, name, text]) => (
          <label key={mode} className="run-pick">
            <input
              type="radio"
              name={`${id}-mode`}
              checked={draft.mode === mode}
              onChange={() => {
                change({ mode });
              }}
            />
            <span>
              <b>{name}</b>
              <span className="run-pick__sub">{text}</span>
            </span>
          </label>
        ))}
      </fieldset>
      <section
        className="disruption-preview"
        role="status"
        aria-label="Preview"
      >
        <span className="label">Preview</span>
        {preview !== null ? (
          <PreviewLines preview={preview} />
        ) : !ready ? (
          <p className="muted">
            Enter the dates and a reason to see each session change.
          </p>
        ) : (
          // A refused preview loads no more: the alert says why.
          error === null && (
            <p className="muted">Loading each session change…</p>
          )
        )}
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
          disabled={preview === null || saving}
          onClick={save}
        >
          {editing === null ? "Add disruption" : "Save"}
        </button>
      </div>
    </Frame>
  );
}

/** "Mon Dec 14". */
function day(on: string): string {
  return formatDay(on).replace(",", "");
}

/** Each session change, then each session that stays as it is: "Mon Dec 14 Easy run stays:
 * completed". Other entries that preview their changes reuse it. */
export function ChangeList({
  changes,
  kept,
}: {
  changes: AdjustmentChange[];
  kept: ActivitySession[];
}): ReactElement {
  const unit = useSettings().units.distance;
  return (
    <ul className="disruption-preview__changes" aria-label="Session changes">
      {changes.map((change, index) => (
        <li key={index}>{changeLine(change, unit)}</li>
      ))}
      {kept.map((session) => (
        <li key={`kept-${String(session.id)}`} className="muted">
          {day(session.on)} {sessionName(session)} stays: {session.state}
        </li>
      ))}
    </ul>
  );
}

function PreviewLines({
  preview,
}: {
  preview: DisruptionPreview;
}): ReactElement {
  const { changes, kept, proposes, empty } = preview;
  return (
    <>
      {empty ? (
        <p className="muted">
          No session is planned in this range yet. The plan applies the rules
          when the weeks get their sessions.
        </p>
      ) : changes.length === 0 && kept.length === 0 ? (
        <p className="muted">No session changes.</p>
      ) : (
        <ChangeList changes={changes} kept={kept} />
      )}
      <p className="muted">
        The plan does not make up skipped sessions. You can carry one long run
        or hard session over to an easy day just after.
        {proposes &&
          " Claude will propose changes to the weeks near it. They wait for your approval."}
      </p>
    </>
  );
}

interface DeleteDisruptionDialogProps {
  client: DisruptionsClient;
  disruption: Disruption;
  /** An open niggle limits the sessions that come back. */
  niggleOpen?: boolean;
  onClose: () => void;
  onDeleted: (deleted: DeletedDisruption) => void;
}

/** Delete a disruption that has not started: its sessions come back as they were. */
export function DeleteDisruptionDialog({
  client,
  disruption,
  niggleOpen = false,
  onClose,
  onDeleted,
}: DeleteDisruptionDialogProps): ReactElement {
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const close = saving ? NOTHING : onClose;
  useEscape(close);

  function remove(): void {
    setSaving(true);
    setError(null);
    client.remove(disruption.id).then(onDeleted, (failure: unknown) => {
      setSaving(false);
      setError(messageOf(failure));
    });
  }

  return (
    <Frame title="Delete this disruption?" close={close} label="Hard input">
      <p className="muted">
        {disruption.reason} · {day(disruption.startsOn)} to{" "}
        {day(disruption.endsOn ?? disruption.startsOn)}
      </p>
      <p>
        {niggleOpen
          ? "Sessions come back with the limits of your open niggle."
          : "The sessions in the range come back as they were."}{" "}
        {disruption.carried !== null &&
          "The run that you carried over ends, and its easy run comes back. "}
        Claude&apos;s approved changes near it stay; undo them from the
        adjustment log.
      </p>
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
          className="button button--danger"
          disabled={saving}
          onClick={remove}
        >
          Delete
        </button>
      </div>
    </Frame>
  );
}
