import type { Activity, Plan, SkeletonWeek } from "./api";

/** Weeks run from Monday to Sunday. Dates are ISO dates (YYYY-MM-DD) in local time. */

export function isoDate(day: Date): string {
  const month = String(day.getMonth() + 1).padStart(2, "0");
  const date = String(day.getDate()).padStart(2, "0");
  return `${String(day.getFullYear())}-${month}-${date}`;
}

/** The Monday of the week `weeksBack` weeks before the week of `now`. */
export function weekStart(now: Date, weeksBack = 0): Date {
  const daysSinceMonday = (now.getDay() + 6) % 7;
  return new Date(
    now.getFullYear(),
    now.getMonth(),
    now.getDate() - daysSinceMonday - 7 * weeksBack,
  );
}

export const RANGE_WEEKS = 12;

const DAY_MS = 86_400_000;

/** The local date of an ISO date or of a local ISO time with no offset. */
export function fromIsoDate(iso: string): Date {
  const [year, month, day] = iso.slice(0, 10).split("-").map(Number);
  return new Date(year ?? 0, (month ?? 1) - 1, day ?? 1);
}

/** The 7 ISO dates of the week that starts on `monday`. */
export function weekDays(monday: string): string[] {
  const start = fromIsoDate(monday);
  return Array.from({ length: 7 }, (_, index) =>
    isoDate(
      new Date(start.getFullYear(), start.getMonth(), start.getDate() + index),
    ),
  );
}

/** Whole weeks from the Monday of `now` to the Monday of the week of `runOn`, at least 0. */
export function weeksToGo(runOn: string, now: Date): number {
  return Math.max(
    0,
    Math.round(
      (weekStart(fromIsoDate(runOn)).getTime() - weekStart(now).getTime()) /
        (7 * DAY_MS),
    ),
  );
}

/** The skeleton week of the plan that holds `now`, or null before or after the plan. */
export function planWeek(plan: Plan, now: Date): SkeletonWeek | null {
  const monday = isoDate(weekStart(now));
  return plan.weeks.find((week) => week.startsOn === monday) ?? null;
}

/**
 * Whether `now` falls in a week of the plan that has no sessions yet, past the detail window. A
 * tune-up race is a fixed session that code places in any week, so it does not count.
 */
export function sessionsPending(plan: Plan, now: Date): boolean {
  const week = planWeek(plan, now);
  if (week === null) return false;
  const days = weekDays(week.startsOn);
  const runs = plan.sessions.filter((s) => s.runType !== "race");
  return ![...runs, ...plan.lifts].some((s) => days.includes(s.on));
}

export interface WeekDistance {
  /** The Monday, as an ISO date. */
  start: string;
  meters: number;
}

/** Run meters in each of the last `weeks` weeks, oldest first, this week last. */
export function weeklyDistance(
  activities: readonly Activity[],
  now: Date,
  weeks = RANGE_WEEKS,
): WeekDistance[] {
  const totals = new Map<string, number>();
  for (const activity of activities) {
    if (activity.type !== "run" || activity.distanceM === null) continue;
    const start = isoDate(weekStart(fromIsoDate(activity.startedAt)));
    totals.set(start, (totals.get(start) ?? 0) + activity.distanceM);
  }
  return Array.from({ length: weeks }, (_, index) => {
    const start = isoDate(weekStart(now, weeks - 1 - index));
    return { start, meters: totals.get(start) ?? 0 };
  });
}
