import { expect, test } from "@playwright/test";

test("setup steps 2 to 7 save the values that Settings shows and edits", async ({
  page,
}) => {
  await page.goto("/setup?step=2");
  await expect(page.getByLabel("Miles")).toBeChecked();
  await expect(page.getByLabel("Pounds")).toBeChecked();
  await page.getByText("Kilometers").click();
  await page.getByRole("button", { name: "Continue" }).click();

  await expect(
    page.getByRole("heading", { level: 1, name: "Your normal week" }),
  ).toBeVisible();
  await page.getByRole("group", { name: "Mon" }).getByText("Lift").click();
  await page.getByRole("button", { name: "Back" }).click();
  await expect(page.getByLabel("Kilometers")).toBeChecked();
  await page.getByRole("button", { name: "Continue" }).click();
  await expect(
    page.getByRole("group", { name: "Mon" }).getByLabel("Lift"),
  ).toBeChecked();
  await page.getByRole("button", { name: "Continue" }).click();
  await expect(
    page.getByRole("heading", { level: 1, name: "Home gym" }),
  ).toBeVisible();
  await page.getByRole("button", { name: "Continue" }).click();
  await expect(
    page.getByRole("heading", { level: 1, name: "Approve exercises" }),
  ).toBeVisible();
  await page.getByRole("button", { name: "Continue" }).click();
  await expect(page.getByLabel("Weekly volume (km)")).toHaveValue("29.0");
  await expect(page.getByLabel("Easy pace (/km)")).toHaveValue("5:30");
  await page.getByRole("button", { name: "Continue" }).click();
  await expect(
    page.getByRole("heading", { level: 1, name: "What are you training for?" }),
  ).toBeVisible();
  // Just keep training starts from the baseline, in the runner's unit.
  await page.getByRole("button", { name: /^Just keep training/ }).click();
  await expect(page.getByLabel("Weekly volume target (km)")).toHaveValue("29");
  await expect(page.getByText("Your baseline is 29 km/week")).toBeVisible();
  await page.getByRole("button", { name: "Skip for now" }).click();
  await expect(page).toHaveURL("/");
  // With no plan, Today leads to the event form.
  const noPlan = page.getByRole("region", { name: "No active plan" });
  await expect(
    noPlan.getByRole("button", { name: "Add an event" }),
  ).toBeVisible();

  await page.goto("/settings");
  await expect(page.getByLabel("Kilometers")).toBeChecked();
  const monday = page.getByRole("group", { name: "Mon" });
  await expect(monday.getByLabel("Lift")).toBeChecked();

  for (const day of ["Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]) {
    await page
      .getByRole("group", { name: day })
      .getByLabel("Run", { exact: true })
      .click();
  }
  await page.getByRole("button", { name: "Save changes" }).click();
  await expect(page.getByText("Pick at least one run day.")).toBeVisible();

  await page.reload();
  await page.getByLabel("Long run day").selectOption("sunday");
  await page.getByRole("button", { name: "Save changes" }).click();
  await expect(page.getByRole("status")).toHaveText("Saved");
  await page.reload();
  await expect(page.getByLabel("Long run day")).toHaveValue("sunday");

  await page.goto("/activities");
  await expect(
    page.getByRole("region", { name: "Weekly kilometers" }),
  ).toBeVisible();

  // Both specs share one database, so put the units back.
  await page.goto("/settings");
  await page.getByText("Miles").click();
  await page.getByRole("button", { name: "Save changes" }).click();
  await expect(page.getByRole("status")).toHaveText("Saved");
});

test("the gear decides the suggested exercises, and a removal stays", async ({
  page,
}) => {
  const gear = (name: string) => page.getByLabel(name, { exact: true });

  await page.goto("/setup?step=4");
  await gear("Kettlebell").check();
  await page.getByRole("button", { name: "Continue" }).click();

  await expect(gear("Kettlebell swing")).toBeVisible();
  await expect(gear("Back squat")).toHaveCount(0);
  await expect(gear("Bulgarian split squat")).toHaveCount(0);
  await gear("Dead bug").uncheck();
  await page.getByRole("button", { name: "Continue" }).click();
  await expect(page).toHaveURL("/setup?step=6");
  await page.goto("/setup?step=5");
  await expect(gear("Dead bug")).not.toBeChecked();

  await page.goto("/settings");
  await expect(
    page.getByRole("heading", { name: /^Exercise list · \d+ approved$/ }),
  ).toBeVisible();
  await expect(
    page.getByRole("listitem").filter({ has: gear("Goblet squat") }),
  ).toContainText("Dumbbells or Kettlebell");
  await gear("Pull-up bar").check();
  await page.getByRole("button", { name: "Save changes" }).click();
  await expect(page.getByRole("status")).toHaveText("Saved");
  await expect(gear("Hanging knee raise")).toBeVisible();

  // Both specs share one database, so put the gear and the list back.
  await gear("Kettlebell").uncheck();
  await gear("Pull-up bar").uncheck();
  await gear("Dead bug").check();
  await page.getByRole("button", { name: "Save changes" }).click();
  await expect(page.getByRole("status")).toHaveText("Saved");
});

test("the baseline chart agrees with the Activities page, and a correction stays", async ({
  page,
}) => {
  const chart = page.getByRole("region", { name: "Weekly miles" });
  await page.goto("/activities");
  // The page reads the activities again once the sync status loads, and names the chart once
  // the units load. Read the chart only when the data and the fonts are in, so that no late
  // render replaces it, and a failed read shows as its alert rather than as a timeout.
  await page.waitForLoadState("networkidle");
  await page.evaluate(() => document.fonts.ready.then(() => undefined));
  await expect(page.getByRole("alert")).toHaveCount(0);
  await expect(chart).toContainText("18");
  const weeks = (await chart.textContent()) ?? "";

  await page.goto("/setup?step=6");
  await expect(chart).toHaveText(weeks);
  const runs = page.getByLabel("Runs per week");
  await expect(runs).toHaveValue("3.0");
  await expect(page.getByText("6-week average")).toHaveCount(2);
  await runs.fill("4");
  await page.getByRole("button", { name: "Continue" }).click();
  await expect(page).toHaveURL("/setup?step=7");

  await page.goto("/setup?step=6");
  await expect(runs).toHaveValue("4.0");
  await expect(page.getByText("Your value · proposed 3.0")).toBeVisible();

  // Both specs share one database, so put the proposal back.
  await runs.fill("3.0");
  await page.getByRole("button", { name: "Continue" }).click();
  await expect(page).toHaveURL("/setup?step=7");
});
