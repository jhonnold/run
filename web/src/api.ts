export interface Health {
  status: "ok";
  schemaRevision: string;
}

export type HealthClient = () => Promise<Health>;

export class HealthError extends Error {
  override name = "HealthError";
}

export interface GarminConnection {
  connected: boolean;
  /** The ISO date (YYYY-MM-DD) on which the key expires. */
  expiresOn: string | null;
  daysLeft: number | null;
  expiresSoon: boolean;
}

export type ConnectGarmin = (
  apiKey: string,
  expiresOn: string,
) => Promise<GarminConnection>;

export interface GarminClient {
  get: () => Promise<GarminConnection>;
  connect: ConnectGarmin;
}

export class GarminError extends Error {
  override name = "GarminError";
}

type ErrorClass = new (message: string, options?: ErrorOptions) => Error;

const INVALID = "The backend returned an invalid response.";

function errorDetail(body: unknown): string | null {
  if (
    typeof body === "object" &&
    body !== null &&
    "detail" in body &&
    typeof body.detail === "string"
  ) {
    return body.detail;
  }
  return null;
}

async function requestJson(
  path: string,
  Fail: ErrorClass,
  init?: RequestInit,
): Promise<unknown> {
  let response: Response;
  try {
    response = await fetch(path, init);
  } catch (error) {
    throw new Fail("The backend is not reachable.", { cause: error });
  }
  let body: unknown;
  try {
    body = await response.json();
  } catch (error) {
    if (!response.ok) {
      throw new Fail(`The backend returned status ${String(response.status)}.`);
    }
    throw new Fail(INVALID, { cause: error });
  }
  if (!response.ok) {
    throw new Fail(
      errorDetail(body) ??
        `The backend returned status ${String(response.status)}.`,
    );
  }
  return body;
}

function parseHealth(body: unknown): Health {
  if (
    typeof body === "object" &&
    body !== null &&
    "status" in body &&
    body.status === "ok" &&
    "schema_revision" in body &&
    typeof body.schema_revision === "string"
  ) {
    return { status: "ok", schemaRevision: body.schema_revision };
  }
  throw new HealthError(INVALID);
}

export async function fetchHealth(): Promise<Health> {
  return parseHealth(await requestJson("/api/health", HealthError));
}

function parseGarminConnection(body: unknown): GarminConnection {
  if (
    typeof body === "object" &&
    body !== null &&
    "connected" in body &&
    typeof body.connected === "boolean" &&
    "expires_on" in body &&
    (typeof body.expires_on === "string" || body.expires_on === null) &&
    "days_left" in body &&
    (typeof body.days_left === "number" || body.days_left === null) &&
    "expires_soon" in body &&
    typeof body.expires_soon === "boolean"
  ) {
    return {
      connected: body.connected,
      expiresOn: body.expires_on,
      daysLeft: body.days_left,
      expiresSoon: body.expires_soon,
    };
  }
  throw new GarminError(INVALID);
}

export async function fetchGarminConnection(): Promise<GarminConnection> {
  return parseGarminConnection(
    await requestJson("/api/garmin/connection", GarminError),
  );
}

/** Test the key against Garmin. The backend stores it only when Garmin accepts it. */
export async function connectGarmin(
  apiKey: string,
  expiresOn: string,
): Promise<GarminConnection> {
  return parseGarminConnection(
    await requestJson("/api/garmin/connection", GarminError, {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ api_key: apiKey, expires_on: expiresOn }),
    }),
  );
}

export const garminClient: GarminClient = {
  get: fetchGarminConnection,
  connect: connectGarmin,
};
