export interface Health {
  status: "ok";
  schemaRevision: string;
}

export type HealthClient = () => Promise<Health>;

export class HealthError extends Error {
  override name = "HealthError";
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
  throw new HealthError("The backend returned an invalid response.");
}

export async function fetchHealth(): Promise<Health> {
  let response: Response;
  try {
    response = await fetch("/api/health");
  } catch (error) {
    throw new HealthError("The backend is not reachable.", { cause: error });
  }
  if (!response.ok) {
    throw new HealthError(
      `The backend returned status ${String(response.status)}.`,
    );
  }
  let body: unknown;
  try {
    body = await response.json();
  } catch (error) {
    throw new HealthError("The backend returned an invalid response.", {
      cause: error,
    });
  }
  return parseHealth(body);
}
