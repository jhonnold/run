import { expect, test } from "@playwright/test";
import type { APIRequestContext, Locator, Page } from "@playwright/test";

// `seed_hand.py` holds a maintenance plan from this Monday. Its week 2 is next week: intervals on
// Monday, a threshold run on Wednesday, an easy run on Thursday and a long run on Saturday; Friday
// is not a run day. Every background job is off, so only the runner's moves change the plan. The
// tests run in order: the drag test moves the easy run to Friday, and the last moves it back.
test.describe.configure({ mode: "serial" });

interface Session {
  id: number;
  on: string;
  run_type: string;
  description: string;
}

interface PlansBody {
  active: {
    starts_on: string;
    sessions: Session[];
    lifts: { id: number; on: string; state: string }[];
  };
}

interface Row {
  id: number;
  reason: string;
  trigger: string;
  status: string;
  kind: string | null;
  tries: number;
  trigger_on: string | null;
}

interface Log {
  adjustments: Row[];
  calls_7_days: number;
}

/** The ISO date `days` after the ISO date `on`. */
function after(on: string, days: number): string {
  const day = new Date(`${on}T00:00:00Z`);
  day.setUTCDate(day.getUTCDate() + days);
  return day.toISOString().slice(0, 10);
}

/** "Thu 12/10", as the detail window shows a day. */
function short(on: string): string {
  const day = new Date(`${on}T00:00:00Z`);
  const weekday = new Intl.DateTimeFormat("en-US", {
    weekday: "short",
    timeZone: "UTC",
  }).format(day);
  return `${weekday} ${String(day.getUTCMonth() + 1)}/${String(day.getUTCDate())}`;
}

async function plan(request: APIRequestContext): Promise<PlansBody> {
  return (await (await request.get("/api/plans")).json()) as PlansBody;
}

async function log(request: APIRequestContext): Promise<Log> {
  return (await (await request.get("/api/adjustments")).json()) as Log;
}

/** The day of the session of the run type in week 2, as `/api/plans` holds it. */
async function dayOf(
  request: APIRequestContext,
  runType: string,
): Promise<string> {
  const body = await plan(request);
  const week2 = after(body.active.starts_on, 7);
  const session = body.active.sessions.find(
    (s) => s.run_type === runType && s.on >= week2 && s.on < after(week2, 7),
  );
  return session?.on ?? "";
}

function week(page: Page, number: number): Locator {
  return page
    .getByRole("region", { name: "Detail window" })
    .getByRole("region", { name: `Week ${String(number)}` });
}

/** The session of week `number` that drags, by its name. */
function draggable(page: Page, number: number, name: string): Locator {
  return week(page, number).locator('[draggable="true"]', { hasText: name });
}

/** The day of week `number` with the index from Monday, a hidden rest day too. */
function dayItem(page: Page, number: number, index: number): Locator {
  return week(page, number).locator("li").nth(index);
}

/** Drag a session to a day. A rest day shows only once the drag has started. */
async function drag(page: Page, session: Locator, day: Locator): Promise<void> {
  await session.hover();
  await page.mouse.down();
  await page.mouse.move(10, 10, { steps: 5 });
  // Twice, so that the browser sends a dragover on the day.
  await day.hover();
  await day.hover();
  await page.mouse.up();
}

/**
 * Opens the Plan page and waits until nothing moves on it: the current fitness, which the page
 * reads after the plan, and the pace zones show, and then the web fonts that their text asks for
 * load. A font that swaps in reflows the sessions, so a drag that starts before it can press the
 * mouse on a session and release it where the day no longer is, and nothing drops.
 */
async function openPlan(page: Page): Promise<void> {
  await page.goto("/plan");
  await expect(
    page.getByRole("region", { name: "Add an event" }).getByText("Volume"),
  ).toBeVisible();
  await expect(
    page
      .getByRole("region", { name: "Pace zones" })
      .getByText("Calculated from"),
  ).toBeVisible();
  await page.evaluate(() => document.fonts.ready.then(() => undefined));
}

let monday2 = "";
let calls = 0;

test("a move that breaks a guardrail does not apply, and the page names the guardrail", async ({
  page,
  request,
}) => {
  monday2 = after((await plan(request)).active.starts_on, 7);
  calls = (await log(request)).calls_7_days;
  await openPlan(page);
  await expect(
    page.getByText("Open a session, or drag it inside its week"),
  ).toBeVisible();

  // Monday's intervals and a threshold run on Tuesday make two hard days in a row.
  await drag(page, draggable(page, 2, "Threshold run"), dayItem(page, 2, 1));

  await expect(
    page.getByRole("region", { name: "Detail window" }).getByRole("alert"),
  ).toContainText("The move breaks hard days in week 2");
  expect(await dayOf(request, "threshold")).toBe(after(monday2, 2));
  expect((await log(request)).adjustments).toEqual([]);
  await expect(dayItem(page, 2, 2)).toContainText("Threshold run");
});

test("the runner moves the session anyway, the log names the guardrail, and an undo puts it back", async ({
  page,
  request,
}) => {
  await openPlan(page);
  await drag(page, draggable(page, 2, "Threshold run"), dayItem(page, 2, 1));
  const tuesday = after(monday2, 1);
  await page
    .getByRole("button", { name: `Move to ${short(tuesday)} anyway` })
    .click();

  await expect(page.getByRole("status")).toHaveText(
    `Moved Threshold run to ${short(tuesday)}.`,
  );
  await expect(page.getByRole("alert")).toHaveCount(0);
  expect(await dayOf(request, "threshold")).toBe(tuesday);
  const [row] = (await log(request)).adjustments;
  expect(row?.reason).toContain(
    "You applied it although it breaks hard days in week 2.",
  );
  const undone = await request.post(`/api/adjustments/${String(row?.id)}/undo`);
  expect(undone.status()).toBe(200);
  expect(await dayOf(request, "threshold")).toBe(after(monday2, 2));
});

test("the runner drags Thursday's easy run to Friday, and the plan and the log show it with no Claude call", async ({
  page,
  request,
}) => {
  const thursday = after(monday2, 3);
  const friday = after(monday2, 4);
  await openPlan(page);

  await drag(page, draggable(page, 2, "Easy run"), dayItem(page, 2, 4));

  await expect(page.getByRole("status")).toHaveText(
    `Moved Easy run to ${short(friday)}.`,
  );
  await expect(dayItem(page, 2, 4)).toContainText("Easy run");
  await expect(dayItem(page, 2, 3)).not.toContainText("Easy run");
  expect(await dayOf(request, "easy")).toBe(friday);
  const body = await log(request);
  expect(body.adjustments[0]).toMatchObject({
    trigger: "hand_move",
    status: "applied",
    kind: "minor",
    tries: 0,
    trigger_on: thursday,
  });
  expect(body.calls_7_days).toBe(calls);

  await page.goto("/adjustments");
  const row = page
    .getByRole("region", { name: "Adjustment log" })
    .getByRole("row")
    .nth(1);
  await expect(row).toContainText("Your change");
  await expect(row).toContainText("MINOR");
  await expect(row).toContainText("Applied");
});

test("a session moves only to a day of its own week from today on", async ({
  page,
  request,
}) => {
  const friday = after(monday2, 4);
  await openPlan(page);

  // A drag offers the days of the session's week with no other run, as drop targets.
  const easy = draggable(page, 2, "Easy run");
  await easy.hover();
  await page.mouse.down();
  await page.mouse.move(10, 10, { steps: 5 });
  await expect(week(page, 2).locator(".detail-day--drop")).toHaveCount(3);
  await expect(page.locator(".detail-day--drop")).toHaveCount(3);
  await page.mouse.up();

  // The Move action offers them too.
  await week(page, 2)
    .getByRole("button", { name: `Move Easy run ${short(friday)}` })
    .click();
  const dialog = page.getByRole("dialog", { name: "Move Easy run" });
  // Monday, Wednesday and Saturday hold the other runs.
  const days = [1, 3, 6].map((index) => short(after(monday2, index)));
  await expect(dialog.locator("label")).toHaveText(
    days.map((day) => new RegExp(`^${day} · `)),
  );
  await page.keyboard.press("Escape");
  await expect(dialog).toHaveCount(0);

  // Week 1: the lift marked done is today; tomorrow's easy run moves to no day before today.
  const today = (await plan(request)).active.lifts[0]?.on ?? "";
  const tomorrow = after(today, 1);
  if (tomorrow === monday2) return;
  await week(page, 1)
    .getByRole("button", { name: `Move Easy run ${short(tomorrow)}` })
    .click();
  const later: string[] = [];
  for (let day = today; day < monday2; day = after(day, 1)) {
    if (day !== tomorrow) later.push(short(day));
  }
  await expect(
    page.getByRole("dialog", { name: "Move Easy run" }).locator("label"),
  ).toHaveText(later.map((day) => new RegExp(`^${day} · `)));
  await page.keyboard.press("Escape");
});

test("a completed session and a tune-up race offer no move", async ({
  page,
  request,
}) => {
  await page.goto("/plan");

  const done = week(page, 1).getByText("Done lift");
  await expect(done).toBeVisible();
  await expect(
    week(page, 1).locator("[draggable]", { hasText: "Done lift" }),
  ).toHaveCount(0);
  await expect(
    week(page, 1).getByRole("button", { name: /^Move Done lift/ }),
  ).toHaveCount(0);
  await expect(week(page, 3).getByText("Park 5K")).toBeVisible();
  await expect(
    week(page, 3).locator("[draggable]", { hasText: "Park 5K" }),
  ).toHaveCount(0);
  await expect(
    week(page, 3).getByRole("button", { name: /^Move Park 5K/ }),
  ).toHaveCount(0);

  // The API refuses them as well.
  const body = await plan(request);
  const race = body.active.sessions.find((s) => s.run_type === "race");
  const response = await request.post(
    `/api/sessions/${String(race?.id)}/move`,
    { data: { from_on: race?.on, on: after(race?.on ?? "", -1) } },
  );
  expect(response.status()).toBe(409);
});

test("on the phone, the runner moves the easy run back to Thursday with its Move action", async ({
  page,
  request,
}) => {
  const thursday = after(monday2, 3);
  const friday = after(monday2, 4);
  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto("/plan");
  await expect(
    page.getByText("Open a session, or drag it inside its week"),
  ).toBeHidden();

  await page
    .getByRole("button", { name: `Move Easy run ${short(friday)}` })
    .click();
  const dialog = page.getByRole("dialog", { name: "Move Easy run" });
  await dialog.getByLabel(new RegExp(`^${short(thursday)} · `)).check();
  await dialog.getByRole("button", { name: "Move", exact: true }).click();

  await expect(page.getByRole("status")).toHaveText(
    `Moved Easy run to ${short(thursday)}.`,
  );
  await expect(dialog).toHaveCount(0);
  expect(await dayOf(request, "easy")).toBe(thursday);
  const body = await log(request);
  expect(body.adjustments.slice(0, 2).map((a) => a.trigger)).toEqual([
    "hand_move",
    "hand_move",
  ]);
  expect(body.calls_7_days).toBe(calls);
});
