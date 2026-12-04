import { useEffect, useState } from "react";
import type { ReactElement } from "react";

import type { GuardrailLimits, Plan, PlansClient } from "../api";
import { Icon } from "../shell/Icon";

type LimitsState =
  | { kind: "loading" }
  | { kind: "ready"; limits: GuardrailLimits }
  | { kind: "error"; message: string };

function percent(share: number): string {
  return `${String(Math.round(share * 100))}%`;
}

/** The taper weeks of the plan's event, like the backend: the first pair that covers its distance. */
function taper(limits: GuardrailLimits, plan: Plan | null): string {
  const each = `each ≤ ${percent(limits.taperWeekMax)}`;
  const distanceM = plan?.event?.distanceM;
  if (plan === null || distanceM === undefined) {
    const counts = limits.taperWeeks.map((pair) => pair.weeks);
    return `${String(Math.min(...counts))}–${String(Math.max(...counts))} wk · ${each}`;
  }
  const pair =
    limits.taperWeeks.find((item) => distanceM <= item.maxDistanceM) ??
    limits.taperWeeks.at(-1);
  const last = plan.weeks.length;
  const first = last - (pair?.weeks ?? 1) + 1;
  return `wk ${String(first)}–${String(last)} · ${each}`;
}

function rows(limits: GuardrailLimits, plan: Plan | null): [string, string][] {
  return [
    [
      "Weekly increase limit",
      `max +${percent(limits.weeklyIncreaseMax)} over the highest earlier week`,
    ],
    [
      "Long run share of week",
      `max ${percent(limits.longRunShareMax)} · event week exempt`,
    ],
    ["Hard days in a row", `max ${String(limits.maxHardDaysInARow)}`],
    [
      "No heavy legs the day before a hard session or long run",
      `heavy = ≥ ${String(limits.heavyLegSets)} loaded legs sets`,
    ],
    ["Taper before the event", taper(limits, plan)],
    [
      "Reduced disruption runs",
      `easy, ≤ ${String(limits.reducedRunMaxMin)} min`,
    ],
    ["Lifting exercises", "the session's equipment profile allows them"],
    ["Lifting sessions on lifting days", "at most 1 a day"],
    [
      "Lifting load in peak and taper",
      `≤ ${percent(limits.liftingDropMax)} of the sets of the lowest build week with lifting`,
    ],
  ];
}

interface GuardrailCardProps {
  client: PlansClient;
  plan: Plan | null;
}

/** The guardrails that every plan passes, with their values from the backend. */
export function GuardrailCard({
  client,
  plan,
}: GuardrailCardProps): ReactElement {
  const [state, setState] = useState<LimitsState>({ kind: "loading" });

  useEffect(() => {
    let active = true;
    client.guardrails().then(
      (limits) => {
        if (active) setState({ kind: "ready", limits });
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

  return (
    <section className="card zones" aria-label="Guardrails">
      <span className="label">Guardrails</span>
      {state.kind === "loading" && <p className="muted">Loading…</p>}
      {state.kind === "error" && (
        <p className="form-error" role="alert">
          {state.message}
        </p>
      )}
      {state.kind === "ready" && (
        <ul className="zones__list">
          {rows(state.limits, plan).map(([name, value]) => (
            <li key={name} className="zone guardrail">
              <Icon path="M5 12l5 5 9-10" size={16} />
              <span className="zone__name">{name}</span>
              <span className="muted">{value}</span>
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}
