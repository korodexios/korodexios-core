#!/usr/bin/env node
// NOTE: scripts/ui_check.py is the maintained check (phone, tablet and desktop, bubbles); this older
// node walker is kept for a machine that has node and wants every panel visited.
//
// Visit every area and panel of the web shell in a headless browser, save a screenshot of
// each, and fail when the page logs an error, throws, or a request fails.
//
//   node scripts/ui-check.mjs "http://127.0.0.1:8765/ui/#token=..." [--out DIR]
//        [--modes light,dark,narrow] [--wait MS] [--ignore REGEX]... [--only AREA]
//
// Playwright is not a dependency of the package: install it anywhere (npm i playwright) and
// run this from that folder, or set NODE_PATH. KDX_CHROMIUM names a Chromium binary; without
// it the newest headless shell in ~/.cache/ms-playwright is used, then Playwright's default.
// Exit codes: 0 clean, 1 problems found, 2 usage or setup error.

import { createRequire } from "node:module";
import { existsSync, mkdirSync, readdirSync } from "node:fs";
import { homedir } from "node:os";
import { join, resolve } from "node:path";

const MODES = {
  light: { viewport: { width: 1400, height: 860 }, colorScheme: "light" },
  dark: { viewport: { width: 1400, height: 860 }, colorScheme: "dark" },
  narrow: { viewport: { width: 390, height: 844 }, colorScheme: "light", isMobile: true, hasTouch: true },
};

function usage(message) {
  if (message) console.error(`[!] ${message}`);
  console.error("usage: node scripts/ui-check.mjs URL [--out DIR] [--modes light,dark,narrow] [--wait MS] [--ignore REGEX] [--only AREA]");
  process.exit(2);
}

function parseArgs(argv) {
  const options = { out: "ui-check-out", modes: ["light", "dark", "narrow"], wait: 900, ignore: [], only: "" };
  const rest = [];
  for (let i = 0; i < argv.length; i += 1) {
    const arg = argv[i];
    const value = () => { if (i + 1 >= argv.length) usage(`${arg} needs a value`); i += 1; return argv[i]; };
    if (arg === "--out") options.out = value();
    else if (arg === "--modes") options.modes = value().split(",").map((m) => m.trim()).filter(Boolean);
    else if (arg === "--wait") options.wait = Number(value());
    else if (arg === "--ignore") options.ignore.push(new RegExp(value()));
    else if (arg === "--only") options.only = value();
    else if (arg === "-h" || arg === "--help") usage("");
    else if (arg.startsWith("--")) usage(`unknown option ${arg}`);
    else rest.push(arg);
  }
  if (rest.length !== 1) usage("give exactly one URL");
  for (const mode of options.modes) if (!MODES[mode]) usage(`unknown mode ${mode}; use ${Object.keys(MODES).join(", ")}`);
  if (!Number.isFinite(options.wait) || options.wait < 0) usage("--wait takes milliseconds");
  options.url = new URL(rest[0]);
  return options;
}

async function loadPlaywright() {
  try { return await import("playwright"); } catch { /* try the current folder next */ }
  try {
    const require = createRequire(join(process.cwd(), "noop.js"));
    return await import(require.resolve("playwright"));
  } catch {
    usage("Playwright not found: run 'npm i playwright' in this folder (it is not a package dependency)");
  }
  return null;
}

function findChromium() {
  if (process.env.KDX_CHROMIUM) return process.env.KDX_CHROMIUM;
  const cache = join(homedir(), ".cache", "ms-playwright");
  if (!existsSync(cache)) return undefined;
  const shells = readdirSync(cache).filter((name) => name.startsWith("chromium_headless_shell-")).sort().reverse();
  for (const name of shells) {
    const binary = join(cache, name, "chrome-headless-shell-linux64", "chrome-headless-shell");
    if (existsSync(binary)) return binary;
  }
  return undefined;
}

const safe = (text) => String(text).replace(/[^A-Za-z0-9_.-]+/g, "_");

async function checkMode(browser, mode, options, problems) {
  const context = await browser.newContext(MODES[mode]);
  const page = await context.newPage();
  let where = "boot";
  const report = (kind, text) => {
    if (options.ignore.some((pattern) => pattern.test(text))) return;
    problems.push({ mode, where, kind, text });
  };
  page.on("console", (message) => { if (message.type() === "error") report("console", message.text()); });
  page.on("pageerror", (error) => report("exception", String(error && error.stack || error)));
  page.on("requestfailed", (request) => {
    const failure = request.failure();
    if (failure && /ERR_ABORTED/.test(failure.errorText)) return; // navigation or a stream we closed
    report("request", `${request.method()} ${request.url()} ${failure ? failure.errorText : ""}`);
  });
  page.on("response", (response) => {
    if (response.status() >= 400) report("http", `${response.status()} ${response.request().method()} ${response.url()}`);
  });

  await page.goto(options.url.href);
  await page.waitForSelector("[data-area]", { timeout: 15000 }).catch(() => report("boot", "no area appeared within 15 s"));
  await page.waitForTimeout(options.wait);
  await page.screenshot({ path: join(options.out, `${mode}--start.png`) });
  // the first-run tour covers the page: look at it once, then skip it
  const skip = await page.$("[data-tour-skip]");
  if (skip) { await skip.click(); await page.waitForTimeout(200); }

  const base = `${options.url.origin}${options.url.pathname}`;
  const areaIds = await page.$$eval("[data-area]", (nodes) => [...new Set(nodes.map((n) => n.dataset.area))]);
  let shots = 1;
  for (const area of areaIds) {
    if (options.only && area !== options.only) continue;
    where = area;
    await page.evaluate((hash) => { location.hash = hash; }, `#/${encodeURIComponent(area)}`);
    await page.waitForTimeout(options.wait);
    const panels = await page.$$eval("[data-panel]", (nodes) => [...new Set(nodes.map((n) => n.dataset.panel))]);
    if (!panels.length) { await page.screenshot({ path: join(options.out, `${mode}--${safe(area)}.png`) }); shots += 1; }
    for (const panel of panels) {
      where = `${area}/${panel}`;
      await page.evaluate((hash) => { location.hash = hash; }, `#/${encodeURIComponent(area)}/${encodeURIComponent(panel)}`);
      await page.waitForTimeout(options.wait);
      await page.screenshot({ path: join(options.out, `${mode}--${safe(area)}--${safe(panel)}.png`), fullPage: mode === "narrow" });
      shots += 1;
    }
  }
  console.log(`[i] ${mode}: ${areaIds.length} areas, ${shots} screenshots (${base})`);
  await context.close();
}

async function main() {
  const options = parseArgs(process.argv.slice(2));
  options.out = resolve(options.out);
  mkdirSync(options.out, { recursive: true });
  const loaded = await loadPlaywright();
  const { chromium } = loaded.chromium ? loaded : loaded.default; // a CommonJS import arrives as default
  const executablePath = findChromium();
  const browser = await chromium.launch(executablePath ? { executablePath } : {});
  const problems = [];
  try {
    for (const mode of options.modes) await checkMode(browser, mode, options, problems);
  } finally {
    await browser.close();
  }
  for (const problem of problems) console.error(`[!] ${problem.mode} ${problem.where} ${problem.kind}: ${problem.text}`);
  console.log(problems.length ? `[!] ${problems.length} problem(s); screenshots in ${options.out}` : `[✓] no problems; screenshots in ${options.out}`);
  process.exit(problems.length ? 1 : 0);
}

main().catch((error) => { console.error(`[!] ${error && error.stack || error}`); process.exit(2); });
