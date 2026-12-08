# Hermes Integration

> Status: describes the actual repository state. Sections marked **Not
> implemented yet** are tracked by the linked issue; everything else
> reflects `modules/hermes/module.sh` as it exists today.
>
> For a single end-to-end deployment runbook (prerequisites, paths,
> permissions, service persistence, logs, upgrades, rollback, removal
> boundaries, and an OMES-vs-Hermes responsibility table) that summarizes
> and cross-links this document's module-level detail, see
> [docs/hermes-deployment-guide.md](hermes-deployment-guide.md) — the
> authoritative reference for issue
> [#86](https://github.com/ahliweb/omes/issues/86). This document remains
> the detailed module reference the guide's summaries link back to.
>
> This document covers the `hermes` module (part 1, issue
> [#11](https://github.com/ahliweb/omes/issues/11)) and the
> `hermes-gateway`/`hermes-gateway-system` modules (part 2, issue
> [#12](https://github.com/ahliweb/omes/issues/12), sections 11+).
> Telegram-specific security guidance lives in
> [`docs/telegram-security.md`](./telegram-security.md) (issue
> [#13](https://github.com/ahliweb/omes/issues/13)).
>
> OMES is an independent, MIT-licensed, Omarchy-inspired compatibility
> layer. It is not official Omarchy and Hermes Agent is a separate upstream
> project (nousresearch.com) that OMES installs and configures, not
> something OMES authors.
>
> For the runtime-neutral contract OMES needs from any agent runtime
> (install, preflight, verify, service, health, provenance, backup,
> rollback) and how Hermes fulfils it today, see
> [docs/agent-runtime-boundary.md](agent-runtime-boundary.md) and
> [ADR-0013](adr/0013-agent-runtime-boundary.md) (issue
> [#85](https://github.com/ahliweb/omes/issues/85)).
>
> `modules/hermes/module.sh` also records runtime version/compatibility
> evidence (`omes health versions`, issue #83; see
> [docs/compatibility-evidence.md](./compatibility-evidence.md)) at
> apply time and on `omes doctor`, and installer/package-manager
> supply-chain provenance (`omes audit provenance`, issue #84; see
> [docs/provenance.md](./provenance.md)) at install time - both are
> additive read-only reports layered on top of the module contract
> described below, not a change to what `module_apply`/`module_verify`
> require to succeed.

## 1. What the `hermes` module does

`modules/hermes/module.sh` (`MODULE_SCOPE=user`) installs the Hermes Agent
CLI for the invoking user by downloading and running the upstream installer,
then does the minimum additional wiring needed for the `hermes` command to
be usable in future shells: a managed `PATH` snippet, and an empty,
mode-`0600` `$HERMES_HOME/.env` if one does not already exist.

It follows the standard OMES module lifecycle (`docs/architecture.md`
§4): `module_check` (read-only preflight), `module_apply` (idempotent
install + wiring), `module_verify` (proves `hermes --version` and `hermes
doctor` both succeed), `module_rollback` (best-effort undo of OMES's own
wiring only).

## 2. Install model

**Contract: per-user only, never root.** Hermes installs entirely within
the invoking user's `$HOME` (`~/.hermes/hermes-agent/` for its code,
`~/.local/bin/hermes` for the binary). `MODULE_SCOPE="user"` means the OMES
module runner refuses to run it as root (exit 5), and `module_check` itself
additionally refuses and logs:

```text
[omes] ERROR hermes: must not run as root - Hermes installs per-user; re-run as the target user without sudo (see docs/hermes-integration.md)
```

This is a hard invariant, not a default that can be overridden with a flag
— see `docs/security.md` §1 ("Hermes runtime user").

**Supply chain.** OMES never pipes the upstream installer directly into a
shell (`curl | bash`). `module_apply`:

1. Downloads `https://hermes-agent.nousresearch.com/install.sh` (override
   for testing only via `OMES_HERMES_INSTALLER_URL`) to a private temp file
   with `curl -fsSL <url> -o <tmpfile>`.
2. Automatically resolves the expected SHA-256 for supported baselines (or operator override
   via `OMES_HERMES_INSTALLER_SHA256`). For the supported release
   **v2026.9.24** (v0.21.5), the verified installer SHA-256 is
   `0fbf2969c12b9ef9c90b81519814865faa9ee4e22056e2a9a4d0b1d5e59966e8`.
3. Verifies the downloaded file's SHA-256 before execution. If a mismatch is detected,
   or if an unmapped/untrusted baseline is requested without an explicit digest or explicit
   `OMES_HERMES_ALLOW_UNVERIFIED_INSTALLER=1` development override, installation
   **fails closed** with **no execution**, records provenance, and exits non-zero (issue #170).
4. Runs the verified temp file with an explicit `HERMES_HOME=<resolved
   home>` environment variable (and `--branch "$OMES_HERMES_VERSION"` when
   `OMES_HERMES_VERSION` is set), then deletes the temp file.

This satisfies ADR-0006 and the "no `curl | bash` inside a module"
invariant in `docs/architecture.md` §10.

## 3. `HERMES_HOME` and profile layout

- Default: `~/.hermes` (the upstream default, unchanged).
- Override: set `OMES_HERMES_HOME` before running `omes install` to give a
  profile its own isolated Hermes instance (e.g. a second, differently
  configured Hermes identity on the same host). The module resolves
  `HERMES_HOME` once per `module_apply`/`module_verify` call and exports it
  for the rest of that `omes` process, so later modules in the same run
  (e.g. `hermes-gateway`, issue #12) see the same value.
- OMES does **not** create or manage multiple named profiles itself; a
  distinct `HERMES_HOME` value per invocation *is* the profile mechanism,
  exactly as upstream Hermes defines it. Running `omes install --profile
  hermes` twice with two different `OMES_HERMES_HOME` values produces two
  independent Hermes installs under the same OS user.

## 4. What OMES manages vs. what the operator manages

| Path | Managed by | Notes |
|---|---|---|
| `~/.hermes/hermes-agent/`, `~/.local/bin/hermes` | The upstream Hermes installer (invoked by OMES) | OMES does not vendor or modify this code; `module_rollback` never deletes it. |
| `$HERMES_HOME/config.yaml` | The operator, via `hermes config set <key> <value>` | OMES never writes this file directly. |
| `$HERMES_HOME/.env` | OMES creates it (empty, mode `0600`) **only if absent**; the operator fills in secrets | OMES never overwrites an existing `.env`, never reads secret values out of it, and never writes a provider or Telegram credential into it. **Not** registered via `omes_manage_path`: unlike every other path in this table, `.env` is never backed up, never restored, and never deleted by `module_rollback` — it is deliberately outside the backup/restore/uninstall system entirely, so a live secret is never copied into `<state-dir>/backups/`. See §5. |
| `${XDG_DATA_HOME:-~/.local/share}/omes/hermes-path.sh` | OMES (fully) | A small, marker-commented snippet exporting `PATH="$HOME/.local/bin:$PATH"` when not already present. Overwritten idempotently on every `module_apply`. |
| `~/.bashrc`, `~/.profile` | OMES appends one marker-delimited block sourcing the snippet above; the rest of the file is the operator's | Backed up (via `omes_manage_path`) before the first append; a file that already contains the marker block is left untouched on re-run. |
| Provider/model configuration (LLM API keys, `hermes model`) | The operator, entirely | See §5 — OMES never automates this. |

## 5. Secret boundaries: provider setup is never automated

**OMES never writes a provider API key, Telegram bot token, or any other
credential into `.env` or anywhere else.** `module_apply` only ever
*creates an empty* `.env` file (mode `0600`) when one does not already
exist, so a fresh install has a secrets file with the right permissions
ready for the operator to populate — it never contains a real or
placeholder-real-looking secret written by OMES itself.

**`.env` is never backed up, restored, or deleted by OMES.** Every other
path this module touches is registered via `omes_manage_path`, which makes
`lib/omes/backup.sh` copy it into `<state-dir>/backups/<timestamp>/` before
each apply so it can be restored or removed later (`docs/architecture.md`
§4.6, §7). `.env` is the one deliberate exception: it is created/mode-fixed
directly, without ever calling `omes_manage_path` on it. This means:

- `omes install`/`omes update` never copies a live secret into a backup
  directory.
- `omes restore` never overwrites an operator's current `.env` with an old
  one, and never needs to (there is nothing to restore it *from*).
- `module_rollback` (`omes uninstall`) never deletes `.env` — rotating or
  removing a Telegram/provider credential is always the operator's own
  action, never a side effect of OMES rollback.

This is a hard rule, not a default: it applies to every OMES module that
touches a Hermes secrets file (see issue #12 for the gateway and issue #13
for Telegram allowlist tooling), and CI/test coverage in
`tests/unit/hermes.bats` and `tests/integration/hermes.bats` asserts that
no backup session ever contains a file named `.env`.

Provider and model configuration is entirely a manual, documented, operator
action, using the Hermes CLI directly:

```console
$ hermes config set provider.name <provider>
$ hermes model                      # interactive model picker / current model
$ $EDITOR "$HERMES_HOME/.env"       # add e.g. ANTHROPIC_API_KEY=... yourself
```

This is deliberate: embedding a credential-writing step in an installer
module would mean OMES scripts handle plaintext secrets, and would give any
`omes install` run the ability to silently overwrite operator-managed
credentials. Neither is acceptable per `docs/security.md` §5. Telegram bot
token handling specifically is documented in
[`docs/telegram-security.md`](./telegram-security.md) (issue #13).

## 6. The doctor gate

`module_verify` treats `hermes doctor` as the authoritative proof that the
install actually works, not just that the binary exists:

1. `hermes --version` must succeed; its output is logged. Failure here
   fails verification immediately (exit 7) — the binary is missing or
   broken regardless of what `doctor` would say.
2. `hermes doctor` is then run. Its exit code decides the result:
   - **Non-zero exit (`FAIL`)** → `module_verify` fails, and the doctor
     output is logged at `ERROR` level in full so the operator sees exactly
     what to fix, instead of a generic "verification failed" message.
   - **Zero exit with `WARN` somewhere in its output** → `module_verify`
     still succeeds, but the output is logged at `WARN` level so the
     warning is visible in `omes install`'s output and in the log file, not
     silently swallowed.
   - **Zero exit, no `WARN`** → logged at `INFO` level; nothing further to
     do.

This means `omes install --profile hermes` failing with exit 7 always means
"look at the `hermes doctor` output printed above it," not an opaque
failure.

### 6.1 Ollama, when configured

`modules/hermes/module.sh` also defines an additive, advisory
`module_doctor` hook (read by `omes doctor`, see `bin/omes`'s
`cmd_doctor`): when Ollama looks configured for this install
(`OMES_OLLAMA_ENABLED=1`, or the `ollama` binary is present *and*
`OMES_OLLAMA_MODEL` is set), it runs the layered Ollama health check
(`omes health ollama`, issue [#71](https://github.com/ahliweb/omes/issues/71))
and reports a one-line `ready=.../service=.../model=...` summary. This
never fails `module_verify` itself — an unhealthy Ollama surfaces as a
`WARN` in `omes doctor`'s output, not a `FAIL`, since Ollama is optional
and orthogonal to whether Hermes itself installed correctly. See
[docs/ollama.md](ollama.md) for the full layered contract, profiles, and
remediation guidance.

## 7. Idempotency

Re-running `omes install --profile hermes` (or `--module hermes`) against an
already-applied host:

- Does **not** re-download or re-run the installer when a `hermes` binary
  is already present and runnable (`hermes --version` succeeds), unless
  `OMES_HERMES_VERSION` is set and does not match the installed version's
  output — in which case the installer runs again to bring the host to the
  pinned version.
- Does **not** duplicate the `~/.bashrc`/`~/.profile` marker block (checked
  by the marker's presence before appending).
- Does **not** overwrite an existing `$HERMES_HOME/.env` (checked by file
  existence before creating).
- Leaves `module.hermes.status=applied` and re-runs `module_verify`
  regardless, so a doctor regression is still caught on every run.

## 8. Rollback

`module_rollback` is invoked by `omes uninstall`/`omes restore`, or
explicitly by an operator recovering from a `failed` state — never
automatically mid-`install` (see `docs/architecture.md` §3.2). It removes
only what OMES itself created:

- The managed PATH snippet file.
- The marker-delimited block it appended to `~/.bashrc`/`~/.profile`
  (everything else in those files is left untouched).
- The `module.hermes.home` state key.

It **never** deletes `$HERMES_HOME` or `~/.local/bin/hermes` — that is
real Hermes data and the operator's install, not something OMES has enough
information to safely destroy (config, secrets, session history, skills).
In particular, `$HERMES_HOME/.env` is never touched by rollback (it was
never registered as a managed path in the first place — see §4/§5), so
rollback cannot delete an operator's Telegram/provider credentials as a
side effect. Instead, it prints the exact command a human would run to
fully remove Hermes themselves:

```text
[omes] WARN hermes: to fully remove Hermes yourself, run: rm -rf '/home/<user>/.hermes' "$HOME/.local/bin/hermes"
```

## 9. Environment variables this module reads

| Variable | Purpose | Default |
|---|---|---|
| `OMES_HERMES_HOME` | Overrides `HERMES_HOME` for this install | `~/.hermes` |
| `OMES_HERMES_VERSION` | Pins the installed version (passes `--branch <version>` to the upstream installer); a mismatch triggers re-install | unset (accept whatever the installer provides; recommends `v2026.9.24`) |
| `OMES_HERMES_INSTALLER_SHA256` | Verifies the downloaded installer's integrity before executing it (overriding default baseline) | auto-resolved to verified digest (`0fbf2969c12b9ef9c90b81519814865faa9ee4e22056e2a9a4d0b1d5e59966e8` for `v2026.9.24`); fail-closed if unmapped |
| `OMES_HERMES_ALLOW_UNVERIFIED_INSTALLER` | Explicitly permits unverified execution for unmapped custom/testing baselines | `0` (fail closed by default; requires `1` for unverified test builds) |
| `OMES_HERMES_INSTALLER_URL` | Overrides the installer URL | `https://hermes-agent.nousresearch.com/install.sh` (testing only; not a documented operator knob) |

## 10. Status (part 1 / `hermes` module)

`omes doctor`/`omes update` are implemented first-class CLI commands (issue
#14; `bin/omes`'s `cmd_doctor`/`cmd_update`) — `omes doctor` runs this
module's `module_verify` for every host where `hermes` is recorded as
applied. `omes uninstall`/`omes restore` are implemented (issue #10,
`lib/omes/restore.sh`), so this module's `module_rollback` is reachable via
`omes uninstall --module hermes` in addition to being callable directly.
Nothing in part 1 is outstanding.

<!-- OMES-MERMAID: docs/hermes-integration.md -->

## Visual summary (part 1)

```mermaid
flowchart LR
    OMES[OMES module] --> Install[Install or update Hermes]
    Install --> Profile[Profile and home layout]
    Profile --> Doctor[Doctor gate]
    Doctor --> Operator[Operator configures providers]
    Operator --> Runtime[Hermes runtime]
```

---

# Part 2: `hermes-gateway` and `hermes-gateway-system`

> Covers issue [#12](https://github.com/ahliweb/omes/issues/12):
> `modules/hermes-gateway/module.sh` (`MODULE_SCOPE=user`, the default
> path, wired into `profiles/server.profile` and `profiles/hermes.profile`)
> and `modules/hermes-gateway-system/module.sh` (`MODULE_SCOPE=root`,
> opt-in only, not wired into any profile file).
>
> **Why two modules, not one with a flag:** `OMES_GATEWAY_MODE=user|system`
> exists as documented intent and as a guard (the user-mode module refuses
> outright if `OMES_GATEWAY_MODE=system` is set — see §12.2), but it cannot
> be the *only* thing that decides which module runs, because
> `MODULE_SCOPE` is a single fixed value read once when a module is loaded
> (`docs/architecture.md` §4.5), and the runner refuses (exit 5) to run a
> `root`-scope module as non-root or a `user`-scope module as root. A
> single module cannot legitimately serve both privilege levels, so the
> system path lives in its own module, `modules/hermes-gateway-system/`,
> exactly as the issue brief anticipated as an acceptable design ("if that
> is cleaner under the scope contract, and say so in the PR" — this is
> that note).

## 11. User vs. system: decision table

| | **User mode (default)** — `modules/hermes-gateway` | **System mode (opt-in)** — `modules/hermes-gateway-system` |
|---|---|---|
| Applied via | `omes install --profile server` / `--profile hermes` (wired in by default) | `sudo omes install --module hermes-gateway-system` (never wired into a profile; explicit opt-in only) |
| Runs as | The invoking user, via `systemctl --user` | Root runs the *installation* step only; the resulting system unit runs the gateway process under a dedicated, non-root service account (never root — this module refuses outright to target the root account, see §12.5) |
| Best for | A workstation/desktop with an interactive login session, or a server where the operator is comfortable relying on `loginctl enable-linger` for persistence | A headless server/VPS where no user is expected to stay "logged in," or where gateway lifecycle should be independent of any one account's session |
| Reboot/logout survival | Survives reboot once enabled (`systemctl --user enable`); survives **logout** only if lingering is enabled (§12.3) — without it, the `--user` service manager itself stops when the last session for that user ends | Survives reboot and logout unconditionally — a system unit has no session dependency at all |
| Privilege footprint | Never root at any point | Root is used only for the one-time `hermes gateway install --system` + systemd wiring step; the running gateway process itself is not root |
| Logs | `journalctl --user -u hermes-gateway -f` | `journalctl -u hermes-gateway -f` |
| Status | `systemctl --user status hermes-gateway`, `hermes gateway status` | `systemctl status hermes-gateway`, `sudo -u <user> hermes gateway status` (the CLI belongs to the target user, not root) |
| Restart | `systemctl --user restart hermes-gateway` | `sudo systemctl restart hermes-gateway` |
| Rollback | `module_rollback` stops/disables the `--user` unit, removes OMES's drop-in, disables lingering **only if OMES itself enabled it** (state-tracked) | `module_rollback` stops/disables the system unit and removes OMES's drop-in |

**Recommendation:** start with user mode. It is the default in every
profile that includes the gateway, needs no extra flags, and is what the
architecture's "least privilege by default" posture (`docs/security.md`
§1) prefers. Reach for system mode only when the workstation-vs-server
trade-off above genuinely calls for it (a headless box where you do not
want gateway uptime tied to any one login session).

## 12. User mode (`modules/hermes-gateway`)

### 12.1 What `module_apply` does

1. Ensures `~/.local/bin` is on `PATH` for the rest of the run (same
   runtime-PATH mechanism as the `hermes` module).
2. Runs `hermes gateway install`.
3. Writes an OMES-managed systemd `--user` drop-in at
   `~/.config/systemd/user/hermes-gateway.service.d/omes-path.conf`
   (registered via `omes_manage_path`, so it is backed up before every
   overwrite) containing an explicit `Environment=PATH=...`. A `--user`
   unit does **not** inherit an interactive shell's `PATH`, so without
   this drop-in the gateway process may not find `node`, `ffmpeg`, or
   other tools it shells out to. Set `OMES_HERMES_GATEWAY_EXTRA_PATH`
   (colon-separated directories, e.g. wherever `nvm`/`fnm` or a
   manually-installed `ffmpeg` actually live) before running `omes
   install` to have those directories prepended into the drop-in's
   `PATH=` value; the module has no way to auto-discover them.
4. `systemctl --user daemon-reload`, then `systemctl --user enable --now
   hermes-gateway`.
5. On a headless/server host only (detected via
   `lib/omes/detect.sh`'s `detect_session`), offers to run `sudo loginctl
   enable-linger <user>` (§12.3).

### 12.2 `OMES_GATEWAY_MODE`

`OMES_GATEWAY_MODE` defaults to `user`. Setting it to `system` before
running `omes install` against the user-mode module makes `module_check`
fail immediately with a message pointing at
`--module hermes-gateway-system` instead — it exists so a misconfigured
environment variable fails loudly and early rather than silently applying
the wrong mode.

### 12.3 Lingering: why, when, and consent

**Why:** `systemctl --user` (the whole `--user` service manager instance,
not just this one unit) is normally torn down when a user's last session
ends. `loginctl enable-linger <user>` tells `systemd-logind` to keep that
user's `--user` manager running even with no active session — this is
what lets the gateway survive a plain SSH logout on a headless host.

**When OMES offers it:** only when `detect_session` reports a
headless/server session (never on a desktop session — a desktop user is
expected to stay logged in, and unconditionally enabling lingering there
would be a needless privilege-adjacent change for no benefit).

**Consent, always:** OMES never runs `sudo loginctl enable-linger` without
explicit consent — `--yes`/`OMES_NONINTERACTIVE=1`, or an interactive `y`
answer to the prompt. Declining is not an error: `module_apply` still
succeeds, the gateway still runs while the user stays logged in, and a
`WARN` explains exactly what to run manually later
(`sudo loginctl enable-linger <user>`).

**State-tracked, so rollback undoes only what OMES did:** whether OMES
itself enabled lingering is recorded in
`module.hermes-gateway.linger_enabled` (`true`/`false`). `module_rollback`
only ever runs `loginctl disable-linger` when this key is `true` — if the
operator had already enabled lingering themselves (or declined the OMES
prompt and enabled it manually later), OMES rollback leaves it alone.

### 12.4 Status, logs, restart (user mode)

```console
$ systemctl --user status hermes-gateway
$ journalctl --user -u hermes-gateway -f
$ systemctl --user restart hermes-gateway
$ hermes gateway status
```

### 12.5 Failure recovery (user mode)

- **Unit enabled but not active** (crashed, or never started):
  `module_verify` fails with an explicit "is not active" message.
  Check `journalctl --user -u hermes-gateway -f` for the crash reason,
  fix it (often a missing `PATH` entry — see `OMES_HERMES_GATEWAY_EXTRA_PATH`
  above, or a Hermes config/secret problem covered by `hermes doctor`),
  then `systemctl --user restart hermes-gateway` or re-run `omes install`.
- **`hermes gateway install` itself fails**: `module_apply` fails (exit 6)
  before touching systemd at all; nothing is enabled/started.
- **Lingering was declined and the operator later logs out**: the gateway
  stops (this is expected, not a bug) until the next login, or until
  lingering is enabled manually.

## 13. System mode (`modules/hermes-gateway-system`)

### 13.1 Required configuration

`OMES_HERMES_GATEWAY_SYSTEM_USER` **must** be set to the existing,
non-root account whose Hermes install (`$HERMES_HOME`) the system gateway
should use. `module_check` refuses (exit 4 at `omes check`/preflight) when:

- the variable is unset,
- it names `root` (OMES never configures a system gateway for the root
  user — this is a hard, non-overridable refusal), or
- the named account does not exist.

This module also does **not** attempt to install Hermes itself for that
user, and does not install/symlink a system-reachable `hermes` binary; it
assumes one is already reachable on root's `PATH` before it runs (Hermes
itself always installs per-user — issue #11 — so making a system-scope
`hermes` reachable, e.g. via a symlink, is a manual operator step this
module's `module_check` will tell you about if `hermes` is not found).

### 13.2 What `module_apply` does

1. `hermes gateway install --system`.
2. Writes an OMES-managed drop-in at
   `/etc/systemd/system/hermes-gateway.service.d/omes-path.conf`
   (registered via `omes_manage_path`) with an explicit
   `Environment=PATH=<target user's home>/.local/bin:...` (plus
   `OMES_HERMES_GATEWAY_EXTRA_PATH` if set, same mechanism as user mode).
3. `systemctl daemon-reload`, then `systemctl enable --now hermes-gateway`
   (no `--user` — this is the system manager).

### 13.3 Status, logs, restart (system mode)

```console
$ systemctl status hermes-gateway
$ journalctl -u hermes-gateway -f
$ sudo systemctl restart hermes-gateway
$ sudo -u <user> hermes gateway status   # the CLI itself belongs to <user>, not root
```

### 13.4 Failure recovery (system mode)

Same shape as user mode (§12.5): a "not active" `module_verify` failure
means check `journalctl -u hermes-gateway -f`; an `install --system`
failure means nothing was enabled. There is no lingering concept in system
mode — the unit's persistence is unconditional, not session-dependent.

## 14. Green signals can lie: what `module_verify` actually proves

**This is the single most important caveat in this document.** Both
`module_verify` implementations check, in order:

1. `systemctl [--user] is-enabled hermes-gateway` — proves the unit is
   configured to start.
2. `systemctl [--user] is-active hermes-gateway` — proves the **process**
   is currently running.
3. `hermes gateway status` (user mode only — see §13.1 for why system mode
   cannot easily run this as the target user from a root-scope module) —
   proves the CLI itself considers the gateway reachable.

**None of the above proves the messaging adapter (e.g. Telegram) is
actually connected.** A unit can be `enabled` + `active` — every green
light `systemctl` can show you — while the underlying Telegram long-poll
connection is failing (bad token, revoked bot, network egress blocked,
rate-limited). This is exactly the failure mode where an operator trusts
`systemctl status` and never notices the bot has been silently
unreachable for days.

Both modules' `module_verify` therefore **always** logs an explicit `WARN`
stating this limitation, every single time verification runs — not just
on failure — specifically so it appears in ordinary `omes install` output,
not only when something is already broken. When `hermes gateway status`'s
own output contains a recognizable disconnected-looking phrase
(`disconnected`, `not connected`, `unauthorized`, `unreachable`), an
additional, more specific `WARN` is logged quoting that output. This is a
narrow, best-effort heuristic, not a guarantee — the authoritative way to
confirm adapter connectivity is the safe Telegram diagnostics documented
in [`docs/telegram-security.md`](./telegram-security.md) (issue #13),
which explicitly avoid the prohibited long-polling read endpoint (see
`docs/security.md` §2).

The adapter-connectivity caveat above lives inside `module_verify` itself,
so it runs on every `omes install`, not only when `omes doctor` (issue
#14, implemented) is invoked separately. `module_doctor` (an additive,
optional fifth function `omes doctor` also calls when present — see
`bin/omes`'s `cmd_doctor`) now exists on `hermes-gateway`/
`hermes-gateway-system` too, but only as a deeper, on-demand
self-diagnosis hook (issue #79 — see §17 below); it does not replace the
`module_verify` check above, which is the one that gates `omes install`
itself.

## 15. Environment variables this part reads

| Variable | Purpose | Default | Applies to |
|---|---|---|---|
| `OMES_GATEWAY_MODE` | Guards against applying the user-mode module when system mode was intended | `user` | `hermes-gateway` |
| `OMES_HERMES_GATEWAY_EXTRA_PATH` | Colon-separated extra directories prepended into the managed `PATH=` drop-in | unset | both |
| `OMES_HERMES_GATEWAY_SYSTEM_USER` | The non-root account the system gateway serves; required, no default | unset (module_check fails without it) | `hermes-gateway-system` |
| `OMES_HERMES_GATEWAY_SYSTEM_DROPIN_DIR` | Overrides the system drop-in directory | `/etc/systemd/system` (testing-only override; not a documented operator knob) | `hermes-gateway-system` |
| `OMES_HERMES_RESTRICTED_SYSTEM_USER` | The non-root account whose Hermes system gateway the restricted posture applies to; falls back to `OMES_HERMES_GATEWAY_SYSTEM_USER` | unset (module_check fails without it) | `hermes-restricted` |
| `OMES_HERMES_RESTRICTED_PRIVATE_ENDPOINT_APPROVED` | Explicit operator acknowledgement that a reviewed `private_endpoint` destination is intended (still only reaches `approval_required`, never a silent `allow` - docs/ai-data-privacy-and-model-security.md §6) | `0` | `hermes-restricted` |
| `OMES_HERMES_RESTRICTED_ALLOW_CIDRS` | Colon-separated extra `IPAddressAllow=` entries (CIDRs/hostnames) for an approved private network | unset | `hermes-restricted` |
| `OMES_HERMES_RESTRICTED_MIN_MEM_GB` | Advisory-only minimum memory (GiB) the preflight report warns below | `8` | `hermes-restricted` |
| `OMES_HERMES_RESTRICTED_TIMEOUT` | Seconds to wait for the gateway unit to become active after writing the restricted-network drop-in before auto-rollback | `15` | `hermes-restricted` |

## 16. Status and known limitations (part 2)

`omes doctor` (issue #14) is implemented and runs the adapter-caveat check
on demand: it calls `module_verify` for every module recorded as `applied`,
which is exactly where the caveat logged in §14 lives, so
`omes doctor`/`sudo omes doctor` reach it without a full `omes install`.

Not implemented / manual by design:

- Automatic discovery of Node/ffmpeg/etc. install locations for
  `OMES_HERMES_GATEWAY_EXTRA_PATH` — this is a manual, documented operator
  step (§12.1), not automated.

## 16a. Systemd hardening profiles (issue #81)

Both gateway modules now also manage an opt-in, off-by-default systemd
hardening drop-in (`conservative`/`strict`, via `OMES_HERMES_HARDENING`) -
see [`docs/hermes-hardening.md`](hermes-hardening.md) for the full
directive-by-directive rationale, compatibility notes, and the
env-var/`module_check`/`module_apply`/`module_verify`/`module_doctor`/
`module_rollback` wiring (`modules/hermes-gateway/hardening.sh`, shared
by both modules).

## 16b. Restricted/local-only deployment posture (issue #215)

`modules/hermes-restricted/module.sh` is a separate, opt-in, root-scope module
(`MODULE_REQUIRES=(hermes-gateway-system)`) that hardens an already-applied
`hermes-gateway-system` installation for RESTRICTED-classified workloads:
`sudo omes install --module hermes-gateway-system && sudo omes install --module hermes-restricted`.
It verifies the target user's configured Hermes model endpoint is local/private
(via `hermes config get model` / `hermes config get providers.<id>.base_url`,
delegating the actual allow/deny decision to
[lib/omes/py/privacy/egress_policy.py](ai-data-privacy-and-model-security.md) through
`lib/omes/py/privacy/restricted_posture.py`) before allowing `module_apply`, and
writes an additional `40-omes-restricted-network.conf` drop-in that denies all
outbound network access from the `hermes-gateway` unit's cgroup by default. See
[docs/ai-data-privacy-and-model-security.md §10](ai-data-privacy-and-model-security.md#10-local-only-runtime-posture)
for the full per-requirement implementation-status table, including the
important trade-off that this is a whole-unit, all-or-nothing network policy
(any browser-automation or internet-dependent MCP tool in the same gateway
process loses network access too).

## 17. Health and readiness (issue #79)

`omes health agent` and `omes health gateway` (via
[`lib/omes/cmd/health.sh`](../lib/omes/cmd/health.sh) and
[`lib/omes/py/health/hermes.py`](../lib/omes/py/health/hermes.py), Python
3 stdlib only per [ADR-0012](adr/0012-python-stdlib-for-workflow-engines.md))
distinguish five layers, each reporting `pass`/`fail`/`not_applicable`
plus explicit `enabled`/`active`/`reachable`/`ready`/`connected` signals,
a `proves` sentence, and a `remediation` string. `agent` evaluates all
five layers; `gateway` evaluates only gateway/provider/channel (skips
host/runtime).

| Layer | What a `pass` proves | What it does NOT prove |
|---|---|---|
| `host` | systemd is present and disk/memory are above threshold | Hermes is installed or running at all |
| `runtime` | the `hermes` binary runs and `hermes doctor` passed | the gateway service or any channel is connected |
| `gateway` | the gateway systemd unit is enabled/active and `hermes gateway status` succeeded (plus an optional loopback API health endpoint) | a messaging channel is connected — see §14's "green signals can lie" |
| `provider` | the configured Ollama provider (via `omes health ollama`, issue #71) is healthy | anything, when no provider is configured (`not_applicable`) |
| `channel` | the Telegram bot token is valid and the Telegram API is reachable (`getMe`/`getWebhookInfo` only — never `getUpdates`, reusing `modules/hermes-gateway/telegram-allowlist.sh`'s existing `curl -K` pattern via its new `health` subcommand) | a running polling gateway is actually processing updates |

The top-level result is `{"layers": {...}, "ready": bool, "connected":
bool}`: `ready` requires host, runtime, and gateway to each `pass`, and
the provider layer to `pass` or be `not_applicable`; `connected` reflects
the channel layer alone (`not_applicable` counts as connected — nothing
to be disconnected from). A deployment can be `ready` with `connected:
false` (host/runtime/gateway/provider healthy, Telegram unreachable) —
these are reported as two distinct booleans on purpose, never collapsed
into one.

Every probe uses a bounded timeout (`OMES_HEALTH_TIMEOUT`, default 10s).
An optional gateway API health endpoint is only ever called on
`127.0.0.1`/`localhost` (`OMES_HERMES_GATEWAY_HEALTH_URL`); a bearer
token, if configured, is read from a file path
(`OMES_HERMES_GATEWAY_HEALTH_TOKEN_FILE`) — never accepted as a value on
argv. `modules/hermes-gateway`/`modules/hermes-gateway-system` also
expose this as a `module_doctor` hook (advisory — never fails
`module_verify`), scoped to their own mode. See
[docs/cli.md](cli.md) for the full flag/exit-code reference.

### 17.1 Delegation-limits posture and the config read path (issue #270)

`omes health agent-runtime` ([`lib/omes/py/health/agent_runtime_posture.py`](../lib/omes/py/health/agent_runtime_posture.py);
see [docs/cli.md §4.13](cli.md#413-omes-health-layered-healthreadiness-checks)) reports the
**configured** Hermes delegation limits. Hermes owns delegation; OMES only reports posture
([ADR-0032](adr/0032-multi-agent-control-patterns-boundary.md) rule 2, [docs/multi-agent-control-patterns.md](multi-agent-control-patterns.md)).

The read path is `hermes config get <key> --json`
([CLI reference](https://github.com/NousResearch/hermes-agent/blob/v2026.9.24/website/docs/reference/cli-commands.md)),
implemented once in [`lib/omes/py/health/hermes_config.py`](../lib/omes/py/health/hermes_config.py)
so later posture checks reuse it instead of growing their own readers:

- Fixed argv, no shell, timeout from `OMES_HEALTH_TIMEOUT` (default 10 s). `--raw` is never passed;
  without it Hermes masks credential-shaped values.
- Only keys in a hard-coded allowlist of non-secret `delegation.*` settings are read; any other key,
  and any key whose name looks like a credential or endpoint (`api_key`, `token`, `secret`, `password`,
  `base_url`, and similar), is refused before a subprocess starts. `delegation.api_key` and
  `delegation.base_url` exist upstream and are deliberately not readable by OMES.
- The profile is selected through the supported `HERMES_HOME` environment variable. OMES never opens
  `config.yaml`, `.env`, `state.db` or `messages.db`.
- The result is tri-state: `value`, `absent` (Hermes reports `Config key not set: <key>`), or
  `unknown` with a bounded reason code (missing binary, timeout, an older Hermes that rejects
  `--json`, unparseable output, and so on). `unknown` is never rendered as healthy.

**Configured, not effective.** The values are what `hermes config get` resolves, including Hermes
built-in defaults. Hermes can also apply environment-variable overrides at runtime (for example
`DELEGATION_MAX_CONCURRENT_CHILDREN`); OMES cannot observe those, so the report is labelled
`scope: "configured"` and must not be read as proof of the limits a running gateway enforces.
Upstream documentation and code disagree on some defaults, so OMES hardcodes none and reports only
live values.

**Model tiering is Hermes configuration.** `delegate_task` has no per-task model parameter at
`v2026.9.24`; only the global `delegation.model`/`delegation.provider` pin exists. The report notes when
no model is pinned (children inherit the parent model). The recommended path, if worker tiers
(for example a high-capability coordinator with cheaper workers) are wanted before upstream adds a
per-task parameter, is separate Hermes profiles per tier, each with its own `delegation.model`; run
`omes health agent-runtime --profile-home <profile home>` per profile to review each one. OMES does not route
models, pick providers or pin `delegation.model` for you (ADR-0029, ADR-0032).

### 17.2 ACP tool-surface posture (issue #273)

`omes health acp` ([`lib/omes/py/health/acp_posture.py`](../lib/omes/py/health/acp_posture.py);
see [docs/cli.md §4.13](cli.md#413-omes-health-layered-healthreadiness-checks)) reports the
**configured** tool surface of Hermes' inbound ACP server. Hermes owns ACP: inbound is `DELEGATE` to
`hermes acp`, outbound is `DEFER` to upstream
[hermes-agent#5257](https://github.com/NousResearch/hermes-agent/issues/5257)
([ADR-0032](adr/0032-multi-agent-control-patterns-boundary.md) rule 6). OMES is not an ACP server,
client or proxy, adds no listener, and ACP traffic must never reach OMES host mutation; the typed,
allowlisted `operation-request` stays the only mutation boundary.

Upstream facts the check relies on (Hermes `v2026.9.24`:
[ACP page](https://github.com/NousResearch/hermes-agent/blob/v2026.9.24/website/docs/user-guide/features/acp.md),
[CLI reference](https://github.com/NousResearch/hermes-agent/blob/v2026.9.24/website/docs/reference/cli-commands.md)):

- `hermes acp` is an on-demand stdio JSON-RPC server launched by an editor or a bridge. There is no
  daemon and no configuration key that enables or disables it; installability depends on the optional
  `acp` extra.
- The tool surface is `platform_toolsets.acp` (not in the defaults; when absent the curated
  `hermes-acp` toolset applies and includes terminal and `execute_code`) minus
  `agent.disabled_toolsets`. An explicit list, even an empty one, can still gain enabled plugin
  toolsets. Approval prompts offer allow once, allow always and deny, and some bridges auto-approve
  `allow_once`.

What OMES reads and reports, all through the shared reader of §17.1 (`hermes config get <key> --json`,
no `--raw`, no Hermes files or databases):

- `platform_toolsets.acp` and `agent.disabled_toolsets`, with `acp.default_toolset_includes_execution`
  (warn) when the effective ACP surface can include terminal or code execution,
  `acp.toolset_restricted` (info) otherwise, and `unknown` (never `ok`) when either key cannot be read
  or is not a bounded list of strings. The report is labelled `scope: "configured"`.
- `hermes acp --version` as an installability hint only (exit 0 is `installed`, anything else is
  `not_installed_or_unknown`). The text is never parsed, the result never changes the status, and it
  is never exposure evidence. `hermes acp --check` is not used because its output format is
  undocumented.
- Live session exposure is **not observable** through any supported interface, so the report always
  carries `session_exposure: "unknown"` and the finding `acp.session_exposure_unobservable`. Whether a
  bridge such as an editor integration is attached, or auto-approves prompts, is outside what OMES can
  see; this is not proof that no ACP session is running.

- The **OMES-owned gateway hardening and egress profile**, as recorded in the OMES state file
  (`module.hermes-gateway.hardening_profile` from the `hermes-gateway` hardening step and
  `module.hermes-restricted.network_policy` from the `hermes-restricted` module). This is a plain
  read of OMES' own state, not a Hermes file, and it is recorded intent, not live unit state. It is
  reported in a `profile` block (`present`, `not_present` for hardening recorded `off`, or `unknown`)
  and as info findings `acp.hardening_profile_*` and `acp.egress_profile_*`. It adds a warning only
  when hardening is recorded `off` while the ACP surface includes execution. Unknown profile
  evidence never reads as `ok` and does not change the tool-surface status. Hardening and egress
  limits apply to the gateway unit; they do not restrict what an already-attached ACP client does
  with the tool surface Hermes grants it.

**Absent-key semantics (decision, [ADR-0032](adr/0032-multi-agent-control-patterns-boundary.md)).**
Absent never means safe. An absent OMES state key is `unknown` (`not_recorded`), because hardening
removal and "never applied" leave the same absence. An absent `platform_toolsets.acp` is deliberately
`warn`, not `unknown`: Hermes documents that it selects the curated `hermes-acp` toolset, which
includes terminal and `execute_code`, so the absence is known evidence of an execution-capable
surface. `unknown` is reserved for a key that cannot be read or is invalid. This is a recorded
difference from the "absent or unknown config reports `unknown`" wording of the original acceptance
text of #273.

**"Allow always" guidance.** ACP approval prompts offer allow once, allow always and deny. For
terminal and code-execution tools, operators should not choose `allow always` and should not use a
client or bridge that auto-approves: it turns a per-call approval into a standing one for the
session, so any later prompt-injected command runs without review. Prefer `allow once` and read each
command, and reduce the surface at its source (below). The report states this as the info finding
`acp.allow_always_discouraged`. OMES cannot see or change a client's approval choices.

To reduce the ACP tool surface, configure Hermes itself (set `platform_toolsets.acp` to a list without
`terminal` and `execute_code`, or add them to `agent.disabled_toolsets`); OMES does not write Hermes
configuration or approve ACP prompts for you.

### 17.3 Budget and run-limit posture (issue #275)

`omes health budget` ([`lib/omes/py/health/budget_posture.py`](../lib/omes/py/health/budget_posture.py);
see [docs/cli.md §4.13](cli.md#413-omes-health-layered-healthreadiness-checks)) reports the
**configured** run-budget limits of Hermes and states what is not observable. The governance model
(who decides, who enforces, what is observable) is in
[multi-agent-control-patterns §4.1](multi-agent-control-patterns.md#41-budget-and-resource-governance-model-issue-275).
Budget policy is AWCMS's; enforcement is Hermes's and infrastructure's
([ADR-0032](adr/0032-multi-agent-control-patterns-boundary.md) rule 8); OMES is not a second LLM router
and never meters model calls ([ADR-0029](adr/0029-ai-data-boundary-and-private-inference.md)).

Upstream facts the check relies on (Hermes `v2026.9.24`,
[CLI reference](https://github.com/NousResearch/hermes-agent/blob/v2026.9.24/website/docs/reference/cli-commands.md)):

- `agent.max_turns` and `agent.run_budget_seconds` default to null (unlimited);
  `agent.loop_caps.max_subagents` and `agent.loop_caps.max_web_searches` default to 50 per turn. All four
  are readable through `hermes config get <key> --json`.
- No configuration key defines a token, spend or cost ceiling. `hermes insights` has no JSON output.
  `hermes usage --json` reports provider rate-limit windows for a few providers through a network call that
  uses the operator's provider credentials.

What OMES reads and reports, through the shared reader of §17.1 (`hermes config get <key> --json`, no
`--raw`, no Hermes files or databases):

- The four keys above, with `budget.unlimited_turns` and `budget.no_run_time_budget` (warn) when the
  required key is an explicit null, and `budget.loop_cap_configured` (info). An explicit null, an absent
  key and an unreadable key are three different states; an absent or unreadable required key makes the
  status `unknown` (never `ok`) because OMES hardcodes no Hermes default. The report is labelled
  `scope: "configured"`: environment overrides and runtime state are not observed.
- `usage` is always `{"tokens":"unknown","cost":"unknown","source":"none","confidence":"none"}`, with the
  finding `budget.token_spend_unobservable`. It is never 0. `hermes usage` and `hermes insights` are never
  run, so no network call and no provider credential is involved.
- `host_limits` reports the host cgroup limits of the `hermes-gateway` unit (issue #359, item 1). OMES runs
  the fixed read-only argv `systemctl [--user] show hermes-gateway -p LoadState -p MemoryMax -p
  CPUQuotaPerSecUSec -p TasksMax` (user manager first, then the system manager; bounded timeout, no
  `sudo`, nothing is changed). The values are labelled `scope: "systemctl_runtime_property"`: they are the
  unit properties as the service manager reports them, not a read of the kernel cgroup files, so they are
  not proof of the effective limit. Each limit is `bounded` (with a value and unit), `unlimited`
  (`infinity`; never reported as ok or bounded) or `unknown` (absent or unparseable). The `host_limits`
  state is `runtime_properties`, `not_applicable` (the unit is loaded in no manager) or `unknown`
  (`systemctl` missing, failing, timing out or returning an unexpected `LoadState`, including a user
  manager that cannot be reached when the unit is not loaded in the system manager). Every limit names its
  deciding authority (the operator, or the OMES hardening drop-in when `OMES_HERMES_HARDENING` is enabled)
  and its enforcing authority (the kernel cgroup via systemd). Findings `budget.host_limits_not_applicable`,
  `budget.host_limits_unknown`, `budget.host_limit_unlimited` and `budget.host_limit_unknown` are info
  only: host limits never change the overall `status` or the exit code.
- `compose_limits` reports the rootless Compose limits (`mem_limit`, `cpus`, `pids_limit`) of every
  compose-backed agent manifest OMES manages (issue #359, item 2). For each such agent OMES plans the
  manifest with the same code that renders the file (`agent/compose.py`), reads the **declared** limits
  from the `compose.yaml` OMES rendered (a read-only text parse; no compose command is run) and the
  **observed** limits from the fixed read-only argv `docker inspect --type container --format
  <HostConfig.Memory NanoCpus PidsLimit> <container>` through the same bounded no-shell runner (no
  `sudo`; nothing is started, stopped or changed). Each limit is `bounded`, `unlimited` (Docker's 0, -1 or
  `<nil>`; never reported as ok or bounded) or `unknown` (unreadable file, missing container or docker,
  timeout, unparseable value). Each limit names its deciding authority (the operator, through the agent
  manifest `resources`) and its enforcing authority (the container runtime cgroup), and each agent carries
  an `agreement` per limit (`match`, `differs`, `unknown`). The state is `compose_services`,
  `not_applicable` (no compose-backed manifest) or `unknown` (an unreadable manifest). Findings
  `budget.compose_limits_not_applicable`, `budget.compose_limits_unknown`, `budget.compose_limit_unlimited`,
  `budget.compose_limit_unknown` and `budget.compose_limit_drift` are info only: compose limits never change
  the overall `status` or the exit code. The values are the declared and runtime-reported settings, not a
  read of the kernel cgroup files.
- Delegation limits are reported by `omes health agent-runtime` (§17.1) and are not read again.

**Budget-policy contract (issue #359, implemented as a contract and a pure evaluator).** AWCMS is the
deciding authority for a budget. `contracts/budget/v1/` defines `budget-policy` (scope tenant, worker or
agent run with an optional parent that is accounted independently; limit kinds; `enforcement` of
`hard_deny` or `soft_warning`; the `enforcing_authority` of each limit; an expiring, fenced concurrency
`lease`) and `budget-usage-record` (an `amount` that is an integer or the string `unknown`, with `source`
and `confidence`; missing usage is `unknown`, never 0; a retry chain is counted once).
`lib/omes/py/observability/budget_policy.py` validates both and evaluates a supplied policy for OMES's own
host-side admission: only a limit whose `enforcing_authority` is `omes` (today `concurrency`) can be applied
by OMES, and every other limit is reported as evidence that Hermes, infrastructure or the provider
enforces. It is not wired into the job store, the worker or `omes health budget`, and it meters nothing.
Not implemented yet (tracked in #359): usage intake from a real source, AWCMS consumption and re-vendoring
of the contract, upstream [awcms#1541](https://github.com/ahliweb/awcms/issues/1541) coordination, and a
scoped emergency stop.

OMES enforces no spend ceiling. To change a limit, configure Hermes itself (`agent.max_turns`,
`agent.run_budget_seconds`, `agent.loop_caps.*`, `delegation.*`) or the provider's own billing controls;
OMES does not write Hermes configuration for you.

## 18. Exposure audit (issue #80)

`omes audit exposure` ([`lib/omes/cmd/audit.sh`](../lib/omes/cmd/audit.sh),
[`lib/omes/py/health/exposure.py`](../lib/omes/py/health/exposure.py))
detects unsafe listener exposure — the Hermes gateway, browser-control/CDP
ports, MCP servers, and Ollama — without changing anything. It parses `ss
-H -tulpn`, classifies each listener as `loopback` / `lan` / `wildcard`,
maps it to an owning category by port and process name, and
cross-references `ufw status` for firewall coverage. A non-loopback bind
is a finding (exit 7) unless approved via
`OMES_EXPOSURE_ALLOW="host:port,..."`.

**Remediation is always an explicit operator action.** If a finding names
a service you do not want exposed, rebind it via that service's own
configuration mechanism — for Hermes, use `hermes config set` (see §2's
"OMES never writes `config.yaml` directly" rule in §4); never hand-edit
`config.yaml`, and never expect `omes audit exposure` itself to open,
close, or firewall a port — it is detection-only, matching every other
`module_check`-style OMES command's read-only contract.

Missing `ss` is reported as a distinct exit 4 ("required tool missing"),
never silently treated as "nothing exposed." See
[docs/security.md §3.1](security.md) for the policy and
[docs/threat-model.md T24](threat-model.md) for the threat this
mitigates.

## 19. Data-class backup and restore (issue #82)

`omes agent-backup create|list|verify|restore` (`lib/omes/cmd/agent-backup.sh`,
`lib/omes/py/hermesbackup/`) provides opt-in, class-scoped backup/restore
for `$HERMES_HOME` data - `config`/`skills` by default, `memory`/`sessions`/
`runtime-state` on explicit opt-in, and `secrets` never without
`--include-secrets`/`--restore-secrets`. See
[docs/hermes-backup.md](hermes-backup.md) for the full class-to-path
mapping (verified against upstream Hermes documentation), manifest
format, and privacy/retention guidance. This is a separate tool from
`omes backup`/`omes restore` (docs/rollback.md), which cover OMES's own
managed paths, not Hermes's internal data.
