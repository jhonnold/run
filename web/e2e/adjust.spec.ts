import { expect, test } from "@playwright/test";
import type { APIRequestContext } from "@playwright/test";

// `seed_adjust.py` holds a maintenance plan whose threshold run and easy run of the last days
// were missed. The trigger check at startup adjusts the plan once, with the fake proposer: it
// moves week 3's Monday easy run to Friday. The tests only read, in order.
test.describe.configure({ mode: "serial" });

interface Row {
  status: string;
  kind: string | null;
  trigger: string;
  trigger_run_type: string | null;
  reason: string;
  tries: number;
  sessions_changed: number;
  changes: { before: { on: string }; after: { on: string } }[];
}

interface LogBody {
  adjustments: Row[];
  calls_7_days: number;
}

interface PlansBody {
  active: {
    weeks: { number: number; starts_on: string }[];
    sessions: { on: string; run_type: string; distance_m: number }[];
  };
}

const REASON =
  "Moved Monday's easy run to Friday to keep the week balanced after the missed threshold run.";

/** "Mon Dec 7", as the log shows a date. */
function day(on: string): string {
  return new Intl.DateTimeFormat("en-US", {
    weekday: "short",
    month: "short",
    day: "numeric",
    timeZone: "UTC",
  })
    .format(new Date(`${on}T00:00:00Z`))
    .replace(",", "");
}

/** The log once the startup check has finished its one adjustment. */
async function finishedLog(request: APIRequestContext): Promise<LogBody> {
  let log: LogBody = { adjustments: [], calls_7_days: 0 };
  await expect
    .poll(
      async () => {
        log = (await (await request.get("/api/adjustments")).json()) as LogBody;
        return log.adjustments.map((row) => row.status);
      },
      { timeout: 15_000 },
    )
    .toEqual(["applied"]);
  return log;
}

test("a missed threshold run gives one minor adjustment that applies at once, and the missed easy run none", async ({
  page,
  request,
}) => {
  const log = await finishedLog(request);
  const [row] = log.adjustments;
  expect(row).toMatchObject({
    kind: "minor",
    trigger: "missed",
    trigger_run_type: "threshold",
    reason: REASON,
    tries: 1,
    sessions_changed: 1,
  });
  // The missed easy run made no call: one call this week, for the threshold run.
  expect(log.calls_7_days).toBe(1);
  const change = row?.changes[0];
  expect(change).toBeDefined();
  const [from, to] = [change?.before.on ?? "", change?.after.on ?? ""];

  await page.goto("/adjustments");
  await expect(page.getByText("Claude calls this week: 1")).toBeVisible();
  const table = page
    .getByRole("region", { name: "Adjustment log" })
    .getByRole("table");
  const rows = table.getByRole("row");
  // The header row and one adjustment.
  await expect(rows).toHaveCount(2);
  const adjustment = rows.nth(1);
  for (const text of [
    "MINOR",
    "Missed threshold run",
    `${day(from)} Easy run → ${day(to)}`,
    REASON,
    "Applied",
  ]) {
    await expect(adjustment).toContainText(text);
  }
  await expect(adjustment.getByRole("cell").nth(4)).toHaveText("1");
  await expect(table).not.toContainText("Missed easy run");
  await expect(
    page.getByRole("region", { name: "Trigger limits" }),
  ).toContainText("24 s/mi");
});

test("the week has changed: week 3's easy run is on Friday", async ({
  page,
  request,
}) => {
  await finishedLog(request);
  const plans = (await (await request.get("/api/plans")).json()) as PlansBody;
  const week3 = plans.active.weeks.find((week) => week.number === 3);
  const monday = new Date(`${week3?.starts_on ?? ""}T00:00:00Z`);
  const friday = new Date(monday.getTime() + 4 * 86_400_000)
    .toISOString()
    .slice(0, 10);
  const easy = plans.active.sessions.filter((s) => s.run_type === "easy");
  expect(easy.map((s) => s.on)).toContain(friday);
  expect(easy.map((s) => s.on)).not.toContain(week3?.starts_on);

  await page.goto("/plan");
  const days = page
    .getByRole("region", { name: "Detail window" })
    .getByRole("region", { name: "Week 3" })
    .getByRole("listitem");
  await expect(days.nth(0)).toContainText("Rest");
  await expect(days.nth(4)).toContainText("Easy run");
});

test("the review of the linked long run says that no trigger fired and why", async ({
  page,
}) => {
  await page.goto("/activities/5");
  const check = page.getByRole("region", { name: "Adjustment check" });
  await expect(check).toContainText("No trigger fired");
  await expect(check).toContainText("in or slower than the easy zone");
  await expect(check).toContainText("so the plan is unchanged");
});
