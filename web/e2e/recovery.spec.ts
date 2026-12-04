import { expect, test } from "@playwright/test";
import type { APIRequestContext } from "@playwright/test";

// `seed_recovery.py` holds an event plan whose half marathon was yesterday, and its race. The
// recovery job starts the block at startup. Every date comes from the API, so the tests pass on
// any day of the week, also when midnight falls between the seed and a test.
test.describe.configure({ mode: "serial" });

interface Block {
  kind: string;
  starts_on: string;
  weeks: unknown[];
  sessions: { on: string; run_type: string }[];
  mobility: { on: string; minutes: number }[];
}

interface EventResultBody {
  event: { run_on: string };
  activity: { garmin_id: number } | null;
  met: boolean | null;
}

const LONG_DATE = new Intl.DateTimeFormat("en-US", {
  weekday: "short",
  month: "short",
  day: "numeric",
  timeZone: "UTC",
});

function addDays(isoDate: string, days: number): Date {
  const day = new Date(`${isoDate}T00:00:00Z`);
  day.setUTCDate(day.getUTCDate() + days);
  return day;
}

async function eventResult(
  request: APIRequestContext,
): Promise<EventResultBody | null> {
  return (await (
    await request.get("/api/event-result")
  ).json()) as EventResultBody | null;
}

async function block(request: APIRequestContext): Promise<Block> {
  const body = (await (await request.get("/api/plans")).json()) as {
    active: Block;
  };
  return body.active;
}

test("the day after the event, the recovery job starts the block and records the race", async ({
  request,
}) => {
  // The job's first tick runs in the background after startup.
  await expect
    .poll(async () => (await eventResult(request))?.activity?.garmin_id)
    .toBe(3001);
  const result = await eventResult(request);
  expect(result?.met).toBe(true);
  const runOn = result?.event.run_on ?? "";
  const active = await block(request);
  expect(active.kind).toBe("recovery");
  // The Monday after the event week, 2 weeks for a half marathon by distance.
  const monday = addDays(runOn, 7 - ((addDays(runOn, 0).getUTCDay() + 6) % 7));
  expect(active.starts_on).toBe(monday.toISOString().slice(0, 10));
  expect(active.weeks).toHaveLength(2);
  expect(new Set(active.sessions.map((s) => s.run_type))).toEqual(
    new Set(["easy"]),
  );
  expect(active.mobility.map((m) => [m.on, m.minutes])).toEqual([
    [addDays(active.starts_on, 1).toISOString().slice(0, 10), 20],
  ]);
  // The pace zones come from the race now, not from the seeded time trial.
  const zones = (await (await request.get("/api/pace-zones")).json()) as {
    result: { name: string; distance_m: number; duration_s: number };
  };
  expect(zones.result).toMatchObject({
    name: "Spring Half",
    distance_m: 21_097.5,
    duration_s: 5922,
  });
});

test("the Plan page shows the result, the recovery block and what comes next", async ({
  page,
  request,
}) => {
  const active = await block(request);
  await page.goto("/plan");
  await expect(
    page.getByRole("heading", { level: 1, name: "Recovery block" }),
  ).toBeVisible();

  const result = page.getByRole("region", { name: "Event result" });
  await expect(result).toContainText("1:38:42");
  await expect(result.getByText("goal 1:39:00")).toBeVisible();
  await expect(result.getByText("Goal met")).toBeVisible();
  await expect(
    result.getByRole("link", { name: "Review the race" }),
  ).toHaveAttribute("href", "/activities/3001");

  // Week 1 of the block on a Monday, else the block starts on a later Monday.
  await expect(
    page.getByRole("region", { name: "Recovery block" }),
  ).toContainText(/Recovery block · (week 1 of 2|starts Mon, \w+ \d+)/);

  const detail = page.getByRole("region", { name: "Detail window" });
  await expect(detail).toContainText("Recovery block · easy weeks");
  const week1 = detail.getByRole("region", { name: "Week 1" });
  await expect(week1).toContainText("· optional");
  await expect(week1).toContainText("Mobility · 20 min");
  await expect(week1.getByText("Missed")).toHaveCount(0);
  const tags = await detail.locator(".session__tag").allTextContents();
  expect(new Set(tags)).toEqual(new Set(["EASY", "MOB"]));

  const next = page.getByRole("region", { name: "What comes next" });
  const after = LONG_DATE.format(addDays(active.starts_on, 14));
  await expect(next).toContainText(`Next · from ${after}`);
  await expect(next).toContainText("Maintenance plan · 25 mi/week");
  await expect(
    next.getByRole("button", { name: "Add next event" }),
  ).toBeVisible();
});

test("the race opens its review, and Activities, Today and Settings show the block", async ({
  page,
}) => {
  await page.goto("/plan");
  await page.getByRole("link", { name: "Review the race" }).click();
  await expect(page).toHaveURL(/\/activities\/3001$/);
  await expect(
    page.getByRole("heading", { name: "Spring Half" }),
  ).toBeVisible();
  await expect(page.getByRole("alert")).toHaveCount(0);

  await page.goto("/activities");
  await expect(page.getByText("Spring Half").first()).toBeVisible();
  await expect(page.getByRole("alert")).toHaveCount(0);

  await page.goto("/");
  await expect(
    page.getByRole("heading", { level: 1, name: "Recovery block" }),
  ).toBeVisible();
  const last = page.getByRole("region", { name: "Last event" });
  await expect(last).toContainText("1:38:42");
  await expect(last).toContainText("goal 1:39:00");
  await expect(page.getByRole("alert")).toHaveCount(0);
});

test("a new recovery block length in Settings leaves the started block as it is", async ({
  page,
  request,
}) => {
  await page.goto("/settings");
  const length = page.getByLabel("Recovery block after an event");
  await expect(length).toHaveValue("by_distance");
  await length.selectOption({ label: "1 week" });
  await expect(page.getByRole("status").getByText("Saved")).toBeVisible();
  await page.reload();
  await expect(length).toHaveValue("one_week");
  expect((await block(request)).weeks).toHaveLength(2);
});
