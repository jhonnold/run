import { expect, test } from "@playwright/test";

// `seed_weekly.py maintenance` holds a maintenance plan that started the Monday before the
// reviewed week. The weekly review at startup drops week 1 and copies the last week forward, with
// no call to Claude, so the plan still shows 4 weeks. The test only reads.

interface ReviewRow {
  status: string;
  trigger: string;
  trigger_on: string;
  tries: number;
}

interface ActivePlan {
  kind: string;
  starts_on: string;
  weeks: { number: number; starts_on: string }[];
  sessions: { on: string }[];
}

test("the review drops the week that passed and adds one, with no call to Claude", async ({
  page,
  request,
}) => {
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
  expect(row.tries).toBe(0);

  // The plan now starts on the Monday of the reviewed week, and holds 4 weeks with sessions.
  const monday = new Date(Date.parse(row.trigger_on) - 6 * 86_400_000)
    .toISOString()
    .slice(0, 10);
  const plans = (await (await request.get("/api/plans")).json()) as {
    active: ActivePlan;
  };
  const plan = plans.active;
  expect(plan.kind).toBe("maintenance");
  expect(plan.starts_on).toBe(monday);
  expect(plan.weeks.map((week) => week.number)).toEqual([1, 2, 3, 4]);
  const week4 = plan.weeks[3]?.starts_on ?? "";
  expect(plan.sessions.some((s) => s.on >= week4)).toBe(true);

  await page.goto("/plan");
  const detail = page.getByRole("region", { name: "Detail window" });
  await expect(detail).toContainText("4 weeks · all full sessions");
  await expect(detail.getByRole("region")).toHaveCount(4);

  await page.goto("/adjustments");
  await expect(page.getByText("Claude calls this week: 0")).toBeVisible();
  await expect(
    page.getByRole("region", { name: "Adjustment log" }).getByRole("row"),
  ).toHaveCount(2);
});
