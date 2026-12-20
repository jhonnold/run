import { useEffect, useId, useState } from "react";
import type { ReactElement } from "react";
import { Link } from "react-router";

import type {
  ClaudeClient,
  ClaudeStatus,
  DistanceUnit,
  PlansClient,
  RebuildOutcome,
  RecoveryLength,
  SettingsClient,
  Units,
  Weekday,
} from "../api";
import { RECOVERY_LENGTHS, WEEKDAYS } from "../api";
import { TargetField, parseTarget, targetText } from "../fields/TargetField";
import { UnitsFields } from "../fields/UnitsFields";
import { WeeklyTemplateFields } from "../fields/WeeklyTemplateFields";
import { formatDate } from "../format";
import type { GarminState } from "../garmin";
import { useGarmin } from "../garmin";
import {
  useExerciseListDraft,
  useHomeGymDraft,
  useRestTimersDraft,
  useSave,
  useSettings,
  useWeeklyTemplateDraft,
} from "../settings";
import { GarminKeyForm } from "../shell/GarminKeyForm";
import { HevyRow } from "./HevyRow";
import {
  ExerciseListSection,
  HomeGymSection,
  RestTimersSection,
} from "./LiftingSettings";

interface SettingsProps {
  claude: ClaudeClient;
  plans: PlansClient;
}

export function Settings({ claude, plans }: SettingsProps): ReactElement {
  const { state } = useGarmin();
  const settings = useSettings();
  const [unitsDraft, setUnitsDraft] = useState<Units | null>(null);
  const units = unitsDraft ?? settings.units;
  const [template, setTemplate] = useWeeklyTemplateDraft();
  const [homeGym, setHomeGym] = useHomeGymDraft();
  const [exercises, setExercises] = useExerciseListDraft();
  const [restTimers, setRestTimers] = useRestTimersDraft();
  const { busy, error, save } = useSave();
  /** The status after a save: what the new weekly template did to the plan, or "Saved". */
  const [saved, setSaved] = useState<string | null>(null);
  const ready =
    template.kind === "ready" &&
    homeGym.kind === "ready" &&
    exercises.kind === "ready" &&
    restTimers.kind === "ready";

  function saveChanges(): void {
    if (!ready) return;
    const { client } = settings;
    setSaved(null);
    let outcome: RebuildOutcome = "unchanged";
    save(
      async () => {
        outcome = (await client.saveWeeklyTemplate(template.value)).rebuild;
        await settings.saveUnits(units);
        setHomeGym(await client.saveHomeGym(homeGym.value));
        const approved = exercises.value
          .filter((exercise) => exercise.approved)
          .map((exercise) => exercise.key);
        // The new gear can change the suggestions, so show the list that comes back.
        setExercises(await client.saveApprovedExercises(approved));
        setRestTimers(await client.saveRestTimers(restTimers.value));
      },
      () => {
        setSaved(TEMPLATE_OUTCOMES[outcome] ?? "Saved");
      },
    );
  }

  return (
    <>
      <header className="page-header">
        <h1 className="page-title">Settings</h1>
        <div className="toolbar">
          {saved !== null && (
            <span role="status" className="muted">
              {saved}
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
        <HevyRow />
      </section>
      <section className="card" aria-labelledby="units">
        <h2 id="units" className="label">
          Units
        </h2>
        <UnitsFields
          value={units}
          onChange={(next) => {
            setUnitsDraft(next);
            setSaved(null);
          }}
        />
        <ChoiceField
          client={settings.client}
          label="Week starts on"
          note="Records page weeks only. Plan weeks start on Monday."
          choices={WEEKDAYS}
          names={DAY_NAMES}
          load={loadWeekStart}
          save={saveWeekStart}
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
              setSaved(null);
            }}
          />
        )}
      </section>
      <MaintenanceSection
        client={plans}
        settings={settings.client}
        unit={settings.units.distance}
      />
      <HomeGymSection
        state={homeGym}
        onChange={(next) => {
          setHomeGym(next);
          setSaved(null);
        }}
      />
      <ExerciseListSection
        state={exercises}
        onChange={(next) => {
          setExercises(next);
          setSaved(null);
        }}
      />
      <RestTimersSection
        state={restTimers}
        onChange={(next) => {
          setRestTimers(next);
          setSaved(null);
        }}
      />
    </>
  );
}

type TargetState =
  | { kind: "loading" }
  | { kind: "ready"; savedM: number | null }
  | { kind: "error"; message: string };

/** What a saved target did, and what the runner can do next. `unchanged` did nothing. */
const OUTCOMES: Record<RebuildOutcome, string | null> = {
  started:
    "Saved. Claude rebuilds the weeks that have not started. The new plan waits for your approval on the Plan page.",
  plan_pending:
    "Saved. A new plan already waits for your approval, so your maintenance plan keeps its target for now. Approve or reject the new plan on the Plan page.",
  build_running:
    "Saved. A plan build runs now, so your maintenance plan keeps its target for now. Follow the build on the Plan page.",
  no_maintenance_plan: "Saved. Your next maintenance plan holds this target.",
  no_plan: null,
  recovery: null,
  unchanged: null,
};

/** What a saved weekly template did to the active plan. `null` says only "Saved". */
const TEMPLATE_OUTCOMES: Record<RebuildOutcome, string | null> = {
  started:
    "Saved. Claude replans your plan from today with the new weekly template. The new plan waits for your approval on the Plan page.",
  plan_pending:
    "Saved. A new plan already waits for your approval, so your plan keeps its old days for now. Approve or reject the new plan on the Plan page.",
  build_running:
    "Saved. A plan build runs now, so your plan keeps its old days for now. Follow the build on the Plan page.",
  recovery:
    "Saved. Your maintenance plan after the recovery block follows the new weekly template.",
  no_maintenance_plan: null,
  no_plan: null,
  unchanged: null,
};

interface MaintenanceSectionProps {
  client: PlansClient;
  settings: SettingsClient;
  /** The saved distance unit, not the draft: the target is entered in it. */
  unit: DistanceUnit;
}

/**
 * The weekly volume target. A change rebuilds the weeks of the active maintenance plan that
 * have not started, so it saves on its own and says what it did.
 */
function MaintenanceSection({
  client,
  settings,
  unit,
}: MaintenanceSectionProps): ReactElement {
  const [state, setState] = useState<TargetState>({ kind: "loading" });
  // What the runner typed; null shows the saved target in the unit now.
  const [draft, setDraft] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [outcome, setOutcome] = useState<RebuildOutcome | null>(null);

  useEffect(() => {
    let active = true;
    client.target().then(
      (savedM) => {
        if (active) setState({ kind: "ready", savedM });
      },
      (failure: unknown) => {
        if (active) {
          const message =
            failure instanceof Error ? failure.message : "Unknown error.";
          setState({ kind: "error", message });
        }
      },
    );
    return () => {
      active = false;
    };
  }, [client]);

  const saved =
    state.kind === "ready" && state.savedM !== null
      ? targetText(state.savedM, unit)
      : "";
  const text = draft ?? saved;
  const meters = parseTarget(text, unit);

  function save(): void {
    if (meters === null) return;
    setBusy(true);
    setError(null);
    setOutcome(null);
    client.changeTarget(meters).then(
      (change) => {
        setBusy(false);
        setState({ kind: "ready", savedM: change.weeklyTargetM });
        setDraft(null);
        setOutcome(change.rebuild);
      },
      (failure: unknown) => {
        setBusy(false);
        setError(failure instanceof Error ? failure.message : "Unknown error.");
      },
    );
  }

  const status = outcome === null ? null : OUTCOMES[outcome];
  return (
    <section className="card" aria-labelledby="maintenance-plan">
      <h2 id="maintenance-plan" className="label">
        Maintenance plan
      </h2>
      <p className="muted">
        Used when you have no event. Easy runs, one long run, one light quality
        session and two lifting sessions each week.
      </p>
      {state.kind === "loading" && <p className="muted">Loading…</p>}
      {state.kind === "error" && (
        <p role="alert" className="form-error">
          {state.message}
        </p>
      )}
      {state.kind === "ready" && (
        <div className="target-save">
          <TargetField
            text={text}
            onChange={(next) => {
              setDraft(next);
              setOutcome(null);
            }}
            unit={unit}
            baselineM={null}
          />
          <button
            type="button"
            className="button"
            disabled={busy || meters === null || text.trim() === saved}
            onClick={save}
          >
            {busy ? "Saving…" : "Save target"}
          </button>
        </div>
      )}
      {status !== null && (
        <p role="status" className="muted">
          {status}
          {outcome !== "no_maintenance_plan" && (
            <>
              {" "}
              <Link to="/plan">Open the Plan page</Link>
            </>
          )}
        </p>
      )}
      {error !== null && (
        <p role="alert" className="form-error">
          {error}
        </p>
      )}
      <ChoiceField
        client={settings}
        label="Recovery block after an event"
        note="By distance: 1 week up to 10K, 2 weeks for longer events."
        choices={RECOVERY_LENGTHS}
        names={RECOVERY_LENGTH_NAMES}
        load={loadLength}
        save={saveLength}
      />
    </section>
  );
}

const RECOVERY_LENGTH_NAMES: Record<RecoveryLength, string> = {
  by_distance: "By distance",
  one_week: "1 week",
  two_weeks: "2 weeks",
};

const DAY_NAMES: Record<Weekday, string> = {
  monday: "Monday",
  tuesday: "Tuesday",
  wednesday: "Wednesday",
  thursday: "Thursday",
  friday: "Friday",
  saturday: "Saturday",
  sunday: "Sunday",
};

type ChoiceState<T> =
  | { kind: "loading" }
  | { kind: "ready"; value: T }
  | { kind: "error"; message: string };

const loadLength = (client: SettingsClient) => client.getRecoveryLength();
const saveLength = (client: SettingsClient, length: RecoveryLength) =>
  client.saveRecoveryLength(length);
const loadWeekStart = (client: SettingsClient) => client.getWeekStart();
const saveWeekStart = (client: SettingsClient, day: Weekday) =>
  client.saveWeekStart(day);

/** A setting of its own, picked from a list. It saves on change. */
function ChoiceField<T extends string>({
  client,
  label,
  note,
  choices,
  names,
  load,
  save: send,
}: {
  client: SettingsClient;
  label: string;
  note: string;
  choices: readonly T[];
  names: Record<T, string>;
  load: (client: SettingsClient) => Promise<T>;
  save: (client: SettingsClient, value: T) => Promise<T>;
}): ReactElement {
  const id = useId();
  const [state, setState] = useState<ChoiceState<T>>({ kind: "loading" });
  const [busy, setBusy] = useState(false);
  const [saved, setSaved] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let active = true;
    load(client).then(
      (value) => {
        if (active) setState({ kind: "ready", value });
      },
      (failure: unknown) => {
        const message =
          failure instanceof Error ? failure.message : "Unknown error.";
        if (active) setState({ kind: "error", message });
      },
    );
    return () => {
      active = false;
    };
  }, [client, load]);

  function save(value: T): void {
    setBusy(true);
    setSaved(false);
    setError(null);
    send(client, value).then(
      (next) => {
        setBusy(false);
        setState({ kind: "ready", value: next });
        setSaved(true);
      },
      (failure: unknown) => {
        setBusy(false);
        setError(failure instanceof Error ? failure.message : "Unknown error.");
      },
    );
  }

  return (
    <div className="field">
      <label htmlFor={`${id}-choice`}>{label}</label>
      {state.kind === "loading" && <p className="muted">Loading…</p>}
      {state.kind === "error" && (
        <p role="alert" className="form-error">
          {state.message}
        </p>
      )}
      {state.kind === "ready" && (
        <select
          id={`${id}-choice`}
          className="input"
          value={state.value}
          disabled={busy}
          onChange={(event) => {
            const value = choices.find((each) => each === event.target.value);
            if (value !== undefined) save(value);
          }}
        >
          {choices.map((choice) => (
            <option key={choice} value={choice}>
              {names[choice]}
            </option>
          ))}
        </select>
      )}
      <p className="muted">{note}</p>
      {saved && (
        <p role="status" className="muted">
          Saved
        </p>
      )}
      {error !== null && (
        <p role="alert" className="form-error">
          {error}
        </p>
      )}
    </div>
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
