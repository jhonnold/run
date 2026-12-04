import { useState } from "react";
import type { ReactElement } from "react";
import { useNavigate } from "react-router";

import type {
  ActivitiesClient,
  BuildsClient,
  PaceZonesClient,
  PlansClient,
  PredictionsClient,
} from "../api";
import {
  EventFields,
  distanceOf,
  goalTooFast,
  toGoalEvent,
} from "../fields/EventFields";
import type { EventDraft } from "../fields/EventFields";
import { usePrediction } from "../prediction";
import { useBuild } from "./BuildStatus";
import { LogResultDialog } from "./LogResultDialog";
import { usePaceZones } from "./PaceZonesPanel";
import { PlanBuildDialog } from "./PlanBuildDialog";

/** The clients that step 7 needs to log a result and build a plan. */
export interface EventStepClients {
  paceZones: PaceZonesClient;
  activities: ActivitiesClient;
  plans: PlansClient;
  builds: BuildsClient;
  predictions: PredictionsClient;
}

interface EventStepProps {
  clients: EventStepClients;
  draft: EventDraft;
  onChange: (draft: EventDraft) => void;
  back: () => void;
}

const NOTHING = (): void => undefined;

/**
 * Step 7. Build my plan starts a plan build for the goal event and shows it in the build
 * dialog. A plan build needs pace zones, so with none the step offers to log a result.
 */
export function EventStep({
  clients,
  draft,
  onChange,
  back,
}: EventStepProps): ReactElement {
  const navigate = useNavigate();
  const [zones, setZones] = usePaceZones(clients.paceZones);
  const { build, started } = useBuild(clients.builds, NOTHING);
  const [logging, setLogging] = useState(false);
  const [open, setOpen] = useState(false);
  const [starting, setStarting] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const event = toGoalEvent(draft);
  const hasZones = zones.kind === "ready" && zones.zones !== null;
  // A result logged in this step changes the prediction.
  const prediction = usePrediction(
    clients.predictions,
    distanceOf(draft),
    zones,
  );

  function start(): void {
    if (event === null) return;
    setStarting(true);
    setError(null);
    clients.builds.start(event).then(
      (next) => {
        setStarting(false);
        started(next);
        setOpen(true);
      },
      (failure: unknown) => {
        setStarting(false);
        setError(failure instanceof Error ? failure.message : "Unknown error.");
      },
    );
  }

  return (
    <>
      <p className="intro">
        Pick a race, date and goal time. You get an event plan with a skeleton
        and a 2-week detail window.
      </p>
      <EventFields
        value={draft}
        onChange={onChange}
        prediction={prediction}
        onKeep={start}
        busy={starting}
      />
      {zones.kind === "ready" && zones.zones === null && (
        <section className="row row--warn" aria-label="Pace zones">
          <span className="row__text">
            <span className="row__title">No pace zones yet</span>
            <span className="muted">
              The plan sets the pace of each session from your pace zones. Log a
              race or time trial first.
            </span>
          </span>
          <button
            type="button"
            className="button"
            onClick={() => {
              setLogging(true);
            }}
          >
            Log a race or time trial
          </button>
        </section>
      )}
      {zones.kind === "error" && (
        <p role="alert" className="form-error">
          {zones.message}
        </p>
      )}
      {error !== null && (
        <p role="alert" className="form-error plan-error">
          {error}
        </p>
      )}
      {logging && zones.kind === "ready" && (
        <LogResultDialog
          client={clients.paceZones}
          activities={clients.activities}
          current={zones.zones}
          onClose={() => {
            setLogging(false);
          }}
          onSaved={(saved) => {
            setZones(saved);
            setLogging(false);
          }}
        />
      )}
      {open && build !== null && (
        <PlanBuildDialog
          build={build}
          builds={clients.builds}
          plans={clients.plans}
          onStarted={started}
          onClose={() => {
            setOpen(false);
            // A build in the background goes on, and the Plan page follows it.
            if (build.state === "running") void navigate("/plan");
          }}
          onRejected={() => {
            setOpen(false);
          }}
        />
      )}
      <div className="setup__actions">
        <button type="button" className="button" onClick={back}>
          Back
        </button>
        <div className="row__actions">
          <button
            type="button"
            className="button"
            onClick={() => {
              void navigate("/");
            }}
          >
            Skip for now
          </button>
          <button
            type="button"
            className="button button--primary"
            disabled={
              event === null ||
              !hasZones ||
              starting ||
              goalTooFast(event, prediction)
            }
            onClick={start}
          >
            Build my plan
          </button>
        </div>
      </div>
    </>
  );
}
