import { useId, useState } from "react";
import type { ReactElement } from "react";
import { Link } from "react-router";

import type {
  EquipmentProfile,
  LiftExercise,
  LiftingSession,
  Plan,
  Plans,
  PlansClient,
  WeightUnit,
} from "../api";
import { formatLoad, formatShortDate } from "../format";
import { useSync } from "../sync";
import { isoDate } from "../weeks";
import { HevyRoutineLine } from "./HevyRoutineLine";
import { restText } from "./LiftingSettings";
import { MarkLiftDialog } from "./MarkLiftDialog";

/** The groups and minutes of a lifting session, for example "legs + core · 40 min". */
export function liftSummary(lift: LiftingSession): string {
  return `${lift.groups.join(" + ")} · ${String(Math.round(lift.minutes))} min`;
}

export const PROFILE_NAMES: Record<EquipmentProfile, string> = {
  home: "Home gym",
  gym: "Gym",
};

export function setsText(exercise: LiftExercise): string {
  const reps = exercise.timed
    ? `${String(exercise.reps)} s`
    : String(exercise.reps);
  return `${String(exercise.sets)} × ${reps}`;
}

/** "1:30 rest timer", or "No rest timer" for 0 seconds. */
export function restTimerText(seconds: number): string {
  return seconds === 0 ? "No rest timer" : `${restText(seconds)} rest timer`;
}

function messageOf(error: unknown): string {
  return error instanceof Error ? error.message : "Unknown error.";
}

interface LiftDetailsProps {
  lift: LiftingSession;
  plan: Plan;
  unit: WeightUnit;
  client: PlansClient;
  onChanged: (plans: Plans) => void;
}

/**
 * The body of one lifting session: its exercises in order, with sets, repetitions and loads. A
 * planned session from today on switches its equipment profile; one of the active plan takes a
 * hand mark.
 */
export function LiftDetails({
  lift,
  plan,
  unit,
  client,
  onChanged,
}: LiftDetailsProps): ReactElement {
  const id = useId();
  const { now } = useSync();
  const [busy, setBusy] = useState<"profile" | "unmark" | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [marking, setMarking] = useState(false);
  const liftId = lift.id;
  const planned = liftId !== null && lift.state === "planned";
  const markable = liftId !== null && lift.state !== "completed";
  const canSwitch =
    planned &&
    (plan.state === "active" || plan.state === "pending") &&
    lift.on >= isoDate(now);
  const active = liftId !== null && plan.state === "active";

  function change(kind: "profile" | "unmark", request: Promise<Plans>): void {
    setBusy(kind);
    setError(null);
    request.then(
      (plans) => {
        setBusy(null);
        onChanged(plans);
      },
      (failure: unknown) => {
        setBusy(null);
        setError(messageOf(failure));
      },
    );
  }

  return (
    <>
      <div className="lift__head">
        <span className="muted">
          {liftSummary(lift)} · {PROFILE_NAMES[lift.profile].toLowerCase()}
        </span>
        <div className="field">
          <label htmlFor={`${id}-profile`}>Equipment</label>
          <select
            id={`${id}-profile`}
            className="input input--small"
            value={lift.profile}
            disabled={!canSwitch || busy !== null}
            onChange={(event) => {
              const profile = event.target.value === "gym" ? "gym" : "home";
              if (liftId !== null) {
                change("profile", client.setProfile(liftId, profile));
              }
            }}
          >
            <option value="home">{PROFILE_NAMES.home}</option>
            <option value="gym">{PROFILE_NAMES.gym}</option>
          </select>
        </div>
      </div>
      {busy === "profile" && (
        <p className="muted" role="status">
          Rebuilding the exercises…
        </p>
      )}
      <ul className="zones__list">
        {lift.exercises.map((exercise, index) => (
          <li key={index} className="lift__exercise">
            <span>{exercise.name}</span>
            <b>{setsText(exercise)}</b>
            <span className="muted">{restTimerText(exercise.restS)}</span>
            <span className="muted">{formatLoad(exercise.loadKg, unit)}</span>
          </li>
        ))}
      </ul>
      {lift.id !== null && <HevyRoutineLine sessionId={lift.id} />}
      {lift.markedMin !== null && (
        <div className="lift__mark">
          <span className="chip">
            Completed · marked by you · {lift.markedMin} min
          </span>
          {active && (
            <button
              type="button"
              className="button"
              disabled={busy !== null}
              onClick={() => {
                change("unmark", client.unmark(liftId));
              }}
            >
              Undo
            </button>
          )}
        </div>
      )}
      {lift.markedMin === null && lift.hevyWorkoutId !== null && (
        <div className="lift__mark">
          <span className="chip">
            Completed · Hevy
            {lift.activity !== null &&
              ` · also Garmin strength · ${String(Math.round(lift.activity.durationS / 60))} min`}
          </span>
        </div>
      )}
      {lift.markedMin === null &&
        lift.hevyWorkoutId === null &&
        lift.activity !== null && (
          <div className="lift__mark">
            <span className="chip">
              Completed · Garmin strength ·{" "}
              {Math.round(lift.activity.durationS / 60)} min
            </span>
          </div>
        )}
      {active && (
        <Link to={`/lifts/${String(liftId)}`}>Open the session page</Link>
      )}
      {active && markable && (
        <button
          type="button"
          className="button"
          disabled={busy !== null}
          onClick={() => {
            setMarking(true);
          }}
        >
          Mark completed
        </button>
      )}
      {error !== null && (
        <p role="alert" className="form-error plan-error">
          {error}
        </p>
      )}
      {marking && liftId !== null && (
        <MarkLiftDialog
          lift={lift}
          mark={(minutes) => client.mark(liftId, minutes)}
          onClose={() => {
            setMarking(false);
          }}
          onSaved={(plans) => {
            setMarking(false);
            onChanged(plans);
          }}
        />
      )}
    </>
  );
}

/** One lifting session as a card: its day and name over its body. */
export function LiftingCard(props: LiftDetailsProps): ReactElement {
  const { lift } = props;
  return (
    <section className="card zones" aria-label="Lifting session">
      <div>
        <span className="label">{formatShortDate(lift.on)} · Lifting</span>
        <h2 className="lift__title">
          {lift.description || "Lifting"} · {liftSummary(lift)}
        </h2>
      </div>
      <LiftDetails {...props} />
    </section>
  );
}
