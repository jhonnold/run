import { afterEach, describe, expect, it, vi } from "vitest";

import { fetchHealth } from "./api";

function stubFetch(result: () => Promise<Response>): void {
  vi.stubGlobal("fetch", vi.fn(result));
}

describe("fetchHealth", () => {
  afterEach(() => {
    vi.unstubAllGlobals();
  });

  it("returns the health value", async () => {
    stubFetch(() =>
      Promise.resolve(Response.json({ status: "ok", schema_revision: "0001" })),
    );

    await expect(fetchHealth()).resolves.toEqual({
      status: "ok",
      schemaRevision: "0001",
    });
  });

  it("fails when the backend is not reachable", async () => {
    stubFetch(() => Promise.reject(new TypeError("fetch failed")));

    await expect(fetchHealth()).rejects.toThrow("not reachable");
  });

  it("fails on an error status with a non-JSON body", async () => {
    stubFetch(() =>
      Promise.resolve(new Response("Bad Gateway", { status: 502 })),
    );

    await expect(fetchHealth()).rejects.toThrow("status 502");
  });

  it("fails on a body that is not a health value", async () => {
    stubFetch(() => Promise.resolve(Response.json({ status: "maybe" })));

    await expect(fetchHealth()).rejects.toThrow("invalid response");
  });
});
