import type { ReactElement } from "react";

import type { Plan } from "../api";
import { formatDay, formatMonthDay } from "../format";
import { useSync } from "../sync";
import { isoDate, planWeek, weekDays } from "../weeks";

/** The last day of the recovery block, a Sunday, as an ISO date. */
export function blockEnd(plan: Plan): string {
  const last = plan.weeks.at(-1)?.startsOn ?? plan.startsOn;
  return weekDays(last)[6] ?? last;
}

/** Where today is in the recovery block: "week 1 of 2", "starts Mon, Dec 7" or "ended Sun, Dec 13". */
export function blockWhere(plan: Plan, now: Date): string {
  const week = planWeek(plan, now);
  if (week !== null) {
    return `week ${String(week.number)} of ${String(plan.weeks.length)}`;
  }
  return isoDate(now) < plan.startsOn
    ? `starts ${formatDay(plan.startsOn)}`
    : `ended ${formatDay(blockEnd(plan))}`;
}

const WEEK_1 =
  "Easy runs only, no hard sessions, mobility in place of lifting in week 1. Every session of week 1 is optional.";
const WEEK_2 = "Easy runs only, no hard sessions.";

/** The recovery block: where today is in it, its rules, and the sessions done in each week. */
export function RecoveryCard({ plan }: { plan: Plan }): ReactElement {
  const { now } = useSync();
  const week =
    planWeek(plan, now)?.number ??
    (isoDate(now) < plan.startsOn ? 1 : plan.weeks.length);
  return (
    <section className="card" aria-label="Recovery block">
      <div className="lift__mark">
        <span className="row__title">
          Recovery block · {blockWhere(plan, now)}
        </span>
        <span className="muted">
          {formatMonthDay(plan.startsOn)} – {formatMonthDay(blockEnd(plan))}
        </span>
      </div>
      <p className="muted">{week === 1 ? WEEK_1 : WEEK_2}</p>
      {plan.weeks.map((item) => {
        const days = weekDays(item.startsOn);
        const sessions = [...plan.sessions, ...plan.mobility].filter((s) =>
          days.includes(s.on),
        );
        const done = sessions.filter((s) => s.state === "completed").length;
        return (
          <div key={item.number} className="recovery__week">
            <span className="label">
              Week {item.number} · {done} of {sessions.length} done
            </span>
            <div className="week-strip__bar" aria-hidden="true">
              <div
                style={{
                  width: `${String(sessions.length === 0 ? 0 : (done / sessions.length) * 100)}%`,
                }}
              />
            </div>
          </div>
        );
      })}
    </section>
  );
}
