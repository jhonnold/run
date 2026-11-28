import { afterEach, describe, expect, it, vi } from "vitest";

import { connectGarmin, fetchGarminConnection, fetchHealth } from "./api";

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

describe("fetchGarminConnection", () => {
  afterEach(() => {
    vi.unstubAllGlobals();
  });

  it("returns the connection", async () => {
    stubFetch(() =>
      Promise.resolve(
        Response.json({
          connected: true,
          expires_on: "2027-10-03",
          days_left: 309,
          expires_soon: false,
        }),
      ),
    );

    await expect(fetchGarminConnection()).resolves.toEqual({
      connected: true,
      expiresOn: "2027-10-03",
      daysLeft: 309,
      expiresSoon: false,
    });
  });

  it("returns a connection with no key", async () => {
    stubFetch(() =>
      Promise.resolve(
        Response.json({
          connected: false,
          expires_on: null,
          days_left: null,
          expires_soon: false,
        }),
      ),
    );

    await expect(fetchGarminConnection()).resolves.toMatchObject({
      connected: false,
      expiresOn: null,
    });
  });

  it("fails with the detail of an error response", async () => {
    stubFetch(() =>
      Promise.resolve(
        Response.json({ detail: "Database unavailable" }, { status: 503 }),
      ),
    );

    await expect(fetchGarminConnection()).rejects.toThrow(
      "Database unavailable",
    );
  });

  it("fails on a body that is not a connection", async () => {
    stubFetch(() => Promise.resolve(Response.json({ connected: "yes" })));

    await expect(fetchGarminConnection()).rejects.toThrow("invalid response");
  });
});

describe("connectGarmin", () => {
  afterEach(() => {
    vi.unstubAllGlobals();
  });

  it("sends the key and the expiry date and returns the connection", async () => {
    const fetchMock = vi.fn(() =>
      Promise.resolve(
        Response.json({
          connected: true,
          expires_on: "2027-10-03",
          days_left: 309,
          expires_soon: false,
        }),
      ),
    );
    vi.stubGlobal("fetch", fetchMock);

    await expect(connectGarmin("my-key", "2027-10-03")).resolves.toEqual({
      connected: true,
      expiresOn: "2027-10-03",
      daysLeft: 309,
      expiresSoon: false,
    });
    expect(fetchMock).toHaveBeenCalledWith("/api/garmin/connection", {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ api_key: "my-key", expires_on: "2027-10-03" }),
    });
  });

  it("fails with the error text of a rejected key", async () => {
    stubFetch(() =>
      Promise.resolve(
        Response.json(
          { detail: "Garmin rejected this key (401)." },
          { status: 422 },
        ),
      ),
    );

    await expect(connectGarmin("bad", "2027-10-03")).rejects.toThrow(
      "Garmin rejected this key (401).",
    );
  });
});
