# ADR-0037 — Linux security intelligence is opt-in, metadata-only and cannot reach database content

- **Status:** Proposed. Accepting this record is the owner's Gate 9 decision. This document does not mark itself accepted, and no reviewer or agent may mark it accepted on the owner's behalf.
- **Date:** 2026-12-08
- **Decision owner:** @ahliweb (review required)
- **Issue:** [#376](https://github.com/ahliweb/omes/issues/376); parent epic [#375](https://github.com/ahliweb/omes/issues/375)
- **Related:** [ADR-0017](0017-upstream-first-ownership-and-boundary-enforcement.md) (upstream-first ownership), [ADR-0027](0027-control-center-pull-worker-transport.md) (pull-worker transport), [ADR-0029](0029-ai-data-boundary-and-private-inference.md) (AI data boundary), [ADR-0032](0032-multi-agent-control-patterns-boundary.md) (multi-agent boundary), issue [#247](https://github.com/ahliweb/omes/issues/247) (layered reference architecture, registry invariants R1-R9, C1-C2, D1-D2), epic [#269](https://github.com/ahliweb/omes/issues/269), [#80](https://github.com/ahliweb/omes/issues/80) (exposure audit), [#214](https://github.com/ahliweb/omes/issues/214)-[#218](https://github.com/ahliweb/omes/issues/218), [#234](https://github.com/ahliweb/omes/issues/234), [#272](https://github.com/ahliweb/omes/issues/272), [#356](https://github.com/ahliweb/omes/issues/356), [#362](https://github.com/ahliweb/omes/issues/362); research [docs/research/security-intelligence-reconciliation-2026-11-30.md](../research/security-intelligence-reconciliation-2026-11-30.md) ([#409](https://github.com/ahliweb/omes/issues/409))
- **Supersedes / Amends:** None. Adds this record, eleven `staged`, `optional_external` or `logical_boundary` registry entries, a threat-model delta (`SI-01`..`SI-14`), and short linked sections in `docs/architecture.md` (§20), `docs/security.md` (§8.12), `docs/threat-model.md` (§5.z3) and `docs/scope.md` (§3.3). It changes no runtime behavior.
- **Number:** 0037. Number 0035 stays reserved for voice cloning ([#335](https://github.com/ahliweb/omes/issues/335)); 0036 exists.
- **Implementation:** Phase 0 (this record, the registry entries and the documentation delta) plus the #377 wire contracts (`contracts/security-telemetry/v1/`, schemas, fixtures, a reference checker and tests; the owner chose "contracts only" on 2026-12-09 while this record stays Proposed). Every runtime capability below is **Not implemented yet** until its own child issue lands code, tests and evidence. Nothing here is evidence of shipped functionality, and the contracts are not evidence that any producer or sanitiser exists.

---

## Context

Epic [#375](https://github.com/ahliweb/omes/issues/375) proposes an opt-in Linux security intelligence capability: collect bounded host and application-access metadata, detect threats deterministically, and let a Hermes-owned analyst with cited knowledge retrieval explain the result. The epic's own constraint is that the collector, the AI tools and the retrieval service must be **technically unable** to read operational databases, backups, business records, uploads, source code, secrets or HTTP bodies, not merely instructed to avoid them. This ADR is the decision that must exist before any telemetry, AI-tool or dashboard code is added.

Verified repository facts (read on 2026-12-08 at `origin/main` `01ffa4e`):

- No `contracts/security-telemetry/`, no `modules/security-telemetry/` and no security-intelligence registry entry existed before this change. The registry held 46 entries; this change adds eleven, none `implemented`.
- Reusable, shipped pieces: the exposure audit (`lib/omes/py/health/exposure.py`, #80), the egress policy evaluator (`lib/omes/py/privacy/egress_policy.py`, #214) with exactly 20 pinned `AI_EGRESS_*` reason codes, bounded evidence retention (`lib/omes/py/privacy/evidence_retention.py`, #234), the Restricted posture (#215), the observability correlation envelope (#272) and the job/worker ID propagation (#356, merged in PR #366).
- Worker request signing on the OMES side is merged (PR #373, [security.md §8.11](../security.md)), but [#362](https://github.com/ahliweb/omes/issues/362) is still open: AWCMS verification, nonce replay rejection and clock-skew enforcement on the receiving side are **Not implemented yet (tracked in #362)**. The #375 audit comment that calls PR #373 a draft is stale; the blocker is treated as in force until #362 is closed with end-to-end evidence.
- [#356](https://github.com/ahliweb/omes/issues/356) is still open. OMES-side propagation through job, audit and worker result exists; the AWCMS side, envelope persistence and Hermes/ACP propagation are **Not implemented yet (tracked in #356)**.
- [AGENTS.md §2](../../AGENTS.md) and [docs/architecture.md §18.2](../architecture.md#182-limitations--read-this-before-assuming-omes-mediates-agent-behavior) already state that OMES does not mediate all Hermes-native tool execution.

---

## Options considered

- **Option A — No ADR; start with the collector.** Fast, but the zero-database-access constraint, the ownership of findings and the privacy boundary would be settled by whichever pull request lands first.
- **Option B — ADR, registry entries and documentation delta first (chosen).** Record the boundary, the authority split and the testable requirements; register every proposed capability as `staged`, `optional_external` or `logical_boundary`; give every child issue (#377-#385) an objective acceptance gate.
- **Option C — Build collector, sanitiser and analyst together.** Delivers a demo sooner, but the privacy and schema contracts would be designed around code already written, and the cross-host blockers (#362, #356) would be bypassed in practice.
- **Option D — Embed a SIEM, a second agent runtime or a database-aware retrieval service in OMES.** Rejected by ADR-0017, ADR-0032 and scope non-goals 14, 15, 17 and 18.

| Criterion | A — no ADR | **B — ADR + registry + docs first (chosen)** | C — build together | D — embed SIEM / runtime / DB-aware retrieval |
|---|---|---|---|---|
| Security | Weak: privacy boundary decided late and implicitly | Strong: default-deny boundaries and negative tests are fixed before code | Medium: contracts shaped by code | Weak: imports a second trust model next to host mutation |
| Privacy | Weak: classification of IP metadata undecided | Strong: identifying IP metadata classified as personal data up front | Medium | Weak: DB-aware retrieval contradicts the invariant |
| Performance | Not addressed | None (documentation, registry) | Unmeasured overhead | Heavy resident services |
| Maintainability | Low: duplicate owners likely | High: one owner per capability, CI-checked by R1-R9 | Medium | Low: tracks a second product's releases and licences |
| Scalability | Not addressed | Honest: no broker or SIEM without measured need | Premature | Single-host SIEM does not fit OMES scope |
| Compatibility | Risk of widening declared OS tiers | Keeps declared tiers only | Same risk as A | Mixed licences (see the research register) |
| Operational complexity | Low now, high later | Low: no new service | Medium | High |
| Long-term implications | Boundary erodes | Durable boundary with revisit triggers | Rework likely | Permanent second-runtime ownership |

---

## Decision

We adopt **Option B**. The following rules bind OMES contributors and the epic #375 children. Section numbers in other documents refer to these rules as `ADR-0037 rule N`.

### 1. Supported use cases and threat scope

OMES may support, as opt-in and disabled by default, detection and explanation of: SSH and authentication abuse indications, exposed administrative or database **ports** (by listener metadata only), firewall and service drift, outdated OS or package applicability, container privilege posture, HTTP authentication abuse, enumeration and rate-limit signals from sanitized access metadata, and optionally summaries from an external sensor or SIEM. Findings are labeled `ATTEMPT` or `INDICATOR`; confirmed compromise cannot be established from this metadata and must never be asserted.

### 2. Monitoring non-goals

Automated detection is **not** a staffed 24/7 analyst service, an incident-response commitment, an SLA or a regulatory notification service. It is not a SIEM, XDR, forensics or data-loss-prevention product; it does not scan third-party systems, perform penetration tests, inspect payloads, query data, or change firewall or SSH state without approval. Regulatory incident-notification timing, including any Indonesian UU 27/2022 article cited in the research record, is **unverified** and must not be hard-coded; legal review is a human step.

### 3. The technically enforceable zero-database-access invariant

The collector, the sanitiser, the Hermes analyst profile and the retrieval service have **no database client, credential, connection string, query path, volume, socket or network route to any operational database**, and **no direct read** of database files, backups, application content or workspaces, source code, `.env` or secrets, user files or uploads, HTTP request or response bodies, authorization headers, cookies, session tokens or raw SQL.

- Database *process state and port exposure* are in scope **only** as observed externally by the operating system (socket table, process list, firewall state) with no connection opened and no credential used.
- The invariant must be enforced by **effective** controls, not manifests or instructions: separate non-root service identities, restricted unit filesystem and address-family settings, no database client binary reachable from the identity, no Docker or container-runtime socket with root-equivalent rights, deny-by-default egress. Validation reads the effective state (`systemctl show`, live denied-access probes), not the unit file alone (`SIR-04`, `SIR-05`).
- A source that cannot be read without excess privilege is marked **unsupported** and degrades; OMES never escalates to read it (AGENTS.md §3).
- A test must prove each denied attempt: connect to a seeded fake database, read a seeded fake secret, upload or body canary, DB socket open, container socket open. These tests belong to [#380](https://github.com/ahliweb/omes/issues/380). Until they exist and pass, the invariant is a **requirement**, not a shipped property.

### 4. Host telemetry versus application-access telemetry

Host posture telemetry (OS, packages, services, listeners, firewall, container posture) comes from operating-system interfaces under OMES control (#378). Application-access telemetry (HTTP access metadata) is produced by an application or reverse proxy, is attacker-influenced and carries identifying network metadata (#379). They differ in trust, privacy class and coverage, share one sanitising path, and are separate source classes in the contracts (#377). Detail: [docs/architecture.md §20.3](../architecture.md#203-host-posture-versus-application-access-telemetry).

### 5. Two distinct authority boundaries

1. **OMES host jobs** are typed, allowlisted and verified (check, apply, verify, rollback). Security findings may only propose an operation that already exists in the safe-operation allowlist; a new host operation needs a separately reviewed contract and security issue.
2. **Hermes-native tools** (channels, shell, browser, file tools, MCP) are Hermes authority. OMES **cannot** intercept arbitrary Hermes channel calls and never claims to. The analyst's tool allowlist is a Hermes profile setting; OMES may verify the posture only where a supported interface exposes it, and reports anything else as `unknown`, never as safe.

No document or registry entry may describe OMES as a universal interception point for Hermes tool calls (AR-01, AR-02).

### 5a. Default-deny semantics at three boundaries

| Boundary | Default | Allowed only when | Unknown or failed means |
|---|---|---|---|
| Schema and evidence | Deny | The event validates against a closed, versioned allowlist schema from a registered source, within size, time, cardinality and skew limits | Rejected or quarantined locally, never passed to AI, cloud or UI; only a bounded reject counter survives |
| Tool and data | Deny | The tool is on the profile allowlist and returns metadata-level evidence or cited reference text; retrieved text is untrusted data, never an instruction | Refused, or answered `INSUFFICIENT_EVIDENCE` |
| Cloud and host | Deny | The existing egress evaluator returns an `allow` code for the destination and classification, after sanitisation | `AI_EGRESS_DENY_*`; unknown classification is treated as RESTRICTED (ADR-0029) |

### 6. The privacy gateway is a sanitiser, not a second policy engine

The "Local Privacy Gateway" of [#380](https://github.com/ahliweb/omes/issues/380) is a deterministic **telemetry sanitiser** placed in front of the existing `egress_policy` evaluator. It validates, aggregates, pseudonymises and classifies; it then calls the existing evaluator and reuses its 20 pinned `AI_EGRESS_*` reason codes. It adds no second allow/deny engine and no new reason code without a new ADR (ADR-0032 rule 7, ADR-0029). `SECURITY_TELEMETRY` is a **domain tag** on a record, not a new global classification, and the generic AI-egress classification enum is not widened by this ADR.

### 7. Deterministic findings outside the model

Detection rules, severity, risk gates and permissions are deterministic and outside any model. Model text is an **advisory** only. A recommendation needs evidence references, confidence and uncertainty, detection provenance and cited sources; a state change needs independent human approval through the existing AWCMS approval path. A model may not create, approve or dispatch a privileged action, and an advisory is never converted into a job payload (C1: no command key). Unknown or stale evidence is never reported healthy.

### 8. Authorization record, scope and revocation

Each monitored host and source has an authorization record: who authorized which scope, the scope's expiry, informed consent where personal data is involved, and revocation. Expired or revoked scope **stops collection**, and a stale policy fails closed. Recording and testing this is **Not implemented yet (tracked in #378 and #380)**. This applies research recommendation R1.

### 9. Evidence ownership and contract ownership

| Evidence or contract | Owner |
|---|---|
| Host posture and sanitiser evidence, collector lifecycle, typed contracts under `contracts/security-telemetry/v1/` | OMES |
| Finding and recommendation schema | **#377** (this ADR adopts the #375 triage proposal) |
| Remediation proposal schema, limited to existing safe operations | **#383** (must also pass guard C1) |
| Analyst reasoning, tool execution, model routing, memory | Hermes |
| Cybersecurity reference corpus content, licence and freshness | The external publisher and the specialised retrieval service; OMES records provenance only |
| Detector alerts (SIEM or sensor) | The external tool; OMES records a summary with provenance |
| Tenant identity, RBAC/ABAC/RLS, review queue, approvals, audit, projections and `/admin/omes/*` screens | AWCMS (`ahliweb/awcms` canonical; `awcms-one` downstream) |

Detail and diagram: [docs/architecture.md §20](../architecture.md#20-linux-security-intelligence-boundary-proposed-epic-375).

### 10. Cross-host and trace blockers

Production cross-host security telemetry and any remote remediation stay **blocked** until [#362](https://github.com/ahliweb/omes/issues/362) is closed with end-to-end evidence including AWCMS verification (Not implemented yet, tracked in #362). [#356](https://github.com/ahliweb/omes/issues/356) is the owner of trace and correlation continuity; this work links to it and does not duplicate it. Local-only alerting and reporting are not blocked.

### 11. No new runtime, router or store

No new top-level agent or LLM runtime, model router, memory store, MCP universal gateway, ACP component, scheduler, broker, SIEM, approval engine or admin dashboard is introduced. Registry linter rules R4, R7, R8 and R9 apply unchanged. Retrieval and RAG are **not** OMES authority (R4); the knowledge corpus is registered as `external` with authority and status that say so.

### 12. Capability registry

The registry gains eleven entries, all with `adr_reference` `ADR-0037` and truthful status:

| Capability id | Authority | Plane | Execution semantics | Status | Child issue |
|---|---|---|---|---|---|
| `omes.security.telemetry_contracts` | omes | observability | observational | staged | #377 |
| `omes.security.telemetry_sanitiser` | omes | host_control | deterministic | staged | #380 |
| `omes.security.host_posture_collector` | omes | host_control | deterministic | staged | #378 |
| `omes.security.app_access_adapter` | omes | host_control | deterministic | staged | #379 |
| `omes.security.detection_rules` | omes | host_control | deterministic | staged | #381 |
| `omes.security.remediation_contract` | omes | host_control | deterministic | staged | #383 |
| `hermes.agent.security_analyst` | hermes | agent_runtime | probabilistic | staged | #382 |
| `external.security.knowledge_corpus` | external | tool_data | probabilistic | optional_external | #382 |
| `external.security.runtime_sensors` | external | observability | observational | optional_external | #381 |
| `awcms.security.findings_projection` | awcms | business_control | external_authority | staged | #383, #384 |
| `boundary.security.database_content_denial` | platform | infrastructure | deterministic | logical_boundary | #380 |

Wazuh and other SIEM alerts stay under the existing `external.observability.siem` entry; no second SIEM owner is created. The existing `boundary.tool_gateway.mcp` and `boundary.knowledge.retrieval` remain the logical anchors for tool and retrieval boundaries. `omes_module` is `null` for every new entry because no module exists; an entry moves to `implemented` only when code, tests and on-repo evidence exist (R6). The #385 evaluation is a test gate, not a capability.

### 13. Retention

Default: security telemetry is **not persisted**. Optional local persistence is opt-in, stores only sanitised metadata, uses the existing bounded-evidence pattern (`evidence_retention.py`: directory mode 0700, files 0600, symlink refusal, pruning that fails toward deletion), requires a finite maximum age with no unlimited option, and keeps identifying network metadata for the shortest period. No raw log mirror, no prompts or chain-of-thought, no embeddings of telemetry. Whether local security evidence is a backup class is **undecided** (open decision O-3); until decided it is excluded from every OMES backup class. Concrete ceilings remain owner decision O-4 (pending); the #377 contract only bounds the retention fields structurally and offers no unlimited option. Details: [docs/security.md §8.12](../security.md#812-linux-security-intelligence-controls-proposed-epic-375).

### 14. Independent-implementation and licence admission

Concepts from commercial or open-source security products are taken only as independent implementations of public standards. Before any component is proposed, its provenance, licence at the exact revision, SBOM and a human licence review are recorded (research register, section 4.1; the Wazuh stable tag and `main` differ). No component is approved by this ADR.

---

## Testable requirements

Each requirement maps to a control and an owner issue. All are **Not implemented yet** except where the cell says otherwise. The #377 contract fixtures (`contracts/security-telemetry/v1/fixtures/`) are the executable form of the schema-level parts of SIR-02, SIR-10 and SIR-13 (unknown key, oversize, skew, cardinality, unknown licence, mixed tenant); SIR-01's source-registration check belongs to the sanitiser (#380) and the contract only fixes the source identifier shape. They test the wire shape only and do not make any requirement `verified`, because no sanitiser or producer enforces them yet. A requirement becomes `verified` only when its named negative test exists and passes.

| ID | Requirement (allowed or denied operation) | Control | Verification | Owner |
|---|---|---|---|---|
| SIR-01 | Events from an unregistered source are denied or quarantined locally | Source allowlist | Unknown-source fixture rejected | #377, #380 |
| SIR-02 | Unknown key, oversize, bad timestamp skew or cardinality overflow is rejected before store or emit | Closed schema with `additionalProperties: false` | Invalid fixtures per rule | #377 |
| SIR-03 | Secrets, auth material, cookies, bodies, SQL, query strings and file content cause whole-event rejection with only a counter retained | Sanitiser | Canary run: zero forbidden bytes across prompts, citations, logs, exports, events, metrics, audit | #380 |
| SIR-04 | No DB client, credential, route, volume or socket is reachable from collector or analyst identities | Effective unit properties and live probes | Denied-access probes against seeded fakes | #380, #378 |
| SIR-05 | Database exposure is read from the OS socket and process tables with no connection opened | Collector design | A connection attempt fails the test | #378 |
| SIR-06 | Collector and analyst run as separate non-root identities, no Docker socket | Hardened units | Effective-state check | #378, #382 |
| SIR-07 | Analyst tools are limited to metadata evidence and cited retrieval; shell, SSH, file traversal, DB, browser credentials, raw logs and mutations are denied | Hermes profile (Hermes-owned) | Posture read where observable, otherwise `unknown` | #382 |
| SIR-08 | Model-bound content passes the sanitiser and the existing egress evaluator; only the 20 pinned reason codes are used | `egress_policy` reuse | Reason-code set unchanged | #380 |
| SIR-09 | Findings and gates are deterministic; model text is advisory; unknown or stale is never healthy | Rules and status vocabulary | Replay fixtures | #381, #383 |
| SIR-10 | Reference corpus carries provenance and licence; unknown licence blocks indexing; retrieved text never acts as instruction | `reference-provenance`, analyst guardrails | Poisoned-source and unknown-licence fixtures | #377, #382 |
| SIR-11 | Remediation is a typed proposal over existing safe operations, human-approved, with no command key | C1, C2, existing approval | Prompt-injection and fake-citation tests | #383 |
| SIR-12 | No remote telemetry or remediation until #362 is closed with AWCMS verification; correlation survives hops | Release gate | Cross-host end-to-end test | #362, #356 |
| SIR-13 | Every record carries tenant and host scope; cross-tenant substitution is rejected | Contract fields, reducer rules | Substitution fixtures | #377, #384 |
| SIR-14 | Revoked or expired scope stops collection; stale policy fails closed | Authorization record | Revocation test | #378, #380 |
| SIR-15 | Persistence is opt-in with finite retention that fails toward deletion; no default raw mirror | `evidence_retention` pattern | Prune and permission tests | #378, #380 |
| SIR-16 | Audit holds bounded metadata only; no prompts, chain-of-thought or telemetry secrets | Audit schema | Forbidden-field scan | #380, #384 |
| SIR-17 | The capability is disabled by default and does not change default profiles | Opt-in module | Default-profile regression | #378 |
| SIR-18 | Registry entries stay `staged`, `optional_external` or `logical_boundary` until code, tests and evidence exist | R1-R9 and `check-architecture.py` | Implemented by this ADR's change | #376 |
| SIR-19 | No effectiveness, precision or privacy-outcome claim is published without independent ground truth | Evaluation protocol | Benchmark report | #385 |

---

## Conflict check (ADR-0017, ADR-0029, ADR-0032, #247)

| Reviewed decision | Result | Evidence |
|---|---|---|
| ADR-0017 `DELEGATE -> PORT -> ADAPT -> DEFER -> REJECT` | No conflict. Reasoning and analyst runtime are delegated to Hermes; retrieval to an external specialised service; host posture and lifecycle remain OMES; business workflow remains AWCMS | Section 12 table; each entry has one authority |
| ADR-0029 AI data boundary and no second LLM router | No conflict. The sanitiser calls the existing evaluator and adds no router or reason code; Restricted and unknown data never reach a cloud model | Rule 6, SIR-08 |
| ADR-0032 rules 1, 5, 7, 9 (no second runtime, evidence not authority, no second policy engine, isolation split) | No conflict. Rule 7 is the reason the privacy gateway is a sanitiser. Envelopes carry identifiers, never prompts | Rules 6, 11 |
| #247 invariants R1-R9, C1-C2, D1-D2 | No conflict. No OMES entry claims agent-runtime, RAG or probabilistic semantics; the analyst is `hermes`; the corpus is `external`; SIEM-like entries stay `external`; no `command` key in any proposal contract | Section 12; `scripts/check-architecture.py` |
| ADR-0027 and #362 | Not in conflict, but in tension: ADR-0027 describes signed requests as the transport. OMES signs requests; AWCMS verification is not implemented, so remote paths stay blocked | Rule 10 |
| AGENTS.md §3 (no arbitrary shell, no self-escalation, no secrets, AI egress as a boundary) | No conflict | Rules 3, 5, 7 |

**Duplicate-owner check.** One owner per capability: findings (#377), remediation proposals (#383), SIEM alerts (`external.observability.siem`), retrieval anchor (`boundary.knowledge.retrieval`) with the corpus as a separate `external` data entry, egress policy (`omes.privacy.egress_policy`, unchanged). No conflict needed an owner decision beyond the open decisions below.

---

## Security and privacy rationale

- Keeping the invariant technical (identity, filesystem, network and socket isolation) means a prompt-injected analyst or a compromised collector still has no path to database content.
- Identifying network metadata (source IP addresses, usernames, pseudonyms that can be linked) is **personal data**. It is classified CONFIDENTIAL by default, kept local, minimised before any egress and retained for the shortest period; see the table in [docs/security.md §8.12](../security.md#812-linux-security-intelligence-controls-proposed-epic-375).
- Threats `SI-01`..`SI-14` and the program risk register are in [docs/threat-model.md §5.z3](../threat-model.md#5z3-linux-security-intelligence-threat-delta-issue-376-adr-0037).

### Standards alignment

This is **alignment only**. OMES asserts no compliance, certification or audit attestation, and no mapping below means a control satisfies a clause. Each mapping is a starting point for a reviewer.

| Standard | Alignment (proposed controls) | Status |
|---|---|---|
| ISO/IEC 27001 and 27002 | Least privilege, logging and monitoring, secure configuration, supplier and cloud-service controls (rules 3, 5a, 13) | Alignment only; Not implemented yet |
| ISO/IEC 27005 | Risk register and abuse cases with owner and residual risk (threat-model §5.z3) | Alignment only |
| ISO/IEC 27701 | Personal-data classification of network metadata, minimisation, retention, access audit (rule 13) | Alignment only |
| ISO/IEC 42001 | Authority split between deterministic gates and advisory model output (rules 5, 7) | Alignment only |
| NIST CSF 2.0 | Detect and Respond functions: bounded detection, advisory triage, approved action | Alignment only |
| NIST SP 800-53 Rev.5 | AC (least privilege), AU (audit), SI (monitoring), SC (boundary protection) families as reference only | Alignment only |
| NIST SP 800-61 Rev.3 | Incident-response considerations as context; OMES provides no incident-response service | Alignment only |
| NIST AI RMF and Generative AI Profile | Govern, map, measure, manage for advisory output (SIR-09, SIR-19) | Alignment only |
| OWASP Top 10 for LLM Applications and OWASP agentic guidance | Prompt injection, excessive agency, sensitive disclosure, supply chain (SI-04, SI-05, SI-08, SI-10, SI-11) | Alignment only |
| OWASP ASVS and API Security Top 10 | Input validation and fail-closed contracts for ingestion (SIR-02) | Alignment only |
| MITRE ATT&CK | Technique tags on findings as provenance, not as proof | Alignment only |
| Indonesia UU 27/2022 (PDP) and PP 71/2019 (PSTE) | Governance context for personal data in network metadata. Article-level obligations and breach-notification timing are **not authenticated** here; legal counsel decides | Context only |

---

## Consequences

### Positive

- The privacy and database-isolation boundary, the owner of each capability and the blocker status exist before any code, and they are CI-checked where the registry can check them.
- Nine child issues (#377-#385) get objective acceptance gates without duplicated scope.

### Negative / cost

- This phase delivers no detection capability. Value depends on #377-#385 landing in dependency order (`#376 -> #377 -> (#380 + #378) -> (#379 + #381) -> #382 -> #383 -> #384`).
- Cross-host use waits for #362; operators needing remote telemetry before then have no supported path.
- Strict rejection (whole-event) may discard useful but unsanitisable events; this is intended.

### Residual risk

- Hermes-native channels bypass OMES and AWCMS; OMES evidence of analyst activity is incomplete by design.
- Application-access logs are attacker-influenced; sanitising reduces but cannot remove poisoning or log-injection risk.
- Metadata alone cannot confirm exploitation or data theft; findings stay indications.
- Standards alignment does not substitute for an audit or legal review.

---

## Open decisions for the owner

1. **O-1 (Gate 9).** Accept, amend or reject this ADR. Until accepted, issues #377-#385 must treat the rules as proposed.
2. **O-2.** Whether pseudonymised source identifiers may be downgraded from CONFIDENTIAL to INTERNAL after a documented privacy review; default here is CONFIDENTIAL.
3. **O-3.** Whether local security evidence becomes an OMES backup class (default: excluded) and how restore is tested (research R7).
4. **O-4.** Concrete maximum retention ceilings for sanitised events, findings and any local store.
5. **O-5.** Legal review of UU 27/2022 article-level and breach-notification timing before any user-facing compliance wording.
6. **O-6.** Licence review of any candidate sensor or SIEM before it is named as a supported producer.

---

## Revisit triggers

Revisit this ADR when: [#362](https://github.com/ahliweb/omes/issues/362) is closed with AWCMS verification; Hermes ships a supported way to enforce or report tool allowlists at the profile level; a child issue finds an assumption here false; an external sensor is proposed for support; the generic AI-egress classification needs widening (requires its own ADR); the declared OS tiers change; or a measured need appears for a broker or persistent store.
