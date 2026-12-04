import { mkdtempSync } from "node:fs";
import { tmpdir } from "node:os";
import { join, resolve } from "node:path";

import { defineConfig, devices } from "@playwright/test";

const port = 8123;
const dataDir = mkdtempSync(join(tmpdir(), "run-e2e-"));

export default defineConfig({
  testDir: "e2e",
  forbidOnly: true,
  use: {
    baseURL: `http://127.0.0.1:${String(port)}`,
    ...devices["Desktop Chrome"],
  },
  webServer: {
    // The seed stores a fake Garmin key, so that pages do not send the tests to setup.
    command: `uv run python web/e2e/seed.py && uv run uvicorn --factory run_app.app:build_app --port ${String(port)}`,
    cwd: "..",
    url: `http://127.0.0.1:${String(port)}/api/health`,
    reuseExistingServer: false,
    env: {
      RUN_WEB_DIR: resolve(import.meta.dirname, "dist"),
      RUN_DATABASE_URL: `sqlite:///${join(dataDir, "run.db")}`,
      RUN_GARMIN_SYNC_MINUTES: "0",
      RUN_PROPOSER: "fake",
    },
  },
});
