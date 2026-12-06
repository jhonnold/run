import { useEffect, useState } from "react";
import type { ReactElement } from "react";
import { Link, useParams } from "react-router";

import type {
  LiftExercise,
  LiftingSession,
  PlansClient,
  WeightUnit,
} from "../api";
import { formatDateClock, formatDay } from "../format";
import type { HevyClient, HevyWorkoutSummary, LiftReview } from "../hevyApi";
import { useSettings } from "../settings";
import { liftSummary } from "./LiftingCard";
import { ResultTable, plannedText } from "./LiftResults";
import { LiftRoutine } from "./LiftRoutine";
import { SessionChip } from "./SessionChip";
import { WorkoutLinkDialog } from "./WorkoutLinkDialog";

type PageState =
  | { kind: "loading" }
  | { kind: "ready"; lift: LiftingSession; review: LiftReview }
  | { kind: "error"; message: string };

const GONE = "This lifting session is not in the plan any more.";

function messageOf(failure: unknown): string {
  return failure instanceof Error ? failure.message : "Unknown error.";
}

function PlanTable({
  exercises,
  unit,
}: {
  exercises: LiftExercise[];
  unit: WeightUnit;
}): ReactElement {
  return (
    <table className="lap-table lift-table">
      <thead>
        <tr>
          <th scope="col">Exercise</th>
          <th scope="col">Planned</th>
        </tr>
      </thead>
      <tbody>
        {exercises.map((exercise, index) => (
          <tr key={index}>
            <th scope="row">{exercise.name}</th>
            <td>{plannedText(exercise, exercise.timed, unit)}</td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}

function minutesBetween(start: string, end: string): number {
  return Math.round((Date.parse(end) - Date.parse(start)) / 60_000);
}

/** The Hevy workout to link by hand, and the session to pick first, or null for its own. */
interface Linking {
  workout: HevyWorkoutSummary;
  sessionId: number | null;
}

/** What recorded the session: the Hevy workout, the Garmin strength activity, the hand mark.
 * Then the Hevy workouts of its week with no link, each to link here by hand. */
function RecordedBy({
  review,
  onLink,
}: {
  review: LiftReview;
  onLink: (linking: Linking) => void;
}): ReactElement {
  const { workout, garminId, garminDurationS, markedAt, unlinked } = review;
  const empty = workout === null && garminId === null && markedAt === null;
  return (
    <section aria-label="Recorded by" className="card linked-session">
      <div className="section-head section-head--inset">
        <h2 className="label">Recorded by</h2>
      </div>
      {empty && <p className="muted">Nothing has recorded this session yet.</p>}
      <ul className="lift-sources">
        {workout !== null && (
          <li>
            <b>Done in Hevy · {workout.title}</b>
            <span className="muted">
              {formatDateClock(workout.startedAt)} ·{" "}
              {minutesBetween(workout.startedAt, workout.endedAt)} min
            </span>
            <button
              type="button"
              className="button lift-sources__button"
              onClick={() => {
                onLink({ workout, sessionId: null });
              }}
            >
              Change link
            </button>
          </li>
        )}
        {garminId !== null && (
          <li>
            <Link to={`/activities/${String(garminId)}`}>
              Garmin strength activity
            </Link>
            <span className="muted">
              {Math.round((garminDurationS ?? 0) / 60)} min
              {workout !== null && " · the same session, counted once"}
            </span>
          </li>
        )}
        {markedAt !== null && (
          <li>
            <b>Marked by you</b>
            <span className="muted">{formatDateClock(markedAt)}</span>
          </li>
        )}
      </ul>
      {unlinked.length > 0 && (
        <>
          <h3 className="label">Hevy workouts of this week with no link</h3>
          <ul className="lift-sources">
            {unlinked.map((other) => (
              <li key={other.id}>
                <b>{other.title}</b>
                <span className="muted">
                  {formatDateClock(other.startedAt)} ·{" "}
                  {minutesBetween(other.startedAt, other.endedAt)} min
                </span>
                <button
                  type="button"
                  className="button lift-sources__button"
                  onClick={() => {
                    onLink({ workout: other, sessionId: review.sessionId });
                  }}
                >
                  Link here
                </button>
              </li>
            ))}
          </ul>
        </>
      )}
    </section>
  );
}

interface LiftPageProps {
  plans: PlansClient;
  hevy: HevyClient;
}

/** A lifting session of the active plan: what recorded it, and planned against done for each
 * exercise. With no Hevy workout, the plan only. */
export function LiftPage({ plans, hevy }: LiftPageProps): ReactElement {
  const { sessionId: param } = useParams();
  const sessionId = Number(param);
  const unit = useSettings().units.weight;
  const [state, setState] = useState<PageState>({ kind: "loading" });
  const [linking, setLinking] = useState<Linking | null>(null);
  // A saved link loads the page again. The old page shows until the new one comes.
  const [reloads, setReloads] = useState(0);

  useEffect(() => {
    let active = true;
    Promise.all([plans.get(), hevy.review(sessionId)]).then(
      ([all, review]) => {
        if (!active) return;
        const lift = all.active?.lifts.find((l) => l.id === sessionId);
        setState(
          lift === undefined
            ? { kind: "error", message: GONE }
            : { kind: "ready", lift, review },
        );
      },
      (failure: unknown) => {
        if (active) setState({ kind: "error", message: messageOf(failure) });
      },
    );
    return () => {
      active = false;
    };
  }, [plans, hevy, sessionId, reloads]);

  if (state.kind !== "ready") {
    return (
      <>
        <BackLink />
        {state.kind === "loading" ? (
          <p className="muted">Loading…</p>
        ) : (
          <p role="alert">{state.message}</p>
        )}
      </>
    );
  }
  const { lift, review } = state;
  return (
    <>
      <header className="lift-page__head">
        <div>
          <p className="label">
            <BackLink /> / {formatDay(lift.on).replace(",", "")} · Lifting
          </p>
          <h1 className="page-title">
            {lift.description || "Lifting"} · {liftSummary(lift)}
          </h1>
        </div>
        <SessionChip state={lift.state} labels="activity" />
      </header>
      <RecordedBy review={review} onLink={setLinking} />
      {linking !== null && (
        <WorkoutLinkDialog
          workout={linking.workout}
          sessionId={linking.sessionId}
          hevy={hevy}
          onClose={() => {
            setLinking(null);
          }}
          onSaved={() => {
            setReloads((count) => count + 1);
          }}
        />
      )}
      <LiftRoutine lift={lift} />
      <section aria-label="Planned against done" className="card card--flush">
        <div className="section-head">
          <h2 className="label">
            {review.workout === null ? "Planned" : "Planned → done in Hevy"}
          </h2>
        </div>
        <div className="lift-page__scroll">
          {review.workout === null ? (
            <PlanTable exercises={lift.exercises} unit={unit} />
          ) : (
            <ResultTable results={review.exercises} unit={unit} />
          )}
        </div>
      </section>
    </>
  );
}

function BackLink(): ReactElement {
  return <Link to="/plan">Plan</Link>;
}
