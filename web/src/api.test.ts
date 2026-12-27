import { afterEach, describe, expect, it, vi } from "vitest";

import {
  ADJUSTMENT_STATUSES,
  AdjustmentsError,
  buildsClient,
  DecisionError,
  DisruptionError,
  disruptionsClient,
  claudeClient,
  connectGarmin,
  fetchGarminConnection,
  fetchHealth,
  fetchActivities,
  fetchAdjustments,
  fetchMissedSessions,
  fetchRunReview,
  fetchSyncStatus,
  fetchWeeklyReview,
  linkClient,
  LinkError,
  paceZonesClient,
  plansClient,
  MoveBreaksError,
  PlansError,
  predictionsClient,
  RunReviewError,
  settingsClient,
  SickError,
  sickClient,
  nigglesClient,
  NiggleError,
  syncNow,
  waitingClient,
  WeeklyReviewError,
} from "./api";
import type { WeeklyTemplate } from "./api";
import { HevyError, hevyClient } from "./hevyApi";

function stubFetch(result: () => Promise<Response>): void {
  vi.stubGlobal("fetch", vi.fn(result));
}

describe("fetchHealth", () => {
  afterEach(() => {
    vi.unstubAllGlobals();
  });

  it("returns the health value", async () => {
    stubFetch(() =>
      Promise.resolve(Response.json({ status: "ok", schema_revision: "0001" })),
    );

    await expect(fetchHealth()).resolves.toEqual({
      status: "ok",
      schemaRevision: "0001",
    });
  });

  it("fails when the backend is not reachable", async () => {
    stubFetch(() => Promise.reject(new TypeError("fetch failed")));

    await expect(fetchHealth()).rejects.toThrow("not reachable");
  });

  it("fails on an error status with a non-JSON body", async () => {
    stubFetch(() =>
      Promise.resolve(new Response("Bad Gateway", { status: 502 })),
    );

    await expect(fetchHealth()).rejects.toThrow("status 502");
  });

  it("fails on a body that is not a health value", async () => {
    stubFetch(() => Promise.resolve(Response.json({ status: "maybe" })));

    await expect(fetchHealth()).rejects.toThrow("invalid response");
  });
});

describe("fetchGarminConnection", () => {
  afterEach(() => {
    vi.unstubAllGlobals();
  });

  it("returns the connection", async () => {
    stubFetch(() =>
      Promise.resolve(
        Response.json({
          connected: true,
          expires_on: "2027-10-03",
          days_left: 309,
          expires_soon: false,
        }),
      ),
    );

    await expect(fetchGarminConnection()).resolves.toEqual({
      connected: true,
      expiresOn: "2027-10-03",
      daysLeft: 309,
      expiresSoon: false,
    });
  });

  it("returns a connection with no key", async () => {
    stubFetch(() =>
      Promise.resolve(
        Response.json({
          connected: false,
          expires_on: null,
          days_left: null,
          expires_soon: false,
        }),
      ),
    );

    await expect(fetchGarminConnection()).resolves.toMatchObject({
      connected: false,
      expiresOn: null,
    });
  });

  it("fails with the detail of an error response", async () => {
    stubFetch(() =>
      Promise.resolve(
        Response.json({ detail: "Database unavailable" }, { status: 503 }),
      ),
    );

    await expect(fetchGarminConnection()).rejects.toThrow(
      "Database unavailable",
    );
  });

  it("fails on a body that is not a connection", async () => {
    stubFetch(() => Promise.resolve(Response.json({ connected: "yes" })));

    await expect(fetchGarminConnection()).rejects.toThrow("invalid response");
  });
});

describe("connectGarmin", () => {
  afterEach(() => {
    vi.unstubAllGlobals();
  });

  it("sends the key and the expiry date and returns the connection", async () => {
    const fetchMock = vi.fn(() =>
      Promise.resolve(
        Response.json({
          connected: true,
          expires_on: "2027-10-03",
          days_left: 309,
          expires_soon: false,
        }),
      ),
    );
    vi.stubGlobal("fetch", fetchMock);

    await expect(connectGarmin("my-key", "2027-10-03")).resolves.toEqual({
      connected: true,
      expiresOn: "2027-10-03",
      daysLeft: 309,
      expiresSoon: false,
    });
    expect(fetchMock).toHaveBeenCalledWith("/api/garmin/connection", {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ api_key: "my-key", expires_on: "2027-10-03" }),
    });
  });

  it("fails with the error text of a rejected key", async () => {
    stubFetch(() =>
      Promise.resolve(
        Response.json(
          { detail: "Garmin rejected this key (401)." },
          { status: 422 },
        ),
      ),
    );

    await expect(connectGarmin("bad", "2027-10-03")).rejects.toThrow(
      "Garmin rejected this key (401).",
    );
  });
});

describe("the sync client", () => {
  afterEach(() => {
    vi.unstubAllGlobals();
  });

  const body = {
    last_synced_at: "2026-11-29T16:12:00Z",
    last_attempt_at: "2026-11-29T16:30:00Z",
    failed: true,
    error: "Garmin is not reachable.",
    next_sync_at: "2026-11-29T17:00:00Z",
  };

  it("returns the sync status", async () => {
    stubFetch(() => Promise.resolve(Response.json(body)));

    await expect(fetchSyncStatus()).resolves.toEqual({
      lastSyncedAt: "2026-11-29T16:12:00Z",
      lastAttemptAt: "2026-11-29T16:30:00Z",
      failed: true,
      error: "Garmin is not reachable.",
      nextSyncAt: "2026-11-29T17:00:00Z",
    });
  });

  it("posts Sync now and fails with the detail of a conflict", async () => {
    const fetch = vi.fn(() =>
      Promise.resolve(
        Response.json({ detail: "Connect Garmin first." }, { status: 409 }),
      ),
    );
    vi.stubGlobal("fetch", fetch);

    await expect(syncNow()).rejects.toThrow("Connect Garmin first.");
    expect(fetch).toHaveBeenCalledWith("/api/garmin/sync", { method: "POST" });
  });

  it("fails on a body that is not a sync status", async () => {
    stubFetch(() => Promise.resolve(Response.json({ ...body, failed: "no" })));

    await expect(fetchSyncStatus()).rejects.toThrow("invalid response");
  });
});

describe("fetchActivities", () => {
  afterEach(() => {
    vi.unstubAllGlobals();
  });

  const listed = {
    garmin_id: 1,
    type: "run",
    name: "Easy run",
    started_at: "2026-11-25T06:30:00",
    duration_s: 2227,
    distance_m: 6470,
    average_hr: 138,
    thumbnail: [
      [40, -74],
      [40.001, -74],
    ],
    session: null,
    unplanned: false,
  };

  it("returns each activity with its thumbnail or none", async () => {
    stubFetch(() =>
      Promise.resolve(
        Response.json({
          activities: [listed, { ...listed, garmin_id: 2, thumbnail: null }],
        }),
      ),
    );

    const activities = await fetchActivities(null);

    expect(activities.map((a) => a.thumbnail)).toEqual([
      [
        [40, -74],
        [40.001, -74],
      ],
      null,
    ]);
  });

  it("fails on a thumbnail point that is not a pair", async () => {
    stubFetch(() =>
      Promise.resolve(
        Response.json({ activities: [{ ...listed, thumbnail: [[40]] }] }),
      ),
    );

    await expect(fetchActivities(null)).rejects.toThrow("invalid response");
  });

  it("returns the linked session of each activity, or that it is unplanned", async () => {
    const session = {
      id: 7,
      on: "2026-11-25",
      kind: "run",
      run_type: "long",
      description: "",
      distance_m: 14_484,
      state: "partial",
      manual_link: false,
    };
    const lift = { ...session, kind: "lift", run_type: null, distance_m: null };
    stubFetch(() =>
      Promise.resolve(
        Response.json({
          activities: [
            { ...listed, session },
            {
              ...listed,
              garmin_id: 2,
              session: { ...lift, state: "completed" },
            },
            { ...listed, garmin_id: 3, unplanned: true },
          ],
        }),
      ),
    );

    const activities = await fetchActivities(null);

    expect(activities.map((a) => [a.session, a.unplanned])).toEqual([
      [
        {
          id: 7,
          on: "2026-11-25",
          kind: "run",
          runType: "long",
          description: "",
          distanceM: 14_484,
          state: "partial",
          manualLink: false,
        },
        false,
      ],
      [
        {
          id: 7,
          on: "2026-11-25",
          kind: "lift",
          runType: null,
          description: "",
          distanceM: null,
          state: "completed",
          manualLink: false,
        },
        false,
      ],
      [null, true],
    ]);
  });

  it.each([
    ["a session state", { session: { state: "done" } }],
    ["an unplanned flag", { unplanned: null }],
    [
      "a session with no manual flag",
      {
        session: {
          id: 7,
          on: "2026-11-25",
          kind: "run",
          run_type: "long",
          description: "",
          distance_m: 14_484,
          state: "partial",
        },
      },
    ],
  ])("fails on %s it does not know", async (_, change) => {
    stubFetch(() =>
      Promise.resolve(
        Response.json({ activities: [{ ...listed, ...change }] }),
      ),
    );

    await expect(fetchActivities(null)).rejects.toThrow("invalid response");
  });
});

describe("fetchMissedSessions", () => {
  const missed = {
    id: 9,
    on: "2026-11-27",
    kind: "run",
    run_type: "easy",
    description: "",
    distance_m: 4828,
    state: "missed",
    manual_link: false,
  };

  it("reads the missed sessions from a date", async () => {
    const fetch = vi.fn(() =>
      Promise.resolve(Response.json({ sessions: [missed] })),
    );
    vi.stubGlobal("fetch", fetch);

    const sessions = await fetchMissedSessions("2026-09-07");

    expect(sessions).toEqual([
      {
        id: 9,
        on: "2026-11-27",
        kind: "run",
        runType: "easy",
        description: "",
        distanceM: 4828,
        state: "missed",
        manualLink: false,
      },
    ]);
    expect(fetch).toHaveBeenCalledWith(
      "/api/sessions/missed?since=2026-09-07",
      undefined,
    );
  });

  it.each([
    ["no session", { sessions: [null] }],
    ["a session state", { sessions: [{ ...missed, state: "late" }] }],
    ["a body", { activities: [] }],
  ])("fails on %s it does not know", async (_, body) => {
    stubFetch(() => Promise.resolve(Response.json(body)));

    await expect(fetchMissedSessions(null)).rejects.toThrow("invalid response");
  });
});

describe("fetchRunReview", () => {
  afterEach(() => {
    vi.unstubAllGlobals();
  });

  const activity = {
    garmin_id: 1,
    type: "run",
    name: "Easy run",
    started_at: "2026-11-25T06:30:00",
    duration_s: 2227,
    distance_m: 6470,
    average_hr: 138,
  };
  const lap = {
    name: "Lap 1",
    distance_m: 1609.34,
    timer_s: 560,
    average_hr: 136,
    score: null,
  };
  const unlinked = {
    session: null,
    unplanned: false,
    rep_zone: null,
    linkable: false,
    lap_steps: null,
    efforts: [],
  };
  const totals = { max_hr: 173, ascent_m: 20, cadence_spm: 160 };
  const split = {
    distance_m: 1609.344,
    timer_s: 559.3,
    average_hr: 136,
    elevation_change_m: -0.9,
  };

  const kmSplit = {
    distance_m: 1000,
    timer_s: 347.5,
    average_hr: null,
    elevation_change_m: 2.1,
  };

  const effort = {
    distance: "5k",
    distance_m: 5000,
    elapsed_s: 1500.5,
    excluded: false,
    rank: 3,
  };

  const route = {
    points: [
      [40, -74, 0],
      [40.001, -74, 2],
    ],
    pace_bounds_s_per_m: [0.3, 0.35],
  };

  it("returns the activity, the totals, the laps, the splits and the route", async () => {
    const fetch = vi.fn(() =>
      Promise.resolve(
        Response.json({
          activity,
          file: "read",
          totals,
          laps: [lap],
          splits: [split],
          km_splits: [kmSplit],
          route,
          chart: [
            [0, null, 130, 300.2],
            [10.5, 0.3446, null, null],
          ],
          ...unlinked,
          hr_zones: [
            { zone: 1, floor_bpm: null, ceiling_bpm: 130, time_s: 600 },
            { zone: 5, floor_bpm: 170, ceiling_bpm: null, time_s: 1627 },
          ],
          efforts: [effort],
        }),
      ),
    );
    vi.stubGlobal("fetch", fetch);

    const review = await fetchRunReview(1);

    expect(fetch).toHaveBeenCalledWith("/api/activities/1", undefined);
    expect(review.file).toBe("read");
    expect(review.activity.name).toBe("Easy run");
    expect(review.totals).toEqual({ maxHr: 173, ascentM: 20, cadenceSpm: 160 });
    expect(review.laps).toEqual([
      {
        name: "Lap 1",
        distanceM: 1609.34,
        timerS: 560,
        averageHr: 136,
        score: null,
      },
    ]);
    expect([review.session, review.unplanned, review.repZone]).toEqual([
      null,
      false,
      null,
    ]);
    expect(review.splits).toEqual([
      {
        distanceM: 1609.344,
        timerS: 559.3,
        averageHr: 136,
        elevationChangeM: -0.9,
      },
    ]);
    expect(review.kmSplits).toEqual([
      {
        distanceM: 1000,
        timerS: 347.5,
        averageHr: null,
        elevationChangeM: 2.1,
      },
    ]);
    expect(review.route).toEqual({
      points: [
        { lat: 40, lon: -74, band: 0 },
        { lat: 40.001, lon: -74, band: 2 },
      ],
      paceBounds: [0.3, 0.35],
    });
    expect(review.chart).toEqual([
      { distanceM: 0, paceSPerM: null, heartRate: 130, altitudeM: 300.2 },
      { distanceM: 10.5, paceSPerM: 0.3446, heartRate: null, altitudeM: null },
    ]);
    expect(review.hrZones).toEqual([
      { zone: 1, floorBpm: null, ceilingBpm: 130, timeS: 600 },
      { zone: 5, floorBpm: 170, ceilingBpm: null, timeS: 1627 },
    ]);
    expect(review.efforts).toEqual([
      {
        distance: "5k",
        distanceM: 5000,
        elapsedS: 1500.5,
        excluded: false,
        rank: 3,
      },
    ]);
  });

  it("reads a route at an even pace and a review with no route", async () => {
    const even = { ...route, pace_bounds_s_per_m: null };
    stubFetch(() =>
      Promise.resolve(
        Response.json({
          activity,
          file: "read",
          totals,
          laps: [],
          splits: [],
          km_splits: [],
          route: even,
          chart: [],
          hr_zones: null,
          ...unlinked,
        }),
      ),
    );
    expect((await fetchRunReview(1)).route?.paceBounds).toBeNull();

    stubFetch(() =>
      Promise.resolve(
        Response.json({
          activity,
          file: "none",
          totals: null,
          laps: [],
          splits: [],
          km_splits: [],
          route: null,
          chart: [],
          hr_zones: null,
          ...unlinked,
        }),
      ),
    );
    expect((await fetchRunReview(1)).route).toBeNull();
  });

  it("fails on a route point with an unknown band", async () => {
    const bad = { ...route, points: [[40, -74, 3]] };
    stubFetch(() =>
      Promise.resolve(
        Response.json({
          activity,
          file: "read",
          totals,
          laps: [],
          splits: [],
          km_splits: [],
          route: bad,
          chart: [],
          hr_zones: null,
          ...unlinked,
        }),
      ),
    );

    await expect(fetchRunReview(1)).rejects.toThrow("invalid response");
  });

  it("fails on a chart point that is not four values", async () => {
    stubFetch(() =>
      Promise.resolve(
        Response.json({
          activity,
          file: "read",
          totals,
          laps: [],
          splits: [],
          km_splits: [],
          route: null,
          chart: [[0, null, 130]],
          hr_zones: null,
          ...unlinked,
        }),
      ),
    );

    await expect(fetchRunReview(1)).rejects.toThrow("invalid response");
  });

  const scored = {
    activity,
    file: "read",
    totals,
    laps: [
      { ...lap, name: "Rep 1", score: { verdict: "slow", off_s_per_km: 4 } },
    ],
    splits: [],
    km_splits: [],
    route: null,
    chart: [],
    hr_zones: null,
    session: {
      id: 7,
      on: "2026-11-25",
      kind: "run",
      run_type: "threshold",
      description: "Cruise intervals",
      distance_m: 8000,
      state: "completed",
      manual_link: true,
    },
    unplanned: false,
    rep_zone: { name: "threshold", slow_s_per_km: 280, fast_s_per_km: 270 },
    linkable: true,
    lap_steps: null,
    efforts: [],
  };

  const step = {
    kind: "rep",
    name: "Threshold",
    planned_m: 2414,
    zone: "threshold",
    laps: [0],
    distance_m: 1609.34,
    timer_s: 560,
    average_hr: 136,
    score: { verdict: "in_zone", off_s_per_km: 0 },
  };

  it("reads the laps matched to the steps of the session", async () => {
    const body = {
      ...scored,
      lap_steps: { match: "manual", steps: [step], matching: [0] },
    };
    stubFetch(() => Promise.resolve(Response.json(body)));

    const review = await fetchRunReview(1);

    expect(review.lapSteps).toEqual({
      match: "manual",
      matching: [0],
      steps: [
        {
          kind: "rep",
          name: "Threshold",
          plannedM: 2414,
          zone: "threshold",
          laps: [0],
          distanceM: 1609.34,
          timerS: 560,
          averageHr: 136,
          score: { verdict: "in_zone", offSPerKm: 0 },
        },
      ],
    });
  });

  it("reads the linked session, the zone and the score of each rep", async () => {
    stubFetch(() => Promise.resolve(Response.json(scored)));

    const review = await fetchRunReview(1);

    expect(review.laps[0]?.score).toEqual({ verdict: "slow", offSPerKm: 4 });
    expect(review.session).toEqual({
      id: 7,
      on: "2026-11-25",
      kind: "run",
      runType: "threshold",
      description: "Cruise intervals",
      distanceM: 8000,
      state: "completed",
      manualLink: true,
    });
    expect(review.linkable).toBe(true);
    expect(review.repZone).toEqual({
      name: "threshold",
      slowSPerKm: 280,
      fastSPerKm: 270,
      heartRate: null,
    });
  });

  it.each([
    ["an unknown verdict", { laps: [{ ...lap, score: { verdict: "close" } }] }],
    ["an unknown zone", { rep_zone: { name: "z2" } }],
    ["no linked session key", { session: undefined }],
    ["no linkable flag", { linkable: undefined }],
    ["no best efforts", { efforts: undefined }],
    [
      "a best effort over an unknown distance",
      { efforts: [{ ...effort, distance: "7k" }] },
    ],
    [
      "a best effort with no time",
      { efforts: [{ ...effort, elapsed_s: null }] },
    ],
    ["no laps by step key", { lap_steps: undefined }],
    [
      "an unknown match",
      { lap_steps: { match: "maybe", steps: [], matching: [] } },
    ],
    [
      "a step of an unknown kind",
      {
        lap_steps: {
          match: "automatic",
          steps: [{ ...step, kind: "jog" }],
          matching: [0],
        },
      },
    ],
    ["a linkable flag that is not a boolean", { linkable: "yes" }],
    [
      "a manual link that is not a boolean",
      { session: { ...scored.session, manual_link: "yes" } },
    ],
  ])("fails on %s", async (_name, change) => {
    stubFetch(() => Promise.resolve(Response.json({ ...scored, ...change })));

    await expect(fetchRunReview(1)).rejects.toThrow(RunReviewError);
  });

  it("fails on a body that is not a review", async () => {
    stubFetch(() =>
      Promise.resolve(
        Response.json({
          activity,
          file: "maybe",
          totals: null,
          laps: [],
          splits: [],
          km_splits: [],
          route: null,
        }),
      ),
    );

    await expect(fetchRunReview(1)).rejects.toThrow("invalid response");
  });
});

describe("the link client", () => {
  afterEach(() => {
    vi.unstubAllGlobals();
  });

  const thursday = {
    id: 7,
    on: "2026-11-26",
    kind: "run",
    run_type: "threshold",
    description: "Cruise intervals",
    distance_m: 8000,
    state: "completed",
    manual_link: false,
  };
  const friday = {
    ...thursday,
    id: 8,
    on: "2026-11-27",
    run_type: "easy",
    description: "",
    state: "missed",
  };

  it("lists the sessions of the week with the activity of each", async () => {
    const fetchMock = vi.fn(() =>
      Promise.resolve(
        Response.json({
          week_starts_on: "2026-11-23",
          current_session_id: 7,
          sessions: [
            { session: thursday, activity_name: "Cruise run" },
            { session: friday, activity_name: null },
          ],
        }),
      ),
    );
    vi.stubGlobal("fetch", fetchMock);

    const choices = await linkClient.choices(4);

    expect(fetchMock).toHaveBeenCalledWith("/api/activities/4/link", undefined);
    expect(choices.weekStartsOn).toBe("2026-11-23");
    expect(choices.currentSessionId).toBe(7);
    expect(choices.sessions.map((c) => [c.session.id, c.activityName])).toEqual(
      [
        [7, "Cruise run"],
        [8, null],
      ],
    );
    expect(choices.sessions[1]?.session.runType).toBe("easy");
  });

  const move = {
    activities: [
      {
        garmin_id: 4,
        name: "Cruise run",
        session: { ...friday, state: "completed", manual_link: true },
      },
      { garmin_id: 5, name: "Seeded run", session: null },
    ],
    sessions: [
      {
        before: "completed",
        session: { ...thursday, state: "missed" },
        activity_name: null,
      },
      {
        before: "missed",
        session: { ...friday, state: "completed", manual_link: true },
        activity_name: "Cruise run",
      },
    ],
  };

  it("previews a move that displaces another activity", async () => {
    const fetchMock = vi.fn(() => Promise.resolve(Response.json(move)));
    vi.stubGlobal("fetch", fetchMock);

    const preview = await linkClient.preview(4, 8);

    expect(fetchMock).toHaveBeenCalledWith(
      "/api/activities/4/link/preview?session_id=8",
      undefined,
    );
    expect(
      preview.activities.map((a) => [a.garminId, a.name, a.session?.id]),
    ).toEqual([
      [4, "Cruise run", 8],
      [5, "Seeded run", undefined],
    ]);
    expect(preview.activities[0]?.session?.manualLink).toBe(true);
    expect(
      preview.sessions.map((c) => [
        c.before,
        c.session.id,
        c.session.state,
        c.activityName,
      ]),
    ).toEqual([
      ["completed", 7, "missed", null],
      ["missed", 8, "completed", "Cruise run"],
    ]);
  });

  it("previews a removal with no session id", async () => {
    const fetchMock = vi.fn(() =>
      Promise.resolve(Response.json({ activities: [], sessions: [] })),
    );
    vi.stubGlobal("fetch", fetchMock);

    expect(await linkClient.preview(4, null)).toEqual({
      activities: [],
      sessions: [],
    });
    expect(fetchMock).toHaveBeenCalledWith(
      "/api/activities/4/link/preview",
      undefined,
    );
  });

  it("saves a removal with a null session id and returns what it saved", async () => {
    const fetchMock = vi.fn(() => Promise.resolve(Response.json(move)));
    vi.stubGlobal("fetch", fetchMock);

    const saved = await linkClient.save(4, null);

    expect(saved.sessions).toHaveLength(2);
    expect(fetchMock).toHaveBeenCalledWith(
      "/api/activities/4/link",
      expect.objectContaining({
        method: "PUT",
        body: '{"session_id":null}',
      }),
    );
  });

  it("shows the reason the backend refuses a link", async () => {
    stubFetch(() =>
      Promise.resolve(
        Response.json(
          { detail: "The plan changed. Open the link again." },
          { status: 409 },
        ),
      ),
    );

    await expect(linkClient.save(4, 8)).rejects.toThrow(
      new LinkError("The plan changed. Open the link again."),
    );
  });

  it.each([
    [
      "a choice with no session",
      {
        week_starts_on: "2026-11-23",
        current_session_id: null,
        sessions: [{ session: null, activity_name: null }],
      },
      "choices",
    ],
    [
      "a session change with an unknown state",
      { ...move, sessions: [{ ...move.sessions[0], before: "done" }] },
      "preview",
    ],
    [
      "a session change with no session",
      { ...move, sessions: [{ ...move.sessions[0], session: null }] },
      "preview",
    ],
    [
      "a moved activity with no name",
      { ...move, activities: [{ garmin_id: 5, session: null }] },
      "preview",
    ],
  ] as const)("fails on %s", async (_name, body, call) => {
    stubFetch(() => Promise.resolve(Response.json(body)));

    await expect(
      call === "choices" ? linkClient.choices(4) : linkClient.preview(4, 8),
    ).rejects.toThrow(LinkError);
  });
});

describe("the settings client", () => {
  afterEach(() => {
    vi.unstubAllGlobals();
  });

  const body = {
    run_days: ["tuesday", "sunday"],
    long_run_day: "sunday",
    lifting_days: [],
    max_session_min: 45,
    max_long_run_min: 120,
    long_run_share_max: 0.45,
    long_run_max_m: 32_186.88,
  };
  const template: WeeklyTemplate = {
    runDays: ["tuesday", "sunday"],
    longRunDay: "sunday",
    liftingDays: [],
    maxSessionMin: 45,
    maxLongRunMin: 120,
    longRunShareMax: 0.45,
    longRunMaxM: 32_186.88,
  };

  it("reads the units", async () => {
    stubFetch(() =>
      Promise.resolve(Response.json({ distance: "km", weight: "lb" })),
    );

    await expect(settingsClient.getUnits()).resolves.toEqual({
      distance: "km",
      weight: "lb",
    });
  });

  it("fails on units it does not know", async () => {
    stubFetch(() =>
      Promise.resolve(Response.json({ distance: "yd", weight: "lb" })),
    );

    await expect(settingsClient.getUnits()).rejects.toThrow("invalid response");
  });

  it("saves the units with a PUT", async () => {
    const fetchMock = vi.fn(() =>
      Promise.resolve(Response.json({ distance: "km", weight: "kg" })),
    );
    vi.stubGlobal("fetch", fetchMock);

    await settingsClient.saveUnits({ distance: "km", weight: "kg" });

    expect(fetchMock).toHaveBeenCalledWith(
      "/api/settings/units",
      expect.objectContaining({
        method: "PUT",
        body: JSON.stringify({ distance: "km", weight: "kg" }),
      }),
    );
  });

  it("reads the weekly template", async () => {
    stubFetch(() => Promise.resolve(Response.json(body)));

    await expect(settingsClient.getWeeklyTemplate()).resolves.toEqual(template);
  });

  it("saves the weekly template in snake case and reads what it did to the plan", async () => {
    const fetchMock = vi.fn(() =>
      Promise.resolve(
        Response.json({ template: body, rebuild: "no_plan", build: null }),
      ),
    );
    vi.stubGlobal("fetch", fetchMock);

    await expect(settingsClient.saveWeeklyTemplate(template)).resolves.toEqual({
      template,
      rebuild: "no_plan",
      build: null,
    });

    expect(fetchMock).toHaveBeenCalledWith(
      "/api/settings/weekly-template",
      expect.objectContaining({ method: "PUT", body: JSON.stringify(body) }),
    );
  });

  it("reads the home gym and saves it in snake case", async () => {
    const homeGym = {
      catalog: [{ key: "kettlebell", name: "Kettlebell" }],
      gear: ["kettlebell"],
      custom_gear: ["Sled"],
    };
    const fetchMock = vi.fn(() => Promise.resolve(Response.json(homeGym)));
    vi.stubGlobal("fetch", fetchMock);

    const read = await settingsClient.getHomeGym();
    await settingsClient.saveHomeGym(read);

    expect(read).toEqual({
      catalog: [{ key: "kettlebell", name: "Kettlebell" }],
      gear: ["kettlebell"],
      customGear: ["Sled"],
    });
    expect(fetchMock).toHaveBeenLastCalledWith(
      "/api/settings/home-gym",
      expect.objectContaining({
        method: "PUT",
        body: JSON.stringify({ gear: ["kettlebell"], custom_gear: ["Sled"] }),
      }),
    );
  });

  const exercise = {
    key: "goblet_squat",
    name: "Goblet squat",
    group: "legs",
    needs: [["Dumbbells", "Kettlebell"]],
    approved: true,
  };

  it("reads the exercises and saves the approved ones", async () => {
    const fetchMock = vi.fn(() =>
      Promise.resolve(Response.json({ exercises: [exercise] })),
    );
    vi.stubGlobal("fetch", fetchMock);

    await expect(settingsClient.getExercises()).resolves.toEqual([exercise]);
    await settingsClient.saveApprovedExercises(["goblet_squat"]);

    expect(fetchMock).toHaveBeenLastCalledWith(
      "/api/settings/exercises",
      expect.objectContaining({
        method: "PUT",
        body: JSON.stringify({ approved: ["goblet_squat"] }),
      }),
    );
  });

  it("fails on an exercise group it does not know", async () => {
    stubFetch(() =>
      Promise.resolve(
        Response.json({ exercises: [{ ...exercise, group: "arms" }] }),
      ),
    );

    await expect(settingsClient.getExercises()).rejects.toThrow(
      "invalid response",
    );
  });

  const corrections = {
    weekly_distance_m: null,
    runs_per_week: 4.5,
    longest_run_m: null,
    easy_pace_s_per_km: null,
  };
  const baseline = {
    weeks: [{ start: "2026-11-30", meters: 8000 }],
    history_weeks: 5,
    proposed: {
      weekly_distance_m: 40000,
      runs_per_week: 4,
      longest_run_m: 16000,
      easy_pace_s_per_km: 330,
      longest_run_on: "2026-11-14",
      easy_runs: 10,
    },
    corrections,
  };

  it("reads the baseline and saves the corrections in snake case", async () => {
    const fetchMock = vi.fn(() => Promise.resolve(Response.json(baseline)));
    vi.stubGlobal("fetch", fetchMock);

    const read = await settingsClient.getBaseline();
    await settingsClient.saveBaselineCorrections(read.corrections);

    expect(read).toEqual({
      weeks: [{ start: "2026-11-30", meters: 8000 }],
      historyWeeks: 5,
      proposed: {
        weeklyDistanceM: 40000,
        runsPerWeek: 4,
        longestRunM: 16000,
        easyPaceSPerKm: 330,
        longestRunOn: "2026-11-14",
        easyRuns: 10,
      },
      corrections: {
        weeklyDistanceM: null,
        runsPerWeek: 4.5,
        longestRunM: null,
        easyPaceSPerKm: null,
      },
    });
    expect(fetchMock).toHaveBeenLastCalledWith(
      "/api/settings/baseline",
      expect.objectContaining({
        method: "PUT",
        body: JSON.stringify(corrections),
      }),
    );
  });

  it.each([
    ["recovery-length", { length: "two_weeks" }, "two_weeks"],
    ["week-start", { day: "sunday" }, "sunday"],
  ] as const)(
    "reads the %s setting and saves it with a PUT",
    async (path, body, value) => {
      const fetchMock = vi.fn(() => Promise.resolve(Response.json(body)));
      vi.stubGlobal("fetch", fetchMock);
      const [get, save] =
        path === "week-start"
          ? [
              settingsClient.getWeekStart,
              () => settingsClient.saveWeekStart("sunday"),
            ]
          : [
              settingsClient.getRecoveryLength,
              () => settingsClient.saveRecoveryLength("two_weeks"),
            ];

      await expect(get()).resolves.toBe(value);
      await save();

      expect(fetchMock).toHaveBeenNthCalledWith(
        1,
        `/api/settings/${path}`,
        undefined,
      );
      expect(fetchMock).toHaveBeenLastCalledWith(
        `/api/settings/${path}`,
        expect.objectContaining({ method: "PUT", body: JSON.stringify(body) }),
      );
    },
  );

  it("reads the rest timers and saves them with a PUT", async () => {
    const fetchMock = vi.fn(() =>
      Promise.resolve(Response.json({ legs_s: 90, core_s: 45, upper_s: 60 })),
    );
    vi.stubGlobal("fetch", fetchMock);

    await expect(settingsClient.getRestTimers()).resolves.toEqual({
      legsS: 90,
      coreS: 45,
      upperS: 60,
    });
    await settingsClient.saveRestTimers({ legsS: 120, coreS: 30, upperS: 60 });

    expect(fetchMock).toHaveBeenLastCalledWith(
      "/api/settings/rest-timers",
      expect.objectContaining({
        method: "PUT",
        body: JSON.stringify({ legs_s: 120, core_s: 30, upper_s: 60 }),
      }),
    );
  });

  it("fails on a recovery block length it does not know", async () => {
    stubFetch(() => Promise.resolve(Response.json({ length: "three_weeks" })));

    await expect(settingsClient.getRecoveryLength()).rejects.toThrow(
      "invalid response",
    );
  });

  it("reads a baseline with no proposal", async () => {
    stubFetch(() =>
      Promise.resolve(
        Response.json({ ...baseline, history_weeks: 2, proposed: null }),
      ),
    );

    await expect(settingsClient.getBaseline()).resolves.toMatchObject({
      historyWeeks: 2,
      proposed: null,
    });
  });

  it("fails on a correction that is not a number", async () => {
    stubFetch(() =>
      Promise.resolve(
        Response.json({
          ...baseline,
          corrections: { ...corrections, runs_per_week: "4" },
        }),
      ),
    );

    await expect(settingsClient.getBaseline()).rejects.toThrow(
      "invalid response",
    );
  });

  it("gives the reason when the template breaks a rule", async () => {
    stubFetch(() =>
      Promise.resolve(
        Response.json(
          { detail: "Pick at least one run day." },
          { status: 422 },
        ),
      ),
    );

    await expect(
      settingsClient.saveWeeklyTemplate({ ...template, runDays: [] }),
    ).rejects.toThrow("Pick at least one run day.");
  });
});

describe("the pace zones client", () => {
  afterEach(() => {
    vi.unstubAllGlobals();
  });

  const body = {
    method: "Daniels VDOT",
    vdot: 46.263,
    result: {
      name: "10K",
      distance_m: 10000,
      duration_s: 2650,
      run_on: "2026-10-31",
      garmin_id: null,
    },
    zones: [
      {
        name: "threshold",
        slow_s_per_km: 284.89,
        fast_s_per_km: 271.75,
        heart_rate: { low_zone: 4, high_zone: 4, low_bpm: 156, high_bpm: 169 },
      },
      {
        name: "repetition",
        slow_s_per_km: 230,
        fast_s_per_km: 220,
        heart_rate: null,
      },
    ],
  };

  it("reads the zones, or none before the first result", async () => {
    stubFetch(() => Promise.resolve(Response.json(body)));
    await expect(paceZonesClient.get()).resolves.toEqual({
      result: {
        name: "10K",
        distanceM: 10000,
        durationS: 2650,
        runOn: "2026-10-31",
        garminId: null,
      },
      zones: [
        {
          name: "threshold",
          slowSPerKm: 284.89,
          fastSPerKm: 271.75,
          heartRate: { lowZone: 4, highZone: 4, lowBpm: 156, highBpm: 169 },
        },
        {
          name: "repetition",
          slowSPerKm: 230,
          fastSPerKm: 220,
          heartRate: null,
        },
      ],
    });

    stubFetch(() => Promise.resolve(Response.json(null)));
    await expect(paceZonesClient.get()).resolves.toBeNull();
  });

  it("fails on a zone it does not know", async () => {
    stubFetch(() =>
      Promise.resolve(
        Response.json({ ...body, zones: [{ ...body.zones[0], name: "M" }] }),
      ),
    );

    await expect(paceZonesClient.get()).rejects.toThrow("invalid response");
  });

  it("posts a hand entry in snake case and a Garmin run by its id", async () => {
    const fetchMock = vi.fn(() =>
      Promise.resolve(Response.json(body, { status: 201 })),
    );
    vi.stubGlobal("fetch", fetchMock);

    await paceZonesClient.log({
      distanceM: 10000,
      durationS: 2650,
      runOn: "2026-10-31",
      name: "10K",
    });
    await paceZonesClient.preview({ garminId: 1000 });

    expect(fetchMock).toHaveBeenCalledWith(
      "/api/results",
      expect.objectContaining({
        method: "POST",
        body: JSON.stringify({
          distance_m: 10000,
          duration_s: 2650,
          run_on: "2026-10-31",
          name: "10K",
        }),
      }),
    );
    expect(fetchMock).toHaveBeenCalledWith(
      "/api/pace-zones/preview",
      expect.objectContaining({ body: JSON.stringify({ garmin_id: 1000 }) }),
    );
  });

  it("gives the reason of a failed field validation", async () => {
    const detail = [
      { loc: ["body"], msg: "Value error, Pick a run.", type: "value_error" },
    ];
    stubFetch(() =>
      Promise.resolve(Response.json({ detail }, { status: 422 })),
    );

    await expect(paceZonesClient.log({ garminId: 1 })).rejects.toThrow(
      /^Pick a run\.$/,
    );
  });
});

describe("the predictions client", () => {
  afterEach(() => {
    vi.unstubAllGlobals();
  });

  const body = {
    method: "Daniels VDOT equivalent time",
    distance_m: 21097.5,
    time_s: 6045.2,
    fast_s: 5924,
    slow_s: 6166,
    goal_s: 5940,
    result: {
      name: "10K",
      distance_m: 10000,
      duration_s: 2650,
      run_on: "2026-10-31",
      garmin_id: null,
    },
    longest_run_m: 10000,
  };

  it("reads the range for a distance, or none with no result or baseline", async () => {
    const fetchMock = vi.fn(() => Promise.resolve(Response.json(body)));
    vi.stubGlobal("fetch", fetchMock);
    await expect(predictionsClient.get(21097.5)).resolves.toEqual({
      method: "Daniels VDOT equivalent time",
      distanceM: 21097.5,
      timeS: 6045.2,
      fastS: 5924,
      slowS: 6166,
      goalS: 5940,
      result: {
        name: "10K",
        distanceM: 10000,
        durationS: 2650,
        runOn: "2026-10-31",
        garminId: null,
      },
      longestRunM: 10000,
    });
    expect(fetchMock).toHaveBeenCalledWith(
      "/api/predictions?distance_m=21097.5",
      undefined,
    );

    stubFetch(() => Promise.resolve(Response.json(null)));
    await expect(predictionsClient.get(5000)).resolves.toBeNull();
  });

  it("fails on a range that is not in whole seconds", async () => {
    stubFetch(() =>
      Promise.resolve(Response.json({ ...body, fast_s: 5924.5 })),
    );

    await expect(predictionsClient.get(21097.5)).rejects.toThrow(
      "invalid response",
    );
  });
});

describe("the Claude client", () => {
  afterEach(() => {
    vi.unstubAllGlobals();
  });

  it("reads the login and the calls of the last 7 days", async () => {
    stubFetch(() =>
      Promise.resolve(
        Response.json({
          logged_in: true,
          method: "claude.ai",
          expires_at: "2026-12-18T09:00:00Z",
          calls_7_days: 3,
        }),
      ),
    );

    await expect(claudeClient.get()).resolves.toEqual({
      loggedIn: true,
      method: "claude.ai",
      expiresAt: "2026-12-18T09:00:00Z",
      calls7Days: 3,
    });
  });

  it("fails on a body that is not a login state", async () => {
    stubFetch(() => Promise.resolve(Response.json({ logged_in: true })));

    await expect(claudeClient.get()).rejects.toThrow("invalid response");
  });
});

describe("the adjustments client", () => {
  afterEach(() => {
    vi.unstubAllGlobals();
  });

  const session = {
    id: null,
    on: "2026-12-10",
    kind: "run",
    run_type: "easy",
    description: "",
    distance_m: 8046.72,
    state: "planned",
    manual_link: false,
  };
  const applied = {
    id: 2,
    at: "2026-12-10T13:02:00Z",
    kind: "minor",
    trigger: "pace",
    trigger_on: "2026-12-09",
    trigger_run_type: "easy",
    facts: {
      planned_m: 8046.72,
      done_m: 8100,
      pace: {
        basis: "average",
        zone: "easy",
        pace_s_per_km: 290.5,
        off_s_per_km: 16.5,
        direction: "fast",
        limit_s_per_km: 15,
        fired: true,
      },
      heart_rate: null,
      sessions: null,
      completed: null,
    },
    status: "applied",
    reason: "Moved Thursday's easy run to Friday.",
    tries: 1,
    sessions_changed: 1,
    changes: [{ before: session, after: { ...session, on: "2026-12-11" } }],
    failures: [],
    weeks: [],
    rules: [],
    note: null,
    follows_id: null,
    reject_note: null,
    expires_on: null,
    undoes_id: null,
    undoable: true,
    disruption: null,
  };
  const hardDays = { guardrail: "hard_days", detail: "Hard days.", week: 1 };
  const failed = {
    ...applied,
    id: 1,
    kind: null,
    facts: {
      planned_m: 8000,
      done_m: null,
      pace: null,
      heart_rate: null,
      sessions: null,
      completed: null,
    },
    status: "failed",
    changes: [],
    failures: [{ number: 1, failures: [hardDays] }],
  };
  const limits = {
    disruption_proposal_min_days: 4,
    disruption_nearby_weeks: 1,
    suggestion_days: 3,
    suggestion_shorter_share: 0.7,
  };

  function serve(body: unknown): void {
    stubFetch(() => Promise.resolve(Response.json(body)));
  }

  it("reads the log, the calls of the last 7 days and the limits", async () => {
    serve({
      adjustments: [applied, failed],
      calls_7_days: 4,
      limits,
      job_on: true,
    });

    const log = await fetchAdjustments();

    const { changes, facts, ...row } = log.adjustments[0] ?? failed;
    expect(row).toEqual({
      id: 2,
      at: "2026-12-10T13:02:00Z",
      kind: "minor",
      trigger: "pace",
      triggerOn: "2026-12-09",
      triggerRunType: "easy",
      status: "applied",
      reason: "Moved Thursday's easy run to Friday.",
      tries: 1,
      sessionsChanged: 1,
      failures: [],
      weeks: [],
      rules: [],
      note: null,
      followsId: null,
      rejectNote: null,
      expiresOn: null,
      undoesId: null,
      undoable: true,
      disruption: null,
    });
    expect(changes).toMatchObject([
      {
        before: { on: "2026-12-10", runType: "easy" },
        after: { on: "2026-12-11" },
      },
    ]);
    expect(facts).toEqual({
      plannedM: 8046.72,
      doneM: 8100,
      pace: {
        basis: "average",
        zone: "easy",
        paceSPerKm: 290.5,
        offSPerKm: 16.5,
        direction: "fast",
        limitSPerKm: 15,
        fired: true,
      },
      heartRate: null,
      sessions: null,
      completed: null,
    });
    // A failed row has no kind and the guardrails of each failed try.
    const second = log.adjustments[1];
    expect([second?.kind, second?.facts?.pace]).toEqual([null, null]);
    expect(second?.failures[0]?.failures[0]?.detail).toBe("Hard days.");
    expect([log.calls7Days, log.jobOn]).toEqual([4, true]);
    expect(log.limits).toEqual({
      disruptionProposalMinDays: 4,
      disruptionNearbyWeeks: 1,
      suggestionDays: 3,
      suggestionShorterShare: 0.7,
    });
  });

  it("reads a weekly review with the score of its week", async () => {
    const review = {
      ...applied,
      trigger: "weekly_review",
      trigger_on: "2026-12-13",
      trigger_run_type: null,
      facts: {
        planned_m: 35405,
        done_m: 29290,
        pace: null,
        heart_rate: null,
        sessions: 6,
        completed: 4,
      },
      changes: [{ before: null, after: { ...session, on: "2026-12-21" } }],
    };
    serve({ adjustments: [review], calls_7_days: 1, limits, job_on: true });

    const [row] = (await fetchAdjustments()).adjustments;

    expect([row?.trigger, row?.facts?.sessions, row?.facts?.completed]).toEqual(
      ["weekly_review", 6, 4],
    );
    // The facts of every row hold the two counts, null or not.
    const old = { ...review.facts, sessions: undefined };
    serve({
      adjustments: [{ ...review, facts: old }],
      calls_7_days: 1,
      limits,
      job_on: true,
    });
    await expect(fetchAdjustments()).rejects.toThrow(AdjustmentsError);
  });

  it("reads a move by hand, with no facts and no call to Claude", async () => {
    serve({
      adjustments: [
        { ...applied, trigger: "hand_move", facts: null, tries: 0 },
      ],
      calls_7_days: 0,
      limits,
      job_on: true,
    });

    const [row] = (await fetchAdjustments()).adjustments;

    expect([row?.trigger, row?.facts, row?.tries]).toEqual([
      "hand_move",
      null,
      0,
    ]);
  });

  it("reads a suggestion from the health signals, with no facts and no call to Claude", async () => {
    serve({
      adjustments: [{ ...applied, trigger: "health", facts: null, tries: 0 }],
      calls_7_days: 0,
      limits,
      job_on: true,
    });

    const [row] = (await fetchAdjustments()).adjustments;

    expect([row?.trigger, row?.facts]).toEqual(["health", null]);
  });

  it("reads an undo row and the undone adjustment that it puts back", async () => {
    serve({
      adjustments: [
        { ...applied, id: 8, undoes_id: 2, undoable: false },
        { ...applied, status: "undone", undoable: false },
      ],
      calls_7_days: 0,
      limits,
      job_on: true,
    });

    const log = await fetchAdjustments();

    expect(
      log.adjustments.map((a) => [a.id, a.status, a.undoesId, a.undoable]),
    ).toEqual([
      [8, "applied", 2, false],
      [2, "undone", null, false],
    ]);
  });

  it.each(ADJUSTMENT_STATUSES)("reads the status %s", async (status) => {
    serve({
      adjustments: [{ ...failed, status }],
      calls_7_days: 0,
      limits,
      job_on: false,
    });

    const log = await fetchAdjustments();

    expect(log.adjustments[0]?.status).toBe(status);
  });

  it("reads a cancelled request with its text and no facts", async () => {
    serve({
      adjustments: [
        {
          ...failed,
          trigger: "request",
          trigger_run_type: null,
          facts: null,
          status: "cancelled",
          note: "Swap Thursday and Friday",
        },
      ],
      calls_7_days: 1,
      limits,
      job_on: false,
    });

    const [row] = (await fetchAdjustments()).adjustments;

    expect([row?.trigger, row?.status, row?.note, row?.facts]).toEqual([
      "request",
      "cancelled",
      "Swap Thursday and Friday",
      null,
    ]);
  });

  it.each([
    ["an unknown status", { adjustments: [{ ...failed, status: "done" }] }],
    ["an unknown trigger", { adjustments: [{ ...failed, trigger: "rain" }] }],
    ["an unknown kind", { adjustments: [{ ...applied, kind: "small" }] }],
    [
      "facts with no planned distance",
      { adjustments: [{ ...failed, facts: {} }] },
    ],
    [
      "a pace with an unknown direction",
      {
        adjustments: [
          {
            ...applied,
            facts: {
              ...applied.facts,
              pace: { ...applied.facts.pace, direction: "sideways" },
            },
          },
        ],
      },
    ],
    [
      "a heart rate with no ceiling",
      {
        adjustments: [
          {
            ...applied,
            facts: { ...applied.facts, heart_rate: { average_bpm: 150 } },
          },
        ],
      },
    ],
    [
      "a failed try with no detail",
      {
        adjustments: [
          {
            ...failed,
            failures: [{ number: 1, failures: [{ guardrail: "x" }] }],
          },
        ],
      },
    ],
    [
      "a change with no after",
      { adjustments: [{ ...applied, changes: [{ before: session }] }] },
    ],
    [
      "a done distance that is not a number",
      {
        adjustments: [
          { ...applied, facts: { ...applied.facts, done_m: "8100" } },
        ],
      },
    ],
    ["no limits", { limits: undefined }],
    ["no job state", { job_on: undefined }],
  ])("fails on %s", async (_, change) => {
    serve({
      adjustments: [],
      calls_7_days: 0,
      limits,
      job_on: true,
      ...change,
    });

    const result = fetchAdjustments();

    await expect(result).rejects.toThrow(AdjustmentsError);
    await expect(result).rejects.toThrow("invalid response");
  });

  const waiting = {
    ...applied,
    id: 3,
    kind: "major",
    status: "waiting",
    changes: [
      {
        before: { ...session, id: 7 },
        after: { ...session, id: 7, distance_m: 7000 },
      },
    ],
    weeks: [
      {
        number: 3,
        volume_before_m: 29000,
        volume_after_m: 27954,
        long_run_before_m: 16000,
        long_run_after_m: 14400,
      },
    ],
    rules: ["volume", "long_run"],
    note: "Keep the long run",
    follows_id: 1,
    expires_on: "2026-12-10",
    undoable: false,
  };

  it("reads the waiting proposals with their weeks, rules and note", async () => {
    serve({ adjustments: [waiting] });

    const [found] = await waitingClient.list();

    expect(fetch).toHaveBeenCalledWith("/api/adjustments/waiting", undefined);
    expect(found).toMatchObject({
      id: 3,
      kind: "major",
      status: "waiting",
      weeks: [
        {
          number: 3,
          volumeBeforeM: 29000,
          volumeAfterM: 27954,
          longRunBeforeM: 16000,
          longRunAfterM: 14400,
        },
      ],
      rules: ["volume", "long_run"],
      note: "Keep the long run",
      followsId: 1,
      rejectNote: null,
      expiresOn: "2026-12-10",
    });
    expect(found?.changes[0]?.after).toMatchObject({ id: 7, distanceM: 7000 });
  });

  it.each([
    ["an unknown rule", { rules: ["speed"] }],
    ["a week with no volume after", { weeks: [{ number: 3 }] }],
    ["no weeks", { weeks: undefined }],
    ["a note that is not text", { note: 5 }],
    ["no follow-up id", { follows_id: undefined }],
    ["a follow-up id that is not a number", { follows_id: "1" }],
    ["an expiry that is not text", { expires_on: 5 }],
    ["a reject note that is not text", { reject_note: 1 }],
    ["a row that does not wait", { status: "applied" }],
    ["no expiry", { expires_on: null }],
    ["an undone id that is not a number", { undoes_id: "2" }],
    ["no undone id", { undoes_id: undefined }],
    ["an undoable flag that is not true or false", { undoable: 1 }],
    ["no undoable flag", { undoable: undefined }],
    ["no disruption", { disruption: undefined }],
    [
      "a disruption of an unknown mode",
      {
        disruption: {
          starts_on: "2026-12-07",
          ends_on: null,
          mode: "ill",
          reason: "x",
        },
      },
    ],
  ])("fails on a waiting proposal with %s", async (_, change) => {
    serve({ adjustments: [{ ...waiting, ...change }] });

    await expect(waitingClient.list()).rejects.toThrow(AdjustmentsError);
  });

  it("reads the disruption of a disruption row, with or without an end", async () => {
    const travel = {
      starts_on: "2026-12-07",
      ends_on: "2026-12-11",
      mode: "reduced",
      reason: "Travel",
    };
    serve({
      adjustments: [
        { ...waiting, trigger: "disruption", disruption: travel },
        { ...waiting, disruption: { ...travel, ends_on: null, mode: "sick" } },
      ],
    });

    const [first, second] = await waitingClient.list();

    expect(first?.disruption).toEqual({
      startsOn: "2026-12-07",
      endsOn: "2026-12-11",
      mode: "reduced",
      reason: "Travel",
    });
    expect([second?.disruption?.endsOn, second?.disruption?.mode]).toEqual([
      null,
      "sick",
    ]);
  });

  it("reads the status of one adjustment from the log", async () => {
    serve({
      adjustments: [applied, { ...failed, id: 9 }],
      calls_7_days: 0,
      limits,
      job_on: true,
    });

    expect(await waitingClient.status(9)).toBe("failed");
    expect(await waitingClient.status(77)).toBeNull();
    expect(fetch).toHaveBeenCalledWith("/api/adjustments", undefined);
  });

  it("approves a proposal and reads the approved row", async () => {
    serve({ ...waiting, status: "approved", expires_on: null });

    const approved = await waitingClient.approve(3);

    expect(fetch).toHaveBeenCalledWith("/api/adjustments/3/approve", {
      method: "POST",
    });
    expect([approved.id, approved.status]).toEqual([3, "approved"]);
  });

  it("carries the backend's sentence when it refuses a decision", async () => {
    const sentence = "The plan changed since the proposal. Nothing changed.";
    stubFetch(() =>
      Promise.resolve(Response.json({ detail: sentence }, { status: 409 })),
    );

    const result = waitingClient.approve(3);

    await expect(result).rejects.toThrow(DecisionError);
    await expect(result).rejects.toThrow(sentence);
    await expect(waitingClient.reject(3, "x")).rejects.toThrow(sentence);
    await expect(waitingClient.undo(3)).rejects.toThrow(sentence);
    // A request and its cancel are decisions too.
    await expect(waitingClient.ask("x")).rejects.toThrow(DecisionError);
    await expect(waitingClient.cancel(12)).rejects.toThrow(sentence);
  });

  it("undoes an adjustment and reads the undo row", async () => {
    serve({ ...applied, id: 8, undoes_id: 2, undoable: false });

    const undo = await waitingClient.undo(2);

    expect(fetch).toHaveBeenCalledWith("/api/adjustments/2/undo", {
      method: "POST",
    });
    expect([undo.id, undo.undoesId, undo.undoable]).toEqual([8, 2, false]);
  });

  it("rejects a proposal with the runner's note or none", async () => {
    const rejected = { ...waiting, status: "rejected", expires_on: null };
    serve({ rejected, follow_up_id: 9 });

    const outcome = await waitingClient.reject(3, "x");

    expect(fetch).toHaveBeenCalledWith("/api/adjustments/3/reject", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ note: "x" }),
    });
    expect([outcome.rejected.status, outcome.followUpId]).toEqual([
      "rejected",
      9,
    ]);
    serve({ rejected, follow_up_id: null });
    await waitingClient.reject(3, null);
    expect(fetch).toHaveBeenCalledWith(
      "/api/adjustments/3/reject",
      expect.objectContaining({ body: JSON.stringify({ note: null }) }),
    );
    serve({ rejected, follow_up_id: "9" });
    await expect(waitingClient.reject(3, null)).rejects.toThrow(
      AdjustmentsError,
    );
  });

  it("reads the next weekly review, and fails with no waiting state", async () => {
    const review = { next_at: "2026-12-14T01:00:00Z", waiting_for_plan: true };
    serve(review);
    expect(await fetchWeeklyReview()).toEqual({
      nextAt: "2026-12-14T01:00:00Z",
      waitingForPlan: true,
    });
    expect(fetch).toHaveBeenCalledWith("/api/weekly-review", undefined);

    serve({ ...review, next_at: null });
    expect((await fetchWeeklyReview()).nextAt).toBeNull();

    serve({ ...review, waiting_for_plan: undefined });
    await expect(fetchWeeklyReview()).rejects.toThrow(WeeklyReviewError);
  });

  it("asks for an adjustment, reads it and cancels it", async () => {
    serve({ id: 12 });
    expect(await waitingClient.ask("Less load this week")).toBe(12);
    expect(fetch).toHaveBeenCalledWith("/api/adjustments/requests", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ text: "Less load this week" }),
    });

    const request = { ...applied, id: 12, trigger: "request" };
    serve({ ...request, status: "running", kind: null });
    const running = await waitingClient.get(12);
    expect(fetch).toHaveBeenCalledWith("/api/adjustments/12", undefined);
    expect([running.trigger, running.status]).toEqual(["request", "running"]);
    // The rule changes of a disruption log with their own trigger.
    serve({ ...applied, id: 13, trigger: "disruption", facts: null });
    expect((await waitingClient.get(13)).trigger).toBe("disruption");
    serve({ ...applied, id: 14, trigger: "niggle", facts: null });
    expect((await waitingClient.get(14)).trigger).toBe("niggle");

    serve({ ...request, status: "cancelled", kind: null });
    const cancelled = await waitingClient.cancel(12);
    expect(fetch).toHaveBeenCalledWith("/api/adjustments/12/cancel", {
      method: "POST",
    });
    expect(cancelled.status).toBe("cancelled");

    // A bad body throws, and so does an unknown status.
    serve({ id: "12" });
    await expect(waitingClient.ask("x")).rejects.toThrow(AdjustmentsError);
    serve({ ...request, status: "drafting" });
    await expect(waitingClient.get(12)).rejects.toThrow(AdjustmentsError);
  });
});

describe("the plans client", () => {
  afterEach(() => {
    vi.unstubAllGlobals();
  });

  const week = {
    number: 1,
    starts_on: "2026-12-07",
    phase: "base",
    volume_m: 41_843,
    long_run_m: 12_875,
    lift_sets: 14,
  };
  const session = {
    id: 7,
    on: "2026-12-08",
    run_type: "threshold",
    distance_m: 9656,
    pace_zone: "threshold",
    description: "2 x 2 mi",
    state: "planned",
    activity: null,
    steps: [
      {
        kind: "warmup",
        distance_m: 1609,
        reps: 1,
        recovery_m: 0,
        pace_zone: "easy",
      },
      {
        kind: "work",
        distance_m: 3219,
        reps: 2,
        recovery_m: 402,
        pace_zone: "threshold",
      },
      {
        kind: "cooldown",
        distance_m: 1207,
        reps: 1,
        recovery_m: 0,
        pace_zone: "easy",
      },
    ],
    original: null,
    carried_from: null,
  };
  const lift = {
    id: 8,
    on: "2026-12-09",
    description: "Lift A",
    minutes: 17.5,
    groups: ["legs", "core"],
    heavy_legs: true,
    state: "planned",
    profile: "home",
    marked_at: null,
    marked_min: null,
    exercises: [
      {
        exercise: "goblet_squat",
        name: "Goblet squat",
        group: "legs",
        timed: false,
        sets: 3,
        reps: 10,
        load_kg: 11.34,
        rest_s: 90,
      },
      {
        exercise: "side_plank",
        name: "Side plank",
        group: "core",
        timed: true,
        sets: 2,
        reps: 30,
        load_kg: 0,
        rest_s: 45,
      },
    ],
    activity: null,
    hevy_workout_id: null,
  };
  const plan = {
    id: 3,
    kind: "event",
    state: "pending",
    event: {
      name: "Spring Half",
      distance_m: 21_097.5,
      run_on: "2027-03-28",
      goal_s: 6300,
      tune_ups: [
        { name: "City 10K", distance_m: 10_000, run_on: "2027-02-27" },
      ],
    },
    weekly_target_m: null,
    starts_on: "2026-12-07",
    baseline_weekly_m: 38_624,
    weeks: [week],
    sessions: [session],
    lifts: [lift],
    created_at: "2026-12-04T18:00:00",
    approved_at: null,
    detail_through: 2,
    plan_type: "higdon_half_intermediate_1",
    plan_type_name: "Hal Higdon Intermediate 1",
  };

  it("reads the active and the pending plan in camel case", async () => {
    stubFetch(() =>
      Promise.resolve(Response.json({ active: null, pending: plan })),
    );

    await expect(plansClient.get()).resolves.toEqual({
      active: null,
      pending: {
        id: 3,
        kind: "event",
        state: "pending",
        event: {
          name: "Spring Half",
          distanceM: 21_097.5,
          runOn: "2027-03-28",
          goalS: 6300,
          tuneUps: [
            { name: "City 10K", distanceM: 10_000, runOn: "2027-02-27" },
          ],
        },
        weeklyTargetM: null,
        startsOn: "2026-12-07",
        baselineWeeklyM: 38_624,
        weeks: [
          {
            number: 1,
            startsOn: "2026-12-07",
            phase: "base",
            volumeM: 41_843,
            longRunM: 12_875,
            liftSets: 14,
          },
        ],
        sessions: [
          {
            id: 7,
            on: "2026-12-08",
            runType: "threshold",
            distanceM: 9656,
            paceZone: "threshold",
            description: "2 x 2 mi",
            state: "planned",
            activity: null,
            original: null,
            carriedFrom: null,
            steps: [
              {
                kind: "warmup",
                distanceM: 1609,
                reps: 1,
                recoveryM: 0,
                paceZone: "easy",
              },
              {
                kind: "work",
                distanceM: 3219,
                reps: 2,
                recoveryM: 402,
                paceZone: "threshold",
              },
              {
                kind: "cooldown",
                distanceM: 1207,
                reps: 1,
                recoveryM: 0,
                paceZone: "easy",
              },
            ],
          },
        ],
        lifts: [
          {
            id: 8,
            on: "2026-12-09",
            description: "Lift A",
            minutes: 17.5,
            groups: ["legs", "core"],
            heavyLegs: true,
            state: "planned",
            profile: "home",
            markedAt: null,
            markedMin: null,
            exercises: [
              {
                exercise: "goblet_squat",
                name: "Goblet squat",
                group: "legs",
                timed: false,
                sets: 3,
                reps: 10,
                loadKg: 11.34,
                restS: 90,
              },
              {
                exercise: "side_plank",
                name: "Side plank",
                group: "core",
                timed: true,
                sets: 2,
                reps: 30,
                loadKg: 0,
                restS: 45,
              },
            ],
            activity: null,
            hevyWorkoutId: null,
          },
        ],
        createdAt: "2026-12-04T18:00:00",
        approvedAt: null,
        mobility: [],
        planType: "higdon_half_intermediate_1",
        planTypeName: "Hal Higdon Intermediate 1",
        detailThrough: 2,
      },
    });
  });

  it("reads a lifting session at the gym that the runner marked completed", async () => {
    const marked = {
      ...lift,
      state: "completed",
      profile: "gym",
      marked_at: "2026-12-09T18:30:00Z",
      marked_min: 38,
    };
    stubFetch(() =>
      Promise.resolve(
        Response.json({ active: { ...plan, lifts: [marked] }, pending: null }),
      ),
    );

    const plans = await plansClient.get();

    expect(plans.active?.lifts[0]).toMatchObject({
      state: "completed",
      profile: "gym",
      markedAt: "2026-12-09T18:30:00Z",
      markedMin: 38,
    });
  });

  it("reads a partial run session and a missed lifting session", async () => {
    const active = {
      ...plan,
      sessions: [{ ...session, state: "partial" }],
      lifts: [{ ...lift, state: "missed" }],
    };
    stubFetch(() => Promise.resolve(Response.json({ active, pending: null })));

    const plans = await plansClient.get();

    expect(plans.active?.sessions[0]?.state).toBe("partial");
    expect(plans.active?.lifts[0]?.state).toBe("missed");
  });

  it("reads the activity linked to a run and a lifting session", async () => {
    const run = {
      garmin_id: 31,
      name: "Morning run",
      distance_m: 7400,
      duration_s: 2400,
    };
    const strength = {
      garmin_id: 32,
      name: "Strength",
      distance_m: null,
      duration_s: 2460,
    };
    const active = {
      ...plan,
      sessions: [{ ...session, state: "partial", activity: run }],
      lifts: [{ ...lift, state: "completed", activity: strength }],
    };
    stubFetch(() => Promise.resolve(Response.json({ active, pending: null })));

    const plans = await plansClient.get();

    expect(plans.active?.sessions[0]?.activity).toEqual({
      garminId: 31,
      name: "Morning run",
      distanceM: 7400,
      durationS: 2400,
    });
    expect(plans.active?.lifts[0]?.activity).toEqual({
      garminId: 32,
      name: "Strength",
      distanceM: null,
      durationS: 2460,
    });
  });

  it.each([
    ["a session state", { state: "done" }],
    ["an equipment profile", { profile: "garage" }],
    ["a hand mark with no minutes", { marked_min: "38" }],
    ["a linked activity with no id", { activity: { name: "Strength" } }],
    ["a Hevy workout id that is not a string", { hevy_workout_id: 5 }],
  ])("fails on %s it does not know", async (_, change) => {
    const odd = { ...plan, lifts: [{ ...lift, ...change }] };
    stubFetch(() =>
      Promise.resolve(Response.json({ active: odd, pending: null })),
    );

    await expect(plansClient.get()).rejects.toThrow("invalid response");
  });

  it("switches the profile, marks and unmarks a lifting or mobility session, and moves a session, by its id", async () => {
    const fetchMock = vi.fn(() =>
      Promise.resolve(Response.json({ active: plan, pending: null })),
    );
    vi.stubGlobal("fetch", fetchMock);

    const plans = await plansClient.setProfile(8, "gym");
    await plansClient.mark(8, 38);
    await plansClient.unmark(8);
    await plansClient.markMobility(41);
    await plansClient.unmarkMobility(41);
    const moved = await plansClient.move(7, "2026-12-10", "2026-12-11");

    expect(plans.active?.lifts[0]?.id).toBe(8);
    expect(moved.active?.id).toBe(plan.id);
    const json = { "Content-Type": "application/json" };
    expect(fetchMock.mock.calls).toEqual([
      [
        "/api/lifting-sessions/8/profile",
        { method: "PUT", headers: json, body: '{"profile":"gym"}' },
      ],
      [
        "/api/lifting-sessions/8/mark",
        { method: "POST", headers: json, body: '{"minutes":38}' },
      ],
      ["/api/lifting-sessions/8/mark", { method: "DELETE" }],
      ["/api/mobility-sessions/41/mark", { method: "POST" }],
      ["/api/mobility-sessions/41/mark", { method: "DELETE" }],
      [
        "/api/sessions/7/move",
        {
          method: "POST",
          headers: json,
          body: '{"from_on":"2026-12-10","on":"2026-12-11","force":false}',
        },
      ],
    ]);
  });

  it("gives the sentence of a refused move, and fails on a body that is not the plans", async () => {
    const detail =
      "The move breaks hard days in week 2: Hard sessions on consecutive days up to Tuesday 2026-12-15. Nothing changed.";
    stubFetch(() =>
      Promise.resolve(Response.json({ detail }, { status: 409 })),
    );
    const refused = plansClient.move(7, "2026-12-16", "2026-12-15");

    await expect(refused).rejects.toThrow(PlansError);
    await expect(refused).rejects.toThrow(detail);
    await expect(refused).rejects.not.toBeInstanceOf(MoveBreaksError);

    // The runner may force a move that only breaks guardrails.
    stubFetch(() =>
      Promise.resolve(
        Response.json({ detail, can_force: true }, { status: 409 }),
      ),
    );
    const breaks = plansClient.move(7, "2026-12-16", "2026-12-15");
    await expect(breaks).rejects.toThrow(MoveBreaksError);
    await expect(breaks).rejects.toThrow(detail);

    stubFetch(() =>
      Promise.resolve(
        Response.json(
          { detail: "No such session in the active plan." },
          { status: 404 },
        ),
      ),
    );

    await expect(
      plansClient.move(99, "2026-12-10", "2026-12-11"),
    ).rejects.toThrow("No such session in the active plan.");

    stubFetch(() => Promise.resolve(Response.json({ active: "plan" })));

    await expect(
      plansClient.move(7, "2026-12-10", "2026-12-11"),
    ).rejects.toThrow("invalid response");
  });

  it("gives the reason when the lifting session does not change", async () => {
    const detail =
      "No valid lifting session after 2 tries. The exercises stay as they were.";
    stubFetch(() =>
      Promise.resolve(Response.json({ detail }, { status: 409 })),
    );

    await expect(plansClient.setProfile(8, "gym")).rejects.toThrow(detail);

    const invalid = [
      {
        loc: ["body", "minutes"],
        msg: "Input should be less than or equal to 300",
      },
    ];
    stubFetch(() =>
      Promise.resolve(Response.json({ detail: invalid }, { status: 422 })),
    );

    await expect(plansClient.mark(8, 301)).rejects.toThrow(
      "Input should be less than or equal to 300",
    );
  });

  it("reads the run from before a disruption, and fails on a bad one", async () => {
    const { run_type, distance_m, pace_zone, description, steps } = session;
    const original = { run_type, distance_m, pace_zone, description, steps };
    const short = { ...session, run_type: "easy", steps: [], original };
    const serve = (run: object): void => {
      stubFetch(() =>
        Promise.resolve(
          Response.json({
            active: { ...plan, sessions: [run] },
            pending: null,
          }),
        ),
      );
    };
    serve(short);

    const run = (await plansClient.get()).active?.sessions[0];

    expect(run?.runType).toBe("easy");
    expect(run?.original).toMatchObject({
      runType: "threshold",
      distanceM: 9656,
      paceZone: "threshold",
      description: "2 x 2 mi",
    });
    expect(run?.original?.steps[1]).toEqual({
      kind: "work",
      distanceM: 3219,
      reps: 2,
      recoveryM: 402,
      paceZone: "threshold",
    });

    serve({ ...short, original: { ...original, distance_m: null } });
    await expect(plansClient.get()).rejects.toThrow("invalid response");
  });

  it("reads a tune-up race, and fails on a run type, a step kind or an exercise group it does not know", async () => {
    const race = { ...session, run_type: "race", description: "City 10K" };
    stubFetch(() =>
      Promise.resolve(
        Response.json({
          active: { ...plan, sessions: [race] },
          pending: null,
        }),
      ),
    );

    const plans = await plansClient.get();

    expect(plans.active?.sessions[0]?.runType).toBe("race");

    const odd = { ...plan, sessions: [{ ...session, run_type: "tempo" }] };
    stubFetch(() =>
      Promise.resolve(Response.json({ active: odd, pending: null })),
    );

    await expect(plansClient.get()).rejects.toThrow("invalid response");

    const step = { ...session.steps[0], kind: "strides" };
    const oddStep = { ...plan, sessions: [{ ...session, steps: [step] }] };
    stubFetch(() =>
      Promise.resolve(Response.json({ active: oddStep, pending: null })),
    );

    await expect(plansClient.get()).rejects.toThrow("invalid response");

    const exercise = { ...lift.exercises[0], group: "arms" };
    const oddLift = { ...plan, lifts: [{ ...lift, exercises: [exercise] }] };
    stubFetch(() =>
      Promise.resolve(Response.json({ active: oddLift, pending: null })),
    );

    await expect(plansClient.get()).rejects.toThrow("invalid response");
  });

  it("posts an approval and a rejection by the plan's id", async () => {
    const active = {
      ...plan,
      state: "active",
      lifts: [],
      approved_at: "2026-12-04T19:00:00",
    };
    const fetchMock = vi.fn(() =>
      Promise.resolve(Response.json({ active, pending: null })),
    );
    vi.stubGlobal("fetch", fetchMock);

    const plans = await plansClient.approve(3);
    await plansClient.reject(4);

    expect(plans.active?.approvedAt).toBe("2026-12-04T19:00:00");
    expect(plans.active?.lifts).toEqual([]);
    expect(fetchMock).toHaveBeenCalledWith("/api/plans/3/approve", {
      method: "POST",
    });
    expect(fetchMock).toHaveBeenCalledWith("/api/plans/4/reject", {
      method: "POST",
    });
  });

  it("gives the failures when the plan breaks the guardrails now", async () => {
    const detail =
      "The plan breaks the guardrails now. The long run of week 9 is 34% of the week (max 33%).";
    stubFetch(() =>
      Promise.resolve(Response.json({ detail }, { status: 409 })),
    );

    await expect(plansClient.approve(3)).rejects.toThrow(detail);
  });

  it("reads the guardrail values", async () => {
    stubFetch(() =>
      Promise.resolve(
        Response.json({
          weekly_increase_max: 0.1,
          long_run_share_max: 0.45,
          long_run_max_m: 32_186.88,
          max_hard_days_in_a_row: 1,
          tune_up_easy_days: 1,
          taper_weeks: [{ max_distance_m: 10_000, weeks: 2 }],
          taper_week_max: 0.85,
          reduced_run_max_min: 30,
          heavy_leg_sets: 6,
          lifting_drop_max: 0.75,
          minutes_per_set: 2.5,
          weekly_target_match: 0.1,
          light_quality_share_max: 0.2,
          maintenance_lifts: 2,
          start_volume_min: 0.75,
          sick_ramp_days: 7,
          sick_ramp_share: 0.7,
          niggle_hard_severity: 6,
          niggle_long_run_max_min: 75,
          niggle_severe_run_max_min: 45,
        }),
      ),
    );

    await expect(plansClient.guardrails()).resolves.toEqual({
      weeklyIncreaseMax: 0.1,
      longRunShareMax: 0.45,
      longRunMaxM: 32_186.88,
      maxHardDaysInARow: 1,
      tuneUpEasyDays: 1,
      taperWeeks: [{ maxDistanceM: 10_000, weeks: 2 }],
      taperWeekMax: 0.85,
      reducedRunMaxMin: 30,
      heavyLegSets: 6,
      liftingDropMax: 0.75,
      minutesPerSet: 2.5,
      weeklyTargetMatch: 0.1,
      lightQualityShareMax: 0.2,
      maintenanceLifts: 2,
      startVolumeMin: 0.75,
      sickRampDays: 7,
      sickRampShare: 0.7,
      niggleHardSeverity: 6,
      niggleLongRunMaxMin: 75,
      niggleSevereRunMaxMin: 45,
    });
  });

  it("reads current fitness, and gives the reason when it cannot", async () => {
    stubFetch(() =>
      Promise.resolve(
        Response.json({
          weekly_distance_m: 40_234,
          longest_run_m: 14_484,
          threshold_s_per_km: 266,
          source: "runs",
        }),
      ),
    );
    await expect(plansClient.fitness()).resolves.toEqual({
      weeklyDistanceM: 40_234,
      longestRunM: 14_484,
      thresholdSPerKm: 266,
      source: "runs",
    });

    const detail = "There are no pace zones.";
    stubFetch(() =>
      Promise.resolve(Response.json({ detail }, { status: 409 })),
    );
    await expect(plansClient.fitness()).rejects.toThrow(detail);
    stubFetch(() =>
      Promise.resolve(
        Response.json({
          weekly_distance_m: 40_234,
          longest_run_m: 14_484,
          threshold_s_per_km: 266,
          source: "target",
        }),
      ),
    );
    await expect(plansClient.fitness()).rejects.toThrow("invalid response");
  });

  it("reads a maintenance plan, with no event and a weekly volume target", async () => {
    const maintenance = {
      ...plan,
      kind: "maintenance",
      event: null,
      weekly_target_m: 32_186.88,
      detail_through: 4,
    };
    stubFetch(() =>
      Promise.resolve(Response.json({ active: maintenance, pending: null })),
    );

    const plans = await plansClient.get();

    expect(plans.active).toMatchObject({
      kind: "maintenance",
      event: null,
      weeklyTargetM: 32_186.88,
      detailThrough: 4,
    });
    stubFetch(() =>
      Promise.resolve(
        Response.json({
          active: { ...plan, detail_through: undefined },
          pending: null,
        }),
      ),
    );
    await expect(plansClient.get()).rejects.toThrow("invalid response");
    stubFetch(() =>
      Promise.resolve(
        Response.json({ active: { ...plan, kind: "taper" }, pending: null }),
      ),
    );
    await expect(plansClient.get()).rejects.toThrow("invalid response");
  });

  const mobility = {
    id: 41,
    on: "2027-03-30",
    minutes: 20,
    description: "Mobility: hips, calves and ankles",
    state: "skipped",
    marked_at: null,
  };

  it("reads a recovery block with no event and its mobility sessions", async () => {
    const block = {
      ...plan,
      kind: "recovery",
      event: null,
      lifts: [],
      mobility: [mobility, { ...mobility, id: 42, marked_at: "x" }],
    };
    stubFetch(() =>
      Promise.resolve(Response.json({ active: block, pending: null })),
    );

    const plans = await plansClient.get();

    expect(plans.active).toMatchObject({ kind: "recovery", event: null });
    expect(plans.active?.mobility).toEqual([
      {
        id: 41,
        on: "2027-03-30",
        minutes: 20,
        description: "Mobility: hips, calves and ankles",
        state: "skipped",
        markedAt: null,
      },
      {
        id: 42,
        on: "2027-03-30",
        minutes: 20,
        description: "Mobility: hips, calves and ankles",
        state: "skipped",
        markedAt: "x",
      },
    ]);
  });

  it.each([
    ["not a list", { mobility: null }],
    ["no minutes", { mobility: [{ ...mobility, minutes: undefined }] }],
    ["an unknown state", { mobility: [{ ...mobility, state: "done" }] }],
    ["no mark", { mobility: [{ ...mobility, marked_at: undefined }] }],
  ])("rejects a plan with mobility of %s", async (_, changes) => {
    stubFetch(() =>
      Promise.resolve(
        Response.json({ active: { ...plan, ...changes }, pending: null }),
      ),
    );
    await expect(plansClient.get()).rejects.toThrow("invalid response");
  });

  const eventResult = {
    plan_id: 9,
    event: {
      name: "Spring Half",
      distance_m: 21_097.5,
      run_on: "2027-03-28",
      goal_s: 5940,
    },
    activity: {
      garmin_id: 3001,
      name: "Spring Half",
      distance_m: 21_300,
      duration_s: 5922,
      average_hr: 168,
    },
    met: true,
  };

  it("reads the event result, with or without its race, and none before a block", async () => {
    const fetchMock = vi.fn(() => Promise.resolve(Response.json(eventResult)));
    vi.stubGlobal("fetch", fetchMock);

    await expect(plansClient.eventResult()).resolves.toEqual({
      planId: 9,
      event: {
        name: "Spring Half",
        distanceM: 21_097.5,
        runOn: "2027-03-28",
        goalS: 5940,
      },
      activity: {
        garminId: 3001,
        name: "Spring Half",
        distanceM: 21_300,
        durationS: 5922,
        averageHr: 168,
      },
      met: true,
    });
    expect(fetchMock).toHaveBeenCalledWith("/api/event-result", undefined);
    stubFetch(() =>
      Promise.resolve(
        Response.json({ ...eventResult, activity: null, met: null }),
      ),
    );
    await expect(plansClient.eventResult()).resolves.toMatchObject({
      activity: null,
      met: null,
    });
    stubFetch(() => Promise.resolve(Response.json(null)));
    await expect(plansClient.eventResult()).resolves.toBeNull();
  });

  it.each([
    ["no plan id", { plan_id: undefined }],
    ["no event", { event: null }],
    ["a met of text", { met: "yes" }],
    ["a race with no time", { activity: { garmin_id: 3001, name: "x" } }],
  ])("rejects an event result with %s", async (_, changes) => {
    stubFetch(() =>
      Promise.resolve(Response.json({ ...eventResult, ...changes })),
    );
    await expect(plansClient.eventResult()).rejects.toThrow("invalid response");
  });

  it("reads the weekly volume target, and puts a new one", async () => {
    stubFetch(() => Promise.resolve(Response.json({ weekly_target_m: null })));
    await expect(plansClient.target()).resolves.toBeNull();

    const fetchMock = vi.fn(() =>
      Promise.resolve(
        Response.json({
          weekly_target_m: 35_000,
          rebuild: "plan_pending",
          build: null,
        }),
      ),
    );
    vi.stubGlobal("fetch", fetchMock);

    await expect(plansClient.changeTarget(35_000)).resolves.toEqual({
      weeklyTargetM: 35_000,
      rebuild: "plan_pending",
      build: null,
    });
    expect(fetchMock).toHaveBeenCalledWith("/api/maintenance-target", {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: '{"weekly_target_m":35000}',
    });
    stubFetch(() =>
      Promise.resolve(
        Response.json({ weekly_target_m: 35_000, rebuild: "x", build: null }),
      ),
    );
    await expect(plansClient.changeTarget(35_000)).rejects.toThrow(
      "invalid response",
    );
  });
});

describe("the plan builds client", () => {
  afterEach(() => {
    vi.unstubAllGlobals();
  });

  const event = {
    name: "Spring Half",
    distance_m: 21_097.5,
    run_on: "2027-03-20",
    goal_s: 5940,
  };
  const build = {
    id: 5,
    kind: "event",
    event: { ...event, tune_ups: [] },
    weekly_target_m: null,
    state: "running",
    tries: [
      {
        number: 1,
        failures: [
          {
            guardrail: "long_run_share",
            detail: "The long run of week 9 is 34% of the week.",
            week: 9,
          },
        ],
      },
    ],
    error: null,
    plan_id: null,
    started_at: "2026-12-04T18:00:00",
    finished_at: null,
    reason: "new_event",
    replan_from: null,
  };

  it("posts the event in snake case and reads the build", async () => {
    const fetchMock = vi.fn(() =>
      Promise.resolve(Response.json(build, { status: 202 })),
    );
    vi.stubGlobal("fetch", fetchMock);

    await expect(
      buildsClient.start({
        name: "Spring Half",
        distanceM: 21_097.5,
        runOn: "2027-03-20",
        goalS: 5940,
      }),
    ).resolves.toEqual({
      id: 5,
      kind: "event",
      weeklyTargetM: null,
      event: {
        name: "Spring Half",
        distanceM: 21_097.5,
        runOn: "2027-03-20",
        goalS: 5940,
        tuneUps: [],
      },
      state: "running",
      tries: [
        {
          number: 1,
          failures: [
            {
              guardrail: "long_run_share",
              detail: "The long run of week 9 is 34% of the week.",
              week: 9,
            },
          ],
        },
      ],
      error: null,
      planId: null,
      startedAt: "2026-12-04T18:00:00",
      finishedAt: null,
      reason: "new_event",
      replanFrom: null,
      planType: null,
    });
    expect(fetchMock).toHaveBeenCalledWith("/api/plan-builds", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ ...event, plan_type: null }),
    });
  });

  it("asks for the plan types of an event and reads them", async () => {
    const choice = {
      plan_type: "higdon_half_intermediate_1",
      name: "Hal Higdon Intermediate 1",
      weeks: 12,
      min_weeks: 3,
      long_run_max_m: 19_312,
      peak_long_runs: 1,
      long_run_share_max: 0.4,
      taper_weeks: 1,
      hard_sessions: 2,
      start_m: 27_359,
      peak_m: 54_718,
      source: "https://www.halhigdon.com/",
      reachable_long_run_m: 16_093,
    };
    const body = { weeks: 16, baseline_weekly_m: 38_624, plan_types: [choice] };
    const fetchMock = vi.fn(() => Promise.resolve(Response.json(body)));
    vi.stubGlobal("fetch", fetchMock);

    await expect(
      buildsClient.planTypes(21_097.5, "2027-03-20"),
    ).resolves.toEqual({
      weeks: 16,
      baselineWeeklyM: 38_624,
      planTypes: [
        {
          planType: "higdon_half_intermediate_1",
          name: "Hal Higdon Intermediate 1",
          weeks: 12,
          minWeeks: 3,
          longRunMaxM: 19_312,
          peakLongRuns: 1,
          longRunShareMax: 0.4,
          taperWeeks: 1,
          hardSessions: 2,
          startM: 27_359,
          peakM: 54_718,
          source: "https://www.halhigdon.com/",
          reachableLongRunM: 16_093,
        },
      ],
    });
    expect(fetchMock).toHaveBeenCalledWith(
      "/api/plan-types?distance_m=21097.5&run_on=2027-03-20",
      undefined,
    );
    fetchMock.mockImplementation(() =>
      Promise.resolve(
        Response.json({ ...body, plan_types: [{ ...choice, weeks: "12" }] }),
      ),
    );
    await expect(
      buildsClient.planTypes(21_097.5, "2027-03-20"),
    ).rejects.toThrow(PlansError);
  });

  it("posts the tune-up races in snake case and reads the rebuild", async () => {
    const race = { name: "City 10K", distance_m: 10_000, run_on: "2027-02-27" };
    const fetchMock = vi.fn(() =>
      Promise.resolve(
        Response.json(
          { ...build, event: { ...event, tune_ups: [race] } },
          { status: 202 },
        ),
      ),
    );
    vi.stubGlobal("fetch", fetchMock);
    const races = [
      { name: "City 10K", distanceM: 10_000, runOn: "2027-02-27" },
    ];

    const started = await buildsClient.saveTuneUps(races);

    expect(started.event?.tuneUps).toEqual(races);
    expect(fetchMock).toHaveBeenCalledWith("/api/plan-builds/tune-ups", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ tune_ups: [race] }),
    });
  });

  it("posts a change to the event, a removal of the event, a replan and a plan change, and gives the reason when one cannot start", async () => {
    const fetchMock = vi.fn(() =>
      Promise.resolve(
        Response.json(
          { ...build, event: { ...event, tune_ups: [] } },
          { status: 202 },
        ),
      ),
    );
    vi.stubGlobal("fetch", fetchMock);
    const goal = {
      name: event.name,
      distanceM: event.distance_m,
      runOn: event.run_on,
      goalS: event.goal_s,
    };

    const changed = await buildsClient.changeEvent(goal);
    await buildsClient.removeEvent(32_186.88);
    await buildsClient.replan();
    const change = {
      planType: null,
      longRunShareMax: 0.4,
      longRunMaxM: 32_186.88,
    };
    await buildsClient.changePlan(change);

    expect(changed.event).toEqual({ ...goal, tuneUps: [] });
    const post = {
      method: "POST",
      headers: { "Content-Type": "application/json" },
    };
    expect(fetchMock.mock.calls).toEqual([
      [
        "/api/plan-builds/event-change",
        { ...post, body: JSON.stringify(event) },
      ],
      [
        "/api/plan-builds/event-removal",
        { ...post, body: JSON.stringify({ weekly_target_m: 32_186.88 }) },
      ],
      ["/api/plan-builds/replan", { ...post, body: "{}" }],
      [
        "/api/plan-builds/plan-change",
        {
          ...post,
          body: JSON.stringify({
            plan_type: null,
            long_run_share_max: 0.4,
            long_run_max_m: 32_186.88,
          }),
        },
      ],
    ]);
    const detail = "The event and the goal did not change.";
    stubFetch(() =>
      Promise.resolve(Response.json({ detail }, { status: 422 })),
    );
    await expect(buildsClient.changeEvent(goal)).rejects.toThrow(detail);
    await expect(buildsClient.removeEvent(1)).rejects.toThrow(detail);
    await expect(buildsClient.replan()).rejects.toThrow(detail);
    await expect(buildsClient.changePlan(change)).rejects.toThrow(detail);
  });

  it("gives the reason when a build cannot start", async () => {
    const detail = "A plan build is already running.";
    stubFetch(() =>
      Promise.resolve(Response.json({ detail }, { status: 409 })),
    );

    await expect(
      buildsClient.start({ name: "x", distanceM: 5000, runOn: "", goalS: 1 }),
    ).rejects.toThrow(detail);
  });

  it("reads no build before the first one, and fails on an unknown state", async () => {
    stubFetch(() => Promise.resolve(Response.json(null)));
    await expect(buildsClient.latest()).resolves.toBeNull();

    stubFetch(() => Promise.resolve(Response.json({ ...build, state: "x" })));
    await expect(buildsClient.latest()).rejects.toThrow("invalid response");
  });

  it("posts a weekly volume target and reads a maintenance build that failed", async () => {
    const failure = {
      guardrail: "proposal_shape",
      detail: "The answer has no sessions.",
      week: null,
    };
    const failed = {
      ...build,
      kind: "maintenance",
      event: null,
      weekly_target_m: 32_186.88,
      state: "failed",
      tries: [{ number: 1, failures: [failure] }],
      error: "No valid plan after 3 tries.",
      finished_at: "2026-12-04T18:01:00",
      reason: "maintenance",
    };
    const fetchMock = vi.fn(() =>
      Promise.resolve(Response.json(failed, { status: 202 })),
    );
    vi.stubGlobal("fetch", fetchMock);

    await expect(buildsClient.startMaintenance(32_186.88)).resolves.toEqual({
      id: 5,
      kind: "maintenance",
      event: null,
      weeklyTargetM: 32_186.88,
      state: "failed",
      tries: [{ number: 1, failures: [failure] }],
      error: "No valid plan after 3 tries.",
      planId: null,
      startedAt: "2026-12-04T18:00:00",
      finishedAt: "2026-12-04T18:01:00",
      reason: "maintenance",
      replanFrom: null,
      planType: null,
    });
    expect(fetchMock).toHaveBeenCalledWith("/api/plan-builds/maintenance", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: '{"weekly_target_m":32186.88}',
    });
  });
});

describe("the Hevy client", () => {
  afterEach(() => {
    vi.unstubAllGlobals();
  });

  const SENT = {
    session_id: 11,
    state: "sent",
    sent_at: "2026-11-30T20:02:00Z",
    error: null,
    retry_at: null,
  };
  const FAILED = {
    session_id: 12,
    state: "failed",
    sent_at: null,
    error: "Hevy's limit for routines was reached (429).",
    retry_at: "2026-11-30T20:30:00Z",
  };

  it("returns the connection", async () => {
    stubFetch(() =>
      Promise.resolve(
        Response.json({
          connected: true,
          connected_at: "2026-11-30T20:00:00Z",
          workouts_read_at: "2026-11-30T20:30:00Z",
          workouts_error: null,
        }),
      ),
    );

    await expect(hevyClient.get()).resolves.toEqual({
      connected: true,
      connectedAt: "2026-11-30T20:00:00Z",
      workoutsReadAt: "2026-11-30T20:30:00Z",
      workoutsError: null,
    });
  });

  it("sends the key and returns the new connection", async () => {
    const fetchMock = vi.fn(() =>
      Promise.resolve(
        Response.json({
          connected: true,
          connected_at: "2026-11-30T20:00:00Z",
          workouts_read_at: "2026-11-30T20:30:00Z",
          workouts_error: null,
        }),
      ),
    );
    vi.stubGlobal("fetch", fetchMock);

    await expect(hevyClient.connect("my-key")).resolves.toEqual({
      connected: true,
      connectedAt: "2026-11-30T20:00:00Z",
      workoutsReadAt: "2026-11-30T20:30:00Z",
      workoutsError: null,
    });
    expect(fetchMock).toHaveBeenCalledWith("/api/hevy/connection", {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ api_key: "my-key" }),
    });
  });

  it("fails with the detail of a rejected key", async () => {
    stubFetch(() =>
      Promise.resolve(
        Response.json(
          {
            detail:
              "Hevy rejected this key (401). Check that you copied all of it.",
          },
          { status: 422 },
        ),
      ),
    );

    await expect(hevyClient.connect("bad-key")).rejects.toThrow(
      "Hevy rejected this key (401). Check that you copied all of it.",
    );
  });

  it("returns each routine in camelCase, with the reason and retry time of a failed one", async () => {
    stubFetch(() =>
      Promise.resolve(
        Response.json({ connected: true, routines: [SENT, FAILED] }),
      ),
    );

    await expect(hevyClient.routines()).resolves.toEqual({
      connected: true,
      routines: [
        {
          sessionId: 11,
          state: "sent",
          sentAt: "2026-11-30T20:02:00Z",
          error: null,
          retryAt: null,
        },
        {
          sessionId: 12,
          state: "failed",
          sentAt: null,
          error: "Hevy's limit for routines was reached (429).",
          retryAt: "2026-11-30T20:30:00Z",
        },
      ],
    });
  });

  it("returns no routines with no key", async () => {
    stubFetch(() =>
      Promise.resolve(Response.json({ connected: false, routines: [] })),
    );

    await expect(hevyClient.routines()).resolves.toEqual({
      connected: false,
      routines: [],
    });
  });

  it.each([
    [
      "a connected value that is not a boolean",
      { connected: "yes", connected_at: null },
    ],
    ["no connected_at", { connected: false }],
    [
      "a connected_at that is not a string",
      { connected: true, connected_at: 5 },
    ],
    [
      "no workouts_error",
      { connected: true, connected_at: null, workouts_read_at: null },
    ],
  ])("rejects a connection with %s", async (_, body) => {
    stubFetch(() => Promise.resolve(Response.json(body)));

    await expect(hevyClient.get()).rejects.toThrow("invalid response");
  });

  it.each([
    ["routines that are not a list", { connected: true, routines: {} }],
    ["no connected value", { routines: [] }],
    [
      "an unknown state",
      { connected: true, routines: [{ ...SENT, state: "done" }] },
    ],
    [
      "no session_id",
      { connected: true, routines: [{ ...SENT, session_id: undefined }] },
    ],
    [
      "a session_id that is not a number",
      { connected: true, routines: [{ ...SENT, session_id: "11" }] },
    ],
    [
      "a sent_at that is not a string",
      { connected: true, routines: [{ ...SENT, sent_at: 1 }] },
    ],
    [
      "no error",
      { connected: true, routines: [{ ...SENT, error: undefined }] },
    ],
    [
      "a retry_at that is not a string",
      { connected: true, routines: [{ ...FAILED, retry_at: false }] },
    ],
  ])("rejects routines with %s", async (_, body) => {
    stubFetch(() => Promise.resolve(Response.json(body)));

    await expect(hevyClient.routines()).rejects.toThrow("invalid response");
  });

  const WORKOUT = {
    id: "w1",
    title: "RUN · Lift A · Tue Dec 8",
    started_at: "2026-12-09T00:30:00Z",
    ended_at: "2026-12-09T01:12:00Z",
  };
  const GOBLET = {
    title: "Goblet squat",
    exercise: "goblet_squat",
    timed: false,
    planned: { sets: 3, reps: 8, load_kg: 22.68 },
    done: [{ kind: "normal", reps: 8, duration_s: null, weight_kg: 22.68 }],
    outcome: "partial",
  };
  const REVIEW = {
    session_id: 11,
    on: "2026-12-08",
    description: "Lift A",
    state: "completed",
    profile: "home",
    workout: WORKOUT,
    garmin_id: 31,
    garmin_duration_s: 2400,
    marked_at: null,
    exercises: [
      GOBLET,
      {
        ...GOBLET,
        title: "Bicep Curl",
        exercise: null,
        planned: null,
        outcome: "not_planned",
      },
    ],
    unlinked: [{ ...WORKOUT, id: "w2" }],
  };

  it("reads the planned and the done sets of a lifting session", async () => {
    const fetchMock = vi.fn(() => Promise.resolve(Response.json(REVIEW)));
    vi.stubGlobal("fetch", fetchMock);

    const review = await hevyClient.review(11);

    expect(fetchMock).toHaveBeenCalledWith("/api/hevy/lifts/11", undefined);
    const workout = {
      id: "w1",
      title: "RUN · Lift A · Tue Dec 8",
      startedAt: "2026-12-09T00:30:00Z",
      endedAt: "2026-12-09T01:12:00Z",
    };
    const goblet = {
      title: "Goblet squat",
      exercise: "goblet_squat",
      timed: false,
      planned: { sets: 3, reps: 8, loadKg: 22.68 },
      done: [{ kind: "normal", reps: 8, durationS: null, weightKg: 22.68 }],
      outcome: "partial",
    };
    expect(review).toEqual({
      sessionId: 11,
      on: "2026-12-08",
      description: "Lift A",
      state: "completed",
      profile: "home",
      workout,
      garminId: 31,
      garminDurationS: 2400,
      markedAt: null,
      exercises: [
        goblet,
        {
          ...goblet,
          title: "Bicep Curl",
          exercise: null,
          planned: null,
          outcome: "not_planned",
        },
      ],
      unlinked: [{ ...workout, id: "w2" }],
    });
  });

  it.each([
    ["an unknown outcome", { exercises: [{ ...GOBLET, outcome: "done" }] }],
    [
      "a planned load that is not a number",
      {
        exercises: [
          { ...GOBLET, planned: { sets: 3, reps: 8, load_kg: "50" } },
        ],
      },
    ],
    [
      "a done set with no weight",
      {
        exercises: [
          { ...GOBLET, done: [{ kind: "normal", reps: 8, duration_s: null }] },
        ],
      },
    ],
    ["a workout with no start", { workout: { ...WORKOUT, started_at: null } }],
    ["unlinked workouts that are not a list", { unlinked: {} }],
    ["an unknown state", { state: "done" }],
  ])("rejects a lifting session with %s", async (_, change) => {
    stubFetch(() => Promise.resolve(Response.json({ ...REVIEW, ...change })));

    await expect(hevyClient.review(11)).rejects.toThrow("invalid response");
  });

  it("sends a routine again and gives the routines", async () => {
    const fetchMock = vi.fn(() =>
      Promise.resolve(
        Response.json({ connected: true, routines: [SENT] }, { status: 202 }),
      ),
    );
    vi.stubGlobal("fetch", fetchMock);

    const routines = await hevyClient.sendAgain(11);

    expect(fetchMock).toHaveBeenCalledWith("/api/hevy/routines/11/send", {
      method: "POST",
    });
    expect(routines.routines.map((r) => r.sessionId)).toEqual([11]);
  });

  it.each([
    [409, "Only a planned lifting session is sent to Hevy."],
    [503, "Hevy is busy sending. Try again in a minute."],
  ])("fails a send again with the detail of a %i", async (status, detail) => {
    stubFetch(() => Promise.resolve(Response.json({ detail }, { status })));

    await expect(hevyClient.sendAgain(11)).rejects.toThrow(detail);
    await expect(hevyClient.sendAgain(11)).rejects.toBeInstanceOf(HevyError);
  });

  const LIFT = {
    id: 12,
    on: "2026-12-03",
    kind: "lift",
    run_type: null,
    description: "Lift A",
    distance_m: null,
    state: "completed",
    manual_link: false,
  };

  it("reads the choices of a Hevy workout's link as an activity's", async () => {
    const fetchMock = vi.fn(() =>
      Promise.resolve(
        Response.json({
          week_starts_on: "2026-11-30",
          current_session_id: 12,
          sessions: [{ session: LIFT, activity_name: "RUN · Lift A" }],
        }),
      ),
    );
    vi.stubGlobal("fetch", fetchMock);

    const choices = await hevyClient.linkChoices("a b");

    expect(fetchMock).toHaveBeenCalledWith(
      "/api/hevy/workouts/a%20b/link",
      undefined,
    );
    expect(choices.currentSessionId).toBe(12);
    expect(choices.sessions[0]?.activityName).toBe("RUN · Lift A");
  });

  it("previews and saves a link of a Hevy workout, its moves first", async () => {
    const body = {
      workouts: [{ id: "w-1", title: "RUN · Lift A", session: LIFT }],
      activities: [],
      sessions: [{ before: "planned", session: LIFT, activity_name: null }],
    };
    const fetchMock = vi.fn(() => Promise.resolve(Response.json(body)));
    vi.stubGlobal("fetch", fetchMock);

    const preview = await hevyClient.linkPreview("w-1", 12);
    const removed = await hevyClient.linkPreview("w-1", null);
    const saved = await hevyClient.saveLink("w-1", null);

    expect(fetchMock.mock.calls).toEqual([
      ["/api/hevy/workouts/w-1/link/preview?session_id=12", undefined],
      ["/api/hevy/workouts/w-1/link/preview", undefined],
      [
        "/api/hevy/workouts/w-1/link",
        {
          method: "PUT",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ session_id: null }),
        },
      ],
    ]);
    expect(preview.workouts).toEqual([
      {
        id: "w-1",
        title: "RUN · Lift A",
        session: {
          id: 12,
          on: "2026-12-03",
          kind: "lift",
          runType: null,
          description: "Lift A",
          distanceM: null,
          state: "completed",
          manualLink: false,
        },
      },
    ]);
    expect(preview.sessions.map((c) => c.before)).toEqual(["planned"]);
    expect([removed, saved]).toEqual([preview, preview]);
  });

  it.each([
    { activities: [], sessions: [] },
    { workouts: [{ id: 1 }], activities: [], sessions: [] },
  ])("fails a link preview with a bad body", async (body) => {
    stubFetch(() => Promise.resolve(Response.json(body)));

    await expect(hevyClient.linkPreview("w-1", 12)).rejects.toThrow(
      "The backend returned an invalid response.",
    );
  });
});

describe("disruptionsClient", () => {
  afterEach(() => {
    vi.unstubAllGlobals();
  });

  const session = {
    id: 3,
    on: "2026-12-09",
    kind: "run",
    run_type: "threshold",
    description: "Hill reps",
    distance_m: 8047,
    state: "planned",
    manual_link: false,
  };
  const travel = {
    id: 1,
    starts_on: "2026-12-07",
    ends_on: "2026-12-13",
    mode: "reduced",
    reason: "Travel",
    revision: 1,
    days: 7,
    state: "upcoming",
    shortened: 5,
    skipped: 2,
    proposal: { id: 2, status: "running", kind: null },
    lost: [
      {
        on: "2026-12-13",
        run_type: "long",
        distance_m: 16_000,
        pace_zone: "easy",
        description: "",
        steps: [],
      },
    ],
    can_carry: true,
    carried: null,
  };
  const limits = {
    max_days: 28,
    max_ahead_days: 365,
    reason_max: 60,
    reduced_run_max_min: 30,
    proposal_min_days: 4,
    nearby_weeks: 1,
    carry_days: 3,
  };
  const draft = {
    startsOn: "2026-12-07",
    endsOn: "2026-12-13",
    mode: "off",
    reason: "Travel",
  } as const;
  const sent = {
    starts_on: "2026-12-07",
    ends_on: "2026-12-13",
    mode: "off",
    reason: "Travel",
  };

  function serve(body: unknown, status = 200): void {
    stubFetch(() => Promise.resolve(Response.json(body, { status })));
  }

  function sentWith(method: string, body: object): RequestInit {
    return {
      method,
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    };
  }

  it("lists the disruptions, a sick entry with no end included, and the limits", async () => {
    const sick = {
      ...travel,
      id: 2,
      ends_on: null,
      mode: "sick",
      proposal: null,
    };
    serve({ disruptions: [sick, travel], limits });

    const list = await disruptionsClient.list();

    expect(fetch).toHaveBeenCalledWith("/api/disruptions", undefined);
    expect(list.disruptions[1]).toEqual({
      id: 1,
      startsOn: "2026-12-07",
      endsOn: "2026-12-13",
      mode: "reduced",
      reason: "Travel",
      revision: 1,
      days: 7,
      state: "upcoming",
      shortened: 5,
      skipped: 2,
      proposal: { id: 2, status: "running", kind: null },
      lost: [
        {
          on: "2026-12-13",
          runType: "long",
          distanceM: 16_000,
          paceZone: "easy",
          description: "",
          steps: [],
        },
      ],
      canCarry: true,
      carried: null,
    });
    expect([list.disruptions[0]?.endsOn, list.disruptions[0]?.mode]).toEqual([
      null,
      "sick",
    ]);
    expect(list.limits).toEqual({
      maxDays: 28,
      maxAheadDays: 365,
      reasonMax: 60,
      reducedRunMaxMin: 30,
      proposalMinDays: 4,
      nearbyWeeks: 1,
      carryDays: 3,
    });
  });

  it.each([
    ["an unknown mode", { disruptions: [{ ...travel, mode: "ill" }], limits }],
    [
      "a lost run with no type",
      {
        disruptions: [
          { ...travel, lost: [{ ...travel.lost[0], run_type: null }] },
        ],
        limits,
      },
    ],
    [
      "an unknown state",
      { disruptions: [{ ...travel, state: "soon" }], limits },
    ],
    [
      "a bad proposal",
      { disruptions: [{ ...travel, proposal: { id: 2 } }], limits },
    ],
    ["no counts", { disruptions: [{ ...travel, skipped: undefined }], limits }],
    ["no limits", { disruptions: [] }],
    [
      "a limit that is not a number",
      { disruptions: [], limits: { ...limits, max_days: "28" } },
    ],
  ])("fails on a list with %s", async (_, body) => {
    serve(body);

    await expect(disruptionsClient.list()).rejects.toThrow(DisruptionError);
  });

  const long = travel.lost[0];
  const easy = { ...session, id: 9, on: "2026-12-14", run_type: "easy" };

  it("reads the carried run of a disruption", async () => {
    const carried = {
      ...long,
      on: "2026-12-14",
      carried_from: "2026-12-13",
      adjustment_id: 12,
    };
    serve({
      disruptions: [{ ...travel, can_carry: false, carried }],
      limits,
    });

    const [listed] = (await disruptionsClient.list()).disruptions;

    expect(listed?.canCarry).toBe(false);
    expect(listed?.carried).toMatchObject({
      on: "2026-12-14",
      carriedFrom: "2026-12-13",
      runType: "long",
    });
    serve({ disruptions: [{ ...travel, carried: long }], limits });
    await expect(disruptionsClient.list()).rejects.toThrow(DisruptionError);
  });

  it("reads the carry options, previews a carry and saves it", async () => {
    serve({
      runs: [{ run: long, targets: [easy], reason: null }],
      reason: null,
    });
    const options = await disruptionsClient.carryOptions(1);
    expect(fetch).toHaveBeenCalledWith("/api/disruptions/1/carry", undefined);
    expect(options.runs[0]?.run.runType).toBe("long");
    expect(options.runs[0]?.targets[0]?.id).toBe(9);
    serve({ runs: [{ run: long, targets: null, reason: null }], reason: null });
    await expect(disruptionsClient.carryOptions(1)).rejects.toThrow(
      DisruptionError,
    );

    const body = { lost_on: "2026-12-13", session_id: 9 };
    const preview = {
      change: { before: easy, after: { ...easy, run_type: "long" } },
      warnings: ["Two long runs."],
      week_starts_on: "2026-12-14",
      before_m: 40_000,
      after_m: 51_000,
    };
    serve(preview);
    expect(
      await disruptionsClient.previewCarry(1, "2026-12-13", 9),
    ).toMatchObject({
      change: { after: { id: 9, runType: "long" } },
      warnings: ["Two long runs."],
      weekStartsOn: "2026-12-14",
      beforeM: 40_000,
      afterM: 51_000,
    });
    expect(fetch).toHaveBeenCalledWith(
      "/api/disruptions/1/carry/preview",
      sentWith("POST", body),
    );
    serve({ ...preview, warnings: [1] });
    await expect(
      disruptionsClient.previewCarry(1, "2026-12-13", 9),
    ).rejects.toThrow(DisruptionError);

    serve({ adjustment_id: 12 }, 201);
    await disruptionsClient.carry(1, "2026-12-13", 9);
    expect(fetch).toHaveBeenCalledWith(
      "/api/disruptions/1/carry",
      sentWith("POST", body),
    );
    serve({ detail: "Another disruption rules this day." }, 409);
    await expect(disruptionsClient.carry(1, "2026-12-13", 9)).rejects.toThrow(
      "Another disruption rules this day.",
    );
  });

  it("previews a draft, or the edit of a disruption", async () => {
    const skipped = { ...session, state: "skipped" };
    serve({
      changes: [{ before: session, after: skipped }],
      kept: [{ ...session, id: 4, state: "completed" }],
      proposes: true,
      empty: false,
    });

    const preview = await disruptionsClient.preview(draft, 1);

    expect(fetch).toHaveBeenCalledWith(
      "/api/disruptions/preview",
      sentWith("POST", { ...sent, editing_id: 1 }),
    );
    expect(preview.changes[0]?.after).toMatchObject({
      id: 3,
      state: "skipped",
    });
    expect([preview.kept[0]?.state, preview.proposes, preview.empty]).toEqual([
      "completed",
      true,
      false,
    ]);
    serve({
      changes: [{ before: session, after: null }],
      kept: [],
      proposes: false,
      empty: true,
    });
    await expect(disruptionsClient.preview(draft, null)).rejects.toThrow(
      DisruptionError,
    );
  });

  it("adds, edits and deletes a disruption", async () => {
    const saved = { id: 1, revision: 2, rule_row_id: 5, proposal_id: null };
    serve(saved, 201);
    expect(await disruptionsClient.add(draft)).toEqual({
      id: 1,
      revision: 2,
      ruleRowId: 5,
      proposalId: null,
    });
    expect(fetch).toHaveBeenCalledWith(
      "/api/disruptions",
      sentWith("POST", sent),
    );

    serve(saved);
    await disruptionsClient.edit(1, draft);
    expect(fetch).toHaveBeenCalledWith(
      "/api/disruptions/1",
      sentWith("PUT", sent),
    );

    serve({ restored: 7, kept: 1 });
    expect(await disruptionsClient.remove(1)).toEqual({ restored: 7, kept: 1 });
    expect(fetch).toHaveBeenCalledWith("/api/disruptions/1", {
      method: "DELETE",
    });
  });

  it.each([
    [422, "The end date is before the start date."],
    [409, "A plan build is running. Try again when it ends."],
    [404, "No such disruption."],
  ])("carries the backend's sentence of a %i", async (status, detail) => {
    serve({ detail }, status);

    const result = disruptionsClient.add(draft);

    await expect(result).rejects.toThrow(DisruptionError);
    await expect(result).rejects.toThrow(detail);
    await expect(disruptionsClient.remove(1)).rejects.toThrow(detail);
  });
});

describe("sickClient", () => {
  afterEach(() => {
    vi.unstubAllGlobals();
  });

  const session = {
    id: 3,
    on: "2026-12-09",
    kind: "run",
    run_type: "threshold",
    description: "Hill reps",
    distance_m: 8047,
    state: "planned",
    manual_link: false,
  };
  const open = {
    id: 2,
    starts_on: "2026-12-07",
    ends_on: null,
    days: 3,
    eased: [],
  };
  const limits = { backdate_days: 7, ramp_days: 7, ramp_share: 0.7 };
  const post = (body?: object): RequestInit =>
    body === undefined
      ? { method: "POST" }
      : {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify(body),
        };

  function serve(body: unknown, status = 200): void {
    stubFetch(() => Promise.resolve(Response.json(body, { status })));
  }

  it("reads the open entry with no end, and the one that ended last", async () => {
    serve({ open, last: null, limits });
    expect(await sickClient.current()).toEqual({
      open: {
        id: 2,
        startsOn: "2026-12-07",
        endsOn: null,
        days: 3,
        eased: [],
      },
      last: null,
      limits: { backdateDays: 7, rampDays: 7, rampShare: 0.7 },
    });
    expect(fetch).toHaveBeenCalledWith("/api/sick", undefined);

    serve({ open: null, last: { ...open, ends_on: "2026-12-09" }, limits });
    const ended = await sickClient.current();
    expect([ended.open, ended.last?.endsOn]).toEqual([null, "2026-12-09"]);
  });

  it("previews and logs sick, then previews the ramp and is well again", async () => {
    const skipped = { ...session, state: "skipped" };
    serve({ changes: [{ before: session, after: skipped }] });
    const [skip] = await sickClient.preview("2026-12-07");
    expect([skip?.before?.state, skip?.after?.state]).toEqual([
      "planned",
      "skipped",
    ]);
    expect(fetch).toHaveBeenCalledWith(
      "/api/sick/preview",
      post({ starts_on: "2026-12-07" }),
    );

    serve(open, 201);
    expect((await sickClient.start("2026-12-07")).endsOn).toBeNull();
    expect(fetch).toHaveBeenCalledWith(
      "/api/sick",
      post({ starts_on: "2026-12-07" }),
    );

    const easy = { ...session, run_type: "easy", distance_m: 5150 };
    serve({
      level_m: 38_624,
      ramp_m: 26_554,
      changes: [{ before: session, after: easy }],
      refused: null,
    });
    const ramp = await sickClient.ramp();
    expect([
      ramp.levelM,
      ramp.rampM,
      ramp.changes[0]?.after?.runType,
      ramp.refused,
    ]).toEqual([38_624, 26_554, "easy", null]);
    expect(fetch).toHaveBeenCalledWith("/api/sick/ramp", undefined);

    const refused = "The ramp would break session length.";
    serve({ sick: { ...open, ends_on: "2026-12-09" }, changed: 0, refused });
    expect(await sickClient.well()).toEqual({
      sick: {
        id: 2,
        startsOn: "2026-12-07",
        endsOn: "2026-12-09",
        days: 3,
        eased: [],
      },
      changed: 0,
      refused,
    });
    expect(fetch).toHaveBeenCalledWith("/api/sick/well", post());
  });

  it.each([
    [
      "an open entry with no days",
      { open: { ...open, days: null }, last: null, limits },
    ],
    ["no last entry", { open: null, limits }],
    ["no limits", { open: null, last: null }],
    [
      "a limit that is not a number",
      { open: null, last: null, limits: { ...limits, ramp_days: "7" } },
    ],
  ])("fails on a state with %s", async (_, body) => {
    serve(body);

    await expect(sickClient.current()).rejects.toThrow(SickError);
  });

  it("fails on a ramp with a change that has no session after", async () => {
    serve({
      level_m: 1,
      ramp_m: 0,
      changes: [{ before: session, after: null }],
    });

    await expect(sickClient.ramp()).rejects.toThrow(SickError);
  });

  it.each([
    [422, "You are sick since Dec 7. Mark well again first."],
    [409, "This range overlaps the disruption of Dec 4 to Dec 5."],
    [404, "No sick entry is open."],
  ])("carries the backend's sentence of a %i", async (status, detail) => {
    serve({ detail }, status);

    await expect(sickClient.start("2026-12-08")).rejects.toThrow(detail);
    await expect(sickClient.well()).rejects.toThrow(SickError);
  });
});

describe("nigglesClient", () => {
  afterEach(() => {
    vi.unstubAllGlobals();
  });

  const niggle = {
    id: 1,
    name: "Left Achilles",
    body_part: "achilles",
    side: "left",
    severity: 3,
    starts_on: "2026-12-07",
    resolved_on: null,
    days: 3,
    limits: ["No hills and no strides", "Long run at most 75 min"],
  };
  const limits = {
    severity_max: 10,
    hard_severity: 6,
    long_run_max_min: 75,
    severe_run_max_min: 45,
    backdate_days: 28,
  };
  const lift = {
    id: 4,
    on: "2026-12-10",
    kind: "lift",
    run_type: null,
    description: "Legs",
    distance_m: null,
    state: "planned",
    manual_link: false,
  };
  const draft = {
    bodyPart: "achilles",
    side: "left",
    severity: 3,
    startsOn: "2026-12-07",
  } as const;

  function serve(body: unknown, status = 200): void {
    stubFetch(() => Promise.resolve(Response.json(body, { status })));
  }

  it("lists, previews, adds, updates and resolves niggles", async () => {
    serve({ niggles: [niggle], limits });
    const list = await nigglesClient.list();
    expect(list.niggles[0]).toEqual({
      id: 1,
      name: "Left Achilles",
      bodyPart: "achilles",
      side: "left",
      severity: 3,
      startsOn: "2026-12-07",
      resolvedOn: null,
      days: 3,
      limits: ["No hills and no strides", "Long run at most 75 min"],
    });
    expect(list.limits.hardSeverity).toBe(6);
    expect(fetch).toHaveBeenCalledWith("/api/niggles", undefined);

    serve({
      limits: niggle.limits,
      changes: [
        { before: lift, after: { ...lift, description: "3 sets fewer" } },
      ],
      kept: [],
      empty: false,
    });
    const preview = await nigglesClient.preview({ ...draft, editingId: 1 });
    expect([preview.limits, preview.changes[0]?.after?.description]).toEqual([
      niggle.limits,
      "3 sets fewer",
    ]);
    const sent = vi.mocked(fetch).mock.calls[0]?.[1]?.body;
    expect(typeof sent === "string" ? JSON.parse(sent) : null).toEqual({
      body_part: "achilles",
      side: "left",
      severity: 3,
      starts_on: "2026-12-07",
      editing_id: 1,
    });

    serve({ niggle, rule_row_id: 9 }, 201);
    expect((await nigglesClient.add(draft)).ruleRowId).toBe(9);
    serve({ niggle: { ...niggle, severity: 7 }, rule_row_id: null });
    expect((await nigglesClient.update(1, 7)).niggle.severity).toBe(7);
    expect(fetch).toHaveBeenCalledWith(
      "/api/niggles/1",
      expect.objectContaining({ method: "PUT", body: '{"severity":7}' }),
    );
    serve({ ...niggle, resolved_on: "2026-12-09" });
    expect((await nigglesClient.resolve(1)).resolvedOn).toBe("2026-12-09");
    expect(fetch).toHaveBeenCalledWith("/api/niggles/1/resolve", {
      method: "POST",
    });
  });

  it.each([
    ["an unknown body part", { ...niggle, body_part: "elbow" }],
    ["an unknown side", { ...niggle, side: "up" }],
    ["limits that are not strings", { ...niggle, limits: [1] }],
    ["no day count", { ...niggle, days: null }],
  ])("fails on a niggle with %s", async (_, body) => {
    serve({ niggles: [body], limits });

    await expect(nigglesClient.list()).rejects.toThrow(NiggleError);
  });

  it("carries the backend's sentence of a refusal", async () => {
    serve({ detail: "Pick a severity from 1 to 10." }, 422);

    await expect(nigglesClient.add(draft)).rejects.toThrow(
      "Pick a severity from 1 to 10.",
    );
  });
});
