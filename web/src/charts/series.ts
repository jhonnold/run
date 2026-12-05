import type { ChartPoint, DistanceUnit } from "../api";
import { elevationIn, metersPer } from "../format";

export type PanelKey = "pace" | "hr" | "elevation";

/** One of the stacked charts: where it sits and the range of its values. */
export interface Panel {
  key: PanelKey;
  top: number;
  height: number;
  min: number;
  max: number;
  /** The values that get a grid line and a label. */
  ticks: number[];
  /** Pace is drawn with faster (smaller) values at the top. */
  inverted: boolean;
}

export interface ChartLayout {
  width: number;
  height: number;
  left: number;
  right: number;
  totalM: number;
  unit: DistanceUnit;
  panels: Panel[];
}

export const LEFT = 44;
export const RIGHT_GAP = 12;
const TOP = 10;
const PANEL_GAP = 32;
const AXIS = 20;
const HEIGHTS: Record<PanelKey, number> = { pace: 130, hr: 100, elevation: 70 };
const SECONDS_PER_MINUTE = 60;

/** The value of each panel at a point, in the units the chart shows: s/mi or s/km, bpm, and ft or m. */
export function valueOf(
  point: ChartPoint,
  key: PanelKey,
  unit: DistanceUnit,
): number | null {
  if (key === "pace") {
    return point.paceSPerM === null ? null : point.paceSPerM * metersPer(unit);
  }
  if (key === "hr") return point.heartRate;
  return point.altitudeM === null ? null : elevationIn(point.altitudeM, unit);
}

/** The value below which the share `q` of the values lies. */
export function quantile(values: readonly number[], q: number): number {
  const sorted = [...values].sort((a, b) => a - b);
  const index = Math.min(sorted.length - 1, Math.floor(q * sorted.length));
  return sorted[index] ?? 0;
}

function paceRange(values: number[]): [number, number, number[]] {
  // Stops and sprints at the edges would flatten the rest of the run.
  const fast = Math.floor(quantile(values, 0.05) / SECONDS_PER_MINUTE);
  const slow = Math.max(
    fast + 1,
    Math.ceil(quantile(values, 0.95) / SECONDS_PER_MINUTE),
  );
  const step = slow - fast > 4 ? 2 : 1;
  const ticks: number[] = [];
  for (let minute = fast; minute <= slow; minute += step) {
    ticks.push(minute * SECONDS_PER_MINUTE);
  }
  return [fast * SECONDS_PER_MINUTE, slow * SECONDS_PER_MINUTE, ticks];
}

function plainRange(
  values: number[],
  unit: number,
): [number, number, number[]] {
  const min = Math.floor(Math.min(...values) / unit) * unit;
  const max = Math.max(
    min + unit,
    Math.ceil(Math.max(...values) / unit) * unit,
  );
  return [min, max, [min, Math.round((min + max) / 2), max]];
}

/** Stack a panel for each kind of value the run has, all on one distance axis. */
export function chartLayout(
  points: readonly ChartPoint[],
  width: number,
  unit: DistanceUnit,
): ChartLayout {
  const panels: Panel[] = [];
  let top = TOP;
  for (const key of ["pace", "hr", "elevation"] as const) {
    const values = points
      .map((point) => valueOf(point, key, unit))
      .filter((value) => value !== null);
    if (values.length === 0) continue;
    const [min, max, ticks] =
      key === "pace"
        ? paceRange(values)
        : plainRange(values, key === "hr" ? 10 : 5);
    panels.push({
      key,
      top,
      height: HEIGHTS[key],
      min,
      max,
      ticks,
      inverted: key === "pace",
    });
    top += HEIGHTS[key] + PANEL_GAP;
  }
  return {
    width,
    height: top - PANEL_GAP + AXIS,
    left: LEFT,
    right: width - RIGHT_GAP,
    totalM: points.at(-1)?.distanceM ?? 0,
    unit,
    panels,
  };
}

export function xOf(layout: ChartLayout, distanceM: number): number {
  const share = layout.totalM > 0 ? distanceM / layout.totalM : 0;
  return layout.left + share * (layout.right - layout.left);
}

/** The height of a value in its panel. A value out of range sits on the edge. */
export function yOf(panel: Panel, value: number): number {
  const share = Math.min(
    1,
    Math.max(0, (value - panel.min) / (panel.max - panel.min)),
  );
  return panel.top + (panel.inverted ? share : 1 - share) * panel.height;
}

function round(value: number): string {
  return value.toFixed(1);
}

/** An SVG path through x, y pairs. A null breaks the line. */
export function gapLine(
  coords: readonly (readonly [number, number] | null)[],
): string {
  const parts: string[] = [];
  let drawing = false;
  for (const coord of coords) {
    if (coord === null) {
      drawing = false;
      continue;
    }
    parts.push(`${drawing ? "L" : "M"}${round(coord[0])} ${round(coord[1])}`);
    drawing = true;
  }
  return parts.join(" ");
}

/** An SVG path through the values of one panel. A point with no value breaks the line. */
export function linePath(
  points: readonly ChartPoint[],
  layout: ChartLayout,
  panel: Panel,
): string {
  return gapLine(
    points.map((point) => {
      const value = valueOf(point, panel.key, layout.unit);
      return value === null
        ? null
        : [xOf(layout, point.distanceM), yOf(panel, value)];
    }),
  );
}

/** The line of a panel closed down to its bottom, for a filled profile. */
export function areaPath(
  points: readonly ChartPoint[],
  layout: ChartLayout,
  panel: Panel,
): string {
  const line = points.filter(
    (point) => valueOf(point, panel.key, layout.unit) !== null,
  );
  const first = line[0];
  const last = line.at(-1);
  if (first === undefined || last === undefined) return "";
  const bottom = round(panel.top + panel.height);
  return [
    linePath(line, layout, panel),
    `L${round(xOf(layout, last.distanceM))} ${bottom}`,
    `L${round(xOf(layout, first.distanceM))} ${bottom}`,
    "Z",
  ].join(" ");
}

/** Whole miles or kilometers along the axis, every one or fewer on a long run. */
export function distanceTicks(totalM: number, unit: DistanceUnit): number[] {
  const whole = Math.floor(totalM / metersPer(unit));
  const step = Math.max(1, Math.ceil(whole / 10));
  const ticks: number[] = [];
  for (let n = 0; n <= whole; n += step) ticks.push(n);
  return ticks;
}

/** The index of the point nearest a distance. The points are in order of distance. */
export function nearestIndex(
  points: readonly ChartPoint[],
  distanceM: number,
): number {
  let low = 0;
  let high = points.length - 1;
  while (low < high) {
    const middle = Math.floor((low + high) / 2);
    if ((points[middle]?.distanceM ?? 0) < distanceM) low = middle + 1;
    else high = middle;
  }
  const before = points[low - 1];
  const after = points[low];
  if (
    before !== undefined &&
    after !== undefined &&
    distanceM - before.distanceM < after.distanceM - distanceM
  ) {
    return low - 1;
  }
  return low;
}

/** The distance under an x position on the chart, held to the run. */
export function distanceAt(layout: ChartLayout, x: number): number {
  const share = (x - layout.left) / (layout.right - layout.left);
  return Math.min(1, Math.max(0, share)) * layout.totalM;
}
