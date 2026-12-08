import { mkdtempSync } from "node:fs";
import { tmpdir } from "node:os";
import { join, resolve } from "node:path";

import { defineConfig, devices } from "@playwright/test";

/**
 * The server of a project: its port, a temp database seeded by `seed.py` and then by
 * `extraSeed` if given, and its proposer. `env` comes last and wins.
 */
function server(
  port: number,
  proposer: string,
  extraSeed?: string,
  env: Record<string, string> = {},
) {
  const dataDir = mkdtempSync(join(tmpdir(), "run-e2e-"));
  const seed =
    extraSeed === undefined ? "" : ` && uv run python web/e2e/${extraSeed}`;
  return {
    // The seed stores a fake Garmin key, so that pages do not send the tests to setup.
    command: `uv run python web/e2e/seed.py${seed} && uv run uvicorn --factory run_app.app:build_app --port ${String(port)}`,
    cwd: "..",
    url: `http://127.0.0.1:${String(port)}/api/health`,
    reuseExistingServer: false,
    env: {
      RUN_WEB_DIR: resolve(import.meta.dirname, "dist"),
      RUN_DATABASE_URL: `sqlite:///${join(dataDir, "run.db")}`,
      RUN_CLAUDE_DIR: join(dataDir, "claude"),
      RUN_GARMIN_SYNC_MINUTES: "0",
      RUN_PROPOSER: proposer,
      // An extra seed imports the test helpers from the repository root.
      ...(extraSeed === undefined
        ? {}
        : { PYTHONPATH: resolve(import.meta.dirname, "..") }),
      RUN_HEVY: "fake",
      // The Hevy workout read is off unless a server turns it on.
      RUN_HEVY_READ: "off",
      RUN_RECOVERY_JOB: "0",
      // The steps job is off, so it never changes a seeded session while a spec runs.
      RUN_STEPS_JOB: "0",
      // The weekly review job is off unless a server turns it on.
      RUN_WEEKLY_REVIEW_JOB: "0",
      ...env,
    },
  };
}

const PORT = 8123;
// The plan spec has its own server and database: its result and plan would change the
// pace zones and the Plan page that the other specs expect.
const PLAN_PORT = 8124;
// The maintenance spec has its own server and database too: its plan is not an event plan.
const MAINTENANCE_PORT = 8125;
// The links spec has its own server and database: a plan that started last Monday.
const LINKS_PORT = 8126;
const NO_ADJUST = { RUN_ADJUST_JOB: "0" };
// The Hevy spec has its own server and database: it connects a fake Hevy and sends its plan.
const HEVY_PORT = 8127;
// Workers load this file again, so the path is kept in the environment that they inherit.
const HEVY_FILE = (process.env["RUN_E2E_HEVY_FILE"] ??= join(
  mkdtempSync(join(tmpdir(), "run-e2e-hevy-")),
  "hevy.json",
));

/** The Hevy server sends every second and writes what the fake Hevy holds to `HEVY_FILE`. */
function hevyServer() {
  const base = server(HEVY_PORT, "fake", undefined, NO_ADJUST);
  return {
    ...base,
    env: {
      ...base.env,
      RUN_HEVY_SEND_SECONDS: "1",
      RUN_HEVY_FAKE_FILE: HEVY_FILE,
    },
  };
}

// The adjust spec has its own server and database, with the adjustment job on: a missed
// threshold run in its plan fires a trigger at startup.
const ADJUST_PORT = 8128;
// The major spec has its own server and database, with the adjustment job on: a partial long
// run in its plan gives a proposal that waits for approval at startup.
const MAJOR_PORT = 8132;
// The ask spec has its own server and database, with a proposer that answers after 3 s, so that
// a request can be cancelled while it runs. Its background jobs are off: only requests change
// its plan.
const ASK_PORT = 8134;
const DISRUPT_PORT = 8135;
// The sick spec has its own server and database. Only the link job runs: it skips the sick days
// before it links, so no day of the sick entry becomes missed.
const SICK_PORT = 8136;

// The recovery spec has its own server and database: an event plan whose goal event was
// yesterday. Its recovery job is on, and off in the other servers.
const RECOVERY_PORT = 8129;

function recoveryServer() {
  return server(RECOVERY_PORT, "fake", "seed_recovery.py", {
    ...NO_ADJUST,
    RUN_RECOVERY_JOB: "1",
  });
}

// The weekly review specs have their own servers and databases, with only the weekly review job
// on: a plan that started the Monday before the reviewed week is reviewed at startup. The event
// plan's review extends its detail window; the maintenance plan's review rolls it forward.
const WEEKLY_PORT = 8130;
const WEEKLY_MAINT_PORT = 8131;

function weeklyServer(port: number, plan: string) {
  return server(port, "fake", `seed_weekly.py ${plan}`, {
    RUN_ADJUST_JOB: "0",
    RUN_LINK_JOB: "0",
    RUN_HEVY_SEND: "off",
    RUN_WEEKLY_REVIEW_JOB: "1",
  });
}

// The hand spec has its own server and database, with every background job off: the runner's
// moves by hand are the only changes to its plan.
const HAND_PORT = 8133;

function handServer() {
  return server(HAND_PORT, "fake", "seed_hand.py", {
    ...NO_ADJUST,
    RUN_LINK_JOB: "0",
    RUN_HEVY_SEND: "off",
  });
}

// The health spec has its own server and database, seeded with 120 days of health signals.
const HEALTH_PORT = 8138;
// The niggle spec has its own server and database, with every background job off: only the
// runner's niggle, its off day and a move by hand change its plan.
const NIGGLE_PORT = 8137;

// The workouts spec has its own server and database. Its fake Hevy gives today's first routine
// as a finished Hevy workout, and only the Hevy workout read runs, every second. The spec adds a
// Garmin strength activity to the database during the run, so its path is in the environment.
const WORKOUTS_PORT = 8139;
const WORKOUTS_HEVY_FILE = (process.env["RUN_E2E_WORKOUTS_HEVY_FILE"] ??= join(
  mkdtempSync(join(tmpdir(), "run-e2e-workouts-")),
  "hevy.json",
));
const WORKOUTS_DB = (process.env["RUN_E2E_WORKOUTS_DB"] ??= `sqlite:///${join(
  mkdtempSync(join(tmpdir(), "run-e2e-workouts-")),
  "run.db",
)}`);

function workoutsServer() {
  return server(WORKOUTS_PORT, "fake", "seed_workouts.py", {
    ...NO_ADJUST,
    RUN_LINK_JOB: "0",
    RUN_HEVY_SEND: "off",
    RUN_HEVY_READ: "on",
    RUN_HEVY_READ_SECONDS: "1",
    RUN_HEVY_FAKE_WORKOUTS: "today",
    RUN_HEVY_FAKE_FILE: WORKOUTS_HEVY_FILE,
    RUN_DATABASE_URL: WORKOUTS_DB,
  });
}

// The suggest spec has its own server and database, with the adjustment job on: synthetic poor
// health signals make its first tick suggest an easier session. The spec renews tomorrow's
// session and reads again during the run, so the path of its database is in the environment.
const SUGGEST_PORT = 8140;
const SUGGEST_DB = (process.env["RUN_E2E_SUGGEST_DB"] ??= `sqlite:///${join(
  mkdtempSync(join(tmpdir(), "run-e2e-suggest-")),
  "run.db",
)}`);

// The replan spec has its own server and database: a new weekly template replans its event
// plan from today.
const REPLAN_PORT = 8141;

export default defineConfig({
  testDir: "e2e",
  forbidOnly: true,
  use: devices["Desktop Chrome"],
  projects: [
    {
      name: "app",
      testIgnore: [
        "plan.spec.ts",
        "maintenance.spec.ts",
        "links.spec.ts",
        "hevy.spec.ts",
        "adjust.spec.ts",
        "recovery.spec.ts",
        "major.spec.ts",
        "weekly.spec.ts",
        "weekly-maint.spec.ts",
        "ask.spec.ts",
        "hand.spec.ts",
        "disrupt.spec.ts",
        "health.spec.ts",
        "sick.spec.ts",
        "workouts.spec.ts",
        "niggle.spec.ts",
        "suggest.spec.ts",
        "replan.spec.ts",
      ],
      use: { baseURL: `http://127.0.0.1:${String(PORT)}` },
    },
    {
      name: "plan",
      testMatch: "plan.spec.ts",
      use: { baseURL: `http://127.0.0.1:${String(PLAN_PORT)}` },
    },
    {
      name: "maintenance",
      testMatch: "maintenance.spec.ts",
      use: { baseURL: `http://127.0.0.1:${String(MAINTENANCE_PORT)}` },
    },
    {
      name: "links",
      testMatch: "links.spec.ts",
      use: { baseURL: `http://127.0.0.1:${String(LINKS_PORT)}` },
    },
    {
      name: "hevy",
      testMatch: "hevy.spec.ts",
      use: { baseURL: `http://127.0.0.1:${String(HEVY_PORT)}` },
    },
    {
      name: "adjust",
      testMatch: "adjust.spec.ts",
      use: { baseURL: `http://127.0.0.1:${String(ADJUST_PORT)}` },
    },
    {
      name: "recovery",
      testMatch: "recovery.spec.ts",
      use: { baseURL: `http://127.0.0.1:${String(RECOVERY_PORT)}` },
    },
    {
      name: "major",
      testMatch: "major.spec.ts",
      use: { baseURL: `http://127.0.0.1:${String(MAJOR_PORT)}` },
    },
    {
      name: "weekly",
      testMatch: "weekly.spec.ts",
      use: { baseURL: `http://127.0.0.1:${String(WEEKLY_PORT)}` },
    },
    {
      name: "weekly-maint",
      testMatch: "weekly-maint.spec.ts",
      use: { baseURL: `http://127.0.0.1:${String(WEEKLY_MAINT_PORT)}` },
    },
    {
      name: "ask",
      testMatch: "ask.spec.ts",
      use: { baseURL: `http://127.0.0.1:${String(ASK_PORT)}` },
    },
    {
      name: "hand",
      testMatch: "hand.spec.ts",
      use: { baseURL: `http://127.0.0.1:${String(HAND_PORT)}` },
    },
    {
      name: "disrupt",
      testMatch: "disrupt.spec.ts",
      use: { baseURL: `http://127.0.0.1:${String(DISRUPT_PORT)}` },
    },
    {
      name: "health",
      testMatch: "health.spec.ts",
      use: { baseURL: `http://127.0.0.1:${String(HEALTH_PORT)}` },
    },
    {
      name: "sick",
      testMatch: "sick.spec.ts",
      use: { baseURL: `http://127.0.0.1:${String(SICK_PORT)}` },
    },
    {
      name: "workouts",
      testMatch: "workouts.spec.ts",
      use: { baseURL: `http://127.0.0.1:${String(WORKOUTS_PORT)}` },
    },
    {
      name: "niggle",
      testMatch: "niggle.spec.ts",
      use: { baseURL: `http://127.0.0.1:${String(NIGGLE_PORT)}` },
    },
    {
      name: "suggest",
      testMatch: "suggest.spec.ts",
      use: { baseURL: `http://127.0.0.1:${String(SUGGEST_PORT)}` },
    },
    {
      name: "replan",
      testMatch: "replan.spec.ts",
      use: { baseURL: `http://127.0.0.1:${String(REPLAN_PORT)}` },
    },
  ],
  // These servers keep the adjustment job off, so that no trigger moves the sessions of
  // their plans under their specs.
  webServer: [
    server(PORT, "fake", undefined, NO_ADJUST),
    server(PLAN_PORT, "fake-retry", undefined, NO_ADJUST),
    server(MAINTENANCE_PORT, "fake-retry", undefined, NO_ADJUST),
    server(LINKS_PORT, "fake", "seed_links.py", NO_ADJUST),
    hevyServer(),
    server(ADJUST_PORT, "fake", "seed_adjust.py"),
    recoveryServer(),
    server(MAJOR_PORT, "fake", "seed_major.py", {
      RUN_ADJUST_JOB: "1",
      RUN_RECOVERY_JOB: "0",
    }),
    weeklyServer(WEEKLY_PORT, "event"),
    weeklyServer(WEEKLY_MAINT_PORT, "maintenance"),
    server(ASK_PORT, "fake-slow", "seed_ask.py", {
      ...NO_ADJUST,
      RUN_LINK_JOB: "0",
      RUN_HEVY_SEND: "off",
    }),
    handServer(),
    // The disruption's proposal runs from the endpoint's background task, not from a job.
    server(DISRUPT_PORT, "fake", "seed_disrupt.py", {
      ...NO_ADJUST,
      RUN_LINK_JOB: "0",
      RUN_HEVY_SEND: "off",
    }),
    server(HEALTH_PORT, "fake", "seed_health.py", NO_ADJUST),
    server(SICK_PORT, "fake", "seed_sick.py", {
      ...NO_ADJUST,
      RUN_HEVY_SEND: "off",
    }),
    workoutsServer(),
    server(NIGGLE_PORT, "fake", "seed_niggle.py", {
      ...NO_ADJUST,
      RUN_LINK_JOB: "0",
      RUN_HEVY_SEND: "off",
    }),
    server(SUGGEST_PORT, "fake", "seed_suggest.py", {
      RUN_ADJUST_JOB: "1",
      RUN_LINK_JOB: "0",
      RUN_HEVY_SEND: "off",
      RUN_DATABASE_URL: SUGGEST_DB,
    }),
    server(REPLAN_PORT, "fake", undefined, {
      ...NO_ADJUST,
      RUN_LINK_JOB: "0",
      RUN_HEVY_SEND: "off",
    }),
  ],
});
