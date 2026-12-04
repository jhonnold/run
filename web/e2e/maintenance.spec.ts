import { expect, test } from "@playwright/test";
import type { Page } from "@playwright/test";

const METERS_PER_MILE = 1609.344;

interface PlanBody {
  starts_on: string;
  weekly_target_m: number | null;
}

interface PlansBody {
  active: PlanBody | null;
  pending: PlanBody | null;
}

/** The Plan or Today page of a maintenance plan: no goal, no weeks to go, no skeleton. */
async function expectNoEventParts(page: Page): Promise<void> {
  await expect(
    page.getByRole("heading", { level: 1, name: "Maintenance plan" }),
  ).toBeVisible();
  for (const text of ["Goal", "Predicted", "To go"]) {
    await expect(page.getByText(text, { exact: true })).toHaveCount(0);
  }
  await expect(page.getByText(/weeks? to go/i)).toHaveCount(0);
  await expect(page.getByRole("region", { name: /^Skeleton/ })).toHaveCount(0);
  await expect(page.getByRole("img", { name: /^Weekly miles/ })).toHaveCount(0);
}

// This server's proposer breaks the weekly volume target in week 4 on the first try of each
// maintenance build. The seed runs 18 miles a week, so a target of 20 is near in every week.
test("just keep training at 20 miles: the build tries twice, the Plan page shows 4 full weeks, and a new target in Settings makes a new plan to approve", async ({
  page,
  request,
}) => {
  // The seeded Park 5K sets the pace zones, and this gear gives the lifting sessions exercises.
  const logged = await request.post("/api/results", {
    data: { garmin_id: 1000 },
  });
  expect(logged.status()).toBe(201);
  const gym = await request.put("/api/settings/home-gym", {
    data: { gear: ["dumbbells", "kettlebell", "bench"], custom_gear: [] },
  });
  expect(gym.status()).toBe(200);

  await page.goto("/setup?step=7");
  await page.getByRole("button", { name: /^Just keep training/ }).click();
  const target = page.getByLabel("Weekly volume target (mi)");
  await expect(target).toHaveValue("18");
  await target.fill("20");
  await page.getByRole("button", { name: "Build my plan" }).click();

  const build = page.getByRole("dialog", { name: "New plan ready to review" });
  await expect(build).toBeVisible();
  const steps = build.getByRole("listitem");
  await expect(
    steps.filter({ hasText: "Try 1 failed" }).locator(".plan-error"),
  ).toHaveText([/^Week 4 is \d+% of its aim/]);
  await expect(steps.filter({ hasText: "Try 2 failed" })).toHaveCount(0);
  await expect(
    steps.filter({ hasText: "Claude drafted a proposal" }),
  ).toContainText("Try 2 of 3");
  await expect(steps.filter({ hasText: "Your approval" })).toContainText(
    /^Your approval4 weeks · \d+ mi · peak \d+ mi in week \d$/,
  );
  await build.getByRole("button", { name: "Review and approve" }).click();

  const banner = page.getByRole("region", { name: "New plan" });
  await expect(banner).toContainText(
    "New maintenance plan waiting for your approval",
  );
  await banner.getByRole("button", { name: "Approve" }).click();
  await expect(banner).toBeHidden();
  await expect(
    page.getByText("No event · rolls forward 4 weeks at a time"),
  ).toBeVisible();
  await expectNoEventParts(page);
  await expect(page.getByText("Weekly target").locator("..")).toContainText(
    "20 mi/week",
  );

  // 4 full weeks, each near the target, with one long run, one threshold run and two lifts.
  const detail = page.getByRole("region", { name: "Detail window" });
  await expect(detail).toContainText("4 weeks · all full sessions");
  const weeks = detail.getByRole("region");
  await expect(weeks).toHaveCount(4);
  for (const week of await weeks.all()) {
    const total = await week.locator(".zones__head .muted").textContent();
    const miles = Number.parseFloat(total ?? "");
    expect(miles).toBeGreaterThanOrEqual(0.9 * 18);
    expect(miles).toBeLessThanOrEqual(1.1 * 20);
    const tags = week.locator(".session__tag");
    await expect(tags.filter({ hasText: /^LONG$/ })).toHaveCount(1);
    await expect(tags.filter({ hasText: /^T$/ })).toHaveCount(1);
    await expect(tags.filter({ hasText: /^(I|R)$/ })).toHaveCount(0);
    await expect(tags.filter({ hasText: /^LIFT$/ })).toHaveCount(2);
  }
  const guardrails = page.getByRole("region", { name: "Guardrails" });
  await expect(guardrails).toContainText(
    "Weekly volume target90% of each week's aim to 110% of the target",
  );
  await expect(guardrails).not.toContainText("Taper");

  await page.goto("/");
  await expectNoEventParts(page);
  await expect(page.getByText(/ · Maintenance plan · /)).toBeVisible();

  // A new target in Settings rebuilds the weeks that have not started.
  const before = (await (await request.get("/api/plans")).json()) as PlansBody;
  await page.goto("/settings");
  const section = page.getByRole("region", { name: "Maintenance plan" });
  const field = section.getByLabel("Weekly volume target (mi)");
  const save = section.getByRole("button", { name: "Save target" });
  await expect(field).toHaveValue("20");
  await expect(save).toBeDisabled();
  await field.fill("22");
  await save.click();
  await expect(section.getByRole("status")).toContainText(
    "Saved. Claude rebuilds the weeks that have not started.",
  );
  await section.getByRole("link", { name: "Open the Plan page" }).click();

  await expect(banner).toContainText(
    "New maintenance plan waiting for your approval",
    { timeout: 15_000 },
  );
  await expect(page.getByText("Weekly target").locator("..")).toContainText(
    "22 mi/week",
  );
  const after = (await (await request.get("/api/plans")).json()) as PlansBody;
  expect(after.pending?.starts_on).toBe(before.active?.starts_on);
  expect(after.pending?.weekly_target_m).toBeCloseTo(22 * METERS_PER_MILE);
  await banner.getByRole("button", { name: "Approve" }).click();
  await expect(banner).toBeHidden();
  await expect(page.getByText("Weekly target").locator("..")).toContainText(
    "22 mi/week",
  );
  await expect(detail.getByRole("region")).toHaveCount(4);
});
