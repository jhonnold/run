import { useState } from "react";
import type { ReactElement } from "react";

import type { Units } from "../api";
import { UnitsFields } from "../fields/UnitsFields";
import { WeeklyTemplateFields } from "../fields/WeeklyTemplateFields";
import { formatDate } from "../format";
import type { GarminState } from "../garmin";
import { useGarmin } from "../garmin";
import { useSave, useSettings, useWeeklyTemplateDraft } from "../settings";
import { GarminKeyForm } from "../shell/GarminKeyForm";

export function Settings(): ReactElement {
  const { state } = useGarmin();
  const settings = useSettings();
  const [unitsDraft, setUnitsDraft] = useState<Units | null>(null);
  const units = unitsDraft ?? settings.units;
  const [template, setTemplate] = useWeeklyTemplateDraft();
  const { busy, error, save } = useSave();
  const [saved, setSaved] = useState(false);

  function saveChanges(): void {
    if (template.kind !== "ready") return;
    setSaved(false);
    save(
      async () => {
        await settings.client.saveWeeklyTemplate(template.template);
        await settings.saveUnits(units);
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
            disabled={busy || template.kind !== "ready"}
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
            value={template.template}
            onChange={(next) => {
              setTemplate(next);
              setSaved(false);
            }}
          />
        )}
      </section>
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
