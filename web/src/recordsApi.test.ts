import { afterEach, describe, expect, it, vi } from "vitest";

import { RecordsError, parseRecords, recordsClient } from "./recordsApi";

const ACTIVITY = {
  garmin_id: 41,
  type: "run",
  name: "Turkey Trot 5K",
  started_at: "2025-11-27T08:00:00",
  duration_s: 1200,
  distance_m: 5100,
  average_hr: 171,
};

function body(changes: Record<string, unknown> = {}): Record<string, unknown> {
  return {
    efforts: [
      {
        distance: "5k",
        distance_m: 5000,
        top: [{ activity: ACTIVITY, elapsed_s: 1188.4 }],
        excluded: [],
      },
    ],
    longest_by_distance: [ACTIVITY],
    longest_by_duration: [],
    weeks: [{ starts_on: "2025-11-24", distance_m: 40_000, runs: 5 }],
    months: [],
    years: [],
    scanned_runs: 312,
    runs: 636,
    ...changes,
  };
}

describe("parseRecords", () => {
  it("reads the records", () => {
    const records = parseRecords(body());

    expect(records.efforts[0]?.distance).toBe("5k");
    expect(records.efforts[0]?.top[0]?.elapsedS).toBe(1188.4);
    expect(records.efforts[0]?.top[0]?.activity.garminId).toBe(41);
    expect(records.longestByDistance[0]?.name).toBe("Turkey Trot 5K");
    expect(records.weeks[0]).toEqual({
      startsOn: "2025-11-24",
      distanceM: 40_000,
      runs: 5,
    });
    expect([records.scannedRuns, records.runs]).toEqual([312, 636]);
  });

  it.each([
    ["efforts", [{ distance: "7k", distance_m: 7000, top: [], excluded: [] }]],
    ["longest_by_distance", [{ garmin_id: 41 }]],
    ["weeks", [{ starts_on: 20251124, distance_m: 1, runs: 1 }]],
    ["runs", null],
  ])("rejects a bad %s", (key, value) => {
    expect(() => parseRecords(body({ [key]: value }))).toThrow(RecordsError);
  });
});

describe("recordsClient", () => {
  afterEach(() => {
    vi.unstubAllGlobals();
  });

  it.each([
    ["exclude", "PUT"],
    ["restore", "DELETE"],
  ] as const)("%ss an effort by run and distance", async (call, method) => {
    const fetch = vi.fn(() => Promise.resolve(Response.json(body())));
    vi.stubGlobal("fetch", fetch);

    const records = await recordsClient[call](41, "half_marathon");

    expect(records.runs).toBe(636);
    expect(fetch).toHaveBeenCalledWith(
      "/api/records/efforts/41/half_marathon/excluded",
      { method },
    );
  });
});
