import { fireEvent, render, screen, within } from "@testing-library/react";
import { MemoryRouter } from "react-router";
import { describe, expect, it } from "vitest";

import { App } from "./App";
import { HealthError } from "./api";
import type { HealthClient } from "./api";

const healthy: HealthClient = () =>
  Promise.resolve({ status: "ok", schemaRevision: "0001" });

function renderAt(path: string, getHealth: HealthClient = healthy): void {
  render(
    <MemoryRouter initialEntries={[path]}>
      <App getHealth={getHealth} />
    </MemoryRouter>,
  );
}

function nav(name: string): HTMLElement {
  return screen.getByRole("navigation", { name });
}

describe("App", () => {
  it.each([
    ["/", "Today"],
    ["/activities", "Activities"],
    ["/plan", "Plan"],
    ["/health", "Health"],
    ["/disruptions", "Disruptions"],
    ["/adjustments", "Adjustments"],
    ["/settings", "Settings"],
  ])("shows the page of %s", async (path, title) => {
    renderAt(path);

    expect(
      await screen.findByRole("heading", { level: 1, name: title }),
    ).toBeInTheDocument();
  });

  it("shows the not-found page for an unknown route", () => {
    renderAt("/no/such/page");

    expect(
      screen.getByRole("heading", { level: 1, name: "Page not found" }),
    ).toBeInTheDocument();
  });

  it("has seven entries in the side navigation and four tabs", () => {
    renderAt("/");

    expect(within(nav("Main")).getAllByRole("link")).toHaveLength(7);
    expect(
      within(nav("Tabs"))
        .getAllByRole("link")
        .map((link) => link.textContent),
    ).toEqual(["Today", "Activities", "Plan", "Health"]);
  });

  it("marks the current page in the navigation", () => {
    renderAt("/plan");

    for (const name of ["Main", "Tabs"]) {
      const links = within(nav(name));
      expect(links.getByRole("link", { name: "Plan" })).toHaveAttribute(
        "aria-current",
        "page",
      );
      expect(links.getByRole("link", { name: "Today" })).not.toHaveAttribute(
        "aria-current",
      );
    }
  });

  it("opens the menu and closes it when an entry opens its page", () => {
    renderAt("/");
    const open = screen.getByRole("button", { name: "Open menu" });
    expect(open).toHaveAttribute("aria-expanded", "false");
    expect(
      screen.queryByRole("navigation", { name: "Menu" }),
    ).not.toBeInTheDocument();

    fireEvent.click(open);

    expect(open).toHaveAttribute("aria-expanded", "true");
    fireEvent.click(
      within(nav("Menu")).getByRole("link", { name: "Settings" }),
    );

    expect(
      screen.getByRole("heading", { level: 1, name: "Settings" }),
    ).toBeInTheDocument();
    expect(
      screen.queryByRole("navigation", { name: "Menu" }),
    ).not.toBeInTheDocument();
  });

  it("closes the menu with its close button and with Escape", () => {
    renderAt("/");

    fireEvent.click(screen.getByRole("button", { name: "Open menu" }));
    fireEvent.click(screen.getByRole("button", { name: "Close menu" }));
    expect(
      screen.queryByRole("navigation", { name: "Menu" }),
    ).not.toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: "Open menu" }));
    fireEvent.keyDown(document, { key: "Escape" });
    expect(
      screen.queryByRole("navigation", { name: "Menu" }),
    ).not.toBeInTheDocument();
  });

  it("shows the health value from the backend on Today", async () => {
    renderAt("/");

    expect(await screen.findByText("ok")).toBeInTheDocument();
    expect(screen.getByText(/schema 0001/)).toBeInTheDocument();
  });

  it("shows an error and no value when the backend is down", async () => {
    const getHealth: HealthClient = () =>
      Promise.reject(new HealthError("The backend is not reachable."));

    renderAt("/", getHealth);

    expect(await screen.findByRole("alert")).toHaveTextContent(
      "The backend is not reachable.",
    );
    expect(screen.queryByText("ok")).not.toBeInTheDocument();
  });
});
