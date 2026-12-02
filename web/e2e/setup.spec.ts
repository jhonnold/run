import { expect, test } from "@playwright/test";

test("setup steps 2 to 6 save the values that Settings shows and edits", async ({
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
  // The seed holds no runs, so step 6 asks for each value by hand.
  await expect(page.getByRole("status")).toContainText("fewer than 4 weeks");
  await page.getByLabel("Weekly volume (km)").fill("40");
  await page.getByLabel("Runs per week").fill("4");
  await page.getByLabel("Longest run (km)").fill("16");
  await page.getByLabel("Easy pace (/km)").fill("5:45");
  await page.getByRole("button", { name: "Continue" }).click();
  await expect(page).toHaveURL("/");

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
