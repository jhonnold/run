import { expect, test } from "@playwright/test";
import type { APIRequestContext } from "@playwright/test";

interface SessionBody {
  on: string;
  run_type: string;
  distance_m: number;
}

interface PlanBody {
  id: number;
  starts_on: string;
  sessions: SessionBody[];
}

interface PlansBody {
  active: PlanBody | null;
  pending: PlanBody | null;
}

interface BuildBody {
  state: "running" | "ready" | "failed";
  plan_id: number | null;
  reason: string | null;
  replan_from: string | null;
}

/** The local date some days from today, as YYYY-MM-DD. */
function daysAhead(days: number): string {
  const day = new Date();
  day.setDate(day.getDate() + days);
  const month = String(day.getMonth() + 1).padStart(2, "0");
  const date = String(day.getDate()).padStart(2, "0");
  return `${String(day.getFullYear())}-${month}-${date}`;
}

/** The latest build once it stops running. */
async function finished(request: APIRequestContext): Promise<BuildBody> {
  const latest = async (): Promise<BuildBody> =>
    (await (await request.get("/api/plan-builds/latest")).json()) as BuildBody;
  await expect.poll(async () => (await latest()).state).not.toBe("running");
  return latest();
}

async function plans(request: APIRequestContext): Promise<PlansBody> {
  return (await (await request.get("/api/plans")).json()) as PlansBody;
}

/** The weekday of an ISO date: Sunday is 0. */
function weekday(isoDate: string): number {
  return new Date(`${isoDate}T00:00:00Z`).getUTCDay();
}

test("a new long run day in Settings replans the event plan from today: the new plan waits with its first day, and on approval the days before it stay", async ({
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
  const started = await request.post("/api/plan-builds", {
    data: {
      name: "Spring Half",
      distance_m: 21_097.5,
      run_on: daysAhead(14 * 7),
      goal_s: 6300,
    },
  });
  expect(started.status()).toBe(202);
  const first = await finished(request);
  expect(first.state).toBe("ready");
  expect(
    (
      await request.post(`/api/plans/${String(first.plan_id)}/approve`)
    ).status(),
  ).toBe(200);
  const before = (await plans(request)).active;
  if (before === null) throw new Error("No active plan.");
  // The default weekly template has its long run on Saturday.
  const longs = before.sessions.filter((s) => s.run_type === "long");
  expect(longs.length).toBeGreaterThan(0);
  expect(new Set(longs.map((s) => weekday(s.on)))).toEqual(new Set([6]));

  await page.goto("/settings");
  await page.getByLabel("Long run day").selectOption("sunday");
  await page.getByRole("button", { name: "Save changes" }).click();
  await expect(page.getByRole("status")).toHaveText(
    "Saved. Claude replans your plan from today with the new weekly template. The new plan waits for your approval on the Plan page.",
  );

  const replan = await finished(request);
  expect(replan.reason).toBe("template");
  expect(replan.state).toBe("ready");
  const from = replan.replan_from;
  if (from === null) throw new Error("The replan has no first day.");
  expect(from >= daysAhead(0)).toBe(true);
  await page.goto("/plan");
  const banner = page.getByRole("region", { name: "New plan" });
  await expect(banner).toContainText(
    "New event plan waiting for your approval",
  );
  const day = new Intl.DateTimeFormat("en-US", {
    weekday: "short",
    month: "short",
    day: "numeric",
    timeZone: "UTC",
  }).format(new Date(`${from}T00:00:00Z`));
  await expect(banner).toContainText(
    `From ${day}: the days before it stay as they are.`,
  );
  await banner.getByRole("button", { name: "Approve" }).click();
  await expect(banner).toBeHidden();

  const after = (await plans(request)).active;
  if (after === null) throw new Error("No active plan.");
  expect(after.starts_on).toBe(before.starts_on);
  const kept = (plan: PlanBody): SessionBody[] =>
    plan.sessions
      .filter((s) => s.on < from)
      .map(({ on, run_type, distance_m }) => ({ on, run_type, distance_m }));
  expect(kept(after)).toEqual(kept(before));
  const moved = after.sessions.filter(
    (s) => s.run_type === "long" && s.on >= from,
  );
  expect(moved.length).toBeGreaterThan(0);
  expect(new Set(moved.map((s) => weekday(s.on)))).toEqual(new Set([0]));
});
