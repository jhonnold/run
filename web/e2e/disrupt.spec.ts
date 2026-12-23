import { expect, test } from "@playwright/test";
import type { APIRequestContext, Page } from "@playwright/test";

// `seed_disrupt.py` holds a maintenance plan whose week 3 (next week) has easy runs on Monday and
// Friday, lifts on Tuesday and Thursday, a threshold run on Wednesday and a long run on Saturday;
// week 4 is the same. The tests run in order on one disruption over week 3's Monday to Friday: add it
// (reduced), reject Claude's proposal for the weeks near it, switch it to off, and delete it. Then a
// disruption on week 3's Saturday takes the long run, which goes to Monday of week 4.
test.describe.configure({ mode: "serial" });

interface Session {
  id: number;
  on: string;
  run_type: string;
  distance_m: number;
  description: string;
  state: string;
  original: { run_type: string; distance_m: number } | null;
  carried_from: string | null;
}

interface Lift {
  id: number;
  on: string;
  state: string;
}

interface Active {
  starts_on: string;
  weeks: object[];
  sessions: Session[];
  lifts: Lift[];
}

interface Listed {
  id: number;
  mode: string;
  proposal: { id: number; status: string } | null;
}

const HARD = ["threshold", "interval", "repetition"];

async function activePlan(request: APIRequestContext): Promise<Active> {
  const body = (await (await request.get("/api/plans")).json()) as {
    active: Active;
  };
  return body.active;
}

async function disruptions(request: APIRequestContext): Promise<Listed[]> {
  const body = (await (await request.get("/api/disruptions")).json()) as {
    disruptions: Listed[];
  };
  return body.disruptions;
}

/** The newest proposal of the one disruption, once it is not running. */
async function settledProposal(
  request: APIRequestContext,
): Promise<{ id: number; status: string }> {
  const newest = async (): Promise<Listed["proposal"]> =>
    (await disruptions(request))[0]?.proposal ?? null;
  await expect
    .poll(async () => (await newest())?.status ?? "none", { timeout: 15_000 })
    .not.toMatch(/^(none|running)$/);
  const proposal = await newest();
  if (proposal === null) throw new Error("No proposal.");
  return proposal;
}

function addDays(on: string, days: number): string {
  return new Date(Date.parse(`${on}T00:00:00Z`) + days * 86_400_000)
    .toISOString()
    .slice(0, 10);
}

/** The runs and lifts of a plan from `from` to `to`, by date. */
function between(plan: Active, from: string, to: string): (Session | Lift)[] {
  return [...plan.sessions, ...plan.lifts]
    .filter((s) => s.on >= from && s.on <= to)
    .sort((a, b) => a.on.localeCompare(b.on));
}

async function fillDraft(
  page: Page,
  from: string,
  to: string,
  reason?: string,
): Promise<void> {
  const dialog = page.getByRole("dialog");
  await dialog.getByLabel("From").fill(from);
  await dialog.getByLabel("To").fill(to);
  if (reason !== undefined) await dialog.getByLabel("Reason").fill(reason);
}

let before: Active;
let monday: string;
let friday: string;
let reduced: (Session | Lift)[];
let firstProposal: number;

test("an end before the start does not save; a 5-day reduced disruption shows each change, then leaves no lift and no hard session in the range", async ({
  page,
  request,
}) => {
  before = await activePlan(request);
  monday = addDays(before.starts_on, 14);
  friday = addDays(monday, 4);
  const range = between(before, monday, friday);
  // The range holds a threshold run and two lifts to begin with.
  expect(
    range.filter((s) => "run_type" in s && HARD.includes(s.run_type)),
  ).toHaveLength(1);
  expect(range.filter((s) => !("run_type" in s))).toHaveLength(2);

  // AC3: the server refuses it too.
  const refused = await request.post("/api/disruptions", {
    data: { starts_on: monday, ends_on: addDays(monday, -1), reason: "Travel" },
  });
  expect(refused.status()).toBe(422);
  expect(await refused.json()).toEqual({
    detail: "The end date is before the start date.",
  });

  await page.goto("/disruptions");
  await page.getByRole("button", { name: "Add disruption" }).click();
  const dialog = page.getByRole("dialog", { name: "Add a disruption" });
  await fillDraft(page, monday, addDays(monday, -1), "Travel");
  await expect(dialog.getByRole("alert")).toHaveText(
    "The end date is before the start date.",
  );
  const save = dialog.getByRole("button", { name: "Add disruption" });
  await expect(save).toBeDisabled();
  expect(await disruptions(request)).toEqual([]);

  const previewed = page.waitForResponse("**/api/disruptions/preview");
  await dialog.getByLabel("To").fill(friday);
  const preview = (await (await previewed).json()) as {
    changes: { before: { id: number } }[];
    kept: object[];
  };
  // The preview lists every change: both lifts and the threshold run at least.
  const changed = preview.changes.map((c) => c.before.id);
  for (const s of range.filter(
    (s) => !("run_type" in s) || HARD.includes(s.run_type),
  )) {
    expect(changed).toContain(s.id);
  }
  await expect(
    dialog.getByRole("list", { name: "Session changes" }).getByRole("listitem"),
  ).toHaveCount(preview.changes.length + preview.kept.length);
  await expect(dialog).toContainText("Lifting → Skipped");
  await expect(dialog).toContainText(
    "Hill reps 8.0 km → Short and easy for the disruption",
  );
  await save.click();

  const card = page.getByRole("region", { name: "Upcoming disruption" });
  await expect(card).toContainText("Upcoming · Reduced");
  await expect(card).toContainText("Travel");
  await expect(card).toContainText("5 days");
  await expect(card).toContainText("Lost: Threshold run 8.0 km on Wed");

  // AC1, through the API: no planned lift and no hard session in the range.
  const after = await activePlan(request);
  reduced = between(after, monday, friday);
  expect(reduced).toHaveLength(range.length);
  for (const s of reduced) {
    if ("run_type" in s) {
      expect(HARD).not.toContain(s.run_type);
      const was = range.find((r) => r.id === s.id) as Session;
      expect(s.distance_m).toBeLessThanOrEqual(was.distance_m);
    } else {
      expect(s.state).toBe("skipped");
    }
  }
  const saturday = after.sessions.find((s) => s.on === addDays(monday, 5));
  expect(saturday).toMatchObject({ run_type: "long", distance_m: 16_000 });

  // The Plan page shows the short, easy runs.
  await page.goto("/plan");
  const week = page.getByRole("region", { name: "Week 3" });
  await expect(week).toContainText("Short and easy for the disruption");
  await expect(week).not.toContainText("Hill reps");
  // The details of the short run say what it was.
  await week
    .getByRole("button", { name: /Short and easy for the disruption Wed/ })
    .click();
  await expect(
    page.getByRole("region", { name: "Was: Threshold run 8.0 km" }),
  ).toContainText("Hill reps");
});

test("Claude's proposal for the weeks near it waits; a reject keeps the rule changes in the range", async ({
  page,
  request,
}) => {
  const proposal = await settledProposal(request);
  expect(proposal.status).toBe("waiting");
  firstProposal = proposal.id;

  await page.goto("/disruptions");
  await expect(
    page.getByRole("link", { name: "waiting for your approval" }),
  ).toBeVisible();
  await page.goto("/adjustments");
  const card = page.getByRole("region", {
    name: "Adjustment waiting for approval",
  });
  await expect(card).toContainText("Disruption added:");
  await expect(card).toContainText("Travel (reduced)");
  await card.getByRole("button", { name: "Reject" }).click();
  const dialog = page.getByRole("dialog", { name: "Reject this change?" });
  await expect(dialog).toContainText("The rule changes in the range stay.");
  await dialog.getByRole("button", { name: "Reject" }).click();
  await expect(card).toHaveCount(0);

  // AC4: the proposal is rejected, and the range is as the rules left it.
  expect((await settledProposal(request)).status).toBe("rejected");
  const after = await activePlan(request);
  expect(between(after, monday, friday)).toEqual(reduced);
  const saturday = after.sessions.find((s) => s.on === addDays(monday, 12));
  expect(saturday).toMatchObject({ run_type: "long", distance_m: 16_000 });
});

test("switched to off, no session is left in the range: each one is skipped, as it was", async ({
  page,
  request,
}) => {
  await page.goto("/disruptions");
  const card = page.getByRole("region", { name: "Upcoming disruption" });
  await card.getByRole("button", { name: "Edit" }).click();
  const dialog = page.getByRole("dialog", { name: "Edit the disruption" });
  await dialog.getByRole("radio", { name: /Off/ }).check();
  const save = dialog.getByRole("button", { name: "Save" });
  await expect(save).toBeEnabled();
  await save.click();
  await expect(card).toContainText("Upcoming · Off");

  // AC2: every run and lift of the range is skipped, with its content as before the disruption.
  const range = between(before, monday, friday);
  const off = between(await activePlan(request), monday, friday);
  expect(off).toEqual(range.map((s) => ({ ...s, state: "skipped" })));
  // The new revision starts a new proposal, which waits.
  const proposal = await settledProposal(request);
  expect(proposal).toMatchObject({ status: "waiting" });
  expect(proposal.id).not.toBe(firstProposal);
});

test("deleted before it starts, the sessions come back exactly as they were", async ({
  page,
  request,
}) => {
  const { id: second } = await settledProposal(request);
  await page.goto("/disruptions");
  const card = page.getByRole("region", { name: "Upcoming disruption" });
  await card.getByRole("button", { name: "Delete" }).click();
  await page
    .getByRole("dialog", { name: "Delete this disruption?" })
    .getByRole("button", { name: "Delete" })
    .click();
  await expect(
    page.getByText(/^Deleted: \d+ sessions came back/),
  ).toBeVisible();

  // AC5: the plan equals the plan before the disruption.
  expect(await disruptions(request)).toEqual([]);
  const after = await activePlan(request);
  expect(after.sessions).toEqual(before.sessions);
  expect(after.lifts).toEqual(before.lifts);
  expect(after.weeks).toEqual(before.weeks);
  const ended = (await (
    await request.get(`/api/adjustments/${String(second)}`)
  ).json()) as { status: string };
  expect(ended.status).toBe("failed");
  // The two proposals made one call each to the fake Claude.
  const log = (await (await request.get("/api/adjustments")).json()) as {
    calls_7_days: number;
  };
  expect(log.calls_7_days).toBe(2);
});

/** Carry the long run of the disruption to Monday of week 4, on the Disruptions page. */
async function carryLongRun(page: Page): Promise<void> {
  await page.goto("/disruptions");
  await page.getByRole("button", { name: "Carry a run over" }).click();
  const dialog = page.getByRole("dialog", { name: "Carry a run over" });
  await expect(
    dialog.getByRole("radio", { name: /Long run 16.0 km/ }),
  ).toBeChecked();
  // Monday is the one easy run of the 3 days after.
  await expect(dialog.getByRole("radio", { name: /^Mon/ })).toBeChecked();
  await expect(dialog).toContainText("Easy run 5.0 km → Long run 16.0 km");
  await expect(dialog).toContainText(": 35.0 → 46.0 km");
  await expect(
    dialog.getByRole("list", { name: "Warnings" }).getByRole("listitem"),
  ).toHaveCount(2);
  await dialog.getByRole("button", { name: "Carry over" }).click();
  await expect(page.getByText(/^Carried over: Long run 16.0 km/)).toBeVisible();
}

/** Undo the newest change by hand in the adjustment log. */
async function undoCarry(page: Page): Promise<void> {
  await page.goto("/adjustments");
  await page
    .getByRole("button", { name: /^Undo Your change/ })
    .first()
    .click();
  await page.getByRole("dialog").getByRole("button", { name: /Undo/ }).click();
  await expect(page.getByRole("dialog")).toHaveCount(0);
}

test("a long run that a disruption takes goes to Monday of the next week, says where it comes from, and an undo brings the easy run back", async ({
  page,
  request,
}) => {
  const saturday = addDays(monday, 5);
  const next = addDays(monday, 7);
  const added = await request.post("/api/disruptions", {
    data: { starts_on: saturday, ends_on: saturday, reason: "Wedding" },
  });
  expect(added.status()).toBe(201);
  const ruled = await activePlan(request);

  await carryLongRun(page);

  const carried = (await activePlan(request)).sessions;
  const was = ruled.sessions.find((s) => s.on === next);
  expect(carried.find((s) => s.on === next)).toMatchObject({
    id: was?.id,
    run_type: "long",
    distance_m: 16_000,
    carried_from: saturday,
  });
  expect(carried.filter((s) => s.on !== next)).toEqual(
    ruled.sessions.filter((s) => s.on !== next),
  );
  await page.goto("/plan");
  await page
    .getByRole("region", { name: "Week 4" })
    .getByRole("button", { name: /^Long run Mon/ })
    .click();
  await expect(page.getByRole("dialog")).toContainText("Carried from Sat");

  await undoCarry(page);
  expect((await activePlan(request)).sessions).toEqual(ruled.sessions);
});

test("on a phone, the runner carries the long run and undoes it too, and a delete of the disruption ends a carry", async ({
  page,
  request,
}) => {
  await page.setViewportSize({ width: 390, height: 844 });

  const ruled = await activePlan(request);
  await carryLongRun(page);
  await undoCarry(page);
  expect((await activePlan(request)).sessions).toEqual(ruled.sessions);
  await carryLongRun(page);

  const card = page.getByRole("region", { name: "Upcoming disruption" });
  await card.getByRole("button", { name: "Delete" }).click();
  const dialog = page.getByRole("dialog", { name: "Delete this disruption?" });
  await expect(dialog).toContainText("its easy run comes back");
  await dialog.getByRole("button", { name: "Delete" }).click();
  await expect(page.getByText(/^Deleted: /)).toBeVisible();
  expect((await activePlan(request)).sessions).toEqual(before.sessions);
});

test("on a phone, the menu opens the disruption dialog", async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto("/");
  await page.getByRole("button", { name: "Open menu" }).click();
  await page.getByRole("button", { name: "Add a disruption" }).click();
  await expect(
    page.getByRole("dialog", { name: "Add a disruption" }),
  ).toBeVisible();
});
