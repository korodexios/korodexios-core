# CLAUDE.md - korodexios-core

@AGENTS.md

Everything in AGENTS.md (commands, layout, rules, versioning, verification) applies. This file
adds what AGENTS.md does not say: the owner's working preferences and the project state.
Keep it short: per-release history goes to `CHANGELOG.md`, not here.

## Project in one line

Headless microkernel chassis that seeds every Korodexios project. Python >= 3.11,
runtime deps only PyYAML + rich. Console entry points: `kdx` (primary) and `korodexios`.
Version lives in `src/korodexios_core/version.py` (single source of truth).

## Working preferences

- **Terminal first.** Every capability must be fully usable from the `kdx` CLI (with
  `--json` where it fits). The web console (`kdx ui`, `modules/web_console`) is only
  an add-on layer, never the only way to do something. Audit new work for GUI-only
  paths before calling it done.
- **No TUI.** A Textual/TUI front end is explicitly not wanted.
- **Language (this project only).** The owner writes in Slovak; reply in Slovak. Every file
  of the project is English, with no exception: code, diagnostics, machine payloads, CLI text,
  public docs and internal notes. Slovak lives only in the translation catalogues and other
  deliberate i18n content (installer texts, language names, test data). Do not copy this to
  other projects.
- **i18n.** Language service `kernel/i18n.py` (stdlib only, reads `.po` directly), config key
  `core.locale`, catalogues in `src/korodexios_core/locales/` (sk is reviewed; cs, de, es, fr,
  pl are machine translations), CLI `kdx locale show|list|set|check|extract|add|todo|apply`,
  web domain `korodexios-web`. Rendering helpers (`print_section`, labels, table headers,
  static `write_line`/`write_status`, `help=`) are translated centrally; dynamic text needs
  `_t(request, "... {field}", field=x)` or `context.translate()`. After adding or changing UI
  text run `kdx locale extract`, then fill the new `msgstr` lines in `locales/sk/korodexios.po`;
  `make check` fails when the template is stale or `sk` is incomplete. Translate only what a
  person reads; never command/flag names, `--json`, logs, stderr, exit codes, the
  `[✓] [?] [!] [i]` tags or config keys. Never `git checkout` the locales folder to undo an
  extract: it discards the branch's translations.

## Releasing (owner's decision, 2026-11-30, versioning 2026-12-09)

- **One release per request.** When work the owner asked for is done and `make check` passes,
  commit it, merge it into `main`, bump the version, tag it and push, in one go; then report in
  a few plain sentences. The phases of one request are commits on its feature branch, not
  releases of their own: a plan of six phases ends in one version, not six.
- **Number by AGENTS.md "Versioning"** (MAJOR.MINOR.PATCH, 0.x rules). A release that only
  touches docs, tests or CI gets no version at all.
- A macOS CI job that got no runner is GitHub's capacity, not a fault.
- Still ask: force push, deleting or moving a published tag or branch, changing CI or release
  rules, `kdx proposal send`, and releasing anything the owner did not ask for or only called
  an idea.
- Never run `kdx service install` (registers a logon task on the owner's machine);
  offer it, do not do it unasked.
- Never commit control-plane users or the audit log (see commit f78f747); keep
  `var/` and runtime state out of git.

## Current state (2026-12-09)

- Latest release: see `CHANGELOG.md`. Per-release notes up to v0.9.24 are in the private repo
  `korodexios-core-private`, `docs-dev/STATE-HISTORY.md`.
- Open, owner decides: macOS back as a release bar (`docs/ROADMAP.md`, "Open: macOS as a
  release bar"; job `portability` runs macOS and Windows but holds no release); publishing to
  PyPI; local CI in Proxmox is only an idea (`docs-dev/IDEA-local-ci.md`).
- Not done on purpose: a lazy package `__init__` (would speed only `--version`-like calls).
- Decided: a viewer keeps seeing bus events; the CLI's PyYAML import coupling stays.

## Environment notes

- Development happens in the Debian 13 LXC `korodexios-core` (10.70.70.10,
  `~/projects/korodexios-core`); `uv` is in `~/.local/bin`. Internal notes (`docs-dev/`,
  reviews, proofs of concept) live in the private repo `korodexios-core-private` beside it,
  never in this repository. Other projects install the core from GitHub, never from here.
- The repo has a local git identity "Korodexios Engineering" (`.git/config`).
- Lessons: run `mypy` and the tests on Linux before a release (`make typecheck` also checks
  win32 and darwin); Windows-only code is type-checked, not run - say so. On a shared test
  host never kill processes or containers that are not your own; `kdx container fix` is the
  only thing that touches system ids and it always asks first.
- Docs or help that mention the CLI lead with `kdx`, not `korodexios`.
