import { execFileSync } from "node:child_process";
import { readFileSync } from "node:fs";
import { resolve } from "node:path";

import { expect, test } from "@playwright/test";
import type { APIRequestContext, Page } from "@playwright/test";

const KG_PER_LB = 0.45359237;
/** The strength activity that `seed_workouts.py garmin` adds. */
const GARMIN_ID = 3001;

interface LiftBody {
  id: number;
  on: string;
  description: string;
  state: string;
  hevy_workout_id: string | null;
  activity: { garmin_id: number } | null;
  exercises: { exercise: string; load_kg: number }[];
}

interface PlansBody {
  active: { lifts: LiftBody[] } | null;
}

interface ActivitiesBody {
  activities: {
    garmin_id: number;
    unplanned: boolean;
    session: { id: number } | null;
  }[];
}

interface ConnectionBody {
  workouts_read_at: string | null;
  workouts_error: string | null;
}

/** What the fake Hevy of this server holds, written to the file the config names. */
interface FakeHevy {
  routines: { id: string; title: string }[];
  /** The updates of each routine, by its id. */
  updates: Record<string, number>;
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

/** The routine title of the first lift of a date, for example "RUN · Lift A · Tue Dec 8". */
function routineTitle(lift: LiftBody): string {
  const day = new Date(`${lift.on}T00:00:00Z`);
  return `RUN · ${lift.description} · ${WEEKDAY.format(day)} ${MONTH_DAY.format(day)}`;
}

function fakeHevy(): FakeHevy {
  const file = process.env["RUN_E2E_WORKOUTS_HEVY_FILE"];
  if (file === undefined) throw new Error("No fake Hevy file.");
  return JSON.parse(readFileSync(file, "utf-8")) as FakeHevy;
}

/** The routine of a lift in the fake Hevy, with its updates, or undefined before it is sent. */
function routineOf(
  lift: LiftBody,
  slot = "",
): { id: string; updates: number | undefined } | undefined {
  const fake = fakeHevy();
  const title = routineTitle(lift) + slot;
  const routine = fake.routines.find((r) => r.title === title);
  return routine && { id: routine.id, updates: fake.updates[routine.id] };
}

async function liftsOf(request: APIRequestContext): Promise<LiftBody[]> {
  const body = (await (await request.get("/api/plans")).json()) as PlansBody;
  return body.active?.lifts ?? [];
}

async function lift(request: APIRequestContext, id: number): Promise<LiftBody> {
  const found = (await liftsOf(request)).find((l) => l.id === id);
  if (found === undefined) throw new Error(`No lift ${String(id)}.`);
  return found;
}

/** The lifting session page, once its data and its fonts are in. */
async function openLift(page: Page, id: number): Promise<void> {
  await page.goto(`/lifts/${String(id)}`);
  await expect(
    page.getByRole("region", { name: "Planned against done" }),
  ).toBeVisible();
  await page.evaluate(() => document.fonts.ready.then(() => undefined));
}

/** What a Garmin sync would do: store the strength activity of the seed, 18:05 to 18:45. */
function syncGarminStrength(): void {
  const database = process.env["RUN_E2E_WORKOUTS_DB"];
  if (database === undefined) throw new Error("No workouts database.");
  execFileSync("uv", ["run", "python", "web/e2e/seed_workouts.py", "garmin"], {
    cwd: resolve(import.meta.dirname, "../.."),
    env: { ...process.env, RUN_DATABASE_URL: database },
  });
}

test("Hevy workouts: the runner finishes a routine in Hevy, and the app completes the lifting session, shows the done sets, keeps the load, counts a Garmin strength activity once, and keeps a link set by hand", async ({
  page,
  request,
}) => {
  const lifts = await liftsOf(request);
  const named = (name: string) => lifts.filter((l) => l.description === name);
  const [a, next] = named("Lift A");
  const [b] = named("Lift B");
  if (a === undefined || next === undefined || b === undefined)
    throw new Error("The seed has no lifts A, B and next week's A.");
  expect([a.state, b.state, a.on === b.on, next.on > a.on]).toEqual([
    "planned",
    "planned",
    true,
    true,
  ]);
  const rdl = (body: LiftBody): number =>
    body.exercises.find((e) => e.exercise === "romanian_deadlift")?.load_kg ??
    0;
  expect(rdl(next)).toBeCloseTo(30 * KG_PER_LB, 2);

  await test.step("Send again now sends today's routine to Hevy", async () => {
    expect(routineOf(a)).toBeUndefined();
    await openLift(page, a.id);
    const routine = page.getByRole("region", { name: "Routine in Hevy" });
    await routine.getByRole("button", { name: "Send again now" }).click();
    await expect(routine.getByRole("status")).toHaveText(
      "Hevy gets the routine again now.",
    );
    await expect.poll(() => routineOf(a)?.updates).toBe(0);
  });

  const workoutId = `w-${routineOf(a)?.id ?? ""}`;
  await test.step("the finished routine completes its lifting session (AC1)", async () => {
    await expect
      .poll(async () => {
        const now = await lift(request, a.id);
        return [now.state, now.hevy_workout_id];
      })
      .toEqual(["completed", workoutId]);
    const other = await lift(request, b.id);
    expect([other.state, other.hevy_workout_id]).toEqual(["planned", null]);
  });

  await test.step("the page shows the done sets against the planned ones (AC3)", async () => {
    await openLift(page, a.id);
    await expect(
      page.getByRole("region", { name: "Recorded by" }),
    ).toContainText(`Done in Hevy · ${routineTitle(a)}`);
    await expect(
      page.getByRole("region", { name: "Recorded by" }),
    ).toContainText("6:00 PM · 40 min");
    const row = (name: string) =>
      page.locator("tr", { hasText: name }).locator("th, td");
    await expect(row("Goblet squat")).toHaveText([
      "Goblet squat",
      "3 × 10 @ 50 lb",
      "10 · 10 · 10 @ 50 lb",
      "In full",
    ]);
    await expect(row("Romanian deadlift")).toHaveText([
      "Romanian deadlift",
      "3 × 8 @ 40 lb",
      "8 · 8 · 8 @ 40 lb",
      "In full",
    ]);
  });

  await test.step("next week's load follows the load rule (AC4)", async () => {
    await expect
      .poll(async () => rdl(await lift(request, next.id)))
      .toBeCloseTo(40 * KG_PER_LB, 2);
    await openLift(page, next.id);
    await expect(
      page.locator("tr", { hasText: "Romanian deadlift" }).locator("td"),
    ).toHaveText(["3 × 8 @ 40 lb"]);
  });

  await test.step("Send again now sends next week's routine again (AC5)", async () => {
    // The send job is off: only the button sends the routine again.
    expect(routineOf(next)?.updates).toBe(0);
    const routine = page.getByRole("region", { name: "Routine in Hevy" });
    await routine.getByRole("button", { name: "Send again now" }).click();
    await expect(routine.getByRole("status")).toBeVisible();
    await expect.poll(() => routineOf(next)?.updates).toBe(1);
    // Lift B's draft did not change, so no send run updates it: only "send again" does.
    expect(routineOf(b, " (2)")?.updates).toBe(0);
    await openLift(page, b.id);
    await routine.getByRole("button", { name: "Send again now" }).click();
    await expect.poll(() => routineOf(b, " (2)")?.updates).toBe(1);
  });

  await test.step("a Garmin strength activity at the same time counts once (AC2)", async () => {
    syncGarminStrength();
    await expect
      .poll(async () => (await lift(request, a.id)).activity?.garmin_id)
      .toBe(GARMIN_ID);
    const other = await lift(request, b.id);
    expect([other.state, other.activity]).toEqual(["planned", null]);
    const listed = (await (
      await request.get(`/api/activities?since=${a.on}`)
    ).json()) as ActivitiesBody;
    expect(
      listed.activities
        .filter((x) => x.garmin_id === GARMIN_ID)
        .map((x) => [x.unplanned, x.session?.id]),
    ).toEqual([[false, a.id]]);
    await openLift(page, a.id);
    const recorded = page.getByRole("region", { name: "Recorded by" });
    await expect(
      recorded.getByRole("link", { name: "Garmin strength activity" }),
    ).toBeVisible();
    await expect(recorded).toContainText(
      "40 min · the same session, counted once",
    );
  });

  await test.step("a link set by hand stays after the next read", async () => {
    await page
      .getByRole("region", { name: "Recorded by" })
      .getByRole("button", { name: "Change link" })
      .click();
    const dialog = page.getByRole("dialog", { name: "Link to a session" });
    await dialog.getByRole("radio", { name: /Lift B/ }).check();
    await expect(dialog).toContainText("links to");
    await dialog.getByRole("button", { name: "Save link" }).click();
    await expect(
      page.getByRole("dialog", { name: "Link saved" }),
    ).toBeVisible();
    const moved = async () => {
      const [from, to] = [await lift(request, a.id), await lift(request, b.id)];
      return [
        from.hevy_workout_id,
        to.hevy_workout_id,
        to.state,
        to.activity?.garmin_id,
      ];
    };
    expect(await moved()).toEqual([null, workoutId, "completed", GARMIN_ID]);
    const before = (await (
      await request.get("/api/hevy/connection")
    ).json()) as ConnectionBody;
    await expect
      .poll(async () => {
        const after = (await (
          await request.get("/api/hevy/connection")
        ).json()) as ConnectionBody;
        return Date.parse(after.workouts_read_at ?? "") >
          Date.parse(before.workouts_read_at ?? "")
          ? after.workouts_error
          : "no read yet";
      })
      .toBeNull();
    expect(await moved()).toEqual([null, workoutId, "completed", GARMIN_ID]);
    expect(rdl(await lift(request, next.id))).toBeCloseTo(40 * KG_PER_LB, 2);
  });
});
