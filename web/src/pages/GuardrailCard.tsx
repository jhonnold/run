import { useEffect, useState } from "react";
import type { ReactElement } from "react";

import type { DistanceUnit, GuardrailLimits, Plan, PlansClient } from "../api";
import { formatDistance } from "../format";
import { useSettings } from "../settings";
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

/** The rules of a maintenance plan in place of the taper: the target, the long run, the light quality session and the lifts. */
function maintenanceRows(limits: GuardrailLimits): [string, string][] {
  const match = limits.weeklyTargetMatch;
  return [
    [
      "Weekly volume target",
      `${percent(1 - match)} of each week's aim to ${percent(1 + match)} of the target`,
    ],
    ["Long run", "one each week, on the long run day"],
    [
      "Light quality session",
      `one threshold run each week · ≤ ${percent(limits.lightQualityShareMax)} of the week`,
    ],
    [
      "Lifting sessions each week",
      `${String(limits.maintenanceLifts)}, or one on each lifting day when there are fewer`,
    ],
  ];
}

/** The days before a tune-up race, for example "the day before" or "the 2 days before". */
function daysBefore(days: number): string {
  return days === 1 ? "the day before" : `the ${String(days)} days before`;
}

function rows(
  limits: GuardrailLimits,
  plan: Plan | null,
  unit: DistanceUnit,
): [string, string][] {
  const maintenance = plan?.kind === "maintenance";
  const longest = limits.longRunMaxM;
  return [
    [
      "Weekly increase limit",
      `max +${percent(limits.weeklyIncreaseMax)} over the highest earlier week`,
    ],
    ...(maintenance
      ? []
      : [
          [
            "Start volume",
            `week 1 ≥ ${percent(limits.startVolumeMin)} of the baseline, or of current fitness for a plan added during maintenance`,
          ] as [string, string],
        ]),
    [
      "Long run share of week",
      `max ${percent(limits.longRunShareMax)}${maintenance ? "" : " · event week exempt"}`,
    ],
    ...(longest === null
      ? []
      : [
          [
            "Longest long run",
            `max ${formatDistance(longest, unit)} ${unit} · your limit`,
          ] as [string, string],
        ]),
    ["Hard days in a row", `max ${String(limits.maxHardDaysInARow)}`],
    ...(maintenance
      ? []
      : [
          [
            "Tune-up race",
            `no hard run on ${daysBefore(limits.tuneUpEasyDays)}, no other session that day`,
          ] as [string, string],
        ]),
    [
      "No heavy legs the day before a hard session or long run",
      `heavy = ≥ ${String(limits.heavyLegSets)} loaded legs sets`,
    ],
    ...(maintenance
      ? maintenanceRows(limits)
      : [["Taper before the event", taper(limits, plan)] as [string, string]]),
    [
      "Reduced disruption runs",
      `easy, ≤ ${String(limits.reducedRunMaxMin)} min`,
    ],
    [
      "After sick",
      `${String(limits.sickRampDays)} days of easy runs, ≤ ${percent(limits.sickRampShare)} of the week before`,
    ],
    [
      "Niggle",
      `no hills or strides, long run ≤ ${String(limits.niggleLongRunMaxMin)} min; from ${String(limits.niggleHardSeverity)} of 10 no hard session, runs ≤ ${String(limits.niggleSevereRunMaxMin)} min`,
    ],
    ["Lifting exercises", "the session's equipment profile allows them"],
    ["Lifting sessions on lifting days", "at most 1 a day"],
    [
      "Lifting session length",
      `${String(limits.minutesPerSet)} min a set, within the maximum session length`,
    ],
    ...(maintenance
      ? []
      : [
          [
            "Lifting load in peak and taper",
            `≤ ${percent(limits.liftingDropMax)} of the sets of the lowest build week with lifting`,
          ] as [string, string],
        ]),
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
  const { units } = useSettings();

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
      <details className="fold">
        <summary className="zones__head">
          <span className="label">Guardrails</span>
          {state.kind === "ready" && (
            <span className="muted">
              {rows(state.limits, plan, units.distance).length} passing
            </span>
          )}
        </summary>
        {state.kind === "loading" && <p className="muted">Loading…</p>}
        {state.kind === "error" && (
          <p className="form-error" role="alert">
            {state.message}
          </p>
        )}
        {state.kind === "ready" && (
          <ul className="zones__list">
            {rows(state.limits, plan, units.distance).map(([name, value]) => (
              <li key={name} className="zone guardrail">
                <Icon path="M5 12l5 5 9-10" size={16} />
                <span>
                  <span className="zone__name">{name}</span>
                  <span className="muted guardrail__rule">{value}</span>
                </span>
              </li>
            ))}
          </ul>
        )}
      </details>
    </section>
  );
}
