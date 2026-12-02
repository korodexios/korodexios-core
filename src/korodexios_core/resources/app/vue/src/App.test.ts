import { flushPromises, mount } from "@vue/test-utils";
import { afterEach, beforeEach, expect, test, vi } from "vitest";

import App from "./App.vue";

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
  const wrapper = mount(App);
  for (let i = 0; i < 4; i += 1) await flushPromises();
  const areas = wrapper.findAll("[data-area]").map((node) => node.attributes("data-area"));
  expect(areas).toEqual(["home", "demo", "settings"]);
  expect(wrapper.get('[data-area="home"]').attributes("aria-current")).toBe("page");
  expect(wrapper.get('[data-testid="state"]').text()).toContain("running");
  expect(wrapper.get(".statusbar").text()).toContain("owner · admin");
  expect(wrapper.get(".statusbar").text()).toContain("1 min");
  // the module's Home card shows its value and opens its panel
  await flushPromises();
  expect(wrapper.get('[data-card="demo.count"]').text()).toContain("2");
  await wrapper.get('[data-card="demo.count"]').trigger("click");
  for (let i = 0; i < 3; i += 1) await flushPromises();
  expect(wrapper.text()).toContain("demo rows --json");
  await wrapper.get('[data-area="home"]').trigger("click");
  await flushPromises();
  await wrapper.get('[data-area="demo"]').trigger("click");
  for (let i = 0; i < 3; i += 1) await flushPromises();
  expect(wrapper.get('[data-panel="rows"]').attributes("aria-current")).toBe("page");
  expect(wrapper.text()).toContain("alpha");
  expect(wrapper.text()).toContain("beta");
  expect(window.location.hash).toBe("#/demo/rows");
});

test("the person's names and hidden areas from the shared preferences apply", async () => {
  answers["/api/v1/ui/prefs"] = {
    nav: { demo: { label: "Mine" }, home: { hidden: true }, settings: { hidden: true } },
    panels: {}, values: {}, defaults: {}, settings: {}, layout: { ribbon: "icons" },
  };
  window.location.hash = "";
  const wrapper = mount(App);
  for (let i = 0; i < 4; i += 1) await flushPromises();
  // Settings can never be hidden: it is the way back
  expect(wrapper.findAll("[data-area]").map((node) => node.text())).toEqual(["MMine", "SSettings"]);
  expect(wrapper.get(".ribbon").classes()).not.toContain("labels");
  answers["/api/v1/ui/prefs"] = { nav: {}, panels: {}, values: {}, defaults: {}, settings: {} };
});

test("a refused session shows the sign-in form instead of an error", async () => {
  vi.stubGlobal(
    "fetch",
    vi.fn(async () => new Response(JSON.stringify({ error: "token rejected" }), { status: 401 })),
  );
  const wrapper = mount(App);
  await flushPromises();
  expect(wrapper.find('input[aria-label="token"]').exists()).toBe(true);
});
