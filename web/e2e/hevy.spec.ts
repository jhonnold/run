import { readFileSync } from "node:fs";

import { expect, test } from "@playwright/test";

const METERS_PER_MILE = 1609.344;

interface LiftBody {
  id: number | null;
  on: string;
  description: string;
  state: string;
  exercises: unknown[];
}

interface PlansBody {
  active: { lifts: LiftBody[] } | null;
}

interface BuildBody {
  state: "running" | "ready" | "failed";
  plan_id: number | null;
}

interface RoutinesBody {
  connected: boolean;
  routines: { session_id: number; state: string }[];
}

/** What the fake Hevy of this server holds, written to the file the config names. */
interface FakeHevy {
  routines: { title: string; folder: string | null; exercises: number }[];
}

/** The local date of today, as YYYY-MM-DD. */
function today(): string {
  const day = new Date();
  const month = String(day.getMonth() + 1).padStart(2, "0");
  const date = String(day.getDate()).padStart(2, "0");
  return `${String(day.getFullYear())}-${month}-${date}`;
}

const WEEKDAY = new Intl.DateTimeFormat("en-US", {
  weekday: "short",
  timeZone: "UTC",
});
const MONTH_DAY = new Intl.DateTimeFormat("en-US", {
  month: "short",
  day: "numeric",
  timeZone: "UTC",
});

/** The routine title of the only lift on its date, for example "RUN · Lift A · Tue Dec 8". */
function routineTitle(lift: LiftBody): string {
  const day = new Date(`${lift.on}T00:00:00Z`);
  return `RUN · ${lift.description || "Lifting"} · ${WEEKDAY.format(day)} ${MONTH_DAY.format(day)}`;
}

/** "Tue 12/8", as the detail window and the lifting card show a date. */
function shortDate(on: string): string {
  const day = new Date(`${on}T00:00:00Z`);
  return `${WEEKDAY.format(day)} ${String(day.getUTCMonth() + 1)}/${String(day.getUTCDate())}`;
}

function fakeHevy(): FakeHevy {
  const file = process.env["RUN_E2E_HEVY_FILE"];
  if (file === undefined) throw new Error("No fake Hevy file.");
  return JSON.parse(readFileSync(file, "utf-8")) as FakeHevy;
}

test("Hevy: a wrong key is rejected and stores nothing; the fake's Pro key connects, and each planned lifting session becomes one routine that the lifting card shows as sent", async ({
  page,
  request,
}) => {
  // The seeded Park 5K sets the pace zones, and this gear gives the lifting sessions exercises.
  expect(
    (
      await request.post("/api/results", { data: { garmin_id: 1000 } })
    ).status(),
  ).toBe(201);
  expect(
    (
      await request.put("/api/settings/home-gym", {
        data: { gear: ["dumbbells", "kettlebell", "bench"], custom_gear: [] },
      })
    ).status(),
  ).toBe(200);
  const started = await request.post("/api/plan-builds/maintenance", {
    data: { weekly_target_m: 20 * METERS_PER_MILE },
  });
  expect(started.status()).toBe(202);
  let build: BuildBody | null = null;
  await expect
    .poll(async () => {
      build = (await (
        await request.get("/api/plan-builds/latest")
      ).json()) as BuildBody;
      return build.state;
    })
    .toBe("ready");
  const planId = (build as BuildBody | null)?.plan_id;
  expect(
    (await request.post(`/api/plans/${String(planId)}/approve`)).status(),
  ).toBe(200);
  const plans = (await (await request.get("/api/plans")).json()) as PlansBody;
  const wanted = (plans.active?.lifts ?? []).filter(
    (lift) => lift.state === "planned" && lift.on >= today(),
  );
  const first = wanted[0];
  if (first === undefined || first.id === null)
    throw new Error("The plan has no lifting session.");

  // With no key, the Plan page shows nothing of Hevy.
  await page.goto("/plan");
  await expect(
    page.getByRole("region", { name: "Lifting session" }),
  ).toBeVisible();
  await expect(page.getByText(/Hevy/)).toHaveCount(0);

  await page.goto("/settings");
  const row = page.locator(".row", { hasText: "· version 1.1" });
  await expect(row).toContainText("Not connected");
  await row.getByLabel("Hevy API key").fill("wrong-key");
  await row.getByRole("button", { name: "Connect Hevy" }).click();
  await expect(row.getByRole("alert")).toHaveText(
    "Hevy rejected this key (401). Check that you copied all of it.",
  );
  await page.reload();
  await expect(row).toContainText("Not connected");
  await expect(row.getByLabel("Hevy API key")).toHaveValue("");

  await row.getByLabel("Hevy API key").fill("e2e-key");
  await row.getByRole("button", { name: "Connect Hevy" }).click();
  await expect(row.getByText("Connected", { exact: true })).toBeVisible();
  await expect(row.getByLabel("Hevy API key")).toHaveCount(0);
  await page.reload();
  await expect(row.getByText("Connected", { exact: true })).toBeVisible();
  await expect(row).toContainText("sends each planned lifting session");

  // This server sends every second: each planned lifting session becomes one routine.
  await expect
    .poll(async () => {
      const body = (await (
        await request.get("/api/hevy/routines")
      ).json()) as RoutinesBody;
      return body.routines
        .filter((routine) => routine.state === "sent")
        .map((routine) => routine.session_id);
    })
    .toEqual(wanted.map((lift) => lift.id));
  const sent = fakeHevy().routines;
  expect(sent).toHaveLength(wanted.length);
  expect(sent).toContainEqual({
    id: expect.any(String) as unknown,
    title: routineTitle(first),
    folder: "RUN",
    exercises: first.exercises.length,
  });

  await page.goto("/plan");
  const detail = page.getByRole("region", { name: "Detail window" });
  await detail
    .getByRole("listitem")
    .filter({ hasText: shortDate(first.on) })
    .getByRole("button", { name: /LIFT/ })
    .click();
  const card = page.getByRole("region", { name: "Lifting session" });
  await expect(card).toContainText(`${shortDate(first.on)} · Lifting`);
  await expect(card).toContainText("In Hevy as a routine · sent");
});
