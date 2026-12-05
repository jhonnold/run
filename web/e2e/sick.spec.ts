import { expect, test } from "@playwright/test";
import type { APIRequestContext, Page } from "@playwright/test";

// `seed_sick.py` holds a maintenance plan with one run a day from 2 days ago to 8 days ahead: a
// threshold run 2 days ago and 2 days ahead, a long run 5 days ahead, easy runs between. The
// startup link has turned the runs of 2 days ago and yesterday missed. The tests run in order:
// the runner logs sick from 2 days ago, a second entry is refused, the runner is well again, and
// on a phone the menu opens the dialog. Only the link job runs, and it carries the daily skip.
test.describe.configure({ mode: "serial" });

interface Run {
  on: string;
  run_type: string;
  distance_m: number;
  description: string;
  state: string;
}

interface Active {
  starts_on: string;
  weeks: { number: number; volume_m: number }[];
  sessions: Run[];
}

const HARD = ["threshold", "interval", "repetition"];
const DAY_MS = 86_400_000;

/** The local date `days` from today, as the server counts it. */
function day(days: number): string {
  const on = new Date();
  on.setDate(on.getDate() + days);
  const month = String(on.getMonth() + 1).padStart(2, "0");
  return `${String(on.getFullYear())}-${month}-${String(on.getDate()).padStart(2, "0")}`;
}

async function activePlan(request: APIRequestContext): Promise<Active> {
  const body = (await (await request.get("/api/plans")).json()) as {
    active: Active;
  };
  return body.active;
}

function runOn(plan: Active, on: string): Run {
  const run = plan.sessions.find((s) => s.on === on);
  if (run === undefined) throw new Error(`No run on ${on}.`);
  return run;
}

async function calls(request: APIRequestContext): Promise<number> {
  const body = (await (await request.get("/api/adjustments")).json()) as {
    calls_7_days: number;
  };
  return body.calls_7_days;
}

/** Open a page once its data and fonts are in, so that a click lands where it aims. */
async function open(page: Page, path: string, ready: string): Promise<void> {
  await page.goto(path);
  await expect(page.getByRole("button", { name: ready })).toBeVisible();
  await page.evaluate(() => document.fonts.ready);
}

test("logging sick from two days ago skips those days and today, not missed, with no Claude call", async ({
  page,
  request,
}) => {
  // The startup link turned the past days missed before anything else.
  await expect
    .poll(async () => runOn(await activePlan(request), day(-1)).state)
    .toBe("missed");
  const before = await activePlan(request);
  expect(runOn(before, day(-2)).state).toBe("missed");
  expect(runOn(before, day(0)).state).toBe("planned");
  const callsBefore = await calls(request);

  await open(page, "/", "Log sick");
  await page.getByRole("button", { name: "Log sick" }).click();
  const dialog = page.getByRole("dialog", { name: "I'm sick" });
  await dialog.getByLabel("Sick since").fill(day(-2));
  await expect(
    dialog.getByRole("list", { name: "Session changes" }).getByRole("listitem"),
  ).toHaveCount(3);
  await dialog.getByRole("button", { name: "Save" }).click();
  await expect(dialog).toBeHidden();

  const card = page.getByRole("region", { name: "Sick entry" });
  await expect(card).toContainText("Sick · Day 3");
  await expect(card).toContainText("All sessions stopped");
  // AC1 and AC3: the days so far are skipped, none missed; AC2: tomorrow stays planned.
  const after = await activePlan(request);
  expect([-2, -1, 0].map((d) => runOn(after, day(d)).state)).toEqual([
    "skipped",
    "skipped",
    "skipped",
  ]);
  expect(after.sessions.filter((s) => s.state === "missed")).toEqual([]);
  expect(runOn(after, day(1)).state).toBe("planned");
  // The adjust job is off here, so this only shows that logging sick calls no Claude itself.
  expect(await calls(request)).toBe(callsBefore);
});

test("only one sick entry can be open", async ({ request }) => {
  const second = await request.post("/api/sick", {
    data: { starts_on: day(0) },
  });

  expect(second.status()).toBe(422);
  expect(((await second.json()) as { detail: string }).detail).toMatch(
    /^You are sick since .+\. Mark well again first\.$/,
  );
});

test("well again shows the ramp, ends the entry today, and the next days follow it", async ({
  page,
  request,
}) => {
  const before = await activePlan(request);
  // The ramp eases the 7 days after today: less than the week before the entry's week (AC4).
  const sickWeek =
    Math.floor(
      (Date.parse(day(-2)) - Date.parse(before.starts_on)) / (7 * DAY_MS),
    ) + 1;
  const level = before.weeks.find((w) => w.number === sickWeek - 1)?.volume_m;
  expect(runOn(before, day(2)).run_type).toBe("threshold");

  await open(page, "/", "I'm well again");
  await page.getByRole("button", { name: "I'm well again" }).click();
  const dialog = page.getByRole("dialog", { name: "I'm well again" });
  await expect(
    dialog.getByRole("list", { name: "Session changes" }),
  ).toContainText("Hill reps 6.0 km → Easy, to ramp back after sick");
  await expect(dialog).toContainText(
    "in the next 7 days, against 40.0 km the week before.",
  );
  await dialog.getByRole("button", { name: "Save" }).click();
  await expect(dialog).toBeHidden();
  await expect(page.getByRole("region", { name: "Sick entry" })).toBeHidden();

  const sick = (await (await request.get("/api/sick")).json()) as {
    open: object | null;
    last: { ends_on: string } | null;
  };
  expect([sick.open, sick.last?.ends_on]).toEqual([null, day(0)]);
  const after = await activePlan(request);
  const ramp = after.sessions.filter(
    (s) => s.on > day(0) && s.on <= day(7) && s.state === "planned",
  );
  expect(runOn(after, day(2)).run_type).toBe("easy");
  expect(ramp.filter((s) => HARD.includes(s.run_type))).toEqual([]);
  const total = ramp.reduce((sum, s) => sum + s.distance_m, 0);
  expect(level).toBeDefined();
  expect(total).toBeGreaterThan(0);
  expect(total).toBeLessThan(level ?? 0);
  // Today's skipped run stays skipped.
  expect(runOn(after, day(0)).state).toBe("skipped");
});

test("on a phone the menu opens the sick dialog, and a refusal shows in it", async ({
  page,
}) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await open(page, "/", "Log sick");

  await page.getByRole("button", { name: /^Open menu/ }).click();
  await page
    .locator(".phone-menu__actions")
    .getByRole("button", { name: "Log sick" })
    .click();
  const dialog = page.getByRole("dialog", { name: "I'm sick" });
  await expect(dialog).toBeVisible();
  // Today is the end day of the entry that just ended: the preview is refused, and Save waits.
  await expect(dialog.getByRole("alert")).toContainText(
    "You marked well again today. Log sick again from tomorrow.",
  );
  await expect(dialog.getByRole("button", { name: "Save" })).toBeDisabled();
  await dialog.getByRole("button", { name: "Cancel" }).click();
  await expect(dialog).toBeHidden();
});
