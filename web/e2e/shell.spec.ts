import { expect, test } from "@playwright/test";

/** The path, the side navigation link and the heading of each page. */
const PAGES = [
  ["/", "Overview", "Today"],
  ["/activities", "Activities", "Activities"],
  ["/plan", "Plan", "Plan"],
  ["/health", "Health", "Health"],
  ["/disruptions", "Disruptions", "Disruptions"],
  ["/adjustments", "Adjustments", "Adjustments"],
  ["/settings", "Settings", "Settings"],
] as const;

test.describe("at phone width", () => {
  test.use({ viewport: { width: 390, height: 844 } });

  test("shows the tabs and the menu, not the side navigation", async ({
    page,
  }) => {
    await page.goto("/");

    await expect(page.getByRole("navigation", { name: "Tabs" })).toBeVisible();
    await expect(page.getByRole("navigation", { name: "Main" })).toBeHidden();

    const open = page.getByRole("button", { name: "Open menu" });
    await open.click();
    const menu = page.getByRole("navigation", { name: "Menu" });
    await expect(menu).toBeVisible();
    await expect(menu.getByRole("link")).toHaveCount(7);

    await menu.getByRole("link", { name: "Settings" }).click();

    await expect(page).toHaveURL("/settings");
    await expect(menu).toBeHidden();
    await expect(
      page.getByRole("heading", { level: 1, name: "Settings" }),
    ).toBeVisible();
  });
});

test.describe("at desktop width", () => {
  test.use({ viewport: { width: 1440, height: 900 } });

  test("shows the side navigation, and each entry opens its page", async ({
    page,
  }) => {
    await page.goto("/");
    const nav = page.getByRole("navigation", { name: "Main" });

    await expect(nav).toBeVisible();
    await expect(page.getByRole("navigation", { name: "Tabs" })).toBeHidden();
    await expect(page.getByRole("button", { name: "Open menu" })).toBeHidden();

    for (const [path, name, title] of PAGES) {
      const link = nav.getByRole("link", { name });
      await link.click();

      await expect(page).toHaveURL(path);
      await expect(
        page.getByRole("heading", { level: 1, name: title }),
      ).toBeVisible();
      await expect(link).toHaveAttribute("aria-current", "page");
    }
  });
});

test("a reload of a route shows the same page", async ({ page }) => {
  await page.goto("/disruptions");
  await page.reload();

  await expect(
    page.getByRole("heading", { level: 1, name: "Disruptions" }),
  ).toBeVisible();
});

test("an unknown route shows the not-found page", async ({ page }) => {
  await page.goto("/no/such/page");

  await expect(
    page.getByRole("heading", { level: 1, name: "Page not found" }),
  ).toBeVisible();
});

test("an unknown API path is a JSON 404", async ({ request }) => {
  const response = await request.get("/api/nope");

  expect(response.status()).toBe(404);
  expect(await response.json()).toEqual({ detail: "Not Found" });
});
