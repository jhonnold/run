import { expect, test } from "@playwright/test";
import type { APIRequestContext } from "@playwright/test";

// `seed_weekly.py event` holds an event plan that started the Monday before the reviewed week,
// with weeks 1 and 2 in its detail window. The weekly review at startup fills the 2 weeks after
// the reviewed week with the fake proposer, with no approval. The tests only read, in order.
test.describe.configure({ mode: "serial" });

interface ReviewRow {
  status: string;
  kind: string | null;
  trigger: string;
  trigger_on: string;
  tries: number;
}

interface ActivePlan {
  starts_on: string;
  detail_through: number;
  weeks: { number: number; starts_on: string }[];
  sessions: { on: string }[];
}

/** The log once the startup review has finished: one applied weekly review. */
async function reviewed(request: APIRequestContext): Promise<ReviewRow> {
  let rows: ReviewRow[] = [];
  await expect
    .poll(
      async () => {
        const body = (await (await request.get("/api/adjustments")).json()) as {
          adjustments: ReviewRow[];
        };
        // A tick near Sunday 20:00 may review a new week: keep the first review's week.
        const first = body.adjustments.at(-1)?.trigger_on;
        rows = body.adjustments.filter((row) => row.trigger_on === first);
        return rows.map((row) => [row.trigger, row.status]);
      },
      { timeout: 15_000 },
    )
    .toEqual([["weekly_review", "applied"]]);
  const [row] = rows;
  if (row === undefined) throw new Error("No weekly review.");
  return row;
}

async function activePlan(request: APIRequestContext): Promise<ActivePlan> {
  const body = (await (await request.get("/api/plans")).json()) as {
    active: ActivePlan;
  };
  return body.active;
}

/** The plan week of an ISO date. */
function weekOf(plan: ActivePlan, on: string): number {
  const days = (Date.parse(on) - Date.parse(plan.starts_on)) / 86_400_000;
  return Math.floor(days / 7) + 1;
}

test("the review moves the detail window to the 2 weeks after the reviewed week", async ({
  page,
  request,
}) => {
  const row = await reviewed(request);
  expect(row).toMatchObject({ kind: "minor", tries: 1 });
  const plan = await activePlan(request);
  const week = weekOf(plan, row.trigger_on);
  expect(plan.detail_through).toBe(week + 2);

  // The first week that entered had a skeleton row only; now it has full sessions.
  const entered = week + 1;
  await page.goto("/plan");
  const skeleton = page
    .getByRole("region", { name: "Skeleton by week" })
    .getByRole("row")
    .nth(entered);
  await expect(skeleton.getByRole("rowheader")).toHaveText(String(entered));
  await expect(skeleton).toContainText("Detail window");
  const sessions = page
    .getByRole("region", { name: "Detail window" })
    .getByRole("region", { name: `Week ${String(entered)}` })
    .locator(".session__tag");
  await expect(sessions.first()).toBeVisible();
  expect(await sessions.count()).toBeGreaterThan(0);
});

test("the log holds one applied weekly review, and the page the time of the next", async ({
  page,
  request,
}) => {
  await reviewed(request);

  await page.goto("/adjustments");
  const rows = page
    .getByRole("region", { name: "Adjustment log" })
    .getByRole("table")
    .getByRole("row");
  // The header row and the one review.
  await expect(rows).toHaveCount(2);
  for (const text of [
    "MINOR",
    "Weekly review",
    "Added the week of",
    "Applied",
  ]) {
    await expect(rows.nth(1)).toContainText(text);
  }
  const next = page.getByText(/^Next weekly review: /);
  await expect(next).toContainText("Next weekly review: Sun");
  await expect(next).toContainText("8:00 PM");
});
