# Paperclip business-agent organization: reference evaluation
## Metadata
- Version: v1.0.1
- Last updated: 2026-12-09
- Changeset: tracking line updated after #430 closed (research complete); content unchanged.
- Status: research proposal; not an accepted ADR, implementation or gate approval.
- Tracking: [#430](https://github.com/ahliweb/omes/issues/430) (closed 2026-12-09 by owner decision: research complete; any isolated PoC needs a separate owner authorization and its own issue). Main baseline 01ffa4e0abe8ec46a01bc2295ecd8740241c4764. No amendment of ADR-0017/0029/0032, #247 or existing execution ownership. Independent reference, no affiliation.

## Disposition
| Pattern | Disposition | Existing owner / backlog |
|---|---|---|
| Goal/project/org/task management | DEFER external business planning only | no engineering issue mirror; GitHub remains authority |
| Coordinator/worker, session | DELEGATE | Hermes; #269/#270 |
| Durable intent/run reconciliation | REUSE/ADAPT evidence only | #271, existing host jobs separate from agent runs |
| Correlation | REUSE | #272 |
| ACP / tools | DELEGATE | #273; not a universal gateway |
| Policy and approval | REUSE | #274/#358, AWCMS domain approval |
| Budget and admission | ADAPT reference | #275; prove supported runtime data, no fake usage |
| Isolation | REUSE | #276, OS/network; Git worktree not sandbox |
| Mission Control | REUSE | #263/#277; no new renderer or task authority |
| Capability-scoped management | REUSE | #343/#344; supported native contract only |

Paperclip cannot be admitted as mandatory OMES module; do not implement another Hermes runtime, scheduler or host job engine. A separate lab service is a proposal requiring owner authorization. No direct local process adapter on host; do not reuse operational Hermes profiles.
## Evidence and limits
VERIFIED-SOURCE means read in a pinned source or official documentation, not runtime-tested. PROPOSED means design only; NOT_RUN means no executable test evidence; DEFERRED means do not implement without a later decision. Paperclip tag v2026.1202.0 (release notes dated 2026-12-02) is a research baseline, not an approved deployment or a guarantee of latest secure image. No source code/assets copied; MIT root license checked, transitive packages, bundled assets, trademark and provider terms require separate SBOM/license review. Node 24.11+/pnpm 9+ documented; Bun parity not established. No new Node service in existing AWCMS/Hermes runtimes. No installation, real-data test, deployment, or CI execution in this research.

## Cross-boundary invariants
Hermes owns agent execution, sessions, delegation, skills, model routing; OMES owns deterministic host/deployment evidence and recovery; AWCMS owns domain authorization, tenant, approval and domain side effects. GitHub owns engineering issues/PRs and Projects; external vendor state remains external. Paperclip can at most own business-only planning/task intent and its own runtime admission; it cannot approve AWCMS actions, serve as a shared product backend, or reassign host/runtime authority. Human owner controls admission, funds and external commitments. No new approval engine for existing actions, no dual-write task master. Restrict to public/synthetic business material; no personal, client-confidential, health or government data. Independent isolated service/DB/key, network default deny, no shared host mounts/credentials or Docker socket; disable unneeded connectors and deny MCP ingress including OAuth/discovery at edge; verify no direct listener bypass. Authenticated/private, never local_trusted on shared host. Fail closed when source or permission evidence absent.

## Hermes integration contract (candidate only)
| Concern | Source evidence and required test |
|---|---|
| Transport | hermes_gateway built-in, HTTP/SSE; not local CLI; use TLS/private route, reject remote plaintext; no direct public endpoint |
| Identity | provider credentials, Hermes API_SERVER_KEY, and Paperclip agent key are distinct; gateway key can invoke Hermes tools, not a scoped AWCMS token. Use dedicated isolated runtime and no shared secret. Test revocation, wrong principal and tool deny |
| Run | POST /v1/runs; persist opaque Paperclip run ID, Hermes run ID, request digest and credential-scope alias before side effect; retry identical request only within proved idempotency window |
| Idempotency | current Hermes docs: same key/body returns existing run, changed payload 409, scoped to credential/profile, retained 24h after last status update; confirm installed version. After window/ambiguous outcome reconcile or manual review, never blind rerun |
| Events | SSE plus polling fallback; deduplicate observed events, validate source, enforce freshness; connection loss is UNKNOWN, not failed or successful |
| Session | default candidate issue scope; run scope for stricter task separation; session key is not OS isolation; no reuse across companies; test foreign session refusal and serialized writers |
| Stop | request cancellation via supported API and independently confirm terminal state; external side effects cannot be undone by stop; reconcile before retry |
| Usage | adapter parses optional tokens/cost; missing not zero; separately compare provider invoice and budget reservations, cap before admission and pause unpriced work; no promise of exact zero overspend |

## Threat/control/acceptance register (all tests NOT_RUN)
| ID | Threat/evidence | Required control and reproducible negative test |
|---|---|---|
| T01 | DNS rebinding GHSA-x8hx-rhr2-9rf7; affected <0.3.1, patched field None; tag contains hostname guard/tests but does not prove fix | private authenticated, exact allowed host/trusted proxy, external ingress denied; reject unexpected Host/forwarded headers; compare direct and proxied routes |
| T02 | Cross-company key minting GHSA-47wq-cj9q-wpmp and IDOR GHSA-3xx2-mqjm-hg9x | two synthetic companies and credentials; cross-company list/get/mutate/key issuance/revocation all denied, no row/metadata leak |
| T03 | Import auth bypass GHSA-68qg-g8mg-6pr7, command injection GHSA-vr7g-88fq-vhq3 | disallow untrusted import, shell/process adapter, unsafe cleanup, plugins/skills; unauthorized requests rejected; sandbox canary outside workspace unchanged |
| T04 | Implicit privilege / inherited connector GHSA-gqqj-85qm-8qhf; malicious skills GHSA-w8hx-hqjv-vjcq | fresh auth stores, deny email/write tools, no inherited browser/OAuth/host credentials; synthetic attempted send denied and sink receives nothing |
| T05 | Approval attribution spoof GHSA-p7mm-r948-4q3q | actor from verified principal, typed approval bound to action digest + expiry, reject spoof/replay/changed payload, independent audit readback |
| T06 | Prompt/goal/memory injection and SSRF | retrieved text treated as data; allowlisted tools/destinations and typed args; deny cross-workspace, internal endpoints and egress; no log/transcript leakage |
| T07 | MCP always-on on authenticated valid URL since tag; old false ignored | restrict all MCP/OAuth/discovery ingress as appropriate at trusted proxy and block bypass; unauthorised/scope escalation/revoked grant denied |
| T08 | Unbounded cost, retry, concurrent work | reserve per-run and rolling caps before dispatch; hard stop on unknown/unpriced usage for pilot; concurrent race and lost-response test, no duplicate sink action |
| T09 | Runtime outage, stop, crash, stale projection | durable run correlation, reconcile independently; stop intent != confirmed stop; no false success; isolated restore drill with rotation |
| T10 | Supply-chain/license and data transfer | pin digest, SBOM, dependency/asset license scan, CVE/GHSA triage, classified egress and retention; unresolved critical/high applicable risk blocks admission |

## Proposed experiment and Go/No-Go
Phase 0: owner decision to authorize isolated PoC separately; pin both versions/digests, inventory tools/connectors, complete SBOM and threat review. Phase 1: offline/fixture tests and real isolated synthetic API tests, no existing fleet. Phase 2: public-only business research/content draft; coordinator plus two specialists, no publishing or customer contact. Phase 3: compare human baseline, single-agent Hermes and Paperclip-coordinated Hermes on the same 30 representative tasks (10 research, 10 content, 10 structured business analysis); randomized order, same inputs/model/provider/effort/limits, independent blinded reviewer and repeated runs if variance high. Record correctness against rubric, source validity, completion, human rework minutes, latency p50/p95, total cost including subscription allocation/infra/engineering, successful-task cost, duplicate effects and budget drift. No claims of productivity before evidence. Proposed targets: zero observed unauthorized/cross-domain effects, 100% action and run correlation on test cases, zero unclassified spend, verified recovery, median human rework reduction >=20% versus single agent with non-inferior rubric score; target not a measurement or guarantee. Reject if security gate fails, material quality regression, cost unjustified, or double authority. Otherwise owner decides continue/adjust/defer; production requires separate approved ADR, threat model, readiness/UAT/rollback and operator sign-off. Stop/disable dispatch, revoke dedicated credentials, export permitted evidence, reconcile open runs and restore verified baseline; no destructive rollback of external effects.

## Assurance mapping (not certification)
ISO/IEC 42001 and 23894: AI ownership/risk/impact/evaluation; 27001/27002/27005: access, suppliers, risk and audit; 27017/27018/27701: cloud responsibility/privacy/processor; 27034: secure application lifecycle; 15408: scoped security requirements, no Common Criteria claim; ISO/IEC 20000-1 and ISO 22301: incident/change/service continuity and tested recovery. Confirm applicable edition in ISO catalogue before formal assessment. NIST AI RMF Govern/Map/Measure/Manage and AI 600-1; OWASP agentic risks including goal hijack, tool abuse, identity, supply chain, memory poisoning, inter-agent trust, cascading failure and human oversight. UU PDP 27/2022 (processing record, high-risk impact assessment, incident reporting, processor and cross-border transfer), PP 71/2019 and UU ITE as amended: legal assessment before any real personal data; no assumption of compliance. Each control maps to owner, test, dated evidence and SOP/monitoring.

## Sources (checked 2026-12-05)
- [Release](https://paperclip.app/changelog/v2026.1202.0/) / [tag notes](https://github.com/paperclipai/paperclip/blob/v2026.1202.0/releases/v2026.1202.0.md), [MIT](https://github.com/paperclipai/paperclip/blob/v2026.1202.0/LICENSE), [development](https://github.com/paperclipai/paperclip/blob/v2026.1202.0/doc/DEVELOPING.md).
- [Hermes adapters](https://github.com/paperclipai/paperclip/blob/v2026.1202.0/packages/adapters/hermes/README.md), [onboarding](https://github.com/paperclipai/paperclip/blob/v2026.1202.0/doc/HERMES_GATEWAY_ONBOARDING.md), [gateway implementation](https://github.com/paperclipai/paperclip/blob/v2026.1202.0/packages/adapters/hermes/src/gateway/server/execute.ts), [unit tests](https://github.com/paperclipai/paperclip/blob/v2026.1202.0/packages/adapters/hermes/src/gateway/server/execute.test.ts).
- [Hermes API](https://hermes-agent.nousresearch.com/docs/user-guide/features/api-server) (living documentation; verify installed version).
- [Deployment modes](https://github.com/paperclipai/paperclip/blob/v2026.1202.0/doc/DEPLOYMENT-MODES.md), [permissions](https://github.com/paperclipai/paperclip/blob/v2026.1202.0/doc/agent-permission-defaults.md), [public MCP](https://github.com/paperclipai/paperclip/blob/v2026.1202.0/doc/public-mcp.md), [budget implementation](https://github.com/paperclipai/paperclip/blob/v2026.1202.0/server/src/services/budgets.ts), [advisories](https://github.com/paperclipai/paperclip/security/advisories).
- [Cemri et al., NeurIPS 2025, Why Do Multi-Agent LLM Systems Fail?](https://proceedings.neurips.cc/paper_files/paper/2025/hash/b1041e52d3be19f0a9bc491657488e4a-Abstract-Datasets_and_Benchmarks_Track.html) / [arXiv](https://arxiv.org/abs/2503.13657).
- [NIST AI RMF](https://www.nist.gov/itl/ai-risk-management-framework), [NIST AI 600-1](https://doi.org/10.6028/NIST.AI.600-1), [OWASP Agentic Top 10](https://genai.owasp.org/top-10-for-agentic-applications-2026/), [ISO/IEC 23894:2023](https://www.iso.org/standard/77304.html), [UU PDP](https://peraturan.bpk.go.id/Details/229798/uu-no-27-tahun-).

## Handoff
Existing issues retain scope and state; research can inform #269, #343, #344 and #277, not close them. Proposed sanitized external observation only after authoritative source contract, schema validation, provenance and independent tests. No new endpoint or dependency in this PR.
## Changelog
2026-12-09 v1.0.1 — tracking line: #430 closed as research complete; no content change.
2026-12-05 v1.0.0 — initial source review and bounded recommendation.
