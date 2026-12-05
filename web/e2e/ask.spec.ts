import { expect, test } from "@playwright/test";
import type { APIRequestContext, Page } from "@playwright/test";

// `seed_ask.py` holds a maintenance plan with weeks 3 and 4 only. The slow fake proposer answers
// each request after 3 s, by moving week 3's Monday easy run to its Friday. The adjustment job
// is off, so only the requests change the plan. The tests run in order: the first cancels.
test.describe.configure({ mode: "serial" });

const SWAP = "Swap Thursday and Friday";

interface Row {
  id: number;
  status: string;
  kind: string | null;
  trigger: string;
  note: string | null;
  tries: number;
}

interface Session {
  id: number;
  on: string;
  run_type: string;
  distance_m: number;
}

interface PlansBody {
  active: {
    starts_on: string;
    weeks: { number: number; volume_m: number; long_run_m: number }[];
    sessions: Session[];
  };
}

/** "Mon Dec 14", as the app shows a date. */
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

function plusDays(on: string, days: number): string {
  const date = new Date(`${on}T00:00:00Z`);
  date.setUTCDate(date.getUTCDate() + days);
  return date.toISOString().slice(0, 10);
}

async function activePlan(request: APIRequestContext): Promise<PlansBody> {
  return (await (await request.get("/api/plans")).json()) as PlansBody;
}

async function adjustment(
  request: APIRequestContext,
  id: number,
): Promise<Row> {
  return (await (
    await request.get(`/api/adjustments/${String(id)}`)
  ).json()) as Row;
}

/** Ask for `text` in the dialog, and give the id of the request, which runs. */
async function ask(
  page: Page,
  request: APIRequestContext,
  text: string,
): Promise<number> {
  await page.goto("/adjustments");
  await page.getByRole("button", { name: "Ask for an adjustment" }).click();
  const dialog = page.getByRole("dialog");
  await dialog.getByLabel("What should change?").fill(text);
  await dialog.getByRole("button", { name: "Send" }).click();
  await expect(dialog.getByRole("status")).toContainText(
    "Claude is drafting a proposal",
  );
  const body = (await (await request.get("/api/adjustments")).json()) as {
    adjustments: Row[];
  };
  const running = body.adjustments.find(
    (a) => a.trigger === "request" && a.status === "running",
  );
  if (running === undefined) throw new Error("No running request.");
  expect(running.note).toBe(text);
  return running.id;
}

function logRow(page: Page) {
  return page
    .getByRole("region", { name: "Adjustment log" })
    .getByRole("row", { name: /Your request/ })
    .first();
}

test("the runner cancels a request while Claude drafts, and the plan stays as it was", async ({
  page,
  request,
}) => {
  const before = await activePlan(request);

  const id = await ask(page, request, SWAP);
  const dialog = page.getByRole("dialog");
  await dialog.getByRole("button", { name: "Cancel request" }).click();
  await expect(dialog.getByRole("status")).toHaveText(
    "Cancelled. Nothing changed.",
  );

  // The call in flight ends and counts, and its answer changes nothing.
  await expect
    .poll(async () => (await adjustment(request, id)).tries, {
      timeout: 15_000,
    })
    .toBe(1);
  expect(await adjustment(request, id)).toMatchObject({
    status: "cancelled",
    kind: null,
  });
  expect(await activePlan(request)).toEqual(before);

  await dialog.getByRole("button", { name: "Done" }).click();
  await expect(logRow(page)).toContainText(`"${SWAP}"`);
  await expect(logRow(page)).toContainText("Cancelled");
});

test("the runner asks to swap days, and the move applies at once", async ({
  page,
  request,
}) => {
  const before = await activePlan(request);
  const monday = plusDays(before.active.starts_on, 2 * 7);
  const easy = before.active.sessions.find((s) => s.on === monday);
  expect(easy).toMatchObject({ run_type: "easy", distance_m: 5000 });
  const friday = plusDays(monday, 4);

  const id = await ask(page, request, SWAP);
  const dialog = page.getByRole("dialog", { name: "Applied" });
  await expect(dialog.getByRole("status")).toContainText(
    "Applied. The plan has the change.",
  );
  await expect(
    dialog.getByRole("list", { name: "Changed sessions" }),
  ).toHaveText(`${day(monday)} Easy run → ${day(friday)}`);

  expect(await adjustment(request, id)).toMatchObject({
    status: "applied",
    kind: "minor",
    tries: 1,
    note: SWAP,
  });
  // Only the easy run moved, to Friday of its week.
  const after = await activePlan(request);
  const moved = after.active.sessions.find((s) => s.id === easy?.id);
  expect(moved).toMatchObject({ on: friday, run_type: "easy" });
  expect(after.active.sessions.filter((s) => s.id !== easy?.id)).toEqual(
    before.active.sessions.filter((s) => s.id !== easy?.id),
  );

  await dialog.getByRole("button", { name: "Done" }).click();
  await expect(logRow(page)).toContainText("MINOR");
  await expect(logRow(page)).toContainText(`"${SWAP}"`);
  await expect(logRow(page)).toContainText("Applied");
});
