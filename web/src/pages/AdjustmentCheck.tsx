import { useEffect, useState } from "react";
import type { ReactElement } from "react";
import { Link } from "react-router";

import type {
  AdjustmentCheck,
  AdjustmentCheckClient,
  DistanceUnit,
  HeartRateFacts,
  NoCheck,
  PaceFacts,
  TriggerKind,
} from "../api";
import { formatPacePerKm } from "../format";
import { Icon } from "../shell/Icon";
import { StatusChip, seconds } from "./Adjustments";

const SHIELD = "M12 3l8 4v5c0 5-3.5 8-8 9-4.5-1-8-4-8-9V7zM9 12l2 2 4-4";

const TRIGGER_NAMES: Record<TriggerKind, string> = {
  missed: "Missed session",
  partial: "Partial session",
  pace: "Pace off target",
  heart_rate: "Heart rate off target",
  weekly_review: "Weekly review",
  request: "Your request",
  hand_move: "Your change",
  disruption: "Disruption",
  niggle: "Niggle",
  health: "Health signals",
};

/** Why code did not check the activity, or did not measure one part of it. */
const NOT_CHECKED: Record<NoCheck, string> = {
  strength: "A strength activity has no trigger check.",
  unlinked:
    "No run session of the active plan links to this activity, so code checks no trigger on it.",
  race: "A race has no trigger check.",
  recovery:
    "A recovery block gets no adjustment, so code checks no trigger on its runs.",
  no_pace_zones: "Code checks no trigger until there are pace zones.",
  no_file: "Pace not checked: the activity file is not stored yet.",
  no_reps: "Pace not checked: the activity file has no workout reps.",
  no_pace: "Pace not checked: the activity has no distance or no time.",
  hard_session: "Heart rate is not checked on a hard session.",
  no_hr_zones: "Heart rate not checked: Garmin has sent no heart rate zones.",
  no_heart_rate: "Heart rate not checked: the run has no heart rate.",
};

function paceLine(pace: PaceFacts, unit: DistanceUnit): string {
  const at = `${formatPacePerKm(pace.paceSPerKm, unit)}/${unit}`;
  const limit = `limit ${seconds(pace.limitSPerKm, unit)}`;
  if (pace.basis === "reps") {
    return pace.direction === "in_zone"
      ? `The reps averaged ${at}, in the ${pace.zone} zone.`
      : `The reps averaged ${at}, ${seconds(pace.offSPerKm, unit)} ${pace.direction} of the ${pace.zone} zone (${limit}).`;
  }
  return pace.direction === "fast"
    ? `Average pace ${at} was ${seconds(pace.offSPerKm, unit)} faster than the ${pace.zone} zone (${limit}).`
    : `Average pace ${at} was in or slower than the ${pace.zone} zone.`;
}

function heartRateLine(hr: HeartRateFacts): string {
  const at = `Average heart rate ${String(hr.averageBpm)} bpm`;
  return hr.overBpm > 0
    ? `${at} was ${String(hr.overBpm)} bpm over the top of zone 3 (${String(hr.ceilingBpm)}; limit ${String(hr.limitBpm)}).`
    : `${at} was at or under the top of zone 3 (${String(hr.ceilingBpm)}).`;
}

/** The title and the lines of the check, in the runner's unit. */
function checkText(
  check: AdjustmentCheck,
  unit: DistanceUnit,
): [string, string[]] {
  const { notChecked, pace, heartRate, overLimit, fired, adjustment } = check;
  const none = adjustment === null ? "No trigger fired" : "A trigger fired";
  if (notChecked !== null) return [none, [NOT_CHECKED[notChecked]]];
  const lines: string[] = [];
  if (pace !== null) lines.push(paceLine(pace, unit));
  if (check.paceNotChecked !== null)
    lines.push(NOT_CHECKED[check.paceNotChecked]);
  if (heartRate !== null) lines.push(heartRateLine(heartRate));
  if (check.heartRateNotChecked !== null) {
    lines.push(NOT_CHECKED[check.heartRateNotChecked]);
  }
  const kind = fired ?? overLimit[0] ?? null;
  if (adjustment !== null || fired !== null) {
    if (adjustment === null) {
      lines.push(
        check.jobOn
          ? "Code adjusts the plan at its next check, after a sync or in the morning."
          : "Trigger checks are off.",
      );
    }
    return [
      kind === null
        ? "A trigger fired"
        : `A trigger fired · ${TRIGGER_NAMES[kind]}`,
      lines,
    ];
  }
  lines.push(
    overLimit.length > 0
      ? "Only sessions of the last 7 days count, so the plan is unchanged."
      : `${pace !== null && heartRate !== null ? "Both are" : "It is"} inside the far-from-target limits, so the plan is unchanged.`,
  );
  return ["No trigger fired", lines];
}

/**
 * Whether a trigger fired, and why, as a collapsed footnote. It loads after the review, which
 * stores the file it reads.
 */
export function AdjustmentCheckCard({
  garminId,
  getCheck,
  unit,
}: {
  garminId: number;
  getCheck: AdjustmentCheckClient;
  unit: DistanceUnit;
}): ReactElement | null {
  const [check, setCheck] = useState<AdjustmentCheck | "error" | null>(null);

  useEffect(() => {
    let active = true;
    getCheck(garminId).then(
      (found) => {
        if (active) setCheck(found);
      },
      () => {
        if (active) setCheck("error");
      },
    );
    return () => {
      active = false;
    };
  }, [getCheck, garminId]);

  if (check === null) return null;
  if (check === "error") {
    return <p className="muted">The trigger check could not load.</p>;
  }
  const [title, lines] = checkText(check, unit);
  const { adjustment } = check;
  const summary = `${title.charAt(0).toLowerCase()}${title.slice(1)}`;
  return (
    <section aria-label="Adjustment check" className="adjustment-check">
      <details>
        <summary>
          <Icon path={SHIELD} size={16} />
          <h2>Adjustment check · {summary}</h2>
        </summary>
        {lines.map((line) => (
          <p key={line}>{line}</p>
        ))}
        {adjustment !== null && (
          <p>
            <StatusChip status={adjustment.status} />{" "}
            <Link to="/adjustments">See the adjustment log</Link>
          </p>
        )}
      </details>
    </section>
  );
}
