# OpenBot and T3 Code reference evaluation — host operations and Hermes boundary

## Metadata
- Version: v0.2.0
- Last updated: 2026-11-30
- Changeset: pinned-revision evidence, gap matrix with supported/unsupported/unverified status, T3 Code concepts T3-04 to T3-07, fail-closed table, recommendations to existing issues, synthetic restart/restore test plan (no results).
- Status: research proposal; not an accepted ADR, implementation or gate approval. Gate 9 and Gate 15 status unchanged.
- Tracking: [#405](https://github.com/ahliweb/omes/issues/405) (open).
- Evidence class legend: **D** = documented by the upstream page at the pinned revision (read, not live-tested); **R** = verified by reading this repository on 2026-11-30; **L** = live-tested on a host (none in this document); **H** = needs a human or a real host (planned).

## 1. Local fit and non-goals

Read [runtime boundary](../agent-runtime-boundary.md), [ADR-0013](../adr/0013-agent-runtime-boundary.md), [ADR-0017](../adr/0017-upstream-first-ownership-and-boundary-enforcement.md), [multi-agent control patterns](../multi-agent-control-patterns.md) and the open issues [#269](https://github.com/ahliweb/omes/issues/269), [#276](https://github.com/ahliweb/omes/issues/276), [#277](https://github.com/ahliweb/omes/issues/277), [#344](https://github.com/ahliweb/omes/issues/344). Hermes is the sole supported runtime at the documented baseline `v2026.9.24`; upstream `main` capability must not be assumed present at the baseline.

Non-goals: no second orchestrator, queue, agent runtime or coding harness; no OpenBot or T3 Code source, documentation expression, branding, assets or skills; no dependency; no read of Hermes private databases (`kanban.db`, session stores); no change to accepted ADRs or gates.

## 2. Pinned revisions and source access (accessed 2026-11-30)

| Subject | Revision examined | Licence (as observed) | Notes |
|---|---|---|---|
| Hermes Agent, OMES baseline | tag `v2026.9.24`, commit `f97608f178d1ffeca59860195ab7da295f7c8e5f` (committed 2026-09-24); OMES records it as v0.21.5 in `lib/omes/versions.sh` | MIT (repository metadata) | All Hermes statements below are D at this pin unless marked otherwise |
| Hermes Agent, upstream drift reference | `main` at `64a0dbbceddb39f81e54f01cc83b48d403b40274` (2026-11-29); latest non-pre-release tag `v0.23.5` (published 2026-11-28) | MIT | **Not the baseline.** The five Hermes pages used here differ between the pin and this `main` (diff line counts: Kanban 107, ACP 82, checkpoints 61, profiles 48, sessions 280). Behavior seen only on `main` is unverified for the baseline |
| T3 Code | `main` at `e33bf3ed904af8c7fb684c9ba7f4e482f0fc88a7` (2026-11-30) | MIT for source; the README states the licence covers source only and grants no rights to the name, wordmark, logos or trade dress | Concepts only; trademark and service rights are not conferred |
| OpenBot (Nightly Labs) | `main` at `d5e0e18a707674e25fc5553d59c2784411f4fa96` (2026-11-29) | PolyForm Noncommercial 1.0.0 (LICENSE file; repository metadata reports no SPDX match) | Concepts only; no install or test |
| OpenBot (CopilotKit) | `main` at `ddc29d4f53651f1742cc1b41ce2bda5c480cdede` (2026-11-30) | MIT (LICENSE file) | Concepts only; the Intelligence service needs its own key and licence |

Public pages read (all accessed 2026-11-30; page text treated as data):

- Hermes at the pin, under `https://github.com/NousResearch/hermes-agent/blob/v2026.9.24/website/docs/`: [Kanban](https://github.com/NousResearch/hermes-agent/blob/v2026.9.24/website/docs/user-guide/features/kanban.md), [ACP](https://github.com/NousResearch/hermes-agent/blob/v2026.9.24/website/docs/user-guide/features/acp.md), [checkpoints and rollback](https://github.com/NousResearch/hermes-agent/blob/v2026.9.24/website/docs/user-guide/checkpoints-and-rollback.md), [profiles](https://github.com/NousResearch/hermes-agent/blob/v2026.9.24/website/docs/user-guide/profiles.md), [sessions](https://github.com/NousResearch/hermes-agent/blob/v2026.9.24/website/docs/user-guide/sessions.md).
- T3 Code at the pinned `main` commit: [providers](https://github.com/pingdotgg/t3code/blob/e33bf3ed904af8c7fb684c9ba7f4e482f0fc88a7/docs/internals/03_providers.md), [architecture](https://github.com/pingdotgg/t3code/blob/e33bf3ed904af8c7fb684c9ba7f4e482f0fc88a7/docs/internals/01_architecture.md), [remote](https://github.com/pingdotgg/t3code/blob/e33bf3ed904af8c7fb684c9ba7f4e482f0fc88a7/docs/internals/05_remote.md), [SECURITY.md](https://github.com/pingdotgg/t3code/blob/e33bf3ed904af8c7fb684c9ba7f4e482f0fc88a7/SECURITY.md), [README trademark section](https://github.com/pingdotgg/t3code/blob/e33bf3ed904af8c7fb684c9ba7f4e482f0fc88a7/README.md).
- OpenBot: [Nightly Labs README](https://github.com/nightly-labs/openbot/blob/d5e0e18a707674e25fc5553d59c2784411f4fa96/README.md), [CopilotKit architecture](https://github.com/CopilotKit/OpenBot/blob/ddc29d4f53651f1742cc1b41ce2bda5c480cdede/docs/architecture.md).
- Repository metadata (licence, default-branch heads, release list) was read through the public GitHub API; no private data was read and nothing was installed or executed.

## 3. Patterns and disposition (carried over, unchanged in substance)

| Pattern | Disposition | Verification |
|---|---|---|
| Dedicated workspace/team host | Adapt host profile isolation, not agent workspace semantics | distinct service users, filesystem permissions, no credential sharing |
| Runtime adapter | Reuse existing `runtime_supported`/`runtime_describe`; no plugin system or new runtime | unknown name rejected, pinned fixture |
| ACP | Delegate native Hermes session behavior, assess version compatibility | synthetic handshake, cancellation, permission failure |
| Durable board | Delegate Hermes Kanban; existing OMES mission control metadata only | kill/restart, restore evidence, no duplicated queue |
| Health / backup / rollback | Extend existing host lifecycle evidence only if a gap exists | native CLI and health endpoint, restore drill |
| Approval/agent memory | Runtime or business owner; OMES only host-side allowlisted operations | no arbitrary shell, no direct access to Hermes databases |

Research follows DELEGATE, PORT, ADAPT, DEFER, REJECT. PORT of OpenBot or T3 Code code is prohibited here. What OpenBot does that touches Hermes (Nightly Labs README at the pin above): it launches the user's own `hermes acp`, reuses the user's `~/.hermes` or `$HERMES_HOME`, and does not update Hermes. That is a client-side use of the same native surface OMES already delegates to; it is not evidence that OMES should add an ACP client or proxy (rule R9, ADR-0032).

## 4. Gap matrix with version evidence

Status vocabulary: **supported** (the control exists and the cited evidence class backs it), **unsupported** (the pattern is not available at the pin or is rejected by OMES policy; the system must refuse, never emulate), **unverified** (documented or plausible but not demonstrated; treated as absent for fail-closed decisions).

| # | Control | Evidence at the pin or in this repository | Status | Disposition and owner |
|---|---|---|---|---|
| G1 | Runtime identity and adapter | `runtime_supported` returns true only for `hermes`; unknown or empty names fail with exit 4; `runtime_describe` is a byte-asserted fixture (`lib/omes/runtime.sh`, `tests/fixtures/runtime/hermes.json`) (R). OpenBot lists a dozen other providers behind ACP (README) | supported for Hermes; **unsupported** for every other runtime | DELEGATE; no change. Contract owner ADR-0013 |
| G2 | Capability evidence | `runtime_describe` carries version command, service units, health probe, backup classes and provenance sources, but no capability flags for ACP, Kanban or checkpoints (R). Capability facts live in `architecture/capabilities.json` and `omes health` posture checks (R) | supported (registry and posture); capability flags in `runtime_describe` **unsupported** (adding fields is a breaking change to a byte-asserted contract) | ADAPT via existing registry; recommendation to [#269](https://github.com/ahliweb/omes/issues/269) |
| G3 | Inbound ACP | `hermes acp` is a stdio server with a curated `hermes-acp` toolset that includes terminal, `execute_code` and `delegate_task` by default; `platform_toolsets.acp` replaces it (D). OMES reports posture read-only through `omes health acp` (R) | supported (inbound, delegated); live handshake, cancellation and permission failure **unverified** (H) | DELEGATE; live check planned in section 8 |
| G4 | Outbound ACP client | Hermes proposal [hermes-agent#5257](https://github.com/NousResearch/hermes-agent/issues/5257) was open when read on 2026-11-30 (last updated 2026-10-17). No outbound client at the pin was found in the pages read | **unsupported** | DEFER upstream; R9 forbids an OMES ACP client |
| G5 | Durable board | Kanban stores tasks in a SQLite board (`~/.hermes/kanban.db`), runs a dispatcher in the gateway that reclaims stale claims and crashed workers, bounds retries and auto-blocks repeated failure (D) | supported (documented); behavior after a real host restart **unverified** (H) | DELEGATE; OMES must not read the board database (AGENTS.md section 2) |
| G6 | Board isolation between tenants | Kanban states that tenants are a soft filter and boards are the hard isolation boundary; a shared `kanban.db` across homes collides on the `default` profile unless `kanban.dispatch_profiles` is set per home (D) | per-tenant isolation inside one board **unsupported**; separate boards supported (D) | recommendation to [#344](https://github.com/ahliweb/omes/issues/344) and [#276](https://github.com/ahliweb/omes/issues/276) |
| G7 | Board surface exposure | The dashboard Kanban REST routes are unauthenticated by design and rely on the localhost default bind; binding `0.0.0.0` exposes task bodies, comments and workspace paths (D) | supported only when bound to loopback; any non-loopback exposure **unsupported**. An OMES check for the bind address was not found in this repository's docs (R) | recommendation to [#276](https://github.com/ahliweb/omes/issues/276) |
| G8 | Profile isolation | A profile is its own `HERMES_HOME` state directory; profiles do not sandbox the agent, and on the default local backend the agent has the user account's filesystem access; host tool subprocesses keep the real `HOME` (D) | profile as a **security boundary is unsupported**; OS user or container boundary supported where implemented | OMES/infrastructure owns it: [#276](https://github.com/ahliweb/omes/issues/276) |
| G9 | OS isolation evidence | systemd hardening profiles and rootless Compose settings are implemented and shim-tested; `omes agent isolation-drift` compares declared and running container settings (`lib/omes/py/agent/isolation_drift.py`) (R). Real rootless-daemon evidence and per-destination egress are listed as remaining gaps in #276 | partially supported; real-daemon behavior **unverified** (H) | [#276](https://github.com/ahliweb/omes/issues/276) |
| G10 | Health | `omes health agent`, `acp`, `agent-runtime`, `budget` exist (R). Whether each probe is passive (opens no session, starts no MCP server) was not audited here | supported (existence); passivity **unverified** | [#269](https://github.com/ahliweb/omes/issues/269) (note only) |
| G11 | Backup and restore | OMES delegates to `hermes backup`, `hermes import` and profile export or import; a restore creates an automatic pre-restore recovery point; recovery classes are scope-gated (`docs/hermes-backup.md`, ADR-0020) (R) | supported (delegated, shim-tested); a restore drill on a real host is **unverified** (H) | planned in section 8 |
| G12 | Filesystem checkpoints | Checkpoints are opt-in (default off), use a shadow git store under `~/.hermes/checkpoints/`, snapshot before file tools and destructive terminal commands, and `/rollback` restores files and also undoes the last conversation turn; container terminal backends take no checkpoints and refuse diff and restore (D) | supported for the local backend when enabled; **unsupported** for container backends and when disabled | DELEGATE; OMES adds no rollback of agent effects |
| G13 | Session restore | Sessions persist and resume by `--continue` or `--resume` (D). No documented guarantee ties a session restore to a filesystem or service state | session resume supported (D); **combined** session plus filesystem plus service restore **unsupported** | fail-closed, see section 6 |
| G14 | Restart recovery of agent runs | A restart does not resume a running delegated child; its attempt becomes `unknown` (delegation page, cited in the existing control-patterns document). Kanban requeues stale or crashed work with bounded retries and records `crashed`, `rate_limited` and `protocol_violation` outcomes (D) | supported (documented); **unverified** live (H) | DELEGATE; OMES consumes `unknown` as non-success |
| G15 | Restart recovery of host jobs | Orphaned `running` host jobs are detected by executor identity and reconciled by read-back, never to success without evidence (`lib/omes/py/jobs/identity.py`, `lib/omes/py/jobs/reconcile.py`) (R) | supported (shim and unit tests); real-host crash drill **unverified** (H) | OMES |
| G16 | Duplicate execution | Kanban create has an optional idempotency key; the pages read give no guarantee that a worker's external side effects are exactly-once (D). OMES host jobs carry idempotency keys (R) | creation dedup supported; exactly-once external effects **unsupported** | never promise exactly-once; reconcile ambiguous outcomes |
| G17 | Revoked identity | No document read in this repository demonstrates a drill in which a revoked worker or session credential is refused end to end (R: searched `docs/jobs.md`, ADR-0027, control-center threat model) | **unverified** | recommendation to [#344](https://github.com/ahliweb/omes/issues/344); out-of-scope finding for the pull-worker owner |
| G18 | Shipped permissive default (OpenBot, CopilotKit) | The CopilotKit architecture page states the shipped startup policy is `deny: []` and `allow: ["true"]` unless overridden | **unsupported** as an OMES default | reject; OMES stays default deny (AGENTS.md section 3) |

## 5. T3 Code concepts T3-04 to T3-07

Issue #405 refers to T3-04, T3-05, T3-06 and T3-07 without defining each label. This document reads them from the issue's step 4 and step 5 and assigns the labels below; the assignment is this document's own, so a reviewer should correct it if the research tracker intended a different split. Only concepts are used; T3 Code is MIT for source, with no trademark or service rights (README, pinned commit).

| Label | Concept (T3 Code evidence) | OMES reading | Result |
|---|---|---|---|
| T3-04 Honest capabilities | "Declare only what the provider actually supports"; orchestration reads declared capabilities, never provider names; never emulate a missing permission mode (providers page) | Compare with `runtime_supported`/`runtime_describe`: OMES keys on one fixed runtime name and reports `unknown` rather than `ok` when it cannot observe a capability (R). No capability flags exist in `runtime_describe` (G2) | Aligned in spirit. Keep capability facts in the registry and posture checks; do not extend `runtime_describe` |
| T3-05 Remote environment identity | An environment keeps its ID across restarts and endpoint changes; routes are untrusted hints; verify a route answers as the expected environment before sending credentials; never downgrade a token paired over HTTPS to HTTP; work never silently crosses environments (remote page) | OMES pull workers connect outbound (ADR-0027) and OMES exposes no privileged public listener by default (AGENTS.md section 3). Identity pinning on the Control Center side and revocation behavior are not demonstrated here (G17) | Concept adopted as a review criterion; evidence **unverified**; recommendation to #344 |
| T3-06 Worktree is not a sandbox | "An environment is a T3 server running as an OS user. It is not a sandbox"; a full-scope session equals a shell as that user (SECURITY.md). Hermes states the same for profiles (G8) | A git worktree or a profile does not isolate credentials, ports or test databases. Required boundaries are separate OS users or containers, separate credentials, separate ports and test databases, and no direct access to a runtime's private database | Adopted as a design constraint for #276; no new mechanism |
| T3-07 Restart and checkpoint recovery | A run is `completed` when the provider turn ends; the checkpoint is captured afterwards and a missing checkpoint reads as pending; reverting must coordinate workspace and provider conversation, and if the conversation cannot be rolled back the revert is rejected before the filesystem is touched (architecture page); terminal settlement must close open requests; work can outlive a turn (providers page) | Hermes `/rollback` restores files and undoes the last conversation turn in-session (G12). OMES has no agent-run rollback and must not add one. Host-job reconcile follows the same "unknown until proven" rule (G15) | Adopted as the fail-closed rule in section 6 |

## 6. Fail-closed rules (proposed controls, not implementation)

| Situation | Required behavior | Evidence status |
|---|---|---|
| Unsupported or unknown runtime name | Refuse with a preflight error; never auto-detect or substitute | R (exit 4) |
| Restore of a session without a verified matching filesystem and service state | Reject a combined rollback; never silently restore only code or only the session; state which part is unsupported | Policy proposal; Hermes native behavior is D, OMES enforcement is not implemented (tracked in [#405](https://github.com/ahliweb/omes/issues/405) as a planned validation) |
| Container terminal backend and `/rollback` | Treat as unsupported; Hermes itself refuses diff and restore | D |
| Checkpoints disabled (the default) | Report "no checkpoint available" as unknown recovery, not as safe | D |
| Ambiguous outcome after crash or restart | Record `unknown`; reconcile by read-back; never convert to success or retry a non-idempotent effect blindly | R for host jobs, D for Hermes runs |
| Stale lease or claim | Reclaim only through the owning dispatcher; a reclaimed worker must not complete the new run | D (Kanban states the recheck under one SQLite lock) |
| Revoked or expired identity | Deny and audit; no cached allow | **Unverified**; see G17 |
| Cross-workspace or cross-tenant access | Deny by default; a tenant label inside one Kanban board is not isolation | D |
| Capability the system cannot observe | Report `unknown`, never `ok` | R |
| Non-loopback exposure of the board surface | Treat as unsupported and report | D for the risk; OMES check not found (G7) |

## 7. Recommendations to existing issues (no new issue, no new runtime)

These are recommendations for the owners to accept or decline. They change no status, label or milestone.

**[#269](https://github.com/ahliweb/omes/issues/269) (epic).** (1) Record that the Kanban page at the pin documents a per-task model override (`--model` and `--provider` at create time, `set-model` later) and a frontier-orchestrator, inexpensive-worker split. The existing documents describe the tiering gap for `delegate_task` only; the Kanban override is a candidate ADAPT path to revalidate live before it is cited as supported. (2) Note that the baseline trails the latest upstream release by several releases (v0.21.5 against v0.23.5), so statements in this document are about the pin only. (3) Keep "no second orchestrator, queue, agent runtime or coding harness" as the admission rule; nothing in OpenBot or T3 Code changes it.

**[#276](https://github.com/ahliweb/omes/issues/276).** (1) Add "profile is not a sandbox" (G8) to the isolation matrix so profile separation is never counted as OS isolation. (2) Add the shared-board `default` profile collision and `kanban.dispatch_profiles` (G6) to the multi-home notes. (3) Consider a read-only check that the Hermes dashboard, and with it the Kanban routes, is not bound beyond loopback (G7). (4) Record that container backends take no checkpoints (G12) when the rootless-container profile is defined.

**[#277](https://github.com/ahliweb/omes/issues/277).** Any recovery state projected into Mission Control must keep `unknown`, `crashed`, `rate_limited` and "checkpoint pending" distinct from success; a missing checkpoint renders as pending or absent, never as recovered; no raw prompts, transcripts or board payloads.

**[#344](https://github.com/ahliweb/omes/issues/344).** (1) Keep the workspace read-only by default and do not offer a rollback or restore control that implies a combined session, filesystem and service restore (G13). (2) Add negative fixtures for revoked identity, cross-workspace access and non-loopback board exposure (G6, G7, G17). (3) Treat any endpoint shown to an operator as an untrusted hint until the expected identity answers (T3-05). (4) Show capability and recovery fields as `unknown` when the source cannot prove them.

## 8. Synthetic restart and restore test plan (planned, not executed)

No test in this section has been run. They need a disposable real host with a Hermes install at the pin, so they are marked **H (needs a human or a real host)** and remain planned under [#405](https://github.com/ahliweb/omes/issues/405). When run, record the Hermes version, the exact commands, exit status and sanitized evidence; use synthetic workloads and least-privilege profiles; do not touch a production host; do not read private databases.

| ID | Case | Expected fail-closed outcome | Result |
|---|---|---|---|
| S1 | Kill the gateway during a synthetic Kanban task, then start it | Task becomes reclaimable; no completion is recorded for the lost run | not run (H) |
| S2 | Stale claim: stop heartbeats past the stale timeout | Task returns to ready through the dispatcher; the old worker cannot complete the new run | not run (H) |
| S3 | Duplicate dispatch: two dispatchers on one board | Documented as unsupported; the check must report it, not tolerate it | not run (H) |
| S4 | Crash with a non-idempotent synthetic side effect | Outcome recorded as `unknown`; no automatic retry of the effect | not run (H) |
| S5 | `/rollback` on the local backend with checkpoints on | Files restored and the last turn undone; hand-edits kept unless `--all` | not run (H) |
| S6 | `/rollback` on a container backend | Refused with an explanation; nothing touched | not run (H) |
| S7 | Session resume after code change without checkpoint | Operator is told that only the session was restored; no claim of full recovery | not run (H) |
| S8 | Restore a backup through the OMES delegate path | Pre-restore recovery point exists; health is re-checked after restore | not run (H) |
| S9 | Revoked worker or session identity | Denied and audited | not run (H) |
| S10 | Cross-workspace read by a second profile | Denied by OS user or container boundary, not by profile name | not run (H) |

## 9. Evidence and decision (2026-11-25, retained)

| Primary evidence | Finding | Disposition |
|---|---|---|
| [Nightly Labs OpenBot LICENSE](https://github.com/nightly-labs/openbot/blob/main/LICENSE), [README](https://github.com/nightly-labs/openbot/blob/main/README.md) | PolyForm Noncommercial 1.0.0; dedicated agent workspaces, team coordination and provider integration including Hermes ACP | Conceptual reference only; no code, binaries, skills, assets or proprietary service |
| [PolyForm terms](https://polyformproject.org/licenses/noncommercial/1.0.0) | Personal research permission is bounded by absence of anticipated commercial application | Do not install or test restricted software for commercial product development without separate authorization |
| [CopilotKit OpenBot LICENSE](https://github.com/CopilotKit/OpenBot/blob/main/LICENSE), [architecture](https://github.com/CopilotKit/OpenBot/blob/main/docs/architecture.md) | MIT application template; Intelligence requires a key; permissive shipped policy default (G18) | Concept only; reject permissive default and dependency on Intelligence |
| [Hermes Agent](https://github.com/NousResearch/hermes-agent), [Kanban](https://github.com/NousResearch/hermes-agent/blob/v2026.9.24/website/docs/user-guide/features/kanban.md) | MIT repository, persistent agent, durable board | Keep approved upstream integration; evaluate pinned version and native functionality before any duplication |

Historical license claims about older OpenBot tags are not accepted as evidence of rights; no historical version will be imported. Public descriptions establish advertised behavior, not security assurance, production readiness or performance. No product was installed, benchmarked or audited. License scope must be checked at the immutable commit, dependency, model, asset and service level before adoption.

## 10. Independent industry references (retrieved 2026-11-25; not re-read on 2026-11-30)

| Reference | Role and implication |
|---|---|
| [ACP](https://agentclientprotocol.com/get-started/introduction) | Agent/client session lifecycle, capability negotiation, permission requests and cancellation; not an authorization engine |
| [AG-UI](https://docs.ag-ui.com/introduction) | Event-oriented agent/user interaction; use typed sanitized projections, not raw privileged execution |
| [MCP security](https://modelcontextprotocol.io/docs/2026-07-28/tutorials/security/security_best_practices) | Prevent token passthrough, confused deputy, SSRF and malicious tool output |
| [A2A](https://a2a-protocol.org/v1.0.0/) | Inter-agent collaboration; cross-boundary identity, audience, purpose, expiry and revocation still required |
| [Temporal workflow execution](https://docs.temporal.io/workflow-execution) | Durable workflow reference; restart-safe state and idempotent effects; not a dependency decision |
| [OpenTelemetry GenAI](https://opentelemetry.io/docs/specs/semconv/gen-ai/) | Correlation reference; pin stable fields; redact sensitive payloads |
| [OWASP Agentic Top 10 2026](https://genai.owasp.org/top-10-for-agentic-applications-2026/) | Threat taxonomy for agentic systems |
| [NIST AI 600-1](https://www.nist.gov/publications/artificial-intelligence-risk-management-framework-generative-artificial-intelligence) | Generative AI risk profile; evidence-based review |
| [OpenChain](https://openchainproject.org/get-started), [SPDX](https://spdx.dev/), [CycloneDX](https://cyclonedx.org/) | License compliance and SBOM references; inventory and review |
| [git worktree](https://git-scm.com/docs/git-worktree), [Dev Containers](https://containers.dev/) | A worktree is a checkout, not an isolation boundary; container specs describe environments, not security guarantees |

Protocol specifications and SDKs are distinct licensing surfaces; no SDK is admitted by this document. These references were not independently re-verified on 2026-11-30; treat their summaries as unverified until re-read.

## 11. Proposed cross-cutting controls (not implementation)

- Default deny at server/host, explicit principal, tenant or domain, capability, resource and purpose; never accept agent output as authorization.
- High-impact action preview, immutable action digest, approver independent of the agent, short expiry, single-use approval bound to actor, action, target and version, reauthorization at execution, deny on revocation or mismatch.
- Isolated worker profiles, minimal read-only scopes, separate secrets, egress allowlist, bounded budgets, cancellation and emergency stop; treat documents, web content, tool results and generated skills as untrusted.
- Durable state belongs to the owner of the workflow: queued, running, waiting_approval, succeeded, failed, cancelled, unknown; lease and fencing, bounded retry, idempotency key, reconciliation for ambiguous external effects; never promise exactly-once external execution.
- Audit events carry sanitized metadata only (event, correlation, actor, tenant, capability, resource, policy version, decision, approval reference, outcome, timestamps); no credentials, raw secrets or chain-of-thought.
- Memory and skill proposals require provenance, scoped review, expiry or revocation and regression tests; preserve native runtime authority.
- Before production: cross-tenant denial, stale or replayed approval, injection in tool output, unexpected egress, crash and restart, concurrent retry, cancellation, corrupted memory, recovery and audit linkage. Evidence distinguishes docs, mocks, unit tests, real integration and production.

## 12. Licensing and governance

Owner direction: independently implement relevant concepts, never copy OpenBot or T3 Code source, documentation expression, branding, screen assets or skills. Maintain an original functional specification and implementation provenance, exact source, version and licence, dependency tree and commercial-use review, SBOM, notices and exceptions. MIT, Apache and BSD are candidates, not automatic approval; copyleft and source-available restrictions require review. Do not infer patent or trademark rights; the MIT licence of T3 Code expressly excludes its name and branding. Indonesia UU 28/2014 (distinction of ideas and expression in Article 41) and UU 27/2022 need contextual legal and privacy review; sources: [copyright law](https://peraturan.bpk.go.id/Details/38690) and [PDP law](https://peraturan.bpk.go.id/Details/229798/uu-no-27-tahun-2022). The article text of both laws was not re-read on 2026-11-30 (unverified here). No legal certification is implied; licence review by a human remains required.

Control mapping to ISO/IEC 42001, 23894, 27001, 27002, 27005, 27017, 27018, 27034, 27701, 15408, 20000-1, 22301, 5230 and 18974 is guidance only; standard editions were not verified here and no certification is implied. No new package, runtime or production change without a reviewed ADR and applicable gates.

## 13. Acceptance status for #405

| Criterion | Status |
|---|---|
| Gap matrix with version evidence | Met by sections 2 and 4 (pin, upstream reference, access date) |
| Synthetic restart and restore tests | **Planned, needs a human or real host**; plan in section 8, no results claimed |
| Recommendations to #269, #276, #277, #344 only | Met by section 7 |
| No OpenBot code, assets, skills or proprietary services reused | Met (concept-only; nothing installed) |
| Supported, unsupported, unverified distinguished; fail-closed on unsupported restore, revoked identity and cross-workspace access | Met by sections 4 and 6; revoked identity enforcement is unverified |
| Human review of licence scope and legal items | Needs a human |

## Changelog
- v0.2.0 (2026-11-30): pinned Hermes, T3 Code and OpenBot revisions; gap matrix; T3-04 to T3-07; fail-closed table; per-issue recommendations; synthetic test plan without results; retrieval dates corrected.
- v0.1.0 (2026-11-25): validated public documentation, recorded boundaries, proposed tests.
