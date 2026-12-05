import type { ReactElement } from "react";

import { formatDay } from "../format";
import { useSick } from "../sick";
import { useSync } from "../sync";
import { fromIsoDate, isoDate } from "../weeks";

const DAY_MS = 86_400_000;

/** The open sick entry as a card: its day, since when, and "I'm well again". Nothing while no
 * sick entry is open. Today, the Plan page and the Disruptions page show it. */
export function SickCard(): ReactElement | null {
  const { sick, open } = useSick();
  const today = isoDate(useSync().now);
  const entry = sick?.open ?? null;
  if (entry === null) return null;
  const day = Math.round(
    (fromIsoDate(today).getTime() - fromIsoDate(entry.startsOn).getTime()) /
      DAY_MS,
  );
  return (
    <section className="card sick-card" aria-label="Sick entry">
      <span className="label">Sick · Day {day + 1}</span>
      <h2 className="sick-card__title">
        Since {formatDay(entry.startsOn).replace(",", "")}
      </h2>
      <p className="muted">
        All sessions stopped: each day&apos;s sessions are skipped when the day
        comes.
      </p>
      <button
        type="button"
        className="button button--primary"
        onClick={() => {
          open("well");
        }}
      >
        I&apos;m well again
      </button>
    </section>
  );
}
