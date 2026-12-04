import { mkdtempSync } from "node:fs";
import { tmpdir } from "node:os";
import { join, resolve } from "node:path";

import { defineConfig, devices } from "@playwright/test";

/**
 * The server of a project: its port, a temp database seeded by `seed.py` and then by
 * `extraSeed` if given, and its proposer.
 */
function server(port: number, proposer: string, extraSeed?: string) {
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

export default defineConfig({
  testDir: "e2e",
  forbidOnly: true,
  use: devices["Desktop Chrome"],
  projects: [
    {
      name: "app",
      testIgnore: ["plan.spec.ts", "maintenance.spec.ts", "links.spec.ts"],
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
  ],
  webServer: [
    server(PORT, "fake"),
    server(PLAN_PORT, "fake-retry"),
    server(MAINTENANCE_PORT, "fake-retry"),
    server(LINKS_PORT, "fake", "seed_links.py"),
  ],
});
