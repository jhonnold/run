import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import type { HealthPoint, HealthSeries } from "../healthSignalsApi";
import { formatSignal } from "../healthSignals";
import { HealthChart } from "./HealthChart";
import { gapPath, healthScale, isolated } from "./healthSeries";

function points(...values: (number | null)[]): HealthPoint[] {
  return values.map((value, index) => ({
    day: `2026-12-0${String(index + 1)}`,
    value,
    average: value,
  }));
}

const SCALE = { min: 0, max: 100, ticks: [] };

describe("health chart series", () => {
  it("breaks the line at a day with no value", () => {
    const path = gapPath(points(50, null, 60), "value", SCALE);

    expect(path.match(/M/g)).toHaveLength(2);
    expect(path).not.toContain("L");
  });

  it("draws nothing for a series with no value", () => {
    expect(gapPath(points(null, null), "average", SCALE)).toBe("");
  });

  it("finds the values with no value on either side", () => {
    expect(isolated(points(null, 50, null))).toEqual([1]);
    expect(isolated(points(50, 51, null, 52))).toEqual([3]);
  });

  it("scales to the values, the averages and the normal range", () => {
    const scale = healthScale(points(50, 60), { low: 40, high: 70 });

    expect(scale.min).toBeCloseTo(38.5);
    expect(scale.max).toBeCloseTo(71.5);
  });
});

describe("formatSignal", () => {
  it("shows weight in the runner's unit with one decimal", () => {
    expect(formatSignal("weight", 78.2, "lb")).toBe("172.4");
    expect(formatSignal("weight", 78.2, "kg")).toBe("78.2");
  });

  it("shows sleep in hours and minutes, steps with a comma", () => {
    expect(formatSignal("sleep", 25920, "lb")).toBe("7:12");
    expect(formatSignal("steps", 6210, "lb")).toBe("6,210");
    expect(formatSignal("hrv", 50.6, "lb")).toBe("51");
  });
});

describe("HealthChart", () => {
  function series(...values: (number | null)[]): HealthSeries {
    return {
      signal: "weight",
      latest: null,
      normalRange: null,
      points: points(...values),
    };
  }

  it("names the range and the days with no value, and marks a lone value", () => {
    const { container } = render(
      <HealthChart signal="weight" series={series(78, null, 78.2)} unit="lb" />,
    );

    expect(
      screen.getByRole("img", {
        name: "Weight · lb over 3 days, 1 day with no value",
      }),
    ).toBeInTheDocument();
    expect(container.querySelectorAll("circle")).toHaveLength(2);
  });

  it("draws no grid and no y-axis values when no day has a value", () => {
    const { container } = render(
      <HealthChart
        signal="weight"
        series={series(null, null, null)}
        unit="kg"
      />,
    );

    expect(container.querySelectorAll(".run-charts__grid")).toHaveLength(0);
    expect(
      [...container.querySelectorAll(".run-charts__tick")].map(
        (tick) => tick.textContent,
      ),
    ).toEqual(["Dec 1", "Dec 2", "Dec 3"]);
  });

  it("leaves the gap count out when every day has a value", () => {
    render(<HealthChart signal="weight" series={series(78, 78.2)} unit="kg" />);

    expect(
      screen.getByRole("img", { name: "Weight · kg over 2 days" }),
    ).toBeInTheDocument();

    render(
      <HealthChart signal="body_battery" series={series(74, 81)} unit="kg" />,
    );

    expect(
      screen.getByRole("img", { name: "Body battery · highest over 2 days" }),
    ).toBeInTheDocument();
  });
});
