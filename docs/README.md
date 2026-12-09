# OMES documentation index

Grouped index of every document in this repository. See the top-level
[README.md](../README.md) for the project overview and quick start.

## Start here

| Document | What it covers |
|---|---|
| [hermes-deployment-guide.md](hermes-deployment-guide.md) | Authoritative, end-to-end Hermes runtime deployment runbook: prerequisites, paths, permissions, service persistence, logs, Telegram allowlists, health, exposure audit, hardening, backups, upgrades, rollback, and removal boundaries. |
| [installation.md](installation.md) | Complete operator walkthrough for a clean machine, both profiles, every privileged command explained, supported vs. unsupported configurations. |
| [troubleshooting.md](troubleshooting.md) | Symptom → cause → fix, organized by exit code and by component. |
| [configuration.md](configuration.md) | Every environment variable OMES reads, grouped by component, with defaults. |
| [cli.md](cli.md) | Full `bin/omes` command reference: flags, exit codes, JSON schemas, worked examples. |
| [compatibility-evidence.md](compatibility-evidence.md) | `omes health versions`/`omes status` compatibility evidence: field list, evidence-is-not-a-guarantee scope note. |

## Operate

| Document | What it covers |
|---|---|
| [ubuntu-server.md](ubuntu-server.md) | The `server` profile end to end: modules, firewall/SSH, update policy, Docker, troubleshooting. |
| [linux-mint.md](linux-mint.md) | The `desktop` profile end to end: package availability, the Cinnamon-fallback guarantee, recovery. |
| [hermes-integration.md](hermes-integration.md) | The `hermes`/`hermes-gateway`/`hermes-gateway-system`/`hermes-restricted` modules: install model, secrets boundary, user-vs-system gateway, restricted/local-only posture, health, exposure audit, backup. |
| [agent-deployment.md](agent-deployment.md) | `omes agent`: per-agent manifest schema, lifecycle, systemd MVP, and the rootless Docker Compose isolation backend. |
| [agent-runtime-boundary.md](agent-runtime-boundary.md) | The runtime-neutral contract OMES needs from any agent runtime, and how Hermes fulfils it today. |
| [hermes-hardening.md](hermes-hardening.md) | Opt-in systemd hardening profiles (`off`/`conservative`/`strict`) for the Hermes gateway unit. |
| [hermes-backup.md](hermes-backup.md) | `omes agent-backup`: Hermes data-class backup/restore, class-to-path mapping, secret exclusion. |
| [telegram-security.md](telegram-security.md) | The Telegram allowlist model, safe chat-id discovery, token rotation, operator checklist. |
| [ollama.md](ollama.md) | The optional local Ollama runtime: health checks, capability profiles, exposure policy. |
| [browser-worker-readiness.md](browser-worker-readiness.md) | `omes health browser-worker`: read-only, metadata-only host-readiness evidence for an optional browser worker (#298) — state precedence, every reason code, what is checked, what is not implemented yet. |
| [content-distribution.md](content-distribution.md) | The optional content distribution workflow (inbox, jobs, approvals, worker contract). |
| [content-threat-model.md](content-threat-model.md) | Threat model for the content distribution workflow, cross-referenced with its design and test docs. |
| [graphify.md](graphify.md) | The Graphify/Obsidian integration boundary: what OMES owns vs. what Graphify owns. |
| [graphify-privacy.md](graphify-privacy.md) | Graphify privacy, provenance, and deletion: `.graphifyignore`/`.gitignore` defaults, `init-ignore`/`purge`. |
| [jobs.md](jobs.md) | `omes job`: the OMES-side control job runner (state machine, approval policy, operation table, retry/reconciliation). |
| [provenance.md](provenance.md) | Supply-chain provenance: `omes audit provenance`, recorded package/installer checksums and metadata. |
| [rollback.md](rollback.md) | Backup layout, `omes backup`/`omes restore`/`omes uninstall`, what is and isn't reversible. |
| [disaster-recovery.md](disaster-recovery.md) | Scenario-driven recovery walkthroughs exercised by the integration test suite. |
| [testing.md](testing.md) | The test pyramid (unit/integration bats, container matrix, VM matrix, manual checklist) and how to run each layer. |
| [ci.md](ci.md) | The CI jobs (GitHub Actions on manual dispatch only), the local runner `scripts/ci-local.sh` that is the per-PR check, what blocks vs. is advisory, and how to run every check locally. |
| [packages.md](packages.md) | `lib/omes/pkg.sh`: package-name mapping, repository validation, the no-PPA-unless-allowlisted policy. |

## Design & security

| Document | What it covers |
|---|---|
| [architecture.md](architecture.md) | The module contract, execution model, state/backup model, exit codes, privilege model. |
| [browser-data-transfer-integration.md](browser-data-transfer-integration.md) | **Proposed only:** AI-assisted browser source-to-target transfer design, Hermes/Playwright/AWCMS ownership, policy checks, record reconciliation, monitoring, and threat tests (#294/#295). |
| [browser-transfer-compatibility-matrix.md](browser-transfer-compatibility-matrix.md) | **Research only (#297):** pinned Hermes/Playwright/Playwright MCP/Ollama version matrix with source status, Hermes browser and MCP capability inventory, A/B/C approach comparison with ADR-0017 classification, adapter gap analysis, and a **BLOCKED** local-model benchmark protocol with synthetic fixtures. |
| [hermes-tts-command-provider-evidence.md](hermes-tts-command-provider-evidence.md) | **Research only (#333):** pinned-release (`v2026.9.24`) evidence for Hermes TTS command providers, voice bubbles, NeuTTS reference voice, `consent_attestation` and audio cache; documented vs code-read vs unknown, not live-verified. Not an adopted rule. |
| [voice-clone-engine-evaluation.md](voice-clone-engine-evaluation.md) | **Draft desk research (#334):** licence screen of local voice-cloning engines from primary sources (dated), evaluation protocol, PROPOSED thresholds and human gates; all runs `NOT_RUN`, no engine selected. Not an adopted rule. |
| [voice-clone-integration.md](voice-clone-integration.md) | **Proposed design only (#335):** consented voice cloning and cloned-voice TTS through the Hermes command provider and an OMES allowlisted wrapper: ownership, dataflows, consent model, error states, runbook draft, `REQ-*` PRD and voice-specific threat model. Every capability Not implemented yet (tracked in #336-#342). |
| [voice-clone-dpia-draft.md](voice-clone-dpia-draft.md) | **Draft, pending controller and DPO acceptance (#335); not legal advice:** DPIA draft for consented voice cloning with data inventory, PROPOSED retention values, risk register and the open C1-C20 checklist. |
| [research-ai-assisted-design-evidence-2026-11-28.md](research-ai-assisted-design-evidence-2026-11-28.md) | **Research proposal only (#343):** evidence on AI-assisted design and specification for Control Center handoff and host evidence, a synthetic evidence-projection pilot, and a proposed GitHub Projects coordination mapping. Not an adopted rule; reference verification status is recorded in the document. |
| [research/openbot-hermes-reference-2026-11-25.md](research/openbot-hermes-reference-2026-11-25.md) | **Research proposal only (#405):** concept-only evaluation of OpenBot and T3 Code against the Hermes boundary, with pinned Hermes, T3 Code and OpenBot revisions, a gap matrix (supported, unsupported, unverified), T3-04 to T3-07 concepts, fail-closed rules, recommendations to #269, #276, #277 and #344, and a synthetic restart and restore test plan that has not been run. Adopts no rule, dependency or runtime. |
| [research/independent-intelligence-reference-2026-11-28.md](research/independent-intelligence-reference-2026-11-28.md) | **Research proposal only (#409):** original, vendor-neutral Linux security-intelligence concepts with IP guardrails, an open-source license observation register, a reference register with verification status, and proposed reconciliation with #376 to #382. Adopts no rule or dependency. |
| [research/agentic-engineering-loop-2026-12-02.md](research/agentic-engineering-loop-2026-12-02.md) | **Research proposal only (#419):** handoff, isolated review and budget evidence without duplicating Hermes; verified internal claims, corrected references, unrun synthetic pilot. Adopts nothing. |
| [research/agent-authority-abuse-case-matrix-2026-12-02.md](research/agent-authority-abuse-case-matrix-2026-12-02.md) | **Research proposal only (#407):** abuse-case matrix for generic agent tool authority and approval (untrusted content, confused deputy, scope escalation, stale or replayed approval, revoked grant, policy outage) with expected fail-closed outcome, responsible component, repository evidence, existing issue and a synthetic test specification that has not been run. Adopts no rule, code or dependency. |
| [research/paperclip-hermes-reference-2026-12-05.md](research/paperclip-hermes-reference-2026-12-05.md) | **Research proposal only (#430):** bounded reference evaluation of the Paperclip business-agent organization against the Hermes boundary, with a pattern disposition table (DELEGATE/REUSE/ADAPT/DEFER), a threat and acceptance register whose tests have not been run, a proposed Hermes Gateway integration contract and a Go/No-Go experiment outline. Paperclip is not admitted as an OMES module; adopts no rule, dependency or runtime. |
| [research/security-intelligence-reconciliation-2026-11-30.md](research/security-intelligence-reconciliation-2026-11-30.md) | **Research proposal only (#409):** reconciliation of the security-intelligence reference concepts with the existing backlog #376 to #382, a version-pinned source and licence register (including the Wazuh stable-tag versus `main` licence difference), and recommendations to the existing issues with status, owner, dependencies, rollback and monitoring. Creates no issue and adopts no rule or dependency. |
| [carikbot-conversation-reference.md](carikbot-conversation-reference.md) ([Bahasa Indonesia](carikbot-conversation-reference.id.md)) | **Research proposal only (#401):** CarikBot conversation, menu and form concepts classified DELEGATE/PORT/ADAPT/DEFER/REJECT (ADR-0017) with a dated source register, ownership matrix, worked cases, PII and threat tables, and Gate 9 rollout. OMES is not a chatbot engine or router; Hermes and AWCMS own those. Adopts no rule or dependency. |
| [security.md](security.md) | The security baseline: least-privilege defaults, Telegram/firewall/update policy, secret handling. |
| [ai-data-privacy-and-model-security.md](ai-data-privacy-and-model-security.md) | AI data classification, local/private vs cloud-model boundary, model egress rules, RAG/embedding privacy, and governance references. |
| [ai-inference-serving-architecture.md](ai-inference-serving-architecture.md) | Inference-serving boundary and deployment-readiness blueprint (#291): OMES is not an inference gateway or model router; vLLM and Kubernetes/OpenShift remain deferred. |
| [multi-agent-control-patterns.md](multi-agent-control-patterns.md) | Octop-inspired multi-agent control patterns: gap analysis, authority decision matrix and child issues #270–#277 for epic #269 (ADR-0032); §3.1a holds the coordinator tier policy and conflict-key guidance (#355). |
| [fastplaz-concepts.md](fastplaz-concepts.md) | **Concept classification only (#393):** FastPlaz Agent Plane patterns (IDE context, MCP/ACP mediation, wizards, diagnostics, reference resources, standalone deployment) classified DELEGATE/ADAPT/REJECT under OMES/Hermes authority, with a dated source register, exact license status, invariants, verification scenarios and a license gate; no source reuse, no ACP/MCP gateway. |
| [threat-model.md](threat-model.md) | Trust boundaries, assets, the full STRIDE threat table and mitigations. |
| [compatibility-matrix.md](compatibility-matrix.md) | Supported OS/hardware matrix, tiers, detection contract. |
| [scope.md](scope.md) | What OMES is and is not, non-goals, the destructive-operation policy. |
| [omarchy-compatibility-inventory.md](omarchy-compatibility-inventory.md) | Capability-by-capability PORT/ADAPT/DEFER/REJECT decisions against upstream Omarchy. |
| [branding-and-trademarks.md](branding-and-trademarks.md) | Naming rules and the required disclaimer text. |
| [adr/](adr/README.md) | Architecture Decision Records. |
| [research-and-implementation-plan.md](research-and-implementation-plan.md) | The original research baseline and phased implementation plan. |
| [agent-orchestration-roadmap.md](agent-orchestration-roadmap.md) | Staged agent deployment roadmap: native systemd MVP, rootless Compose isolation, optional Coolify backend, and evidence-gated Nomad/Kubernetes evaluation. |
| [control-center-and-integrations.md](control-center-and-integrations.md) | AWCMS-based Control Center boundary, idempotent jobs, billing, Cloudflare, SRS-X, GitHub, DNS, provider reconciliation, and the shipped-versus-deferred delivery status. |
| [control-center-release-closeout.md](control-center-release-closeout.md) | Evidence record for the Control Center release (epic #195, issue #202): verification gates, ownership-boundary checks, operator flow, recovery guidance, and deferred work. |
| [control-center-contracts.md](control-center-contracts.md) | Versioned wire contract between an AWCMS-based Control Center, OMES, and Hermes. |
| [control-center-foundation.md](control-center-foundation.md) | OMES-side contract deliverable for the Control Center foundation issue; the web GUI/tenant/RBAC layers are implemented in `ahliweb/awcms`. |
| [control-center-threat-model.md](control-center-threat-model.md) | Design-stage threat model for the Control Center boundary, ahead of a running implementation. |
| [coolify-adapter.md](coolify-adapter.md) | The optional Coolify deployment adapter: fake-provider contracts, what is and isn't wired up yet. |
| [commercial-billing-readiness.md](commercial-billing-readiness.md) | **Proposed design input only (#432):** provider-neutral Duitku and DOKU commercial billing readiness; AWCMS owns billing records, the provider owns payment truth, OMES only runs allowlisted host jobs; provider details unverified; nothing implemented or approved. |
| [domain-providers.md](domain-providers.md) | Domain registrar/DNS provider abstraction, capabilities, and provider profiles (issues #98-#102). |
| [web-panel-reference-evaluation.md](web-panel-reference-evaluation.md) | Herman web-panel evaluation: adopted UX patterns, rejected boundaries, fit matrix, security adaptations, and implementation mapping. |

## Business

| Document | What it covers |
|---|---|
| [business/README.md](business/README.md) | Index of the business/go-to-market documents. |
| [business/business-model.md](business/business-model.md) | Business model. |
| [business/competitive-landscape.md](business/competitive-landscape.md) | Competitive landscape. |
| [business/graphify-use-cases.md](business/graphify-use-cases.md) | Graphify/Obsidian use cases, value-vs-novelty separation, measurement plan, and packaging recommendation. |
| [business/icp-and-customer-discovery.md](business/icp-and-customer-discovery.md) | Ideal customer profile and discovery notes. |
| [business/pilot-program.md](business/pilot-program.md) | Pilot program design. |
| [business/positioning.md](business/positioning.md) | Product positioning. |
| [business/release-gates.md](business/release-gates.md) | Release gate criteria. |
| [business/support-tiers.md](business/support-tiers.md) | Support tier definitions. |
| [business/unit-economics.md](business/unit-economics.md) | Unit economics. |

## Contracts and skills

| Document | What it covers |
|---|---|
| [contracts/README.md](../contracts/README.md) | Versioned JSON schemas, request/response contracts, fixtures, and validation boundaries for OMES, AWCMS, and provider integrations. |
| [worker-compatibility-manifest.md](worker-compatibility-manifest.md) | **#352:** non-secret OMES worker compatibility manifest (schema, producer, consumer rules for AWCMS and OMES-Web, fail-closed policy); signing and release publication are not implemented yet. |
| [skills/content/SKILL.md](../skills/content/SKILL.md) | Repository-local content workflow guidance; documentation only, not a second OMES runtime. |
| [modules/graphify/skill/SKILL.md](../modules/graphify/skill/SKILL.md) | Graphify module skill boundary; operational guidance, not a replacement for OMES runtime contracts. |

<!-- OMES-MERMAID: docs/README.md -->

## Visual summary

```mermaid
flowchart TD
    Start[Start here] --> Operate[Operate]
    Operate --> Design[Design and security]
    Design --> Business[Business]
```
