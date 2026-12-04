import { expect, test } from "@playwright/test";
import type { Locator, Page } from "@playwright/test";

// `seed_links.py` holds an event plan that started last Monday, and the startup link run links
// its activities. Later tests undo the hand mark and change links, so the tests run in order.
test.describe.configure({ mode: "serial" });

/** Today's day of the week: Monday is 0. */
const weekday = (new Date().getDay() + 6) % 7;

/** The days of a week of the detail window, Monday first. */
function days(page: Page, week: number): Locator {
  return page
    .getByRole("region", { name: "Detail window" })
    .getByRole("region", { name: `Week ${String(week)}` })
    .getByRole("listitem");
}

interface Linked {
  on: string;
  state: string;
  activity: { garmin_id: number } | null;
}

interface PlansBody {
  active: { sessions: Linked[]; lifts: Linked[] };
}

test("the Plan page shows last week's sessions as done, missed or partial, and today's run as done", async ({
  page,
}) => {
  await page.goto("/plan");
  const week = days(page, 1);
  const tuesday = week.nth(1);
  await expect(tuesday.locator(".session:not(.session--lift)")).toContainText(
    "Done",
  );
  await expect(tuesday.getByRole("button", { name: /^LIFT/ })).toContainText(
    "Done",
  );
  await expect(week.nth(3)).toContainText("Cruise intervals");
  await expect(week.nth(3)).toContainText("did 4.97 mi");
  await expect(week.nth(3)).toContainText("Done");
  // Friday's run has no activity.
  await expect(week.nth(4)).toContainText("Missed");
  await expect(week.nth(4)).toContainText("No activity");
  // 16 km of a 22 km long run.
  await expect(week.nth(5)).toContainText("Partial");
  await expect(week.nth(5)).toContainText("9.9 of 13.7 mi");
  await expect(days(page, 2).nth(weekday)).toContainText("Done");
});

test("Today shows today's run as done", async ({ page }) => {
  await page.goto("/");
  const session = page.getByRole("region", { name: "Today's session" });
  await expect(session).toContainText("did 3.11 mi");
  await expect(session).toContainText("Done");
  const today = page
    .getByRole("region", { name: "This week" })
    .getByRole("listitem")
    .nth(weekday);
  await expect(today).toHaveAttribute("aria-current", "date");
  await expect(today.locator(".session")).toContainText("Done");
});

test("each activity links to one session at most, and a run links to the run session of a day with a lift", async ({
  request,
}) => {
  const response = await request.get("/api/plans");
  const { sessions, lifts } = ((await response.json()) as PlansBody).active;

  const ids = [...sessions, ...lifts].flatMap((s) =>
    s.activity === null ? [] : [s.activity.garmin_id],
  );
  expect(ids.sort((a, b) => a - b)).toEqual([0, 3, 4, 5, 2001]);
  const run = sessions.find((s) => s.activity?.garmin_id === 3);
  const lift = lifts.find((s) => s.activity?.garmin_id === 2001);
  expect(run?.on).toBe(lift?.on);
  expect([run?.state, lift?.state]).toEqual(["completed", "completed"]);
});

test("the Activities page shows each activity's session or that it is unplanned, and the weekly miles count each run once", async ({
  page,
}) => {
  await page.goto("/activities");
  const table = page
    .getByRole("region", { name: "Activity list" })
    .getByRole("table");
  const row = (id: number): Locator =>
    table
      .getByRole("row")
      .filter({ has: page.locator(`a[href="/activities/${String(id)}"]`) });
  await expect(row(5)).toContainText("Long run · 13.7 mi");
  await expect(row(5)).toContainText("Partial");
  await expect(row(5)).toContainText("9.9 of 13.7 mi");
  await expect(row(0)).toContainText("Completed");
  // The strength activity completes the marked lift and does not count again.
  await expect(row(2001)).toContainText("Lifting");
  await expect(row(2001)).toContainText("Completed");
  await expect(row(2002)).toContainText("Unplanned");
  await expect(row(1000)).toContainText("Unplanned");

  // Last week: 5, 8, 16 and the unplanned 6 km. This week: the linked and the unplanned 5 km.
  const chart = page.getByRole("region", { name: "Weekly miles" });
  // Last week is the column before this week's.
  await expect(
    chart.locator(".chart__col:has(+ .chart__col--current) .chart__value"),
  ).toHaveText("21.7");
  await expect(chart.getByRole("img")).toHaveAttribute(
    "aria-label",
    /This week 6\.2 miles\.$/,
  );

  await page
    .getByRole("group", { name: "Filter" })
    .getByRole("button", { name: "Unplanned" })
    .click();
  await expect(table.getByRole("row")).toHaveCount(3);
  await expect(row(2002)).toBeVisible();
  await expect(row(1000)).toBeVisible();
});

test("the review shows the linked session and each rep in zone, fast or slow", async ({
  page,
}) => {
  await page.goto("/activities/4");
  const card = page.getByRole("region", { name: "Linked session" });
  await expect(card).toContainText("Completed");
  await expect(card).toContainText("Cruise intervals");
  await expect(card).toContainText("Plan 5.0 mi · did 4.97");
  // The seed runs rep 2 at 10 s/km faster than the zone and rep 3 at 10 s/km slower.
  const reps = page
    .getByRole("region", { name: "Reps against the pace zone" })
    .getByRole("listitem");
  await expect(reps).toHaveCount(3);
  await expect(reps.nth(0)).toContainText(/^Rep 1.*In zone$/);
  await expect(reps.nth(1)).toContainText(/^Rep 2.*16 s fast$/);
  await expect(reps.nth(2)).toContainText(/^Rep 3.*16 s slow$/);

  await page.getByRole("tab", { name: "Laps" }).click();
  await expect(
    page
      .getByRole("region", { name: "Laps" })
      .getByRole("table")
      .getByRole("row")
      .locator("td:last-child"),
  ).toHaveText(["—", "In zone", "—", "16 s fast", "—", "16 s slow", "—"]);

  await page.goto("/activities/1000");
  await expect(
    page.getByRole("region", { name: "Linked session" }),
  ).toContainText("Unplanned");
});

test("undoing the hand mark of a linked lift keeps it done", async ({
  page,
}) => {
  await page.goto("/plan");
  const lift = days(page, 1).nth(1).getByRole("button", { name: /^LIFT/ });
  await lift.click();
  const card = page.getByRole("region", { name: "Lifting session" });
  await expect(card).toContainText("Completed · marked by you · 38 min");

  await card.getByRole("button", { name: "Undo" }).click();
  await expect(card).toContainText("Completed · Garmin strength · 40 min");
  await expect(card.getByText(/marked by you/)).toHaveCount(0);
  await expect(lift).toContainText("Done");
});

/** The rows of the activity table, and one row by the activity that it links to. */
function activityTable(page: Page): {
  rows: Locator;
  row: (id: number) => Locator;
  missed: Locator;
} {
  const rows = page
    .getByRole("region", { name: "Activity list" })
    .getByRole("table")
    .getByRole("row");
  return {
    rows,
    row: (id) =>
      rows.filter({ has: page.locator(`a[href="/activities/${String(id)}"]`) }),
    missed: rows.filter({ hasText: "No activity" }),
  };
}

function filter(page: Page, name: string): Locator {
  return page
    .getByRole("group", { name: "Filter" })
    .getByRole("button", { name });
}

test("Partial or missed shows the partial run and last Friday's missed run, which counts in no total", async ({
  page,
}) => {
  await page.goto("/activities");
  const { rows, row, missed } = activityTable(page);
  await expect(row(5)).toBeVisible();

  await filter(page, "Partial or missed").click();

  await expect(rows).toHaveCount(3);
  await expect(row(5)).toContainText("Partial");
  await expect(missed).toHaveCount(1);
  await expect(missed).toContainText(
    /^Fri .*No activityDay ended with no activity/,
  );
  await expect(missed).toContainText("Easy run · 3.1 mi");
  await expect(missed).toContainText("Missed");
  // Last week's miles are still those of the activities: 5, 8, 16 and 6 km.
  await expect(
    page
      .getByRole("region", { name: "Weekly miles" })
      .locator(".chart__col:has(+ .chart__col--current) .chart__value"),
  ).toHaveText("21.7");

  await filter(page, "Unplanned").click();
  await expect(rows).toHaveCount(3);
  await expect(row(2002)).toBeVisible();
  await expect(row(1000)).toBeVisible();
});

test("linking the unplanned Sunday run to Friday's session completes the session, and the link stays manual", async ({
  page,
}) => {
  await page.goto("/activities/2002");
  const card = page.getByRole("region", { name: "Linked session" });
  await expect(card).toContainText("Unplanned");

  await card.getByRole("button", { name: "Link to a session" }).click();
  const dialog = page.getByRole("dialog", { name: "Link to a session" });
  await dialog.getByRole("radio", { name: /^Fri, .* · Easy run/ }).check();
  const changes = dialog
    .getByRole("list", { name: "Changes" })
    .getByRole("listitem");
  await expect(changes).toHaveText([
    "ActivitySeeded run links to Fri · Easy run.",
    "SessionFri · Easy run becomes completed.",
  ]);
  await dialog.getByRole("button", { name: "Save link" }).click();
  await page
    .getByRole("dialog", { name: "Link saved" })
    .getByRole("button", { name: "Done" })
    .click();

  await expect(card).toContainText("Linked session · manual");
  await expect(card).toContainText("Completed");
  await page.reload();
  await expect(card).toContainText("Linked session · manual");
  await expect(card).toContainText("Completed");

  await page.goto("/plan");
  await expect(days(page, 1).nth(4)).toContainText("Done");
  await page.goto("/activities");
  await filter(page, "Partial or missed").click();
  const { rows, row } = activityTable(page);
  await expect(rows).toHaveCount(2);
  await expect(row(5)).toBeVisible();
});

test("the preview of a move to Saturday's long run shows the run it unplans, and Cancel saves nothing", async ({
  page,
  request,
}) => {
  await page.goto("/activities/2002");
  await page
    .getByRole("region", { name: "Linked session" })
    .getByRole("button", { name: "Change link" })
    .click();
  const dialog = page.getByRole("dialog", { name: "Link to a session" });
  await dialog.getByRole("radio", { name: /^Sat, .* · Long run/ }).check();

  const changes = dialog
    .getByRole("list", { name: "Changes" })
    .getByRole("listitem");
  await expect(changes).toHaveText([
    "ActivitySeeded run links to Sat · Long run.",
    "ActivitySeeded run becomes unplanned. It still counts toward your load.",
    "SessionFri · Easy run becomes missed.",
    "SessionSat · Long run stays partial.",
  ]);
  await dialog.getByRole("button", { name: "Cancel" }).click();
  await expect(dialog).toBeHidden();

  const response = await request.get("/api/plans");
  const { sessions } = ((await response.json()) as PlansBody).active;
  const linked = Object.fromEntries(
    sessions.map((s) => [s.activity?.garmin_id ?? "none", s.state]),
  );
  expect([linked[2002], linked[5]]).toEqual(["completed", "partial"]);
});

test("removing the link of Thursday's run shows what it changes, then leaves the run unplanned and the session missed", async ({
  page,
}) => {
  await page.goto("/activities/4");
  const card = page.getByRole("region", { name: "Linked session" });
  await card.getByRole("button", { name: "Remove link" }).click();

  const dialog = page.getByRole("dialog", { name: "Remove this link?" });
  await expect(
    dialog.getByRole("list", { name: "Changes" }).getByRole("listitem"),
  ).toHaveText([
    "ActivityBecomes unplanned. It still counts toward your load.",
    "SessionThu · Cruise intervals becomes missed.",
    "TriggerA missed hard session or long run is a trigger. Claude may propose an adjustment.",
  ]);
  await dialog.getByRole("button", { name: "Remove link" }).click();
  await page
    .getByRole("dialog", { name: "Link removed" })
    .getByRole("button", { name: "Done" })
    .click();
  await expect(card).toContainText("Unplanned");

  await page.goto("/plan");
  await expect(days(page, 1).nth(3)).toContainText("Missed");
  await page.goto("/activities");
  const { row, missed } = activityTable(page);
  await expect(row(4)).toContainText("Unplanned");
  await filter(page, "Partial or missed").click();
  await expect(missed).toHaveCount(1);
  await expect(missed).toContainText("Cruise intervals · 5.0 mi");
});

interface EditedPlansBody {
  active: {
    event: { run_on: string; goal_s: number };
    weeks: { number: number; starts_on: string }[];
    sessions: (Linked & { run_type: string; distance_m: number })[];
    lifts: (Linked & { marked_min: number | null })[];
  };
  pending: unknown;
}

/** The ISO date a week after an ISO date. */
function weekAfter(isoDate: string): string {
  const day = new Date(`${isoDate}T12:00:00Z`);
  day.setUTCDate(day.getUTCDate() + 7);
  return day.toISOString().slice(0, 10);
}

test("a later date and a new goal rebuild the weeks that have not started, and the weeks that have keep their sessions, links and states", async ({
  page,
  request,
}) => {
  async function plans(): Promise<EditedPlansBody> {
    return (await (await request.get("/api/plans")).json()) as EditedPlansBody;
  }
  /** The sessions and lifts of weeks 1 and 2, with no ids: the ids change on approval. */
  function started(body: EditedPlansBody): unknown[] {
    const third = body.active.weeks.find((week) => week.number === 3);
    const before = (on: string) => on < (third?.starts_on ?? "");
    return [
      ...body.active.sessions
        .filter((s) => before(s.on))
        .map((s) => [s.on, s.run_type, s.distance_m, s.state, s.activity]),
      ...body.active.lifts
        .filter((s) => before(s.on))
        .map((s) => [s.on, "lift", s.state, s.marked_min, s.activity]),
    ];
  }
  const old = await plans();
  const kept = started(old);
  // Last week's four runs and lift, and today's run.
  expect(kept).toHaveLength(6);
  const runOn = weekAfter(old.active.event.run_on);

  await page.goto("/plan");
  await page.getByRole("button", { name: "Edit event or goal" }).click();
  const form = page.getByRole("dialog", { name: "Edit event and goal" });
  await expect(form.getByLabel("Goal time")).toHaveValue("1:45:00");
  await form.getByLabel("Date").fill(runOn);
  await form.getByLabel("Goal time").fill("1:50:00");
  await form.getByRole("button", { name: "Save and rebuild" }).click();
  await page
    .getByRole("dialog", { name: "New plan ready to review" })
    .getByRole("button", { name: "Review and approve" })
    .click();
  const banner = page.getByRole("region", { name: "New plan" });
  await banner.getByRole("button", { name: "Approve" }).click();
  await expect(banner).toBeHidden();

  // AC3: the started weeks are those of before, with their links, states and the manual link.
  const edited = await plans();
  expect(edited.pending).toBeNull();
  expect(edited.active.event).toMatchObject({ run_on: runOn, goal_s: 6600 });
  expect(edited.active.weeks).toHaveLength(13);
  expect(started(edited)).toEqual(kept);
  await expect(
    page.getByText("Goal", { exact: true }).locator(".."),
  ).toContainText("1:50:00");
  const week = days(page, 1);
  await expect(
    week.nth(1).locator(".session:not(.session--lift)"),
  ).toContainText("Done");
  await expect(
    week.nth(1).getByRole("button", { name: /^LIFT/ }),
  ).toContainText("Done");
  await expect(week.nth(3)).toContainText("Missed");
  await expect(week.nth(4)).toContainText("Done");
  await expect(week.nth(5)).toContainText("Partial");
  await expect(days(page, 2).nth(weekday)).toContainText("Done");
  await page.goto("/activities/2002");
  await expect(
    page.getByRole("region", { name: "Linked session" }),
  ).toContainText("Linked session · manual");
});
