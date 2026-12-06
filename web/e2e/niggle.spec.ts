import { expect, test } from "@playwright/test";
import type { APIRequestContext, Page } from "@playwright/test";

// `seed_niggle.py` holds a maintenance plan whose weeks 3 and 4 (next week and the week after)
// have an easy run "Easy with 6 strides" on Monday, lifts with a calf raise and box jumps on
// Tuesday and Thursday, a "Hill reps" threshold run on Wednesday and a 16 km long run on
// Saturday, and an off day that skipped week 4's Wednesday. The tests run in order: the runner
// logs a left Achilles niggle at 3, raises it to 7, lowers it to 2 and resolves it, then deletes
// the off day and moves its threshold run by hand; on a phone the menu opens the form. Every
// background job is off, and the server's proposer is the fake.
test.describe.configure({ mode: "serial" });

interface Run {
  id: number;
  on: string;
  run_type: string;
  distance_m: number;
  description: string;
  state: string;
}

interface Lift {
  on: string;
  state: string;
  exercises: { exercise: string }[];
}

interface Active {
  sessions: Run[];
  lifts: Lift[];
}

const HARD = ["threshold", "interval", "repetition"];
const WORDS = /\b(up|down)?(hill|stride)s?\b/i;
const BANNED = ["single_leg_calf_raise", "box_jump"];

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

/** The planned runs from today on. */
function planned(plan: Active): Run[] {
  return plan.sessions.filter((s) => s.state === "planned" && s.on >= day(0));
}

interface LogRow {
  id: number;
  trigger: string;
  status: string;
  tries: number;
}

async function logRows(request: APIRequestContext): Promise<LogRow[]> {
  const body = (await (await request.get("/api/adjustments")).json()) as {
    adjustments: LogRow[];
  };
  return body.adjustments;
}

/** Open a page once its data and fonts are in, so that a click lands where it aims. */
async function open(page: Page, path: string, ready: string): Promise<void> {
  await page.goto(path);
  await expect(page.getByRole("button", { name: ready })).toBeVisible();
  await page.evaluate(() => document.fonts.ready);
}

/** Open the Disruptions page with the niggle card loaded, and open its dialog by `action`. */
async function fromCard(page: Page, action: string, title: string) {
  await open(page, "/disruptions", "Log a niggle");
  const card = page.getByRole("region", { name: "Left Achilles niggle" });
  await card.getByRole("button", { name: action }).click();
  return page.getByRole("dialog", { name: title });
}

let afterRaise: Active | null = null;

test("logging a niggle shows its limits and each change first, then rules the plan with no Claude call", async ({
  page,
  request,
}) => {
  const before = await activePlan(request);
  const logged = new Set((await logRows(request)).map((r) => r.id));

  await open(page, "/disruptions", "Log a niggle");
  await page.getByRole("button", { name: "Log a niggle" }).click();
  const dialog = page.getByRole("dialog", { name: "Log a niggle" });
  await dialog.getByLabel("Body part").selectOption("achilles");
  await dialog.getByLabel("Left").check();
  await dialog.getByLabel(/Severity/).fill("3");
  const limits = dialog.getByRole("list", { name: "Limits" });
  await expect(limits).toContainText("No hills and no strides");
  await expect(limits).toContainText("Long run at most 75 min");
  await expect(limits).toContainText("Box jump");
  await expect(limits).toContainText("Single-leg calf raise");
  // Before Save: both strides runs, the open threshold run, both long runs and all 4 lifts.
  const changes = dialog.getByRole("list", { name: "Session changes" });
  await expect(changes.getByRole("listitem")).toHaveCount(9);
  await expect(changes).toContainText("Hill reps");
  await expect(changes).toContainText("Easy with 6 strides");
  await expect(changes).toContainText("Legs + core");
  await dialog.getByRole("button", { name: "Save" }).click();

  await expect(dialog).toBeHidden();
  const card = page.getByRole("region", { name: "Left Achilles niggle" });
  await expect(card).toContainText("Niggle · Day 1");
  await expect(card).toContainText("Left Achilles · 3 of 10");
  const after = await activePlan(request);
  expect(planned(after).filter((s) => WORDS.test(s.description))).toEqual([]);
  // At 3 a hard session stays, flat; the long runs are capped.
  expect(planned(after).filter((s) => HARD.includes(s.run_type))).toHaveLength(
    1,
  );
  const longs = planned(after).filter((s) => s.run_type === "long");
  expect(longs).toHaveLength(2);
  for (const run of longs) expect(run.distance_m).toBeLessThan(16_000);
  const lifts = after.lifts.filter((l) => l.on >= day(0));
  const kept = lifts.flatMap((l) => l.exercises.map((e) => e.exercise));
  expect(kept.filter((e) => BANNED.includes(e))).toEqual([]);
  expect(kept).toContain("dead_bug");
  expect(after).not.toEqual(before);
  // One rule row, applied with no Claude call, and nothing waits for approval.
  const rows = (await logRows(request)).filter((r) => !logged.has(r.id));
  expect(rows.map((r) => [r.trigger, r.status, r.tries])).toEqual([
    ["niggle", "applied", 0],
  ]);
});

test("raising the severity to 7 leaves no hard session and caps every run", async ({
  page,
  request,
}) => {
  const before = await activePlan(request);
  const dialog = await fromCard(
    page,
    "Update severity",
    "Update Left Achilles",
  );
  await dialog.getByLabel(/Severity/).fill("7");
  await expect(dialog.getByRole("list", { name: "Limits" })).toContainText(
    "Each run at most 45 min",
  );
  await dialog.getByRole("button", { name: "Save" }).click();

  await expect(dialog).toBeHidden();
  await expect(
    page.getByRole("region", { name: "Left Achilles niggle" }),
  ).toContainText("7 of 10");
  afterRaise = await activePlan(request);
  const runs = planned(afterRaise);
  expect(runs.filter((s) => HARD.includes(s.run_type))).toEqual([]);
  // Each run is at most the 45 min cap, which the long runs now reach.
  const cap = Math.max(...runs.map((s) => s.distance_m));
  const longs = runs.filter((s) => s.run_type === "long");
  for (const run of longs) expect(run.distance_m).toBe(cap);
  const oldLong = planned(before).find((s) => s.run_type === "long");
  expect(cap).toBeLessThan(oldLong?.distance_m ?? 0);
  // The flat threshold run of week 3 is an easy run at the cap now.
  expect(runs.filter((s) => s.distance_m === cap).length).toBeGreaterThan(2);
});

test("lowering the severity to 2 puts no session back", async ({
  page,
  request,
}) => {
  const dialog = await fromCard(
    page,
    "Update severity",
    "Update Left Achilles",
  );
  await dialog.getByLabel(/Severity/).fill("2");
  await expect(dialog.getByRole("list", { name: "Limits" })).toContainText(
    "Long run at most 75 min",
  );
  await dialog.getByRole("button", { name: "Save" }).click();

  await expect(dialog).toBeHidden();
  await expect(
    page.getByRole("region", { name: "Left Achilles niggle" }),
  ).toContainText("2 of 10");
  expect(await activePlan(request)).toEqual(afterRaise);
});

test("resolving lifts the limits: nothing comes back, and a hard session may go on a day it ruled", async ({
  page,
  request,
}) => {
  const dialog = await fromCard(page, "Mark resolved", "Resolve Left Achilles");
  await expect(dialog).toContainText(
    "New plan changes have no limit from this niggle.",
  );
  await dialog.getByRole("button", { name: "Mark resolved" }).click();

  await expect(dialog).toBeHidden();
  await expect(
    page.getByRole("region", { name: "Left Achilles niggle" }),
  ).toBeHidden();
  await expect(page.getByRole("region", { name: "History" })).toContainText(
    "Left Achilles, 2 of 10",
  );
  const niggles = (await (await request.get("/api/niggles")).json()) as {
    niggles: { resolved_on: string | null }[];
  };
  expect(niggles.niggles.map((n) => n.resolved_on)).toEqual([day(0)]);
  expect(await activePlan(request)).toEqual(afterRaise);

  // The off day goes: its threshold run comes back as it was, on a day that the niggle ruled,
  // and the runner moves it by hand to Thursday. While the niggle was open (at 2, after the
  // lower), the run would have come back flat, without its hill reps.
  const list = (await (await request.get("/api/disruptions")).json()) as {
    disruptions: { id: number }[];
  };
  const [off] = list.disruptions;
  expect(off).toBeDefined();
  const deleted = await request.delete(`/api/disruptions/${String(off?.id)}`);
  expect(deleted.ok()).toBe(true);
  const back = planned(await activePlan(request)).find(
    (s) => s.run_type === "threshold",
  );
  expect(back?.description).toBe("Hill reps");
  const on = new Date(`${back?.on ?? ""}T12:00:00`);
  on.setDate(on.getDate() + 1);
  const thursday = `${String(on.getFullYear())}-${String(on.getMonth() + 1).padStart(2, "0")}-${String(on.getDate()).padStart(2, "0")}`;
  const moved = await request.post(`/api/sessions/${String(back?.id)}/move`, {
    data: { from_on: back?.on, on: thursday },
  });
  expect(moved.status()).toBe(200);
  const now = planned(await activePlan(request)).find((s) => s.id === back?.id);
  expect([now?.on, now?.run_type]).toEqual([thursday, "threshold"]);
});

test("on a phone, the menu opens the niggle form", async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await open(page, "/", "Open menu");
  await page.getByRole("button", { name: "Open menu" }).click();
  await page.getByRole("button", { name: "Log a niggle" }).click();
  const dialog = page.getByRole("dialog", { name: "Log a niggle" });
  await expect(dialog.getByRole("list", { name: "Limits" })).toBeVisible();
  await dialog.getByRole("button", { name: "Cancel" }).click();
  await expect(dialog).toBeHidden();
});
