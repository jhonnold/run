import { useId, useState } from "react";
import type { ReactElement } from "react";

import type {
  Disruption,
  DisruptionDraft,
  DisruptionLimits,
  DisruptionsClient,
  SavedDisruption,
} from "../api";
import { useSync } from "../sync";
import { isoDate } from "../weeks";
import { Frame, useEscape } from "./DecisionDialogs";

/** The local check of the dates (V1 on the server), shown before any request. */
export const END_BEFORE_START = "The end date is before the start date.";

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
          disabled={!ready || saving}
          onClick={save}
        >
          {editing === null ? "Add disruption" : "Save"}
        </button>
      </div>
    </Frame>
  );
}
