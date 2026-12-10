import { useEffect, useState } from "react";
import type { ReactElement } from "react";
import { Link, useNavigate, useParams } from "react-router";

import type {
  LapSteps,
  LapStepsClient,
  ReviewLap,
  RunReview,
  RunReviewClient,
} from "../api";
import { formatDistance, formatPace } from "../format";
import { useSettings } from "../settings";
import { lapNames } from "./LapSteps";

type PageState =
  | { kind: "loading" }
  | { kind: "ready"; review: RunReview; lapSteps: LapSteps }
  | { kind: "error"; message: string };

function messageOf(failure: unknown): string {
  return failure instanceof Error ? failure.message : "Unknown error.";
}

/** The step of each lap to start from: the review's matching, else each lap in turn, with the
 * laps past the last step in it. */
export function startingMatching(lapSteps: LapSteps, laps: number): number[] {
  if (lapSteps.matching.length === laps) return lapSteps.matching;
  const last = lapSteps.steps.length - 1;
  return Array.from({ length: laps }, (_, index) => Math.min(index, last));
}

/** The steps a lap may move to: from the step of the lap before to the step of the lap after,
 * so that the steps stay in order. */
export function choicesOf(
  matching: number[],
  index: number,
  steps: number,
): number[] {
  const low = index > 0 ? (matching[index - 1] ?? 0) : 0;
  const high =
    index < matching.length - 1
      ? (matching[index + 1] ?? steps - 1)
      : steps - 1;
  return Array.from({ length: high - low + 1 }, (_, offset) => low + offset);
}

interface ChangeLapStepsProps {
  getReview: RunReviewClient;
  lapStepsClient: LapStepsClient;
}

/** Change the laps of each step of a hard session by hand: a step picker on each lap. */
export function ChangeLapSteps({
  getReview,
  lapStepsClient,
}: ChangeLapStepsProps): ReactElement {
  const { garminId: param } = useParams();
  const garminId = Number(param);
  const navigate = useNavigate();
  const unit = useSettings().units.distance;
  const [state, setState] = useState<PageState>({ kind: "loading" });
  const [matching, setMatching] = useState<number[]>([]);
  const [busy, setBusy] = useState(false);
  const [failure, setFailure] = useState<string | null>(null);
  const back = `/activities/${String(garminId)}`;

  useEffect(() => {
    let active = true;
    getReview(garminId).then(
      (review) => {
        if (!active) return;
        const { lapSteps } = review;
        if (lapSteps === null) {
          setState({
            kind: "error",
            message: "This run has no steps to match its laps to.",
          });
          return;
        }
        setMatching(startingMatching(lapSteps, review.laps.length));
        setState({ kind: "ready", review, lapSteps });
      },
      (error: unknown) => {
        if (active) setState({ kind: "error", message: messageOf(error) });
      },
    );
    return () => {
      active = false;
    };
  }, [getReview, garminId]);

  if (state.kind !== "ready") {
    return (
      <>
        <Link to={back}>Run review</Link>
        {state.kind === "loading" ? (
          <p className="muted">Loading…</p>
        ) : (
          <p role="alert">{state.message}</p>
        )}
      </>
    );
  }
  const { review, lapSteps } = state;
  const { steps } = lapSteps;

  const change = (save: () => Promise<RunReview>): void => {
    setBusy(true);
    setFailure(null);
    save().then(
      () => {
        void navigate(back);
      },
      (error: unknown) => {
        setBusy(false);
        setFailure(messageOf(error));
      },
    );
  };

  return (
    <>
      <header>
        <p className="label">
          <Link to={back}>{review.activity.name}</Link> / Laps by step
        </p>
        <h1 className="page-title">Change laps of steps</h1>
        <p className="muted">
          Pick the step of each lap. A lap can move to the step before or after
          it, so the steps stay in order.
        </p>
      </header>
      {steps.map((step, stepIndex) => {
        const positions = matching.flatMap((leg, index) =>
          leg === stepIndex ? [index] : [],
        );
        const own = positions.flatMap((index) => review.laps[index] ?? []);
        const meters = own.reduce((sum, lap) => sum + lap.distanceM, 0);
        const seconds = own.reduce((sum, lap) => sum + lap.timerS, 0);
        return (
          // Steps have no id, and their order never changes.
          <section
            key={stepIndex}
            aria-label={step.name}
            className="card card--flush change-laps"
          >
            <div className="section-head change-laps__head">
              <h2 className="change-laps__name">{step.name}</h2>
              <span className="change-laps__pace">
                {meters > 0 ? formatPace(seconds, meters, unit) : "—"}
              </span>
              <span className="muted">
                {formatDistance(meters, unit)} of{" "}
                {formatDistance(step.plannedM, unit)} {unit} ·{" "}
                {lapNames(positions)}
              </span>
            </div>
            {positions.map((index) => (
              <LapPicker
                key={index}
                index={index}
                lap={review.laps[index]}
                choices={choicesOf(matching, index, steps.length)}
                names={steps.map((s) => s.name)}
                value={matching[index] ?? 0}
                onPick={(leg) => {
                  setMatching((current) =>
                    current.map((old, at) => (at === index ? leg : old)),
                  );
                }}
              />
            ))}
          </section>
        );
      })}
      {failure !== null && <p role="alert">{failure}</p>}
      <div className="change-laps__actions">
        <Link to={back} className="button">
          Cancel
        </Link>
        <button
          type="button"
          className="button button--primary"
          disabled={busy}
          onClick={() => {
            change(() => lapStepsClient.save(garminId, matching));
          }}
        >
          Save
        </button>
        {lapSteps.match === "manual" && (
          <button
            type="button"
            className="button"
            disabled={busy}
            onClick={() => {
              change(() => lapStepsClient.reset(garminId));
            }}
          >
            Reset to automatic
          </button>
        )}
      </div>
    </>
  );
}

function LapPicker({
  index,
  lap,
  choices,
  names,
  value,
  onPick,
}: {
  index: number;
  lap: ReviewLap | undefined;
  choices: number[];
  names: string[];
  value: number;
  onPick: (leg: number) => void;
}): ReactElement {
  const unit = useSettings().units.distance;
  const name = lap?.name ?? `Lap ${String(index + 1)}`;
  return (
    <div className="change-laps__lap">
      <label>
        <span>{name}</span>
        <select
          aria-label={`Step of ${name}`}
          value={value}
          onChange={(event) => {
            onPick(Number(event.target.value));
          }}
        >
          {choices.map((leg) => (
            <option key={leg} value={leg}>
              {names[leg]}
            </option>
          ))}
        </select>
      </label>
      <span>
        {lap === undefined ? "—" : formatDistance(lap.distanceM, unit)}
      </span>
      <span>
        {lap === undefined || lap.distanceM <= 0
          ? "—"
          : formatPace(lap.timerS, lap.distanceM, unit)}
      </span>
    </div>
  );
}
