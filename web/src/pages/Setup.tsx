import { useState } from "react";
import type { ReactElement } from "react";
import { useSearchParams } from "react-router";

import type { PlanKind, Units } from "../api";
import { useGarmin } from "../garmin";
import {
  useHomeGymDraft,
  useSettings,
  useWeeklyTemplateDraft,
} from "../settings";
import type { BaselineEdits } from "../fields/BaselineFields";
import { EMPTY_EVENT } from "../fields/EventFields";
import { GarminKeyForm } from "../shell/GarminKeyForm";
import { Logo } from "../shell/Logo";
import { useDocumentTitle } from "../title";
import {
  BaselineStep,
  ExercisesStep,
  HomeGymStep,
  TemplateStep,
  UnitsStep,
} from "./SetupSteps";
import { EventStep } from "./EventStep";
import type { EventStepClients } from "./EventStep";
import { StepActions } from "./StepActions";
import type { StepMoves } from "./StepActions";

/** Each step's name in the list, and its title on its page. */
const STEPS = [
  ["Connect Garmin", "Connect Garmin"],
  ["Units", "Units"],
  ["Weekly template", "Your normal week"],
  ["Home gym", "Home gym"],
  ["Exercises", "Approve exercises"],
  ["Baseline", "Check your baseline"],
  ["Event or maintenance", "What are you training for?"],
] as const;

/** The steps that are built. */
const BUILT_STEPS = 7;

/**
 * The setup wizard. The step is kept in `?step=`, and every step after 1 needs Garmin.
 * The wizard keeps the values of each step, so that Back and Continue do not lose them.
 */
export function Setup({
  clients,
}: {
  clients: EventStepClients;
}): ReactElement {
  useDocumentTitle("Setup");
  const { state } = useGarmin();
  const settings = useSettings();
  const [unitsDraft, setUnitsDraft] = useState<Units | null>(null);
  const [template, setTemplate] = useWeeklyTemplateDraft();
  const [homeGym, setHomeGym] = useHomeGymDraft();
  const [exerciseChanges, setExerciseChanges] = useState<
    ReadonlyMap<string, boolean>
  >(new Map());
  const [baselineEdits, setBaselineEdits] = useState<BaselineEdits>({});
  const [kind, setKind] = useState<PlanKind>("event");
  const [event, setEvent] = useState(EMPTY_EVENT);
  const [target, setTarget] = useState<string | null>(null);
  const connected = state.kind === "ready" && state.connection.connected;
  const [params, setParams] = useSearchParams();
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
      go(step + 1);
    },
  };

  return (
    <div className="setup">
      <header className="setup__header">
        <Logo className="logo--setup" />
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
            {STEPS.map(([label], index) => {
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
            <h1 className="page-title">{STEPS[step - 1]?.[1]}</h1>
          </div>
          {step === 1 && <GarminStep moves={moves} connected={connected} />}
          {step === 2 && (
            <UnitsStep
              units={unitsDraft ?? settings.units}
              onChange={setUnitsDraft}
              moves={moves}
            />
          )}
          {step === 3 && (
            <TemplateStep
              state={template}
              onChange={setTemplate}
              moves={moves}
            />
          )}
          {step === 4 && (
            <HomeGymStep state={homeGym} onChange={setHomeGym} moves={moves} />
          )}
          {step === 5 && (
            <ExercisesStep
              changes={exerciseChanges}
              onToggle={(key, approved) => {
                setExerciseChanges((changes) =>
                  new Map(changes).set(key, approved),
                );
              }}
              moves={moves}
            />
          )}
          {step === 6 && (
            <BaselineStep
              edits={baselineEdits}
              onEdit={(key, text) => {
                setBaselineEdits((edits) => ({ ...edits, [key]: text }));
              }}
              moves={moves}
            />
          )}
          {step === 7 && (
            <EventStep
              clients={clients}
              kind={kind}
              onKind={setKind}
              draft={event}
              onChange={setEvent}
              target={target}
              onTarget={setTarget}
              back={() => {
                go(6);
              }}
            />
          )}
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
