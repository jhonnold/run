import { useEffect, useId, useState } from "react";
import type { ReactElement } from "react";

import type {
  Activity,
  ActivitySession,
  LinkClient,
  LinkPreview,
} from "../api";
import { Icon } from "../shell/Icon";
import { RUN_TYPES } from "./DetailWindow";

const NOTHING = (): void => undefined;

const WEEKDAY = new Intl.DateTimeFormat("en-US", {
  weekday: "short",
  timeZone: "UTC",
});

function messageOf(failure: unknown): string {
  return failure instanceof Error ? failure.message : "Unknown error.";
}

/** The name of a session, for example "Cruise intervals", "Easy run" or "Lifting". */
export function sessionName(session: ActivitySession): string {
  if (session.description !== "") return session.description;
  return session.runType === null ? "Lifting" : RUN_TYPES[session.runType][1];
}

/** "Thu · Cruise intervals". */
function daySession(session: ActivitySession): string {
  const day = WEEKDAY.format(new Date(`${session.on}T00:00:00Z`));
  return `${day} · ${sessionName(session)}`;
}

/** What a change of link does, line by line, as the server previewed or saved it. */
function PreviewLines({
  preview,
  garminId,
}: {
  preview: LinkPreview;
  garminId: number;
}): ReactElement {
  if (preview.activities.length === 0 && preview.sessions.length === 0) {
    return <p className="muted">Nothing changes.</p>;
  }
  return (
    <ul aria-label="Changes" className="link-preview">
      {preview.activities.map((move) => (
        <li key={`a${String(move.garminId)}`}>
          <span className="link-preview__label">Activity</span>
          <span>
            {move.session === null
              ? `${move.garminId === garminId ? "Becomes" : `${move.name} becomes`} unplanned. It still counts toward your load.`
              : `${move.name} links to ${daySession(move.session)}.`}
          </span>
        </li>
      ))}
      {preview.sessions.map(({ before, session }, index) => (
        // The lines of a preview never reorder.
        <li key={`s${String(index)}`}>
          <span className="link-preview__label">Session</span>
          <span>
            {daySession(session)}{" "}
            {before === session.state ? "stays" : "becomes"}{" "}
            <b className={`link-preview__state--${session.state}`}>
              {session.state}
            </b>
            .
          </span>
        </li>
      ))}
    </ul>
  );
}

interface ChangeLinkDialogProps {
  activity: Activity;
  links: LinkClient;
  onClose: () => void;
  /** The link is saved: the review loads again at once. */
  onSaved: () => void;
}

/** Remove the link of an activity: first what the removal changes, after the save what it did. */
export function ChangeLinkDialog({
  activity,
  links,
  onClose,
  onSaved,
}: ChangeLinkDialogProps): ReactElement {
  const id = useId();
  const { garminId } = activity;
  const [preview, setPreview] = useState<LinkPreview | null>(null);
  const [saved, setSaved] = useState<LinkPreview | null>(null);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);
  // While the change is saved, the dialog stays open to show the result or a failure.
  const close = saving ? NOTHING : onClose;
  const shown = saved ?? preview;

  useEffect(() => {
    function closeOnEscape(key: KeyboardEvent): void {
      if (key.key === "Escape") close();
    }
    document.addEventListener("keydown", closeOnEscape);
    return () => {
      document.removeEventListener("keydown", closeOnEscape);
    };
  }, [close]);

  useEffect(() => {
    let active = true;
    links.preview(garminId, null).then(
      (value) => {
        if (active) setPreview(value);
      },
      (failure: unknown) => {
        if (active) setError(messageOf(failure));
      },
    );
    return () => {
      active = false;
    };
  }, [links, garminId]);

  function save(): void {
    setSaving(true);
    setError(null);
    links.save(garminId, null).then(
      (result) => {
        setSaving(false);
        setSaved(result);
        onSaved();
      },
      (failure: unknown) => {
        setSaving(false);
        setError(messageOf(failure));
      },
    );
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
            {saved === null ? (
              <p className="label link-dialog__confirm">Confirm</p>
            ) : (
              <p className="label">Saved</p>
            )}
            <h2 id={`${id}-title`} className="dialog__title">
              {saved === null ? "Remove this link?" : "Link removed"}
            </h2>
          </div>
          <button
            type="button"
            className="icon-button"
            aria-label="Close"
            onClick={close}
          >
            <Icon path="M6 6l12 12M18 6L6 18" size={20} />
          </button>
        </div>
        {/* After the save, what the server saved: a sync may have changed it meanwhile. */}
        {shown !== null ? (
          <PreviewLines preview={shown} garminId={garminId} />
        ) : (
          error === null && <p className="muted">Loading…</p>
        )}
        {error !== null && (
          <p role="alert" className="form-error">
            {error}
          </p>
        )}
        <div className="dialog__actions">
          {saved === null ? (
            <>
              <button type="button" className="button" onClick={close}>
                Cancel
              </button>
              <button
                type="button"
                className="button button--danger"
                disabled={preview === null || saving}
                onClick={save}
              >
                Remove link
              </button>
            </>
          ) : (
            <button
              type="button"
              className="button button--primary"
              onClick={onClose}
            >
              Done
            </button>
          )}
        </div>
      </div>
    </div>
  );
}
