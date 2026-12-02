import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, expect, test, vi } from "vitest";

import { App } from "./App";

const answers: Record<string, unknown> = {
  "/api/v1/status": { app: { state: "running", version: "1.0.0", uptime_seconds: 75 }, modules: { total: 2 } },
  "/api/v1/whoami": { name: "owner", role: "admin" },
  "/api/v1/ui/theme": { active: "light", themes: [{ name: "light", source: "builtin" }], tokens: { bg: "#ffffff" } },
  "/api/v1/ui/prefs": { nav: {}, panels: {}, values: {}, defaults: {}, settings: {} },
  "/api/v1/ui/catalog": { commands: [] },
  "/api/v1/ui/i18n": { messages: {} },
  "/api/v1/ui/manifest": {
    version: 1,
    locale: "en",
    issues: [],
    modules: [
      {
        module: "demo",
        title: "Demo",
        icon: "",
        order: 1,
        help: "Demo rows.",
        cards: [{ id: "count", label: "Rows", source: "/api/v1/demo", path: "items.length", opens: "rows" }],
        panels: [
          {
            id: "rows",
            type: "table",
            title: "Rows",
            help: "",
            refresh: 0,
            source: "/api/v1/demo",
            path: "items",
            columns: [{ key: "name", label: "Name" }],
            terminal: "demo rows --json",
          },
        ],
      },
    ],
  },
  "/api/v1/demo": { items: [{ name: "alpha" }, { name: "beta" }] },
};

beforeEach(() => {
  vi.stubGlobal(
    "fetch",
    vi.fn(async (url: string) => {
      const key = String(url).split("?")[0];
      return new Response(JSON.stringify(answers[key] ?? {}), {
        status: key in answers ? 200 : 404,
        headers: { "Content-Type": "application/json" },
      });
    }),
  );
});

afterEach(() => vi.unstubAllGlobals());

test("draws the frame: Home first, a module area with its screen, the status bar", async () => {
  window.location.hash = "";
  const { container } = render(<App />);
  expect(await screen.findByTestId("state")).toHaveTextContent("running");
  await screen.findByText("owner · admin");
  const areas = () => [...container.querySelectorAll("[data-area]")].map((node) => node.getAttribute("data-area"));
  expect(areas()).toEqual(["home", "demo", "settings"]);
  expect(container.querySelector('[data-area="home"]')).toHaveAttribute("aria-current", "page");
  expect(container.querySelector(".statusbar")).toHaveTextContent("1 min");
  // the module's Home card shows its value and opens its panel
  await waitFor(() => expect(container.querySelector('[data-card="demo.count"]')).toHaveTextContent("2"));
  fireEvent.click(container.querySelector('[data-card="demo.count"]') as HTMLElement);
  expect(await screen.findByText("demo rows --json")).toBeInTheDocument();
  fireEvent.click(container.querySelector('[data-area="home"]') as HTMLElement);
  fireEvent.click(container.querySelector('[data-area="demo"]') as HTMLElement);
  expect(await screen.findByText("alpha")).toBeInTheDocument();
  expect(screen.getByText("beta")).toBeInTheDocument();
  expect(container.querySelector('[data-panel="rows"]')).toHaveAttribute("aria-current", "page");
  expect(window.location.hash).toBe("#/demo/rows");
});

test("the person's names and hidden areas from the shared preferences apply", async () => {
  answers["/api/v1/ui/prefs"] = {
    nav: { demo: { label: "Mine" }, home: { hidden: true }, settings: { hidden: true } },
    panels: {}, values: {}, defaults: {}, settings: {}, layout: { ribbon: "icons" },
  };
  window.location.hash = "";
  const { container } = render(<App />);
  // Settings can never be hidden: it is the way back
  expect(await screen.findByTitle("Mine")).toBeInTheDocument();
  expect([...container.querySelectorAll("[data-area]")].map((node) => node.textContent)).toEqual(["MMine", "SSettings"]);
  expect(container.querySelector(".ribbon")).not.toHaveClass("labels");
  answers["/api/v1/ui/prefs"] = { nav: {}, panels: {}, values: {}, defaults: {}, settings: {} };
});

test("a refused session shows the sign-in form instead of an error", async () => {
  vi.stubGlobal(
    "fetch",
    vi.fn(async () => new Response(JSON.stringify({ error: "token rejected" }), { status: 401 })),
  );
  render(<App />);
  expect(await screen.findByLabelText("token")).toBeInTheDocument();
});
