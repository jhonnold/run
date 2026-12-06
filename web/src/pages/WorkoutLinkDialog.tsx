import { useEffect, useId, useState } from "react";
import type { ReactElement } from "react";

import type { ActivitySession, LinkChoices } from "../api";
import { formatDateClock, formatDay, formatMonthDay } from "../format";
import type {
  HevyClient,
  HevyWorkoutSummary,
  WorkoutLinkPreview,
} from "../hevyApi";
import { weekDays } from "../weeks";
import { sessionName } from "./ChangeLinkDialog";
import { Frame, useEscape } from "./DecisionDialogs";

const NOTHING = (): void => undefined;
/** The choice that removes the link. */
const NO_SESSION = "none";

function messageOf(failure: unknown): string {
  return failure instanceof Error ? failure.message : "Unknown error.";
}

/** "Fri · Lift A". */
function daySession(session: ActivitySession): string {
  return `${formatDay(session.on).slice(0, 3)} · ${sessionName(session)}`;
}

/** What a change of link does: the Hevy workouts and the Garmin activities, then the sessions. */
function PreviewLines({
  preview,
}: {
  preview: WorkoutLinkPreview;
}): ReactElement {
  const moves = [
    ...preview.workouts.map((m) => ({
      key: `w${m.id}`,
      name: m.title,
      session: m.session,
    })),
    ...preview.activities.map((m) => ({ key: `a${String(m.garminId)}`, ...m })),
  ];
  if (moves.length + preview.sessions.length === 0) {
    return <p className="muted">Nothing changes.</p>;
  }
  return (
    <ul aria-label="Changes" className="link-preview">
      {moves.map(({ key, name, session }) => (
        <li key={key}>
          <span className="link-preview__label">Activity</span>
          <span>
            {session === null
              ? `${name} becomes unplanned.`
              : `${name} links to ${daySession(session)}.`}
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

interface WorkoutLinkDialogProps {
  workout: HevyWorkoutSummary;
  /** The session to pick first, for "Link here"; null picks the workout's session now. */
  sessionId: number | null;
  hevy: HevyClient;
  onClose: () => void;
  /** The link is saved: the page loads again at once. */
  onSaved: () => void;
}

/**
 * Link a Hevy workout by hand to a lifting session of its week, or with "No session" remove its
 * link. It shows what the choice changes before the runner saves, and after the save what the
 * server saved.
 */
export function WorkoutLinkDialog({
  workout,
  sessionId: first,
  hevy,
  onClose,
  onSaved,
}: WorkoutLinkDialogProps): ReactElement {
  const name = useId();
  const { id: workoutId } = workout;
  const [choices, setChoices] = useState<LinkChoices | null>(null);
  const [picked, setPicked] = useState(first === null ? null : String(first));
  // The preview of each choice. A late answer is ignored.
  const [preview, setPreview] = useState<[string, WorkoutLinkPreview] | null>(
    null,
  );
  const [saved, setSaved] = useState<WorkoutLinkPreview | null>(null);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);
  // A refused save reads the preview of the pick again: what it showed may be stale.
  const [previews, setPreviews] = useState(0);
  // While the change is saved, the dialog stays open to show the result or a refusal.
  const close = saving ? NOTHING : onClose;
  useEscape(close);
  const sessionId =
    picked === null || picked === NO_SESSION ? null : Number(picked);
  const current = preview?.[0] === picked ? preview[1] : null;
  const shown = saved ?? current;
  const changes =
    current !== null && current.workouts.length + current.sessions.length > 0;

  useEffect(() => {
    let active = true;
    hevy.linkChoices(workoutId).then(
      (value) => {
        if (!active) return;
        setChoices(value);
        const now = value.currentSessionId;
        setPicked((was) => was ?? (now === null ? null : String(now)));
      },
      (failure: unknown) => {
        if (active) setError(messageOf(failure));
      },
    );
    return () => {
      active = false;
    };
  }, [hevy, workoutId]);

  useEffect(() => {
    if (picked === null) return;
    let active = true;
    hevy.linkPreview(workoutId, sessionId).then(
      (value) => {
        if (active) setPreview([picked, value]);
      },
      (failure: unknown) => {
        if (active) setError(messageOf(failure));
      },
    );
    return () => {
      active = false;
    };
  }, [hevy, workoutId, picked, sessionId, previews]);

  function save(): void {
    setSaving(true);
    setError(null);
    hevy.saveLink(workoutId, sessionId).then(
      (result) => {
        setSaving(false);
        setSaved(result);
        onSaved();
      },
      (failure: unknown) => {
        setSaving(false);
        setError(messageOf(failure));
        setPreview(null); // Save waits for the new preview
        setPreviews((count) => count + 1);
      },
    );
  }

  const removal = picked === NO_SESSION;
  const minutes =
    (Date.parse(workout.endedAt) - Date.parse(workout.startedAt)) / 60_000;
  const facts = `${workout.title} · ${formatDateClock(workout.startedAt)} · ${String(Math.round(minutes))} min`;
  const options = (choices?.sessions ?? []).map(
    ({ session, activityName }) => ({
      key: String(session.id),
      title: `${formatDay(session.on)} · ${sessionName(session)}`,
      detail:
        activityName === null ? "No Hevy workout" : `Linked to ${activityName}`,
      tag:
        session.id === choices?.currentSessionId
          ? "LINKED"
          : session.state.toUpperCase(),
    }),
  );
  options.push({
    key: NO_SESSION,
    title: "No session · leave unplanned",
    detail: "Links to no lifting session",
    tag: "",
  });
  const monday = choices?.weekStartsOn ?? "";
  let title = "Link to a session";
  if (saved !== null) title = removal ? "Link removed" : "Link saved";
  return (
    <Frame
      title={title}
      close={close}
      label={saved === null ? `Hevy workout · ${facts}` : "Saved"}
    >
      {saved === null && choices !== null && (
        <>
          <fieldset className="dialog__runs">
            <legend>
              Lifting sessions from {formatMonthDay(monday)} to{" "}
              {formatMonthDay(weekDays(monday)[6] ?? monday)}
            </legend>
            {options.map((option) => (
              <label key={option.key} className="run-pick">
                <input
                  type="radio"
                  name={name}
                  checked={picked === option.key}
                  onChange={() => {
                    setError(null);
                    setPicked(option.key);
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
          <p className="muted">
            A manual link takes priority over the automatic one and is not
            changed by later reads of Hevy.
          </p>
        </>
      )}
      {/* After the save, what the server saved: a read may have changed it meanwhile. */}
      {shown !== null ? (
        <PreviewLines preview={shown} />
      ) : (
        error === null &&
        (picked !== null || choices === null) && (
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
        ) : (
          <>
            <button type="button" className="button" onClick={close}>
              Cancel
            </button>
            <button
              type="button"
              className={
                removal ? "button button--danger" : "button button--primary"
              }
              disabled={!changes || saving}
              onClick={save}
            >
              {removal ? "Remove link" : "Save link"}
            </button>
          </>
        )}
      </div>
    </Frame>
  );
}
