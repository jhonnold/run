import { describe, expect, it } from "vitest";

import type { Route } from "../api";
import { bandLines, routeBounds } from "./route";

const route: Route = {
  points: [
    { lat: 40, lon: -74, band: 0 },
    { lat: 40.001, lon: -74.001, band: 0 },
    { lat: 40.002, lon: -74, band: 2 },
    { lat: 40.003, lon: -73.999, band: 2 },
    { lat: 40.004, lon: -74, band: 1 },
  ],
  paceBounds: [0.3, 0.35],
};

describe("bandLines", () => {
  it("draws one line for each run of points in the same band, with no gaps", () => {
    const lines = bandLines(route);

    expect(
      lines.features.map((line) => [
        line.properties.band,
        line.geometry.coordinates,
      ]),
    ).toEqual([
      [
        0,
        [
          [-74, 40],
          [-74.001, 40.001],
        ],
      ],
      [
        2,
        [
          [-74.001, 40.001],
          [-74, 40.002],
          [-73.999, 40.003],
        ],
      ],
      [
        1,
        [
          [-73.999, 40.003],
          [-74, 40.004],
        ],
      ],
    ]);
  });
});

describe("routeBounds", () => {
  it("gives the south-west and north-east corners as longitude, latitude", () => {
    expect(routeBounds(route)).toEqual([
      [-74.001, 40],
      [-73.999, 40.004],
    ]);
  });
});
