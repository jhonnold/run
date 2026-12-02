import { expect, test } from "@playwright/test";

test("setup steps 2 to 5 save the values that Settings shows and edits", async ({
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
