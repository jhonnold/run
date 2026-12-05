import { expect, test } from "@playwright/test";
import type { Page } from "@playwright/test";

const METERS_PER_MILE = 1609.344;

interface PlanBody {
  kind: "event" | "maintenance";
  starts_on: string;
  weekly_target_m: number | null;
  baseline_weekly_m: number;
  weeks: { number: number; volume_m: number }[];
}

interface FitnessBody {
  weekly_distance_m: number;
  threshold_s_per_km: number;
  source: "runs" | "baseline";
}

/** The local date some days from today, as YYYY-MM-DD. */
function daysAhead(days: number): string {
  const day = new Date();
  day.setDate(day.getDate() + days);
  const month = String(day.getMonth() + 1).padStart(2, "0");
  const date = String(day.getDate()).padStart(2, "0");
  return `${String(day.getFullYear())}-${month}-${date}`;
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
test("just keep training at 20 miles: the build tries twice, the Plan page shows 4 full weeks, a new target in Settings makes a new plan to approve, and a 10K added during maintenance replaces it on approval", async ({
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
    page.getByText("No event · rolls forward one week at a time"),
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

  // Add a 10K in 10 weeks. The panel shows current fitness: the seed's last 4 full weeks hold
  // 29 km (18 mi) a week with a long run of 16 km (10 mi).
  const fitness = (await (
    await request.get("/api/fitness")
  ).json()) as FitnessBody;
  expect(fitness.source).toBe("runs");
  expect(fitness.weekly_distance_m).toBeCloseTo(29_000);
  const perMile = Math.round(
    (fitness.threshold_s_per_km * METERS_PER_MILE) / 1000,
  );
  const threshold = `${String(Math.floor(perMile / 60))}:${String(perMile % 60).padStart(2, "0")} /mi`;
  const offer = page.getByRole("region", { name: "Add an event" });
  await expect(offer).toContainText(
    `Volume18 mi/wkLong run10 miT pace${threshold}From your last 4 full weeks of runs.`,
  );
  await offer.getByRole("button", { name: "Add an event" }).click();
  const form = page.getByRole("dialog", { name: "Add an event" });
  await expect(form).toContainText(
    "The event plan starts from your current fitness (18 mi/week, long run 10 mi).",
  );
  await form.getByLabel("Name").fill("Fall 10K");
  await form.getByLabel("Distance").selectOption("10K");
  await form.getByLabel("Date").fill(daysAhead(10 * 7));
  await form.getByLabel("Goal time").fill("55:00");
  await form.getByRole("button", { name: "Build my plan" }).click();

  // This server's proposer breaks the long run share on the first try of each event build.
  await expect(build).toBeVisible();
  await expect(
    steps.filter({ hasText: "Try 1 failed" }).locator(".plan-error"),
  ).toHaveText([/The long run of week \d+ is \d+% of the week \(max 33%\)/]);
  await build.getByRole("button", { name: "Review and approve" }).click();

  // While the event plan waits, the maintenance plan stays active.
  await expect(banner).toContainText(
    "New event plan waiting for your approval",
  );
  await expect(
    page.getByRole("heading", { level: 1, name: "Fall 10K" }),
  ).toBeVisible();
  const waiting = (await (await request.get("/api/plans")).json()) as PlansBody;
  expect(waiting.active?.kind).toBe("maintenance");
  expect(waiting.pending?.kind).toBe("event");
  expect(waiting.pending?.baseline_weekly_m).toBeCloseTo(29_000);
  await banner.getByRole("button", { name: "Show the active plan" }).click();
  await expectNoEventParts(page);
  await expect(page.getByText("Weekly target").locator("..")).toContainText(
    "22 mi/week",
  );
  await page.goto("/");
  await expectNoEventParts(page);
  await expect(page.getByText(/ · Maintenance plan · /)).toBeVisible();
  await page.getByRole("link", { name: "Review the plan" }).click();

  // After approval only the event plan is active, and week 1 is near the recent weekly miles.
  await expect(
    page.getByRole("heading", { level: 1, name: "Fall 10K" }),
  ).toBeVisible();
  await banner.getByRole("button", { name: "Approve" }).click();
  await expect(banner).toBeHidden();
  await expect(
    page.getByText(/^Event plan · \d+ weeks · starts /),
  ).toBeVisible();
  await expect(
    page.getByRole("region", { name: "Skeleton by week" }),
  ).toBeVisible();
  await expect(
    page.getByRole("heading", { level: 1, name: "Maintenance plan" }),
  ).toHaveCount(0);
  const approved = (await (
    await request.get("/api/plans")
  ).json()) as PlansBody;
  expect(approved.active?.kind).toBe("event");
  expect(approved.pending).toBeNull();
  const first = approved.active?.weeks.find((week) => week.number === 1);
  expect(first?.volume_m).toBeGreaterThanOrEqual(0.75 * 29_000);
  expect(first?.volume_m).toBeLessThanOrEqual(1.1 * 29_000);
});

test("removing the Fall 10K asks first, then a maintenance plan from current fitness waits beside the event plan and replaces it on approval", async ({
  page,
  request,
}) => {
  async function plans(): Promise<PlansBody> {
    return (await (await request.get("/api/plans")).json()) as PlansBody;
  }
  const fitness = (await (
    await request.get("/api/fitness")
  ).json()) as FitnessBody;
  // The plan starts on the Monday after today, as the event plan did.
  const nextMonday = daysAhead(7 - ((new Date().getDay() + 6) % 7));

  await page.goto("/plan");
  await expect(
    page.getByRole("heading", { level: 1, name: "Fall 10K" }),
  ).toBeVisible();
  await page.getByRole("button", { name: "Edit event or goal" }).click();
  const form = page.getByRole("dialog", { name: "Edit event and goal" });
  await form.getByRole("button", { name: "Remove event" }).click();
  await expect(form).toContainText(
    "Remove Fall 10K? Claude builds a maintenance plan from your current fitness. It starts next Monday. Your event plan stays active until you approve the new plan.",
  );
  // The first test saved a target of 22 miles.
  await expect(form.getByLabel("Weekly volume target (mi)")).toHaveValue("22");
  await form.getByRole("button", { name: "Keep" }).click();
  await expect(form.getByLabel("Goal time")).toHaveValue("55:00");
  await form.getByRole("button", { name: "Remove event" }).click();
  await expect(form.getByLabel("Weekly volume target (mi)")).toHaveValue("22");
  await form.getByRole("button", { name: "Remove and rebuild" }).click();

  // This server's proposer breaks the weekly volume target on the first try.
  const build = page.getByRole("dialog", { name: "New plan ready to review" });
  await expect(build).toBeVisible();
  await expect(
    build
      .getByRole("listitem")
      .filter({ hasText: "Try 1 failed" })
      .locator(".plan-error"),
  ).toHaveText([/^Week 4 is \d+% of its aim/]);
  await build.getByRole("button", { name: "Review and approve" }).click();

  // AC1 and AC4: the event plan stays active while the maintenance plan waits.
  const banner = page.getByRole("region", { name: "New plan" });
  await expect(banner).toContainText(
    "New maintenance plan waiting for your approvalIt passed the guardrails. Your event plan stays active until you approve this one.",
  );
  const waiting = await plans();
  expect(waiting.active?.kind).toBe("event");
  expect(waiting.pending?.kind).toBe("maintenance");
  expect(waiting.pending?.weekly_target_m).toBeCloseTo(22 * METERS_PER_MILE);
  expect(waiting.pending?.baseline_weekly_m).toBeCloseTo(
    fitness.weekly_distance_m,
  );
  expect(waiting.pending?.starts_on).toBe(nextMonday);

  await banner.getByRole("button", { name: "Approve" }).click();
  await expect(banner).toBeHidden();
  await expectNoEventParts(page);
  await expect(page.getByText("Weekly target").locator("..")).toContainText(
    "22 mi/week",
  );
  await expect(
    page.getByRole("region", { name: "Detail window" }).getByRole("region"),
  ).toHaveCount(4);
  const approved = await plans();
  expect(approved.active?.kind).toBe("maintenance");
  expect(approved.active?.starts_on).toBe(nextMonday);
  expect(approved.pending).toBeNull();

  await page.goto("/");
  await expectNoEventParts(page);
  await expect(page.getByText(/ · Maintenance plan · /)).toBeVisible();
});
