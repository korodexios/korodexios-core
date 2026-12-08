# Security

One setting decides how much the core protects on its own; nobody has to pick a cipher, a
key file or a timeout. This page says what each level does, where keys live, how people and
machines sign in, and what to do when a machine moves, a key is lost or a backup must come
back. `kdx doctor` checks all of it and names the one command that fixes each finding.

## The level

```bash
kdx config set core.security.level strict      # basic | standard (default) | strict
```

| | `basic` | `standard` | `strict` |
| --- | --- | --- | --- |
| console session ends after this long idle | 30 days | 30 days | 7 days |
| console session key replaced every | 90 days | 30 days | 7 days |
| a user token unused this long is switched off | never | 90 days | 30 days |
| old token keeps working after `kdx users rotate` | 7 days | 7 days | 1 day |
| config secrets sealed in `kdx.local.vault` | no | yes | yes |
| secrets in queued task payloads sealed | no | no | yes |
| backups encrypted (age) | no | no | yes |

Changing the level takes effect at once and can be undone: going to `basic` moves the sealed
secrets back into `kdx.local.yml`, going to `standard` or `strict` seals them again. The
level read from the configuration is shown by `kdx status` (`security` line); a value that
is not a level runs as `standard` and `kdx doctor` warns.

## Keys and where they live

**The master key** encrypts the secret vault. It is made the first time a secret is sealed
and kept by the best store the machine has, in this order:

| Store | Where | Note |
| --- | --- | --- |
| `systemd-creds` (Linux) | `~/.config/kdx/<name>.cred` | sealed to this machine and user; cannot be copied elsewhere |
| DPAPI (Windows) | `%APPDATA%\kdx\<name>.dpapi` | sealed to the Windows user; tested in CI on Windows |
| Keychain (macOS) | login Keychain, marker `~/.config/kdx/<name>.keychain` | tested in CI on macOS |
| file | `~/.config/kdx/<name>.key` | owner-only (0600) in an owner-only folder |

`<name>` is the project folder's name. The file that exists says which store holds the key;
nothing is configured. `kdx status` shows the store and path.

**The backup key pair** (strict only) is made by the first backup: the public recipient
`~/.config/kdx/<name>.backup.pub` and the identity `~/.config/kdx/<name>.backup.key`. A
backup run needs only the public one. The identity's 32 bytes are also the **recovery
phrase** that `kdx backup key` shows - write it down away from the machine; `kdx doctor`
asks for it until it was shown once.

**The session key ring** (`data/session.key`, owner-only) signs console sessions. It is
replaced on the level's schedule; the previous key keeps checking older sessions for one idle
period, so nobody is signed out by a rotation. It is never copied into a backup.

## What is encrypted, what is not

- **Config secrets** - any key `is_secret_key` names (`token`, `password`, `api_key`, a key a
  module declares `secret=True`) - at `standard` and `strict`: `kdx config set` and the web
  console's settings form write them sealed (AES-256-GCM, the key name bound as associated
  data) into `kdx.local.vault` beside `kdx.local.yml`. Modules read them as before. Secrets
  typed into `kdx.local.yml` by hand are reported by `kdx doctor`; `kdx secrets seal` moves
  them. `kdx secrets list` shows which keys are sealed (never the values).
- **Backups** at `strict`: every file of a copy is an age v1 file (`<name>.age`, X25519,
  ChaCha20-Poly1305). The stock tool opens them: `age -d -i <name>.backup.key FILE.age`.
- **User tokens** are stored as SHA-256 hashes only (`data/users.json`).
- **Queued task payloads** at `strict`: a value under a secret key is stored sealed in the
  queue file and opened only when a worker claims the task.
- Not encrypted: the rest of the queue, the audit log, logs and the rest of `data/`. They are owner-only
  (folders `var/` and `data/` 0700; the queue database with its `-wal`/`-shm` files 0600) and
  hold no secret by design; values under secret keys are masked in queue views and events.

## People: signing in to the console

`kdx ui` opens the console with a **one-time code** in the address (`#login=...`, 60 seconds,
single use); the page trades it for an HttpOnly, SameSite cookie and the address is clean.
No token is ever put in a URL. For another person or another device:

```bash
kdx ui link --user jana                 # prints a link with a fresh one-time code
kdx ui link --host 192.168.1.20          # a link that works from another machine on the LAN
```

The session **slides**: each day of use extends it, it ends after the level's idle time, and
it never outlives `core.ipc.ui_token_ttl` when that cap is set. A session dies with its token
(rotate or remove the user) and cannot be extended or forged by editing the cookie.

## Machines: tokens for n8n, scripts and agents

```bash
kdx users add n8n --role operator       # one named token per tool, least role
kdx users list                          # role, created, last used, from which address, state
kdx users rotate n8n                    # new token; the old one keeps working for the grace
kdx users rotate n8n --grace 2h         # a shorter grace
kdx users rotate n8n --now              # the old token stops at once (it leaked)
kdx users enable n8n                    # wake a token switched off for being unused
```

- **Last use** (time and address) is kept in memory and written to `data/users.seen.json`
  at most once a minute; a crash can lose up to that minute.
- **Sleeping tokens**: a token unused for the level's days is refused; `kdx doctor` warns 14
  days ahead and names the token; `kdx users enable NAME` wakes it.
- **Rotation grace**: after `kdx users rotate` both tokens work until the grace ends, so n8n
  and scripts can be switched without an outage; `kdx users list` and `kdx doctor` show the
  pending old token and when it was last used.
- **The shared `core.ipc.token`** is one admin password for everyone that never expires and
  that the audit log cannot tell apart. `kdx doctor` warns about it; give each person and
  tool a named user and remove it.
- **Guessing**: 20 wrong tokens from one address within a minute earn `429` for the rest of
  that minute, for every request from that address (a right guess does not stand out).

## Browser rules (sent with every answer)

| Header | In plain words |
| --- | --- |
| `Content-Security-Policy` | run scripts only from the daemon's own files (no inline script, no eval), no plugins, no foreign `<base>` or form target; frames only from itself; nobody else may frame it |
| `Cross-Origin-Opener-Policy: same-origin` | a foreign window cannot reach into a console window |
| `Cross-Origin-Resource-Policy: same-site` | a foreign site cannot embed the daemon's files and images |
| `Permissions-Policy` | no camera, microphone, location, screen capture, payment, USB, serial, Bluetooth, HID - unless a module asks (below) |
| `X-Content-Type-Options`, `X-Frame-Options`, `Referrer-Policy` | no type guessing, no framing, no address leaks |

Checked in headless Chromium: the console and the static app load with no violation, and an
injected inline script is blocked. A page a project adds must load its scripts from files.

### When a module needs the microphone or the camera

A module asks in its `kdx_module.toml`:

```toml
[ui]
permissions = ["microphone"]   # camera, microphone, geolocation, display-capture, midi ...
```

Then the daemon's own pages may use that device; other sites and uploaded files still may
not. The browser asks you once, and while the device is in use a red dot with its name sits
in the top right corner of the console; click it to stop. `kdx status` shows the line
`browser  microphone on for <module>`. A device no module asked for stays blocked even if a
page tries.

## Moving to another machine

1. Before you leave the old machine, if `kdx status` shows the master key in
   `systemd-creds`, DPAPI or the Keychain (those cannot be copied): run `kdx secrets unseal`
   (the secrets go into `kdx.local.yml` in clear text for the move).
2. Copy the project folder. With a `file` master key, also copy `~/.config/kdx/<name>.key`
   (owner-only) - or unseal as in step 1.
3. On the new machine: `kdx secrets seal` (a new master key is made in the best store there),
   then `kdx doctor`.
4. Encrypted backups: copy `~/.config/kdx/<name>.backup.key` and `.backup.pub` too, or keep
   using the recovery phrase for restores.

## A lost master key

`kdx doctor` reports `secret-vault: kdx.local.vault does not open` and the program keeps
running without those secrets. If you have the key file, put it back into `~/.config/kdx/`.
Otherwise start over: `kdx secrets reset --confirm` deletes the vault; set each secret again
with `kdx config set KEY VALUE` (they were never readable without the key).

## Restoring a backup

```bash
kdx backup restore data/backups/2026-12-08T10-00-00 /tmp/restored            # this machine
kdx backup restore COPY TARGET --key /safe/place/proj.backup.key            # a key file
kdx backup restore COPY TARGET --phrase "G7R0-0SXF-...-WM0V"                # from paper
```

The target must be new or empty. A copy that did not finish (`.kdx-incomplete`) is refused;
restore an older one. Symlinks in a copy are skipped. A typo in the phrase is caught by its
checksum group.

## What `kdx doctor` checks

| Check | Means | Fix |
| --- | --- | --- |
| `security-level` | the level is not `basic`, `standard` or `strict` | `kdx config set core.security.level standard` |
| `shared-token` | `core.ipc.token` is set | named users, then remove it |
| `token-asleep` | a token is switched off, or will be within 14 days | `kdx users enable NAME` |
| `token-rotation` | an old token still works until its grace ends | switch clients, or `kdx users rotate NAME --now` |
| `secret-vault` | secrets in clear text, or a vault that does not open | `kdx secrets seal`; see "A lost master key" |
| `backup-key` | backups are encrypted and the phrase was never shown | `kdx backup key` |

## How it was tested

- `tests/test_attacks.py` starts a real `kdx run` on 127.0.0.1 and attacks it over the
  wire: DNS rebinding, foreign Origin with the cookie, CORS, CSRF without a token, role
  climbing, token guessing, session tampering and forgery, sessions after rotation, the
  session key in backups, WebSocket cross-origin and subprotocol tokens, MCP role ceilings,
  inbound webhooks and signature replay, static path traversal and symlinks, garbage and
  oversized requests, unknown methods, slowloris and the connection cap.
- Scanners run against a test daemon: schemathesis (OpenAPI fuzzing, 737 requests, no server
  error), nuclei (info findings only), OWASP ZAP baseline and API scan (no failure; warnings:
  timestamps in answers by design, and `Cross-Origin-Resource-Policy`, since added).

## Limits

- A level change encrypts backups from the next run on; copies already made stay as they are.
- DPAPI (Windows) and the Keychain (macOS) are implemented but verified only on Linux: check
  in CI on Windows and macOS. Folder permissions on Windows rely on the user profile's ACLs.
