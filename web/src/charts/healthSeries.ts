import type { HealthPoint, NormalRange } from "../healthSignalsApi";
import { gapLine } from "./series";

/** The drawing box of a health chart, in SVG units. */
export const WIDTH = 400;
export const HEIGHT = 140;
export const LEFT = 36;
const TOP = 10;
const BOTTOM = 120;
const PAD = 0.05;

/** The values at the bottom and the top of a chart. */
export interface HealthScale {
  min: number;
  max: number;
  /** The values of the y-axis grid, top to bottom: none when there is nothing to scale. */
  ticks: readonly number[];
}

/** The range of the values, the averages and the band, padded 5% on each side. */
export function healthScale(
  points: readonly HealthPoint[],
  range: NormalRange | null,
): HealthScale {
  const values = points
    .flatMap((point) => [point.value, point.average])
    .filter((value) => value !== null);
  if (range !== null) values.push(range.low, range.high);
  if (values.length === 0) return { min: 0, max: 1, ticks: [] };
  const low = Math.min(...values);
  const high = Math.max(...values);
  const pad = (high - low || Math.abs(high) || 1) * PAD;
  const [min, max] = [low - pad, high + pad];
  return { min, max, ticks: [max, (min + max) / 2, min] };
}

/** The x of the point at `index` of `count` points, oldest on the left. */
export function xAt(index: number, count: number): number {
  return count > 1 ? LEFT + (index * (WIDTH - LEFT)) / (count - 1) : LEFT;
}

export function yAt(value: number, scale: HealthScale): number {
  return (
    BOTTOM - ((value - scale.min) / (scale.max - scale.min)) * (BOTTOM - TOP)
  );
}

/** The line through the values or the averages. A day with none breaks it. */
export function gapPath(
  points: readonly HealthPoint[],
  key: "value" | "average",
  scale: HealthScale,
): string {
  return gapLine(
    points.map((point, index) => {
      const value = point[key];
      return value === null
        ? null
        : [xAt(index, points.length), yAt(value, scale)];
    }),
  );
}

/** The indexes of the values with no value the day before or the day after, which no line shows. */
export function isolated(points: readonly HealthPoint[]): number[] {
  return points.flatMap((point, index) =>
    point.value !== null &&
    (points[index - 1]?.value ?? null) === null &&
    (points[index + 1]?.value ?? null) === null
      ? [index]
      : [],
  );
}
