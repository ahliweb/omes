# OMES Security Baseline

> Status: implemented. Companion to [`docs/threat-model.md`](./threat-model.md). Every
> control below is implemented in this repository's `bin/omes`, `lib/omes/*.sh`, and
> `modules/*/module.sh` unless marked **operator-responsibility** (OMES documents/warns
> but cannot enforce it) or **out-of-scope** (see §8). Each row/section names the file
> that implements it so a claim here can be checked directly against code.
>
> For the operator-facing deployment runbook these controls apply to
> (paths, permissions, Telegram allowlists, hardening profiles, exposure
> audit, backups), see [docs/hermes-deployment-guide.md](hermes-deployment-guide.md).

## 1. Least-privilege defaults

These are the defaults OMES ships with. Any deviation requires an explicit operator
opt-in flag/env var, and every opt-in stays visible in `omes status`/`omes doctor` output
for as long as it is active (docs/threat-model.md T06).

| Area | Default | Opt-in escape hatch | Implemented in |
|------|---------|----------------------|---------------------|
| Installer scope separation | Root-scope modules refuse to run as non-root (exit 5); user-scope modules refuse to run as root (exit 5). No module is ever both. | None — this is a hard invariant of the module contract | `lib/omes/module.sh` (`run_checks`/`run_apply`), `bin/omes` (`_omes_check_explicit_module_scope`) |
| Docker access | `sudo docker` by default; rootless Docker via an explicit opt-in | `OMES_DOCKER_ROOTLESS=1` (installs `docker-ce-rootless-extras`, prints the setup command, never runs it); `--allow-docker-group` (prints a root-equivalence warning, recorded in state) | `modules/containers/module.sh` |
| Hermes runtime user | `hermes` (and its gateway) run as the unprivileged user who installed it, never as root | `sudo omes install --module hermes-gateway-system` (still runs the gateway process as a dedicated service account, never root) | `modules/hermes/module.sh`, `modules/hermes-gateway/module.sh`, `modules/hermes-gateway-system/module.sh` |
| Secrets on disk | `$HERMES_HOME/.env` mode `0600`, owned by the running user; never registered for backup/restore/rollback | None | `modules/hermes/module.sh` (`_hermes_ensure_env_file`) |
| State directory | `/var/lib/omes/` (root scope) or `${XDG_STATE_HOME:-$HOME/.local/state}/omes/` (user scope), mode `0700` | `OMES_STATE_DIR` override (testing) | `lib/omes/core.sh` (`omes_state_dir`), `lib/omes/state.sh` (`state_init`) |
| Installer & Bootstrap (issue #169) | Defaults to immutable pinned release tag (`v0.4.0`), never mutable `main`; explicit `stable`/`rc`/`edge`/`dev` channels; validates git remote origin URL before mutation; refuses to overwrite dirty/uncommitted checkout (exit 5); removes error-suppressing `|| true`; writes `.omes-channel.json` provenance record | `--allow-unverified-origin` for custom testing/mirrors; `--channel dev` to preserve local developer worktrees | `install/bootstrap.sh`; see [`docs/installation.md`](./installation.md) |
| Backups | `<state-dir>/backups/<timestamp>/`, mode `0700`; files inside preserve source mode (`.env` stays `0600`) | None | `lib/omes/backup.sh` |
| Telegram/API bind address | Upstream Hermes's own gateway binding, not configured by OMES | N/A — OMES does not itself open a network listener | operator-responsibility (upstream Hermes) |
| sudo | OMES never writes a NOPASSWD sudoers entry for any account | None — out of scope for any automated escape hatch | audited by review + `scripts/check-supply-chain.sh` (CI) |
| Hermes gateway systemd hardening | Off (`OMES_HERMES_HARDENING=off`); no resource limits or sandboxing beyond the base unit | `OMES_HERMES_HARDENING=conservative` (recommended) or `=strict` (documented compatibility trade-offs); see [`docs/hermes-hardening.md`](./hermes-hardening.md) | `modules/hermes-gateway/hardening.sh` |
| Hermes data-class backup | Default (no arguments, and `omes agent apply`'s automatic pre-mutation backup) is `omes-host`/`config`+`skills` only; `sessions`/`memory` (legacy classes) and the native `portable-profile`/`full-runtime-dr` recovery classes (both of which upstream Hermes documents as always including session state) are refused with a stable reason code (`BACKUP_RESTRICTED_SCOPE_REQUIRES_OPT_IN`) unless explicitly opted into; `secrets` never backed up by default | `--allow-restricted-scope` (issue #235; required for `sessions`/`memory`/`portable-profile`/`full-runtime-dr`, on both create and restore); `--include-secrets` (create) / `--restore-secrets` (restore), both printing a warning | `lib/omes/py/hermesbackup/restricted_scope.py`, `lib/omes/py/hermesbackup/` (`omes agent-backup`); see [`docs/hermes-backup.md`](./hermes-backup.md) section 3a |
| Agent deployment privilege | `serviceMode: user` refused as root; `serviceMode: system` refused as non-root (exit 5 either way, no mutation); manifests never contain a secret value, only reference names | None — hard invariant of `omes agent apply`/`rollback` | `lib/omes/py/agent/cli.py` (`_check_privilege`), `lib/omes/py/agent/manifest.py`; see [`docs/agent-deployment.md`](./agent-deployment.md) |
| Agent Compose backend (`spec.backend: "compose"`) | Requires a rootless Docker daemon (refused before any mutation otherwise); Docker socket never mounted into the agent container; no privileged/host-PID/host-network; bind mounts confined to the agent's own state directory; port binds loopback-only; images pinned by digest only | None — OMES never adds the operator to the `docker` group and never runs `sudo` for this backend | `lib/omes/py/agent/compose_preflight.py`, `lib/omes/py/agent/compose.py` (`validate_compose_spec`); see [`docs/agent-deployment.md` section 8](./agent-deployment.md) |

| Compatibility evidence collection (`omes health versions`, issue #83) | Read-only, argv-safe, timeout-bounded probes only; never reads `$HERMES_HOME/.env`; only a fixed non-secret Hermes config key allowlist may be queried; never dumps `os.environ` | None — the allowlist and the `.env` exclusion are hard invariants, not configurable | `lib/omes/py/provenance/versions.py`, `lib/omes/versions.sh` (see `docs/compatibility-evidence.md`) |
| Supply-chain provenance audit (`omes audit provenance`, issue #84) | Read-only; never executes a discovered skill/plugin/MCP executable (stat/hash only); a recorded checksum mismatch fails closed (`FAIL`, exit 7); never records a credential | None — fail-closed on mismatch and never-execute are hard invariants | `lib/omes/py/provenance/{record,audit}.py`, `lib/omes/cmd/audit-provenance.sh` (see `docs/provenance.md`) |

| Content distribution (optional; issues #63–#70) | `content/sessions/<platform>/` mode `0700`, created only by a platform worker's own `prepare`/`bootstrap-session` op; never referenced by `reports.py`/export/audit/backup code; publish approval-gated by default with an immutable artifact-hash binding and staleness expiry; each `publish` call scoped to one platform | Fully automatic (no-approval) publishing is out of scope for this repository — not offered as a flag | `lib/omes/py/content/{paths,jobs,workers/base,reports}.py`; see `docs/content-threat-model.md` |



| Graphify semantic extraction & vault export | `omes graphify run`/`sync` default to local, code-only AST extraction (no network call, no credential read); `omes graphify export` writes only under an OMES-owned vault subdirectory, never `.obsidian/` or unrelated notes; `.graphifyignore`/`.gitignore` safe defaults ship via `omes graphify init-ignore` | `--mode semantic` + `OMES_GRAPHIFY_PROVIDER_ENV=<VAR>` (names, never stores, a provider credential) to opt into a semantic pass — see docs/graphify-privacy.md | `lib/omes/cmd/graphify.sh`, `lib/omes/py/graphify/{obsidian,sync}.py`, `docs/graphify-privacy.md` |


## 2. Telegram policy

Telegram is the primary remote-control surface for Hermes, and it is internet-facing by
construction (long-polling reaches every Telegram user, not just the operator, until an
allowlist filters them out). OMES's Telegram posture:

- **Numeric allowlists only, no wildcards.** `TELEGRAM_ALLOWED_USERS` must contain explicit
  numeric Telegram user IDs. Any documentation, setup helper, or default that would leave the
  DM surface open to unrecognized users is treated as a defect.
- **Both group allowlist variables must be set together.** `TELEGRAM_ALLOWED_CHATS` and
  `TELEGRAM_GROUP_ALLOWED_CHATS` must both list every allowed group. A group listed in only
  one is "half-enabled" and behaves inconsistently — any OMES-provided helper for adding a
  group writes both atomically, preserving file mode and owner, and never restarts the
  gateway as part of that write.
- **Restart required.** Allowlists are read once, at gateway start. Editing `.env` while the
  gateway is running changes nothing until it restarts. Documentation and any setup flow must
  say this explicitly rather than let an operator "test" an edit against a stale process.
- **`getUpdates` is prohibited against a running polling gateway.** Calling it causes a 409
  Conflict and can steal updates from the real poller. Chat discovery must use `getChat`,
  `getChatMember`, `getChatMemberCount`, or an observer pattern that records rejected-message
  metadata — never `getUpdates`, and never `setWebhook`/`deleteWebhook` on a polling
  deployment.
- **Mention policy.** Group behavior (whether the bot requires an explicit mention/reply to
  act) and the DM policy for unpaired senders (`unauthorized_dm_behavior`: ignore vs.
  pairing-code reply) must be documented per deployment, with pairing codes always delivered
  out-of-band (e.g., a DM to the owner) — never displayed on a surface the agent itself can
  read back.
- **Token handling.** The bot token is a secret (§5) and is never embedded in a hand-typed
  URL, printed to stdout, or passed as a CLI argument; Telegram API calls go through the
  Hermes CLI/tooling, not ad hoc `curl`.

Implementing issue: #13 (depends on #5, #11, #12).

## 3. Firewall and SSH policy

Applies to the Ubuntu Server headless profile by default; the desktop profile documents the
same principles but does not assume a server-style exposure.

- **Default deny incoming, allow outgoing** (`ufw default deny incoming` / `ufw default allow
  outgoing`), applied by the server profile.
- **SSH is allowed only when explicitly enabled by the operator via `--enable-ssh`, or when an
  SSH session is already active at the time OMES runs.** OMES does not assume SSH should be
  open just because the profile is headless.
- **Never lock the operator out.** Before applying any firewall change, OMES detects whether
  the current process is running inside an active SSH session (e.g., via `$SSH_CONNECTION` /
  `who`). If one is detected, port 22 stays allowed regardless of other flags, and OMES prints
  a warning naming the detected session. This is a hard invariant: there is no flag that
  disables it, because the failure mode (an operator locked out of a remote host with no
  console access) is worse than a slightly more permissive firewall.
- Any other inbound port (gateway API, Docker-published ports, a desktop remote-access tool)
  requires an explicit, individually justified firewall rule — never a blanket allow.

Implementing issue: #7 (depends on #6).

### 3.1 Exposure audit (`omes audit exposure`, issue #80)

`omes audit exposure` (`lib/omes/py/health/exposure.py`) makes unsafe
listener exposure **visible** without changing anything: it parses `ss
-H -tulpn`, classifies each listener as loopback / LAN / wildcard, maps
it to an owning category (Hermes gateway, browser-control/CDP,
MCP server, Ollama, other) by port and process name, and cross-references
`ufw status` to report whether a firewall rule actually covers the port.
A non-loopback bind is a finding (exit 7) unless explicitly approved via
`OMES_EXPOSURE_ALLOW="host:port,..."`. It never opens a port, alters
firewall rules, reads credential values, or calls Telegram — detection
only; remediation is always an explicit operator action, ideally via
`hermes config set` rather than hand-editing `config.yaml` (see
[docs/hermes-integration.md §18](hermes-integration.md#18-exposure-audit-issue-80)).
Missing `ss` is a distinct, clearly reported exit 4, not a false "ok".

## 4. Update policy

- **Server profile:** `unattended-upgrades` configured for security updates only. OMES does
  not enable unattended upgrades for the full archive by default — only the security pocket —
  to avoid unreviewed behavioral changes on an unattended host.
- **Desktop profile:** updates remain manual. A desktop session is interactive by nature and
  an unexpected package upgrade mid-session (compositor, display driver) is more disruptive
  than useful; the operator is prompted/informed instead.
- OMES itself is versioned (`VERSION`, SemVer) and updated only via `omes update`, which must
  go through the same backup-before-mutate path as any other module action.

Implementing issue: #7 (server), #8 (desktop).

## 5. Secret handling rules for OMES code

These apply to every script under `bin/`, `lib/`, `modules/`, and `install/`:

- **Never echo a secret.** No `echo "$TOKEN"`, no `printf` of a variable known to hold a
  secret, no debug `set -x` left enabled around code that touches `.env` contents. Any
  temporary `set -x` for debugging must be paired with `set +x` immediately around
  secret-bearing sections, and reviewers must treat a missing `set +x` guard as a bug.
- **Redaction in logs.** `lib/omes/log.sh` provides a single redaction path; any value whose
  variable name matches a secret-like pattern (`*TOKEN*`, `*KEY*`, `*SECRET*`, `*PASSWORD*`)
  is masked before it reaches stdout, stderr, the log file, or `--json` output.
- **No secrets in argv.** OMES commands never accept a secret as a CLI flag value (visible via
  `ps`/`/proc/<pid>/cmdline` to any local user). Secrets are read from `.env`, environment
  variables set in a non-logged context, or stdin.
- **`.gitignore` for `.env`.** Any `.env` file, real or example-with-real-looking-values, is
  git-ignored. Example/template files use obviously fake placeholder values
  (`TELEGRAM_BOT_TOKEN=changeme`), never a plausible-looking token.
- **Backups copy `.env` by content, never by logging it.** The backup module records a sha256
  hash and file metadata in `MANIFEST`/`META`; it never writes secret file contents into a log
  or into the manifest itself.

Implementing issue: #6 (core helpers), #11 (Hermes secret handling), #16 (CI enforcement).

## 6. Supply-chain rules

- **Download-to-file, never `curl | bash` directly.** Any third-party installer (notably the
  Hermes installer) is downloaded to a temporary file first, cryptographically verified, then
  executed as a separate step. This makes the exact bytes executed inspectable and verifiable.
- **Enforced SHA-256 verification by default.** Known upstream baselines (such as Hermes
  v2026.9.24) have their verified installer digests recorded in trusted repository metadata
  (`lib/omes/versions.sh`) and enforced by default (issue #170). A mismatch aborts before
  execution with no mutation and records fail-closed provenance. Unmapped baselines fail closed
  unless an explicit expected hash (`OMES_HERMES_INSTALLER_SHA256`) or explicit unsafe development
  override (`OMES_HERMES_ALLOW_UNVERIFIED_INSTALLER=1`) is supplied.
- **GitHub Actions pinned by SHA.** Every third-party Action referenced in
  `.github/workflows/*.yml` is pinned to a commit SHA, not a mutable tag or branch. Bumping a
  pin is a reviewed change, not an automatic update.
- **No PPAs unless allowlisted.** OMES does not run `add-apt-repository` for an arbitrary PPA
  at runtime. Any PPA a module needs is declared in the compatibility layer
  (`lib/omes/pkg.sh`) as part of an explicit, reviewed allowlist — a module cannot introduce a
  new package source that wasn't already reviewed.
- **Dependency review for language-ecosystem packages.** Where Hermes or desktop tooling pulls
  in npm/pip packages, OMES documents the trust boundary; OMES itself does not vendor or
  silently install additional language-ecosystem dependencies beyond what those upstream
  installers require.

Implementing issue: #6, #9, #11 (mechanics), #16 (CI enforcement and pin review).

## 7. Security acceptance gates for release

No OMES release (including an internal pilot) proceeds unless all of the following hold.
These gates map directly to the QA/security issues that produce the evidence:

| Gate | Evidence required | Verified by |
|------|---------------------|-------------|
| No secret in the tree or history | Secret-scanning CI job passes on the full history, not just the diff | #16 |
| ShellCheck clean on all shell under `bin/`, `lib/`, `modules/`, `install/` | CI job output attached to the PR | #16 |
| Third-party Actions pinned by SHA | CI/lint check rejects unpinned Action references | #16 |
| No destructive default | Manual review against the module contract (`module_apply` honors `OMES_DRY_RUN`; no module deletes data without a prior backup) | #17 |
| Rollback/restore proven offline | `omes restore` succeeds with network disabled, restoring a known-good backup verified against `MANIFEST` sha256 | #17 |
| Firewall/SSH invariant proven | Test asserts an active SSH session is never locked out when firewall rules are applied | #7, #17 |
| Telegram allowlist behavior proven | Test asserts unauthorized users/groups are rejected and authorized ones are served, in both directions (see hermes-telegram-bot lessons: verify allowlisted groups still serve unknown *users* correctly) | #13, #15 |
| Known limitations published | This document and `docs/threat-model.md` are current and linked from the release notes | #5, #18 |

Where a row above names a CI job, the job is the one in `.github/workflows/`. Since issue
[#312](https://github.com/ahliweb/omes/issues/312) those workflows run only on manual dispatch,
so the evidence is a workflow run dispatched on the release commit or the summary of
`scripts/ci-local.sh` for it ([docs/ci.md](ci.md) sections 1 and 10); a local summary is
self-reported and is not enforced by GitHub.

## 8. Control Center and provider integration security

The web Control Center and provider adapters are **not implemented in the current CLI branch**. The OMES-side control job runner (`omes job`, issue [#90](https://github.com/ahliweb/omes/issues/90), `lib/omes/py/jobs/`) IS implemented and already enforces several of the bullets below locally — see [docs/jobs.md](jobs.md) for what it does today. When issues [#89](https://github.com/ahliweb/omes/issues/89)–[#102](https://github.com/ahliweb/omes/issues/102) are fully implemented (including the Control Center itself and a transport), the following are release requirements:

- AWCMS is a companion control plane; it must not expose arbitrary shell or replace Hermes.
- Every host/provider mutation uses an allowlisted, idempotent, audited job with tenant, actor, target, correlation ID, and reconciliation evidence.
- The preferred OMES connection is a local socket, authenticated mTLS channel, or pull worker; a public privileged listener is not the default.
- Registrar, DNS, GitHub, payment, and OMES credentials are secret references; raw values never enter browser payloads, state, logs, issues, or backups.
- Cloudflare and SRS-X capabilities are checked per account/extension/operation. Unsupported capabilities become manual tasks.
- The AWCMS 3D Mission Control workspace ([ADR-0031](adr/0031-mission-control-compositional-projection.md), epic [#263](https://github.com/ahliweb/omes/issues/263)) is a read-only, single-tenant composition of existing projections, not an authority: it carries references and allowlisted fields only (guard MC1–MC9), treats every label as untrusted text, never shows a stale success as current, offers no action that is not an existing authorized endpoint with its own `Idempotency-Key`, audit, and workflow approval, and must not weaken the CSP. Threats CC11–CC19 are in [docs/control-center-threat-model.md](control-center-threat-model.md). It has **shipped** in `ahliweb/awcms` (PRs [#880](https://github.com/ahliweb/awcms/pull/880), [#881](https://github.com/ahliweb/awcms/pull/881), [#882](https://github.com/ahliweb/awcms/pull/882); evidence in [control-center-release-closeout.md](control-center-release-closeout.md) §6.2); its advisory actions endpoint grants nothing and the four existing endpoints re-authorize every mutation.
- `.id` registrant data and documents receive encryption, tenant-scoped access, access audit, retention, and deletion/legal-hold treatment.
- External calls occur outside database transactions. Webhook signatures, event IDs, timestamps, and replay protection are mandatory.
- Registrar state, DNS state, invoice state, entitlement state, and deployment state remain separate and reconcile asynchronously.
- Existing panels such as Herman may inform UX, but their local single-user security model is not an OMES control. Any web-panel feature must pass the fit matrix, tenant/job/audit requirements, and provenance rules in `docs/web-panel-reference-evaluation.md` and ADR-0012.

See [docs/control-center-and-integrations.md](control-center-and-integrations.md), [docs/web-panel-reference-evaluation.md](web-panel-reference-evaluation.md), and [ADR-0011](adr/0011-control-center-and-provider-boundaries.md) for the normative boundary.

### 8.1 `omes job` controls implemented today (issue #90)

| Control | Implemented in |
|---|---|
| Allowlisted operations only; no free-form command field | `contracts/control-center/v1/deployment.request.schema.json` (#89), enforced by `lib/omes/py/jobs/cli.py`'s `cmd_submit` before a job record is even created |
| Contract schema validation fails closed on unsupported keywords (`$ref`, `format`, `if`/`then`, etc.) with `SchemaError`; annotations are explicitly allowlisted; raw-secret detection operates independently | `lib/omes/py/jobs/schema.py`, `lib/omes/py/agent/jsonschema_lite.py`, `scripts/check-contracts.py` (#172) |
| Idempotent submission; a replay never re-executes | `lib/omes/py/jobs/store.py`'s `submit()`, `idempotency.json` index |
| Destructive operations (`restore`, `rollback`, `stop`, `configure`) require explicit approval | `lib/omes/py/jobs/store.py`'s `is_destructive()`/`can_auto_approve()`, enforced in `runner.run()` |
| Default-deny tenant scope (unset `OMES_JOBS_TENANT_ID` refuses every submission) and cross-tenant/cross-target rejection, before any state is written (the rejection itself is not in the job audit log) | `store.submit()`'s `OMES_JOBS_TENANT_ID`/`OMES_JOBS_SERVER_ID` checks; the pull worker passes its enrolled tenant |
| Append-only, hash-chained audit log | `lib/omes/py/jobs/audit.py` (`append()`/`verify_chain()`) |
| Redacted logs and capped command-output tails, with a bounded-backtracking redaction regex (fixed during #90's own test suite — see docs/threat-model.md T40) | `lib/omes/py/jobs/audit.py`'s `redact_structure()`/`capped_redacted_tail()` |
| Read-back verification; a timeout is never reported as success | `lib/omes/py/jobs/runner.py`'s `_compare_desired_observed()` |
| No arbitrary shell: operation → command mapping is a fixed Python literal, unimplemented operations fail typed rather than falling back to a shell | `lib/omes/py/jobs/runner.py`'s `build_argv()` |
| Control Center screens receive a self-describing, previously-decided permission (`granted`, `policy_id`) on every operation request, and a desired/observed/error-evidence split on every deployment view, instead of a trust-me boolean or a single merged state blob | `contracts/control-center/v1/operation-request.schema.json`, `contracts/control-center/v1/deployment-view.schema.json` (#91) |
| Entitlement allow/deny is re-derived server-side from `entitlement.limits`/`catalog-resource-policy` on every request; no client-supplied "granted" flag is trusted; suspension never silently stops a healthy existing deployment unless a resource policy explicitly says so | `lib/omes/py/jobs/entitlement.py`'s `evaluate()`, data-driven state transitions in `lib/omes/py/jobs/states.py` + `contracts/control-center/v1/subscription.states.json` (#92) |
| All money amounts are integer minor units (never floats); currency mismatches and duplicate payment/refund confirmations (by `idempotency_key`) are rejected before they can double-count; invoice price snapshots are immutable once issued | `lib/omes/py/jobs/ledger.py`'s `compute_totals()`/`record_payment()`/`record_refund()`, `contracts/control-center/v1/invoice.states.json` (#93) |
| Webhook signature verified (constant-time HMAC-SHA256), then timestamp freshness, then replay-by-event-id, in that fixed order, before any event field is trusted; a destructive automated action from a non-payment webhook requires human approval unless a policy explicitly opts out | `lib/omes/py/jobs/payments.py`'s `verify_webhook()`/`decide_automation()` (#94) |
| Every reported measurement is labeled `estimate`/`provider_confirmed` and reconciled only against re-derived source records (never another projection); export redaction replaces identifying tenant scope rather than silently dropping it | `lib/omes/py/jobs/projections.py`'s `reconcile_measurement()`/`redact_for_export()` (#95) |

### 8.2 Domain provider abstraction controls implemented today (issue #98)

| Control | Implemented in |
|---|---|
| No raw provider credential value may exist behind a secret-like field name anywhere in a domain contract instance; only a `{"store","key"}` reference or `null` is accepted | `lib/omes/py/jobs/schema.py`'s existing key/pattern secret ban, applied to `contracts/domains/v1/credential-reference.schema.json`, `domain-transfer.request.schema.json`'s `auth_code_reference`, and every other domains contract |
| Capability lookup by provider + extension pattern + account scope + operation, never TLD-suffix-only routing; explicit `manual_fallback` when nothing matches | `lib/omes/py/domains/routing.py`'s `Router.resolve()` (see docs/threat-model.md T41) |
| Domain-order state machine forbids skipping reconciliation (e.g. `pending` cannot jump directly to `active`); every transition is explicit and rejects illegal edges | `lib/omes/py/domains/states.py`'s `TRANSITIONS` table and `apply_transition()` |

### 8.3 Cloudflare profile controls implemented today (issue #99)

| Control | Implemented in |
|---|---|
| A scoped-token credential is preflight-checked (provider match, secret_ref resolvability, required scopes) before any job may reference it, without ever reading the raw token value | `lib/omes/py/domains/preflight.py`'s `run_preflight()` |
| Renewal/transfer/contact-update are not claimed automated for Cloudflare; the capability profile omits them so routing falls through to `manual_fallback` | `lib/omes/py/domains/profiles/cloudflare.py`'s `REGISTRAR_CAPABILITY["supported_operations"]` (see docs/threat-model.md T42) |
| A registration poll never reports success on a timed-out or incomplete check | `lib/omes/py/domains/fake_provider.py`'s `poll_registration()`; `contracts/domains/v1/registration-poll.response.schema.json`'s `timed_out` field |

### 8.4 SRS-X profile controls implemented today (issue #100)

| Control | Implemented in |
|---|---|
| An SRS-X config's password reference, egress IP, and required fields are structurally validated (never logged, never a live request) before a job may use them | `lib/omes/py/domains/preflight.py`'s `run_srsx_preflight()` |
| The document-required lifecycle (`documents_required` → ... → `active`/`rejected`) is tracked separately from the raw API result code, so an ambiguous `1001` never silently becomes a false success or a blind retry | `lib/omes/py/domains/retry.py`'s `classify_srsx_result_code()` (see docs/threat-model.md T43); `contracts/domains/v1/document-lifecycle.schema.json` |
| A document upload reference expires and a late submission is rejected rather than silently accepted | `lib/omes/py/domains/fake_provider.py`'s `request_document_upload()`/`submit_documents()` tick-based expiry |
| Transfer, contact update, and DNS/DNSSEC are not claimed automated for SRS-X until verified against a live/sandbox account | `lib/omes/py/domains/profiles/srsx.py`'s `REGISTRAR_CAPABILITY["supported_operations"]` |

### 8.2 Coolify adapter controls implemented today (issue #97)

| Control | Implemented in |
|---|---|
| Fail closed on a missing or ambiguous instance/project/environment/resource mapping | `contracts/coolify/v1/mapping.schema.json`'s single-string (not array) fields, `lib/omes/py/coolify/provider.py`'s `require_mapping_fields()` |
| Credential reference only — never a raw Coolify API token in a contract, state file, or log | `contracts/coolify/v1/instance-registration.request.schema.json`'s `credential_ref`, enforced generically by `lib/omes/py/jobs/schema.py`'s secret-value ban (reused across every `contracts/<area>/v1/` directory) |
| Idempotent apply/redeploy/rollback; a replayed `idempotency_key` never triggers a second deploy | `lib/omes/py/coolify/fake.py`'s `FakeCoolifyProvider` |
| Rollback fails closed on an unobserved `rollback_ref` | `lib/omes/py/coolify/provider.py`'s `RollbackReferenceUnknownError`, enforced in `fake.py`'s `rollback()` |
| Observed state is metadata only — no schema field exists for a raw log body | `contracts/coolify/v1/observed-state.schema.json`'s `logs_metadata` (`additionalProperties: false`) |
| Reconciliation cannot overwrite an OMES logical/policy/entitlement field | `contracts/coolify/v1/reconciliation.request.schema.json`'s closed `observation_patch` key set, enforced again at runtime by `lib/omes/py/coolify/reconcile.py`'s `validate_patch()` |
| Token never touches argv, is read only from the environment variable a credential reference names, and is redacted from every error message | `lib/omes/py/coolify/client.py`'s `_token()`/`_request()`, `lib/omes/py/coolify/audit.py`'s `redact_text()` |
| No network call by default; a real Coolify call requires `OMES_COOLIFY_LIVE=1` | `lib/omes/py/coolify/client.py`'s `live_enabled()` gate in `_request()`, asserted by `tests/py/coolify/test_client.py` patching `urllib.request.urlopen` |
| Every delegated operation is audited to an append-only, hash-chained log | `lib/omes/py/coolify/provider.py`'s `_audit()`, `lib/omes/py/coolify/audit.py` (same record shape as `lib/omes/py/jobs/audit.py`) |

### 8.5 GitHub App controls implemented today (issue #101)

| Every webhook delivery's `X-Hub-Signature-256` is verified with a constant-time HMAC-SHA256 comparison before any state update; a malformed or missing header is rejected, never treated as "unsigned but OK" | `lib/omes/py/domains/github.py`'s `verify_signature()` (see docs/threat-model.md T44) |
| A delivery outside its replay window, or a duplicate `delivery_id`, is rejected/idempotently ignored rather than reprocessed | `lib/omes/py/domains/github.py`'s `ReplayGuard` |
| A revoked installation rejects every subsequent delivery; access outside the installation's repositories or granted permissions is denied | `lib/omes/py/domains/github.py`'s `FakeGitHubApp.receive_webhook()` (`RevokedInstallationError`/`AccessDeniedError`) |
| A deployment observation whose ref does not match its environment's configured branch pattern is rejected rather than silently accepted | `lib/omes/py/domains/github.py`'s `BranchMismatchError` |
| The minimum GitHub App permission set OMES requests is named and reviewable, with excluded permissions and their rationale recorded alongside it | `lib/omes/py/domains/profiles/github.py`'s `MINIMUM_PERMISSIONS`/`EXCLUDED_PERMISSIONS_RATIONALE` |


### 8.6 Domain billing/reconciliation controls implemented today (issue #102)

| Control | Implemented in |
|---|---|
| Every checkout snapshot requires payment (and, where configured, approval) before a registration/renewal job may proceed; the gate raises rather than silently allowing an unconfirmed billable operation | `lib/omes/py/domains/billing.py`'s `create_checkout_snapshot()`/`assert_registration_allowed()` |
| A replayed idempotency key from ANY event source (payment provider, registrar, DNS, GitHub) is recognized as a duplicate of the first-seen event, never a new domain order/invoice/renewal | `lib/omes/py/domains/billing.py`'s `DedupeIndex` (see docs/threat-model.md T45) |
| A domain order that has reached `succeeded`/`active`/`renewal_due` at the provider is never refundable through this ledger | `lib/omes/py/domains/billing.py`'s `refund_eligibility()` |
| Registrar, invoice, entitlement, and DNS state are named as distinct state domains; a reconciliation rule cannot claim a state domain is reconciled against itself | `lib/omes/py/domains/billing.py`'s `build_reconciliation_rule()` |


### 8.7 AI model data-egress and privacy boundary (issue #213)

[ADR-0029](adr/0029-ai-data-boundary-and-private-inference.md) and
[docs/ai-data-privacy-and-model-security.md](ai-data-privacy-and-model-security.md)
define the canonical trust boundary for local/private and cloud AI inference.

Security requirements:

- `RESTRICTED` data, credentials, API tokens, private keys, authentication material, and
  other secret values default to local/private processing and are denied for cloud-model egress.
- Missing or unknown classification fails closed for model egress.
- Hermes remains authoritative for model/provider routing; OMES must not implement a second LLM
  router or inspect private Hermes runtime databases.
- Model output is untrusted input and never becomes authorization. Host/API mutations continue
  through deterministic, typed, allowlisted OMES operations.
- Application/data owners remain responsible for domain-specific minimization, tokenization,
  aggregation, and lawful processing; generic OMES redaction is not treated as proof that arbitrary
  data is safe to disclose.
- RAG chunks, embeddings, vector retrieval, reranking, and assembled context inherit the source
  data classification.
- Audit and Control Center evidence records policy/posture metadata, not raw Restricted prompts,
  full transcripts, chain-of-thought, credentials, or protected records.
- Provider statements such as "not used for training" are not treated as equivalent to zero
  retention, no human/subprocessor access, or no cross-border processing.

**Current implementation status:** the policy is authoritative, and the machine-readable
classification/egress-policy contract and its deterministic evaluator are implemented
([#214](https://github.com/ahliweb/omes/issues/214); see
[contracts/ai-egress/v1](../contracts/ai-egress/v1/) and
[lib/omes/py/privacy/egress_policy.py](../lib/omes/py/privacy/egress_policy.py)). A read-only AI
privacy posture/egress evidence surface — `omes health ai-privacy`, backed by
[lib/omes/py/privacy/posture_evidence.py](../lib/omes/py/privacy/posture_evidence.py) and
[contracts/ai-egress/v1/privacy-posture-evidence.schema.json](../contracts/ai-egress/v1/privacy-posture-evidence.schema.json)
— is also implemented ([#216](https://github.com/ahliweb/omes/issues/216)): it reports bounded
policy/destination/isolation metadata and a PASS/FAIL/WARN/BLOCKED status with stable reason
codes, never raw prompt/response content or credentials, and reads the #215 local-only posture
source (a missing source degrades to `BLOCKED`, never a healthy default, under a declared
restricted-local-only posture). The Restricted local-only deployment posture for the Hermes system
gateway is implemented ([#215](https://github.com/ahliweb/omes/issues/215); see
`modules/hermes-restricted/module.sh` and
[lib/omes/py/privacy/restricted_posture.py](../lib/omes/py/privacy/restricted_posture.py),
[docs/ai-data-privacy-and-model-security.md section 10](ai-data-privacy-and-model-security.md#10-local-only-runtime-posture)
for the per-requirement status), and the read-only Control Center projection of that evidence is
implemented ([#217](https://github.com/ahliweb/omes/issues/217); see
[lib/omes/py/privacy/posture_projection.py](../lib/omes/py/privacy/posture_projection.py)). Threat
AI-07's structured provider-assurance evidence (retention, human access, subprocessors, residency)
is implemented ([#237](https://github.com/ahliweb/omes/issues/237); see
[contracts/ai-egress/v1/provider-assurance-evidence.schema.json](../contracts/ai-egress/v1/provider-assurance-evidence.schema.json)):
the egress evaluator denies `cloud_sanitized` when this evidence is missing or incomplete, or when
it is not bound to the exact destination provider (`provider_posture.provider_id` must exactly
equal `provider_assurance.provider_id`), fail closed, regardless of provider posture or
sanitization evidence. Opt-in retention and rotation for any AI-privacy evidence OMES itself
persists is implemented ([#234](https://github.com/ahliweb/omes/issues/234); see
[lib/omes/py/privacy/evidence_retention.py](../lib/omes/py/privacy/evidence_retention.py)):
`omes health ai-privacy` still persists nothing by default; `--persist` re-validates the evidence
object against the published schema (fail-closed on anything unbounded or secret-shaped) before
writing to the OMES-owned `<state-dir>/ai-privacy-evidence/` directory, and `omes health
ai-privacy prune` deletes records past a configurable max-age/max-count, confined to that
directory and never following a symlink. Both operations check the evidence directory itself
with `os.lstat` before use and refuse (write/delete nothing) if it is a symlink, not owned by the
current user, or group-/world-writable — `os.path.realpath()` alone, used in an earlier revision,
silently followed a symlink instead of refusing it. A record's retention age is the older of its
filesystem mtime age and its own `persisted_at` field, and a `persisted_at` more than ~5 minutes
in the future is treated as unparseable, so a tampered/clock-skewed timestamp can only make
pruning more aggressive, never let a record dodge `max-age` deletion.
Security regression gates for this boundary are implemented
([#218](https://github.com/ahliweb/omes/issues/218), closed; commit `ce44b0a`, PR #231; see
`tests/py/privacy/test_privacy_boundary_regression.py`).

### 8.8 Guardrail ownership summary (issue #247)

[docs/architecture.md §18](architecture.md#18-layered-reference-architecture-and-deterministic-execution-boundary)
formalizes the layered reference architecture and the guardrail ownership matrix that the controls
in this document implement. In summary: business/governance guardrails (identity, RBAC/ABAC,
approval, tenant scope, audit of business decisions) belong to AWCMS; host execution guardrails
(preflight, apply, verify, backup, restore, rollback, provenance) belong to OMES; agent/runtime
guardrails (reasoning, tool orchestration, sessions, memory, delegation, model/provider routing)
belong to Hermes; data/privacy guardrails are split across the owning application's minimization
logic, OMES's policy/evidence boundary (§8.7 above), and Hermes's model/provider routing;
infrastructure guardrails (OS, systemd, filesystem, firewall) belong to the platform layer; and
observability guardrails are split across OMES's own evidence, AWCMS's sanitized projection, and an
optional external SIEM. No single layer satisfies every guardrail, and a control described in this
document is never evidence that a different plane's guardrail has been satisfied on its behalf. In
particular, **OMES does not mediate all Hermes-native tool execution** — a user or operator reaching
Hermes through a Hermes-owned channel bypasses both AWCMS and OMES entirely, and no control in this
document changes that.

### 8.9 Inference endpoint observation controls (issue #292)

`omes health inference-endpoint` ([docs/cli.md §4.13](cli.md#413-omes-health-layered-healthreadiness-checks),
[docs/ai-inference-serving-architecture.md §3](ai-inference-serving-architecture.md)) is a read-only preflight
observation of an operator-configured, non-secret endpoint reference. It is not an inference gateway, does not
select or route a provider (Hermes remains authoritative, ADR-0017/ADR-0029), reads no credential unless the operator
explicitly passes `--credential-ref` (issue #354, row below) and reads no Hermes private store. By default it sends no prompt; an explicit, opt-in `--active-probe` flag (issue
[#354](https://github.com/ahliweb/omes/issues/354)) adds one fixed synthetic chat request, bounded by the controls
below and the active-probe rows. The controls below are all implemented and tested in `tests/py/health/test_inference_endpoint.py`; threats are AI-09 to AI-14 in
[docs/threat-model.md §5.x](threat-model.md#5x-ai-model-and-data-egress-threat-delta-issue-213).

| Control | Implemented in |
|---|---|
| Endpoint grammar allowlist: `http`/`https` only; userinfo, query, fragment, control characters/CRLF, non-ASCII and numeric-encoded hosts are rejected; a rejected value is printed as `[REDACTED]`, never echoed | `lib/omes/py/health/endpoint_guard.py` `parse_endpoint()`/`redact_endpoint()` |
| SSRF policy: resolve once, classify **every** address, allow only loopback (and RFC 1918/ULA with the default `private` scope); public, link-local, instance-metadata, multicast, unspecified, shared/CGNAT, reserved and IPv4-embedding IPv6 forms are refused with no request sent; IPv4-mapped IPv6 is unwrapped; no override exists | `endpoint_guard.py` `classify_ip()`/`resolve_and_vet()` |
| DNS-rebinding defence: the connection goes only to the vetted address (re-checked via the connected peer); the original name is still sent as `Host`/SNI and verified | `lib/omes/py/health/pinned_http.py` `get()` |
| Redirects never followed; 3xx is `fail` and the `Location` is not echoed | `pinned_http.py` (http.client never follows), `inference_endpoint.py` `_interpret()` |
| TLS 1.2+, certificate chain and host name verification always on (private CA via `--ca-file`); no HTTP request is sent over an unverified channel | `pinned_http.py` `make_ssl_context()` |
| Bounded: one allowlisted `GET /v1/models` (no body, no `Authorization`/`Cookie`, `Accept-Encoding: identity`, proxy variables ignored), 1 MiB response cap enforced while reading, total deadline (default 10 s, max 30 s) enforced by a socket watchdog, so a slow-drip server cannot extend it | `pinned_http.py`, `inference_endpoint.py` |
| Fail closed: `ready` requires every required layer `pass`; timeout, 401/403 (`auth_required`), 404, 3xx, malformed/oversized/unexpected responses, TLS failure, missing model, clock skew over 300 s and absent evidence are never ready | `inference_endpoint.py` `_overall()`; `model.py` `aggregate()` treats `unknown` as blocking |
| Evidence freshness: `checked_at` and `freshness.expires_at`; `revalidate()` downgrades stale, future-dated or unparseable evidence to `unknown` | `inference_endpoint.py` `revalidate()` |
| Opt-in active probe (#354): enabled only by `--active-probe` (no environment variable); runs only after every other required layer passed, so a refused destination never receives a request; one fixed non-sensitive body (constant message, `max_tokens` 8, no stream, no tools) to the same vetted address, pinned connection, no-redirect, verified-TLS path; no credential or `Authorization` header unless `--credential-ref` is also passed (next rows); 64 KiB response cap; the prompt and completion are never logged, persisted or printed, only a bounded character count and an allowlisted finish reason; timeout, 401/403, malformed/oversized/empty response and missing model are never `pass`, and a requested probe must `pass` for `ready` | `inference_endpoint.py` `_run_active_probe()`/`_interpret_completion()`, `pinned_http.py` `request()` |
| Opt-in tool-call and streaming probes (#354): `--probe-tool-call` / `--probe-stream` are valid only with `--active-probe` (usage error otherwise; no environment variable) and add the layers `active_probe_tool_call` / `active_probe_stream` only when requested; each runs only after the plain active probe passed, over the same vetted, pinned, no-redirect, verified-TLS, deadline- and 64 KiB-bounded path with no credential header unless `--credential-ref` is passed; the tool fixture is one constant harmless tool that is never executed, and tool arguments, prompt and streamed text are never logged or printed (only counts and an allowlisted finish reason); a text-only reply, wrong or malformed tool call, non-SSE, malformed, empty or unterminated stream, over 256 events, timeout, 401/403 and oversized body are never `pass`, and a requested layer must `pass` for `ready` | `inference_endpoint.py` `_interpret_tool_call()`/`_interpret_stream()`/`_run_post()`, `pinned_http.py` `request()`, `tests/py/health/test_inference_endpoint.py` `TestToolCallProbe`/`TestStreamProbe` |
| Credentialed endpoints (#354): `--credential-ref file:<abs path>\|systemd:<name>` (owner decision on #354) is valid only with `--active-probe` and is flag-only (no environment variable carries, names or enables a credential; only systemd's own `CREDENTIALS_DIRECTORY` is read, only for the `systemd:` form). The reference names an operator-owned regular file with no group/other/setuid/setgid/sticky bits (`0600`/`0400`, owner = effective uid) or a file under `$CREDENTIALS_DIRECTORY`; a symlink (`lstat` + `O_NOFOLLOW`), non-regular file, wrong mode or owner, empty, over-4 KiB or non-printable/whitespace token, an unset directory variable or a path-traversing name is refused with a stable `credential_*` code. The file is opened only after the destination policy passed and immediately before the first request; a refusal sends no request (no unauthenticated fallback). The token is sent only as one `Authorization: Bearer` header on the pinned, no-redirect, verified-TLS connection to the vetted address (never over plain `http` to a non-loopback address), is held in a self-redacting object, and is never logged, persisted, echoed in `--json`, error text or exception text; output carries only the reference kind and a used/refused status with a reason code | `credential_ref.py` `read_credential()`/`Credential`, `inference_endpoint.py` `probe()`, `pinned_http.py` `request()`; `tests/py/health/test_inference_credential_ref.py` |
| Redacted, fixed-string remediation; no endpoint, header, body or exception text is interpolated into output | `inference_endpoint.py` `_REMEDIATION` |

Residual limits (documented, not hidden): a `pass` proves a policy-compliant endpoint advertises the model id, not
that the model can generate, call tools or is the intended weights (an active-probe, tool-call or streaming `pass` proves only its one fixed
fixture, model-dependent, and is never evidence about other tools, prompts or long streams; a credentialed `pass` additionally proves nothing about the token's scope, and OMES cannot prevent the operator from pointing a reference at the wrong file); OMES does not verify the serving process
identity, its own authentication posture (an unauthenticated route on a private network is not detected), or model
provenance beyond the existing `omes audit provenance` evidence; plain `http` to a non-loopback private address is
permitted but flagged; an operator-trusted private CA is trusted for that endpoint only through the explicit CA file.

### 8.10 Browser worker host-readiness evidence controls implemented today (issue #298)

`omes health browser-worker` ([docs/browser-worker-readiness.md](browser-worker-readiness.md)) produces
sanitized, metadata-only host evidence for an **optional, separately installed** browser worker, as
defined by the [#296 wire contract](../contracts/browser-transfer/v1/README.md). It is evidence, not
enforcement: OMES does not sandbox, supervise or authorize the worker, and OMES does not mediate
Hermes-native browser tool use reached through other Hermes entry points (§8.8). Per-job isolation
evidence is **Not implemented yet (tracked in #298, depends on #276)**.

| Control | Implemented in |
|---|---|
| Read-only, no mutation: no write, delete, chmod, signal, install or restart; it never launches a browser or imports an automation library (static AST guard + filesystem-snapshot test) | `lib/omes/py/health/browser_worker.py`; `tests/py/health/test_browser_worker.py` |
| Fail closed: only the state `ready` is success; missing, unreadable or not-integrated evidence is `unknown`, never `ready`; the state precedence is `unsupported` > `blocked` > `unknown` > `degraded` > `ready`; a `ready` result is re-checked against its own fields | `browser_worker.decide_state()` / `assemble()` |
| No public MCP/CDP/Ollama listener: any non-loopback bind of a CDP, MCP or Ollama listener is `blocked`, and `OMES_EXPOSURE_ALLOW` cannot approve it; an unreadable socket table is `unknown`, not `loopback` | reuses the #80 listener table via `exposure.collect_listeners()`; `browser_worker.probe_exposure()` |
| No cloud model destination for an AI-assisted worker (local-only inference, ADR-0029); OMES reads Hermes routing and never rewrites it or adds a second router | reuses the #216 classifier via `ai_privacy.collect_destination_class()`; `probe_model()` |
| Metadata only: the document carries closed-vocabulary enums, a version label, a timestamp and reason codes; it is validated against the published schema (`additionalProperties: false`) with the repository's stdlib validator before it is printed, and nothing off-contract is ever emitted | `browser_worker.validate_document()`; `contracts/browser-transfer/v1/browser-worker-readiness.schema.json` |
| No cookies, session files or profile content in output, logs or backups: profile directories are never opened or listed beyond the root's immediate children, heartbeat content is never read (mtime only), process arguments are parsed locally and never emitted; canary tests assert none of it can surface | `probe_sessions()`, `probe_heartbeat()`; `TestReadOnlyAndNoSecrets` |
| Profile root hygiene: a symlink, non-directory, foreign-owned or group/other-accessible root, or a symlink entry in it, is `blocked`; OMES never follows it | `probe_sessions()` |
| Orphan sessions and leftover profiles block new leases but OMES never kills a process or deletes a profile it did not create; cleanup belongs to the worker's supervisor | `probe_sessions()` |
| No fabricated identity: a missing tenant, server or worker id exits 4 with no stdout instead of defaulting; an id that does not match the contract pattern exits 2 | `browser_worker.load_config()` |
| Runtime provenance: the browser version label must equal the operator's pin (explicit binary > Hermes-bundled Playwright cache > `PATH`); the bundled browser is found by name/marker only and never executed | `probe_browser()`. Cryptographic pinning of the executable is Not implemented yet (tracked in #298) |

### 8.11 Pull-worker key and request signing controls implemented today (issue #362)

| Control | Implemented in |
|---|---|
| Enrollment generates a real Ed25519 key locally through `openssl genpkey` (fixed argv list, 15 s timeout, `shell=False`, no Python crypto dependency); a missing or too old OpenSSL raises `EnrollmentError`, never a fallback key | `lib/omes/py/jobs/worker_signing.py`, `worker.enroll_worker()` |
| The private key lives in its own file `$OMES_STATE_DIR/worker/worker_ed25519.key`, created mode `0600` before OpenSSL writes to it, in a `0700` directory; `credentials.json` holds the public key and the key file name only; a key file that is not a regular file or is accessible to group/other is refused | `worker_signing.generate_private_key()`, `check_key_file()`, `save_credentials()` |
| The key file is not named by any OMES backup path (`backup_path` copies explicit paths only) and the Hermes backup code never touches the worker directory; a test pins this | `tests/py/jobs/test_worker_signing.py` `TestBackupExclusion` |
| Proof of possession: `challenge_signature` over `OMES-WORKER-ENROLL-V1` (challenge, tenant, server, public key; line breaks rejected) | `worker_signing.sign_challenge()`, `enrollment_proof_message()` |
| The key file and `credentials.json` are replaced as one recoverable step (atomic fsynced credentials write, rollback, fail closed with a re-enroll message; an interrupted update is never used as a mismatching pair) | `worker._install_key_and_credentials()`, `worker.load_credentials()` |
| Poll, result and heartbeat requests are signed (`OMES-WORKER-SIG-V1` over method, path, body digest, nonce, timestamp) and a signing failure sends nothing | `HttpClient.post_json()`, `worker_signing.sign_request()` |
| The private key never appears in payloads, headers, logs or stdout/stderr | `tests/py/jobs/test_worker_signing.py` |
| Credentials from before #362 (fabricated key) are refused and never migrated | `LegacyCredentialsError` |
| Key rotation (`omes worker rotate-key`): the new key lives in its own `0600` file in the `0700` worker directory and in no backup; the request (`OMES-WORKER-ROTATE-V1`) binds worker, tenant, server, old key id, new public key, idempotency key, correlation id, nonce and timestamp and is signed by the old key (continuity) and the new key (possession) | `lib/omes/py/jobs/worker_keys.py`, `worker_signing.rotation_message()`, `sign_rotation()` |
| The switch needs a schema-valid success response whose echoed ids match; a timeout or any unverifiable answer keeps both keys and reports `outcome_unknown` with a documented retry path; a rejection of a retry never discards the new key; after confirmation the local switch is rolled forward only, and the old key file is removed with `unlink` (not a secure erase) | `worker_keys.rotate_key()`, `tests/py/jobs/test_worker_keys.py` |
| Local revocation (`omes worker revoke-key`): the `.revoked` marker is written first and `sign_bytes` refuses a revoked key, so nothing is signed or sent; the only signing a revoked key keeps is the `OMES-WORKER-REVOKE-V1` notice; offline revocation still happens and says the Control Center was not notified; re-enrollment is required | `worker_signing.check_not_revoked()`, `sign_revocation_notice()`, `worker_keys.revoke_key()` |
| Rotation and revocation are mutating operations with preflight (`--dry-run`), allowlisted endpoints (closed list of six paths, no job operation added), tenant/server/worker scope, correlation id, idempotency key, hash-chained audit evidence (key ids and outcome codes only), retry classification and a post-switch consistency check; no new subprocess call (the existing OpenSSL helper is reused) and no key material in output, logs, audit, state or fixtures | `worker_keys.py`, `contracts/control-center/v1/worker-{rotate,revoke}-key.*`, `tests/py/jobs/test_worker_keys.py` |

**Not implemented yet (tracked in #362):** Control Center verification of the enrollment proof and of request signatures, nonce replay rejection and clock-skew enforcement on the receiving side, Control Center verification of rotation and revocation requests (including its key registry update, `already_rotated` idempotency and response signing) and the AWCMS re-vendor of the four new contracts, and encrypting the key at rest (the file is protected by mode `0600` and the `0700` directory only; root on the host can read it). A tampered body, a changed path, a reused nonce and a stale timestamp are rejected only by the test fake verifier today, as are a tampered rotation request, a wrong old-key or new-key signature, a replayed rotation nonce and a stale rotation timestamp. Residual: an attacker who holds the current private key can rotate it to a key of their own until the Control Center verifies and the operator notices (`omes worker revoke-key` and the Control Center revocation are the response); root on the host can read the old key until it is unlinked, and `unlink` is not a secure erase.

### 8.12 Linux security intelligence controls (proposed, epic #375)

> **Status: proposed. Not implemented yet (tracked in #377-#385).** This section states the controls and data rules decided by [ADR-0037](adr/0037-security-intelligence-zero-database-access-boundary.md) (status Proposed; accepting it is the owner's Gate 9 decision). None of the controls below exists in code today, and no host should be described as protected by them. Boundary and data flow: [docs/architecture.md §20](architecture.md#20-linux-security-intelligence-boundary-proposed-epic-375). Abuse cases and risks: [docs/threat-model.md §5.z3](threat-model.md#5z3-linux-security-intelligence-threat-delta-issue-376-adr-0037).

**The invariant.** The collector, the sanitiser, the Hermes analyst profile and the retrieval service have no database client, credential, query path, volume, socket or network route to an operational database, and no direct read of database files, backups, application content, source code, `.env` or secrets, user files, uploads, HTTP bodies, authorization headers, cookies, session tokens or raw SQL. Database process state and port exposure are observed only from the operating system, with no connection and no credential. The invariant is enforced by identity, filesystem, address-family and socket isolation and verified against effective state, not by instructions. Not implemented yet (tracked in #380).

**Allowed and denied operations (default deny).**

| Allowed, opt-in, read-only | Denied |
|---|---|
| OS, kernel and package versions through fixed argv | Connecting to, querying, dumping or inspecting any database, including schema and query plans |
| Systemd unit states, listening sockets and firewall state read from the OS | Reading database files or sockets, backups, volumes, application workspaces, source, `.env`, uploads |
| Bounded authentication-failure counts from an approved structured source | Reading HTTP bodies, headers, cookies, query strings, session objects or raw log lines with payloads |
| Container posture from an approved read-only API | A container-runtime socket with root-equivalent rights; arbitrary `journalctl`, shell, SSH or file traversal |
| Allowlisted fields of operator-created access metadata (method, status, route template, duration bucket, counters) | Active scanning of third-party systems; automatic firewall or SSH changes without approval |
| Summaries from an external sensor with provenance (optional) | A model-originated command, mutation or approval; a raw telemetry mirror; sending raw telemetry to a cloud model |

**Privacy design.**

1. Collect the minimum: enums, counters, route templates, duration buckets and pseudonymous identifiers. User-agent strings, referers, usernames and literal paths are not collected by default.
2. One sanitising path validates, aggregates, pseudonymises and classifies before anything is stored, traced, shown or sent. An event that fails validation is rejected whole; only a bounded reject counter survives. No plaintext quarantine that an AI component can read.
3. The sanitiser sits in front of the existing egress evaluator (`omes.privacy.egress_policy`) and reuses its 20 pinned `AI_EGRESS_*` reason codes. It is not a second policy engine and adds no reason code without an ADR.
4. Audit holds bounded metadata, correlation IDs, timestamps, decisions, citations and approvals only: no raw prompts, chain-of-thought or telemetry secrets.
5. Unknown or stale is never healthy; an unknown classification is treated as RESTRICTED for egress (ADR-0029).

**Data classification.** The classes are the existing ones in [docs/ai-data-privacy-and-model-security.md](ai-data-privacy-and-model-security.md) (PUBLIC, INTERNAL, CONFIDENTIAL, RESTRICTED). `SECURITY_TELEMETRY` is a domain tag, not a new class.

| Data | Class | Handling |
|---|---|---|
| OS and package versions, unit states, port numbers, firewall state, aggregate counters, route templates, duration buckets | INTERNAL | May be stored locally and projected; minimise before any cloud use |
| **Source IP addresses, usernames and account names, and any identifier that can be linked to a person** (identifying network metadata, **personal data**) | CONFIDENTIAL | Local by default; pseudonymise or truncate before leaving the host; cloud use denied by default; shortest retention |
| Pseudonymous source identifiers | CONFIDENTIAL until a documented privacy review decides otherwise (owner decision O-2) | A pseudonym that can be linked remains personal data; the key stays on the host |
| Credentials, tokens, private keys, cookies, authorization headers, session identifiers | RESTRICTED | Never collected; presence in input rejects the event |
| Database contents, SQL, backups, uploads, source code, `.env`, HTTP bodies, business or health records | Not collectable | Unreachable by design; no class applies because nothing may be read |
| Findings, detector output, audit records | INTERNAL (CONFIDENTIAL if they carry a pseudonym) | Bounded metadata; evidence references instead of copies |
| Reference corpus text | PUBLIC, untrusted | Provenance and licence recorded; never an instruction |
| Model advisory text | INTERNAL, untrusted | Advisory only; stored only as bounded metadata and citations |
| Unclassified or unknown | RESTRICTED for egress decisions | Rejected or held local until classified |

Identifying network metadata is personal data under data-protection regimes such as Indonesian UU 27/2022. The operator is the data controller and decides lawful basis, purpose and notification duties with legal counsel; OMES does not make that determination and does not hard-code any regulatory deadline.

**Retention.** Security telemetry is not persisted by default. Optional persistence is opt-in, stores sanitised metadata only, reuses the bounded-evidence pattern of `lib/omes/py/privacy/evidence_retention.py` (directory 0700, files 0600, symlink refusal, pruning that fails toward deletion), requires a finite maximum age with no unlimited setting, and keeps identifying network metadata for the shortest period. No raw log mirror, prompts, chain-of-thought or telemetry embeddings are stored. Local security evidence is excluded from every OMES backup class until the owner decides otherwise (O-3). Concrete ceilings are Not implemented yet (tracked in #377, owner decision O-4). AWCMS-side retention is AWCMS's.

| Control | Status |
|---|---|
| Closed, versioned telemetry, finding and privacy-evidence schemas with valid and invalid fixtures | Not implemented yet (tracked in #377) |
| Local fail-closed sanitiser, denied-access tests and zero-forbidden-bytes canary harness | Not implemented yet (tracked in #380) |
| Opt-in read-only host collector in a dedicated non-root sandbox | Not implemented yet (tracked in #378) |
| Metadata-only reverse-proxy and application-access adapters | Not implemented yet (tracked in #379) |
| Deterministic detection rules and optional external sensor adapter | Not implemented yet (tracked in #381) |
| Constrained Hermes analyst profile and cited retrieval integration | Not implemented yet (tracked in #382) |
| Evidence-linked findings and typed, approval-gated remediation proposals | Not implemented yet (tracked in #383) |
| AWCMS security projection and review queue | Not implemented yet (tracked in #384; implemented upstream in `ahliweb/awcms`, not here) |
| Reproducible evaluation and privacy red-team | Not implemented yet (tracked in #385) |
| Cross-host telemetry and remote remediation | Blocked: AWCMS verification of signed worker requests is Not implemented yet (tracked in #362); trace continuity tracked in #356 |
| Authorization record with expiry and revocation | Not implemented yet (tracked in #378, #380) |

Standards mapping (ISO/IEC 27001, 27002, 27005, 27701, 42001; NIST CSF 2.0, SP 800-53 Rev.5, SP 800-61 Rev.3, AI RMF; OWASP LLM and ASVS; MITRE ATT&CK; Indonesian UU 27/2022 and PP 71/2019) is in the ADR. It is **alignment only**: no certification, audit attestation or compliance is claimed, and no mapping means a clause is satisfied.

## 9. What OMES does NOT claim

To keep security claims honest and bounded to what OMES actually controls:

- OMES does **not** provide disk encryption. Full-disk or home-directory encryption is a
  host/OS installation-time decision outside OMES's reach on an already-installed system.
- OMES does **not** manage or harden the bootloader. Secure Boot, GRUB configuration, and
  kernel signing are untouched by OMES.
- OMES is **not** a security audit, and running it does not certify a host as secure. It
  applies a documented set of least-privilege defaults and reversible changes; it does not
  scan for or fix vulnerabilities unrelated to what it installs.
- OMES does **not** control Hermes's own agent decision-making (when it chooses to call a
  tool, what it treats as authorization) — that is upstream Hermes behavior. OMES configures
  the environment Hermes runs in, not its reasoning.
- OMES does **not** set a hard ceiling on LLM provider spend, does not meter model calls and cannot
  observe token usage or cost through any supported Hermes interface. That control exists only at the
  provider's dashboard/billing settings (and, for turn and run-time limits, in Hermes configuration).
  `omes health budget` reports the configured Hermes run limits and always reports usage as `unknown`,
  never zero; the governance model (AWCMS policy, Hermes and infrastructure enforcement) is in
  [`docs/multi-agent-control-patterns.md` §4.1](./multi-agent-control-patterns.md#41-budget-and-resource-governance-model-issue-275).
- OMES does **not** claim to detect, confirm or investigate intrusions. The proposed security
  intelligence capability ([ADR-0037](adr/0037-security-intelligence-zero-database-access-boundary.md)) is
  not implemented, is opt-in when it lands, and would report indications from metadata only. It is not a
  staffed monitoring or incident-response service, not a SIEM, and it cannot confirm exploitation or data
  theft without access to content that it is designed never to read.
- OMES does **not** guarantee protection against a determined operator overriding a documented
  default (e.g., manually adding a user to the `docker` group, disabling the firewall). OMES's
  responsibility ends at making the safe path the default and any deviation explicit, logged,
  and reversible.

See [`docs/threat-model.md`](./threat-model.md) for the full threat/mitigation mapping this
baseline is derived from, and `SECURITY.md` at the repository root for how to report a
vulnerability in OMES itself.

<!-- OMES-MERMAID: docs/security.md -->

## Visual summary

```mermaid
flowchart TD
    Input[Operator and external input] --> Policy[Least privilege and allowlists]
    Policy --> Runtime[Hermes and OMES runtime]
    Runtime --> Network[Firewall and SSH controls]
    Runtime --> Secrets[Credential boundary]
    Runtime --> Audit[Verification and release gates]
```

