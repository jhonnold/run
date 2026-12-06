import { useEffect, useState } from "react";
import type { ReactElement } from "react";

import type { Niggle } from "../api";
import { useSick } from "../sick";

const asError = (failure: unknown): Error =>
  failure instanceof Error ? failure : new Error("Unknown error.");

/** Every niggle, newest first, read again after each entry is saved. Null while it loads, and
 * the error when it fails to load. */
export function useNiggles(): Niggle[] | Error | null {
  const { niggles, version } = useSick();
  const [list, setList] = useState<Niggle[] | Error | null>(null);
  useEffect(() => {
    let active = true;
    niggles.list().then(
      (loaded) => {
        if (active) setList(loaded.niggles);
      },
      (failure: unknown) => {
        if (active) setList(asError(failure));
      },
    );
    return () => {
      active = false;
    };
  }, [niggles, version]);
  return list;
}

/** Each open niggle as a health card: its day count, severity and limits, and the actions to
 * update its severity or mark it resolved. Nothing while no niggle is open. */
export function NiggleCards({
  niggles,
}: {
  niggles: Niggle[] | Error | null;
}): ReactElement | null {
  const { open } = useSick();
  if (niggles instanceof Error) {
    return (
      <section className="card" aria-label="Niggles">
        <p role="alert" className="form-error">
          {niggles.message}
        </p>
      </section>
    );
  }
  const opened = (niggles ?? []).filter((n) => n.resolvedOn === null);
  if (opened.length === 0) return null;
  return (
    <>
      {opened.map((niggle) => (
        <section
          key={niggle.id}
          className="card sick-card"
          aria-label={`${niggle.name} niggle`}
        >
          <span className="label">Niggle · Day {niggle.days}</span>
          <h2 className="sick-card__title">
            {niggle.name} · {niggle.severity} of 10
          </h2>
          <ul className="niggle-limits" aria-label="Limits">
            {niggle.limits.map((line) => (
              <li key={line}>{line}</li>
            ))}
          </ul>
          <div className="disruption-actions">
            <button
              type="button"
              className="button"
              onClick={() => {
                open({ niggle });
              }}
            >
              Update severity
            </button>
            <button
              type="button"
              className="button"
              onClick={() => {
                open({ niggle, resolve: true });
              }}
            >
              Mark resolved
            </button>
          </div>
        </section>
      ))}
    </>
  );
}
