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

interface Session {
  on: string;
  run_type: string;
  distance_m: number;
}

interface EventPlanBody {
  active: { starts_on: string; event: { run_on: string }; sessions: Session[] };
  pending: unknown;
}

/** The ISO date some days after an ISO date. */
function addDays(isoDate: string, days: number): string {
  const day = morningOf(isoDate);
  day.setDate(day.getDate() + days);
  const month = String(day.getMonth() + 1).padStart(2, "0");
  const date = String(day.getDate()).padStart(2, "0");
  return `${String(day.getFullYear())}-${month}-${date}`;
}

/** The number of the plan week that holds an ISO date, from 1. */
function weekOf(startsOn: string, isoDate: string): number {
  const days = Math.round(
    (morningOf(isoDate).getTime() - morningOf(startsOn).getTime()) / 86_400_000,
  );
  return Math.floor(days / 7) + 1;
}

test("tune-up races: the runner adds two, each stays as a fixed session through the next change, and removes one", async ({
  page,
  request,
}) => {
  async function sessions(): Promise<EventPlanBody["active"]> {
    const body = (await (
      await request.get("/api/plans")
    ).json()) as EventPlanBody;
    expect(body.pending).toBeNull();
    return body.active;
  }
  const on = (all: Session[], day: string) => all.filter((s) => s.on === day);
  const plan = await sessions();
  const startsOn = plan.starts_on;
  // The demo: a 10K four weeks before the goal event.
  const tenK = addDays(plan.event.run_on, -28);
  const tenKWeek = weekOf(startsOn, tenK);
  expect(tenKWeek).toBe(12);
  // A 5K on the day after the threshold run of week 2.
  const threshold = plan.sessions.find(
    (s) => s.run_type === "threshold" && weekOf(startsOn, s.on) === 2,
  );
  expect(threshold).toBeDefined();
  const dayBefore = threshold?.on ?? "";
  const fiveK = addDays(dayBefore, 1);
  expect(weekOf(startsOn, fiveK)).toBe(2);
  expect(on(plan.sessions, fiveK).map((s) => s.run_type)).not.toContain("race");

  const skeleton = page.getByRole("region", { name: "Skeleton by week" });
  const tenKRow = skeleton.getByRole("row").nth(tenKWeek);
  const card = page.getByRole("region", { name: "Tune-up races" });

  /** Add a tune-up race on the Plan page, then approve the new plan. */
  async function add(name: string, distance: string, date: string) {
    await page.goto("/plan");
    await page.getByRole("button", { name: "Add tune-up race" }).click();
    const form = page.getByRole("dialog", { name: "Add a tune-up race" });
    await expect(form.getByLabel("Goal time")).toHaveCount(0);
    await form.getByLabel("Name").fill(name);
    await form.getByLabel("Distance").selectOption(distance);
    await form.getByLabel("Date").fill(date);
    await form.getByRole("button", { name: "Save and rebuild" }).click();
    await approve();
  }

  /** Approve the new plan of the rebuild from its build dialog. */
  async function approve() {
    const build = page.getByRole("dialog", {
      name: "New plan ready to review",
    });
    await build.getByRole("button", { name: "Review and approve" }).click();
    const banner = page.getByRole("region", { name: "New plan" });
    await expect(banner).toContainText(
      "New event plan waiting for your approval",
    );
    await banner.getByRole("button", { name: "Approve" }).click();
    await expect(banner).toBeHidden();
  }

  await page.goto("/plan");
  await expect(card).toContainText("No tune-up races.");
  await expect(tenKRow).toHaveText(new RegExp(`^${String(tenKWeek)}Mon `));
  await expect(tenKRow).not.toContainText("10K");

  // AC1: the tune-up race shows on its date as a fixed session.
  await add("City 10K", "10K", tenK);
  await expect(tenKRow).toContainText(/ · 10K [A-Z][a-z]{2} \d+/);
  await expect(card.getByRole("listitem")).toHaveText([
    /^City 10K · 10K · \w{3} \w{3} \d+ · fixed session/,
  ]);
  let active = await sessions();
  expect(on(active.sessions, tenK)).toEqual([
    expect.objectContaining({ run_type: "race", distance_m: 10_000 }),
  ]);

  // AC2: no hard run on the day before the tune-up race. AC3: the 10K stays.
  await add("Parkrun 5K", "5K", fiveK);
  active = await sessions();
  expect(on(active.sessions, fiveK)).toEqual([
    expect.objectContaining({ run_type: "race", distance_m: 5000 }),
  ]);
  expect(on(active.sessions, dayBefore).map((s) => s.run_type)).toEqual([
    "easy",
  ]);
  expect(on(active.sessions, tenK)).toEqual([
    expect.objectContaining({ run_type: "race", distance_m: 10_000 }),
  ]);
  const weekTwo = page
    .getByRole("region", { name: "Detail window" })
    .getByRole("region", { name: "Week 2" });
  const raceDay = weekTwo
    .getByRole("listitem")
    .nth(
      Math.round(
        (morningOf(fiveK).getTime() -
          morningOf(addDays(startsOn, 7)).getTime()) /
          86_400_000,
      ),
    );
  await expect(raceDay).toContainText(/RACEParkrun 5K3\.1 mi · fixed session/);
  await expect(card.getByRole("listitem")).toHaveCount(2);

  // AC4: the runner removes the 10K. AC3: the 5K stays.
  const tenKItem = card.getByRole("listitem").filter({ hasText: "City 10K" });
  await tenKItem.getByRole("button", { name: "Remove" }).click();
  await tenKItem.getByRole("button", { name: "Remove and rebuild" }).click();
  await approve();
  await expect(card.getByRole("listitem")).toHaveText([/^Parkrun 5K · 5K · /]);
  await expect(tenKRow).toHaveText(new RegExp(`^${String(tenKWeek)}Mon `));
  await expect(tenKRow).not.toContainText("10K");
  active = await sessions();
  expect(on(active.sessions, tenK)).toEqual([]);
  expect(active.sessions.filter((s) => s.run_type === "race")).toEqual([
    expect.objectContaining({ on: fiveK, distance_m: 5000 }),
  ]);
});

interface GoalPlansBody {
  active: { event: { goal_s: number; tune_ups: { name: string }[] } };
  pending: { event: { goal_s: number; tune_ups: { name: string }[] } } | null;
}

test("the runner changes the goal: a rejected rebuild keeps the old goal, and an approved one shows the new goal with the tune-up race", async ({
  page,
  request,
}) => {
  async function plans(): Promise<GoalPlansBody> {
    return (await (await request.get("/api/plans")).json()) as GoalPlansBody;
  }
  const goal = page.getByText("Goal", { exact: true }).locator("..");
  const build = page.getByRole("dialog", { name: "New plan ready to review" });
  const steps = build.getByRole("listitem");

  /** Change the goal on the Plan page, and wait for the new plan of the rebuild. */
  async function edit(time: string): Promise<void> {
    await page.getByRole("button", { name: "Edit event or goal" }).click();
    const form = page.getByRole("dialog", { name: "Edit event and goal" });
    const field = form.getByLabel("Goal time");
    await expect(field).toHaveValue("1:20:00");
    await expect(form.getByLabel("Name")).toHaveValue("Spring Half");
    await expect(form.getByLabel("Distance")).toHaveValue("Half marathon");
    // The kept goal of the first test is faster than the predicted range, and is unchanged.
    await expect(form.getByRole("alert")).toContainText(
      "the predicted range is 1:29:59–1:33:40",
    );
    await expect(
      form.getByRole("button", { name: "Keep 1:20:00 and continue" }),
    ).toBeDisabled();
    const save = form.getByRole("button", { name: "Save and rebuild" });
    await expect(save).toBeDisabled();
    await field.fill(time);
    await save.click();
    await expect(build).toBeVisible();
    await expect(
      steps.filter({ hasText: "Try 1 failed" }).locator(".plan-error"),
    ).toHaveText([/The long run of week \d+ is \d+% of the week \(max 33%\)/]);
    await expect(
      steps.filter({ hasText: "Claude drafted a proposal" }),
    ).toContainText("Try 2 of 3");
  }

  // AC2: a rejected rebuild leaves the old plan and the old goal (1:20:00 is 4800 s).
  await page.goto("/plan");
  await expect(goal).toContainText("1:20:00");
  await edit("1:39:00");
  await build.getByRole("button", { name: "Reject" }).click();
  await expect(build).toBeHidden();
  let body = await plans();
  expect(body.pending).toBeNull();
  expect(body.active.event.goal_s).toBe(4800);
  await expect(goal).toContainText("1:20:00");

  // The demo, and AC1: the old plan stays active until the runner approves the new goal.
  await edit("1:42:00");
  await build.getByRole("button", { name: "Review and approve" }).click();
  const banner = page.getByRole("region", { name: "New plan" });
  await expect(banner).toContainText(
    "New event plan waiting for your approvalIt passed the guardrails. Your event plan stays active until you approve this one.",
  );
  body = await plans();
  expect(body.active.event.goal_s).toBe(4800);
  expect(body.pending?.event.goal_s).toBe(6120);
  await expect(goal).toContainText("1:42:00");
  await banner.getByRole("button", { name: "Show the active plan" }).click();
  await expect(goal).toContainText("1:20:00");
  await banner.getByRole("button", { name: "Show the new plan" }).click();
  await expect(goal).toContainText("1:42:00");
  await banner.getByRole("button", { name: "Approve" }).click();
  await expect(banner).toBeHidden();

  await expect(goal).toContainText("1:42:00");
  await expect(
    page.getByRole("region", { name: "Tune-up races" }).getByRole("listitem"),
  ).toHaveText([/^Parkrun 5K · 5K · /]);
  body = await plans();
  expect(body.pending).toBeNull();
  expect(body.active.event.goal_s).toBe(6120);
  expect(body.active.event.tune_ups.map((race) => race.name)).toEqual([
    "Parkrun 5K",
  ]);
  await expect(
    page.getByRole("button", { name: "Edit event or goal" }),
  ).toBeEnabled();
});
