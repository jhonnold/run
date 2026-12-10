import type { DistanceUnit, RepScore, WeightUnit } from "./api";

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

export const METERS_PER_MILE = 1609.344;

/** The meters in one mile or one kilometer. */
export function metersPer(unit: DistanceUnit): number {
  return unit === "mi" ? METERS_PER_MILE : 1000;
}

/** The plural name of the unit, for example "miles". */
export function unitName(unit: DistanceUnit): string {
  return unit === "mi" ? "miles" : "kilometers";
}

/** Format a distance with two decimals in the unit, for example "4.02". */
export function formatDistance(meters: number, unit: DistanceUnit): string {
  return (meters / metersPer(unit)).toFixed(2);
}

function twoDigits(value: number): string {
  return String(value).padStart(2, "0");
}

/** Format seconds as "46:50" or "1:06:02". */
export function formatDuration(seconds: number): string {
  const total = Math.round(seconds);
  const hours = Math.floor(total / 3600);
  const minutes = Math.floor((total % 3600) / 60);
  const rest = twoDigits(total % 60);
  if (hours === 0) return `${String(minutes)}:${rest}`;
  return `${String(hours)}:${twoDigits(minutes)}:${rest}`;
}

/** Format the pace in minutes per mile or per kilometer, for example "9:14". */
export function formatPace(
  seconds: number,
  meters: number,
  unit: DistanceUnit = "mi",
): string {
  return formatDuration((seconds / meters) * metersPer(unit));
}

/** Format a pace in seconds per kilometer as minutes per mile or per kilometer. */
export function formatPacePerKm(
  secondsPerKm: number,
  unit: DistanceUnit,
): string {
  return formatDuration((secondsPerKm * metersPer(unit)) / 1000);
}

/** Read a pace such as "9:15" per mile or per kilometer as seconds per kilometer. */
export function parsePace(text: string, unit: DistanceUnit): number | null {
  const match = /^(\d{1,2}):([0-5]\d)$/.exec(text.trim());
  if (match === null) return null;
  const seconds = Number(match[1]) * 60 + Number(match[2]);
  return seconds > 0 ? (seconds * 1000) / metersPer(unit) : null;
}

/** Read a time such as "44:10" or "1:32:05" as seconds. */
export function parseDuration(text: string): number | null {
  const match = /^(?:(\d+):)?(\d{1,2}):([0-5]\d)$/.exec(text.trim());
  if (match === null) return null;
  const [, hours = "0", minutes, seconds] = match;
  if (match[1] !== undefined && Number(minutes) > 59) return null;
  const total = Number(hours) * 3600 + Number(minutes) * 60 + Number(seconds);
  return total > 0 ? total : null;
}

/** The distances of a result entered by hand, with their names. */
export const RESULT_DISTANCES: readonly [string, number][] = [
  ["1 mile", METERS_PER_MILE],
  ["5K", 5000],
  ["10K", 10_000],
  ["15K", 15_000],
  ["Half marathon", 21_097.5],
  ["Marathon", 42_195],
];

/** The name of a result distance within 1 m, for example "10K", else the distance in the unit. */
export function distanceName(meters: number, unit: DistanceUnit): string {
  const named = RESULT_DISTANCES.find(([, m]) => Math.abs(m - meters) <= 1);
  return named?.[0] ?? `${(meters / metersPer(unit)).toFixed(1)} ${unit}`;
}

const MONTH_DAY = new Intl.DateTimeFormat("en-US", {
  month: "short",
  day: "numeric",
  timeZone: "UTC",
});

/** Format an ISO date as, for example, "Feb 27". */
export function formatMonthDay(isoDate: string): string {
  return MONTH_DAY.format(new Date(`${isoDate}T00:00:00Z`));
}

const WEEKDAY = new Intl.DateTimeFormat("en-US", {
  weekday: "short",
  timeZone: "UTC",
});

/** Format a local ISO time with no offset as "Fri 11/27". */
export function formatShortDate(localIso: string): string {
  const day = new Date(`${localIso.slice(0, 10)}T00:00:00Z`);
  return `${WEEKDAY.format(day)} ${String(day.getUTCMonth() + 1)}/${String(day.getUTCDate())}`;
}

const CLOCK = new Intl.DateTimeFormat("en-US", {
  hour: "numeric",
  minute: "2-digit",
});

/** Format an ISO time as a clock time in this browser's time zone, for example "4:12 PM". */
export function formatClock(isoTime: string): string {
  return CLOCK.format(new Date(isoTime));
}

const DATE_CLOCK = new Intl.DateTimeFormat("en-US", {
  month: "short",
  day: "numeric",
  hour: "numeric",
  minute: "2-digit",
});

/** Format an ISO time as a date and clock time in this browser's time zone, for example "Dec 4, 4:12 PM". */
export function formatDateClock(isoTime: string): string {
  return DATE_CLOCK.format(new Date(isoTime));
}

export const FEET_PER_METER = 3.28084;

/** A height in feet with miles, or in meters with kilometers. */
export function elevationIn(meters: number, unit: DistanceUnit): number {
  return unit === "mi" ? meters * FEET_PER_METER : meters;
}

/** The unit of heights with the distance unit: "ft" or "m". */
export function elevationUnit(unit: DistanceUnit): "ft" | "m" {
  return unit === "mi" ? "ft" : "m";
}

/** Format a change in height in feet or meters with a sign, for example "+12" or "−8". */
export function formatElevationChange(
  meters: number,
  unit: DistanceUnit,
): string {
  const height = Math.round(elevationIn(meters, unit));
  if (height > 0) return `+${String(height)}`;
  if (height < 0) return `−${String(-height)}`;
  return "0";
}

const LONG_DATE = new Intl.DateTimeFormat("en-US", {
  weekday: "short",
  month: "short",
  day: "numeric",
  timeZone: "UTC",
});

const LOCAL_CLOCK = new Intl.DateTimeFormat("en-US", {
  hour: "numeric",
  minute: "2-digit",
  timeZone: "UTC",
});

/** Format a local ISO time with no offset as "Thu Nov 26 · 6:12 AM". */
export function formatStart(localIso: string): string {
  const moment = new Date(`${localIso}Z`);
  return `${LONG_DATE.format(moment).replace(",", "")} · ${LOCAL_CLOCK.format(moment)}`;
}

/** Format an ISO date as, for example, "Mon, Nov 30". */
export function formatDay(isoDate: string): string {
  return LONG_DATE.format(new Date(`${isoDate}T00:00:00Z`));
}

const FULL_DAY = new Intl.DateTimeFormat("en-US", {
  weekday: "long",
  month: "short",
  day: "numeric",
  timeZone: "UTC",
});

/** Format an ISO date as, for example, "Friday, Dec 4". */
export function formatFullDay(isoDate: string): string {
  return FULL_DAY.format(new Date(`${isoDate}T00:00:00Z`));
}

export const KG_PER_LB = 0.45359237;

/** Format a load in kilograms as whole pounds or half kilograms, for example "25 lb" or "11.5 kg". 0 is body weight. */
export function formatLoad(kg: number, unit: WeightUnit): string {
  if (kg === 0) return "body";
  const value =
    unit === "lb" ? Math.round(kg / KG_PER_LB) : Math.round(kg * 2) / 2;
  return `${String(value)} ${unit}`;
}

/**
 * "In zone", or how far off the zone a rep was in the runner's unit, such as "6 s slow". Under
 * half a second off is "<1 s slow".
 */
export function formatVerdict(score: RepScore, unit: DistanceUnit): string {
  if (score.verdict === "in_zone") return "In zone";
  const seconds = Math.round((score.offSPerKm * metersPer(unit)) / 1000);
  return `${seconds < 1 ? "<1" : String(seconds)} s ${score.verdict}`;
}
