import { expect, test } from "@playwright/test";

// The setup spec switches the units to kilometers for a while, and both specs share one
// database, so each range matches in miles or in kilometers.
const T_10K = /7:17–7:38|4:32–4:45/;
const T_PARK_5K = /6:52–7:12|4:16–4:28/;

function daysAgo(days: number): string {
  const day = new Date();
  day.setDate(day.getDate() - days);
  const month = String(day.getMonth() + 1).padStart(2, "0");
  const date = String(day.getDate()).padStart(2, "0");
  return `${String(day.getFullYear())}-${month}-${date}`;
}

test("a logged result sets the pace zones, and a faster one makes them faster", async ({
  page,
}) => {
  const zones = page.getByRole("region", { name: "Pace zones", exact: true });
  const threshold = zones
    .getByRole("listitem")
    .filter({ hasText: "Threshold" });
  const dialog = page.getByRole("dialog", { name: "Log a race or time trial" });
  const preview = dialog.getByRole("region", { name: "New pace zones" });
  const save = dialog.getByRole("button", { name: "Update pace zones" });

  await page.goto("/plan");
  await expect(
    zones.getByText("Log a race or time trial to calculate your pace zones."),
  ).toBeVisible();

  await zones.getByRole("button", { name: "Log a race or time trial" }).click();
  await dialog.getByText("Or enter it by hand").click();
  await dialog.getByLabel("Distance").selectOption("10K");
  await dialog.getByLabel("Time").fill("44:10");
  await dialog.getByLabel("Date").fill(daysAgo(7));
  await expect(preview.getByRole("listitem").nth(1)).toContainText(T_10K);
  await save.click();

  await expect(dialog).toBeHidden();
  await expect(zones).toContainText(/Calculated from 10K · .+ · 44:10/);
  await expect(threshold).toContainText(T_10K);

  await zones.getByRole("button", { name: "Log a race or time trial" }).click();
  await dialog.getByRole("radio", { name: /Park 5K/ }).check();
  await expect(preview.locator("s").nth(1)).toHaveText(T_10K);
  await expect(preview.locator("b").nth(1)).toHaveText(T_PARK_5K);
  await save.click();

  await expect(zones).toContainText(/Calculated from Park 5K · .+ · 20:00/);
  await expect(threshold).toContainText(T_PARK_5K);
});
