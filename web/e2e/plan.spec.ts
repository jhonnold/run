import { expect, test } from "@playwright/test";

/** The local date some days from today, as YYYY-MM-DD. */
function daysAhead(days: number): string {
  const day = new Date();
  day.setDate(day.getDate() + days);
  const month = String(day.getMonth() + 1).padStart(2, "0");
  const date = String(day.getDate()).padStart(2, "0");
  return `${String(day.getFullYear())}-${month}-${date}`;
}

// This server's proposer breaks the long run share on the first try of each build.
test("a half marathon 16 weeks away with a goal that is much too fast: the runner keeps it, the build tries twice, and the approved plan shows", async ({
  page,
  request,
}) => {
  // The seeded Park 5K sets the pace zones.
  const logged = await request.post("/api/results", {
    data: { garmin_id: 1000 },
  });
  expect(logged.status()).toBe(201);

  await page.goto("/plan");
  await page.getByRole("button", { name: "Add an event" }).click();
  const form = page.getByRole("dialog", { name: "Add an event" });
  await form.getByLabel("Name").fill("Spring Half");
  await form.getByLabel("Distance").selectOption("Half marathon");
  await form.getByLabel("Date").fill(daysAhead(16 * 7));
  // A 5K in 20:00 and a longest run of 16 km predict a half marathon in 1:29:59–1:33:40.
  const goal = form.getByLabel("Goal time");
  await goal.fill("1:20:00");
  const warning = form.getByRole("alert");
  await expect(warning).toContainText("This goal looks unrealistic");
  await expect(warning).toContainText("the predicted range is 1:29:59–1:33:40");
  await expect(
    form.getByRole("button", { name: "Build my plan" }),
  ).toBeDisabled();
  await goal.fill("1:39:00");
  await expect(warning).toBeHidden();
  await goal.fill("1:20:00");
  await warning
    .getByRole("button", { name: "Keep 1:20:00 and continue" })
    .click();

  const build = page.getByRole("dialog", { name: "New plan ready to review" });
  await expect(build).toBeVisible();
  const steps = build.getByRole("listitem");
  const first = steps.filter({ hasText: "Try 1 failed" });
  await expect(first.locator(".plan-error")).toHaveText([
    /The long run of week \d+ is \d+% of the week \(max 33%\)/,
  ]);
  await expect(steps.filter({ hasText: "Try 2 failed" })).toHaveCount(0);
  await expect(
    steps.filter({ hasText: "Claude drafted a proposal" }),
  ).toContainText("Try 2 of 3");
  await expect(steps.filter({ hasText: "Your approval" })).toContainText(
    /^Your approval16 weeks · \d+ mi · peak \d+ mi in week \d+$/,
  );
  await build.getByRole("button", { name: "Review and approve" }).click();

  const banner = page.getByRole("region", { name: "New plan" });
  await expect(banner).toContainText("New plan waiting for your approval");
  await banner.getByRole("button", { name: "Approve" }).click();
  await expect(banner).toBeHidden();
  await expect(
    page.getByText(/^Event plan · 16 weeks · starts /),
  ).toBeVisible();
  await expect(
    page.getByRole("heading", { level: 1, name: "Spring Half" }),
  ).toBeVisible();
  await expect(page.getByText("Predicted").locator("..")).toContainText(
    "1:29:59–1:33:40",
  );

  const skeleton = page.getByRole("region", { name: "Skeleton by week" });
  await expect(skeleton.getByRole("row")).toHaveCount(17);

  const detail = page.getByRole("region", { name: "Detail window" });
  const weeks = detail.getByRole("region");
  await expect(weeks).toHaveCount(2);
  for (const week of await weeks.all()) {
    await expect(week.locator(".session").first()).toBeVisible();
    // Monday is not a run day in the default weekly template.
    const monday = week.getByRole("listitem").first();
    await expect(monday).toContainText("Mon");
    await expect(monday.locator(".session")).toHaveCount(0);
  }

  const guardrails = page.getByRole("region", { name: "Guardrails" });
  await expect(guardrails).toContainText("Weekly increase limitmax +10%");
  await expect(guardrails).toContainText("Long run share of weekmax 33%");
  await expect(guardrails).toContainText(
    "Taper before the eventwk 14–16 · each ≤ 85%",
  );
});
