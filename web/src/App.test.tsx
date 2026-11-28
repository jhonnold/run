import { act, fireEvent, render, screen, within } from "@testing-library/react";
import { MemoryRouter } from "react-router";
import { describe, expect, it } from "vitest";

import { App } from "./App";
import { GarminError, HealthError } from "./api";
import type { GarminClient, GarminConnection, HealthClient } from "./api";

const healthy: HealthClient = () =>
  Promise.resolve({ status: "ok", schemaRevision: "0001" });

const NOT_CONNECTED: GarminConnection = {
  connected: false,
  expiresOn: null,
  daysLeft: null,
  expiresSoon: false,
};

function connectedFor(daysLeft: number, expiresOn = "2027-10-03") {
  return {
    connected: true,
    expiresOn,
    daysLeft,
    expiresSoon: daysLeft <= 14,
  } satisfies GarminConnection;
}

function garminWith(connection: GarminConnection): GarminClient {
  return { get: () => Promise.resolve(connection) };
}

interface Clients {
  getHealth?: HealthClient;
  garmin?: GarminClient;
}

function renderAt(
  path: string,
  { getHealth = healthy, garmin = garminWith(NOT_CONNECTED) }: Clients = {},
): void {
  render(
    <MemoryRouter initialEntries={[path]}>
      <App getHealth={getHealth} garmin={garmin} />
    </MemoryRouter>,
  );
}

const PAGES = [
  ["/", "Today"],
  ["/activities", "Activities"],
  ["/plan", "Plan"],
  ["/health", "Health"],
  ["/disruptions", "Disruptions"],
  ["/adjustments", "Adjustments"],
  ["/settings", "Settings"],
] as const;

function nav(name: string): HTMLElement {
  return screen.getByRole("navigation", { name });
}

describe("App", () => {
  it.each(PAGES)("shows the page of %s", async (path, title) => {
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

    renderAt("/", { getHealth });

    expect(await screen.findByRole("alert")).toHaveTextContent(
      "The backend is not reachable.",
    );
    expect(screen.queryByText("ok")).not.toBeInTheDocument();
  });
});

describe("Garmin key expiry", () => {
  it.each(PAGES)(
    "warns on %s when the key expires in 14 days",
    async (path) => {
      renderAt(path, { garmin: garminWith(connectedFor(14)) });

      const banner = await screen.findByRole("alert");
      expect(banner).toHaveTextContent(
        "Garmin key expires in 14 days · Replace key",
      );
      expect(
        within(banner).getByRole("link", { name: "Replace key" }),
      ).toHaveAttribute("href", "/settings");
    },
  );

  it.each(PAGES)(
    "does not warn on %s when the key expires in 15 days",
    async (path) => {
      const connection = Promise.resolve(connectedFor(15));
      renderAt(path, { garmin: { get: () => connection } });

      await act(() => connection);

      expect(screen.queryByText(/Garmin key expire/)).not.toBeInTheDocument();
    },
  );

  it.each([
    [1, "Garmin key expires in 1 day"],
    [0, "Garmin key expires today"],
    [-2, "Garmin key expired"],
  ])("words the warning for %i days", async (daysLeft, text) => {
    renderAt("/plan", { garmin: garminWith(connectedFor(daysLeft)) });

    expect(await screen.findByRole("alert")).toHaveTextContent(
      `${text} · Replace key`,
    );
  });
});

describe("Settings", () => {
  function garminRow(): HTMLElement {
    const title = screen.getByText("Garmin Connect · Personal API");
    const row = title.closest(".row");
    if (!(row instanceof HTMLElement)) throw new Error("No Garmin row.");
    return row;
  }

  it("shows the connected state and the expiry date", async () => {
    renderAt("/settings", { garmin: garminWith(connectedFor(309)) });

    expect(
      await screen.findByText("Connected · key expires Oct 3, 2027"),
    ).toBeInTheDocument();
    expect(within(garminRow()).getByText("Connected")).toBeInTheDocument();
    expect(garminRow()).not.toHaveClass("row--warn");
  });

  it("marks the Garmin row when the key expires soon", async () => {
    renderAt("/settings", { garmin: garminWith(connectedFor(3)) });

    await screen.findByText("Connected · key expires Oct 3, 2027");
    expect(garminRow()).toHaveClass("row--warn");
  });

  it("shows that no key is stored", async () => {
    renderAt("/settings");

    expect(await screen.findByText("No API key yet.")).toBeInTheDocument();
    expect(within(garminRow()).getByText("Not connected")).toBeInTheDocument();
  });

  it("shows an error when the connection cannot be read", async () => {
    const garmin: GarminClient = {
      get: () => Promise.reject(new GarminError("Database unavailable")),
    };

    renderAt("/settings", { garmin });

    expect(await screen.findByRole("alert")).toHaveTextContent(
      "Database unavailable",
    );
  });
});
