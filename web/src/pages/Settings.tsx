import { useEffect, useState } from "react";
import type { ReactElement } from "react";

import type { ClaudeClient, ClaudeStatus, Units } from "../api";
import { UnitsFields } from "../fields/UnitsFields";
import { WeeklyTemplateFields } from "../fields/WeeklyTemplateFields";
import { formatDate } from "../format";
import type { GarminState } from "../garmin";
import { useGarmin } from "../garmin";
import {
  useExerciseListDraft,
  useHomeGymDraft,
  useSave,
  useSettings,
  useWeeklyTemplateDraft,
} from "../settings";
import { GarminKeyForm } from "../shell/GarminKeyForm";
import { ExerciseListSection, HomeGymSection } from "./LiftingSettings";

interface SettingsProps {
  claude: ClaudeClient;
}

export function Settings({ claude }: SettingsProps): ReactElement {
  const { state } = useGarmin();
  const settings = useSettings();
  const [unitsDraft, setUnitsDraft] = useState<Units | null>(null);
  const units = unitsDraft ?? settings.units;
  const [template, setTemplate] = useWeeklyTemplateDraft();
  const [homeGym, setHomeGym] = useHomeGymDraft();
  const [exercises, setExercises] = useExerciseListDraft();
  const { busy, error, save } = useSave();
  const [saved, setSaved] = useState(false);
  const ready =
    template.kind === "ready" &&
    homeGym.kind === "ready" &&
    exercises.kind === "ready";

  function saveChanges(): void {
    if (!ready) return;
    const { client } = settings;
    setSaved(false);
    save(
      async () => {
        await client.saveWeeklyTemplate(template.value);
        await settings.saveUnits(units);
        setHomeGym(await client.saveHomeGym(homeGym.value));
        const approved = exercises.value
          .filter((exercise) => exercise.approved)
          .map((exercise) => exercise.key);
        // The new gear can change the suggestions, so show the list that comes back.
        setExercises(await client.saveApprovedExercises(approved));
      },
      () => {
        setSaved(true);
      },
    );
  }

  return (
    <>
      <header className="page-header">
        <h1 className="page-title">Settings</h1>
        <div className="toolbar">
          {saved && (
            <span role="status" className="muted">
              Saved
            </span>
          )}
          <button
            type="button"
            className="button button--primary"
            disabled={busy || !ready}
            onClick={saveChanges}
          >
            {busy ? "Saving…" : "Save changes"}
          </button>
        </div>
      </header>
      {error !== null && (
        <p role="alert" className="form-error">
          {error}
        </p>
      )}
      <section className="card" aria-labelledby="connections">
        <h2 id="connections" className="label">
          Connections
        </h2>
        <GarminRow state={state} />
        <ClaudeRow client={claude} />
      </section>
      <section className="card" aria-labelledby="units">
        <h2 id="units" className="label">
          Units
        </h2>
        <UnitsFields
          value={units}
          onChange={(next) => {
            setUnitsDraft(next);
            setSaved(false);
          }}
        />
      </section>
      <section className="card" aria-labelledby="weekly-template">
        <h2 id="weekly-template" className="label">
          Weekly template
        </h2>
        {template.kind === "loading" && <p className="muted">Loading…</p>}
        {template.kind === "error" && (
          <p role="alert" className="form-error">
            {template.message}
          </p>
        )}
        {template.kind === "ready" && (
          <WeeklyTemplateFields
            value={template.value}
            onChange={(next) => {
              setTemplate(next);
              setSaved(false);
            }}
          />
        )}
      </section>
      <HomeGymSection
        state={homeGym}
        onChange={(next) => {
          setHomeGym(next);
          setSaved(false);
        }}
      />
      <ExerciseListSection
        state={exercises}
        onChange={(next) => {
          setExercises(next);
          setSaved(false);
        }}
      />
    </>
  );
}

function GarminRow({ state }: { state: GarminState }): ReactElement {
  const [replacing, setReplacing] = useState(false);
  const warn = state.kind === "ready" && state.connection.expiresSoon;
  const connected = state.kind === "ready" && state.connection.connected;
  return (
    <div className={warn ? "row row--warn" : "row"}>
      <div className="row__text">
        <span className="row__title">Garmin Connect · Personal API</span>
        <GarminSummary state={state} />
      </div>
      {state.kind === "ready" && (
        <div className="row__actions">
          <span className={warn ? "chip chip--warn" : "chip"}>
            {connected ? "Connected" : "Not connected"}
          </span>
          {!replacing && (
            <button
              type="button"
              className="button"
              onClick={() => {
                setReplacing(true);
              }}
            >
              {connected ? "Replace key" : "Add key"}
            </button>
          )}
        </div>
      )}
      {replacing && (
        <GarminKeyForm
          onConnected={() => {
            setReplacing(false);
          }}
        />
      )}
    </div>
  );
}

function GarminSummary({ state }: { state: GarminState }): ReactElement {
  switch (state.kind) {
    case "loading":
      return <span className="muted">Checking the connection…</span>;
    case "error":
      return <span role="alert">{state.message}</span>;
    case "ready": {
      const { expiresOn } = state.connection;
      if (expiresOn === null) {
        return <span className="muted">No API key yet.</span>;
      }
      return (
        <span className="muted">
          Connected · key expires {formatDate(expiresOn)}
        </span>
      );
    }
  }
}

type ClaudeState =
  | { kind: "loading" }
  | { kind: "ready"; status: ClaudeStatus }
  | { kind: "error"; message: string };

function ClaudeRow({ client }: { client: ClaudeClient }): ReactElement {
  const [state, setState] = useState<ClaudeState>({ kind: "loading" });

  useEffect(() => {
    let active = true;
    client.get().then(
      (status) => {
        if (active) setState({ kind: "ready", status });
      },
      (error: unknown) => {
        if (active) {
          const message =
            error instanceof Error ? error.message : "Unknown error.";
          setState({ kind: "error", message });
        }
      },
    );
    return () => {
      active = false;
    };
  }, [client]);

  const loggedIn = state.kind === "ready" && state.status.loggedIn;
  const warn = state.kind !== "loading" && !loggedIn;
  return (
    <div className={warn ? "row row--warn" : "row"}>
      <div className="row__text">
        <span className="row__title">Claude · Agent SDK</span>
        <ClaudeSummary state={state} />
      </div>
      {state.kind === "ready" && (
        <div className="row__actions">
          <span className={loggedIn ? "chip" : "chip chip--warn"}>
            {loggedIn ? "Logged in" : "Not logged in"}
          </span>
        </div>
      )}
    </div>
  );
}

function ClaudeSummary({ state }: { state: ClaudeState }): ReactElement {
  switch (state.kind) {
    case "loading":
      return <span className="muted">Checking the login…</span>;
    case "error":
      return <span role="alert">{state.message}</span>;
    case "ready": {
      const { loggedIn, expiresAt, calls7Days } = state.status;
      if (!loggedIn) {
        return (
          <span className="muted">
            Run <code>claude auth login</code> on the host.
          </span>
        );
      }
      const calls = `${String(calls7Days)} ${calls7Days === 1 ? "call" : "calls"} this week`;
      const expires =
        expiresAt === null
          ? ""
          : ` · expires ${formatDate(expiresAt.slice(0, 10))}`;
      return (
        <span className="muted">
          CLI login{expires} · {calls} · uses your subscription limits
        </span>
      );
    }
  }
}
