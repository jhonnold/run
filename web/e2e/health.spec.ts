import { expect, test } from "@playwright/test";

// The seed stores 120 days of health signals: today's HRV is 57 ms (7-day average 56) and
// its weight is 78.2 kg with BMI 24.1. HRV has no value 3 days ago. The setup spec switches
// the units to kilograms for a while, and both specs share one database, so weight matches in
// pounds or kilograms.
const WEIGHT =
  /^Weight(172\.4 lb|78\.2 kg)7-day avg (172\.4|78\.2) · BMI 24\.1$/;

test("the Health page shows the seeded signals, and the range changes every chart", async ({
  page,
}) => {
  await page.goto("/health");

  await expect(
    page.getByRole("heading", { level: 1, name: "Health" }),
  ).toBeVisible();
  await expect(page.getByRole("button", { name: "90 d" })).toHaveAttribute(
    "aria-pressed",
    "true",
  );
  const charts = page.getByRole("img", { name: / over 90 days/ });
  await expect(charts).toHaveCount(8);
  await expect(
    page.getByRole("img", {
      name: "HRV · ms over 90 days, 1 day with no value",
    }),
  ).toBeVisible();

  const today = page.getByRole("region", { name: "Today" });
  await expect(today.getByRole("listitem")).toHaveCount(8);
  await expect(
    today.getByRole("listitem").filter({ hasText: "HRV" }),
  ).toHaveText("HRV57 ms7-day avg 56");
  await expect(
    today.getByRole("listitem").filter({ hasText: "Weight" }),
  ).toHaveText(WEIGHT);

  await page.getByRole("button", { name: "14 d" }).click();

  await expect(page.getByRole("img", { name: / over 14 days/ })).toHaveCount(8);
  await expect(charts).toHaveCount(0);
  await expect(page.getByRole("button", { name: "14 d" })).toHaveAttribute(
    "aria-pressed",
    "true",
  );
});

for (const [width, height] of [
  [390, 844],
  [1440, 900],
] as const) {
  test.describe(`at ${String(width)} px`, () => {
    test.use({ viewport: { width, height } });

    test("Today shows the health strip, and its link opens the Health page", async ({
      page,
    }) => {
      await page.goto("/");

      const strip = page.getByRole("region", { name: "Health signals" });
      await expect(strip).toBeVisible();
      await expect(strip.getByRole("listitem")).toHaveCount(6);
      await expect(
        strip.getByRole("listitem").filter({ hasText: "Weight" }),
      ).toHaveText(WEIGHT);

      await strip.getByRole("link", { name: "All health signals" }).click();

      await expect(page).toHaveURL("/health");
      await expect(
        page.getByRole("heading", { level: 1, name: "Health" }),
      ).toBeVisible();
    });
  });
}
