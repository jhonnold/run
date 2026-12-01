import type { ReactElement } from "react";
import { useNavigate, useSearchParams } from "react-router";

import { useGarmin } from "../garmin";
import { GarminKeyForm } from "../shell/GarminKeyForm";

const STEPS = [
  "Connect Garmin",
  "Units",
  "Weekly template",
  "Home gym",
  "Exercises",
  "Baseline",
  "Event or maintenance",
] as const;

/** The steps that are built. The later ones come with their tickets. */
const BUILT_STEPS = 1;

/** Move to the step before, or to the next step once this one is done. */
export interface StepMoves {
  back?: (() => void) | undefined;
  next: () => void;
}

/** The setup wizard. The step is kept in `?step=`, and every step after 1 needs Garmin. */
export function Setup(): ReactElement {
  const { state } = useGarmin();
  const connected = state.kind === "ready" && state.connection.connected;
  const [params, setParams] = useSearchParams();
  const navigate = useNavigate();
  const wanted = Number(params.get("step") ?? "1");
  const open = (step: number): boolean =>
    step === 1 || (connected && step <= BUILT_STEPS);
  const step = Number.isInteger(wanted) && open(wanted) ? wanted : 1;
  const go = (to: number): void => {
    setParams({ step: String(to) });
  };
  const moves: StepMoves = {
    back:
      step > 1
        ? () => {
            go(step - 1);
          }
        : undefined,
    next: () => {
      if (step < BUILT_STEPS) go(step + 1);
      else void navigate("/");
    },
  };

  return (
    <div className="setup">
      <header className="setup__header">
        <span className="wordmark">RUN</span>
        <span className="muted">
          Setup · step {step} of {STEPS.length}
        </span>
      </header>
      <div className="setup__progress" aria-hidden="true">
        <div style={{ width: `${String((step / STEPS.length) * 100)}%` }} />
      </div>
      <div className="setup__body">
        <nav aria-label="Setup steps">
          <ol className="setup__steps">
            {STEPS.map((label, index) => {
              const number = index + 1;
              return (
                <li key={label}>
                  <button
                    type="button"
                    className="setup__step"
                    aria-current={number === step ? "step" : undefined}
                    disabled={!open(number)}
                    onClick={() => {
                      go(number);
                    }}
                  >
                    <span
                      className={
                        number < step
                          ? "setup__dot setup__dot--done"
                          : "setup__dot"
                      }
                    >
                      {number}
                    </span>
                    {label}
                  </button>
                </li>
              );
            })}
          </ol>
        </nav>
        <main className="setup__main">
          <div>
            <p className="label">Step {step}</p>
            <h1 className="page-title">{STEPS[step - 1]}</h1>
          </div>
          {step === 1 && <GarminStep moves={moves} connected={connected} />}
        </main>
      </div>
    </div>
  );
}

function GarminStep({
  moves,
  connected,
}: {
  moves: StepMoves;
  connected: boolean;
}): ReactElement {
  return (
    <>
      <p className="intro">
        The app reads your activities and health data through Garmin&apos;s
        official Personal API. It never sends anything to your watch. Create a
        key in the Garmin developer portal and paste it here.
      </p>
      <GarminKeyForm />
      <StepActions moves={moves} canContinue={connected} />
    </>
  );
}

interface StepActionsProps {
  moves: StepMoves;
  canContinue: boolean;
  busy?: boolean;
}

/** Back and Continue at the foot of a step. */
export function StepActions({
  moves,
  canContinue,
  busy = false,
}: StepActionsProps): ReactElement {
  return (
    <div className="setup__actions">
      <button
        type="button"
        className="button"
        disabled={moves.back === undefined || busy}
        onClick={moves.back}
      >
        Back
      </button>
      <button
        type="button"
        className="button button--primary"
        disabled={!canContinue || busy}
        onClick={moves.next}
      >
        {busy ? "Saving…" : "Continue"}
      </button>
    </div>
  );
}
