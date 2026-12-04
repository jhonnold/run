import { useEffect, useState } from "react";
import type { ReactElement } from "react";

import type { BuildsClient, PlanBuild } from "../api";

/** The most Claude calls of one plan build. */
export const MAX_TRIES = 3;

export const POLL_MS = 2000;

/**
 * The latest plan build, once this page has seen it run. While it runs, read it again every
 * 2 s; when it is ready, call `onReady`. `started` shows a build that the page just started.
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
        if (active && latest?.state === "running") {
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

/** One line on the plan build: its try, or why it failed. A ready build shows the new plan. */
export function BuildStatus({ build }: { build: PlanBuild }): ReactElement {
  if (build.state === "running") {
    const current = Math.min(build.tries.length + 1, MAX_TRIES);
    return (
      <p role="status" className="row">
        Building your plan · try {current} of {MAX_TRIES}
      </p>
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
    </section>
  );
}
