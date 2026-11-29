import type { Activity } from "./api";
import { METERS_PER_MILE } from "./format";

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

/** The local date of an ISO date or of a local ISO time with no offset. */
export function fromIsoDate(iso: string): Date {
  const [year, month, day] = iso.slice(0, 10).split("-").map(Number);
  return new Date(year ?? 0, (month ?? 1) - 1, day ?? 1);
}

export interface WeekMiles {
  /** The Monday, as an ISO date. */
  start: string;
  miles: number;
}

/** Run miles in each of the last `weeks` weeks, oldest first, this week last. */
export function weeklyMiles(
  activities: readonly Activity[],
  now: Date,
  weeks = RANGE_WEEKS,
): WeekMiles[] {
  const totals = new Map<string, number>();
  for (const activity of activities) {
    if (activity.type !== "run" || activity.distanceM === null) continue;
    const start = isoDate(weekStart(fromIsoDate(activity.startedAt)));
    totals.set(start, (totals.get(start) ?? 0) + activity.distanceM);
  }
  return Array.from({ length: weeks }, (_, index) => {
    const start = isoDate(weekStart(now, weeks - 1 - index));
    return { start, miles: (totals.get(start) ?? 0) / METERS_PER_MILE };
  });
}
