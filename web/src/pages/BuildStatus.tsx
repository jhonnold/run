import { useEffect, useState } from "react";
import type { ReactElement } from "react";

import type { BuildsClient, PlanBuild } from "../api";

/** The most Claude calls of one plan build. */
export const MAX_TRIES = 3;

export const POLL_MS = 2000;

/**
 * The first day of the replan that built the pending plan, an ISO date; null when that plan is
 * not a replan or no plan waits. The days before it stay as they are.
 */
export function useReplanFrom(
  builds: BuildsClient,
  pendingId: number | null,
): string | null {
  const [replan, setReplan] = useState<{ planId: number; from: string } | null>(
    null,
  );
  useEffect(() => {
    if (pendingId === null) return;
    let active = true;
    builds.latest().then(
      (build) => {
        const planId = build?.planId ?? null;
        const from = build?.replanFrom ?? null;
        if (active && planId !== null && from !== null) {
          setReplan({ planId, from });
        }
      },
      () => undefined,
    );
    return () => {
      active = false;
    };
  }, [builds, pendingId]);
  return replan !== null && replan.planId === pendingId ? replan.from : null;
}

/**
 * The latest plan build, once this page has seen it run, or when it failed: its failures stay
 * on view after a reload. While it runs, read it again every 2 s; when it is ready, call
 * `onReady`. `started` shows a build that the page just started.
 */
export function useBuild(
  client: BuildsClient,
  onReady: () => void,
): { build: PlanBuild | null; started: (build: PlanBuild) => void } {
  const [build, setBuild] = useState<PlanBuild | null>(null);
  const [watched, setWatched] = useState(false);

  useEffect(() => {
    let active = true;
    client.latest().then(
      (latest) => {
        if (active && latest !== null && latest.state !== "ready") {
          setBuild(latest);
          setWatched(true);
        }
      },
      () => undefined,
    );
    return () => {
      active = false;
    };
  }, [client]);

  useEffect(() => {
    if (build?.state !== "running") return;
    let active = true;
    const timer = setTimeout(() => {
      client.latest().then(
        (latest) => {
          if (!active) return;
          setBuild(latest);
          if (latest?.state === "ready") onReady();
        },
        () => {
          // Try again on the next tick.
          if (active) setBuild({ ...build });
        },
      );
    }, POLL_MS);
    return () => {
      active = false;
      clearTimeout(timer);
    };
  }, [client, build, onReady]);

  return {
    build: watched ? build : null,
    started: (next) => {
      setBuild(next);
      setWatched(true);
    },
  };
}

interface BuildStatusProps {
  build: PlanBuild;
  /** Show the build in its dialog. */
  onOpen: () => void;
}

/** One line on the plan build: its try, or why it failed. A ready build shows the new plan. */
export function BuildStatus({ build, onOpen }: BuildStatusProps): ReactElement {
  const open = (
    <button type="button" className="link-button" onClick={onOpen}>
      Show each try
    </button>
  );
  if (build.state === "running") {
    const current = Math.min(build.tries.length + 1, MAX_TRIES);
    return (
      <div className="row">
        <span role="status">
          Building your plan · try {current} of {MAX_TRIES}
        </span>
        {open}
      </div>
    );
  }
  if (build.state === "ready") return <></>;
  const failures = build.tries.at(-1)?.failures ?? [];
  return (
    <section className="row row--warn" aria-label="Plan build">
      <div className="row__text">
        <span className="row__title">
          {build.error ?? `No valid plan after ${String(MAX_TRIES)} tries`}
        </span>
        {failures.map((failure, index) => (
          <span key={index} className="muted plan-error">
            {failure.detail}
          </span>
        ))}
      </div>
      {open}
    </section>
  );
}
