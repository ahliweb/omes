# OMES Configuration Reference

> Status: describes the actual repository state. Every variable below was found by
> grepping `bin/`, `lib/`, `modules/`, `install/`, `config/`, and `scripts/` for
> `OMES_` and cross-checking against the source. Flags are documented in full, with
> worked examples, in [docs/cli.md](cli.md) — this page is the single place that
> lists every environment variable OMES reads, grouped by the component that reads
> it, with its default and whether it is an operator-facing knob or a test-only
> override. See [docs/hermes-deployment-guide.md §3](hermes-deployment-guide.md#3-profile-safe-paths)
> for the subset of these variables that resolve Hermes's profile-safe paths.

Legend: **Operator** — a real deployment knob, safe to set on a target host.
**Test-only** — exists so `tests/unit/*.bats`/`tests/integration/*.bats` can exercise
a code path without root/real hardware/a real filesystem; setting it in production
has no documented, supported effect and is not recommended.

## 1. Global CLI (`bin/omes`, `lib/omes/core.sh`, `lib/omes/log.sh`)

| Variable | Flag equivalent | Default | Kind | Meaning |
|---|---|---|---|---|
| `OMES_DRY_RUN` | `--dry-run` | `0` | Operator | `1` prints planned actions, mutates nothing. |
| `OMES_JSON` | `--json` | `0` | Operator | `1` emits exactly one JSON object on stdout; all logging moves to stderr/log file. |
| `OMES_NONINTERACTIVE` | `--yes` | `0` | Operator | `1` auto-confirms mutating prompts. |
| `OMES_ASSUME_YES` | — | `0` | Operator | Alternate spelling `omes_noninteractive()` also honors; `--yes` sets `OMES_NONINTERACTIVE`, not this one, but either satisfies the same check. |
| `OMES_VERBOSE` | `--verbose` | `0` | Operator | `1` also prints `DEBUG`-level lines to the console (always in the log file regardless). |
| `OMES_LOG_FILE` | `--log-file <path>` | `<state-dir>/logs/omes-<UTC timestamp>.log` | Operator | Override the log file location. |
| `OMES_STATE_DIR` | — | `/var/lib/omes` (root) / `${XDG_STATE_HOME:-$HOME/.local/state}/omes` (user) | Operator | Override the state directory for either scope. |
| `OMES_ROOT` | — | auto-detected from `bin/omes`'s own path | Operator (rarely needed) | Repository root; every `lib/omes/*.sh`/`modules/*/module.sh` sources relative to this. |
| `OMES_ALLOW_DOCKER_GROUP` | `--allow-docker-group` | unset | Operator (flag-set only) | Set internally by `bin/omes` from the flag; the `containers` module reads it. Not documented as a directly-settable env var. |
| `NO_COLOR` | — | unset | Operator | Any non-empty value disables ANSI color in human output, per [no-color.org](https://no-color.org/). |

## 2. Backup / package rate-limiting (`lib/omes/backup.sh`, `lib/omes/pkg.sh`)

| Variable | Default | Kind | Meaning |
|---|---|---|---|
| `OMES_BACKUP_KEEP` | `10` | Operator | Retention count for `backup_prune` — how many backup sessions are kept per scope's state dir. |
| `OMES_PKG_APT_UPDATE_MAX_AGE` | `3600` (1 hour) | Operator | Minimum seconds between `apt-get update` calls (`pkg_apt_update`'s rate limit), tracked via the `pkg.apt_update.last_run` state key. |
| `OMES_ASSUME_ONLINE` | unset | Test-only | `1` forces `detect_network` to report online without a real network check. |
| `OMES_ASSUME_OFFLINE` | unset | Test-only | `1` forces `detect_network` to report offline. Checked after `OMES_ASSUME_ONLINE`, so clear that too if it was set. |
| `OMES_APT_SOURCES_DIR` | `/etc/apt/sources.list.d` | Test-only | Where `repo_add`/`repo_remove` write/remove `<name>.sources` files. |

## 3. Detection (`lib/omes/detect.sh`)

| Variable | Default | Kind | Meaning |
|---|---|---|---|
| `OMES_OS_RELEASE_FILE` | `/etc/os-release` | Test-only | Points `detect_os` at a fixture, e.g. `tests/fixtures/os-release/linuxmint-22.3`. |

## 4. Test/simulation hooks (`lib/omes/core.sh` and friends)

| Variable | Default | Kind | Meaning |
|---|---|---|---|
| `OMES_TEST` | unset | Test-only | Must be `1` together with `OMES_FAKE_ROOT` for the latter to have any effect — see below. |
| `OMES_FAKE_ROOT` | unset | Test-only | With `OMES_TEST=1`, makes `omes_is_root` report true without real UID 0. Never consulted otherwise. |

## 5. `security-baseline` module

| Variable | Default | Kind | Meaning |
|---|---|---|---|
| `OMES_ENABLE_SSH` | `0` | Operator | `1` keeps SSH allowed through `ufw` even without an active SSH session detected. Stand-in for a future `--enable-ssh` flag. |
| `OMES_INSTALL_CHRONY` | `0` | Operator | `1` also installs and expects `chrony` (otherwise the module only checks/warns on NTP sync, never installing anything for it). |
| `OMES_UNATTENDED_AUTO_REBOOT` | `0` | Operator | `1` enables `Unattended-Upgrade::Automatic-Reboot "true"` in OMES's own `52omes-unattended-upgrades` fragment. |
| `OMES_UNATTENDED_REBOOT_TIME` | `02:00` | Operator | Reboot time written when `OMES_UNATTENDED_AUTO_REBOOT=1`. |
| `OMES_JOURNALD_MAX_USE` | `500M` | Operator | `SystemMaxUse=` written to OMES's journald drop-in. |
| `OMES_ETC_DIR` | `/etc` | Test-only | Root for every `/etc`-rooted path this module reads/writes (also used by `containers`). |

## 6. `containers` module

| Variable | Default | Kind | Meaning |
|---|---|---|---|
| `OMES_DOCKER_ROOTLESS` | `0` | Operator | `1` installs `docker-ce-rootless-extras` and prints the exact rootless setup command (never runs it). |
| `OMES_ETC_DIR` | `/etc` | Test-only | Shared with `security-baseline`; the Docker keyring path resolves under it. |

`--allow-docker-group` (flag only, see §1) grants `docker` group membership — root-equivalent, always confirmed, never a default.

## 7. `hermes` module

| Variable | Default | Kind | Meaning |
|---|---|---|---|
| `OMES_HERMES_HOME` | `~/.hermes` | Operator | Overrides `HERMES_HOME`. Set before `omes install` to give a profile an isolated Hermes instance. |
| `OMES_HERMES_VERSION` | unset | Operator | Pins the installed version (passed as `--branch <version>` to the installer); a mismatch against the currently installed `hermes --version` output triggers a re-install (e.g. `v2026.9.24`). |
| `OMES_HERMES_INSTALLER_SHA256` | auto-resolved | Operator | Verifies the downloaded installer's sha256 before executing it; defaults to verified baseline digest (`0fbf2969c12b9ef9c90b81519814865faa9ee4e22056e2a9a4d0b1d5e59966e8` for release `v2026.9.24`). A mismatch aborts with no execution (issue #170). |
| `OMES_HERMES_ALLOW_UNVERIFIED_INSTALLER` | `0` | Operator (unsafe) | Set to `1` to permit unverified execution for unmapped custom/testing baselines without integrity metadata. |
| `OMES_HERMES_INSTALLER_URL` | `https://hermes-agent.nousresearch.com/install.sh` | Test-only | Not a documented operator knob. |

## 8. `hermes-gateway` / `hermes-gateway-system` modules

| Variable | Default | Kind | Applies to | Meaning |
|---|---|---|---|---|
| `OMES_GATEWAY_MODE` | `user` | Operator | `hermes-gateway` | Setting it to `system` makes the user-mode module's `module_check` refuse immediately and point at `--module hermes-gateway-system` instead of silently applying the wrong mode. |
| `OMES_HERMES_GATEWAY_EXTRA_PATH` | unset | Operator | both | Colon-separated extra directories prepended into the managed systemd drop-in's `PATH=` (e.g. where `node`/`ffmpeg` actually live). |
| `OMES_HERMES_GATEWAY_SYSTEM_USER` | unset | Operator (required) | `hermes-gateway-system` | The existing, non-root account whose Hermes install the system gateway serves. `module_check` fails without it, or if it names `root`, or if the account does not exist. |
| `OMES_HERMES_GATEWAY_SYSTEM_DROPIN_DIR` | `/etc/systemd/system` | Test-only | `hermes-gateway-system` | Overrides the system drop-in directory. |

## 9. `graphify` / `graphify-mcp` modules

See [docs/graphify.md](graphify.md) §2/§3/§4 (issues #50/#51/#52) for the full env var/state-key
reference (`OMES_GRAPHIFY_VERSION`, `OMES_GRAPHIFY_INSTALLER`, `OMES_UV_INSTALLER_SHA256`,
`OMES_GRAPHIFY_PROVIDER_ENV`, `OMES_GRAPHIFY_UV_CMD`/`OMES_GRAPHIFY_PIPX_CMD`, and the
`module.graphify.version_installed` state key — `graphify-mcp` reuses the same variables,
introducing none of its own) — kept there rather than duplicated here to minimize this shared
reference file's graphify footprint. `omes graphify export` (issue #53, docs/graphify.md §5) adds
`OBSIDIAN_VAULT_PATH` (the vault path, when `--vault` is omitted — never guessed otherwise) and
`OMES_GRAPHIFY_VAULT_SUBDIR` (default `graphify/<project-name>`; the ONLY subtree of the vault it
ever writes to), also documented there rather than here. `omes graphify sync`/`status` (issue
#54, docs/graphify.md §6) introduce `OMES_GRAPHIFY_MAX_FILE_MB` (default `5`; issue #56's size
cap — files larger than this are excluded from change detection) beyond their own `--min-interval`/
`--allow-nested-vault` flags and reusing `OBSIDIAN_VAULT_PATH` for loop avoidance only.
`omes graphify init-ignore`/`purge` (issue #55, docs/graphify-privacy.md) introduce no new
environment variables either — `purge` reuses the same `--vault`/`OBSIDIAN_VAULT_PATH` resolution
as `export`.

`OMES_GRAPHIFY_PROVIDER_ENV`, and the `module.graphify.version_installed` state key) — kept
there rather than duplicated here to minimize this shared reference file's graphify footprint.
### 8a. Gateway hardening (issue #81; see [`docs/hermes-hardening.md`](./hermes-hardening.md))

| Variable | Default | Kind | Meaning |
|---|---|---|---|
| `OMES_HERMES_HARDENING` | `off` | Operator | `off`, `conservative` (recommended), or `strict`; any other value is treated as `off`. |
| `OMES_HERMES_MEMORY_MAX` | `2G` | Operator | `MemoryMax=`/`MemoryHigh=` value for the hardening drop-in. |
| `OMES_HERMES_CPU_QUOTA` | unset | Operator | `CPUQuota=` value; omitted from the drop-in when unset. |
| `OMES_HERMES_RW_PATHS` | unset | Operator | Colon-separated extra `ReadWritePaths=` for strict mode, alongside `$HERMES_HOME`. |
| `OMES_HERMES_HARDENING_TIMEOUT` | `15` | Operator | Seconds to wait for the unit to become active after a hardening-triggered restart before auto-rolling back the drop-in. |

## 10. `desktop-preflight` / `hyprland-session` modules

| Variable | Default | Kind | Meaning |
|---|---|---|---|
| `OMES_DP_MEM_MB_OVERRIDE` | unset | Test-only | Forces `dp_check_resources`'s RAM figure. |
| `OMES_DP_DISK_FREE_MB_OVERRIDE` | unset | Test-only | Forces `dp_check_resources`'s free-disk figure. |
| `OMES_PROC_CMDLINE_FILE` | `/proc/cmdline` | Test-only | Overrides the kernel command-line file `dp_check_gpu` reads for `nvidia-drm.modeset=1`. |
| `OMES_NVIDIA_MODESET_PARAM_FILE` | `/sys/module/nvidia_drm/parameters/modeset` | Test-only | Same purpose, the sysfs fallback path. |
| `OMES_CINNAMON_SESSION_FILE` | `/usr/share/xsessions/cinnamon.desktop` | Test-only | Overrides the Cinnamon-presence check `dp_check_cinnamon` performs. |
| `OMES_SESSION_DIR` | `/usr/share/wayland-sessions` | Test-only | Overrides where `hyprland-session` writes the session `.desktop` file. |
| `OMES_BIN_DIR` | `/usr/local/bin` | Test-only (here) | Overrides where `hyprland-session` writes its wrapper script. **Note:** `install/bootstrap.sh` also reads `OMES_BIN_DIR`, with a different default (`~/.local/bin`) and a real operator-facing purpose — see §12. |

## 11. `desktop-config` module

No module-specific environment variables; behavior (never overwrite a differing file without `--yes`/`OMES_NONINTERACTIVE=1`) is controlled entirely by the global `--yes`/`OMES_NONINTERACTIVE` flag from §1.

## 12. `install/bootstrap.sh` (the curl-able bootstrap script)

| Variable | Default | Kind | Meaning |
|---|---|---|---|
| `OMES_REPO_URL` | `https://github.com/ahliweb/omes.git` | Operator | Where to clone OMES from — set this to point at a fork or mirror. |
| `OMES_REF` | `main` | Operator | The git ref (branch/tag/commit) to check out. |
| `OMES_INSTALL_DIR` | `$HOME/.local/share/omes` | Operator | Where the checkout lives. |
| `OMES_BIN_DIR` | `$HOME/.local/bin` | Operator | Where `omes` is symlinked. See the note in §10 — this is a different default from `hyprland-session`'s test-only override of the same name; they are read in entirely separate processes (the bootstrap script vs. a module). |
| `OMES_OS_RELEASE_FILE` | `/etc/os-release` | Test-only | Same override as §3, used for the bootstrap script's own early platform check before any checkout exists. |

## 13. `scripts/test-matrix.sh` (contributor/CI tool, not a deployment knob)

| Variable | Default | Kind | Meaning |
|---|---|---|---|
| `OMES_MATRIX_IMAGES` | `ubuntu:24.04 ubuntu:22.04 linuxmintd/mint22-amd64` | Contributor/CI | Space-separated container images to run the matrix against. |
| `OMES_MATRIX_SCENARIOS` | all scenarios (`fresh rerun offline partial-failure reboot rollback`) | Contributor/CI | Restrict to specific scenarios, e.g. `"fresh rerun"`. |
| `OMES_MATRIX_FAIL_PKG` | a package name that does not exist | Contributor/CI | The deliberately-nonexistent package name used by the `partial-failure` scenario. |

See [docs/ci.md](ci.md) for how these are used in `.github/workflows/compatibility.yml`.

## 14. `content` extension command (optional; `lib/omes/cmd/content.sh`, `lib/omes/py/content/`)

Never referenced by any installer profile — see
[docs/content-distribution.md](content-distribution.md) section 9.

| Variable | Default | Kind | Meaning |
|---|---|---|---|
| `OMES_CONTENT_ROOT` | `${XDG_DATA_HOME:-$HOME/.local/share}/omes/content` | Operator | Root of the `inbox/ processing/ uploaded/ failed/ review/ reports/ sessions/ state/` layout. `sessions/` and `state/` are created mode `0700`. Read by `lib/omes/py/content/paths.py`. |
| `OMES_CONTENT_APPROVAL_TTL_SECONDS` | `3600` | Operator | Default `--ttl-seconds` for `omes content approve` (docs/content-distribution.md section 7). Read by `lib/omes/py/content/cli.py`; an explicit `--ttl-seconds` flag overrides it. |
| `OMES_CONTENT_BROWSER_DRIVER` | unset (built-in `manual_stub` driver) | Operator | Filesystem path to an operator-installed browser-automation driver module for the `generic_browser` worker (issue #66; docs/content-distribution.md section 13). OMES never bundles a browser — leaving this unset uses the evidence-only `manual_stub` driver, which never launches a real browser. Read by `lib/omes/py/content/workers/generic_browser/worker.py`. |

## 15. `omes health ollama` / `lib/omes/py/health/ollama.py` (issue #71)

| Variable | Default | Kind | Meaning |
|---|---|---|---|
| `OLLAMA_HOST` | `127.0.0.1:11434` | Operator | The Ollama endpoint the health checker (and Ollama itself) uses. A scheme (`http://`) is optional. |
| `OMES_OLLAMA_MODEL` | unset | Operator | The model id to check. Required (or pass `--model`); its absence is a `fail`, exit 7. |
| `OMES_OLLAMA_PROFILE` | `text` | Operator | Named capability profile: `text`, `structured`, `tools`, `embeddings`, `vision`, or `full`. Determines which capabilities beyond baseline `chat` are required (a required capability's failure fails the whole check). |
| `OMES_OLLAMA_PROFILE_FILE` | unset | Operator | Path to a JSON file `{"name": "...", "capabilities": ["structured_output", ...]}`; overrides `OMES_OLLAMA_PROFILE` when set. |
| `OMES_OLLAMA_ALLOW_REMOTE` | `0` | Operator | `1` explicitly accepts a non-loopback `OLLAMA_HOST`; otherwise a non-loopback endpoint is a `fail` on the service layer's bind-policy check. |
| `OMES_OLLAMA_EXPECT_PLACEMENT` | `any` | Operator | Expected runtime placement (`gpu`, `cpu`, or `any`), compared against `/api/ps`'s reported processor string. `any` skips the comparison. |
| `OMES_HEALTH_TIMEOUT` | `10` (seconds) | Operator | Per-probe bounded timeout for every HTTP call the checker makes (except the model load, see next row). |
| `OMES_OLLAMA_LOAD_TIMEOUT` | `30` (seconds) | Operator | Bounded timeout for the model-load smoke test specifically, since a cold model load can legitimately take longer than a simple API call. |
| `OMES_OLLAMA_ENABLED` | `0` | Operator | `1` makes `modules/hermes`'s `module_doctor` hook run this check unconditionally during `omes doctor`. Without it, the hook still runs automatically whenever the `ollama` binary is present *and* `OMES_OLLAMA_MODEL` is set. |

## 15a. `omes health browser-worker` / `lib/omes/py/health/browser_worker.py` (issue #298)

Read-only host-readiness evidence for an optional browser worker; see
[docs/browser-worker-readiness.md](browser-worker-readiness.md). It also reads the
`OMES_JOBS_TENANT_ID` / `OMES_JOBS_SERVER_ID` identity variables (section 23), the
`OMES_OLLAMA_*` / `OLLAMA_HOST` variables (section 15, for an `ai_assisted` worker) and the shared
`OMES_HEALTH_TIMEOUT`. A missing or invalid tenant id, server id or worker id is never replaced by a
default: the command exits `4` (missing) or `2` (invalid) and prints nothing on stdout.

| Variable | Default | Kind | Meaning |
|---|---|---|---|
| `OMES_BROWSER_WORKER_ID` | unset (**required**, or pass `--worker-id`) | Operator | The worker this evidence describes. Must match `^[A-Za-z0-9_.:-]{1,128}$` (the contract's pattern). Setting it also enables the advisory `browser_worker` row in `omes doctor`. |
| `OMES_BROWSER_WORKER_CAPABILITY_PROFILE` | unset (reported as `unknown`) | Operator | `deterministic` (no model; `model_ready: not_required`) or `ai_assisted` (requires the Ollama model probe). Unset never defaults to `deterministic`. |
| `OMES_BROWSER_WORKER_ADAPTER_VERSION` | unset (`unknown`, blocks `ready`) | Operator | The pinned browser adapter version, as **declared** by the operator (OMES cannot observe an adapter it does not own). Must match `^[A-Za-z0-9_.:+-]{1,64}$`; the literals `unknown`/`none` are rejected. |
| `OMES_BROWSER_WORKER_BROWSER_BIN` | unset (auto-discovery) | Operator | Absolute path of the worker's Chromium-family browser. When set it is authoritative: if unusable, the result is `BROWSER_BINARY_MISSING` rather than falling back to another browser. Only `<path> --version` is ever run, and when the check runs as root a binary that is not root-owned or is group/world-writable is not run at all (`BROWSER_BINARY_UNSAFE`), nor is one whose immediate parent directory is not root-owned or is group/world-writable (`BROWSER_BINARY_DIR_UNSAFE`). |
| `OMES_BROWSER_WORKER_BROWSER_PIN` | unset (`unknown`, blocks `ready`) | Operator | The expected browser version label: `chromium-<version>`, `chrome-<version>` or `playwright-chromium-<revision>`. A different observed label is `blocked`. |
| `PLAYWRIGHT_BROWSERS_PATH` | `$HOME/.cache/ms-playwright` | Operator (existing Playwright variable) | Where the read-only discovery of the Hermes-bundled Playwright Chromium looks. `0` (inside `node_modules`) is not searched. |
| `OMES_BROWSER_WORKER_PROFILE_ROOT` | unset (`unknown`) | Operator | Absolute path of the worker's per-job profile directory (a real directory, mode `0700`, owned by the invoking user). Only its immediate children's names, types and mtimes are read. |
| `OMES_BROWSER_WORKER_SESSION_MAX_AGE_SECONDS` | `3600` | Operator | Session ceiling: an automation browser process or an unreferenced profile directory older than this is an orphan/leftover (`blocked`). OMES has no lease table, so raise it for legitimately long jobs. |
| `OMES_BROWSER_WORKER_HEARTBEAT_FILE` | unset (`unknown`) | Operator | Absolute path of a file the worker touches periodically. Only its type, mode and **mtime** are read; its content never is. |
| `OMES_BROWSER_WORKER_HEARTBEAT_MAX_AGE_SECONDS` | `120` | Operator | Heartbeat freshness window; older is `degraded`. |
| `OMES_BROWSER_WORKER_DISK_MIN_MB` | `2048` | Operator | Minimum free disk on the profile root's (else `$HOME`'s) filesystem. |
| `OMES_BROWSER_WORKER_MEM_MIN_MB` | `2048` | Operator | Minimum `MemAvailable`. |
| `OMES_BROWSER_WORKER_CPU_MIN` | `2` | Operator | Minimum usable CPUs. |
| `OMES_BROWSER_WORKER_CDP_PORTS` | `9222-9229` plus any listed | Operator | Comma-separated extra ports treated as CDP listeners (non-loopback bind is `blocked`). |
| `OMES_BROWSER_WORKER_MCP_PORTS` | `8931` plus any listed | Operator | Comma-separated extra ports treated as MCP listeners (non-loopback bind is `blocked`). |
| `OMES_PS_BIN` | `ps` | Test-only | Overrides the `ps` binary used for the process-table probe (same purpose as `OMES_SS_BIN`, section 18). Not intended for operator use. |

## 16. `omes health agent|gateway` / `lib/omes/py/health/hermes.py` (issue #79)

See [docs/hermes-integration.md §17](hermes-integration.md#17-health-and-readiness-issue-79)
for what each variable affects. `OMES_HEALTH_TIMEOUT` is shared with §22.

| Variable | Default | Kind |
|---|---|---|
| `OMES_GATEWAY_MODE` | `user` | Operator |
| `OMES_HEALTH_DISK_MIN_MB` / `OMES_HEALTH_MEM_MIN_MB` | `512` / `256` | Operator |
| `OMES_HERMES_GATEWAY_HEALTH_URL` | unset | Operator (loopback-only) |
| `OMES_HERMES_GATEWAY_HEALTH_TOKEN_FILE` | unset | Operator (file path, never a value) |
## 17. `content` Telegram approval front end (optional; issue #65)

Outbound-only — see [docs/content-distribution.md](content-distribution.md)
section 14 and `skills/content/SKILL.md`. `TELEGRAM_BOT_TOKEN` and
`TELEGRAM_ALLOWED_USERS` are **not** OMES variables; they live in
`$HERMES_HOME/.env` and are read from there, by key only, exactly as
`modules/hermes-gateway/telegram-allowlist.sh` already does.

| `OMES_CONTENT_APPROVERS` | unset (no Telegram approvers authorized) | Operator | Comma-separated numeric Telegram user ids this OMES install treats as authorized content approvers. Effective authorization is this set **intersected with** `TELEGRAM_ALLOWED_USERS` from `$HERMES_HOME/.env` — an id in only one is never authorized. Read by `lib/omes/py/content/telegram.py::load_approvers()`. Only enforced for `--channel telegram`; the default `--channel cli` approval path ignores it. |
| `OMES_CONTENT_TELEGRAM_CHAT_ID` | unset | Operator | Default `--chat-id` for `omes content notify`/`omes content status --telegram` when the flag is omitted. Read by `lib/omes/py/content/cli.py`. |
| `OMES_CONTENT_TELEGRAM_API_BASE` | `https://api.telegram.org` | Test-only | Overrides the Telegram API base URL so `tests/py/content/test_telegram.py` can point at a local stdlib fake HTTP server instead of the real Telegram API. Not intended for operator use. Read by `lib/omes/py/content/telegram.py`. |
| `HERMES_HOME` | `$HOME/.hermes` | Operator (existing, Hermes-owned) | Where `lib/omes/py/content/telegram.py` reads `TELEGRAM_BOT_TOKEN` and `TELEGRAM_ALLOWED_USERS` from `.env`, by key only — it never reads or writes any other key in that file. Same variable `hermes`/`hermes-gateway` already use (section 7/8 above). |

## 18. `omes audit exposure` / `lib/omes/py/health/exposure.py` (issue #80)

See [docs/hermes-integration.md §18](hermes-integration.md#18-exposure-audit-issue-80).

| Variable | Default | Kind |
|---|---|---|
| `OMES_EXPOSURE_ALLOW` | unset | Operator (`"host:port,host:port"`) |
| `OMES_SS_BIN` / `OMES_UFW_BIN` | `ss` / `ufw` | Test-only |

## 19. `omes health versions` / `lib/omes/py/provenance/versions.py` (issue #83)

See [docs/compatibility-evidence.md](compatibility-evidence.md) for the full field list.
This command reads no variable beyond what its host facts already come from
(`OMES_HERMES_HOME` §7, `OMES_HEALTH_TIMEOUT`-style bounding is internal to
`versions.py` and not independently configurable at this time); it never reads
`$HERMES_HOME/.env`.

## 20. `omes agent-backup` / `lib/omes/py/hermesbackup/` (issue #82)

See [docs/hermes-backup.md](hermes-backup.md) for the full class-to-path
mapping and command reference.

| Variable | Default | Kind |
|---|---|---|
| `HERMES_HOME` / `OMES_HERMES_HOME` | `~/.hermes` | Operator (same resolution as `modules/hermes`) |
| `OMES_BACKUP_KEEP` | `10` | Operator - same retention knob `lib/omes/backup.sh` uses, applied here too |

## 21. `omes audit provenance` / `lib/omes/py/provenance/audit.py` (issue #84)

See [docs/provenance.md](provenance.md) for the full field list and remediation guidance.

| Variable | Default | Kind |
|---|---|---|
| `OMES_HERMES_INSTALLER_SHA256` | unset | Operator — pins the expected sha256 of the Hermes installer (§7); a mismatch aborts install before execution, and the resulting provenance record's `checksum.status` reflects whether a pin was used. |

## 22. `omes agent` / `lib/omes/py/agent/` (issue #87)

See [docs/agent-deployment.md](agent-deployment.md) for the full manifest
format, CLI reference, and lifecycle model.

| Variable | Default | Kind | Meaning |
|---|---|---|---|
| `OMES_CONFIG_DIR` | `/etc/omes` (root) / `${XDG_CONFIG_HOME:-$HOME/.config}/omes` (user) | Operator | Root of `agents/<name>.json` manifests. New in this issue - the config-dir analog of the pre-existing `OMES_STATE_DIR` (§1), same root/user-scope split. |
| `OMES_AGENT_HARDENING` | `conservative` | Operator | `off`, `conservative`, or `strict`; any other value falls back to `conservative`. Governs the reused `modules/hermes-gateway/hardening.sh` directives in the per-agent drop-in - a separate variable from `OMES_HERMES_HARDENING` (§8a) because it governs a different (per-agent) unit. |
| `OMES_AGENT_SYSTEM_HOME_ROOT` | `/var/lib/omes` | Operator | Root under which `system`-mode agents' isolated `HERMES_HOME` trees are created (`<root>/agents/<name>/hermes`). |
| `OMES_AGENT_SYSTEM_UNIT_DIR` | `/etc/systemd/system` | Test-only | Overrides where `system`-mode agent unit files/drop-ins are written, mirroring `OMES_HERMES_GATEWAY_SYSTEM_DROPIN_DIR` (§8). |
| `OMES_HEALTH_TIMEOUT` | `10` (seconds) | Operator | Shared with §16 - bounds every probe `omes agent health` makes. |

`spec.backend: "compose"` (issue #96, rootless Docker Compose isolation
backend) reuses `OMES_CONFIG_DIR`, `OMES_STATE_DIR`, and
`OMES_HEALTH_TIMEOUT` above unchanged and introduces no new environment
variables of its own - the compose project name, network, and rendered
file path are all derived from the manifest and `OMES_STATE_DIR`/
`OMES_CONFIG_DIR`, never from a separate override. See
[docs/agent-deployment.md section 8](agent-deployment.md) for the
manifest's own `spec.compose` fields (image, project, network, user,
capDrop, readOnlyRootfs, egress, volumes, ports) and
[docs/testing.md](testing.md) for `tests/shims/docker`'s
`SHIM_DOCKER_*` test-only knobs.

## 23. `job` extension command (issue #90; `lib/omes/cmd/job.sh`, `lib/omes/py/jobs/`)

The OMES-side control job runner used by a future Control Center (issue
#89). Never referenced by any installer profile. See
[docs/jobs.md](jobs.md) for the full design.

| Variable | Default | Kind | Meaning |
|---|---|---|---|
| `OMES_JOBS_TENANT_ID` | unset (default-deny) | Operator | The tenant this OMES instance is enrolled under. If unset, `omes job submit` refuses every request with `tenant_not_configured` (default-deny, no implicit tenant; hosts that submitted jobs without it must now set it). If set, a request whose `tenant_id` does not match is rejected as cross-tenant (`cross_tenant_rejected`). Neither rejection is written to the job audit log (no job exists to attach it to). The pull worker (`omes worker`) does not need this variable: it uses the tenant it was enrolled under (`omes worker enroll --tenant`). Read by `lib/omes/py/jobs/store.py`. |
| `OMES_JOBS_SERVER_ID` | unset (not checked) | Operator | If set, a request whose `target.server_id` does not match is rejected as cross-tenant (not written to the job audit log). |
| `OMES_JOBS_AUTO_APPROVE` | `preflight,status,health_resources,backup` | Operator | Comma-separated allowlist of operation names that `omes job run` may auto-approve from `queued` without an explicit `omes job approve`. A destructive operation (`restore`, `rollback`, `stop`, `configure`) is never auto-approvable regardless of this list. |
| `OMES_JOBS_TTL_SECONDS` | `3600` | Operator | Age (from `created_at`) after which `omes job expire` moves a `queued`/`approved` job to `expired`. |
| `OMES_JOBS_ORPHAN_LEGACY_SECONDS` | `3600` | Operator | Minimum age (from `updated_at`) before `omes job reconcile` treats a `running` job that has no recorded runner identity (written before #271) as an orphan candidate. Jobs with runner identity are judged by boot id and pid, not by age. |
| `OMES_JOBS_CANCEL_WAIT_SECONDS` | `30` | Operator | Bounded wait (0 < value <= 300) for the recorded executor to exit after `omes job cancel` sent it SIGTERM (issue #395). If it is not proven gone by then the job stays `running` and the result is `failed`/`outcome_unknown`; a timeout is never success. A cancellation younger than this plus 60 s is left alone by `omes job reconcile`. |
| `OMES_JOB_RECONCILE_INTERVAL_MIN` | `15` | Operator | Only read by the opt-in `modules/job-reconcile-timer` when you install it (integer 5-1440, minutes between `omes job reconcile` runs); the module also requires `OMES_JOBS_TENANT_ID` and writes it to `~/.config/omes/job-reconcile.env`. Off by default; see `docs/jobs.md` §7.3. |
| `OMES_JOBS_TIMEOUT_SECONDS` | `120` | Operator | Per-command timeout for both the operation's execution and its read-back verification. A timeout is never reported as success. |
| `OMES_JOBS_TEST_MODE` | unset | Test-only | Must be `1` for `OMES_JOBS_TEST_ARGV_OVERRIDE` to have any effect; a stray override env var alone never redirects real execution. |
| `OMES_JOBS_TEST_ARGV_OVERRIDE` | unset | Test-only | A JSON array replacing the argv `omes job run` would otherwise execute, used by `tests/py/jobs/test_runner.py` to exercise the timeout path deterministically. Never set in a production deployment. |

## 24. `omes health inference-endpoint` / `lib/omes/py/health/inference_endpoint.py` (issue #292)

Read-only evidence for an already-configured local/private OpenAI-compatible inference endpoint; see
[docs/cli.md §4.13](cli.md#413-omes-health-layered-healthreadiness-checks) and
[docs/ai-inference-serving-architecture.md §3](ai-inference-serving-architecture.md). None of these variables holds a
secret: the endpoint is a non-secret reference (a URL carrying credentials is rejected and redacted, never used), OMES
reads no token or API key from the environment for this command (a credentialed endpoint is reached only through the explicit `--credential-ref` flag, below), and nothing is read from Hermes configuration or private stores.

| Variable | Flag equivalent | Default | Kind | Meaning |
|---|---|---|---|---|
| `OMES_INFERENCE_ENDPOINT` | `--endpoint <url>` | unset | Operator | Base URL `http(s)://host[:port][/prefix]` of the endpoint to observe. Unset means `not_applicable` (nothing is guessed or discovered). Userinfo, query strings and fragments are rejected. Prefer the variable over the flag: argv is visible to other local users. |
| `OMES_INFERENCE_MODEL` | `--model <id>` | unset | Operator | Model id that must be advertised by `GET /v1/models` (exact match). Unset means model availability is `unknown`, so the result is never ready. |
| `OMES_INFERENCE_ENDPOINT_SCOPE` | `--scope <loopback\|private>` | `private` | Operator | Allowed destination scope. `private` allows loopback plus RFC 1918/IPv6 ULA; `loopback` allows loopback only. Public, link-local (including instance metadata), multicast, unspecified, shared/CGNAT and reserved addresses are always refused; there is no override. |
| `OMES_INFERENCE_CA_FILE` | `--ca-file <path>` | unset (system trust store) | Operator | PEM CA bundle used to verify an `https` private endpoint's certificate. Certificate and host name verification can never be disabled. |
| `OMES_HEALTH_TIMEOUT` | — | `10` (seconds) | Operator | Shared with `omes health agent\|gateway\|ollama`. For this command it is the total deadline for DNS, connect, TLS and the single request (clamped to 0.1 to 30 seconds). With `--active-probe` (issue #354) the deadline applies separately to the GET and to the one synthetic POST. |
| — | `--active-probe` | off | Operator | Opt-in only through this flag; there is deliberately no environment variable, so a stray variable can never cause a prompt to be sent. Sends one fixed, non-sensitive chat request after every other required layer passed; see [docs/cli.md §4.13](cli.md#413-omes-health-layered-healthreadiness-checks). |
| — | `--probe-tool-call`, `--probe-stream` | off | Operator | Opt-in flags, valid only together with `--active-probe` (usage error otherwise); no environment variable. Each adds one more fixed synthetic request (a fixed harmless tool-call fixture, a fixed `stream: true` fixture) and its own layer, after the plain probe passed; see docs/cli.md §4.13. |
| — | `--credential-ref file:<abs path>\|systemd:<name>` | off | Operator | Issue #354. Names a `secret_reference` (never the secret): an operator-owned `0600`/`0400` regular file, or a file under `$CREDENTIALS_DIRECTORY` (systemd `LoadCredential=`). Valid only together with `--active-probe` (usage error otherwise). There is deliberately no environment variable that supplies, names or enables a credential; the only variable consulted is systemd's own `CREDENTIALS_DIRECTORY`, and only for the `systemd:` form. The token is read at probe time, sent only as `Authorization: Bearer` to the vetted destination, and never logged or printed; see [docs/cli.md §4.13](cli.md#413-omes-health-layered-healthreadiness-checks). |

## 24a. `omes health resources` / `lib/omes/py/health/resources.py` (issue #404)

Read-only host capacity snapshot; see [docs/cli.md §4.13](cli.md#413-omes-health-layered-healthreadiness-checks) and
`contracts/control-center/v1/health-resources.snapshot.schema.json`. The command reads `/proc` and `statvfs` directly and
no other environment variable: nothing from the environment other than the alias below is ever read into its output.

| Variable | Flag equivalent | Default | Kind | Meaning |
|---|---|---|---|---|
| `OMES_HOST_ALIAS` | — | unset | Operator | Non-secret, operator-chosen host label echoed as `host.alias` in the snapshot. Must match `^[A-Za-z0-9][A-Za-z0-9_.:-]{0,62}$`; anything else is reported as `alias_invalid` and never echoed. Unset means `host.alias` is `unavailable` (`alias_not_configured`); the machine hostname is never substituted. Do not put a secret, URL or credential here. |
| — | `--previous <file>` | unset | Operator | An earlier snapshot (JSON, at most 1 MiB, validated against the contract) used only to compute `delta`. OMES never writes a snapshot or any state for this command; the caller keeps the previous file. |

## 25. Reserved but not read by any code path yet

None known as of this writing — every variable above is read somewhere in the tree. If you add a new `OMES_*` variable, add a row here in the same pull request (`CONTRIBUTING.md` §7, docs-accuracy rule).

<!-- OMES-MERMAID: docs/configuration.md -->

## Visual summary

```mermaid
flowchart TD
    CLI[Global CLI flags/env] --> State[State, backup, logging]
    State --> Modules[Per-module env vars]
    Modules --> Bootstrap[install/bootstrap.sh env vars]
    Modules --> CIVars[scripts/test-matrix.sh env vars]
```
