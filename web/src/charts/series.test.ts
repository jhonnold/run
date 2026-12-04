import { describe, expect, it } from "vitest";

import type { ChartPoint } from "../api";
import { METERS_PER_MILE } from "../format";
import {
  LEFT,
  areaPath,
  chartLayout,
  distanceAt,
  distanceTicks,
  linePath,
  nearestIndex,
  quantile,
  xOf,
  yOf,
} from "./series";

const PACE_8 = 480 / METERS_PER_MILE;
const PACE_9 = 540 / METERS_PER_MILE;

function point(
  distanceM: number,
  paceSPerM: number | null,
  heartRate: number | null,
  altitudeM: number | null,
): ChartPoint {
  return { distanceM, paceSPerM, heartRate, altitudeM };
}

const RUN: ChartPoint[] = [
  point(0, PACE_9, 131, 100),
  point(1000, null, 150, 110),
  point(2000, PACE_8, 168, 120),
];

describe("chartLayout", () => {
  it("stacks pace, heart rate and elevation on one axis", () => {
    const layout = chartLayout(RUN, 1000, "mi");

    expect(layout.panels.map((panel) => panel.key)).toEqual([
      "pace",
      "hr",
      "elevation",
    ]);
    const [pace, hr, elevation] = layout.panels;
    expect(pace).toMatchObject({ min: 480, max: 540, ticks: [480, 540] });
    expect(hr).toMatchObject({ min: 130, max: 170, ticks: [130, 150, 170] });
    expect(elevation?.min).toBe(325);
    expect((hr?.top ?? 0) > (pace?.top ?? 0) + (pace?.height ?? 0)).toBe(true);
    expect(xOf(layout, 0)).toBe(LEFT);
    expect(xOf(layout, 2000)).toBe(layout.right);
    const [kmPace, , meters] = chartLayout(RUN, 1000, "km").panels;
    expect(kmPace).toMatchObject({
      min: 240,
      max: 360,
      ticks: [240, 300, 360],
    });
    expect(meters).toMatchObject({
      min: 100,
      max: 120,
      ticks: [100, 110, 120],
    });
  });

  it("leaves out a panel with no values", () => {
    const noHr = RUN.map((p) => ({ ...p, heartRate: null }));

    const layout = chartLayout(noHr, 1000, "mi");

    expect(layout.panels.map((panel) => panel.key)).toEqual([
      "pace",
      "elevation",
    ]);
    expect(chartLayout([], 400, "mi").panels).toEqual([]);
  });

  it("draws faster paces higher and holds outliers to the edge", () => {
    const [pace, hr] = chartLayout(RUN, 1000, "mi").panels;
    if (pace === undefined || hr === undefined) throw new Error("No panels.");

    expect(yOf(pace, 480)).toBe(pace.top);
    expect(yOf(pace, 540)).toBe(pace.top + pace.height);
    expect(yOf(pace, 900)).toBe(pace.top + pace.height);
    expect(yOf(hr, 170)).toBe(hr.top);
  });

  it("drops the slowest and fastest 5% from the pace range", () => {
    const paces = Array.from({ length: 40 }, (_, i) =>
      point(i * 10, (i === 0 ? 1200 : 500) / METERS_PER_MILE, null, null),
    );

    expect(chartLayout(paces, 1000, "mi").panels[0]).toMatchObject({
      min: 480,
      max: 540,
    });
    expect(quantile([3, 1, 2], 0.5)).toBe(2);
  });
});

describe("paths", () => {
  it("breaks the line where a value is missing and closes the area", () => {
    const layout = chartLayout(RUN, 1000, "mi");
    const [pace, , elevation] = layout.panels;
    if (pace === undefined || elevation === undefined) {
      throw new Error("No panels.");
    }

    expect(linePath(RUN, layout, pace)).toBe(
      `M44.0 ${String(pace.top + pace.height)}.0 M988.0 10.0`,
    );
    expect(areaPath(RUN, layout, elevation)).toMatch(/^M44\.0 .* Z$/);
    expect(areaPath([], layout, elevation)).toBe("");
  });
});

describe("the axis and the cursor", () => {
  it("labels whole miles or kilometers, fewer on a long run", () => {
    expect(distanceTicks(3.4 * METERS_PER_MILE, "mi")).toEqual([0, 1, 2, 3]);
    expect(distanceTicks(26.2 * METERS_PER_MILE, "mi")).toEqual([
      0, 3, 6, 9, 12, 15, 18, 21, 24,
    ]);
    expect(distanceTicks(3400, "km")).toEqual([0, 1, 2, 3]);
    expect(distanceTicks(26.2 * METERS_PER_MILE, "km")).toEqual([
      0, 5, 10, 15, 20, 25, 30, 35, 40,
    ]);
  });

  it("finds the point nearest the cursor", () => {
    const layout = chartLayout(RUN, 1000, "mi");

    expect(nearestIndex(RUN, distanceAt(layout, 0))).toBe(0);
    expect(nearestIndex(RUN, 1400)).toBe(1);
    expect(nearestIndex(RUN, 1600)).toBe(2);
    expect(nearestIndex(RUN, distanceAt(layout, 5000))).toBe(2);
  });
});
