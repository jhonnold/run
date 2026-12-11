import { afterEach, describe, expect, it, vi } from "vitest";

import { NextWeekError, nextWeekClient, parseNextWeek } from "./nextWeekApi";

function body(changes: Record<string, unknown> = {}): Record<string, unknown> {
  return {
    id: 12,
    status: "waiting",
    starts_on: "2026-12-14",
    reason: "Week 7 as planned.",
    sessions: 1,
    weeks: [7],
    vdot: 47.2,
    next_vdot: 47.8,
    trend: {
      current_vdot: 47.2,
      vdot: 48.4,
      step: 0.6,
      runs: 6,
      run_weeks: 3,
      weeks: [{ monday: "2026-12-07", vdot: null, runs: 0 }],
      easy_faster_s_per_km: 4.4,
      threshold_faster_s_per_km: null,
    },
    zones: [
      {
        name: "easy",
        slow_s_per_km: 354,
        fast_s_per_km: 335,
        next_slow_s_per_km: 350,
        next_fast_s_per_km: 331,
      },
    ],
    predictions: [{ distance_m: 5000, time_s: 1257, next_time_s: 1243 }],
    last_week: null,
    week: [
      {
        on: "2026-12-15",
        kind: "run",
        run_type: "easy",
        distance_m: 8000,
        pace_zone: "easy",
        description: "",
      },
    ],
    ...changes,
  };
}

describe("parseNextWeek", () => {
  it("reads a proposal", () => {
    const nextWeek = parseNextWeek(body());

    expect(nextWeek?.startsOn).toBe("2026-12-14");
    expect(nextWeek?.trend?.runWeeks).toBe(3);
    expect(nextWeek?.trend?.weeks[0]?.vdot).toBeNull();
    expect(nextWeek?.zones[0]?.nextFastSPerKm).toBe(331);
    expect(nextWeek?.predictions[0]?.nextTimeS).toBe(1243);
    expect(nextWeek?.week[0]?.runType).toBe("easy");
  });

  it("reads no proposal and no trend", () => {
    expect(parseNextWeek(null)).toBeNull();
    expect(parseNextWeek(body({ trend: null }))?.trend).toBeNull();
  });

  it.each([
    ["status", "done"],
    ["weeks", ["7"]],
    ["zones", [{ name: "steady" }]],
  ])("rejects a bad %s", (key, value) => {
    expect(() => parseNextWeek(body({ [key]: value }))).toThrow(NextWeekError);
  });
});

describe("nextWeekClient", () => {
  afterEach(() => {
    vi.unstubAllGlobals();
  });

  it("approves by id", async () => {
    const fetch = vi.fn(() =>
      Promise.resolve(Response.json(body({ status: "approved" }))),
    );
    vi.stubGlobal("fetch", fetch);

    const nextWeek = await nextWeekClient.approve(12);

    expect(nextWeek?.status).toBe("approved");
    expect(fetch).toHaveBeenCalledWith("/api/next-week/12/approve", {
      method: "POST",
    });
  });
});
