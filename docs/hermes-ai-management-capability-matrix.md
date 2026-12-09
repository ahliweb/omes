🇬🇧 English (source) · 🇮🇩 [Bahasa Indonesia](hermes-ai-management-capability-matrix.id.md)

# Hermes AI Management Capability Matrix (pinned `v2026.9.24`)

**Document version:** v1.0.0 · **Last updated:** 2026-12-10 · **Status:** research and decision support for the **Proposed** [ADR-0038](adr/0038-operator-only-hermes-ai-management-boundary.md); not an implementation and not a shipped capability. Issue: [#343](https://github.com/ahliweb/omes/issues/343); implementation tracking: [#344](https://github.com/ahliweb/omes/issues/344).
**Document changeset:** v1.0.0 adds the version-gated feature matrix of Hermes-native management capabilities (64 rows), the classification vocabulary, the source register with access dates, the key findings for #344, the tenancy and Gate TI-1 summary, the threat-model mapping and the re-verification procedure. No runtime behavior, contract, allowlist entry or threat-model file changes.
**Baseline:** Hermes Agent `v2026.9.24` (v0.21.5), the pin in [`lib/omes/versions.sh`](../lib/omes/versions.sh) line 46. Upstream `main` was not used.
**Evidence method:** upstream documentation read at the pinned tag on 2026-12-10 (register in section 3) plus repository files cited as `file:line`. **Nothing was run against a live Hermes install.** Every row below is therefore documentation-derived or repository-derived, not live-verified. A row marked `UNVERIFIED` has no documented, structured or version-confirmed interface at all.

## 1. Purpose and boundaries

[ADR-0038](adr/0038-operator-only-hermes-ai-management-boundary.md) (Proposed) records the owner decision of 2026-12-10 that Hermes AI-management actions exposed through the AWCMS Control Center are **operator-only** at host level, with no per-tenant write access until per-tenant runtime isolation is proven. This matrix is the evidence for that decision and the contract input for [#344](https://github.com/ahliweb/omes/issues/344): it lists each Hermes-native management capability, says whether OMES may observe it, mutate it through a typed allowlisted job, must route it through approval, or must not expose it, and names the evidence.

It does **not** add an operation to the safe-operation allowlist, does not edit `contracts/`, and does not claim any create, read, update or delete capability. Hermes owns the runtime; OMES owns typed host jobs and read-only evidence; AWCMS owns operator authorization, approvals and review screens ([AGENTS.md](../AGENTS.md) section 2).

## 2. How to read this matrix

**Class** (what the Control Center may do, operator-only in every case):

| Class | Meaning |
|---|---|
| `RO` | Read-only observation through a supported Hermes interface with a closed key or command allowlist, sanitized and labelled `configured` (never `effective`). |
| `TM-E` | Typed mutation covered by an operation that **already exists** in the allowlist and has a runner mapping. |
| `TM-F` | Typed mutation that would need a **future** allowlisted job, added contract-first. Monotone-restrictive (tightening) only. Not implemented. |
| `AR` | Approval-required: widens authority, spend or exposure, or moves sensitive data. Would need a future typed job plus explicit owner approval and is outside the first tranche. Not implemented. |
| `NA` | Not available to the Control Center: no supported safe interface was found, the interface needs a credential that grants more than the action, the content is private or untrusted, or the capability stays Hermes-native. |

**Status** (strength of the evidence): `repo+doc` is backed by repository code or documents and the pinned upstream page; `repo` by the repository alone; `doc` by the pinned upstream documentation alone (not live-verified); `UNVERIFIED` has no documented structured interface, or the key name or effect is not established at the pin. A `RO` row with status `UNVERIFIED` is a candidate that **#344 may not implement** until it is verified on a disposable host.

**Tracking.** An OMES job or screen that does not exist is written "Not implemented yet (tracked in #344)" (or the issue named in the cell). The class names a possibility, not a promise.

**Evidence codes.** `S1` to `S13` are the upstream pages in section 3. Repository evidence is a file and line. Documentation line numbers are not used for upstream pages because the pages are living text at a tag.

## 3. Source register (access date 2026-12-10)

Pages read from the tag `v2026.9.24` (raw text of the repository files, not a rendered or summarized copy). Statements about Hermes below are what these pages say at the tag; upstream `main` differs (see the pin notes in [docs/research/openbot-hermes-reference-2026-11-25.md](research/openbot-hermes-reference-2026-11-25.md)).

| ID | Page at tag `v2026.9.24` | Title |
|---|---|---|
| S1 | [reference/cli-commands.md](https://github.com/NousResearch/hermes-agent/blob/v2026.9.24/website/docs/reference/cli-commands.md) | CLI Commands Reference |
| S2 | [user-guide/profiles.md](https://github.com/NousResearch/hermes-agent/blob/v2026.9.24/website/docs/user-guide/profiles.md) | Profiles |
| S3 | [reference/toolsets-reference.md](https://github.com/NousResearch/hermes-agent/blob/v2026.9.24/website/docs/reference/toolsets-reference.md) | Toolsets Reference |
| S4 | [user-guide/features/skills.md](https://github.com/NousResearch/hermes-agent/blob/v2026.9.24/website/docs/user-guide/features/skills.md) | Skills System |
| S5 | [user-guide/features/memory.md](https://github.com/NousResearch/hermes-agent/blob/v2026.9.24/website/docs/user-guide/features/memory.md) | Persistent Memory |
| S6 | [user-guide/features/cron.md](https://github.com/NousResearch/hermes-agent/blob/v2026.9.24/website/docs/user-guide/features/cron.md) | Scheduled Tasks (Cron) |
| S7 | [user-guide/sessions.md](https://github.com/NousResearch/hermes-agent/blob/v2026.9.24/website/docs/user-guide/sessions.md) | Sessions |
| S8 | [user-guide/configuration.md](https://github.com/NousResearch/hermes-agent/blob/v2026.9.24/website/docs/user-guide/configuration.md) | Configuration |
| S9 | [user-guide/security.md](https://github.com/NousResearch/hermes-agent/blob/v2026.9.24/website/docs/user-guide/security.md) | Security |
| S10 | [user-guide/features/api-server.md](https://github.com/NousResearch/hermes-agent/blob/v2026.9.24/website/docs/user-guide/features/api-server.md) | API Server |
| S11 | [user-guide/features/delegation.md](https://github.com/NousResearch/hermes-agent/blob/v2026.9.24/website/docs/user-guide/features/delegation.md) | Subagent Delegation |
| S12 | [user-guide/features/web-dashboard.md](https://github.com/NousResearch/hermes-agent/blob/v2026.9.24/website/docs/user-guide/features/web-dashboard.md) | Web Dashboard |
| S13 | [user-guide/features/acp.md](https://github.com/NousResearch/hermes-agent/blob/v2026.9.24/website/docs/user-guide/features/acp.md) | ACP |

Related repository evidence: [docs/hermes-integration.md](hermes-integration.md) sections 17.1 to 17.3, 18 and 19, [docs/hermes-backup.md](hermes-backup.md), [docs/agent-deployment.md](agent-deployment.md) section 9.7, [docs/multi-agent-control-patterns.md](multi-agent-control-patterns.md), [docs/control-center-contracts.md](control-center-contracts.md), [docs/control-center-ai-ux-contract.md](control-center-ai-ux-contract.md), [docs/browser-transfer-compatibility-matrix.md](browser-transfer-compatibility-matrix.md) section 4.

## 4. Summary

64 rows. Classes: `RO` 23, `TM-E` 1, `TM-F` 8, `AR` 5, `NA` 27. Status: `repo+doc` 14, `repo` 5, `doc` 34, `UNVERIFIED` 11. 48 rows rest on upstream documentation (with or without repository evidence) and are not live-verified.

## 5. Matrix

### A. Runtime identity, health and lifecycle

| ID | Capability | Hermes surface at the pin | Class | OMES today and tracking | Evidence | Status |
|---|---|---|---|---|---|---|
| M-01 | Installed Hermes version | `hermes --version` | `RO` | Implemented as a health read; baseline pinned in `lib/omes/versions.sh:46`. | `hermes_adapter.py:74`; S1 global options | `repo+doc` |
| M-02 | Runtime self-check | `hermes doctor` | `RO` | Implemented as the Hermes health layer. | `hermes_adapter.py:87`; S1 `hermes doctor` | `repo+doc` |
| M-03 | Gateway service state | `hermes gateway status` | `RO` | Implemented as the Hermes health layer. | `hermes_adapter.py:117`; S1 `hermes gateway` | `repo+doc` |
| M-04 | Per-channel connectivity (Telegram, Slack and others) | No structured CLI output documented; `hermes status` is text; dashboard `GET /api/messaging/platforms` needs dashboard auth | `NA` | Not implemented yet (tracked in #344). A structured, credential-free CLI source must be verified first. | S1 `hermes status`; S12 Admin endpoints | `UNVERIFIED` |
| M-05 | Authenticated detailed readiness (`GET /health/detailed`) | API server, authenticated (bearer scheme; no read-only scope documented) | `NA` | Not used. The API server's bearer credential also gates a toolset that includes terminal commands and no narrower scope is documented (ADR-0038 rule 4); OMES reads health through the CLI instead. | S10 `GET /health/detailed`, Authentication | `doc` |
| M-06 | Gateway start, stop, restart | `hermes gateway start|stop|restart` | `TM-F` | The names `start`, `stop`, `restart` are in the `operation-request` enum but the runner maps no argv to them. Not implemented yet (tracked in #344). | `operation-request.schema.json:47-57`; `runner.py:110-112`; S1 `hermes gateway`; ADR-0019 | `repo+doc` |
| M-07 | Backup of OMES-managed paths (`backup` job) | Not a Hermes feature | `TM-E` | Existing allowlisted job (`omes backup --json --yes`). It covers OMES-managed paths, not Hermes-internal data. | `runner.py:92-93`; `docs/hermes-integration.md` section 19 | `repo` |
| M-08 | Backup or restore of Hermes state (profile export, full runtime) | `hermes backup`, `hermes import`, `hermes profile export|import` | `AR` | Local CLI delegation exists (`omes agent-backup`, ADR-0020) but no allowlisted job. A future job would carry credentials, memory and sessions and need explicit scope flags plus approval. Not implemented yet (tracked in #344). | `docs/hermes-backup.md:65-66`; S1 `hermes backup`, `hermes import` | `repo+doc` |
| M-09 | Update Hermes in place | `hermes update` | `NA` | Not exposed. The baseline moves by a reviewed change with a verified installer digest (ADR-0006, ADR-0026); the `update` operation maps no argv. | `lib/omes/versions.sh:46-48`; `runner.py:110-112`; S1 `hermes update` | `repo+doc` |

### B. Models and providers

| ID | Capability | Hermes surface at the pin | Class | OMES today and tracking | Evidence | Status |
|---|---|---|---|---|---|---|
| M-10 | Configured provider (non-secret) | `hermes config get model.provider --json` | `RO` | Implemented inside `omes health ai-privacy` (closed key allowlist). | `provenance/versions.py:75`; S1 `hermes config get` | `repo+doc` |
| M-11 | Configured default model name | OMES allowlist uses `model.name`; the pinned CLI reference example reads `model.default` | `RO` | Which key is canonical at the pin is not established. Check before #344 reads it. Not implemented yet (tracked in #344). | `provenance/versions.py:76`; S1 `hermes config get` | `UNVERIFIED` |
| M-12 | Fallback providers (presence only) | `hermes fallback list`; keys `fallback_model`, `fallback_providers` | `RO` | Implemented as a presence signal only; values are not interpreted. | `provenance/versions.py:78-79`; S1 `hermes fallback` | `repo+doc` |
| M-13 | Delegation model and provider pin | `delegation.model`, `delegation.provider` | `RO` | Implemented (`omes health agent-runtime`). `delegation.base_url` and `delegation.api_key` are deliberately unreadable. | `hermes_config.py:60-70`; S11 Model Override | `repo+doc` |
| M-14 | Provider catalog and per-provider model lists | `hermes model` (interactive wizard); `GET /api/model/options` (bearer) | `NA` | Not exposed: the CLI path is interactive and credential-handling, the API path needs the full-toolset key. | S1 `hermes model`; S10 `GET /api/model/options` | `doc` |
| M-15 | Change default provider or model | `hermes config set model.provider ...`; `/model --global` | `AR` | Future typed job over an enumeration of already-configured providers, through the egress evaluator, no credential in the payload (ADR-0038 rule 6). Not implemented yet (tracked in #344). | S1 `hermes model`, `hermes config set`; ADR-0029 | `doc` |
| M-16 | Add or change provider credentials, OAuth logins, credential pools | `hermes model`, `hermes auth`, `hermes secrets`, `hermes config set UPPER_SNAKE` (writes `.env`), dashboard `PUT /api/env` | `NA` | Never through the Control Center. Operators enter credentials at the host; OMES references them only by `secret_reference` (#354). | S1 `hermes auth`, `hermes secrets`, `hermes config set`; S12 `PUT /api/env`; AGENTS.md section 3 | `doc` |
| M-17 | Provider rate-limit windows, token, cost and activity analytics | `hermes usage --json`; `hermes insights` (no JSON documented); `hermes sessions stats` | `NA` | Reported as `unknown`, never zero. `hermes usage` makes a network call with the operator's provider credentials; OMES never runs it. Spend policy is AWCMS's (#359). | `docs/hermes-integration.md:733-734`; S1 `hermes usage`, `hermes insights` | `repo+doc` |

### C. Skills

| ID | Capability | Hermes surface at the pin | Class | OMES today and tracking | Evidence | Status |
|---|---|---|---|---|---|---|
| M-18 | Installed skill inventory | `hermes skills list` (no `--json` documented); `GET /v1/skills` (bearer) | `RO` | Not implemented yet (tracked in #344). Needs a verified machine-readable source; names and descriptions are untrusted text (ADR-0038 rule 7). | S1 `hermes skills`; S10 Skills and toolsets discovery | `UNVERIFIED` |
| M-19 | Disable a skill | Config key `skills.disabled` is named once in the CLI reference; `hermes skills config` is interactive | `TM-F` | Tightening. Key semantics and effect timing are not documented beyond one mention. Not implemented yet (tracked in #344). | S1 `hermes config set`, `hermes skills config` | `UNVERIFIED` |
| M-20 | Enable a skill | `hermes skills config`; dashboard `PUT /api/skills/toggle` | `AR` | Widens agent authority; outside the first tranche. Not implemented yet (tracked in #344). | S1 `hermes skills`; S12 `PUT /api/skills/toggle` | `doc` |
| M-21 | Install, update or audit skills from a hub, tap or URL | `hermes skills install|update|check|audit` (direct URL, `--force`) | `NA` | Not exposed: arbitrary skill upload and unreviewed third-party content (AM-10). | S1 `hermes skills` | `doc` |
| M-22 | Agent-made skill changes and the curator | Agent `skill_manage` actions; `hermes curator status|run|pause|pin|archive` | `NA` | Hermes-native only. The agent can modify or delete any skill; no JSON output is documented for curator status. | S4 Skills System; S1 `hermes curator` | `doc` |

### D. Tools, extensions and approvals

| ID | Capability | Hermes surface at the pin | Class | OMES today and tracking | Evidence | Status |
|---|---|---|---|---|---|---|
| M-23 | Configured ACP tool surface | `platform_toolsets.acp`, `agent.disabled_toolsets` | `RO` | Implemented (`omes health acp`), labelled `configured`. | `acp_posture.py:100-101`; `docs/hermes-integration.md:633`; S13 | `repo+doc` |
| M-24 | Enabled tools per platform (non-ACP) | `hermes tools --summary` (text); `platform_toolsets.*` | `RO` | Not implemented yet (tracked in #344). Key names for platforms other than ACP and a structured source are not verified. | S3 Per-platform; S1 `hermes tools` | `UNVERIFIED` |
| M-25 | Disable a toolset everywhere | `agent.disabled_toolsets` (documented global switch applied after per-platform config) | `TM-F` | Tightening, enumerated toolset names only. Not implemented yet (tracked in #344). | S8 Configuration (disabled_toolsets); S1 `hermes config set` | `doc` |
| M-26 | Enable or widen a toolset | `hermes tools enable`, `platform_toolsets` | `AR` | Widens authority; outside the first tranche. Not implemented yet (tracked in #344). | S3 Core Toolsets (`kanban` row), Relationship to `hermes tools` | `doc` |
| M-27 | MCP server inventory | `hermes mcp list` (no `--json` documented) | `RO` | Not implemented yet (tracked in #344). Server definitions can hold commands and environment; only names and enabled state could be projected. | S1 `hermes mcp` | `UNVERIFIED` |
| M-28 | Add, remove or reconfigure MCP servers, plugins and shell hooks | `hermes mcp add|remove`, `hermes plugins install|enable`, `hermes hooks` | `NA` | Not exposed: each carries a command, URL, environment or script (AM-10). | S1 `hermes mcp`, `hermes plugins`, `hermes hooks` | `doc` |
| M-29 | Read approval policy | `approvals.mode`, `approvals.cron_mode`, `approvals.unattended_mode`, `approvals.deny` | `RO` | Keys are not in the OMES read allowlist. Adding them is a reviewed change. Not implemented yet (tracked in #344). | S9 Approval Modes | `doc` |
| M-30 | Tighten approval mode (`smart` to `manual`) | `approvals.mode` (`smart`, `manual`, `off`) | `TM-F` | Tightening, enumerated value only; `approvals.deny` globs are free text and are excluded. Not implemented yet (tracked in #344). | S9 Approval Modes | `doc` |
| M-31 | Loosen approvals (`mode: off`, `--yolo`) | `approvals.mode: off`, `--yolo` | `NA` | Never exposed. | S9 YOLO Mode; S1 global options | `doc` |
| M-32 | Resolve a pending Hermes run approval | `POST /v1/runs/{run_id}/approval` (bearer) | `NA` | Hermes-native. An AWCMS approval of an OMES job is not a Hermes approval and never resolves one (ADR-0038 rule 5). | S10 `POST /v1/runs/{run_id}/approval` | `doc` |

### E. Memory

| ID | Capability | Hermes surface at the pin | Class | OMES today and tracking | Evidence | Status |
|---|---|---|---|---|---|---|
| M-33 | Memory provider status | `hermes memory status` (no `--json` documented) | `RO` | Not implemented yet (tracked in #344). Needs a verified structured source. | S1 `hermes memory` | `UNVERIFIED` |
| M-34 | Memory content, change provider, reset memory | `MEMORY.md`/`USER.md` under the Hermes home; `hermes memory setup|off`; `POST /api/memory/reset` | `NA` | Not exposed: agent-private personal data, destructive reset. OMES never reads the Hermes home. | S5 How It Works; S1 `hermes memory`; S12 Admin endpoints | `doc` |

### F. Sessions and tasks

| ID | Capability | Hermes surface at the pin | Class | OMES today and tracking | Evidence | Status |
|---|---|---|---|---|---|---|
| M-35 | Delegated-task tree (read-only observer) | Observer events `hermes.observer.v1` | `RO` | Contracts and tree assembly exist; they are the existing read-only projection to reuse. Live ingestion and screens are AWCMS's. | `lib/omes/py/agent/orchestration.py`; `hermes-orchestration-tree.schema.json`; ADR-0028 | `repo` |
| M-36 | Session list, metadata and statistics | `hermes sessions list|stats`; `GET /api/sessions` (bearer) | `NA` | Not exposed: sessions live in a private store; titles and IDs can carry user data. Output structure of `stats` is not documented. | S1 `hermes sessions`; S10 Sessions API | `doc` |
| M-37 | Session transcripts, export, search, prune, delete, repair | `hermes sessions export|prune|delete|repair`; `GET /api/sessions/{id}/messages` | `NA` | Not exposed: raw prompts and transcripts (ADR-0029); retention is an operator and AWCMS policy decision. | S1 `hermes sessions`; S7 Export Sessions; S10 Sessions API | `doc` |
| M-38 | Start an agent run or chat, stop a run | `hermes chat`; `POST /v1/runs`; `POST /v1/runs/{run_id}/stop` (bearer) | `NA` | No arbitrary agent chat console or run submission (#344 scope). Stopping in-flight runs stays a revisit item. | S1 `hermes chat`; S10 Runs API | `doc` |
| M-39 | Kanban boards and tasks | `hermes kanban boards list --json`, `list --json`, `show --json` | `NA` | Not exposed: task bodies and comments are agent data held in a private board store. | S1 `hermes kanban` | `doc` |

### G. Cron and emergency stop

| ID | Capability | Hermes surface at the pin | Class | OMES today and tracking | Evidence | Status |
|---|---|---|---|---|---|---|
| M-40 | Cron job inventory and health | `hermes cron list|status|doctor` (no `--json` documented; `doctor` exits non-zero on issues) | `RO` | Not implemented yet (tracked in #344). Job names and prompts are untrusted free text; project IDs, schedule, state and last-run only. | S1 `hermes cron`; S6 | `UNVERIFIED` |
| M-41 | Pause or resume one cron job | `hermes cron pause|resume <id>` | `TM-F` | Reversible. Key by the opaque job ID, never by name (names are ambiguous). Not implemented yet (tracked in #344). | S1 `hermes cron`; S6 name-based lookup | `doc` |
| M-42 | Create, edit, run or remove a cron job | `hermes cron create|edit|run|remove`; `POST /api/jobs` | `NA` | Not exposed: a prompt, skills and a delivery target are free text for a tool-capable agent (AM-09). | S1 `hermes cron`; S10 Jobs API | `doc` |
| M-43 | Global emergency stop for new scheduled work | `hermes pause [--reason ...]`, `hermes resume` | `TM-F` | Candidate emergency disable. It does not kill in-flight work, and manual cron runs still execute while paused. Not implemented yet (tracked in #344). | S1 `hermes pause`; S6 Pausing everything | `doc` |
| M-44 | Read back the paused state | No read command documented | `NA` | Until a documented read-back exists, emergency-stop success is `unknown` (ADR-0038 rule 8, AIM-09). | S1 `hermes pause`; S6 | `UNVERIFIED` |

### H. Channels, access and messaging

| ID | Capability | Hermes surface at the pin | Class | OMES today and tracking | Evidence | Status |
|---|---|---|---|---|---|---|
| M-45 | Pairing and allowlist read, approve, change allowlists | `hermes pairing list|approve`; `*_ALLOWED_USERS` in `.env` | `NA` | Not exposed: lists contain platform user IDs (personal data); approve grants access; allowlists live in the credentials file. | S1 `hermes pairing`; S9 User Authorization | `doc` |
| M-46 | Revoke a paired user | `hermes pairing revoke <platform> <user-id>` | `TM-F` | Tightening. The user ID is personal data: operator-supplied, not logged. Not implemented yet (tracked in #344). | S1 `hermes pairing` | `doc` |
| M-47 | Channel setup and tokens, webhook subscriptions, outbound send | `hermes gateway setup`, `hermes whatsapp`, `hermes webhook`, `hermes send`; dashboard `PUT /api/messaging/platforms/{id}` | `NA` | Not exposed: credentials, one-time webhook secrets and message sending. CRM sending is AWCMS's deterministic approval and send (#343 item 7). | S1 `hermes send`, `hermes webhook`; S12 Admin endpoints | `doc` |

### I. Profiles, agents and tenancy

| ID | Capability | Hermes surface at the pin | Class | OMES today and tracking | Evidence | Status |
|---|---|---|---|---|---|---|
| M-48 | Profile inventory | `hermes profile list` | `RO` | Implemented as a health read. | `hermes_adapter.py:146`; S1 `hermes profile` | `repo+doc` |
| M-49 | Profile details | `hermes profile show|info <name>` (no structured output documented) | `RO` | Not implemented yet (tracked in #344). Needs a verified structured source. | S1 `hermes profile` | `UNVERIFIED` |
| M-50 | Create, clone, rename, delete, import or install a profile; edit its model, description or SOUL | `hermes profile create|delete|rename|import|install|update`; dashboard profile editors | `NA` | Not exposed: a profile carries SOUL, config, skills, cron and MCP, and a distribution install imports all at once (AM-05). | S1 `hermes profile`; S2 (distribution, Profiles vs workspaces vs sandboxing); S12 Profiles | `doc` |
| M-51 | Assign a tenant or workspace to a profile | Not a Hermes concept: a profile is state, a workspace is `terminal.cwd`, a sandbox is separate | `NA` | No tenant model exists in Hermes. Any tenant-to-instance binding is AWCMS-owned and unavailable for write until Gate TI-1 (ADR-0038 rule 9). | S2 Profiles vs workspaces vs sandboxing | `doc` |
| M-52 | Per-profile gateway multiplexing and per-profile API auth | `gateway.multiplex_profiles`, `/p/<profile>/` routes, per-profile `API_SERVER_KEY` | `NA` | An input to Gate TI-1 only. It is routing and authentication binding inside one Hermes install, and profiles are not a sandbox (S2), so it is not a tenant boundary. | S10 Multi-profile routing; S2 | `doc` |
| M-53 | Dashboard and backend server exposure | `hermes dashboard`, `hermes serve` (default bind `127.0.0.1`, port 9119; public bind requires an auth provider) | `RO` | Listener exposure is read by `omes audit exposure`, which maps listeners by process name; whether it tells the dashboard from the gateway is not established. | `exposure.py`; `docs/hermes-integration.md` section 18; S1 `hermes dashboard`; S12 Authentication | `UNVERIFIED` |
| M-54 | Dashboard REST API (config, env, sessions, cron, MCP writes) | `PUT /api/config`, `PUT /api/env`, `GET /api/sessions/{id}/messages`, and others | `NA` | Never called by OMES or the Control Center: a single-operator administration surface (ADR-0038 rule 4). | S12 REST API, Admin endpoints | `doc` |

### J. Delegation, budgets and limits

| ID | Capability | Hermes surface at the pin | Class | OMES today and tracking | Evidence | Status |
|---|---|---|---|---|---|---|
| M-55 | Delegation limits (read) | `delegation.max_concurrent_children`, `max_spawn_depth`, `max_iterations`, `child_timeout_seconds`, `orchestrator_enabled`, `worktree_isolation`, `subagent_auto_approve`, `oneshot_max_children` | `RO` | Implemented (`omes health agent-runtime`), labelled `configured`, not `effective`. | `hermes_config.py:60-70`; `docs/hermes-integration.md:594`; S11 Configuration | `repo+doc` |
| M-56 | Run budget, turn cap and loop caps (read) | `agent.max_turns`, `agent.run_budget_seconds`, `agent.loop_caps.max_subagents`, `agent.loop_caps.max_web_searches` | `RO` | Implemented (`omes health budget`); an absent key is `unknown`, an explicit null is a warning. | `budget_posture.py:126-129`; `docs/hermes-integration.md:704`; S8 | `repo+doc` |
| M-57 | Lower a limit (tighten) | `hermes config set <key> <value>` on the keys of M-55 and M-56 | `TM-F` | Closed key allowlist and numeric bounds, tighten only in the first tranche. Not implemented yet (tracked in #344). | S1 `hermes config set`; S11; S8 | `doc` |
| M-58 | Raise or remove a limit | Same keys | `AR` | Widens spend and authority; outside the first tranche. Not implemented yet (tracked in #344). | S11 Depth Limit and Nested Orchestration (cost warning) | `doc` |
| M-59 | Token or spend ceiling | No Hermes configuration key defines one | `NA` | Budget policy is AWCMS's (`contracts/budget/v1/`); enforcement is Hermes, the provider or infrastructure. Usage intake and consumption: Not implemented yet (tracked in #359). | `docs/hermes-integration.md:704-740` | `repo` |
| M-60 | Host resource limits of the gateway unit and compose services (read) | systemd unit properties; `docker inspect` | `RO` | Implemented as read-only evidence, not proof of the effective limit. | `docs/hermes-integration.md:704` | `repo` |
| M-61 | Declared-versus-running isolation drift (compose backend) | Not a Hermes feature | `RO` | Implemented as `omes agent isolation-drift` (#276). Remaining isolation evidence: Not implemented yet (tracked in #276). | `docs/agent-deployment.md:705` | `repo` |

### K. Diagnostics, logs and egress tooling

| ID | Capability | Hermes surface at the pin | Class | OMES today and tracking | Evidence | Status |
|---|---|---|---|---|---|---|
| M-62 | Supply-chain audit of the Hermes install | `hermes security audit --json` | `RO` | Not implemented yet (tracked in #344). The command queries an external vulnerability service, so it is egress and must pass the egress boundary first. | S1 `hermes security` | `doc` |
| M-63 | Logs, support dump and debug upload | `hermes logs`, `hermes dump`, `hermes debug` | `NA` | Not exposed: logs can carry prompts and identifiers, and `debug` uploads logs to a support service. | S1 `hermes logs`, `hermes dump`, `hermes debug` | `doc` |
| M-64 | Egress proxy and subscription proxy | `hermes egress`, `hermes proxy` | `NA` | Not exposed: credential injection and OAuth credential attachment. | S1 `hermes egress`, `hermes proxy` | `doc` |

## 6. Key findings for #344

1. **No existing allowlisted job changes any Hermes setting.** The `operation-request` enum names `start`, `stop`, `restart` and `update`, but the runner maps no argv to them; only `preflight`, `status`, `health_resources`, `backup`, `restore` and `rollback` run (`runner.py:79-112`). Every `TM-F` and `AR` row is new work behind a contract change here first, then re-vendored upstream.
2. **The read-only discovery endpoints share the full-toolset credential.** `GET /v1/skills`, `GET /v1/toolsets` and the sessions API are gated by the same `API_SERVER_KEY` that the pinned page says gives "full access to hermes-agent's toolset, including terminal commands" (S10). `/health/detailed` is documented only as "authenticated". No read-only scope is documented for any of them. OMES therefore reads through the CLI and does not hold that key (rows M-05, M-18, M-36).
3. **A profile is not a tenant and not a sandbox.** The pinned profiles page says profiles do not sandbox the agent and that single-use OAuth logins are shared through the root auth store (S2). Per-profile API auth binds routing, not OS identity (M-52). Tenancy is therefore an AWCMS concept with no enforcing boundary in the runtime until Gate TI-1 (section 7).
4. **Several listings have no documented JSON output** (`skills list`, `cron list`, `mcp list`, `memory status`, `profile show`, `tools --summary`, `status`, `insights`). `config get <key> --json`, `usage --json`, `security audit --json` and the `kanban` list and show commands are the documented exceptions. A projection built on parsing human text would be fragile and is `UNVERIFIED`.
5. **A key-name discrepancy needs a decision before #344 reads the model name.** The OMES allowlist reads `model.name` (`provenance/versions.py:76`); the pinned CLI reference example reads `model.default` (M-11).
6. **Emergency stop is partial.** `hermes pause` stops new scheduled starts and gateway turns but does not kill in-flight work, and manual cron runs still execute; no read-back of the paused state is documented (M-43, M-44). Success must stay `unknown` until a verified read-back exists.
7. **Free text from Hermes is untrusted.** Skill and cron names, profile descriptions and session titles must be bounded and escaped and never reach a model that proposes a management action (ADR-0038 rule 7).
8. **The dashboard REST API and the API server are single-operator administration surfaces** that can write `.env`, `config.yaml` and cron jobs and read session messages (M-54). OMES and the Control Center do not call them.

## 7. Tenancy summary and Gate TI-1

Hermes has profiles, workspaces (`terminal.cwd`) and sandboxes as separate things; a tenant is none of them (S2). Until every item of **Gate TI-1** in [ADR-0038 rule 9](adr/0038-operator-only-hermes-ai-management-boundary.md) is evidenced and a superseding ADR is accepted, no tenant role has write access to any row above, and "shared-host multitenancy" means operator-scope read-only host evidence, or a separate runtime instance per tenant that satisfies TI-1a to TI-1g. The gate names the evidence still missing: real rootless-daemon evidence, the runtime egress probe and the per-destination egress allowlist ([#276](https://github.com/ahliweb/omes/issues/276)), tenant-scoped isolation metadata in Mission Control ([#277](https://github.com/ahliweb/omes/issues/277)) and the correlation envelope ([#356](https://github.com/ahliweb/omes/issues/356)), the budget usage source and scoped emergency stop ([#359](https://github.com/ahliweb/omes/issues/359)), AWCMS verification of signed worker requests ([#362](https://github.com/ahliweb/omes/issues/362)), and cross-tenant negative tests ([#344](https://github.com/ahliweb/omes/issues/344)).

## 8. Threat model for this boundary

The threat rows live in [ADR-0038](adr/0038-operator-only-hermes-ai-management-boundary.md) (`AM-01` to `AM-14`). The pointer row for `docs/threat-model.md` is proposed separately and this change does not edit that file. Mapping of the categories in #343 to rows and matrix rows:

| Category | Threat rows | Matrix rows |
|---|---|---|
| Tenant crossover | AM-01, AM-07 | M-51, M-52, M-36 |
| Confused deputy through the Control Center | AM-02 | M-05, M-32, M-38 |
| Prompt injection into management actions | AM-03, AM-09, AM-10 | M-18, M-21, M-28, M-40, M-42 |
| Credential exposure | AM-04, AM-08 | M-14, M-16, M-45, M-47, M-54, M-63, M-64 |
| Privilege escalation through profile edits | AM-05 | M-26, M-31, M-50 |
| Stale or invented evidence | AM-06, AM-11 | M-04, M-17, M-43, M-44, M-56 |

## 9. Re-verification and version gate

1. A change to `HERMES_BASELINE_VERSION` in `lib/omes/versions.sh` requires re-reading the pages in section 3 at the new tag and re-checking every row before any row stays usable. The automation of this check is Not implemented yet (tracked in #344), together with the extension of the upstream-drift report ([ADR-0026](adr/0026-upstream-drift-automation.md)).
2. To move a row from `doc` or `UNVERIFIED` to verified, run it on a **disposable host** with a Hermes install at the pin, a synthetic profile, least privilege and no production data, and record the Hermes version, the exact command, exit status and sanitized output. Do not read private stores, do not run credential-bearing commands, and do not invent flags: use only commands this matrix cites.
3. A live result that disagrees with a documented row changes the row to the observed behavior and is a revisit trigger for ADR-0038.
4. No such run has been performed for this version of the matrix.

## 10. Not implemented yet

Everything classed `TM-F`, `AR`, or `RO` with a "Not implemented yet" cell above; the sanitized capability and health projection schemas for AWCMS; the AWCMS screens and tests; the typed jobs and their contract changes; the live verification of `UNVERIFIED` rows. All are tracked in [#344](https://github.com/ahliweb/omes/issues/344) unless a cell names another issue.

## Changelog

- 2026-12-10, v1.0.0: initial matrix at Hermes `v2026.9.24` (64 rows, 11 `UNVERIFIED`), written for the Proposed ADR-0038.
