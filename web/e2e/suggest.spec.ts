import { execFileSync } from "node:child_process";
import { resolve } from "node:path";

import { expect, test } from "@playwright/test";
import type { APIRequestContext, Locator, Page } from "@playwright/test";

// `seed_suggest.py` holds an event plan with an 8 km interval run tomorrow, and synthetic health
// signals: HRV under its normal range on the last 3 days. The adjustment job is on, and its first
// tick suggests an easy run in place of the interval run. The tests run in order: the first
// accepts that suggestion, and the second dismisses the one of a new session.
test.describe.configure({ mode: "serial" });

interface Session {
  id: number;
  on: string;
  run_type: string;
  distance_m: number;
}

interface Row {
  id: number;
  trigger: string;
  status: string;
  reason: string;
}

const VALUES = "HRV was 40, 39 and 38 ms";
/** The job checks every minute: a suggestion after a new health read takes up to a minute. */
const JOB_MS = 90_000;

/** Tomorrow's local ISO date, as the server's local clock counts it. */
function tomorrow(): string {
  const day = new Date();
  day.setDate(day.getDate() + 1);
  const month = String(day.getMonth() + 1).padStart(2, "0");
  return `${String(day.getFullYear())}-${month}-${String(day.getDate()).padStart(2, "0")}`;
}

/** Tomorrow's run, as `/api/plans` holds it. */
async function tomorrowsRun(request: APIRequestContext): Promise<Session> {
  const body = (await (await request.get("/api/plans")).json()) as {
    active: { sessions: Session[] };
  };
  const run = body.active.sessions.find((s) => s.on === tomorrow());
  if (run === undefined) throw new Error("No run tomorrow.");
  return run;
}

async function waitingSuggestions(request: APIRequestContext): Promise<Row[]> {
  const body = (await (
    await request.get("/api/adjustments/waiting")
  ).json()) as {
    adjustments: Row[];
  };
  return body.adjustments.filter((a) => a.trigger === "health");
}

/** The suggestions in the log, newest first. */
async function logged(request: APIRequestContext): Promise<Row[]> {
  const body = (await (await request.get("/api/adjustments")).json()) as {
    adjustments: Row[];
  };
  return body.adjustments.filter((a) => a.trigger === "health");
}

function card(page: Page): Locator {
  return page.getByRole("region", { name: "Suggestion" });
}

/** Opens the page once its suggestion shows and the web fonts have loaded. */
async function openWithCard(page: Page, path: string): Promise<Locator> {
  await page.goto(path);
  await expect(card(page)).toBeVisible();
  await page.evaluate(() => document.fonts.ready.then(() => undefined));
  return card(page);
}

/** Runs `seed_suggest.py` with `mode` on the spec's database. */
function seed(mode: "renew"): void {
  const database = process.env["RUN_E2E_SUGGEST_DB"];
  if (database === undefined) throw new Error("No suggest database.");
  execFileSync("uv", ["run", "python", "web/e2e/seed_suggest.py", mode], {
    cwd: resolve(import.meta.dirname, "../.."),
    env: { ...process.env, RUN_DATABASE_URL: database },
  });
}

test("a poor health week suggests an easy run on Today and Health, and Accept changes tomorrow's session", async ({
  page,
  request,
}) => {
  test.setTimeout(JOB_MS * 2);
  await expect
    .poll(async () => (await waitingSuggestions(request)).length, {
      timeout: JOB_MS,
    })
    .toBe(1);
  // A suggestion never changes the plan before the runner accepts it.
  expect(await tomorrowsRun(request)).toMatchObject({
    run_type: "interval",
    distance_m: 8000,
  });

  const today = await openWithCard(page, "/");
  await expect(today).toContainText(VALUES);
  await expect(
    page.getByRole("region", { name: "Adjustment waiting for approval" }),
  ).toHaveCount(0);
  const health = await openWithCard(page, "/health");
  await expect(health).toContainText("Health signals ·");
  await expect(health).toContainText(VALUES);
  await expect(health).toContainText("→ Easy run 8.0 km");
  await health.getByRole("button", { name: "Accept" }).click();

  await expect(page.getByRole("status")).toHaveText(
    "Accepted: the session is easier.",
  );
  await expect(card(page)).toHaveCount(0);
  expect(await tomorrowsRun(request)).toMatchObject({
    run_type: "easy",
    distance_m: 8000,
  });
  const [accepted] = await logged(request);
  expect(accepted?.status).toBe("approved");
  expect(accepted?.reason).toContain(VALUES);

  await page.goto("/adjustments");
  const row = page.getByRole("row").filter({ hasText: "Health signals" });
  await expect(row).toContainText("Accepted");
  await expect(row).toContainText(VALUES);
  await expect(row.getByRole("button", { name: /^Undo/ })).toBeVisible();
});

test("Dismiss leaves the plan as it was, and the suggestion stays gone after a reload", async ({
  page,
  request,
}) => {
  test.setTimeout(JOB_MS * 2);
  const [accepted] = await logged(request);
  // A new interval run tomorrow, and a new health read: the job suggests again for it.
  seed("renew");
  await expect
    .poll(async () => (await waitingSuggestions(request)).length, {
      timeout: JOB_MS,
    })
    .toBe(1);
  const [suggestion] = await waitingSuggestions(request);
  expect(suggestion?.id).not.toBe(accepted?.id);

  const health = await openWithCard(page, "/health");
  await health.getByRole("button", { name: "Dismiss" }).click();

  await expect(page.getByRole("status")).toHaveText(
    "Dismissed: the plan stays as it was.",
  );
  await expect(card(page)).toHaveCount(0);
  expect(await tomorrowsRun(request)).toMatchObject({
    run_type: "interval",
    distance_m: 8000,
  });
  const [dismissed] = await logged(request);
  expect([dismissed?.id, dismissed?.status]).toEqual([
    suggestion?.id,
    "rejected",
  ]);

  // After a reload, no card and no waiting suggestion: the dismissed one stays in the log. That
  // the job's next run makes none again writes nothing to see here: pytest proves it.
  await page.goto("/");
  await expect(
    page.getByRole("region", { name: "Today's session" }),
  ).toBeVisible();
  await expect(card(page)).toHaveCount(0);
  expect(await waitingSuggestions(request)).toEqual([]);
  expect((await logged(request)).length).toBe(2);
});
