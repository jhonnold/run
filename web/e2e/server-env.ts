import { join, resolve } from "node:path";

const WEB = resolve(import.meta.dirname, "..");

/**
 * The environment of a server that calls no one: its files are in `dataDir`, its proposer and
 * Hevy are fakes, and the jobs that would change a seeded plan at startup are off.
 */
export function serverEnv(
  dataDir: string,
  proposer: string,
): Record<string, string> {
  return {
    RUN_WEB_DIR: join(WEB, "dist"),
    RUN_DATABASE_URL: `sqlite:///${join(dataDir, "run.db")}`,
    RUN_CLAUDE_DIR: join(dataDir, "claude"),
    RUN_GARMIN_TOKEN_CACHE: join(dataDir, "garmin-token.json"),
    RUN_GARMIN_SYNC_MINUTES: "0",
    RUN_PROPOSER: proposer,
    RUN_HEVY: "fake",
    // The Hevy workout read is off unless a server turns it on.
    RUN_HEVY_READ: "off",
    RUN_RECOVERY_JOB: "0",
    // The steps job is off, so it never changes a seeded session while a spec runs.
    RUN_STEPS_JOB: "0",
    // The weekly review job is off unless a server turns it on.
    RUN_WEEKLY_REVIEW_JOB: "0",
  };
}
