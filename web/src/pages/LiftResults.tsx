import type { ReactElement } from "react";

import type { WeightUnit } from "../api";
import { formatLoad } from "../format";
import type { DoneSet, ExerciseResult } from "../hevyApi";

function plural(count: number, word: string): string {
  return `${String(count)} ${word}${count === 1 ? "" : "s"}`;
}

/** "3 × 10 @ 50 lb", "2 × 12" for body weight, "3 × 20 s" for a timed exercise. */
export function plannedText(
  planned: { sets: number; reps: number; loadKg: number },
  timed: boolean,
  unit: WeightUnit,
): string {
  const reps = timed ? `${String(planned.reps)} s` : String(planned.reps);
  const load =
    planned.loadKg > 0 ? ` @ ${formatLoad(planned.loadKg, unit)}` : "";
  return `${String(planned.sets)} × ${reps}${load}`;
}

function amount(done: DoneSet, timed: boolean): number {
  return (timed ? done.durationS : done.reps) ?? 0;
}

/** The reps or seconds of a set in words: "—" when Hevy gave none. */
function amountText(done: DoneSet, timed: boolean): string {
  const value = timed ? done.durationS : done.reps;
  return value === null ? "—" : String(value);
}

/** "10 · 10 · 10 @ 50 lb", or each set with its load when the loads differ. */
function doneText(done: DoneSet[], timed: boolean, unit: WeightUnit): string {
  if (done.length === 0) return "—";
  const loads = done.map((one) =>
    one.weightKg === null || one.weightKg === 0
      ? ""
      : formatLoad(one.weightKg, unit),
  );
  const suffix = timed ? " s" : "";
  const first = loads[0] ?? "";
  if (loads.every((load) => load === first)) {
    const reps = done.map((one) => amountText(one, timed)).join(" · ");
    return `${reps}${suffix}${first === "" ? "" : ` @ ${first}`}`;
  }
  return done
    .map((one, index) => {
      const load = loads[index] ?? "";
      return `${amountText(one, timed)}${suffix}${load === "" ? "" : ` @ ${load}`}`;
    })
    .join(" · ");
}

/**
 * The result of one exercise in words. The outcome is the server's; the words only add what
 * was missing or extra.
 */
function resultText(result: ExerciseResult, swap: string | null): string {
  const { planned, done, timed, outcome } = result;
  if (outcome === "not_planned") {
    return swap === null ? "Not in the plan" : `Done in place of ${swap}`;
  }
  if (outcome === "not_done" || planned === null) {
    return swap === null ? "Not done" : `Swapped for ${swap}`;
  }
  if (outcome === "in_full") {
    const extra = done.length - planned.sets;
    return extra > 0 ? `In full · +${plural(extra, "set")}` : "In full";
  }
  if (done.length < planned.sets) {
    return `${plural(planned.sets - done.length, "set")} missing`;
  }
  const short = done
    .slice(0, planned.sets)
    .reduce(
      (sum, one) => sum + Math.max(0, planned.reps - amount(one, timed)),
      0,
    );
  if (short > 0)
    return timed ? `${String(short)} s short` : `${plural(short, "rep")} short`;
  return "Lighter than planned";
}

/** One row per exercise. A swap is named only when it is clear: one planned exercise not done
 * and one done exercise not in the plan. */
export function ResultTable({
  results,
  unit,
}: {
  results: ExerciseResult[];
  unit: WeightUnit;
}): ReactElement {
  const missing = results.filter((r) => r.outcome === "not_done");
  const extra = results.filter((r) => r.outcome === "not_planned");
  const clear = missing.length === 1 && extra.length === 1;
  function swapOf(result: ExerciseResult): string | null {
    if (!clear) return null;
    if (result.outcome === "not_done") return extra[0]?.title ?? null;
    if (result.outcome === "not_planned") return missing[0]?.title ?? null;
    return null;
  }
  return (
    <table className="lap-table lift-table">
      <thead>
        <tr>
          <th scope="col">Exercise</th>
          <th scope="col">Planned</th>
          <th scope="col">Done</th>
          <th scope="col">Result</th>
        </tr>
      </thead>
      <tbody>
        {results.map((result, index) => (
          // A Hevy title can repeat, so the position is the key.
          <tr key={index}>
            <th scope="row">{result.title}</th>
            <td>
              {result.planned === null
                ? "—"
                : plannedText(result.planned, result.timed, unit)}
            </td>
            <td className="lap-table__pace">
              {doneText(result.done, result.timed, unit)}
            </td>
            <td className={`lift-result lift-result--${result.outcome}`}>
              {resultText(result, swapOf(result))}
            </td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}
