import { useEffect, useId, useState } from "react";
import type { ReactElement } from "react";

import type {
  Activity,
  ActivitySession,
  LinkChoices,
  LinkClient,
  LinkPreview,
} from "../api";
import {
  formatDay,
  formatDistance,
  formatDuration,
  formatMonthDay,
} from "../format";
import { useSettings } from "../settings";
import { Icon } from "../shell/Icon";
import { weekDays } from "../weeks";
import { RUN_TYPES, inUnit } from "./DetailWindow";

const NOTHING = (): void => undefined;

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
  return `${formatDay(session.on).slice(0, 3)} · ${sessionName(session)}`;
}

/** The run types whose missed session is a trigger: `MISSED_RUNS` on the server. */
const TRIGGER_RUNS = new Set(["threshold", "interval", "repetition", "long"]);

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
      {preview.sessions.some(
        ({ before, session }) =>
          before !== "missed" &&
          session.state === "missed" &&
          TRIGGER_RUNS.has(session.runType ?? ""),
      ) && (
        <li>
          <span className="link-preview__label">Trigger</span>
          <span>
            A missed hard session or long run is a trigger. Claude may propose
            an adjustment.
          </span>
        </li>
      )}
    </ul>
  );
}

/** The sessions that the activity may link to, and "No session". */
function ChoiceList({
  activity,
  choices,
  picked,
  onPick,
}: {
  activity: Activity;
  choices: LinkChoices;
  picked: string | null;
  onPick: (key: string) => void;
}): ReactElement {
  const { distance } = useSettings().units;
  const name = useId();
  const { weekStartsOn: monday, currentSessionId } = choices;
  const sunday = weekDays(monday)[6] ?? monday;
  const options = choices.sessions.map(({ session, activityName }) => ({
    key: String(session.id),
    title: `${formatDay(session.on)} · ${sessionName(session)}`,
    detail: [
      session.distanceM === null
        ? ""
        : `${inUnit(session.distanceM, distance)} · `,
      activityName === null ? "No activity" : `Linked to ${activityName}`,
    ].join(""),
    tag:
      session.id !== currentSessionId
        ? session.state.toUpperCase()
        : session.manualLink
          ? "MANUAL"
          : "AUTO",
  }));
  options.push({
    key: NO_SESSION,
    title: "No session · leave unplanned",
    detail: "Counts toward load only",
    tag: "",
  });
  return (
    <fieldset className="dialog__runs">
      <legend>
        {activity.type === "run" ? "Run" : "Lifting"} sessions from{" "}
        {formatMonthDay(monday)} to {formatMonthDay(sunday)}
      </legend>
      {options.map((option) => (
        <label key={option.key} className="run-pick">
          <input
            type="radio"
            name={name}
            checked={picked === option.key}
            onChange={() => {
              onPick(option.key);
            }}
          />
          <span>
            <b>{option.title}</b>
            <span className="run-pick__sub">{option.detail}</span>
          </span>
          <span className="link-pick__tag">{option.tag}</span>
        </label>
      ))}
    </fieldset>
  );
}

const NO_SESSION = "none";

interface ChangeLinkDialogProps {
  activity: Activity;
  /** The activity links to a session now, so the runner may remove the link. */
  linked: boolean;
  /** "change" opens on the choice of a session, "remove" straight on the removal. */
  start: "change" | "remove";
  links: LinkClient;
  onClose: () => void;
  /** The link is saved: the review loads again at once. */
  onSaved: () => void;
}

/**
 * Link an activity to another session of its week, or remove its link. It shows what the choice
 * changes before the runner saves, and after the save what the server saved.
 */
export function ChangeLinkDialog({
  activity,
  linked,
  start,
  links,
  onClose,
  onSaved,
}: ChangeLinkDialogProps): ReactElement {
  const id = useId();
  const { distance } = useSettings().units;
  const { garminId } = activity;
  const [view, setView] = useState(start);
  const [choices, setChoices] = useState<LinkChoices | null>(null);
  const [picked, setPicked] = useState<string | null>(null);
  // The preview of each choice: "remove", NO_SESSION or a session id. A late answer is ignored.
  const [preview, setPreview] = useState<[string, LinkPreview] | null>(null);
  const [saved, setSaved] = useState<LinkPreview | null>(null);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);
  // While the change is saved, the dialog stays open to show the result or a failure.
  const close = saving ? NOTHING : onClose;
  const choice = view === "remove" ? "remove" : picked;
  const sessionId =
    choice === null || choice === "remove" || choice === NO_SESSION
      ? null
      : Number(choice);
  const current = preview?.[0] === choice ? preview[1] : null;
  const shown = saved ?? current;
  const changes =
    current !== null && current.activities.length + current.sessions.length > 0;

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
    if (start === "remove") return;
    let active = true;
    links.choices(garminId).then(
      (value) => {
        if (!active) return;
        setChoices(value);
        const now = value.currentSessionId;
        if (now !== null) setPicked(String(now));
      },
      (failure: unknown) => {
        if (active) setError(messageOf(failure));
      },
    );
    return () => {
      active = false;
    };
  }, [links, garminId, start]);

  useEffect(() => {
    if (choice === null) return;
    let active = true;
    links.preview(garminId, sessionId).then(
      (value) => {
        if (active) setPreview([choice, value]);
      },
      (failure: unknown) => {
        if (active) setError(messageOf(failure));
      },
    );
    return () => {
      active = false;
    };
  }, [links, garminId, choice, sessionId]);

  function save(): void {
    setSaving(true);
    setError(null);
    links.save(garminId, sessionId).then(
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

  const remove = view === "remove";
  const empty = choices?.sessions.length === 0;
  const facts = [formatDay(activity.startedAt.slice(0, 10)).replace(",", "")];
  if (activity.distanceM !== null) {
    facts.push(`${formatDistance(activity.distanceM, distance)} ${distance}`);
  }
  facts.push(formatDuration(activity.durationS));
  let title = remove ? "Remove this link?" : "Link to a session";
  if (saved !== null) title = remove ? "Link removed" : "Link saved";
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
            {saved !== null ? (
              <p className="label">Saved</p>
            ) : remove ? (
              <p className="label link-dialog__confirm">Confirm</p>
            ) : (
              <p className="label">Activity · {facts.join(" · ")}</p>
            )}
            <h2 id={`${id}-title`} className="dialog__title">
              {title}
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
        {saved === null && !remove && choices !== null && (
          <>
            {empty ? (
              <p className="muted">
                No session of this week fits this activity.
              </p>
            ) : (
              <ChoiceList
                activity={activity}
                choices={choices}
                picked={picked}
                onPick={(key) => {
                  setError(null);
                  setPicked(key);
                }}
              />
            )}
            <p className="muted">
              A manual link takes priority over the automatic one and is not
              changed by later syncs.
            </p>
          </>
        )}
        {/* After the save, what the server saved: a sync may have changed it meanwhile. */}
        {shown !== null ? (
          <PreviewLines preview={shown} garminId={garminId} />
        ) : (
          error === null &&
          (choice !== null || choices === null) && (
            <p className="muted">Loading…</p>
          )
        )}
        {error !== null && (
          <p role="alert" className="form-error">
            {error}
          </p>
        )}
        <div className="dialog__actions">
          {saved !== null ? (
            <button
              type="button"
              className="button button--primary"
              onClick={onClose}
            >
              Done
            </button>
          ) : remove ? (
            <>
              <button
                type="button"
                className="button"
                onClick={
                  start === "remove"
                    ? close
                    : () => {
                        setError(null);
                        setView("change");
                      }
                }
                disabled={saving && start !== "remove"}
              >
                {start === "remove" ? "Cancel" : "Back"}
              </button>
              <button
                type="button"
                className="button button--danger"
                disabled={current === null || saving}
                onClick={save}
              >
                Remove link
              </button>
            </>
          ) : (
            <>
              {linked && (
                <button
                  type="button"
                  className="button link-dialog__remove"
                  disabled={saving}
                  onClick={() => {
                    setError(null);
                    setView("remove");
                  }}
                >
                  Remove link
                </button>
              )}
              <button type="button" className="button" onClick={close}>
                Cancel
              </button>
              {!empty && (
                <button
                  type="button"
                  className="button button--primary"
                  disabled={!changes || saving}
                  onClick={save}
                >
                  Save link
                </button>
              )}
            </>
          )}
        </div>
      </div>
    </div>
  );
}
