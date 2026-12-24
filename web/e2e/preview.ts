/**
 * Start the app with a temporary seeded database and fakes, and take screenshots of its pages.
 *
 *   npm run preview -- [options] [path...]      (the default path is /)
 *
 *   --seed "seed_x.py [args]"  one more seed from web/e2e, after seed.py. Can repeat.
 *   --env NAME=VALUE           a setting of the server, for example a job to turn on. Can repeat.
 *   --out DIR                  where the screenshots go. The default is a new temporary directory.
 *   --port N                   the default is a free port.
 *   --serve                    no screenshots without a path; the app runs until Ctrl-C.
 *   --no-build                 use web/dist as it is.
 */
import { type ChildProcess, spawn, spawnSync } from "node:child_process";
import { mkdirSync, mkdtempSync, rmSync } from "node:fs";
import { createServer } from "node:net";
import { tmpdir } from "node:os";
import { join, resolve } from "node:path";
import { setTimeout as sleep } from "node:timers/promises";
import { parseArgs } from "node:util";

import { chromium } from "@playwright/test";

import { serverEnv } from "./server-env.ts";

const ROOT = resolve(import.meta.dirname, "../..");
const SIZES = [
  { width: 1440, height: 900 },
  { width: 390, height: 844 },
];
const HEALTH_TIMEOUT_MS = 60_000;

function say(line: string): void {
  process.stdout.write(`${line}\n`);
}

/** Run a command to its end, and show its output only when it fails. */
function runToEnd(command: string, args: string[], env = process.env): void {
  const result = spawnSync(command, args, { cwd: ROOT, env, encoding: "utf8" });
  if (result.status !== 0) {
    const output = [result.stdout, result.stderr, result.error?.message];
    throw new Error(
      `${[command, ...args].join(" ")} failed:\n${output.join("\n")}`,
    );
  }
}

async function freePort(): Promise<number> {
  const probe = createServer();
  await new Promise<void>((done, fail) => {
    probe.once("error", fail);
    probe.listen(0, "127.0.0.1", done);
  });
  const address = probe.address();
  await new Promise((done) => probe.close(done));
  if (address === null || typeof address === "string")
    throw new Error("No free port.");
  return address.port;
}

/** Wait until the app answers. A server that ends first is an error. */
async function waitForHealth(url: string, app: ChildProcess): Promise<void> {
  const deadline = Date.now() + HEALTH_TIMEOUT_MS;
  while (Date.now() < deadline) {
    if (app.exitCode !== null || app.signalCode !== null)
      throw new Error("The app stopped before it was ready.");
    const ok = await fetch(`${url}/api/health`).then(
      (response) => response.ok,
      () => false,
    );
    if (ok) return;
    await sleep(200);
  }
  throw new Error("The app was not ready in time.");
}

async function takeScreenshots(
  url: string,
  paths: string[],
  out: string,
): Promise<void> {
  mkdirSync(out, { recursive: true });
  const browser = await chromium.launch();
  try {
    for (const path of paths) {
      const name =
        path.replaceAll(/[^A-Za-z0-9]+/g, "-").replaceAll(/^-|-$/g, "") ||
        "home";
      for (const viewport of SIZES) {
        const page = await browser.newPage({ viewport });
        page.on("pageerror", (error) => {
          say(`page error on ${path}: ${error.message}`);
        });
        await page.goto(new URL(path, url).href, { waitUntil: "networkidle" });
        const file = join(out, `${name}-${String(viewport.width)}.png`);
        await page.screenshot({ path: file, fullPage: true });
        say(file);
        await page.close();
      }
    }
  } finally {
    await browser.close();
  }
}

/** Stop the server's process group: `uv` starts the server as its own child. */
async function stop(app: ChildProcess): Promise<void> {
  if (app.pid === undefined || app.exitCode !== null || app.signalCode !== null)
    return;
  const ended = new Promise((done) => app.once("exit", done));
  process.kill(-app.pid, "SIGTERM");
  const late = setTimeout(() => {
    if (app.pid !== undefined) process.kill(-app.pid, "SIGKILL");
  }, 10_000);
  await ended;
  clearTimeout(late);
}

const { values, positionals } = parseArgs({
  allowPositionals: true,
  options: {
    seed: { type: "string", multiple: true, default: [] },
    env: { type: "string", multiple: true, default: [] },
    out: { type: "string" },
    port: { type: "string" },
    serve: { type: "boolean", default: false },
    "no-build": { type: "boolean", default: false },
  },
});

const interrupted = new Promise<"interrupted">((done) => {
  for (const signal of ["SIGINT", "SIGTERM", "SIGHUP"] as const)
    process.once(signal, () => {
      done("interrupted");
    });
});
const dataDir = mkdtempSync(join(tmpdir(), "run-preview-"));
let app: ChildProcess | undefined;
try {
  if (!values["no-build"]) runToEnd("npm", ["-w", "web", "run", "build"]);

  const env = {
    ...process.env,
    ...serverEnv(dataDir, "fake"),
    RUN_ADJUST_JOB: "0",
    RUN_LINK_JOB: "0",
    RUN_HEVY_SEND: "off",
    // The extra seeds import the test helpers from the repository root.
    PYTHONPATH: ROOT,
    ...Object.fromEntries(
      values.env.map((pair) => {
        const [name = "", ...value] = pair.split("=");
        return [name, value.join("=")];
      }),
    ),
  };
  for (const seed of ["seed.py", ...values.seed]) {
    const [file = "", ...args] = seed.split(" ");
    runToEnd("uv", ["run", "python", `web/e2e/${file}`, ...args], env);
  }

  const port = values.port ?? String(await freePort());
  const url = `http://127.0.0.1:${port}`;
  const uvicorn = "run uvicorn --factory run_app.app:build_app";
  app = spawn(
    "uv",
    [...uvicorn.split(" "), "--port", port, "--log-level", "warning"],
    { cwd: ROOT, env, stdio: ["ignore", "inherit", "inherit"], detached: true },
  );
  const ready = await Promise.race([waitForHealth(url, app), interrupted]);

  const paths = positionals.length === 0 && !values.serve ? ["/"] : positionals;
  if (ready !== "interrupted" && paths.length > 0) {
    const out = values.out ?? mkdtempSync(join(tmpdir(), "run-shots-"));
    await Promise.race([
      takeScreenshots(url, paths, resolve(out)),
      interrupted,
    ]);
  }
  if (ready !== "interrupted" && values.serve) {
    say(`${url} runs until Ctrl-C`);
    const ended = new Promise((done) => app?.once("exit", done));
    await Promise.race([interrupted, ended]);
  }
} catch (error) {
  process.stderr.write(
    `${error instanceof Error ? error.message : String(error)}\n`,
  );
  process.exitCode = 1;
} finally {
  if (app !== undefined) await stop(app);
  rmSync(dataDir, { recursive: true, force: true });
}
// An interrupted run can leave a browser call open.
process.exit();
