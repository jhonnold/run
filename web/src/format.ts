const DATE_FORMAT = new Intl.DateTimeFormat("en-US", {
  month: "short",
  day: "numeric",
  year: "numeric",
  timeZone: "UTC",
});

/** Format an ISO date (YYYY-MM-DD) as, for example, "Oct 3, 2027". */
export function formatDate(isoDate: string): string {
  return DATE_FORMAT.format(new Date(`${isoDate}T00:00:00Z`));
}

const MINUTE_MS = 60_000;

/** Format the time since an ISO time as "now", "12 min", "3 h" or "2 d". */
export function formatAge(isoTime: string, now: Date): string {
  const minutes = Math.floor(
    (now.getTime() - new Date(isoTime).getTime()) / MINUTE_MS,
  );
  if (minutes < 1) return "now";
  if (minutes < 60) return `${String(minutes)} min`;
  const hours = Math.floor(minutes / 60);
  if (hours < 24) return `${String(hours)} h`;
  return `${String(Math.floor(hours / 24))} d`;
}
