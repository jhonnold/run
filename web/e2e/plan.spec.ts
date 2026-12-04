import { expect, test } from "@playwright/test";
import type { Locator } from "@playwright/test";

/** The local date some days from today, as YYYY-MM-DD. */
function daysAhead(days: number): string {
  const day = new Date();
  day.setDate(day.getDate() + days);
  const month = String(day.getMonth() + 1).padStart(2, "0");
  const date = String(day.getDate()).padStart(2, "0");
  return `${String(day.getFullYear())}-${month}-${date}`;
}

// The second test reads the plan that the first one approves.
test.describe.configure({ mode: "serial" });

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
  // With this gear, the fake proposer loads the goblet squat and the Romanian deadlift.
  const gym = await request.put("/api/settings/home-gym", {
    data: { gear: ["dumbbells", "kettlebell", "bench"], custom_gear: [] },
  });
  expect(gym.status()).toBe(200);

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
  await expect(
    form.getByRole("button", { name: "Build my plan" }),
  ).toBeEnabled();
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
    // The default weekly template lifts on Tuesday and Thursday.
    const lifts = week.getByRole("button", { name: /^LIFT/ });
    await expect(lifts).toHaveCount(2);
    for (const [index, day] of [
      [1, "Tue"],
      [3, "Thu"],
    ] as const) {
      const item = week.getByRole("listitem").nth(index);
      await expect(item).toContainText(day);
      const date = await item.locator(".label").first().textContent();
      await item.getByRole("button", { name: /^LIFT/ }).click();
      const card = page.getByRole("region", { name: "Lifting session" });
      await expect(card.getByText(/ · Lifting$/)).toHaveText(
        `${date ?? ""} · Lifting`,
      );
      const exercises = card.getByRole("listitem");
      await expect(exercises).toHaveCount(4);
      for (const row of await exercises.all()) {
        await expect(row).toContainText(/\d+ × \d+/);
      }
      await expect(exercises.filter({ hasText: /\d+ lb$/ })).toHaveCount(2);
    }
  }

  // Switch Tuesday's lift of week 1 to the gym: its exercises change, and Thursday's stay.
  const card = page.getByRole("region", { name: "Lifting session" });
  const exercises = card.getByRole("listitem");
  const firstWeek = detail.getByRole("region", { name: "Week 1" });
  const tuesday = firstWeek.getByRole("listitem").nth(1);
  const thursday = firstWeek.getByRole("listitem").nth(3);
  /** Show the lift of the day in the card, and wait for it. */
  async function pick(day: Locator): Promise<void> {
    const date = await day.locator(".label").first().textContent();
    await day.getByRole("button", { name: /^LIFT/ }).click();
    await expect(card.getByText(/ · Lifting$/)).toHaveText(
      `${date ?? ""} · Lifting`,
    );
  }
  await pick(thursday);
  const thursdayBefore = await exercises.allTextContents();
  await pick(tuesday);
  const tuesdayBefore = await exercises.allTextContents();
  const gymOnly = /Leg press|Back squat|Pallof press|Hanging knee raise/;
  await expect(card).not.toContainText(gymOnly);
  const equipment = card.getByLabel("Equipment");
  await expect(equipment).toHaveValue("home");

  await equipment.selectOption("Gym");
  await expect(card).toContainText(gymOnly);
  await expect(equipment).toHaveValue("gym");
  await expect(equipment).toBeEnabled();
  await expect(exercises).toHaveCount(4);
  await expect(exercises).not.toHaveText(tuesdayBefore);
  await expect(tuesday.getByRole("button", { name: /^LIFT/ })).toContainText(
    "· gym",
  );
  await pick(thursday);
  await expect(exercises).toHaveText(thursdayBefore);
  await expect(card.getByLabel("Equipment")).toHaveValue("home");

  // Back to the home gym: the gym-only exercises go.
  await pick(tuesday);
  await equipment.selectOption("Home gym");
  await expect(equipment).toHaveValue("home");
  await expect(equipment).toBeEnabled();
  await expect(exercises).toHaveCount(4);
  await expect(card).not.toContainText(gymOnly);
  await expect(
    tuesday.getByRole("button", { name: /^LIFT/ }),
  ).not.toContainText("· gym");

  // Mark Thursday's lift completed by hand, then undo the mark.
  await pick(thursday);
  await card.getByRole("button", { name: "Mark completed" }).click();
  const dialog = page.getByRole("dialog", { name: /^Mark .* completed$/ });
  await dialog.getByLabel("Duration (min)").fill("35");
  await dialog.getByRole("button", { name: "Mark completed" }).click();
  await expect(dialog).toBeHidden();
  await expect(card).toContainText("Completed · marked by you · 35 min");
  await expect(card.getByLabel("Equipment")).toBeDisabled();
  await expect(
    card.getByRole("button", { name: "Mark completed" }),
  ).toBeHidden();
  await expect(thursday.getByRole("button", { name: /^LIFT/ })).toContainText(
    "Done",
  );
  // The mark is stored.
  await page.reload();
  await pick(thursday);
  await expect(card).toContainText("Completed · marked by you · 35 min");

  await card.getByRole("button", { name: "Undo" }).click();
  await expect(
    card.getByRole("button", { name: "Mark completed" }),
  ).toBeVisible();
  await expect(card).not.toContainText("marked by you");
  await expect(
    thursday.getByRole("button", { name: /^LIFT/ }),
  ).not.toContainText("Done");

  const guardrails = page.getByRole("region", { name: "Guardrails" });
  await expect(guardrails).toContainText("Weekly increase limitmax +10%");
  await expect(guardrails).toContainText("Long run share of weekmax 33%");
  await expect(guardrails).toContainText(
    "Taper before the eventwk 14–16 · each ≤ 85%",
  );
  await expect(guardrails).toContainText(
    "Lifting exercisesthe session's equipment profile allows them",
  );
  await expect(guardrails).toContainText(
    "Lifting sessions on lifting daysat most 1 a day",
  );
});

interface PlansBody {
  active: { starts_on: string; sessions: { on: string }[] };
}

/** 9 AM local time on an ISO date. */
function morningOf(isoDate: string): Date {
  const [year = 0, month = 1, day = 1] = isoDate.split("-").map(Number);
  return new Date(year, month - 1, day, 9);
}

test("Today shows the approved plan's session, rest day and week total as the Plan page does", async ({
  page,
  request,
}) => {
  const plans = (await (await request.get("/api/plans")).json()) as PlansBody;
  const monday = plans.active.starts_on;
  const firstRun = plans.active.sessions.map((s) => s.on).sort()[0] ?? "";
  // The day of the week of the first run: 0 is Monday.
  const runDay = Math.round(
    (morningOf(firstRun).getTime() - morningOf(monday).getTime()) / 86_400_000,
  );

  await page.goto("/plan");
  const plannedWeek = page
    .getByRole("region", { name: "Detail window" })
    .getByRole("region", { name: "Week 1" });
  const total = await plannedWeek.locator(".zones__head .muted").textContent();
  const run = plannedWeek
    .getByRole("listitem")
    .nth(runDay)
    .locator(".session:not(.session--lift)")
    .first();
  const name = await run.locator("b").textContent();
  const detail = (await run.locator(".muted").textContent()) ?? "";
  const [, distance = "", range = ""] = /^(.+?) · \w+ (.+)$/.exec(detail) ?? [];
  expect(range).toMatch(/\/mi$/);

  // Monday of week 1 has no session in the default weekly template.
  await page.clock.setFixedTime(morningOf(monday));
  await page.goto("/");
  await expect(
    page.getByRole("region", { name: "Today's session" }),
  ).toContainText("Rest day");
  const week = page.getByRole("region", { name: "This week" });
  const days = week.getByRole("listitem");
  await expect(days).toHaveCount(7);
  await expect(days.first()).toHaveAttribute("aria-current", "date");
  await expect(days.first()).toContainText("Rest");
  await expect(week).toContainText(new RegExp(`\\d+\\.\\d / ${total ?? ""}`));

  await page.clock.setFixedTime(morningOf(firstRun));
  await page.goto("/");
  const session = page.getByRole("region", { name: "Today's session" });
  await expect(session).toContainText(distance);
  await expect(session).toContainText(range);
  const today = days.nth(runDay);
  await expect(today).toHaveAttribute("aria-current", "date");
  const item = today.locator(".session:not(.week-strip__lift)").first();
  await expect(item.locator("b")).toHaveText(name ?? "");
  await expect(item.locator(".muted")).toHaveText(detail);
});
