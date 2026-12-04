import { afterEach, describe, expect, it, vi } from "vitest";

import {
  HEALTH_SIGNALS,
  HealthSignalsError,
  healthSignalsClient,
  parseHealthSignals,
} from "./healthSignalsApi";

function body(changes: Record<string, unknown> = {}): Record<string, unknown> {
  return {
    today: "2026-12-04",
    days: 14,
    sync: {
      state: "ok",
      last_synced_at: "2026-12-04T12:00:00Z",
      error: null,
    },
    signals: HEALTH_SIGNALS.map((signal) => ({
      signal,
      latest: { day: "2026-12-04", value: 51 },
      normal_range: { low: 54.75, high: 64.25 },
      points: [
        { day: "2026-12-03", value: null, average: null },
        { day: "2026-12-04", value: 51, average: 52.5 },
      ],
    })),
    ...changes,
  };
}

describe("parseHealthSignals", () => {
  afterEach(() => {
    vi.unstubAllGlobals();
  });

  it("reads every signal in camelCase, a null value and average as gaps", () => {
    const parsed = parseHealthSignals(body());

    expect(parsed.today).toBe("2026-12-04");
    expect(parsed.days).toBe(14);
    expect(parsed.sync).toEqual({
      state: "ok",
      lastSyncedAt: "2026-12-04T12:00:00Z",
      error: null,
    });
    expect(parsed.signals.map((s) => s.signal)).toEqual([...HEALTH_SIGNALS]);
    expect(parsed.signals[1]).toEqual({
      signal: "hrv",
      latest: { day: "2026-12-04", value: 51 },
      normalRange: { low: 54.75, high: 64.25 },
      points: [
        { day: "2026-12-03", value: null, average: null },
        { day: "2026-12-04", value: 51, average: 52.5 },
      ],
    });
  });

  it("reads a signal with no latest value and no normal range", () => {
    const signals = [
      { signal: "weight", latest: null, normal_range: null, points: [] },
    ];

    expect(parseHealthSignals(body({ signals })).signals).toEqual([
      { signal: "weight", latest: null, normalRange: null, points: [] },
    ]);
  });

  it("reads a failed sync with its error", () => {
    const sync = {
      state: "failed",
      last_synced_at: null,
      error: "Garmin rejected the key (401).",
    };

    expect(parseHealthSignals(body({ sync })).sync).toEqual({
      state: "failed",
      lastSyncedAt: null,
      error: "Garmin rejected the key (401).",
    });
  });

  it("refuses an unknown signal, a bad state or a value that is not a number", () => {
    const unknown = [
      { signal: "mood", latest: null, normal_range: null, points: [] },
    ];
    const sync = { state: "late", last_synced_at: null, error: null };
    const point = [{ day: "2026-12-04", value: "0", average: null }];
    const badPoint = [
      { signal: "hrv", latest: null, normal_range: null, points: point },
    ];

    expect(() => parseHealthSignals(body({ signals: unknown }))).toThrow(
      HealthSignalsError,
    );
    expect(() => parseHealthSignals(body({ sync }))).toThrow(
      HealthSignalsError,
    );
    expect(() => parseHealthSignals(body({ signals: badPoint }))).toThrow(
      HealthSignalsError,
    );
  });

  it("asks for the range in days", async () => {
    const fetch = vi.fn(() => Promise.resolve(Response.json(body())));
    vi.stubGlobal("fetch", fetch);

    await expect(healthSignalsClient(14)).resolves.toMatchObject({ days: 14 });
    expect(fetch).toHaveBeenCalledWith(
      "/api/health-signals?days=14",
      undefined,
    );
  });
});
