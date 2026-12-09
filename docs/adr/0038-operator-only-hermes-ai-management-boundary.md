# ADR-0038 — Hermes AI management through the Control Center is operator-only, capability-scoped and typed

- **Status:** Proposed. Accepting this record is the owner's Gate 9 decision. This document does not mark itself accepted, and no reviewer or agent may mark it accepted on the owner's behalf. The ownership rule in Decision rule 1 is the owner's decision recorded on issue [#343](https://github.com/ahliweb/omes/issues/343) on 2026-12-10; the ADR itself remains Proposed until Gate 9.
- **Date:** 2026-12-10
- **Decision owner:** @ahliweb (review required)
- **Issue:** [#343](https://github.com/ahliweb/omes/issues/343) (contracts and ADR gap); implementation tracking [#344](https://github.com/ahliweb/omes/issues/344)
- **Related:** [ADR-0013](0013-agent-runtime-boundary.md) (agent-runtime abstraction), [ADR-0017](0017-upstream-first-ownership-and-boundary-enforcement.md) (upstream-first ownership), [ADR-0019](0019-delegate-native-hermes-gateway-lifecycle.md) and [ADR-0022](0022-consume-hermes-native-health.md) (Hermes-native lifecycle and health), [ADR-0023](0023-control-center-ui-ux-design-system.md) (Control Center UI), [ADR-0027](0027-control-center-pull-worker-transport.md) (pull-worker transport), [ADR-0028](0028-hermes-orchestration-visualization.md) (read-only orchestration projection), [ADR-0029](0029-ai-data-boundary-and-private-inference.md) (AI data boundary), [ADR-0031](0031-mission-control-compositional-projection.md) (Mission Control), [ADR-0032](0032-multi-agent-control-patterns-boundary.md) (multi-agent boundary), [ADR-0037](0037-security-intelligence-zero-database-access-boundary.md) (Proposed-ADR precedent), issues [#247](https://github.com/ahliweb/omes/issues/247), [#269](https://github.com/ahliweb/omes/issues/269), [#270](https://github.com/ahliweb/omes/issues/270), [#275](https://github.com/ahliweb/omes/issues/275), [#276](https://github.com/ahliweb/omes/issues/276), [#277](https://github.com/ahliweb/omes/issues/277), [#354](https://github.com/ahliweb/omes/issues/354), [#356](https://github.com/ahliweb/omes/issues/356), [#359](https://github.com/ahliweb/omes/issues/359), [#362](https://github.com/ahliweb/omes/issues/362)
- **Companion document:** [docs/hermes-ai-management-capability-matrix.md](../hermes-ai-management-capability-matrix.md) ([Bahasa Indonesia](../hermes-ai-management-capability-matrix.id.md)), the version-gated feature matrix this decision relies on.
- **Supersedes / Amends:** None. Adds this record, one `staged` registry entry (`awcms.ai_management.projection`), the companion matrix and the threat rows `AM-01` to `AM-14` below. It changes no runtime behavior, adds no operation to the safe-operation allowlist and edits no schema under `contracts/` (only the generated architecture-capabilities-view fixture is regenerated for the new registry entry).
- **Number:** 0038. Number 0035 stays reserved for voice cloning ([#335](https://github.com/ahliweb/omes/issues/335)); 0036 and 0037 exist.
- **Implementation:** Documentation and one registry entry only. Every capability named below as a future job or screen is **Not implemented yet (tracked in #344)** unless the text says otherwise. Nothing here is evidence of shipped functionality.

---

## Context

Issue [#343](https://github.com/ahliweb/omes/issues/343) asks for a decision on whether, and for whom, the existing AWCMS Control Center may offer management of the Hermes agent (agents and profiles, model and provider choice, skills and tools, memory, sessions, cron, channels, delegation and spend limits). Its implementation sibling [#344](https://github.com/ahliweb/omes/issues/344) is blocked until this record exists. The owner decided on 2026-12-10 that management actions exposed through the Control Center are **limited to the operator or owner at host level**, with no per-tenant write access until per-tenant runtime isolation is proven.

Verified repository and upstream facts (repository read at `origin/main` `89e02e8`; upstream documentation read at the pinned tag on 2026-12-10; nothing was run against a live Hermes install):

- **Hermes owns the runtime.** Pinned baseline `v2026.9.24` ([`lib/omes/versions.sh:46`](../../lib/omes/versions.sh)). Hermes owns profiles, skills, memory, sessions, cron, channels, delegation and model or provider routing ([AGENTS.md §2](../../AGENTS.md), [ADR-0017](0017-upstream-first-ownership-and-boundary-enforcement.md), registry entries `hermes.agent.*`).
- **Hermes has profiles, not tenants, and a profile is not a sandbox.** The pinned profiles page states that profiles do not sandbox the agent and that on the default local backend the agent keeps the filesystem access of its user account ([profiles §"Profiles vs workspaces vs sandboxing"](https://github.com/NousResearch/hermes-agent/blob/v2026.9.24/website/docs/user-guide/profiles.md)). The same page states that single-use OAuth refresh tokens are read from the root `~/.hermes/auth.json` by every profile, so profiles share those logins by default. A profile is therefore a configuration and state partition, not an isolation or tenant boundary.
- **Hermes ships its own management surfaces, each with one trust level.** The CLI manages models, skills, cron, profiles, pairing, MCP, plugins and hooks. The web dashboard exposes a REST API that can write `config.yaml`, write `.env` (`PUT /api/env`), edit profiles, read session messages and trigger cron jobs. The API server gives "full access to hermes-agent's toolset, including terminal commands", and the same `API_SERVER_KEY` also gates the read-only discovery endpoints (`/v1/skills`, `/v1/toolsets`) and the sessions API; the detailed readiness endpoint (`/health/detailed`) is documented only as authenticated ([API server §Authentication, §Skills and toolsets discovery](https://github.com/NousResearch/hermes-agent/blob/v2026.9.24/website/docs/user-guide/features/api-server.md); [dashboard §REST API](https://github.com/NousResearch/hermes-agent/blob/v2026.9.24/website/docs/user-guide/features/web-dashboard.md)). No documented scope narrows that key to read-only.
- **OMES already observes Hermes through narrow, read-only, fixed-argv reads** and never opens a Hermes private store: `hermes --version`, `hermes doctor`, `hermes gateway status`, `hermes profile list` ([`hermes_adapter.py:74`, `:87`, `:117`, `:146`](../../lib/omes/py/health/hermes_adapter.py)); `hermes config get <key> --json` with a closed non-secret key allowlist ([`hermes_config.py:60-70`](../../lib/omes/py/health/hermes_config.py), [`provenance/versions.py:75-79`](../../lib/omes/py/provenance/versions.py), [`acp_posture.py:100-101`](../../lib/omes/py/health/acp_posture.py), [`budget_posture.py:126-129`](../../lib/omes/py/health/budget_posture.py)); [docs/hermes-integration.md §17.1-17.3](../hermes-integration.md#171-delegation-limits-posture-and-the-config-read-path-issue-270). Results are labelled `configured`, never `effective`, and `unknown` is never healthy.
- **The typed operation boundary exists and is narrow.** `operation-request` carries nine allowlisted operations (`status`, `health_resources`, `preflight`, `start`, `stop`, `restart`, `update`, `backup`, `rollback`; [`operation-request.schema.json:47-57`](../../contracts/control-center/v1/operation-request.schema.json)). The runner maps only `preflight`, `status`, `health_resources`, `backup`, `restore` and `rollback` to a fixed argv; `install`, `configure`, `update`, `start`, `stop` and `restart` return no command today ([`runner.py:79-112`](../../lib/omes/py/jobs/runner.py)). **No allowlisted operation changes a Hermes model, skill, tool, memory, cron, channel, profile or limit setting.**
- **Existing read-only Control Center surfaces must be reused, not duplicated:** the orchestration observer contracts ([ADR-0028](0028-hermes-orchestration-visualization.md)), the AI-privacy posture and egress approvals ([`ai-privacy-posture-view.schema.json`](../../contracts/control-center/v1/ai-privacy-posture-view.schema.json), [`ai-egress-approval.request.schema.json`](../../contracts/control-center/v1/ai-egress-approval.request.schema.json)), jobs, health, audit and Mission Control ([ADR-0031](0031-mission-control-compositional-projection.md)).
- **Isolation evidence is incomplete.** [#276](https://github.com/ahliweb/omes/issues/276) delivered a read-only declared-versus-running compose isolation check ([docs/agent-deployment.md §9.7](../agent-deployment.md#97-declared-versus-running-isolation-drift-check-issue-276)); the per-destination egress allowlist, runtime egress probe, real rootless-daemon evidence and scheduled drift reporting are **Not implemented yet (tracked in #276)**. [#277](https://github.com/ahliweb/omes/issues/277) (Mission Control isolation metadata) is open. Budget enforcement is a contract plus a pure evaluator only; usage intake and AWCMS consumption are **Not implemented yet (tracked in #359)**. AWCMS verification of signed worker requests is **Not implemented yet (tracked in #362)**.
- **OMES does not mediate Hermes-native tool execution.** Users can reach Hermes through Hermes-owned channels, bypassing AWCMS and OMES ([AGENTS.md §2](../../AGENTS.md), [docs/architecture.md §18.2](../architecture.md#182-limitations--read-this-before-assuming-omes-mediates-agent-behavior)).

---

## Options considered

- **Option A — Per-tenant AI management write access now.** AWCMS tenants administer "their" Hermes profile through the Control Center. Rejected: the pinned documentation says a profile is not a sandbox, profiles share OAuth logins by default, the isolation evidence in #276 and #277 is incomplete, and AWCMS-side verification of worker requests (#362) is not implemented. "Tenant" would be a label in AWCMS with no enforcing boundary in the runtime.
- **Option B — Operator-only, capability-scoped, typed management with read-only evidence first (chosen).** Only the operator or owner can request host-level AI management actions, every action is a typed allowlisted job added contract-first, evidence is read-only and sourced, and per-tenant write waits for a named evidence gate (Decision rule 9).
- **Option C — Defer: no Control Center AI management; operators use Hermes interfaces directly.** Safe and cheap, but leaves the existing read-only projections without any path to safe emergency disable or tightening, and leaves the ownership question open for #344 and for downstream CRM issues.
- **Option D — OMES builds a management API or console over Hermes (proxy the dashboard REST, or wrap `hermes` with free-form arguments).** Rejected by ADR-0017, ADR-0032 and AGENTS.md §3: it would be a second runtime front-end, a credential holder and an arbitrary-argument execution path.

| Criterion | A — per-tenant now | **B — operator-only, typed, read-first (chosen)** | C — defer | D — OMES console or proxy |
|---|---|---|---|---|
| Security | Weak: no enforcing tenant boundary in the runtime | Strong: smallest principal set, typed jobs, no credential in the control plane | Strong | Weak: new holder of full-toolset credentials |
| Privacy | Weak: cross-tenant memory, session and credential exposure risk | Strong: sanitized, enumerated fields only | Strong | Weak: transcript and memory access |
| Performance | Neutral | Neutral (bounded CLI reads, cached evidence) | Neutral | Adds a resident service |
| Maintainability | Low: tracks tenant semantics Hermes does not have | High: one owner per capability, matrix bound to a pinned version | High | Low: tracks a second product surface |
| Scalability | Looks scalable but is unproven | Scales by instance isolation when the gate is met | Operator-only by default | Single-host console |
| Compatibility | Risk with Hermes profile and OAuth semantics | Version-gated rows, re-verified on baseline change | None | Breaks on every upstream UI change |
| Operational complexity | High: per-tenant approval and revocation flows | Low to medium: few typed jobs | Low | High |
| Long-term implications | Hard to retract after tenants hold write | Reversible: widening needs a new ADR and evidence | Defers rather than decides | Permanent second-runtime ownership |

---

## Decision

We adopt **Option B**. The following rules bind OMES contributors and the #344 implementation. They are proposed until the owner accepts this record at Gate 9.

### 1. Ownership: operator-only (owner decision, 2026-12-10)

Hermes AI-management actions exposed through the AWCMS Control Center are limited to the operator or owner at host level. No tenant role, tenant admin or end customer receives write access to any Hermes setting. Authorization is evaluated server-side by AWCMS against a host-level operator capability, never by a UI role switch; OMES re-validates the typed request on the host side (AGENTS.md §3, [ADR-0027](0027-control-center-pull-worker-transport.md)). Tenant-visible read projections of host-level agent inventory are default-deny and out of scope here; if ever offered they must be derived, tenant-scoped AWCMS records, never a passthrough of Hermes inventory.

### 2. Capability-scoped, typed, contract-first mutations only

Every mutation is a **typed, allowlisted OMES job** with a fixed argv, a closed key and value allowlist with numeric or enumerated bounds, no free text, no prompt, no shell, a tenant or resource scope where applicable, a correlation ID, an idempotency key, audit evidence, retry classification and read-back verification (AGENTS.md §3 and §5). A new operation is added to the safe-operation allowlist only by the contract-first process in AGENTS.md §5: change `contracts/control-center/v1/` here, update `operation-request.schema.json`, its fixtures and the upstream enum test together, and record the vendoring merge commit. **This ADR adds no operation.** A timeout or accepted request is not success; the job reconciles through the read-back before reporting `verified`.

### 3. Read-only evidence first, sourced, bounded and never invented

Evidence reaches the Control Center as an OMES-produced sanitized projection with, per field, the source command or contract, the Hermes version, `collected_at`, a freshness verdict and the scope label `configured` (never `effective`). Absent, unreadable, stale or degraded evidence is `unknown` or `stale`, never healthy; missing usage or cost is `unknown`, never zero. The control plane renders `not reported` for anything the supported interface does not expose rather than invented telemetry ([#343](https://github.com/ahliweb/omes/issues/343) baseline).

### 4. Supported interfaces only; no Hermes credential in the control plane

OMES reads and writes Hermes only through the supported Hermes CLI, run as the target runtime's OS user with fixed argv, no `--raw`, no shell, a bounded timeout and no read of `config.yaml`, `.env`, `state.db`, `messages.db`, `kanban.db`, `auth.json` or `.hermes/`. OMES and the Control Center **do not call the Hermes web-dashboard REST API or the API server**, and no `API_SERVER_KEY`, dashboard credential, provider key, OAuth token or channel token is placed in a job payload, an AWCMS record, a projection or a log. Reason: the documented keys and sessions behind those interfaces carry full-toolset or configuration-write authority and Hermes documents no read-only scope (UNVERIFIED for the installed version). If Hermes later documents a read-only scope, that is a revisit trigger, not a pre-approved path.

### 5. Hermes-native management stays Hermes-native; no second runtime

Operators keep using Hermes interfaces for anything not delegated to a typed job. OMES adds **no** second runtime, model router, approval engine, credential store, scheduler, memory store, ACP component, agent console or "run any prompt" route (AGENTS.md §2, ADR-0017, ADR-0032, registry rules R1, R4, R9). AWCMS approvals decide whether a typed OMES job may run; they are not Hermes's per-run approval (`/approval`), they never resolve Hermes approval prompts, and OMES never claims to intercept Hermes-native tool calls.

### 6. AI and model egress stays under ADR-0029

Any future job that changes a model, provider, fallback or delegation pin passes the existing egress evaluator (`lib/omes/py/privacy/egress_policy.py`, the 20 pinned `AI_EGRESS_*` reason codes) before it is dispatched, may not enable a cloud destination for RESTRICTED or unknown-class data, and carries no credential: provider credentials are entered by the operator out of band at the host, referenced only by `secret_reference` ([#354](https://github.com/ahliweb/omes/issues/354)). No second LLM router is added.

### 7. Data minimization: sanitized, enumerated, untrusted-text-safe

A management projection may carry only enumerated, bounded fields. It must never carry raw prompts, transcripts, chain-of-thought, memory content, skill bodies, cron prompts, MCP commands or environment, hook commands, provider secrets, log lines or arbitrary CLI strings. Hermes-originated free text (skill names and descriptions, cron job names, profile descriptions, session titles, MCP tool descriptions) is **untrusted data**: length-bounded, escaped for the sink, never rendered as HTML or markdown with links, never used as an instruction and never fed to a model that can propose a management action.

### 8. Tightening-first sequencing

The first mutation tranche, when #344 is allowed to implement any, is limited to **monotone-restrictive** actions (for example the global emergency stop `hermes pause`, lowering a limit, adding a toolset to `agent.disabled_toolsets`, revoking a pairing). Any action that **widens** authority, spend or exposure (enabling a toolset, raising a limit, changing a provider or model, approving a pairing, loosening `approvals.*`, installing a skill, plugin, hook or MCP server, creating or editing a profile or cron prompt) is `approval-required` or `not-available` per the matrix and is not in the first tranche. Emergency stop must be reconciled: `hermes pause` does not kill in-flight runs and manual cron runs still execute while paused ([cron §"Pausing everything"](https://github.com/NousResearch/hermes-agent/blob/v2026.9.24/website/docs/user-guide/features/cron.md)), and no read-back command for the paused state is documented (UNVERIFIED), so success is `unknown` until a verified read-back exists.

### 9. Named evidence gate for any per-tenant write (Gate TI-1)

Per-tenant write access to any Hermes setting may be proposed, by a **new ADR superseding rule 1**, only when **all** of the following exist as dated evidence on a disposable or production-like host. Until then, per-tenant write is not available, and a profile is never counted as isolation.

| ID | Required evidence | Source and status today |
|---|---|---|
| TI-1a | Each tenant runs in its own runtime instance with a distinct non-root OS identity, its own `HERMES_HOME` and its own gateway unit, not only a Hermes profile | Profiles are not a sandbox (pinned profiles page). Declared-versus-running isolation drift is clean for the compose backend ([#276](https://github.com/ahliweb/omes/issues/276), implemented read-only). Real rootless-daemon evidence, runtime egress probe and per-destination allowlist: **Not implemented yet (tracked in #276)** |
| TI-1b | Host resource isolation per tenant instance: enforced memory, CPU and task limits, and a per-tenant budget with an enforcing authority and a real usage source | Limit evidence exists as read-only posture (docs/hermes-integration.md §17.3); budget contract exists; usage intake, AWCMS consumption and scoped emergency stop: **Not implemented yet (tracked in #359)** |
| TI-1c | Credential isolation: per-tenant provider credentials by `secret_reference`, no shared OAuth login across tenant instances, a distinct API credential per instance, none reachable from AWCMS | Shared OAuth login across profiles is the documented default (pinned profiles page); `secret_reference` resolution exists for the inference probe only ([#354](https://github.com/ahliweb/omes/issues/354)); the rest is **Not implemented yet (tracked in #344)** |
| TI-1d | Durable, AWCMS-owned tenant-to-instance binding, verified host-side by worker identity, with AWCMS verification of signed requests and replay rejection | **Not implemented yet (tracked in #362)** for verification; binding **Not implemented yet (tracked in #344)** |
| TI-1e | Tenant-scoped isolation and correlation metadata in the Mission Control and observer projections, so an auditor can see which instance and tenant each action touched | **Not implemented yet (tracked in #277** and [#356](https://github.com/ahliweb/omes/issues/356)**)** |
| TI-1f | Cross-tenant negative tests passing: IDOR, CSRF and replay denials in the Control Center (the #344 acceptance set) and a disposable-host test in which tenant A's job, credential, session key or skill cannot read or change tenant B's seeded canary | **Not implemented yet (tracked in #344)** |
| TI-1g | Owner acceptance of the superseding ADR at Gate 9, after a human review of the evidence | Owner action; never recorded by an agent |

### 10. Version gate

The capability matrix is bound to the pinned Hermes baseline. A row may be used by #344 only at the version it was verified for; a baseline change in `lib/omes/versions.sh` requires re-verifying the affected rows before they stay usable. Behavior seen only on upstream `main` is never baseline (registry rule: `main`-only features cannot be `released_supported`). Documentation-derived rows are not live-verified; a row marked UNVERIFIED cannot back an implementation until verified on a disposable host.

### 11. Capability registry

One entry is added, `awcms.ai_management.projection` (authority `awcms`, plane `business_control`, execution semantics `external_authority`, status `staged`, `omes_module` null, `adr_reference` `ADR-0038`), recording that the review screens, operator authorization and approvals are AWCMS's, canonically implemented in `ahliweb/awcms` ([#344](https://github.com/ahliweb/omes/issues/344)). Hermes capabilities stay under the existing `hermes.agent.*` entries (`delegated_upstream`); no OMES-authority entry is added for model routing, memory, sessions, delegation or ACP (R9).

---

## Threat model delta

Rows `AM-01` to `AM-14` extend the threat model for this boundary. The pointer row for `docs/threat-model.md` is proposed separately; this ADR does not edit that file. STRIDE: S spoofing, T tampering, R repudiation, I information disclosure, D denial of service, E elevation of privilege. Mitigation status is **Proposed** for every row unless a repository file is cited as existing.

| ID | Threat | STRIDE | Required control | Evidence or status |
|---|---|---|---|---|
| AM-01 | **Tenant crossover.** A tenant admin reads or changes another tenant's agent, profile, skill, memory or session because AWCMS tenant scope has no matching runtime boundary | I, T, E | Rule 1 (operator-only); rule 9 (Gate TI-1); never treat a Hermes profile as a tenant; tenant scope on every record and a host-side binding check | Profiles are not a sandbox (pinned profiles page). Gate not met: **Not implemented yet (tracked in #344, #276, #277)** |
| AM-02 | **Confused deputy through the Control Center.** The operator-privileged channel executes an action requested by or on behalf of a lower-privileged user, replayed, forged cross-site, or substituted by object ID (IDOR) | S, E, R | Server-side operator-capability check on each request; actor bound to the verified principal; request digest, expiry and idempotency key; CSRF and replay rejection; per-tenant IDOR negative tests; OMES host-side re-validation of the typed request | Signed worker requests exist on the OMES side; AWCMS verification **Not implemented yet (tracked in #362)**. IDOR, CSRF and replay tests **Not implemented yet (tracked in #344)** |
| AM-03 | **Prompt injection into management actions.** Text in a skill description, cron name or prompt, session title, memory entry, MCP tool description or retrieved page steers a model or an operator into a widening action | T, E | Rule 7 (Hermes text is untrusted data, bounded and escaped); no model-proposed management action; actions are typed with closed enumerations and no prompt field; widening actions need human approval on a typed summary the model did not write; no arbitrary skill upload | The pinned memory page documents an injection scan on memory writes and the MCP page documents stripping of invisible tag characters; neither is a defense for this boundary ([browser-transfer-compatibility-matrix.md §4](../browser-transfer-compatibility-matrix.md)). Controls **Not implemented yet (tracked in #344)** |
| AM-04 | **Credential exposure.** A provider key, `API_SERVER_KEY`, dashboard credential, OAuth token, channel token or `config get --raw` value reaches AWCMS, a job payload, a projection, a log or a backup | I | Rule 4 (no Hermes credential in the control plane; no dashboard or API-server calls); no `--raw`; closed non-secret key allowlist with a name-based refusal; `secret_reference` only; redaction at the projection boundary; secret-name scan in tests | Allowlist and refusal exist ([`hermes_config.py:60-70`](../../lib/omes/py/health/hermes_config.py)); `config get` masks credential-shaped values without `--raw` (pinned CLI reference). AWCMS-side payload scan **Not implemented yet (tracked in #344)** |
| AM-05 | **Privilege escalation through profile edits.** Creating, cloning or editing a profile, its `SOUL.md`, toolsets, MCP servers, hooks, plugins, cron prompts, `terminal.cwd` or `approvals.*` grants an agent more authority than its operator intended; installing a profile distribution from a git URL imports all of these at once | E, T | Matrix: create, edit, delete, install and import of profiles are `not-available`; widening toolsets or approvals is `approval-required` and outside the first tranche; tighten-only first tranche (rule 8); no `--yolo` or `approvals.mode: off` change | `profile install`, SOUL, config and cron are documented to carry these elements (pinned CLI reference and profiles page). Controls **Not implemented yet (tracked in #344)** |
| AM-06 | **Stale or invented evidence.** An old cached read, a missing key or a failed command is shown as healthy, or a missing usage figure is shown as zero | T, R | Rule 3 (per-field source, version, `collected_at`, freshness; `unknown` is never healthy; missing usage is `unknown`); the scope label `configured`; a status verdict derived only from fresh evidence | Pattern implemented for delegation, ACP and budget posture (docs/hermes-integration.md §17); projection schema and freshness rules **Not implemented yet (tracked in #344)** |
| AM-07 | **Shared OAuth login across instances.** Because profiles read one root login, a refresh in one instance revokes or exposes the login for the others | I, D | TI-1c; per-instance credentials; `hermes auth` and `hermes secrets` are never driven from the control plane | Documented in the pinned profiles page. Gate not met |
| AM-08 | **Dashboard or API server reachable beyond loopback.** The Hermes web dashboard (default port 9119) or API server (default port 8642) is bound publicly or proxied by the Control Center, exposing configuration, `.env` and session content or a terminal-capable key | I, E | Rule 4; the existing exposure audit flags non-loopback listeners; no OMES or AWCMS reverse proxy to either interface | Exposure audit exists ([`exposure.py`](../../lib/omes/py/health/exposure.py), `omes audit exposure`, [docs/hermes-integration.md §18](../hermes-integration.md#18-exposure-audit-issue-80)); it maps listeners by process name (`hermes`) and by port only for Ollama, so whether it distinguishes the dashboard or API-server listener from the gateway is **UNVERIFIED** |
| AM-09 | **Arbitrary instruction through cron.** `hermes cron create` and the dashboard carry a free-text prompt, skills and a delivery target; accepting them from a browser is remote instruction of a tool-capable agent | E, T | Matrix: cron create, edit and run are `not-available` for the Control Center; pause and resume may become typed jobs keyed by an opaque job ID, never by free text; names are ambiguous in Hermes and must not be used as keys | Documented in the pinned cron page (name lookup is ambiguous; prompts and delivery targets are free text) |
| AM-10 | **Skill, plugin, hook and MCP supply chain.** Installing a skill by URL, a plugin from a git URL, a hook script or an MCP stdio command runs unreviewed third-party content in the agent's authority | T, E | Matrix: all four are `not-available` from the Control Center; Hermes-native review (scan verdicts, pinned commits, consent) stays an operator action at the host | Documented in the pinned CLI reference (`--force`, direct URL installs, raw-URL plugin sources flagged "custom (unreviewed)") |
| AM-11 | **False emergency-stop success.** `hermes pause` is reported as a full stop while in-flight runs, manual cron runs, direct channels and an attached ACP client keep working | R, D | Rule 8: verified read-back before `verified`; wording "no new scheduled work" never "agent stopped"; stop of in-flight work is a separate, unverified capability | Documented limits in the pinned cron page. Paused-state read-back: UNVERIFIED |
| AM-12 | **Spend and cost runaway.** A widened delegation limit, a provider change or a cron loop burns spend that no OMES component can meter | D | AWCMS budget policy and Hermes or provider enforcement (ADR-0032 rule 8, #359); OMES never claims a spend ceiling; limit changes are approval-required | No Hermes key defines a spend ceiling (docs/hermes-integration.md §17.3); enforcement integration **Not implemented yet (tracked in #359)** |
| AM-13 | **Egress through a provider or model change.** Switching provider, adding a fallback or pinning `delegation.provider` silently routes RESTRICTED data to a cloud destination | I | Rule 6; egress evaluator before dispatch; a change job never carries a credential; AI-privacy posture projection reflects the result | `omes health ai-privacy` and the egress evaluator exist (ADR-0029); a gated change job is **Not implemented yet (tracked in #344)** |
| AM-14 | **Audit gap by direct Hermes channels.** An operator or user changes Hermes settings or invokes tools directly in Hermes, so AWCMS and OMES audit evidence is incomplete | R | Documented limit, not a control: state it in the UI; reconcile observed configuration against the last typed job result and show drift as `unknown` or `drift`, never as `ok` | AGENTS.md §2 and docs/architecture.md §18.2 state the limit; drift display **Not implemented yet (tracked in #344)** |

---

## Testable requirements

Each requirement maps to a control and an owner. All are **Not implemented yet** except where a cell says otherwise. A requirement becomes `verified` only when its named negative test exists and passes.

| ID | Requirement (allowed or denied operation) | Verification | Owner |
|---|---|---|---|
| AIM-01 | A tenant-role principal cannot invoke any AI-management action; only a host-level operator capability can, enforced server-side | Per-tenant IDOR and role-switch negative tests in AWCMS | #344 (upstream `ahliweb/awcms`) |
| AIM-02 | This change adds no operation to `operation-request` and edits no schema or hand-written fixture under `contracts/` | `scripts/check-contracts.py` and `scripts/check-architecture.py` pass unchanged (guards C1 and C2) | #343 (this change) |
| AIM-03 | Every future mutation is a typed job with a closed argv, closed key and value allowlist, bounds, correlation ID, idempotency key and read-back verification, with no free-text, prompt or command field | Schema fixtures with a free-text and a prompt field must fail; fake-Hermes shim tests | #344 |
| AIM-04 | A projection field with absent, unreadable, stale or degraded evidence renders `unknown` or `stale`; missing usage is `unknown`, never zero | Fixture-driven UI and read-API tests | #344 |
| AIM-05 | No `API_SERVER_KEY`, dashboard credential, provider key, OAuth token or channel token appears in any job payload, AWCMS record, projection, log or export | Secret-name and canary scan across payloads and logs | #344 |
| AIM-06 | OMES and the Control Center never call the Hermes dashboard REST API or API server | Static check that no such client exists; exposure audit stays green | #344 |
| AIM-07 | Hermes-originated free text is bounded, escaped and never rendered as markup or fed to a management-proposing model | XSS and injection fixtures (skill description, cron name, session title) | #344 |
| AIM-08 | Widening actions (provider, model, toolset enable, limit raise, pairing approve, approvals loosen, skill, plugin, hook, MCP install, profile or cron edit) are rejected by the typed contract or require explicit owner approval, and are absent from the first tranche | Contract fixtures; approval-path tests | #344 |
| AIM-09 | Emergency stop is reported `verified` only after a read-back that shows the paused state; until a documented read-back exists the result is `unknown` | Fake-Hermes shim plus a disposable-host check at the pinned version | #344 |
| AIM-10 | A change to `HERMES_BASELINE_VERSION` fails a check until the affected matrix rows are re-verified or marked UNVERIFIED | Drift check against the matrix version header | #344 (extends the upstream-drift automation, [ADR-0026](0026-upstream-drift-automation.md)) |
| AIM-11 | No per-tenant write path exists until Gate TI-1 (a to g) is evidenced and a superseding ADR is accepted | Review gate; absence of any tenant-role write route | #344, owner |
| AIM-12 | A provider, model or fallback change job passes the egress evaluator and carries no credential | Reason-code set unchanged; payload scan | #344 |

---

## Conflict check (ADR-0013, ADR-0017, ADR-0028, ADR-0029, ADR-0032, ADR-0037, #247)

| Reviewed decision | Result | Evidence |
|---|---|---|
| ADR-0017 `DELEGATE -> PORT -> ADAPT -> DEFER -> REJECT` | No conflict. Every Hermes-native management capability is `DELEGATE`; OMES contributes typed host jobs and read-only evidence only; business authorization stays with AWCMS | Rules 2, 4, 5, 11 |
| ADR-0013 and ADR-0032 (no second runtime, router, scheduler, ACP or approval engine) | No conflict. Rule 5 restates them; the first tranche contains no scheduler, router or console | Rules 5, 8 |
| ADR-0028 (read-only orchestration projection) and ADR-0031 (Mission Control is not an authority) | No conflict. This ADR reuses both and adds no scene kind, state, relation or action | Rule 3 |
| ADR-0029 (AI data boundary, no second router) | No conflict. Rule 6 keeps the evaluator and the 20 reason codes and adds none | Rule 6, AIM-12 |
| ADR-0027 and #362 | In tension, not conflict: signed requests are the transport, but AWCMS verification is not implemented, so remote mutation stays blocked (a typed job also needs a mapped argv, which does not exist for any Hermes setting today) | Context; TI-1d |
| ADR-0037 | No conflict. The security analyst remains a Hermes profile under ADR-0037; the rules here govern who may change any Hermes profile setting through the Control Center | Rules 1, 8 |
| #247 invariants R1 to R9, C1, C2 | No conflict. The new entry is `awcms`, `business_control`, `staged`, with no OMES model-routing, memory, session or delegation claim | Rule 11 |
| AGENTS.md §3 and §5 | No conflict. No arbitrary shell, no self-escalation, no secret in any path, contract-first | Rules 2, 4 |

**Duplicate-owner check.** One owner per capability: runtime behavior (Hermes), host jobs and read-only evidence (OMES), operator authorization, approvals, review screens and tenant records (AWCMS), egress policy (`omes.privacy.egress_policy`, unchanged), budget policy (AWCMS, [#359](https://github.com/ahliweb/omes/issues/359)). CRM use-case automation (downstream `awcms-one` issue 459) is a consumer with typed sanitized CRM context and deterministic AWCMS approval and send; it is not host-management authority.

---

## Consequences

### Positive

- The ownership question that blocked #344 is answered conservatively and reversibly: nothing is built that assumes a tenant boundary the runtime does not have.
- #344 gets a version-gated matrix of what Hermes supports, what OMES can already read, and what must stay out, so it cannot invent a Hermes operation.
- The first tranche is small, restrictive and reconcilable; widening has a concrete evidence gate.

### Negative / cost

- Tenants get no self-service control over agent behavior; an operator mediates every change.
- Several useful read paths stay closed (usage, cost, sessions, memory, logs) because the supported interfaces expose them only through credentials or private stores. Operators read them in Hermes directly.
- Most matrix rows are documentation-derived and UNVERIFIED until a disposable host run; #344 is blocked on that evidence for those rows.

### Residual risk

- Hermes-native channels bypass OMES and AWCMS; evidence of agent activity is incomplete by design (AM-14).
- Documentation at a tag can differ from installed behavior (an installed `v2026.9.24` was not exercised for this record).
- Operator-only access concentrates authority in the operator role; its authentication and approval strength are AWCMS's and are not assessed here.

---

## Open decisions for the owner

1. **O-1 (Gate 9).** Accept, amend or reject this ADR. Until accepted, #344 must treat the rules as proposed and must not implement any mutation.
2. **O-2.** Whether the first tranche is limited to read-only projection (recommended, nothing to approve beyond rules 1 to 4) or may include the tighten-only emergency-stop job once its read-back is verified (rule 8).
3. **O-3.** Whether any tenant-visible read-only projection of AI posture is wanted before Gate TI-1 (default: none beyond the existing AI-privacy posture and approval views).
4. **O-4.** Which disposable host and Hermes install will run the live verification of UNVERIFIED matrix rows, and who signs the evidence.

---

## Revisit triggers

Revisit this ADR when: Gate TI-1 evidence exists (#276, #277, #356, #359 and #362 closed with end-to-end evidence); Hermes documents a read-only credential scope for its API server or dashboard, or a JSON output for the skills, cron, sessions or status listings; the pinned Hermes baseline changes; Hermes adds a native tenant or multi-user isolation model that is documented as a security boundary; a tenant-visible agent control is requested by product; a matrix row verified live disagrees with the documentation; or the owner changes the ownership rule.
