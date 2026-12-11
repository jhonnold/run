import { expect, test } from "@playwright/test";
import type { APIRequestContext, Page } from "@playwright/test";

// `seed_major.py` holds a maintenance plan. The first test asks for less load, and the fake
// proposer cuts the next long run, week 3's Saturday, by a tenth: a major proposal that waits.
// The tests run in order: the second approves, and the third undoes the approved adjustment from
// the log.
test.describe.configure({ mode: "serial" });

interface Change {
  before: { id: number; on: string; distance_m: number };
  after: { id: number; on: string; distance_m: number };
}

interface Row {
  id: number;
  status: string;
  kind: string | null;
  trigger: string;
  changes: Change[];
  weeks: { number: number; volume_before_m: number; volume_after_m: number }[];
  rules: string[];
}

interface Session {
  id: number;
  on: string;
  run_type: string;
  distance_m: number;
}

interface PlansBody {
  active: {
    starts_on: string;
    weeks: { number: number; volume_m: number; long_run_m: number }[];
    sessions: Session[];
  };
}

/** "Sat Dec 12", as the app shows a date. */
function day(on: string): string {
  return new Intl.DateTimeFormat("en-US", {
    weekday: "short",
    month: "short",
    day: "numeric",
    timeZone: "UTC",
  })
    .format(new Date(`${on}T00:00:00Z`))
    .replace(",", "");
}

/** The one proposal that waits, once the request has made it. */
async function waitingRow(request: APIRequestContext): Promise<Row> {
  let rows: Row[] = [];
  await expect
    .poll(
      async () => {
        const body = (await (
          await request.get("/api/adjustments/waiting")
        ).json()) as { adjustments: Row[] };
        rows = body.adjustments;
        return rows.length;
      },
      { timeout: 15_000 },
    )
    .toBe(1);
  const [row] = rows;
  if (row === undefined) throw new Error("No waiting proposal.");
  return row;
}

async function activePlan(request: APIRequestContext): Promise<PlansBody> {
  return (await (await request.get("/api/plans")).json()) as PlansBody;
}

function card(page: Page) {
  return page.getByRole("region", { name: "Adjustment waiting for approval" });
}

let plan: PlansBody;
let row: Row;

test("a request for less load gives a major proposal that waits and leaves the plan as it was", async ({
  page,
  request,
}) => {
  const asked = await request.post("/api/adjustments/requests", {
    data: { text: "less load please" },
  });
  expect(asked.ok()).toBe(true);
  row = await waitingRow(request);
  expect(row).toMatchObject({
    status: "waiting",
    kind: "major",
    trigger: "request",
    rules: ["volume", "long_run"],
  });
  expect(row.changes).toHaveLength(1);
  const [change] = row.changes;
  expect(change?.before.distance_m).toBe(16_000);
  expect(change?.after.distance_m).toBeCloseTo(14_400);
  expect(row.weeks).toMatchObject([
    { number: 3, volume_before_m: 29_000, volume_after_m: 27_400 },
  ]);
  // The plan still holds the long run as it was, on week 3's Saturday.
  plan = await activePlan(request);
  const days = (on: string): number =>
    (Date.parse(`${on}T00:00:00Z`) -
      Date.parse(`${plan.active.starts_on}T00:00:00Z`)) /
    86_400_000;
  expect(change?.after.on).toBe(change?.before.on);
  expect(days(change?.before.on ?? "")).toBe(2 * 7 + 5);
  const long = plan.active.sessions.find((s) => s.id === change?.before.id);
  expect(long).toMatchObject({ run_type: "long", distance_m: 16_000 });

  await page.goto("/");
  await expect(card(page)).toContainText("Your request");
  await expect(card(page)).toContainText("Long run · 9.9 → 8.9 mi");
  await expect(card(page)).toContainText("Week 3 · 18.0 → 17.0 mi");
  await expect(
    page
      .getByRole("navigation", { name: "Main" })
      .getByRole("link", { name: /^Adjustments\W+1 waiting for approval$/ }),
  ).toBeVisible();
});

test("the runner reads the changes and approves, and the plan changes", async ({
  page,
  request,
}) => {
  const [change] = row.changes;
  const saturday = change?.before.on ?? "";

  await page.goto("/adjustments");
  await expect(
    card(page).getByRole("list", { name: "Changed sessions" }),
  ).toHaveText(`${day(saturday)} Long run 9.9 → 8.9 mi`);
  await card(page).getByRole("button", { name: "Approve" }).click();
  const dialog = page.getByRole("dialog", {
    name: "Approve and apply this change?",
  });
  await expect(dialog).toContainText("Long run · 9.9 → 8.9 mi");
  await dialog.getByRole("button", { name: "Approve and apply" }).click();

  await expect(
    page.getByText("Approved: the plan has the changes."),
  ).toBeVisible();
  await expect(card(page)).toHaveCount(0);
  await expect(
    page
      .getByRole("navigation", { name: "Main" })
      .getByRole("link", { name: "Adjustments", exact: true }),
  ).toBeVisible();
  const logRow = page
    .getByRole("region", { name: "Adjustment log" })
    .getByRole("row", { name: /Your request/ });
  await expect(logRow).toContainText("MAJOR");
  await expect(logRow).toContainText("Approved");

  // Only the long run and its week changed.
  const after = await activePlan(request);
  const id = change?.before.id;
  expect(after.active.sessions.filter((s) => s.id !== id)).toEqual(
    plan.active.sessions.filter((s) => s.id !== id),
  );
  const long = after.active.sessions.find((s) => s.id === id);
  expect(long?.distance_m).toBeCloseTo(14_400);
  const week3 = after.active.weeks.find((w) => w.number === 3);
  expect(week3?.volume_m).toBeCloseTo(27_400);
  expect(week3?.long_run_m).toBeCloseTo(14_400);
  expect(after.active.weeks.filter((w) => w.number !== 3)).toEqual(
    plan.active.weeks.filter((w) => w.number !== 3),
  );

  await page.goto("/plan");
  const week = page
    .getByRole("region", { name: "Detail window" })
    .getByRole("region", { name: "Week 3" });
  await expect(week).toContainText("17.0 mi");
  await expect(week.getByRole("listitem").nth(5)).toContainText(
    "Long run8.9 mi",
  );
});

test("the runner undoes the approved adjustment from the log, and the plan is as it was", async ({
  page,
  request,
}) => {
  await page.goto("/adjustments");
  const log = page.getByRole("region", { name: "Adjustment log" });
  await log.getByRole("button", { name: /^Undo Your request/ }).click();
  const dialog = page.getByRole("dialog", { name: "Undo this adjustment?" });
  await expect(dialog).toContainText("Long run · 8.9 → 9.9 mi");
  await expect(dialog).toContainText("Week 3 · 17.0 → 18.0 mi");
  await dialog.getByRole("button", { name: "Undo", exact: true }).click();

  await expect(
    page.getByText("Undone: the sessions are back as they were."),
  ).toBeVisible();
  await expect(dialog).toHaveCount(0);
  // The undo is its own row on top, and the approved row is undone, with no Undo button.
  const rows = log.getByRole("row");
  await expect(rows.nth(1)).toContainText("Undo · Your request");
  await expect(rows.nth(1)).toContainText("Applied");
  await expect(rows.nth(2)).toContainText("Your request");
  await expect(rows.nth(2)).toContainText("Undone");
  await expect(log.getByRole("button", { name: /^Undo/ })).toHaveCount(0);
  const body = (await (await request.get("/api/adjustments")).json()) as {
    adjustments: (Row & { undoes_id: number | null; undoable: boolean })[];
  };
  expect(
    body.adjustments.map((a) => [a.undoes_id, a.status, a.undoable]),
  ).toEqual([
    [row.id, "applied", false],
    [null, "undone", false],
  ]);

  // Every session and week is back as it was before the approval.
  const after = await activePlan(request);
  expect(after.active.sessions).toEqual(plan.active.sessions);
  expect(after.active.weeks).toEqual(plan.active.weeks);

  await page.goto("/plan");
  const week = page
    .getByRole("region", { name: "Detail window" })
    .getByRole("region", { name: "Week 3" });
  await expect(week).toContainText("18.0 mi");
  await expect(week.getByRole("listitem").nth(5)).toContainText(
    "Long run9.9 mi",
  );
});
