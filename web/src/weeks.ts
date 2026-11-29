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
