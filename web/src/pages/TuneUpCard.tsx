import { useState } from "react";
import type { ReactElement } from "react";

import type { BuildsClient, PlanBuild, TuneUpRace } from "../api";
import { distanceName, formatDay } from "../format";
import { useSettings } from "../settings";
import { useSync } from "../sync";
import { isoDate, weekStart } from "../weeks";

interface TuneUpCardProps {
  races: TuneUpRace[];
  builds: BuildsClient;
  /**
   * The runner can remove a race: the plan is the active event plan, and nothing is pending. A
   * race in a week that has started stays.
   */
  editable: boolean;
  onStarted: (build: PlanBuild) => void;
}

/** The tune-up races of an event plan. Removing one asks first, then rebuilds the plan. */
export function TuneUpCard({
  races,
  builds,
  editable,
  onStarted,
}: TuneUpCardProps): ReactElement {
  const unit = useSettings().units.distance;
  const nextMonday = isoDate(weekStart(useSync().now, -1));
  const [asking, setAsking] = useState<TuneUpRace | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  function remove(race: TuneUpRace): void {
    setBusy(true);
    setError(null);
    builds.saveTuneUps(races.filter((item) => item !== race)).then(
      (build) => {
        setBusy(false);
        setAsking(null);
        onStarted(build);
      },
      (failure: unknown) => {
        setBusy(false);
        setError(failure instanceof Error ? failure.message : "Unknown error.");
      },
    );
  }

  return (
    <section className="card" aria-label="Tune-up races">
      <span className="label">Tune-up races</span>
      {races.length === 0 && <p className="muted">No tune-up races.</p>}
      <ul className="tune-ups">
        {races.map((race) => (
          <li key={race.runOn} className="row">
            <span className="row__text">
              {`${race.name} · ${distanceName(race.distanceM, unit)} · ${formatDay(race.runOn).replace(",", "")} · fixed session`}
            </span>
            {editable && race.runOn >= nextMonday && (
              <span className="row__actions">
                {asking === race ? (
                  <>
                    <button
                      type="button"
                      className="button"
                      disabled={busy}
                      onClick={() => {
                        setAsking(null);
                      }}
                    >
                      Keep
                    </button>
                    <button
                      type="button"
                      className="button button--primary"
                      disabled={busy}
                      onClick={() => {
                        remove(race);
                      }}
                    >
                      Remove and rebuild
                    </button>
                  </>
                ) : (
                  <button
                    type="button"
                    className="button"
                    disabled={busy}
                    onClick={() => {
                      setAsking(race);
                      setError(null);
                    }}
                  >
                    Remove
                  </button>
                )}
              </span>
            )}
          </li>
        ))}
      </ul>
      {error !== null && (
        <p role="alert" className="form-error plan-error">
          {error}
        </p>
      )}
    </section>
  );
}
