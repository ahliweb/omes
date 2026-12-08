# OMES CLI Reference

> Status: implemented (issue #14). Full command reference for `bin/omes` as it exists in this
> repository today. `docs/architecture.md` Sections 3, 8, and 9 are the authoritative execution
> model / logging / exit-code contracts; this document is the operator-facing reference built on
> top of them, with a synopsis, flags, JSON schema, and worked examples per command.
>
> For an end-to-end Hermes deployment runbook rather than a per-command
> reference, see [docs/hermes-deployment-guide.md](hermes-deployment-guide.md).

## 1. Global flags and environment variables

Every command accepts these flags, in any order, after the command name:

| Flag | Env var equivalent | Meaning |
|---|---|---|
| `--profile <name>` | — | `server`, `desktop`, or `hermes`. Selects a profile's module set (`check`/`install`/`uninstall`). |
| `--module <name>` | — | Select one module (repeatable). Combine with `check`/`install`/`backup`/`uninstall`. |
| `--dry-run` | `OMES_DRY_RUN=1` | Print planned actions, mutate nothing. |
| `--json` | `OMES_JSON=1` | Emit exactly one JSON object on stdout; all logging moves to stderr/the log file. |
| `--yes` | `OMES_NONINTERACTIVE=1` | Auto-confirm a mutating action instead of prompting interactively. |
| `--verbose` | `OMES_VERBOSE=1` | Also print `DEBUG`-level lines to the console (they always go to the log file regardless). |
| `--log-file <path>` | `OMES_LOG_FILE` | Override the log file location (default: `<state-dir>/logs/omes-<UTC timestamp>.log`). |
| `--allow-docker-group` | — | Opt in to granting root-equivalent `docker` group access (prints a warning; `containers` module, not yet implemented). |
| `--from <timestamp>` | — | (`restore`) target a specific backup session instead of the latest. |
| `--list` | — | (`restore`) list available backup sessions, then exit; no restore happens. |
| `--reason <text>` | — | (`backup`) short reason recorded in the session's `META`. Default: `manual`. |
| `--purge-packages` | — | (`uninstall`) also remove the packages OMES recorded as installed by the target module(s). |

Other environment variables: `OMES_STATE_DIR` (override the state directory for either scope),
`OMES_ROOT` (repository root; normally auto-detected from `bin/omes`'s own path),
`OMES_BACKUP_KEEP` (retention count for `backup_prune`, default 10),
`OMES_ASSUME_ONLINE=1` / `OMES_ASSUME_OFFLINE=1` (force `detect_network`'s result, mainly for
testing), `NO_COLOR` (disable ANSI color in human output per https://no-color.org/).

**Root/user scope.** Every module declares `MODULE_SCOPE=root` or `MODULE_SCOPE=user`.
`check`/`install`/`uninstall` run only the modules matching the *current* effective privilege
and skip the rest, printing the exact follow-up command. `--module <name>` naming a module
whose scope does not match the current privilege is a privilege usage error (**exit 5**,
no mutation) — see `docs/architecture.md` Section 4.5 and
[ADR-0005](adr/0005-root-and-user-scope-separation.md).

## 2. Exit codes

**Contract — stable across releases** (`docs/architecture.md` Section 9):

| Code | Meaning |
|---|---|
| 0 | Success |
| 1 | General/unexpected error (includes a failed `omes doctor` check, i.e. at least one `FAIL`) |
| 2 | Usage error (bad flags, missing dependency, `MODULE_REQUIRES` cycle) |
| 3 | Unsupported platform (OS/arch) — detected BEFORE any mutation |
| 4 | Preflight failed (one or more `module_check` failed, including a package not found in the configured repos or network absent during check — `docs/packages.md` Section 5; no mutation occurred) |
| 5 | Privilege error (an explicit `--module <name>` request whose scope does not match the current privilege) |
| 6 | Module apply failed (message names the module) |
| 7 | Verification failed (message names the module) |
| 8 | Network required but unavailable (mid-`module_apply`, or a command that legitimately needs it — e.g. `omes update`'s fetch) |
| 9 | Backup/restore failed (corrupt `MANIFEST`, checksum mismatch, no backup found — message names the reason/path) |
| 10 | Rollback failed (`omes uninstall`'s `module_rollback`/managed-path rollback failed; message names the module) |

Exit codes 0–10 are reserved and stable; a future addition uses the next unused integer.

## 3. JSON output contract

With `--json` (or `OMES_JSON=1`), every command below emits **exactly one** JSON object on
stdout for the whole invocation, e.g. `{"command":"check","ok":true,...,"exit_code":0}`. No
other stdout noise is permitted — anything that would normally go to human stdout (progress
lines, warnings) instead goes to stderr and/or the log file, so `omes ... --json | jq .` always
works. Every object has at least `command` (string), `ok` (boolean), and `exit_code` (number,
mirroring the process's actual exit code); this is the schema piece common to all of them.
Field names below are stable; new fields may be added, existing ones are not removed or
repurposed without a major-version note in `CHANGELOG.md`.

## 4. Commands

### `omes check`

**Synopsis:** `omes check [--profile <name> | --module <name>...] [--json]`

Runs platform detection and every resolved module's `module_check` — **no mutation**. Safe to
run any time, as any user, offline (network absence is reported as a named check, not a crash).

**Exit codes:** 0 (ok), 3 (unsupported platform), 4 (a `module_check` failed), 5 (explicit
`--module` wrong-scope request).

**JSON schema:**

```json
{
  "command": "check",
  "ok": true,
  "platform": {"os_id": "ubuntu", "os_version_id": "24.04", "os_codename": "noble",
    "os_pretty": "Ubuntu 24.04.1 LTS", "arch": "amd64", "tier": "tier1", "virt": "none",
    "session": "server", "privilege": "root", "network": "online"},
  "checks": [{"name": "os", "ok": true, "detail": "Ubuntu 24.04.1 LTS tier=tier1"}],
  "exit_code": 0
}
```

**Examples:**

```bash
omes check                              # platform-only checks (no --profile/--module)
omes check --profile server             # + every server-profile module's module_check
sudo omes check --profile server --json | jq '.checks[] | select(.ok==false)'
```

### `omes install`

**Synopsis:** `omes install (--profile <name> | --module <name>...) [--dry-run] [--yes] [--json]`

Check-all-then-apply: runs every resolved module's `module_check`; if any fails, exits 4 with
no mutation. Otherwise backs up, applies, and verifies each module in `MODULE_REQUIRES` order.
Requires `--yes` (or an interactive TTY confirmation) to mutate; `--dry-run` prints the plan and
touches nothing. On success with `--profile`, records `omes.profile` in state (visible in
`omes status`).

**Exit codes:** 0, 2 (no `--profile`/`--module`, or nothing resolved), 3, 4, 5, 6 (a module's
`module_apply` failed — or exit 8 specifically when it failed because network became
unavailable mid-apply, `docs/packages.md` Section 5), 7 (a module's `module_verify` failed).

**JSON schema (success):**

```json
{"command": "install", "ok": true,
 "modules": [{"name": "apt-base", "status": "applied"}], "exit_code": 0}
```

On a preflight failure: `{"command":"install","ok":false,"failed_checks":[{"name":"apt-base","detail":"..."}],"exit_code":4}`.

**Examples:**

```bash
sudo omes install --profile server --dry-run    # see exactly what would happen
sudo omes install --profile server --yes        # apply for real
omes install --module hermes --yes              # apply a single user-scope module
```

### `omes status`

**Synopsis:** `omes status [--json]`

Read-only, fully offline (the `evidence` section below only ever runs read-only,
timeout-bounded local probes - it never requires network access). Platform, the profile most
recently installed against this scope's state dir, every recorded module's status/`applied_at`/
version, backup session count, the most recent log file path, and (issue #83) an `evidence`
snapshot of runtime version/compatibility evidence.

**Exit codes:** 0 only (status never fails on its own).

**JSON schema:**

```json
{
  "command": "status", "ok": true,
  "platform": {"...": "..."},
  "profile": "server",
  "state_dir": "/var/lib/omes",
  "modules": [{"name": "apt-base", "status": "applied",
    "applied_at": "2026-09-18T10:00:00Z", "version": "0.1.0"}],
  "backup_count": 3,
  "last_log": "/var/lib/omes/logs/omes-20260918T100000Z.log",
  "evidence": {"ok": true, "generated_at": "2026-09-19T01:00:00Z",
    "components": {"...": "..."}, "warnings": []},
  "exit_code": 0
}
```

`evidence` is exactly the same object `omes health versions --json` emits (same top-level keys:
`ok`, `generated_at`, `components`, `warnings`) - see
[docs/compatibility-evidence.md](compatibility-evidence.md) for every component it records, and
§4.13 below for the standalone `omes health versions` command. When the evidence collector
cannot run at all (python3 missing, or an internal collector error), `evidence` is instead
`{"ok": false, "error": "..."}` - the surrounding `omes status` JSON object is still exactly one
valid object either way, and `omes status`'s own `ok`/`exit_code` are unaffected. In human mode,
a short `status evidence:` summary is printed after the log line, using the same per-component
`value`/`null (<reason>)` formatting as `omes health versions`' human output.

**Example:** `omes status --json | jq '.modules[] | select(.status=="failed")'`
**Example:** `omes status --json | jq '.evidence.components.hermes.value'`

### `omes modules`

**Synopsis:** `omes modules [--json]`

Lists every module under `modules/` with its scope, description, and current status.

**Exit codes:** 0 only.

**JSON schema:** `{"command":"modules","ok":true,"modules":[{"name":"apt-base","description":"...","scope":"root","status":"not-applied"}],"exit_code":0}`

### `omes doctor`

**Synopsis:** `omes doctor [--json]`

Health checks, read-only and offline: platform tier, required commands (`bash`, `sha256sum`,
`dpkg-query`, `apt-get`, `apt-cache`, `git`), state dir/file integrity and permissions
(`0700`/`0600`), every `applied` module's `module_verify` (skipped with `WARN` if the current
privilege can't run it, or if the module was removed from disk), an optional per-module
`module_doctor` hook (any module MAY define this function for deeper self-diagnosis — additive
to the module contract in `docs/architecture.md` Section 4; not required), every **deployed**
`omes agent` (issue #87/#96 follow-up — see section 4.18 `omes agent doctor` below; skipped
entirely, not a `WARN`, when no agent has ever been declared), the opt-in `browser_worker` readiness
row (issue #298 — see section 4.13 `omes health browser-worker`; skipped entirely unless
`OMES_BROWSER_WORKER_ID` is set, `OK` only for state `ready`, otherwise `WARN` with the state and
reason codes, never `FAIL`), backup session availability, and log directory writability. Each check
reports `OK`, `WARN`, or `FAIL`.

**Exit codes:** 0 when no check is `FAIL` (a `WARN` alone does not fail the run); 1 when at
least one check is `FAIL`.

**JSON schema:**

```json
{
  "command": "doctor", "ok": true,
  "checks": [
    {"name": "platform", "level": "OK", "detail": "Ubuntu 24.04.1 LTS tier=tier1"},
    {"name": "cmd:git", "level": "OK", "detail": "found on PATH"},
    {"name": "state_dir", "level": "OK", "detail": "/var/lib/omes (mode 700)"},
    {"name": "module:apt-base", "level": "OK", "detail": "verified"},
    {"name": "backups", "level": "OK", "detail": "3 session(s) available"},
    {"name": "log_writable", "level": "OK", "detail": "/var/lib/omes/logs"}
  ],
  "exit_code": 0
}
```

**Example:** `sudo omes doctor --json | jq '.checks[] | select(.level!="OK")'`

The `hermes-gateway`/`hermes-gateway-system` `module_doctor` hooks additionally report the
active systemd hardening profile (`off` by default) and resolved resource limits — see
[`docs/hermes-hardening.md`](./hermes-hardening.md) for the `OMES_HERMES_HARDENING` opt-in.

### `omes update`

**Synopsis:** `omes update [--dry-run] [--json]`

Updates the OMES checkout itself via `git` (fetch, then a fast-forward-only merge of the
current branch's upstream) — **never** applies any module. Refuses on a dirty working tree, a
detached `HEAD`, or a diverged/missing upstream. On success, re-runs `omes check` (never
`install`) and exits with **check's own result**, so `omes update`'s final human/JSON output on
a successful update IS `omes check`'s output for the freshly-updated checkout — this is
intentional (documented here, not duplicated as a second envelope).

**Exit codes:** 0 (up to date or fast-forwarded, `check` then exits 0), 1 (not a git checkout,
dirty tree, detached `HEAD`, fetch/merge failed), 3/4 (whatever `check` returns after a
successful update), 8 (network unavailable for the fetch).

**JSON schema (dry-run):** `{"command":"update","ok":true,"branch":"main","exit_code":0}`.
**On a real, successful update:** `check`'s schema (Section 4 above), `"command":"check"`.

**Examples:**

```bash
omes update --dry-run     # see whether a fast-forward is even possible
omes update               # fetch + ff-only merge, then re-run `omes check`
```

### `omes backup`

**Synopsis:** `omes backup [--module <name>] [--reason <text>] [--dry-run] [--json]`

Creates an on-demand backup session covering every path in `module.<name>.managed_paths` for
the given `--module`, or every currently-recorded module's managed paths when `--module` is
omitted. Prunes to the last `OMES_BACKUP_KEEP` sessions (default 10) afterward.

**Exit codes:** 0 only (nothing to back up is not an error).

**JSON schema:** `{"command":"backup","ok":true,"backup_dir":"/var/lib/omes/backups/20260918T100000Z","files_backed_up":2,"exit_code":0}`

**Examples:**

```bash
omes backup --module hermes --reason "before manual edit"
omes backup --dry-run       # see what would be backed up
```

### `omes restore`

**Synopsis:** `omes restore [--from <timestamp>] [--list] [--dry-run] [--yes] [--json]`

Restores files from a backup session (the given `--from <timestamp>`, or the latest), verifying
each file's sha256 against the session's `MANIFEST` before writing, restoring mode/ownership
(`cp -a`), and taking a fresh `pre-restore-backup` of anything it is about to overwrite.
**Works fully offline.** `--list` prints every available session (timestamp, module, reason,
started_at) and exits without restoring anything. See `docs/rollback.md` for the full recovery
walkthroughs.

**Exit codes:** 0, 1 (declined confirmation without `--yes`), 9 (no backup found, corrupt
`MANIFEST`, or a checksum mismatch — message names the reason/path).

**JSON schema:** `{"command":"restore","ok":true,"exit_code":0}` (restore), or with `--list`:
`{"command":"restore","ok":true,"backups":[{"timestamp":"20260918T100000Z","module":"apt-base","reason":"pre-apply","started_at":"2026-09-18T10:00:00Z"}],"exit_code":0}`.

**Examples:**

```bash
omes restore --list                      # see what's available (read-only)
omes restore --yes                       # restore the latest session
omes restore --from 20260918T100000Z --yes --dry-run   # preview a specific one
```

### `omes uninstall`

**Synopsis:** `omes uninstall [--profile <name>] [--module <name>...] [--purge-packages] [--dry-run] [--yes] [--json]`

Resolves target modules **from state only** (never a module OMES never recorded as applied),
runs `module_rollback` plus the generic managed-path rollback (restore a path some backup
captured as pre-existing; remove a path no backup ever captured, i.e. OMES created it fresh) in
**reverse** dependency order. Always prints the packages a module installed and the exact
`apt-get remove` command; removes them only with `--purge-packages`, and only the ones recorded
for that module. See `docs/rollback.md` for the full policy and recovery walkthroughs.

**Exit codes:** 0, 1 (declined confirmation), 5 (explicit `--module` wrong-scope request), 10
(a module's rollback failed — message names the module).

**JSON schema:** `{"command":"uninstall","ok":true,"modules":[{"name":"apt-base","status":"removed"}],"exit_code":0}`

**Examples:**

```bash
sudo omes uninstall --dry-run                  # preview
sudo omes uninstall --yes                      # roll back every applied module (this scope)
sudo omes uninstall --module apt-base --purge-packages --yes
```

### `omes version`

**Synopsis:** `omes version [--json]`

Prints the `VERSION` file contents. **Exit codes:** 0 only.
**JSON schema:** `{"command":"version","ok":true,"version":"0.1.0","exit_code":0}`

### `omes help`

**Synopsis:** `omes help` / `omes --help` / `omes -h` / `omes` (no arguments; exits 2 in this
last form only, since no command was given)

Prints the full usage text (commands, global flags, exit codes). **Exit codes:** 0 (`omes
help`), 2 (no command given at all).
**JSON schema:** `{"command":"help","ok":true,"usage":"<the same text as human mode>","exit_code":0}`

## 4.12 Extension commands

Additional top-level commands are loaded from `lib/omes/cmd/<name>.sh`
(see [lib/omes/cmd/README.md](../lib/omes/cmd/README.md)). `omes help`
lists them under "Extension commands". For an extension command,
`bin/omes` parses global flags only up to the first token it does not
recognize; everything from that token on (subcommands, names,
command-specific flags) is passed to the extension verbatim. Put global
flags directly after the command word:

```bash
omes <extension> --json <subcommand> <args...>   # --json parsed by bin/omes
omes <extension> <subcommand> --json             # --json passed to the extension
```

Extension commands follow the same exit-code and JSON contract as the
built-in commands.

## 4.13 `omes health` (layered health/readiness checks)

**Synopsis:** `omes health [agent|gateway] [--json] [--mode <user|system>]` /
`omes health ollama [--json] [--profile <name>] [--model <id>]` /
`omes health agent-runtime [--json] [--profile-home <path>]` /
`omes health inference-endpoint [--json] [--endpoint <url>] [--model <id>] [--scope <loopback|private>] [--ca-file <path>] [--active-probe [--probe-tool-call] [--probe-stream]]` /
`omes health acp [--json] [--profile-home <path>]` /
`omes health budget [--json] [--profile-home <path>]` /
`omes health resources [--json] [--previous <snapshot.json>]` /
`omes health browser-worker [--json] [--worker-id <id>] [--capability-profile <deterministic|ai_assisted>] [--model <id>]`

`omes health` (or `omes health agent`) and `omes health gateway` run the
layered host/runtime/gateway/provider/channel readiness model for the
Hermes deployment (issue [#79](https://github.com/ahliweb/omes/issues/79),
via [`lib/omes/py/health/hermes.py`](../lib/omes/py/health/hermes.py)) and
print `{"layers": {...}, "ready": bool, "connected": bool}`. See
[docs/hermes-integration.md §17](hermes-integration.md#17-health-and-readiness-issue-79)
and [docs/hermes-deployment-guide.md §9](hermes-deployment-guide.md#9-health-and-readiness)
for what each layer proves and its remediation. Exit codes: 0 ready, 7 not
ready.

`omes health ollama` and `omes health inference-endpoint` are documented below.

Implemented by [`lib/omes/cmd/health.sh`](../lib/omes/cmd/health.sh)
(issue [#71](https://github.com/ahliweb/omes/issues/71)), which delegates
to the stdlib-only [`lib/omes/py/health/ollama.py`](../lib/omes/py/health/ollama.py)
checker (ADR-0012). Runs a layered health check for the optional Ollama
local AI runtime: **service** (binary present, endpoint reachable,
`/api/version`, loopback bind-address policy), **model** (present in
`/api/tags`, loads within a bounded timeout, minimal chat smoke test,
CPU/GPU placement from `/api/ps`), and **capability** (`chat`,
`structured_output`, `tool_calling`, `embeddings`, `vision` — each
`pass`/`fail`/`not_applicable`, gated by `OMES_OLLAMA_PROFILE`). Read-only
and side-effect free; never sends real prompts or documents, only
synthetic fixtures. See [docs/ollama.md](ollama.md) for the full policy,
profiles, and remediation guidance.

`omes doctor` also runs this check (advisory, via `modules/hermes`'s
`module_doctor` hook) whenever Ollama looks configured for the install
(`OMES_OLLAMA_ENABLED=1`, or the `ollama` binary is present and
`OMES_OLLAMA_MODEL` is set) — a failure there is reported as a WARN, it
never fails `omes doctor` outright.

`omes health versions [--json]` (issue
[#83](https://github.com/ahliweb/omes/issues/83), via
[`lib/omes/versions.sh`](../lib/omes/versions.sh) and
[`lib/omes/py/provenance/versions.py`](../lib/omes/py/provenance/versions.py))
reports runtime version/compatibility evidence — OMES, OS/arch/kernel,
Hermes, gateway mode, python3, node, browser, ffmpeg, docker (client
only), Ollama, and a documented allowlist of non-secret Hermes config
keys. See [docs/compatibility-evidence.md](compatibility-evidence.md)
for the full field list and the "evidence is not a guarantee" scope note.
Exit codes: 0 (this is a read-only report, not a pass/fail gate), 1 on an
internal error only.

**Exit codes:** 0 ready, 7 not ready, 4 service missing (binary/endpoint
entirely unreachable — nothing further could be checked), 2 (usage
error, e.g. an unknown target or missing flag value).

**JSON schema:** `{"provider":"ollama-local","profile":"text","service":{"status":"pass"},"model":{"id":"...","status":"pass","processor":"..."},"capabilities":{"chat":"pass","structured_output":"not_applicable","tool_calling":"not_applicable","embeddings":"not_applicable","vision":"not_applicable"},"checks":[{"name":"...","status":"...","detail":"...","remediation":null}],"ready":true}`

**Examples:**

```bash
omes health ollama --json | jq -e '.ready'
omes health ollama --profile structured --model llama3.1
OMES_OLLAMA_MODEL=llama3.1 omes health ollama
```

`omes health inference-endpoint [--json] [--endpoint <url>] [--model <id>] [--scope <loopback|private>] [--ca-file <path>] [--active-probe [--probe-tool-call] [--probe-stream] [--credential-ref file:<abs path>|systemd:<name>]]`
(issue [#292](https://github.com/ahliweb/omes/issues/292), via
[`lib/omes/py/health/inference_endpoint.py`](../lib/omes/py/health/inference_endpoint.py),
[`endpoint_guard.py`](../lib/omes/py/health/endpoint_guard.py) and
[`pinned_http.py`](../lib/omes/py/health/pinned_http.py), stdlib only) reports **read-only, provider-neutral
evidence** about an already-configured local or private OpenAI-compatible inference endpoint. It complements
`omes health ollama` and Hermes provider readiness and replaces neither; it never configures, selects or routes a
Hermes provider, reads no Hermes configuration or private store, and the endpoint is only ever an explicit non-secret
reference (`--endpoint` or `OMES_INFERENCE_ENDPOINT`; see [docs/configuration.md §24](configuration.md#24-omes-health-inference-endpoint--libomespyhealthinference_endpointpy-issue-292)).
The design is [docs/ai-inference-serving-architecture.md §3](ai-inference-serving-architecture.md).

What it does, in order (each is a layer in the JSON):

- **config**: an endpoint was supplied and is a plain `http(s)://host[:port][/prefix]` URL. Other schemes
  (`file://`, `gopher://`, …), userinfo, query strings, fragments, control characters/CRLF and numeric-encoded hosts
  (`2130706433`, `0x7f.1`) are rejected, and a rejected value is printed as `[REDACTED]`, never echoed. No endpoint
  configured is `not_applicable`; nothing is guessed or discovered.
- **policy**: the host is resolved once and **every** resolved address must be loopback (or, with the default
  `private` scope, RFC 1918/IPv6 ULA). Public, link-local (including `169.254.169.254` instance metadata),
  multicast, unspecified, shared/CGNAT and reserved addresses fail before any connection is made; IPv4-mapped IPv6 is
  unwrapped and judged as the embedded IPv4 address. There is no override for public addresses.
- **network / tls / api**: one bounded `GET <prefix>/v1/models` (the entire request allowlist; no prompt, no
  `Cookie` header, no `Authorization` header unless `--credential-ref` is passed, no proxy variables honored, `Accept-Encoding: identity`) sent to the vetted
  address with the original host name as `Host`/SNI. `https` uses TLS 1.2+ with certificate chain and host name
  verification that can never be disabled (`--ca-file`/`OMES_INFERENCE_CA_FILE` supplies a private CA). Redirects are
  never followed (3xx is `fail`, reason `redirect_not_followed`); the body is capped at 1 MiB; the total deadline is
  `OMES_HEALTH_TIMEOUT` (default 10 s, max 30 s) including a slow-drip server. HTTP 401/403 is `unknown` with reason
  `auth_required` (OMES sends a token only with `--active-probe --credential-ref`); 404/405/501 is `fail` (`unsupported_api`); malformed JSON, an
  unexpected shape, an oversized body and a connection that closes mid-response are `fail`; a timeout is `unknown`.
- **model**: the configured model id (`--model`/`OMES_INFERENCE_MODEL`) is listed by the endpoint (exact match).
  Not configured is `unknown`; absent is `fail` (`model_missing`).
- **freshness**: the endpoint's HTTP `Date` is within 300 s of this host's clock; larger skew is `unknown`
  (`clock_skew_exceeded`). A server that sends no `Date` makes this layer `not_applicable`.
- **active_probe**: `not_applicable` (`active_probe_not_run`) unless the explicit `--active-probe` flag is passed
  (issue [#354](https://github.com/ahliweb/omes/issues/354)); no environment variable can enable it and no prompt is
  sent without it. See "Opt-in active synthetic probe" below.
- **active_probe_tool_call** / **active_probe_stream**: present **only** when `--active-probe` is combined with
  `--probe-tool-call` / `--probe-stream` (issue [#354](https://github.com/ahliweb/omes/issues/354)). Without those
  flags the layers do not exist, so the default and plain `--active-probe` output shapes are unchanged. See
  "Opt-in tool-call and streaming capability probes" below.

**Opt-in active synthetic probe (`--active-probe`, off by default).** Only after config, policy, network, api,
model (and, when the server sends a `Date`, freshness) have all passed, the command sends exactly one
`POST <prefix>/v1/chat/completions` to the same vetted address through the same pinned connection as the GET: the
same loopback/private-only destination policy (metadata, link-local, public and other refused addresses never get a
request, with or without the flag), no redirects, verified TLS, the same `OMES_HEALTH_TIMEOUT` deadline for the
request, and a 64 KiB response cap. The body is fixed and contains no user data: the configured model id, one
constant user message, `max_tokens` 8, `temperature` 0, `stream` false, no tools. There is no user-supplied prompt or
URL. No credential, `Authorization` or `Cookie` header is sent unless the operator also passes `--credential-ref`
(see "Credentialed endpoints" below); without it a 401/403 is `unknown`/`auth_required`.
The prompt and completion text are never logged, persisted or printed: the layer records only a bounded completion
character count and an allowlisted `finish_reason` (`stop|length|tool_calls|content_filter|other`).

- `pass`: HTTP 200 with a JSON `choices[0].message.content` string that is non-empty. **This is model-dependent
  evidence:** it proves only that this one fixture produced a well-formed completion from that model at that moment.
  It does not prove correctness, quality, other prompts, tool calling, streaming, load or safety, and HTTP 200 alone
  proves nothing.
- never `pass`: timeout (`unknown`/`timeout`), 401/403 (`unknown`/`auth_required`), 404/405/501 (`fail`/`unsupported_api`),
  3xx (`fail`/`redirect_not_followed`), 5xx, a non-JSON, wrongly shaped, content-encoded or oversized body, and an
  empty completion (`fail`/`empty_completion`; a reasoning model may need more than 8 tokens, so this is
  model-dependent). If the probe ran, `ready` additionally requires it to pass. If an earlier layer did not pass, or
  the model is not configured/advertised, no prompt is sent (`skipped_prior_failure`) and `limits.prompt_sent` stays
  `false`. With the flag, `limits.allowed_probes` also lists `POST /v1/chat/completions` and `limits.active_probe`
  records the bounds.

**Opt-in tool-call and streaming capability probes (`--probe-tool-call`, `--probe-stream`, off by default).** Each is
a separate opt-in flag, valid **only together with `--active-probe`** (without it the command exits 2 with a usage
error; no environment variable can enable either). They are separate flags, rather than part of `--active-probe`,
because each sends a different fixed request and many endpoints legitimately do not support tools or streaming, so
`--active-probe` alone keeps its existing meaning and result. They add the layers `active_probe_tool_call` and
`active_probe_stream` (same `pass|fail|not_applicable|unknown` model, `proves`, `source`, `authority`,
`checked_at`), appended after `active_probe` and present only when requested. Each requested layer must `pass` for
`ready`. They run in order (plain probe, tool call, stream) and only after the plain `--active-probe` layer passed:
if config, policy, network, api, model, freshness or the plain probe did not pass, the requested capability layers are
`not_applicable` (`skipped_prior_failure`) and no further request is sent. A failing tool-call layer does not stop the
stream probe once the plain probe passed. Both reuse every safety property of the plain probe: the same vetted
loopback/private address, pinned connection, no redirects, verified TLS, the `OMES_HEALTH_TIMEOUT` deadline per
request, the 64 KiB response cap, no credential header unless `--credential-ref` is passed (then the same bearer
header as the plain probe), fixed redacted reasons, and no prompt, tool argument or
streamed text in any output or log. Each request is a constant fixture with no user data or user-supplied URL.

- **Tool call** (`--probe-tool-call`): one `POST <prefix>/v1/chat/completions` with the validated model id, one
  constant message, **one fixed harmless tool** (`omes_probe_echo`, one string argument restricted to the constant
  `ok`; nothing is ever executed), `tool_choice` `auto`, `max_tokens` 64, no stream. `pass` only on HTTP 200 whose
  `choices[0].message.tool_calls` is a bounded non-empty list in which every call has `type` `function`, a non-empty
  `id`, exactly the name `omes_probe_echo` and `arguments` that is a bounded JSON string equal to an object with only
  the key `value` set to `ok`. The layer records only the call count and an allowlisted `finish_reason`. Reasons:
  `tool_call_missing` (no tool call, for example text only), `tool_call_wrong_name`, `tool_call_invalid` (bad shape,
  id, type or arguments), plus the shared `malformed_json`, `active_probe_invalid_response`, `response_too_large`,
  `auth_required`, `unsupported_api`, `redirect_not_followed`, `server_error`, `timeout`.
- **Streaming** (`--probe-stream`): one POST with the validated model id, one constant message, `max_tokens` 8,
  `stream` true, no tools, `Accept: text/event-stream`. The whole stream is read under the same 64 KiB and deadline
  caps, so an endless or slow-drip stream ends as `response_too_large` or `timeout`, and at most 256 events are
  accepted. `pass` only on HTTP 200 with a `text/event-stream` content type, only `data:` events (comment keep-alives
  are ignored), each non-terminator event a JSON OpenAI-style chunk with an object `choices[0].delta` and text-only
  `content`, at least one chunk with non-empty text in total, and a final `data: [DONE]` event with nothing after it.
  The layer records only the chunk count, a bounded character count and an allowlisted `finish_reason`. Reasons:
  `stream_not_sse` (any other content type, for example a plain JSON completion), `stream_malformed`,
  `stream_empty` (no data chunks), `stream_truncated` (no `[DONE]` or an unterminated last event), `stream_too_long`,
  `empty_completion` (chunks but no text), plus the shared status and transport reasons above.
- **Interpretation is model-dependent.** A passing tool-call layer proves only that this one fixed schema produced a
  well-formed call of that tool at that moment; a passing stream layer proves only that this one fixed request streamed
  well-formed chunks ending in `[DONE]`. Neither proves other tools or prompts, argument quality, parallel or
  multi-turn tool use, long or sustained streams, quality or correctness, and HTTP 200 alone proves nothing. A model
  that does not emit a tool call on the first turn fails `tool_call_missing`; that is a fact about this fixture, not a
  verdict on the model. With the flags, `limits.active_probe.tool_call` / `limits.active_probe.stream` record the
  bounds and `limits.prompt_sent` is `true` once any request was sent.

**Credentialed endpoints (`--credential-ref`, off by default).** An endpoint that requires a bearer token is
reached through a `secret_reference`, never through the secret itself (owner decision recorded on issue
[#354](https://github.com/ahliweb/omes/issues/354), 2026-12-08). The flag takes exactly one of two forms:

| Form | Meaning | Checks |
| --- | --- | --- |
| `--credential-ref file:<absolute path>` | An operator-owned regular file holding the token | final path component is not a symlink (`lstat` plus `O_NOFOLLOW`); regular file; owner is the effective uid; mode has no group, other, setuid, setgid or sticky bit (`0600` or `0400`) |
| `--credential-ref systemd:<name>` | The file `<name>` under `$CREDENTIALS_DIRECTORY` (set by systemd for a unit with `LoadCredential=`) | `<name>` is a plain name (letters, digits, `.` `_` `-`, 1-128 characters, no `/`, no `..`, not starting with `.` or `-`); `$CREDENTIALS_DIRECTORY` is set and an absolute, normalised path; then the same symlink, type and mode checks (the owner check is for the file form only, because systemd chooses the owner) |

It is valid **only together with `--active-probe`** (otherwise exit 2; no environment variable can supply the
reference or turn credential use on, and `OMES_*`, provider or `*_API_KEY` variables are never read for a token; the
only variable consulted is systemd's own `CREDENTIALS_DIRECTORY`, and only for the `systemd:` form). A value that
is not `file:` or `systemd:` is rejected as a usage error with a fixed message that never echoes it, so a token
pasted by mistake does not reach the terminal or a log. Note the reference itself (a path or a credential name) is
visible in the local process list; it is not a secret, the token never is on the command line.

The file must hold one token: printable ASCII with no whitespace, at most 4096 bytes, optionally followed by one
newline (what `echo`, editors and `systemd-creds` add). Behaviour:

- **When it is read.** Only after config and policy have passed and immediately before the first request, once per
  run. A refused destination, an invalid endpoint or a failed config never causes the file to be opened.
- **Where it is sent.** As exactly one `Authorization: Bearer <token>` header, on the pinned connection to the already
  vetted address, on every request of that run: the `GET /v1/models` (without it an authenticated endpoint would
  answer 401 and the probe could never be reached) and the `--active-probe`, `--probe-tool-call` and `--probe-stream`
  POSTs. Never in a URL, body, log or any other header; redirects are never followed, so it cannot be carried to
  another host. A bearer token is **never sent over plain `http` to a non-loopback address** (`credential_plaintext_non_loopback`;
  use `https` with `--ca-file`, or a loopback endpoint). `https` verification is unchanged.
- **Fail closed.** If the reference is refused, **no request is made at all** (no unauthenticated fallback), `ready`
  is `false`, and exit is 7. The token is held in a self-redacting object (`repr`, `str`, `format` and pickling show
  `[REDACTED]`), is never logged, persisted, echoed in `--json`, or placed in an error message or exception text.
- **A 401/403 with the credential** is `unknown` with reason `credential_rejected` (the endpoint's decision, not
  proof the token is bad); without the flag it stays `auth_required`.
- **No provider selection.** This only attaches a token to the endpoint the operator named. Which provider or model
  Hermes uses stays Hermes's decision.

`--json` additions, present **only** when `--credential-ref` is passed (so output without it is byte-identical to the
previous shape): a `credential` layer after `policy` (`pass`, or `fail` with a reason, or `not_applicable` /
`skipped_prior_failure`), and `limits.credential` with the reference **kind** and a status, never the path or
contents. `limits.credentials_sent` becomes `true` only when the token was attached to a request that reached the
HTTP phase.

```json
"credential": {"status": "pass", "signals": {"kind": "file"}, "authority": "omes-host", "source": "omes-credential-ref", "detail": "file credential reference read and validated; the value is never reported"}
"limits": {"...": "...", "credentials_sent": true, "credential": {"kind": "file", "status": "used", "reason": null}}
```

`limits.credential.status` is `used` (read, validated and attached), `refused` (with one of the reason codes below;
nothing was sent) or `not_used` (`skipped_prior_failure`: config or policy failed first, so the file was not read).

| Reason (`credential` layer and `limits.credential.reason`) | Meaning |
| --- | --- |
| `credential_path_invalid` | `file:` path is empty, relative, contains `..`, `//`, a trailing `/`, a NUL or is over 4096 characters |
| `credential_name_invalid` | `systemd:` name is not a plain credential name (path traversal, `/`, `..`, leading `.`, empty) |
| `credentials_directory_unset` | `systemd:` form but `$CREDENTIALS_DIRECTORY` is unset or empty |
| `credentials_directory_invalid` | `$CREDENTIALS_DIRECTORY` is not an absolute, normalised path |
| `credential_missing` | no such file |
| `credential_unreadable` | open or read failed (permission, I/O) |
| `credential_symlink` | the path is a symlink (never followed) |
| `credential_not_regular` | directory, FIFO, device or socket |
| `credential_mode_too_open` | any group, other, setuid, setgid or sticky bit (fix with `chmod 600`) |
| `credential_owner_mismatch` | `file:` form: owner is not the effective uid |
| `credential_empty` | empty, or only a newline |
| `credential_too_large` | over 4096 bytes |
| `credential_malformed` | not one printable-ASCII token (whitespace, extra lines, control or non-ASCII characters) |
| `credential_changed` | the file was replaced or changed while it was read |
| `credential_plaintext_non_loopback` | plain `http` to a non-loopback address |

Example: `omes health inference-endpoint --json --active-probe --credential-ref systemd:llm-token --endpoint https://llm.internal:8443 --ca-file /etc/ssl/internal-ca.pem --model my-model`
inside a unit that has `LoadCredential=llm-token:/etc/omes/llm-token`.

Not implemented yet (tracked in #354): an operator-supplied or per-model fixture. Output without the new flags
differs from the pre-#354 shape only in the `active_probe` layer reason (`active_probe_not_run` replaces
`active_probe_not_implemented`).

**A passing result proves** a loopback/private endpoint answered a well-formed model list that contains the
configured id, over a verified channel if `https`. It does **not** prove the model is loaded, can generate, supports
tools, or is the intended weights, and HTTP 200 alone is never treated as ready. `http` to a non-loopback private
address is permitted but is reported (`plaintext_http_non_loopback`) because the traffic is unencrypted.

**Exit codes:** 0 status is `pass`; 7 anything else (`fail`, `unknown` or `not_applicable`; read the JSON `status`);
2 usage error (unknown flag, missing flag value, invalid `--scope`).

**JSON shape** (single object on stdout; layers use the shared
[`lib/omes/py/health/model.py`](../lib/omes/py/health/model.py) layer fields `status`, `signals`, `proves`,
`remediation`, `detail`, `authority`, `source`, `compatibility_fallback`, plus the optional `reason` and
`checked_at` added by #292; statuses are `pass|fail|not_applicable|unknown`; authority is `omes-host` for OMES's own
policy/clock evaluation and `external-provider` for what the serving endpoint reports). This is the CLI evidence
shape, not a published Control Center contract: it carries `unknown` and extra fields that
`contracts/control-center/v1/health-readiness.response.schema.json` does not allow, so it must not be substituted for
that response. Example (abridged; `proves`/`remediation`/`signals` omitted):

```json
{
  "target": "inference-endpoint",
  "evidence_version": 1,
  "endpoint": "http://127.0.0.1:8000",
  "status": "unknown",
  "ready": false,
  "checked_at": "2026-10-14T12:00:00Z",
  "freshness": {"state": "fresh", "checked_at": "2026-10-14T12:00:00Z", "max_age_seconds": 300, "expires_at": "2026-10-14T12:05:00Z"},
  "layers": {
    "config":       {"status": "pass", "authority": "omes-host", "source": "omes-endpoint-config", "checked_at": "2026-10-14T12:00:00Z"},
    "policy":       {"status": "pass", "authority": "omes-host", "source": "omes-endpoint-policy", "detail": "1 address(es) vetted (loopback)"},
    "network":      {"status": "pass", "authority": "external-provider", "source": "tcp-connect"},
    "tls":          {"status": "not_applicable", "reason": "plaintext_http_loopback"},
    "api":          {"status": "unknown", "reason": "auth_required", "detail": "HTTP 401; OMES sends no credentials", "authority": "external-provider", "source": "http-get:/v1/models"},
    "model":        {"status": "not_applicable", "reason": "skipped_prior_failure"},
    "freshness":    {"status": "pass"},
    "active_probe": {"status": "not_applicable", "reason": "active_probe_not_run", "detail": "opt-in; not requested (pass --active-probe to run)"}
  },
  "limits": {"allowed_probes": ["GET /v1/models"], "scope": "private", "timeout_seconds": 10.0, "max_response_bytes": 1048576, "redirects_followed": false, "prompt_sent": false, "credentials_sent": false}
}
```

`freshness.expires_at` is when a consumer must stop trusting this record as current;
`inference_endpoint.revalidate()` downgrades stale, future-dated or unparseable-timestamp evidence to `unknown`.

**Examples:**

```bash
OMES_INFERENCE_ENDPOINT=http://127.0.0.1:8000 OMES_INFERENCE_MODEL=my-model omes health inference-endpoint
omes health inference-endpoint --json --endpoint https://llm.internal:8443 --ca-file /etc/ssl/internal-ca.pem --model my-model | jq -e '.ready'
omes health --json inference-endpoint   # no endpoint configured: status "not_applicable", ready false, exit 7
omes health inference-endpoint --active-probe --endpoint http://127.0.0.1:8000 --model my-model   # opt-in: one fixed synthetic chat request
omes health inference-endpoint --active-probe --probe-tool-call --probe-stream --endpoint http://127.0.0.1:8000 --model my-model   # opt-in: plus fixed tool-call and streaming probes
omes health inference-endpoint --json --active-probe --credential-ref file:/etc/omes/llm-token --endpoint http://127.0.0.1:8000 --model my-model   # opt-in: credentialed endpoint (0600 file; token never printed)
```

`omes health ai-privacy [--json]` (issue
[#216](https://github.com/ahliweb/omes/issues/216), via
[`lib/omes/py/health/ai_privacy.py`](../lib/omes/py/health/ai_privacy.py) and the deterministic
evaluator in [`lib/omes/py/privacy/posture_evidence.py`](../lib/omes/py/privacy/posture_evidence.py))
reports a read-only AI privacy posture/egress evidence snapshot: policy version and
classification mode, the effective provider destination class (`local`/`private`/`cloud`/`unknown`,
derived from the non-secret `model.provider` Hermes config key already vetted by `omes health
versions`), local endpoint network classification (loopback/private/public, reusing [`lib/omes/py/health/exposure.py`](../lib/omes/py/health/exposure.py)'s
existing listener audit rather than a second implementation), cloud-fallback and
network-isolation tri-state (`enabled`/`disabled`/`unknown` — a missing signal is always
`unknown`, never assumed safe), a `last_verified_at` timestamp, and the #215 local-only posture
source (implemented; `modules/hermes-restricted`). `cloud_fallback_enabled` is derived from the
non-secret `fallback_model` and `fallback_providers` Hermes config keys (same allowlist as
`model.provider`): a cloud-provider `fallback_model` is `enabled`; both keys confirmed unset (or a
demonstrably local `fallback_model` with `fallback_providers` unset) is `disabled`; a present but
deliberately unparsed `fallback_providers` list, an unlisted provider, or an unreadable config is
`unknown` — see
[docs/ai-data-privacy-and-model-security.md §10](ai-data-privacy-and-model-security.md#10-local-only-runtime-posture).
The output also carries `model_artifact_provenance` (issue
[#236](https://github.com/ahliweb/omes/issues/236), threat AI-06): `{"available", "status"
("pass"/"fail"/"warn"/"unknown"), "reason" ("consistent"/"checksum_mismatch"/"missing_artifact"/
"unverified_no_pin"/"stale"/"not_declared"/"unknown"), "declared_count", "verified_count",
"last_verified_at"}` — a cheap, hashing-free summary of the operator-declared model/runtime
artifacts most recently verified by `omes audit provenance --verify-artifacts` (this call never
re-hashes artifact bytes itself). Whenever the effective destination is `local`: missing evidence
is `BLOCKED` under a declared restricted-local-only posture, `WARN` otherwise; a reported checksum
mismatch or missing artifact is always `FAIL`. Returns `PASS`/`FAIL`/`WARN`/`BLOCKED` with stable
`AI_PRIVACY_POSTURE_*` reason codes (see
[contracts/ai-egress/v1/privacy-posture-evidence.schema.json](../contracts/ai-egress/v1/privacy-posture-evidence.schema.json)).
Unknown or stale evidence is always `BLOCKED`; drift from a declared restricted-local-only
posture (`OMES_AI_PRIVACY_EXPECTED_POSTURE=restricted_local_only`, or `state_set
ai.privacy.expected_posture restricted_local_only`) to an observed `cloud` destination is always
`FAIL`. NEVER prints prompt text, response text, transcripts, or credential values — see
[docs/ai-data-privacy-and-model-security.md §11](ai-data-privacy-and-model-security.md#11-audit-and-evidence).
Exit codes: 0 status is `PASS`/`WARN`, 7 status is `FAIL`/`BLOCKED`.

```bash
omes health ai-privacy
omes health ai-privacy --json | jq -r '.status'
```

`omes health ai-privacy --persist [--json]` (issue
[#234](https://github.com/ahliweb/omes/issues/234), via
[`lib/omes/py/privacy/evidence_retention.py`](../lib/omes/py/privacy/evidence_retention.py)) is an
OPT-IN flag: default behavior (no `--persist`) is completely unchanged — nothing is written
anywhere. When passed, the evidence object above is re-validated against
[contracts/ai-egress/v1/privacy-posture-evidence.schema.json](../contracts/ai-egress/v1/privacy-posture-evidence.schema.json)
(which also runs `jobs.schema`'s secret-value/secret-field scan) immediately before writing, and
the write is refused — fail closed, nothing persisted — if that validation finds anything
unbounded, an unexpected field, or a secret-shaped value. The evidence directory itself is also
`os.lstat`-checked (never following a symlink) before writing, and the write is refused if that
path is a symlink, is not a directory, is not owned by the current effective user, or is
group-/world-writable. A record that passes both checks is written to the OMES-owned
`<state-dir>/ai-privacy-evidence/` directory (dir mode 0700, file mode 0600); the persist outcome
is logged to stderr only and never changes stdout's JSON shape or exit code.

`omes health ai-privacy prune [--max-age-days <N>] [--max-count <N>] [--dry-run] [--json]` (issue
[#234](https://github.com/ahliweb/omes/issues/234)) deletes evidence persisted by `--persist`
above once it is older than `--max-age-days` (default 90, or
`OMES_AI_PRIVACY_EVIDENCE_MAX_AGE_DAYS`) and/or beyond `--max-count` most-recent records (default
500, or `OMES_AI_PRIVACY_EVIDENCE_MAX_COUNT`). Confined strictly to
`<state-dir>/ai-privacy-evidence/`, which is itself checked exactly like `--persist` above
(refusing a symlinked, foreign-owned, or group-/world-writable directory before deleting anything
inside it): only files matching this module's own naming pattern are ever candidates for
deletion, and a symlink entry is never deleted regardless of its target. A record's age is the
OLDER of its filesystem mtime age and its own recorded `persisted_at` — never `persisted_at`
alone — and a `persisted_at` more than ~5 minutes in the future is treated as unparseable, so a
tampered or clock-skewed timestamp can only make pruning more aggressive, never let a record
dodge `--max-age-days` deletion by claiming to be fresher than it really is. Idempotent (pruning
an already-pruned directory is a no-op) and supports `--dry-run` (reports what would be pruned
without deleting anything). A non-positive or absurdly large `--max-age-days`/`--max-count` value
fails closed with a usage error rather than being silently clamped.

```bash
omes health ai-privacy --persist
omes health ai-privacy prune --dry-run --json
omes health ai-privacy prune --max-age-days 30 --max-count 200
```

Exit codes: `--persist` inherits the report's own exit code (persistence is a logged side effect,
never a cause of failure on its own). `prune`: 0 ok, 1 a delete failed, 2 usage error (including an
invalid/out-of-range `--max-age-days`/`--max-count`, which fails closed rather than being clamped).

`omes health agent-runtime [--json] [--profile-home <path>]` (issue
[#270](https://github.com/ahliweb/omes/issues/270), epic [#269](https://github.com/ahliweb/omes/issues/269),
via [`lib/omes/py/health/agent_runtime_posture.py`](../lib/omes/py/health/agent_runtime_posture.py))
reports the **configured** Hermes delegation limits. Hermes owns delegation (`delegate_task`);
OMES only reports posture, never enforces limits, schedules agents or routes models
([ADR-0032](adr/0032-multi-agent-control-patterns-boundary.md) rule 2). Each value is read with
the supported, read-only `hermes config get <key> --json` through the shared allowlisted reader
[`lib/omes/py/health/hermes_config.py`](../lib/omes/py/health/hermes_config.py) (the same reader later
posture checks reuse); `--raw` is never passed, so credential-shaped values stay masked by
Hermes, and no Hermes file or database is read. The Hermes profile is `--profile-home <path>`
if given, else the same resolution as `omes health agent` (`OMES_HERMES_HOME`, else `~/.hermes`),
passed to Hermes through the supported `HERMES_HOME` variable.

Keys read: `delegation.max_concurrent_children`, `max_spawn_depth`, `max_iterations`,
`child_timeout_seconds` and `subagent_auto_approve` (required), plus `model`, `provider`,
`orchestrator_enabled`, `worktree_isolation` and `oneshot_max_children` (optional). Each key is
reported as `value`, `absent` (Hermes says the key is unset; `worktree_isolation` absent is shown as
"default false (inferred)") or `unknown` with a bounded reason code (`binary_missing`, `timeout`,
`nonzero_exit`, `unsupported_flag` for a Hermes that rejects `--json`, `json_unparseable`,
`invalid_type`, `out_of_range`, and so on). Values are validated for type and range; a rejected value
is not echoed.

Findings: `delegation.no_child_timeout` (warn; `child_timeout_seconds` is `0`, which Hermes treats as
no timeout), `delegation.subagent_auto_approve_enabled` (warn), `delegation.spawn_depth_above_documented`
(warn; depth above the 3 the upstream documentation describes, although the upstream code has no
ceiling), `delegation.nested_orchestration` (info; depth 2 or 3), `delegation.model_not_pinned` (info;
children inherit the parent model, and per-task model tiering is unsupported upstream), and
`delegation.optional_key_unavailable` (info). `status` is `ok` (every required key read, no warning),
`warn` (every required key read, at least one warning) or `unknown` (a required key was absent,
unreadable or invalid). `unknown` is never reported as `ok`.

**Scope caveat.** The report carries `"scope": "configured"` and a `scope_note`: values are what
`hermes config get` resolves (including Hermes built-in defaults). Environment overrides such as
`DELEGATION_MAX_CONCURRENT_CHILDREN` and runtime state are not observed, so this is not proof of
the effective runtime limits. Upstream documentation and code disagree on some defaults, so no
default is hardcoded as truth; only live values are reported.

Exit codes (mirrors `ai-privacy`): 0 status is `ok`/`warn`, 7 status is `unknown`, 2 usage error.

**JSON schema:** `{"check":"delegation_limits","status":"ok|warn|unknown","scope":"configured","scope_note":"...","source":"hermes config get --json","profile_home_override":bool,"observed_at":"...","keys":{"delegation.<name>":{"state":"value","value":...}|{"state":"absent"}|{"state":"unknown","reason":"..."}},"findings":[{"id":"...","severity":"info|warn","key":"...","message":"...","value":...}],"reason_codes":["..."]}`

```bash
omes health agent-runtime
omes health agent-runtime --json | jq -r '.status'
omes health agent-runtime --profile-home /path/to/profile-home --json
```

`omes health acp [--json] [--profile-home <path>]` (issue
[#273](https://github.com/ahliweb/omes/issues/273), epic [#269](https://github.com/ahliweb/omes/issues/269),
via [`lib/omes/py/health/acp_posture.py`](../lib/omes/py/health/acp_posture.py))
reports the **configured** tool surface of Hermes' inbound ACP server. `hermes acp` is an
on-demand stdio JSON-RPC server that an editor or a bridge launches
([upstream ACP page](https://github.com/NousResearch/hermes-agent/blob/v2026.9.24/website/docs/user-guide/features/acp.md));
it has no daemon and no config key that enables or disables it. Hermes owns it
([ADR-0032](adr/0032-multi-agent-control-patterns-boundary.md) rule 6): OMES is not an ACP server,
client or proxy, adds no listener, and ACP traffic never reaches OMES host mutation. The command
only reports posture, through the same shared allowlisted reader as `agent-runtime`
(`hermes config get <key> --json`; `--raw` is never passed and no Hermes file or database is read),
with the same profile resolution (`--profile-home`, else `OMES_HERMES_HOME`, else `~/.hermes`).

Keys read: `platform_toolsets.acp` and `agent.disabled_toolsets` (each a list of short toolset names;
`value`, `absent` or `unknown` with a bounded reason code; anything that is not a bounded list of
strings is `unknown` and is not echoed). When `platform_toolsets.acp` is absent, upstream applies the
curated `hermes-acp` toolset, which includes terminal and `execute_code`.

Findings: `acp.default_toolset_includes_execution` (warn; the key is absent, or lists `terminal`,
`execute_code`, `code_execution` or `hermes-acp`, and `agent.disabled_toolsets` does not disable that
toolset), `acp.toolset_restricted` (info; explicitly set without execution toolsets, with the caveat
that upstream still adds enabled plugin toolsets, so this is configured intent, not the runtime tool
surface), `acp.session_exposure_unobservable` (info, always) and `acp.outbound_not_supported_upstream`
(info, always; outbound ACP is deferred to
[hermes-agent#5257](https://github.com/NousResearch/hermes-agent/issues/5257)). `status` is `ok`,
`warn` (at least one warning) or `unknown` (either key unreadable or invalid); `unknown` is never
reported as `ok`.

An `installability` field records `hermes acp --version` (fixed argv, bounded timeout): exit 0 is
`installed`, anything else is `not_installed_or_unknown`. It reflects the optional `acp` extra only;
its output is never parsed, it never changes `status`, and it is not evidence that ACP is running or
exposed. `hermes acp --check` is not used because its output format is undocumented.
`session_exposure` is always `unknown`: whether an ACP session is live, or reachable through a bridge
(some bridges auto-approve `allow_once`), is not observable through any supported Hermes interface.

**Hardening and egress profile** (issue [#357](https://github.com/ahliweb/omes/issues/357), PR
[#364](https://github.com/ahliweb/omes/pull/364)): the `profile` block reports what the OMES state file
*records* for `module.hermes-gateway.hardening_profile` (`conservative`, `strict` or `off`) and
`module.hermes-restricted.network_policy` (`deny_by_default`). It is read-only and runs no extra command;
no Hermes file is read. These are recorded intent, not live unit state. Each item is `present`,
`not_present` (hardening recorded `off`) or `unknown` with a bounded reason (`not_recorded`,
`out_of_range`, `state_file_missing`, `state_unreadable`, `output_too_large`). An absent key or an
unrecognised value is `unknown`, is not echoed, and is never reported as `ok` or safe. `profile.status` is
`unknown` when either item is unknown, otherwise `warn` when hardening is recorded off, otherwise `ok` (both items present); unknown
profile evidence does not change the top-level exit code. Findings: `acp.hardening_profile_present|not_present|unknown`
and `acp.egress_profile_present|not_present|unknown` (info; `not_present` is `warn` when the ACP tool surface
includes execution), and `acp.allow_always_discouraged` (info, always: do not choose `allow always` for terminal or
code-execution prompts; see [hermes-integration.md](hermes-integration.md) section 17.2).

The human (non `--json`) output renders the block as three `[omes]` lines, `profile status`, `hardening profile` and
`egress profile`; for example `hardening profile  unknown (not_recorded)` or
`hardening profile  present (strict)`. A missing or unrecognised `profile` is rendered as `unknown`. With `--json`,
stdout stays the machine-readable document only. Live verification of the hardening and egress unit state is not
implemented (tracked in [#357](https://github.com/ahliweb/omes/issues/357)); it needs a real host.

Exit codes: 0 status is `ok`/`warn`, 7 status is `unknown`, 2 usage error.

**JSON schema:** `{"check":"acp_posture","status":"ok|warn|unknown","scope":"configured","scope_note":"...","source":"hermes config get --json","profile_home_override":bool,"observed_at":"...","keys":{"platform_toolsets.acp":{"state":"value","value":["..."]}|{"state":"absent"}|{"state":"unknown","reason":"..."},"agent.disabled_toolsets":{...}},"installability":{"state":"installed|not_installed_or_unknown|not_probed","meaning":"..."},"session_exposure":"unknown","profile":{"status":"ok|warn|unknown","source":"...","absent_means":"unknown","hardening":{"state":"present|not_present","recorded":"conservative|strict|off"}|{"state":"unknown","reason":"..."},"egress":{"state":"present","recorded":"deny_by_default"}|{"state":"unknown","reason":"..."}},"findings":[{"id":"...","severity":"info|warn","message":"...","key":"...","value":...}],"reason_codes":["..."]}`

```bash
omes health acp
omes health acp --json | jq -r '.status'
omes health acp --profile-home /path/to/profile-home --json
```

`omes health budget [--json] [--profile-home <path>]` (issue
[#275](https://github.com/ahliweb/omes/issues/275), epic [#269](https://github.com/ahliweb/omes/issues/269),
via [`lib/omes/py/health/budget_posture.py`](../lib/omes/py/health/budget_posture.py))
reports the **configured** Hermes run-budget limits and states what is not observable. Budget policy
belongs to AWCMS; enforcement belongs to Hermes and infrastructure
([ADR-0032](adr/0032-multi-agent-control-patterns-boundary.md) rule 8; the model is in
[multi-agent-control-patterns §4.1](multi-agent-control-patterns.md#41-budget-and-resource-governance-model-issue-275)).
OMES enforces no spend ceiling, meters no model call and routes no model
([ADR-0029](adr/0029-ai-data-boundary-and-private-inference.md)). The command uses the same shared
allowlisted reader as `agent-runtime` (`hermes config get <key> --json`; `--raw` is never passed, no
Hermes file or database is read, and `hermes usage` and `hermes insights` are never run), with the same
profile resolution (`--profile-home`, else `OMES_HERMES_HOME`, else `~/.hermes`).

Keys read: `agent.max_turns` and `agent.run_budget_seconds` (required; a positive integer, or an
explicit `null` that means unlimited) and the per-turn `agent.loop_caps.max_subagents` and
`agent.loop_caps.max_web_searches` (optional; a positive integer). Each key is `value`, `absent` or
`unknown` with a bounded reason code. An explicit `null` is `{"state":"value","value":null}` and is a
different fact from `absent` (Hermes reports the key as unset; OMES hardcodes no default, so an absent
required key makes the status `unknown`) and from `unknown` (unreadable or invalid, never echoed).
Delegation limits are not read again: they are reported by `omes health agent-runtime`
(`related_checks`).

Findings: `budget.unlimited_turns` (warn; `agent.max_turns` is null), `budget.no_run_time_budget`
(warn; `agent.run_budget_seconds` is null), `budget.loop_cap_configured` (info, one per readable cap),
`budget.optional_key_unavailable` (info), `budget.token_spend_unobservable` (info, always) and
`budget.policy_authority_awcms` (info, always). `status` is `ok` (both required keys read and finite),
`warn` or `unknown` (a required key absent, unreadable or invalid); `unknown` is never reported as `ok`,
and `ok` does not mean spend is bounded.

`usage` is always `{"tokens":"unknown","cost":"unknown","source":"none","confidence":"none"}`: no Hermes
configuration key defines a token, spend or cost ceiling and no supported interface reports usage, so it
is never reported as 0. `host_limits` reports the `hermes-gateway` unit's `MemoryMax`, `CPUQuota` and `TasksMax` read with
`systemctl [--user] show` (fixed argv, no `sudo`, read-only). They are labelled
`scope: "systemctl_runtime_property"`, which means unit properties and not proof of the kernel's effective
limit; each is `bounded`, `unlimited` (`infinity`) or `unknown`, and the state is `runtime_properties`,
`not_applicable` (no gateway unit) or `unknown`. Host limits never change `status` or the exit code.
`compose_limits` reports, for each compose-backed agent manifest OMES manages, the declared `mem_limit`, `cpus` and `pids_limit` (parsed from the OMES-rendered `compose.yaml`) and the observed ones (read-only `docker inspect`), each `bounded`, `unlimited` or `unknown` with its deciding and enforcing authority; it is informational and never changes `status` or the exit code (issue #359).

Exit codes: 0 status is `ok`/`warn`, 7 status is `unknown`, 2 usage error.

**JSON schema:** `{"check":"budget_posture","status":"ok|warn|unknown","scope":"configured","scope_note":"...","source":"hermes config get --json","profile_home_override":bool,"observed_at":"...","keys":{"agent.max_turns":{"state":"value","value":90|null}|{"state":"absent"}|{"state":"unknown","reason":"..."},"agent.run_budget_seconds":{...},"agent.loop_caps.max_subagents":{...},"agent.loop_caps.max_web_searches":{...}},"usage":{"tokens":"unknown","cost":"unknown","source":"none","confidence":"none"},"host_limits":{"state":"runtime_properties|not_applicable|unknown","scope":"systemctl_runtime_property","scope_note":"...","unit":"hermes-gateway","manager_scope":"user|system|null","source":"systemctl show","reason":"...","limits":{"memory_max|cpu_quota|tasks_max":{"state":"bounded|unlimited|unknown","value":N,"unit":"bytes|percent_of_one_cpu|tasks","reason":"...","deciding_authority":"...","enforcing_authority":"..."}}},"compose_limits":{"state":"compose_services|not_applicable|unknown","scope":"declared_compose_file+docker_inspect_hostconfig","source":"compose.yaml + docker inspect","agents":[{"agent":"...","service":"...","container":"...","declared":{"mem_limit|cpus|pids_limit":{"state":"bounded|unlimited|unknown","value":N,"unit":"bytes|cpus|pids","deciding_authority":"...","enforcing_authority":"..."}},"observed":{...},"agreement":{"mem_limit":"match|differs|unknown"}}]},"related_checks":{"delegation_limits":"omes health agent-runtime"},"findings":[{"id":"...","severity":"info|warn","message":"...","key":"...","value":...}],"reason_codes":["..."]}`

```bash
omes health budget
omes health budget --json | jq -r '.status'
omes health budget --profile-home /path/to/profile-home --json
```

`omes health resources [--json] [--previous <snapshot.json>]` (issue
[#404](https://github.com/ahliweb/omes/issues/404), via
[`lib/omes/py/health/resources.py`](../lib/omes/py/health/resources.py)) prints a typed, read-only
**capacity snapshot** for capacity planning. It is also the `health_resources` operation of the control-job
allowlist (fixed argv `health resources --json`, no parameters; [jobs.md §5](jobs.md)), so a Control
Center that only creates typed operation requests can obtain it. The snapshot is capacity evidence only:
it is not a time series, exporter, dashboard or alert, and no scale, restart or other write action exists
behind it. It works without root and writes nothing: no state file, no cache, no previous-snapshot store.

What is read, and from where: CPU cores, utilisation (two `/proc/stat` samples 0.25 s apart) and load
average 1/5/15 from `/proc`; memory and swap from `/proc/meminfo` (`MemAvailable` only, never estimated
from free memory); disk bytes, percent and inodes for each real block-backed mount (ext*, xfs, btrfs, zfs,
f2fs, vfat, exfat, ntfs, ...; pseudo filesystems, tmpfs and overlay are not capacity evidence) through
`os.statvfs`, bind mounts de-duplicated; cumulative per-interface counters from `/proc/net/dev`; per running
Docker container CPU, memory, restart count and uptime from `docker stats --no-stream` and `docker inspect`
(a Go template selecting only name, restart count and start time, so environment, command, image and labels
are never requested); the `hermes-gateway` unit's restart count, uptime, memory and CPU time from
`systemctl [--user] show` with fixed properties. Commands are fixed argv lists run through the shared
bounded runner (stdin closed, no shell, no `sudo`, 8 s docker and 3 s systemctl timeouts). Output is bounded:
at most 64 mounts, 64 interfaces and 50 containers (`truncated: true` when capped).

Honesty rules: every metric is a number or the string `unavailable`; an unreadable value is never `0`,
`null` or an estimate. A section then has `state` `partial` or `unavailable` and a bounded `reason`
(`docker_not_found`, `docker_unreachable_or_denied`, `docker_timeout`, `systemctl_not_found`, `statvfs_failed`,
`inodes_not_reported` for filesystems with no inode table such as FAT, `mounts_unreadable`, ...). Docker
answering with no running container is a real empty list, a host with no `hermes-gateway` unit is an empty
`managed_services`, and a swap total of 0 is a real zero because the kernel reports it. `collection` is
`complete`, `partial` or `unavailable` (CPU and memory both unreadable).

Identity: `host.alias` is the value of `OMES_HOST_ALIAS` if (and only if) it matches
`^[A-Za-z0-9][A-Za-z0-9_.:-]{0,62}$`; otherwise it is `unavailable` with `alias_not_configured` or `alias_invalid`
and the value is not echoed. The machine hostname is never substituted. No other environment variable is read
and no file content is copied into the output (see [configuration.md §24a](configuration.md)).

Delta: network counters are cumulative since boot, so rates need two snapshots. OMES does not keep one:
pass an earlier snapshot with `--previous <file>` (JSON, at most 1 MiB, validated against the contract) to
get `delta` (memory-used change, per-interface byte change and bytes per second, disk-used change, container
restart change, interval). Without it, `delta` is `{"state":"unavailable","reason":"no_previous_snapshot"}`; an
unreadable, invalid, too large or not-older previous snapshot, or a reboot since then, also yields `unavailable`
with its reason; a counter that went down is `unavailable` for that interface, never negative.

Exit codes: 0 collection is `complete` or `partial`, 7 collection is `unavailable`, 2 usage error. The
document is validated against its own schema before it is printed; a mismatch is an internal error (exit 1),
never printed as evidence. Without `--json` a short human summary is printed instead.

**JSON schema:** `contracts/control-center/v1/health-resources.snapshot.schema.json`. Shape (`U` is the
literal `"unavailable"`; every `N|U` metric is a non-negative number or `U`):
`{"schema_version":"1.0.0","kind":"health_resources","observed_at":"2026-12-08T10:01:00Z","collection":"complete|partial|unavailable","host":{"alias":"host-alpha"|U,"alias_reason":"alias_not_configured|alias_invalid","omes_version":"0.7.0"|U,"uptime_seconds":N|U},"cpu":{"state":"available|partial|unavailable","reason":"...","cores":N|U,"utilisation_percent":N|U,"sample_seconds":0.25,"load_average":{"1m":N|U,"5m":N|U,"15m":N|U}},"memory":{"state":"...","memory":{"total_bytes":N|U,"used_bytes":N|U,"available_bytes":N|U},"swap":{"total_bytes":N|U,"used_bytes":N|U,"free_bytes":N|U}},"disks":{"state":"...","truncated":false,"items":[{"mount":"/","fstype":"ext4","state":"...","total_bytes":N|U,"used_bytes":N|U,"free_bytes":N|U,"used_percent":N|U,"inodes_total":N|U,"inodes_used":N|U,"inodes_free":N|U}]},"network":{"state":"...","counters_note":"cumulative since boot; ...","truncated":false,"items":[{"interface":"eth0","rx_bytes":N|U,"tx_bytes":N|U,"rx_packets":N|U,"tx_packets":N|U,"rx_errors":N|U,"tx_errors":N|U,"rx_dropped":N|U,"tx_dropped":N|U}]},"containers":{"state":"...","runtime":"docker","truncated":false,"items":[{"name":"web-1","cpu_percent":N|U,"memory_bytes":N|U,"memory_limit_bytes":N|U,"memory_percent":N|U,"restart_count":N|U,"uptime_seconds":N|U}]},"managed_services":{"state":"...","items":[{"unit":"hermes-gateway","manager_scope":"user|system","active_state":"active|...","restart_count":N|U,"uptime_seconds":N|U,"memory_bytes":N|U,"cpu_usage_nanoseconds":N|U}]},"delta":{"state":"available|partial|unavailable","reason":"...","previous_observed_at":"...","interval_seconds":60,"memory_used_bytes":N|U,"network":[{"interface":"eth0","rx_bytes":N|U,"tx_bytes":N|U,"rx_bytes_per_second":N|U,"tx_bytes_per_second":N|U}],"disks":[{"mount":"/","used_bytes":N|U}],"containers":[{"name":"web-1","restart_count":N|U}]},"reason_codes":["..."]}`

```bash
omes health resources
omes health resources --json > /var/tmp/snapshot-1.json
omes health resources --json --previous /var/tmp/snapshot-1.json | jq '.delta.network'
OMES_HOST_ALIAS=ws-01 omes health resources --json | jq -r '.collection'
```

## 4.14 `omes audit` (security audits)

**Synopsis:** `omes audit exposure [--json]` / `omes audit provenance [--profile <name>] [--json]`

Implemented by [`lib/omes/cmd/audit.sh`](../lib/omes/cmd/audit.sh) (issue
[#80](https://github.com/ahliweb/omes/issues/80)), which delegates to the
stdlib-only [`lib/omes/py/health/exposure.py`](../lib/omes/py/health/exposure.py)
checker. Detects unsafe Hermes gateway, browser-control/CDP, MCP, and
Ollama listener exposure (loopback vs. LAN vs. wildcard, cross-referenced
with `ufw`) without ever opening a port, altering firewall rules, or
reading credentials. See
[docs/hermes-integration.md §18](hermes-integration.md#18-exposure-audit-issue-80)
and [docs/hermes-deployment-guide.md §10](hermes-deployment-guide.md#10-exposure-audit)
for remediation guidance.

**Exit codes:** 0 ok, 7 findings, 4 a required tool (`ss`) is missing.

**Examples:**

```bash
omes audit exposure --json | jq -e '.ok'
OMES_EXPOSURE_ALLOW="0.0.0.0:8642" omes audit exposure
```

`omes audit provenance [--profile <name>] [--json]` (issue
[#84](https://github.com/ahliweb/omes/issues/84), implemented by
[`lib/omes/cmd/audit-provenance.sh`](../lib/omes/cmd/audit-provenance.sh)
and [`lib/omes/py/provenance/audit.py`](../lib/omes/py/provenance/audit.py))
audits `<state-dir>/provenance/*.json` records written at Hermes install
time, at every `apt-base`/`containers` apply (one record per apt-managed
package, via `lib/omes/pkg.sh`'s `pkg_record_provenance`), and at every
`hermes` apply for uv-tool-/pipx-managed packages discovered on the host
(e.g. graphify, once [#50](https://github.com/ahliweb/omes/issues/50)
lands): a recorded checksum mismatch is a `FAIL` (fail-closed), an
unverified checksum status or a mutable installer-source URL
(`main`/`latest`/`HEAD`) is a `WARN` (`package_manager_verified` — apt's
own package verification — is not treated as unverified), missing
required metadata is a `WARN`, and executable files under managed
`$HERMES_HOME/{skills,plugins,mcp}/**` paths are listed (mode/size/sha256)
for review — **never executed**. See [docs/provenance.md](provenance.md)
("a provenance report is not a security certification"). Exit codes: 0
clean, 7 findings.

`omes audit provenance --verify-artifacts [--force] [--json]` (issue
[#236](https://github.com/ahliweb/omes/issues/236), threat AI-06, implemented by
[`lib/omes/py/provenance/artifacts.py`](../lib/omes/py/provenance/artifacts.py)) hashes
(SHA-256) and records provenance for every operator-DECLARED model/runtime artifact — read from
the `ai.model_artifacts.declared` state key or the `OMES_AI_MODEL_ARTIFACTS` env override, never
an auto-discovered or Hermes-internal path — then runs the normal audit above (which now includes
those `model-artifact:<name>` records). A checksum mismatch or a missing artifact is `FAIL`,
fail-closed; an unpinned artifact is `WARN`. Hashing a multi-GB artifact is expensive, so this is a
separate, explicit operation — it does not run as part of the default `omes audit provenance` or
`omes health ai-privacy` — and an artifact whose stat snapshot (`size`, `mtime_ns`, `ctime_ns`,
`ino`, `dev` — not merely `size`/`mtime`, since `mtime` is attacker-settable) is unchanged since its
last recorded verification is not re-hashed unless `--force` is also given. See
[docs/provenance.md §1b](provenance.md#1b-modelruntime-artifact-provenance-issue-236-threat-ai-06).
Exit codes: 0 clean, 7 findings.

`omes health browser-worker [--json] [--worker-id <id>] [--capability-profile <deterministic|ai_assisted>]
[--model <id>]` (issue [#298](https://github.com/ahliweb/omes/issues/298), via
[`lib/omes/py/health/browser_worker.py`](../lib/omes/py/health/browser_worker.py)) prints read-only,
metadata-only host-readiness evidence for an **optional, separately installed browser worker**:
exactly the document defined by
[`contracts/browser-transfer/v1/browser-worker-readiness.schema.json`](../contracts/browser-transfer/v1/browser-worker-readiness.schema.json)
(`state` is one of `ready`, `degraded`, `blocked`, `unsupported`, `unknown`, with stable
`reason_codes`, a browser version label and a UTC `observed_at`). It reuses the #71 Ollama probe, the
#80 exposure audit's listener table and the #216 destination classifier, never launches a browser,
and never reads a cookie, profile or heartbeat content. When it runs **as root** it refuses to execute a browser binary that is not root-owned or is group/world-writable: the result is `blocked` with `BROWSER_BINARY_UNSAFE` (engine and version `unknown`) and `<browser> --version` is not run; the same applies to a binary whose immediate parent directory is not root-owned or is group/world-writable (`BROWSER_BINARY_DIR_UNSAFE`); non-root runs are unaffected. **Per-job isolation evidence is Not
implemented yet (tracked in #298, depends on #276), so the state is never `ready` on a real
host today.** The tenant, server and worker ids come from `OMES_JOBS_TENANT_ID`, `OMES_JOBS_SERVER_ID`
and `OMES_BROWSER_WORKER_ID` (or `--worker-id`) and are never invented. **Exit codes:** 0 `ready`; 7
any other state (the document is still printed); 4 not configured (an id is missing — nothing on
stdout, the missing variables named on stderr); 2 usage error or invalid configuration value; 1
internal error (including a failed contract self-check). With `omes health browser-worker --json`,
stdout is exactly one JSON object and logs go to stderr. When `OMES_BROWSER_WORKER_ID` is set,
`omes doctor` also reports an advisory `browser_worker` row (OK for `ready`, otherwise WARN with the
state and reason codes; never FAIL). See [docs/browser-worker-readiness.md](browser-worker-readiness.md)
for the state precedence, every reason code and its test, and
[configuration §15a](configuration.md#15a-omes-health-browser-worker--libomespyhealthbrowser_workerpy-issue-298)
for the variables.

**Examples:**

```bash
OMES_BROWSER_WORKER_ID=worker-1 omes health browser-worker
omes health browser-worker --json --worker-id worker-1 | jq -r '.state, (.reason_codes | join(","))'
```

> Note: `omes health versions` and `omes audit provenance` (issues
> [#83](https://github.com/ahliweb/omes/issues/83) and
> [#84](https://github.com/ahliweb/omes/issues/84)) are implemented on
> the sibling branch `origin/feat/84-provenance-audit` and are **not
> present in this tree**; merging that work into this stack is tracked
> in PR [#122](https://github.com/ahliweb/omes/pull/122)/[#126](https://github.com/ahliweb/omes/pull/126).
> See [docs/hermes-deployment-guide.md §13](hermes-deployment-guide.md#13-compatibility-records-and-provenance).


## 4.15 `omes content` (optional content distribution workflow)

> Status: `scan`, `rescan`, `list` implemented (#64). `approve`, `reject`,
> `retry`, `cancel`, `resume`, `reconcile` implemented (#67). `report`,
> `export`, `prune`, the append-only audit log, and archive-on-terminal-
> state implemented (#68). `plan`, `publish`, and `session login`/
> `session revoke` implemented (#66), driving the one concrete
> `generic_browser` worker skeleton (default `manual_stub` driver; no
> real browser dependency ships in OMES — see
> [docs/content-distribution.md](content-distribution.md) section 13).
> `edit`, `notify`, `status`, and `--channel telegram` on `approve`/
> `reject`/`edit` implemented (#65) — an outbound-only Telegram approval
> front end (`lib/omes/py/content/telegram.py`); inbound chat commands are
> mapped to these CLI verbs by a Hermes skill documented at
> `skills/content/SKILL.md`, never received by OMES directly. Platform-aware
> caption/cover/policy validation implemented (#69):
> `lib/omes/py/content/validation.py` + `lib/omes/py/content/platforms/
> {generic,youtube}.json`; `publish` validates before invoking a worker and
> blocks only that one platform on a blocking issue (see
> [docs/content-distribution.md](content-distribution.md) section 15). See
> [docs/content-distribution.md](content-distribution.md) for the full
> design (job schema, state machine, worker contract, security
> boundaries) and [ADR-0015](adr/0015-content-distribution-workflow.md)
> for why this workflow exists as an OMES-owned Python orchestrator.

`omes content` is defined by `lib/omes/cmd/content.sh` (a thin wrapper,
per the extension-command contract in section 4.12) and
`lib/omes/py/content/cli.py` (stdlib-only Python, ADR-0012). **It is not
referenced by any installer profile** — see
docs/content-distribution.md section 9.

**Synopsis:**

```bash
omes content scan [--json] [--settle-seconds N]
omes content rescan [--json]
omes content list [--state STATE] [--json]
omes content approve <job-id> --actor ID [--ttl-seconds N] [--channel cli|telegram] [--expected-hash H] [--json]
omes content reject <job-id> --actor ID [--channel cli|telegram] [--json]
omes content retry <job-id> --actor ID [--yes] [--force] [--json]
omes content cancel <job-id> --actor ID [--yes] [--json]
omes content resume [--json]
omes content reconcile [--json]
omes content report <job-id> [--md|--json]
omes content export --since YYYY-MM-DD --out DIR [--json]
omes content prune --older-than DAYS [--dry-run] [--yes] [--json]
omes content plan <job-id> [--actor ID] [--caption TEXT] [--target PLATFORM]... [--json]
omes content publish <job-id> --platform NAME [--worker-executable PATH] [--worker-version V] [--cover PATH] [--check-links] [--force-validation] [--json]
omes content session login <platform> --actor ID [--json]
omes content session revoke <platform> --actor ID [--yes] [--json]
omes content edit <job-id> --actor ID [--caption TEXT] [--target PLATFORM]... [--channel cli|telegram] [--json]
omes content edit <job-id> --actor ID --platform NAME --caption-file FILE [--json]
omes content notify <job-id> [--chat-id ID] [--json]
omes content status <job-id> [--telegram] [--chat-id ID] [--json]
```

- `scan` walks `$OMES_CONTENT_ROOT/inbox` (never following symlinks, never
  descending into `reports/`, `processing/`, `state/`, `sessions/`, or
  dotfiles), hashes (sha256) every file whose size/mtime have been stable
  for `--settle-seconds` (default 5) or across two consecutive scans,
  creates a job record under `state/jobs/<job-id>.json`, and moves the
  settled file to `processing/<job-id>/source.<ext>`. A file whose hash
  matches an existing job is recorded with `duplicate_of` set to that
  job's id instead of becoming a new active job. A lock file
  (`state/scan.lock`) prevents two scans from running concurrently; a
  lock held by a process that is no longer running is reclaimed
  automatically.
- `rescan` re-hashes every job's `processing/` copy and reports any job
  whose file no longer matches its recorded sha256 (corruption/tamper
  detection) — it does not touch `inbox/`.
- `list` prints job ids and states, optionally filtered by `--state`
  (one of `queued`, `planning`, `approval-required`, `approved`,
  `publishing`, `verifying`, `succeeded`, `retryable-failure`,
  `manual-review`, `failed`, `cancelled`, `archived`).
- `approve`/`reject` record an approval decision bound to the job's
  current artifact hash, with a staleness expiry (`--ttl-seconds`,
  default `OMES_CONTENT_APPROVAL_TTL_SECONDS`/3600s). `--channel` defaults
  to `cli` (the always-available MVP approval path, no authorization list
  required). `--channel telegram` (#65) additionally requires `--actor` to
  be a numeric Telegram user id present in both `OMES_CONTENT_APPROVERS`
  and Hermes's `TELEGRAM_ALLOWED_USERS` (docs/content-distribution.md
  section 14) — an id in only one is refused. `approve --expected-hash H`
  refuses if `H` does not match the job's *current* artifact hash (guards
  against the artifact changing between a Telegram preview and the tap
  that approves it). `reject` moves the job to `cancelled`.
- `edit <job-id>` updates `--caption`/`--target` while the job is
  `approval-required` (issue #65). It never changes the job's state — a fresh
  `approve` is still required afterwards. Accepts the same `--channel telegram`
  gate as `approve`/`reject`. **With `--platform NAME --caption-file FILE`**
  (issue #69) it instead saves a new, never-overwritten
  `processing/<job-id>/variants/<platform>/caption.v<n>` — the job's generic
  `plan.caption` (the original/generated draft) is left untouched, and
  `publish`/`plan`'s validation preview both use the latest variant for that
  platform if one exists (docs/content-distribution.md section 15).
- `notify <job-id>` sends the Telegram approval-request preview (caption,
  target platforms, artifact sha256, and an ffmpeg-generated thumbnail
  when available) to `--chat-id` or `OMES_CONTENT_TELEGRAM_CHAT_ID`. Never
  reads `content/sessions/`; the bot token never appears in this command's
  output or in `state/audit.jsonl` (docs/content-distribution.md section 14).
- `status <job-id>` prints the job's state/platform/URL/attempts.
  `--telegram` additionally sends the same summary via `sendMessage` to
  `--chat-id`/`OMES_CONTENT_TELEGRAM_CHAT_ID`.
- `retry` moves a `retryable-failure` or `manual-review` job back to
  `publishing`. Requires `--actor`; requires `--yes` (non-interactive) or
  an interactive y/N confirmation. Refuses to run before the computed
  exponential-backoff delay has elapsed unless `--force` is also given,
  and refuses once `max_attempts` is exhausted.
- `cancel` moves any non-terminal job to `cancelled`. Requires `--actor`
  and `--yes`/confirmation.
- `resume` re-runs **verify only** for every job left in `publishing` or
  `verifying` (e.g. after a crash/restart). A job found in `publishing`
  is moved to `manual-review` instead of being re-verified, because the
  worker's publish outcome for that attempt is unknown — this is the
  rule that prevents duplicate publication across a restart
  (docs/content-distribution.md section 5.3).
- `reconcile` lists jobs that need operator attention (`manual-review`,
  `retryable-failure` with an elapsed or exhausted backoff, or an
  `approval-required` job with no/expired/mismatched approval), each
  with a human-readable reason.
- Every state transition and side effect is appended to
  `state/audit.jsonl` (one JSON object per line: `ts`, `actor`, `job`,
  `from`, `to`, `platform`, `artifact_hash`, `url`, `worker_version`,
  `note`), redacted of anything matching
  `TOKEN|KEY|SECRET|PASSWORD|COOKIE`, and hash-chained (`prev_hash`/
  `line_hash`) so a rewritten, inserted, or reordered line is detectable.
  The audit log is never read by `export`'s reports copy and never
  deleted by `prune` (see below); it is append-only by construction, not
  by filesystem permissions alone.
- As soon as a job reaches `succeeded`, `failed`, or `cancelled` (via
  `approve`/`reject`/`retry`/`cancel`/`resume`), it is automatically
  archived: its `processing/<job-id>/` evidence moves to
  `uploaded/<job-id>/` (succeeded), `failed/<job-id>/` (failed), or
  `review/<job-id>/` (cancelled/manual-review, once acted on), and a
  `reports/<job-id>/report.json` + `report.md` pair is generated.
  Archiving never overwrites existing evidence at the destination.
- `report <job-id>` prints the path to the latest report (default),
  its JSON content (`--json`), or its Markdown content (`--md`),
  generating one first if the job has none yet. Regenerating an
  existing report never overwrites `report.json`/`report.md` — it
  writes `report-2.json`/`report-2.md`, then `report-3.*`, and so on.
- `export --since DATE --out DIR` copies every job's reports and the
  portion of the audit log at/after `DATE` into `DIR`, already redacted.
  It never reads or copies `content/sessions/`.
- `prune --older-than DAYS` deletes the archived media
  (`uploaded/`/`failed/`/`review/<job-id>/`) and reports
  (`reports/<job-id>/`) of jobs in the `archived` state whose
  `updated_at` is older than `DAYS`. It never touches `content/sessions/`
  or `state/audit.jsonl` (audit rotation is a separate, not-yet-
  implemented concern). `--dry-run` reports what would be deleted
  without deleting anything; without `--dry-run`, `--yes` (or an
  interactive confirmation) is required.
- `plan <job-id>` records `--caption` and any number of repeated
  `--target <platform>` values, then moves the job `queued` →
  `planning` → `approval-required` (`jobs.plan_job`). `--target` is
  advisory at plan time; `publish` refuses a platform that is not one of
  the recorded targets (unless no targets were recorded at all). The
  output also includes a `validation` object (issue #69): for every
  planned target, the caption/cover validation issues that would apply if
  `publish` ran right now (using whichever caption currently applies to
  that platform — see `edit --platform` below). This is a preview only —
  `plan` itself is never blocked by a validation issue, only `publish` is.
- `publish <job-id> --platform NAME` (issues #66/#69) is the manager side of
  the worker contract in `docs/content-distribution.md` section 6/13. **First**
  it resolves the caption that currently applies to `NAME` (the latest
  `edit --platform --caption-file` variant, or the generic `plan.caption` —
  `jobs.resolve_caption_for_platform()`) and validates it against
  `lib/omes/py/content/platforms/<NAME>.json` (`--cover PATH` and
  `--check-links` opt into the cover and link-reachability rules). A
  blocking (`error`-severity) issue moves the job straight to
  `manual-review` **without invoking any worker**, blocking only this one
  `--platform`'s publish; `--force-validation` overrides this. If validation
  passes (or is overridden), it resolves `NAME` to a worker executable via
  `lib/omes/py/content/workers/registry.py` (or uses
  `--worker-executable PATH` directly, mainly for tests), builds the
  explicit filesystem allowlist (`processing_dir`/`session_dir`/
  `evidence_dir`) for that job and platform, runs the worker's `prepare`
  operation, and — if `prepare` reports `ready: true` — runs `publish`
  then (if it returned a candidate URL) `verify`, applying whatever state
  transition the result classifies to (`succeeded`/`manual-review`/
  `retryable-failure`/`failed`). A job already in `publishing` (i.e. an
  operator just ran `retry`) is accepted directly — `publish` is also
  how a retry actually re-invokes the worker. Exits non-zero when the
  job ends in `manual-review`, `retryable-failure`, or `failed`.
- `session login <platform>` runs the worker's `bootstrap-session`
  operation — a manual, one-time login step that **never publishes**.
  The default `generic_browser` worker's `manual_stub` driver only writes
  a local marker file (no real browser, no real cookies); an
  operator-installed real driver (e.g. Playwright, or Hermes's own
  browser automation, referenced via `OMES_CONTENT_BROWSER_DRIVER`) would
  instead open a real browser window here for the operator to log in.
  Creates `content/sessions/<platform>/` at mode `0700` if it does not
  already exist.
- `session revoke <platform>` runs the worker's `revoke-session`
  operation, then clears the local session directory's contents (the
  directory itself is kept, still at mode `0700`). Requires `--yes` (or
  an interactive confirmation).

**Exit codes:** 0 (success, including "nothing new to scan"), 1 (error,
e.g. `scan` while another scan holds the lock, `rescan` finding a hash
mismatch, an invalid state transition, a retry attempted before its
backoff delay, or a missing `--yes`/confirmation), 2 (usage error).

**JSON schema (`scan`):**
`{"created": ["<job-id>", ...], "duplicates": ["<job-id>", ...], "pending": ["<path>", ...]}`

**Optional systemd timer template** (not installed by OMES; an operator
copies these unit files by hand if they want scheduled scanning instead
of running `omes content scan` manually):

```ini
# ~/.config/systemd/user/omes-content-scan.service
[Unit]
Description=omes content scan (one-shot)

[Service]
Type=oneshot
ExecStart=%h/.local/bin/omes content scan --json
```

```ini
# ~/.config/systemd/user/omes-content-scan.timer
[Unit]
Description=Run omes content scan periodically

[Timer]
OnBootSec=5min
OnUnitActiveSec=15min

[Install]
WantedBy=timers.target
```

Enable with `systemctl --user enable --now omes-content-scan.timer`.
OMES does not create, enable, or reference this timer itself.

## 4.16 `omes graphify` (update / uninstall / extract / run / query / hook / skill / mcp health / export / sync / status / init-ignore / purge)

`lib/omes/cmd/graphify.sh` (issues #50–#55, #180, ADR-0025). Full synopsis, exit codes, JSON
schemas, and examples for every `omes graphify <subcommand>` live in
[docs/graphify.md](graphify.md) and [docs/graphify-privacy.md](graphify-privacy.md).
Under ADR-0025, extraction (`omes graphify extract`), querying (`omes graphify query`), git hooks (`omes graphify hook`),
and Hermes skill installation (`omes graphify skill install`) delegate directly to upstream `graphify` and Hermes,
while `omes graphify run` remains as a compatibility alias. OMES retains ownership of isolated Python tool-environment
installation (`update`/`uninstall`), version pinning (`OMES_GRAPHIFY_VERSION`), provenance recording (`omes-provenance.json`),
safe Obsidian vault export staging (`export`), change detection (`sync`/`status`), and privacy controls (`init-ignore`/`purge`).
The optional `graphify-mcp` server extra is installed via `omes install --module graphify-mcp` and communicates with
Hermes directly via stdio without OMES process supervision.

## 4.17 `omes agent-backup` (opt-in Hermes data-class backup/restore)

`omes agent-backup create|list|verify|restore` (issue #82,
`lib/omes/cmd/agent-backup.sh`) is a separate tool from `omes
backup`/`omes restore` scoped to Hermes's own data under `$HERMES_HOME`
(config, skills, and opt-in memory/sessions/runtime-state/secrets). See
[docs/hermes-backup.md](hermes-backup.md) for the class-to-path mapping,
manifest format, and command reference.

## 4.18 `omes agent` (native OMES + Hermes agent deployment lifecycle: systemd MVP + rootless Docker Compose)

> Status: systemd MVP implemented on `feat/87-agent-lifecycle` (issue
> #87). The rootless Docker Compose backend (`spec.backend: "compose"`)
> is implemented on this branch (issue #96,
> [docs/agent-orchestration-roadmap.md section 2.2](agent-orchestration-roadmap.md)).
> `omes doctor` integration, `omes agent logs` for the compose backend,
> containerized-Hermes health reuse, and `lib/omes/runtime.sh` unit-name
> integration are implemented as `Part of #87`/`Part of #96` follow-up
> work - see [docs/agent-deployment.md](agent-deployment.md) section 11.
> Ubuntu Server 24.04 VM/real-Docker evidence is still not included for
> either backend. The Coolify backend
> ([section 2.3](agent-orchestration-roadmap.md)) remains unimplemented.

`omes agent list|doctor|check|plan|apply|status|health|restart|logs|rollback|remove`
(`lib/omes/cmd/agent.sh`, `lib/omes/py/agent/`) declares, plans, applies,
verifies, and rolls back a Hermes-runtime agent deployment, from a
versioned JSON manifest at `$OMES_CONFIG_DIR/agents/<name>.json`.
`spec.backend` selects the isolation strategy: `"systemd"` (the MVP - an
isolated `systemctl` unit) or `"compose"` (issue #96 - a rootless Docker
Compose project, for agents that need stronger filesystem/dependency/
network isolation than a systemd service provides). Full design,
manifest schema, lifecycle states, isolation model, and secret handling:
[docs/agent-deployment.md](agent-deployment.md).

**Synopsis:**

```bash
omes agent list [--json]
omes agent doctor [--json]                       # every deployed agent's state + health, read-only
omes agent check <name> [--json]
omes agent plan <name> [--json]
omes agent apply <name> [--dry-run] [--yes] [--json]
omes agent status <name> [--json]
omes agent health <name> [--json]
omes agent isolation-drift <name> [--json]       # compose backend only; read-only (issue #276)
omes agent restart <name> [--json]
omes agent logs <name> [journalctl-args...]      # systemd backend
omes agent logs <name> [--tail N] [--follow]     # compose backend (docker compose logs)
omes agent rollback <name> [--yes] [--json]
omes agent remove <name> [--yes] [--json]        # compose backend only
omes agent orchestration --session <id> [--tenant <id>] [--server <id>] [--json]
```

- `isolation-drift` (issue #276, compose backend only) compares the declared compose isolation posture (image, `uid:gid`, `cap_drop: [ALL]`, read-only rootfs, `no-new-privileges`, network `internal` flag, memory/cpu/pids limits, no Docker-socket or undeclared mounts, and no undeclared added capabilities, devices, seccomp/AppArmor overrides or non-private IPC mode) with the running container reported by `docker inspect` and `docker network inspect`. It is read-only (fixed argv, no restart, no `sudo`). `--json` prints `{status, findings: [{field, declared, observed, severity}], unverified, skipped, reason, ...}` on stdout; `status` is `ok`, `drift` or `unknown` (docker unavailable, container missing or stopped, malformed output, or unverifiable fields), and `ok` is never reported without evidence. Details and limits: [docs/agent-deployment.md section 9.7](agent-deployment.md).
- `orchestration` inspects live Hermes delegated-task subagent process trees reconstructed from `hermes.observer.v1` observer telemetry (issue #183, ADR-0028). Returns hierarchical process trees with step counts, active tools, elapsed durations, and freshness states.

**Exit codes:** 0 ok; 2 usage error (including `remove` and `isolation-drift`
against a non-compose backend, which are not implemented); 4 preflight failed
(missing/invalid manifest, or - for `backend: "compose"` - a rootful
Docker daemon/socket/docker-group-only access); 5 privilege error
(`serviceMode` vs. current EUID mismatch); 6 apply/mutation failed; 7
verification/health failed (for `isolation-drift`, both `drift` and `unknown`); 9 backup step failed; 10 rollback/remove
teardown failed; 1 other errors (e.g. an unconfirmed mutating call).
`doctor` always exits 0 (it is a read-only report; per-agent failure is
surfaced in its `ok`/`error` fields, not the process exit code - see
`omes doctor`'s own integration below).

### `omes agent doctor`

Reports every **deployed** agent (i.e. every name under the agent state
directory, `<state-dir>/agents/<name>/`) with its current lifecycle state
and a health summary, reusing `lib/omes/py/agent/health.py` (systemd
backend) or `lib/omes/py/agent/compose_health.py` (compose backend) -
never a second, ad hoc health check. Every check is read-only and bounded
by `OMES_HEALTH_TIMEOUT` (default 10s) per agent; a missing/invalid
manifest is reported as `"ok": false` with an `error` field rather than
crashing the whole report. `--json` shape:

```json
{"agents": [{"name": "researcher", "state": "healthy", "backend": "systemd", "serviceMode": "user", "ok": true, "ready": true, "connected": true, "health": {"layers": {"...": "..."}}}], "ok": true}
```

For `backend: "compose"` agents it also runs the read-only isolation-drift
check (`omes agent isolation-drift`, `docs/agent-deployment.md` section 9.7)
and adds `"isolationDrift": {"status", "container", "findings",
"unverified", "reason"}` to the agent entry. `status` is `ok`, `drift`,
`unknown` (daemon unreachable or inspect failed; never `ok`) or
`not_applicable` (non-compose backend; never `ok`). `drift` and `unknown`
set the agent's `ok` to `false` and add a `warning` field (a `WARN` row,
not an error); the exit code stays `0`. A scheduled run is not implemented
yet (tracked in #276).

`omes doctor` (the top-level platform doctor, section 4.10) calls this
automatically whenever `lib/omes/cmd/agent.sh` is present and at least
one agent has been declared, adding one `agent:<name>` row per agent
(`OK` when the agent's health reports ready, `WARN` otherwise) to its own
check list - it never fails the overall `omes doctor` exit code by
itself (a degraded agent is a `WARN`, matching the existing
`module_doctor` convention), so a broken agent deployment cannot block
routine host `omes doctor` runs from reporting everything else.

### `omes agent logs` for `backend: "compose"`

Runs `docker compose -p <project> -f <compose file> logs --no-color
--tail <n>` (default `--tail 200`); `--follow` is accepted but **never**
the default - a plain `omes agent logs <name>` always returns rather than
streaming forever. Any other arguments are passed through to `docker
compose logs` verbatim. The systemd backend is unchanged: a plain
`journalctl` passthrough scoped to the agent's own unit.

`apply` is `check -> plan -> backup -> mutate -> verify`, idempotent,
and bounded: `--dry-run` performs only `check`+`plan` and prints the
planned unit name (systemd) or image digest/project/network/volumes
(compose), `HERMES_HOME`, secret **reference names** (never values), and
resource limits, mutating nothing. `rollback` removes only the
OMES-managed unit+drop-in (systemd) or tears the compose project down
and restores the previously-rendered `compose.yaml` if one exists
(compose) - never Hermes's own data under `HERMES_HOME`. `remove`
(compose backend only) additionally runs `docker compose down --volumes`
and deletes the agent's own OMES-managed compose directory.

For `backend: "compose"`, preflight (`check`, and the start of `apply`,
before any mutation) requires a **rootless** Docker daemon: it refuses
if `docker context show`/`docker info --format '{{.SecurityOptions}}'`
does not report `name=rootless`, if the active context's socket is the
well-known rootful path (`/var/run/docker.sock` or `/run/docker.sock`),
or if the invoking user's only path to that access is `docker`-group
membership on a rootful daemon. OMES never adds a user to the `docker`
group and never runs `sudo` on the agent's behalf; the agent container
is never given Docker socket access.

## 4.19 `omes job` (Control Center control jobs)

> Status: implemented (#90). `lib/omes/cmd/job.sh` (a thin wrapper, per
> the extension-command contract in section 4.12) and
> `lib/omes/py/jobs/` (stdlib-only Python, ADR-0012). Never referenced by
> any installer profile. See [docs/jobs.md](jobs.md) for the full design
> (state machine, approval policy, operation→command table, retry and
> reconciliation semantics) and
> [docs/control-center-contracts.md](control-center-contracts.md) (#89)
> for the wire contract a submitted request must satisfy.

**Synopsis:**

```bash
omes job submit --file <deployment-request.json> [--json]
omes job approve <job-id> --actor <id> [--json]
omes job run <job-id> [--actor <id>] [--json]
omes job status <job-id> [--json]
omes job list [--state STATE] [--json]
omes job cancel <job-id> --actor <id> [--json]
omes job expire [--json]
omes job reconcile [--job <job-id>] [--actor <id>] [--json]
```

- `submit` validates `<file>` against
  `contracts/control-center/v1/deployment.request.schema.json` (rejecting,
  among other things, any free-form `command` field or unlisted
  `operation`) and creates (or, for a repeated `idempotency_key`,
  replays) a job in `queued`.
- `approve` moves a `queued` job to `approved`. Required before `run` for
  a destructive operation (`restore`, `rollback`, `stop`, `configure`)
  unless its operation name is in `OMES_JOBS_AUTO_APPROVE`.
- `run` executes the job by mapping its operation to a fixed `bin/omes`
  argv (never a shell, never a field from the request), then re-runs the
  corresponding read-back command and compares desired vs. observed state
  before reporting `succeeded`/`rolled_back`. A non-destructive job in
  `queued` is auto-approved as part of `run` when its operation is in
  `OMES_JOBS_AUTO_APPROVE`.
- `status`/`list` are read-only.
- `cancel` moves a `queued`/`approved` job to `cancelled`. On a `running` job (#395) it records the
  cancellation intent, sends SIGTERM only to the recorded executor (pid, boot id and process start
  time re-verified through a pidfd immediately before the signal; never pid <= 1, this process, its
  parent or an ancestor; never a process group; no SIGKILL against the executor) and waits up to
  `OMES_JOBS_CANCEL_WAIT_SECONDS` (default 30). It reports `cancelled` (exit 0) only after a read of
  the executor's identity proves it stopped. Otherwise it exits 1, the job stays `running` and the
  result is `failed` / `outcome_unknown` (`retryable` when the executor was signalled but not yet
  proven gone); an executor that already ended is handed to the `reconcile` read-back and is never
  reported `cancelled`. `cancelled` means the executor stopped, not that the host is unchanged
  (`cancellation.partial_effects_possible`). The `running` path applies the same default-deny tenant
  scope as `reconcile`. With `--json`, stdout is `{"job_id", "outcome", "state", "reason",
  "error", "cancellation"}`. See [docs/jobs.md](jobs.md) §7.2.
- `expire` moves every `queued`/`approved` job older than
  `OMES_JOBS_TTL_SECONDS` to `expired`.
- `reconcile` (#271) finds `running` jobs whose runner process is provably gone
  (host rebooted, pid dead, or pid reused by another process; a `running`
  record without runner identity qualifies only after
  `OMES_JOBS_ORPHAN_LEGACY_SECONDS`, default 3600) and re-runs the operation's
  existing read-back. Desired == observed becomes `succeeded` (`rolled_back`
  for a rollback); a mismatch becomes `failed` / `reconciliation_mismatch`;
  anything unverifiable (including operations without a read-back, or a
  read-back without a complete desired/observed pair) becomes `failed` /
  `outcome_unknown`, never success. A live runner is never touched. Idempotent;
  `--job` restricts it to one job (an out-of-scope tenant/server is refused;
  a batch run skips and counts such jobs). Tenant scope is default-deny like
  `submit` (#318): without a non-empty `OMES_JOBS_TENANT_ID`, both the batch
  run and `--job` are refused with `tenant_not_configured` and exit 1, before
  anything is read, written or audited. With `--json`, stdout is
  `{"reconciled": [...], "unchanged": [...], "skipped_out_of_scope": N}` and
  logs go to stderr; a refusal prints
  `{"error": "tenant_not_configured" | "cross_tenant_rejected", "reason": ...}`
  instead. See [docs/jobs.md](jobs.md) §7.1 and §9. Running it automatically is opt-in and off by
  default (#395): `OMES_JOBS_TENANT_ID=<tenant> omes install --module job-reconcile-timer` installs a
  systemd **user** timer (default every 15 minutes, `OMES_JOB_RECONCILE_INTERVAL_MIN`) that only runs
  `omes job reconcile`; `omes uninstall --module job-reconcile-timer` removes it. See
  [docs/jobs.md](jobs.md) §7.3.

**Exit codes:** 0 (success; for `run`, only when the job reached
`succeeded`/`rolled_back`; for `reconcile`, whenever reconciliation itself
completed, even if it moved a job to `failed`), 1 (error — schema validation
failure, cross-tenant rejection or `tenant_not_configured` (unset or empty
`OMES_JOBS_TENANT_ID`; applies to `submit` and to both forms of `reconcile`),
unknown job for `reconcile --job`, missing approval, invalid state transition, exhausted retries, job failed, or a
`cancel` of a `running` job that did not end in a verified stop), 2 (usage
error). For `cancel`, 0 means the job is `cancelled`.

### 4.17 Control Center pull-worker: `omes worker`

Control Center outbound-only pull-worker client (ADR-0027, issue #192). Communicates with the AWCMS-one Control Center over TLS via polling and heartbeat telemetry, receiving allowlisted job dispatches without opening inbound ports or running an unprivileged listening daemon.

```bash
omes worker enroll --endpoint <url> --tenant <id> --server <id> --challenge <token>
omes worker poll [--once]
omes worker heartbeat
omes worker status
omes worker rotate-key [--json] [--dry-run]
omes worker revoke-key [--json] [--dry-run] [--reason operator_requested|suspected_compromise|decommission] [--no-notify]
```

- `enroll` initiates single-use challenge verification against the Control Center, exchanges Ed25519 public keys, and persists worker credentials mode `0600` under `<state-dir>/worker/credentials.json`.
- `poll` polls for queued jobs targeting this server, validates schema, tenant, and server scope, submits to `lib/omes/py/jobs/store.py`, executes through `lib/omes/py/jobs/runner.py`, and posts sanitized execution results back to the Control Center.
- `heartbeat` transmits host telemetry (load, disk, memory, uptime, version) and confirms host liveness.
- `status` displays current enrollment status, worker ID, and endpoint configuration (and whether the key was revoked on this host).
- `rotate-key` (issue #362) replaces the worker Ed25519 key. It generates a new key in a new `0600` file next to the current one, sends an `OMES-WORKER-ROTATE-V1` request signed by the **old** key (continuity) and by the **new** key (possession) to `POST /api/v1/worker/rotate-key`, and switches to the new key **only after** a schema-valid success response whose echoed ids match. The old private key file is then removed with `unlink` (not a secure erase). `--dry-run` is a preflight: it writes nothing, sends nothing, signs a request with the old key and a throwaway new key and validates it against the contract. A timeout, a 5xx/408/429, an unverifiable or mismatching answer keeps **both** keys and reports `outcome_unknown`; running `omes worker rotate-key` again resumes with the same new key and the same idempotency key (a Control Center that already switched answers `already_rotated`, and the switch is finished). If a pending rotation cannot be resumed, re-enroll.
- `revoke-key` (issue #362) revokes the current key **on this host first** (a `0600` marker next to the key file; the worker then signs nothing more and `omes worker enroll` is required), discards a pending rotation, then notifies the Control Center with a notice signed by the revoked key (`POST /api/v1/worker/revoke-key`). Offline, rejected or unverifiable: the host stays revoked and the result says the Control Center was **not** notified (`server_notified: false`); re-running the command resends the notice with the same idempotency key. `--no-notify` revokes locally only.

`--json` prints exactly one object with `command`, `ok`, `exit_code`, `outcome`, ids and key ids only (never key material):

```json
{
  "command": "worker rotate-key",
  "ok": true,
  "exit_code": 0,
  "outcome": "rotated",
  "worker_id": "wrk-srv-prod-01-001",
  "tenant_id": "tenant-acme",
  "server_id": "srv-prod-01",
  "old_key_id": "<base64 of the old raw public key>",
  "new_key_id": "<base64 of the new raw public key>",
  "correlation_id": "corr_<hex>",
  "idempotency_key": "idem_rotate_<hex>",
  "attempt": 1,
  "dry_run": false,
  "resumed": false,
  "server": {"verdict": "confirmed", "code": "rotated", "http_status": null},
  "verified": true,
  "old_key_file_removed": true,
  "secure_erase": false,
  "audit_recorded": true,
  "state": {"active": "new", "pending_key_file_present": false, "rollback_key_file_present": false},
  "next_step": "run 'omes worker heartbeat' to confirm the Control Center accepts the new key"
}
```

A `revoke-key` result for a host that could not reach the Control Center looks like this (exit code 8; the host is revoked regardless):

```json
{
  "command": "worker revoke-key",
  "ok": false,
  "exit_code": 8,
  "outcome": "revoked",
  "local_revoked": true,
  "server_notified": false,
  "server_notification": "unreachable",
  "server": {"code": "transport_error", "http_status": null},
  "key_id": "<base64 of the revoked raw public key>",
  "reason": "operator_requested",
  "reenroll_required": true,
  "idempotency_key": "idem_revoke_<hex>",
  "next_step": "this host is revoked but the Control Center was NOT told: run 'omes worker revoke-key' again when it is reachable, or revoke the worker in the Control Center directly"
}
```

`rotate-key` outcomes: `rotated`, `rejected` (the Control Center refused; the old key is unchanged and the new key discarded), `outcome_unknown`, `dry_run`, `refused` (preflight failed, `error.code` names the reason, for example `key_revoked`, `not_enrolled`, `key_mismatch`). `revoke-key` outcomes: `revoked`, `already_revoked`, `dry_run`, `refused`, with `server_notification` one of `confirmed`, `skipped`, `unreachable`, `unknown`, `rejected`, `not_sent`.

**Exit codes:** 0 (success), 1 (error / unenrolled / refused / rejected by the Control Center), 2 (usage error), 8 (`rotate-key` ended `outcome_unknown`, or `revoke-key` revoked this host but the Control Center was not confirmed to have been told). Control Center verification of these requests and the AWCMS re-vendor are Not implemented yet (tracked in #362).




## 5. Worked examples

**First run on a fresh Ubuntu Server 24.04 host:**

```bash
omes check                                   # read-only, any user
sudo omes install --profile server --dry-run # preview root-scope modules
sudo omes install --profile server --yes     # apply for real
omes install --profile server --yes          # apply the profile's user-scope modules too
omes status                                  # confirm what's applied
sudo omes doctor                             # health check after install
```

**Recovering from a bad config change:**

```bash
omes restore --list
omes restore --from <timestamp> --yes
```

**Fully removing OMES's changes:**

```bash
sudo omes uninstall --dry-run
sudo omes uninstall --purge-packages --yes
omes uninstall --yes    # the profile's user-scope modules, as your own user
```

**Automation-friendly (CI, monitoring):**

```bash
sudo omes doctor --json | jq -e '.ok'          # non-zero exit if any FAIL
omes status --json | jq '.modules[].status'
sudo omes install --profile server --yes --json | jq '.modules'
```
