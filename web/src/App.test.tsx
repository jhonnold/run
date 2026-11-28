import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import { App } from "./App";
import { HealthError } from "./api";
import type { HealthClient } from "./api";

describe("App", () => {
  it("shows the health value from the backend", async () => {
    const getHealth: HealthClient = () =>
      Promise.resolve({ status: "ok", schemaRevision: "0001" });

    render(<App getHealth={getHealth} />);

    expect(await screen.findByText("ok")).toBeInTheDocument();
    expect(screen.getByText(/schema 0001/)).toBeInTheDocument();
  });

  it("shows an error and no value when the backend is down", async () => {
    const getHealth: HealthClient = () =>
      Promise.reject(new HealthError("The backend is not reachable."));

    render(<App getHealth={getHealth} />);

    expect(await screen.findByRole("alert")).toHaveTextContent(
      "The backend is not reachable.",
    );
    expect(screen.queryByText("ok")).not.toBeInTheDocument();
  });
});
