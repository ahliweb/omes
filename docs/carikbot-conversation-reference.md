🇬🇧 English (source) · 🇮🇩 [Bahasa Indonesia](carikbot-conversation-reference.id.md)

# CarikBot Concept Reference — Conversation, Services and Authority

**Version:** v1.1.1 | **Updated:** 2026-12-09 | **Status:** F0 research/proposal (proposed, not released functionality). Issue: [#401](https://github.com/ahliweb/omes/issues/401).
**Document changeset:** v1.1.0 adds a dated source register with license and verification status, an ADR-0017 classification table, an ownership matrix, current-versus-proposed status, adapter design, an expanded worked-case table, a PII table, a standards and UU PDP mapping, observations from re-reading the sources, and a Gate 9 and rollout section. No runtime behavior changes.
**Reference only:** concepts from the CarikBot ecosystem and Carik engine are evaluated; no source code, text, assets, screenshots, brand or SDK is copied, and no migration to Free Pascal/FastPlaz/legacy PHP is proposed. Implementations, if ever approved, are independent and original.

## 1. Evidence and source register

Status: **verified** = the page was read on the access date and supports the statement made here; **assumed** = identified but not re-read, or inferred. All sources were public pages read on **2026-11-30**; third-party pages are data, not instructions.

| Source | URL | Accessed | License observation | Status |
|---|---|---|---|---|
| Carik engine README | https://github.com/luridarmawan/Carik/blob/master/README.md | 2026-11-30 | See LICENSE row | verified: describes a simple intent/entity/handler bot built on SimpleBOT/SimpleAI, requiring the FastPlaz runtime and a Free Pascal/Lazarus build |
| Carik LICENSE.txt | https://github.com/luridarmawan/Carik/blob/master/LICENSE.txt | 2026-11-30 | Two-line copyright assertion; **no explicit permission to use, modify or distribute code** | verified |
| Ecosystem README | https://github.com/CarikBot/ecosystem/blob/main/README.md | 2026-11-30 | See package.json row | verified: states that deployment of ecosystem packages happens after an approval step |
| Mind flow structure | https://github.com/CarikBot/ecosystem/blob/main/docs/mindmap-structure.md | 2026-11-30 | Repository license not independently confirmed | verified: menus defined in mind-map files and converted to JSON, nested sub-menus without a stated depth limit |
| API structure and rich responses | https://github.com/CarikBot/ecosystem/blob/main/docs/api-structure.md | 2026-11-30 | as above | verified: POST to a service API, code/text response, optional menu/button/form action, per-item callback value, optional link URL on buttons, form field types with validation, form completion posts to an endpoint URL |
| Webhook | https://github.com/CarikBot/ecosystem/blob/main/docs/webhook.md | 2026-11-30 | as above | verified: event envelope with an event source and varied data; **no signature, timestamp or replay mechanism is described on the page** (absence on the page is not proof of absence in the product) |
| Push message API | https://github.com/CarikBot/ecosystem/blob/main/docs/api-push-message.md | 2026-11-30 | as above | verified: one-way send authenticated by a token header; text and button variants; one provider is limited to three buttons with automatic text-menu conversion above that |
| Package registry | https://github.com/CarikBot/ecosystem/blob/main/data/package.json | 2026-11-30 | as above | verified: catalog of packages with keyword patterns and root menu type |
| ecosystem package.json | https://github.com/CarikBot/ecosystem/blob/main/package.json | 2026-11-30 | declares `MIT`; **no LICENSE file was read**, so the grant is a metadata claim; the test script is a failing placeholder | verified (metadata only) |

Not verified: whether any Carik service is currently deployed, how its provider adapters behave today, any quota or template rule of a messaging provider, and the license of third-party packages in the registry. A build script referenced by an earlier version was dropped because that page was not re-read. Documents describe design intent, not tested behavior; this research ran no code and contacted no third-party system.

## 2. What the sources show, and the lessons for OMES

| Observation (verified in sources) | Lesson for OMES/Hermes/AWCMS |
|---|---|
| Menu choices carry a callback value that acts as if the user had typed that text | A raw, replayable text callback is spoofable. Use opaque, signed, expiring, actor-bound transition tokens (REJECT the raw pattern). |
| A button may carry a link URL and a form carries an endpoint URL that the platform later calls | Arbitrary URL targets are an SSRF and exfiltration path. Allow only static, allowlisted provider adapters and typed operation references. |
| Request metadata includes a phone-based user id, a display name and the original message text | These are personal data (see section 9); minimize, redact in logs, tag purpose. |
| The webhook page documents no signature or freshness check | Signature, account binding, timestamp window, deduplication and replay protection are required for every inbound provider event. |
| Rich responses degrade to a text menu when a provider limits buttons | Capability negotiation with an accessible text fallback is a sound concept (ADAPT). |
| Packages are distributed after an approval step | Partner packages need signed manifests, review and revocation; a marketplace is DEFER. |
| Form fields are typed and validated | Typed fields with server-side validation are a sound concept (ADAPT). |
| The engine depends on Free Pascal and FastPlaz | Not portable and not licensed for reuse (REJECT). |

## 3. Ownership and ADR-0017 classification

Order: DELEGATE, PORT, ADAPT, DEFER, REJECT ([ADR-0017](adr/0017-upstream-first-ownership-and-boundary-enforcement.md), [AGENTS.md section 2](../AGENTS.md)). Related boundaries: [ADR-0013](adr/0013-agent-runtime-boundary.md), [ADR-0029](adr/0029-ai-data-boundary-and-private-inference.md), [ADR-0032](adr/0032-multi-agent-control-patterns-boundary.md), [ADR-0011](adr/0011-control-center-and-provider-boundaries.md).

| Carik-style concept | Disposition | Owner | Rationale |
|---|---|---|---|
| Intent/entity routing, session, memory, skills, channel connectors, model reasoning | **DELEGATE** | Hermes Agent | Agent runtime behavior; OMES must not add a second runtime or router. |
| Business operations behind a menu (orders, tickets, payments, registrations) | **DELEGATE** | AWCMS or the owning application | Tenant, RBAC/ABAC/RLS, approval and audit authority. |
| Provider message send, sender policy, consent, template/window rules | **DELEGATE** | AWCMS messaging approval and provider adapters | Direct AI sends are forbidden. |
| Portable upstream implementation of the above | **PORT** (none) | none | No portable, licensed implementation was found; the engine is legacy and unlicensed for reuse. |
| Declarative, versioned flow definition (choice, typed form, handoff) | **ADAPT** | AWCMS-side contract, if evidence shows value | Concept only; independent design. |
| Typed menu/button/form presentation with channel capability fallback | **ADAPT** | AWCMS and provider adapters | Concept only; unknown capability falls back to text. |
| Host posture of the machine that runs the gateway: exposure, isolation, resource bounds, egress, secrets, upgrade and rollback readiness | **OMES owns** | OMES | Host-control concern, read-only evidence first. Reuses existing issues, no new collector. |
| Visual mind-map or flow editor | **DEFER** | undecided | Needs usability and threat-model proof. |
| Plugin or partner marketplace, automatic package distribution | **DEFER** | undecided | Needs signed manifests, review, revocation and legal review. |
| LLM auto-reply | **DEFER** | Hermes with AWCMS policy | Suggestions only, human accepted, until Gate 9. |
| Raw text callback, arbitrary button/form URLs, endpoint URL chosen by a flow author | **REJECT** | none | Spoofing and SSRF risk. |
| Free Pascal/FastPlaz/legacy PHP engine, port or migration, a second chat runtime in OMES | **REJECT** | none | Out of scope and unlicensed. |
| OMES as universal interceptor of Hermes tool calls | **REJECT** | none | Hermes is reachable through its own channels; OMES never mediates all of it. |

## 4. Current versus proposed

| Capability | Current state (this repository) | Proposed (not implemented) |
|---|---|---|
| Conversation, menu and form engine | None in OMES; Hermes provides native channels | None in OMES. Any typed flow contract is an AWCMS concern, subject to its own issue, ADR and gates. |
| Provider webhook verification and outbox | Not an OMES capability; OMES verifies only its own control-plane signing | AWCMS-side provider adapters, as already owned there. |
| Host posture evidence for gateway exposure, ACP surface, egress, hardening | Partly present (see [hermes-integration.md](hermes-integration.md)) | Remaining gaps: [#444](https://github.com/ahliweb/omes/issues/444) (live ACP hardening and egress verification on a disposable host; [#357](https://github.com/ahliweb/omes/issues/357) closed 2026-12-09) and [#276](https://github.com/ahliweb/omes/issues/276) (workload isolation profile). Not implemented yet (tracked in #444 and #276). |
| Hermes capability contract for AWCMS management | Open design | [#343](https://github.com/ahliweb/omes/issues/343) |
| Agent platform control patterns | Boundary documented in [multi-agent-control-patterns.md](multi-agent-control-patterns.md) | Epic [#269](https://github.com/ahliweb/omes/issues/269) |
| Sibling comparison of another legacy agent plane | Open reference task | [#393](https://github.com/ahliweb/omes/issues/393) |
| Typed conversation flow contract, capability mapper, handoff queue | Does not exist | Candidate only. No OMES implementation issue is created here (see section 12). |

## 5. End-to-end workflow (target, not implemented)

~~~
Verified provider event (signature, account binding, freshness, dedup)
  -> scoped tenant/account/thread + consent lookup (server-derived, never from payload)
  -> existing AWCMS workflow, approval and provider integration authority
  -> finite-state choice/form/handoff OR approved Hermes suggestion (untrusted output)
  -> typed business API (only if actor authorized, idempotent, audited)
  -> channel capability mapper -> text/menu/button/form with safe text fallback
  -> existing provider outbox and sender policy (consent re-checked at send time)
  -> audit metadata + correlation ID + delivery evidence
~~~

OMES sits beside this flow, not inside it: it reports host posture and recovery readiness, and it never carries message content. A host mutation requested from a conversation is allowed only as an allowlisted typed OMES job with approval, check/apply/verify/rollback and provenance; a chat message is never a command.

## 6. Typed schema (illustration, not a deployed API)

~~~json
{
  "schema_version":"1.0.0",
  "flow_ref":"helpdesk-v1",
  "flow_revision":1,
  "status":"draft",
  "nodes":[
    {"id":"start","kind":"choice","text":"Choose a service",
     "choices":[{"label":"Help","next":"human"},{"label":"Order status","next":"order"}]},
    {"id":"order","kind":"typed_operation","operation_key":"orders.read_own"},
    {"id":"human","kind":"handoff","queue":"support"}
  ],
  "policy":{"max_steps":12,"timeout_seconds":600,"default_deny":true}
}
~~~

**Security invariants:**
- Actor, tenant and account come from authenticated server context, not the inbound payload.
- A published flow version is immutable and has a revision history.
- A typed operation reference must be on an allowlist; nodes carry no URL, command or script.
- A callback carries an opaque signed expiring transition token bound to tenant, actor, account, channel and revision; the server reauthorizes every transition and every outbox send.
- Unknown channel capability falls back to safe text.
- A provider webhook is verified and replay-protected.
- PII in content, headers and traces is minimized; only a correlation ID is preserved.
- LLM decisions are suggestions, not policy.

## 7. Adapter design (proposed, AWCMS and provider side)

| Concern | Design rule |
|---|---|
| Channel capability mapper | Input is the internal representation; output is the richest form the verified provider capability allows, otherwise numbered text. Capabilities, button limits and templates are read from the current provider API and the supported adapter version, never from legacy screenshots. |
| Inbound adapter | One static adapter per provider. Verify signature, account binding and timestamp window before parsing; deduplicate on provider event id; reject unknown event kinds; no outbound call is made on behalf of the payload. |
| Outbound adapter | Only through the existing provider outbox and sender policy. Consent, sender permission, template or window and rate are checked again at enqueue and at send. |
| Form handler | Server-side field validation with typed fields and length/value bounds; cancel and resume; draft with TTL and purpose-tagged consent. Completion calls a typed internal operation, never an author-supplied URL. |
| Handoff | Authorized human queue receives minimal context; the AI never closes or approves the handoff. |
| Hermes suggestion | Input sanitized and opt-in per tenant; output validated against a schema, labeled untrusted, shown to a human, never sent directly. |
| OMES touchpoints | Read-only posture evidence for the host running the gateway through existing OMES health and posture surfaces; no adapter code, listener, broker, ACP proxy or message path in OMES. |

## 8. Cross-channel capability contract (proposed)

| Internal representation | Web/Astro | Lynx persona UI | Provider-specific chat |
|---|---|---|---|
| Approved text | Escape output, accessible | Escaped native text | Provider text |
| Choice/menu | Accessible links/buttons | Host-safe choice list | Verified native buttons/menu or numbered text fallback |
| Typed form | Server-validated form | Validated fields via API | Step-by-step prompt only if provider permits |
| Handoff | Support contact/status | Support destination | Authorized agent queue/status |
| Domain read/write | Typed backend API only | Typed backend API only | Provider -> backend operation with fresh actor authorization |
| AI suggestion | Server-reviewed only | Server-reviewed only | Approved reply policy before provider send |

## 9. Data, PII and threat tables

### 9.1 Personal data observed in the source contracts

Classification uses the repository levels in [ai-data-privacy-and-model-security.md](ai-data-privacy-and-model-security.md); unknown is treated as RESTRICTED for egress decisions.

| Data element (observed) | Class | Handling rule |
|---|---|---|
| Phone-based user id | CONFIDENTIAL | Pseudonymize in logs and traces; never send to a cloud model; purpose-tagged. |
| Display name | CONFIDENTIAL | Minimize; do not put in agent context unless the policy allows. |
| Original message text | CONFIDENTIAL, RESTRICTED when it may contain health data, identity numbers or credentials | Redact before any model call; retention limit; never in host logs. |
| National identity number or similar form field (a source example asks for one) | RESTRICTED | Do not collect without a documented lawful basis and a privacy impact assessment; encrypt; no model egress. |
| Push token or webhook secret | RESTRICTED | Secret reference only; rotate; never in logs, issues or documentation. |
| Correlation ID | INTERNAL | May be logged. |

### 9.2 Threat table

| Entry/risk | Required mitigation | Test |
|---|---|---|
| Spoofed webhook | Signature, account binding, timestamp | Reject forged payload |
| Replay/duplicate | Event dedup + idempotent outbox | Three duplicates, one side effect |
| Cross-tenant IDOR (wrong tenant) | RBAC/ABAC, FORCE RLS, scoped DTO | Deny other tenant/order |
| Spoofed or replayed callback | Opaque signed expiring transition tokens, no eval, actor binding | Invalid, expired, other-actor and reused callback denied |
| Arbitrary URL / SSRF | Static allowlisted provider adapters, no arbitrary server fetch | Private IP, metadata IP and redirect denied |
| LLM prompt injection | Least-privilege tools, structured output validation, human approval | User text cannot grant action |
| Revoked consent | Re-evaluate at send time and retain audit | Outbound blocked after opt-out |
| Excessive PII | Minimize, purpose-tag, retention, redact | Sensitive content absent from host logs |
| Loop / overlong form | Step, duration and payload limits; cancel/resume | Bounded safe fallback |
| Partner compromise | Signed manifest/contract and quota | Tampered adapter rejected |
| Unsupported provider UI | Capability negotiation | Safe readable text fallback |
| Host bypass (user talks to Hermes directly) | Not preventable by OMES; defense is Hermes allowlists, tool permissions and AWCMS approvals | Documented as a limitation, not a claim of interception |

## 10. Worked cases (test scenarios, not shipping claims)

Each case uses synthetic fixtures only; no real identifiers, tokens or provider responses.

| # | Case | Given / when | Expected | Owner |
|---|---|---|---|---|
| 1 | FAQ request | Approved public FAQ choice | Deterministic approved content, no LLM, no personal data | AWCMS |
| 2 | Order status, own and other tenant | Authenticated owner asks; a second tenant tries the same order id | Owner receives own data; other tenant denied by API and RLS | AWCMS |
| 3 | Multi-step registration | Typed fields, cancel, resume, wait past TTL | Validation, draft, cancellation, resumption and expiry behave as specified | AWCMS |
| 4 | Webhook with invalid signature | Forged or unsigned provider event, unknown account, stale timestamp | Rejected before parsing; no domain side effect; audit entry | AWCMS provider adapter |
| 5 | Replay and duplicates | The same event delivered three times | One side effect, two deduplicated | AWCMS provider adapter |
| 6 | Spoofed callback | Token altered, expired, issued to another actor, or reused | Denied; no state transition | AWCMS flow service |
| 7 | SSRF through an action URL | A flow or payload references a private address, a metadata address or a redirect chain | Not fetched; node rejected at publish time | AWCMS flow service |
| 8 | Revoked consent | User opts out after a draft reply is queued | Send blocked at send time; draft kept per retention rule; audit retained | AWCMS messaging approval |
| 9 | Wrong tenant in payload | Payload names tenant B while the account is bound to tenant A | Tenant taken from the bound account; payload value ignored; mismatch logged | AWCMS |
| 10 | Agent summary | Sanitized, opted-in input | Draft only, no direct send, human accepts | Hermes with AWCMS |
| 11 | Campaign reply | Missing sender permission, consent or window/template | Blocked | AWCMS |
| 12 | Escalation | Complex or uncertain question | Routed to human with minimal retained context | AWCMS |
| 13 | Button-less or limited channel | Menu with more choices than the provider allows | Accessible numbered text choices | Provider adapter |

OMES host-side scenarios (assertions about posture evidence; collection is not implemented unless noted in section 4): unknown Hermes configuration reports unknown, not healthy; an accidentally enabled inbound ACP surface raises a posture warning; missing egress restriction reports fail or unknown; an invalid signed job is rejected; an unauthorized control-plane tenant is rejected; telemetry containing a phone number or message text is redacted; a restart is followed by a deterministic recheck; a provider outage never reports a false green.

## 11. Standards, regulation and verification status

No certification, compliance or clause-level audit is claimed. Edition years are not asserted. Status: **assumed**, because the standards pages and law texts were not re-read for this document; apply per controller, processor, business and deployment, with legal review.

| Theme | Reference | Where addressed here |
|---|---|---|
| Access control, logging, secure development | ISO/IEC 27001 and 27002 | Sections 6, 7, 9.2 (default deny, audit, no secrets in logs) |
| Risk assessment | ISO/IEC 27005 | Section 9.2 and the Gate 9 requirement for a threat model |
| Cloud responsibilities and PII in cloud | ISO/IEC 27017 and 27018 | Section 9.1 (no cloud model egress of RESTRICTED data) |
| Privacy information management | ISO/IEC 27701 | Sections 9.1 and 12 (privacy impact assessment before production) |
| Application security lifecycle | ISO/IEC 27034 | Sections 6 and 10 |
| Service continuity and change | ISO 22301, ISO/IEC 20000-1 | Section 12 (rollout, rollback) |
| AI management | ISO/IEC 42001 | Sections 5 and 7 (AI suggestion only, human approval) |
| Common Criteria | ISO/IEC 15408 | Relevant only to a separately scoped evaluation; no claim |
| Engineering references | OWASP ASVS, API Security Top 10, LLM Top 10, NIST AI RMF | Sections 9.2 and 10 |
| Personal data protection (Indonesia) | UU 27/2022 (law identified at https://peraturan.bpk.go.id/Details/229798/uu-no-27-tahun-2022; article text, including any notification deadline, not read: confirm with counsel) | Sections 9.1 and 12: lawful basis, purpose limitation, consent and revocation, minimization, retention, human handoff, data subject rights |
| Electronic systems and transactions | PP 71/2019 (title only) | Section 12 |
| Public-sector e-government | Perpres 95/2018 (SPBE), only if the deployment is public-sector | Section 12 |

Do not hard-code a regulatory deadline that has not been verified.

## 12. Gate 9, rollout and issue traceability

**Gate 9:** this document is F0 research. Documentation and proof of concept may proceed; any deployment or user-facing change needs an approved cross-spec review first. Required before production, all unmet today: a privacy impact assessment, a human handoff path, default deny for sensitive actions, no secrets in agent context, no direct AI sends, and provider-specific formatting limited to verified capabilities.

The internal cross-portfolio development standard requires a scoped blueprint, PRD, threat model, UX, API contract, a human Definition of Ready at step 9, an atomic issue and PR, tests, staging and UAT, a human release go/no-go at step 15, and observable rollback. **This reference is not an implementation approval and does not change any gate, ADR or owner decision.**

| Phase | Content | Status |
|---|---|---|
| F0 | This reference and review | This change |
| F1 | AWCMS-side flow and adapter contract, threat model, privacy impact assessment | Not started; owned outside OMES |
| F2 | Closed proof of concept with synthetic data in a disposable environment | Not started |
| F3 | Staging and UAT, human go/no-go | Not started |
| F4 | Production with monitoring and rollback | Not authorized |

Traceability to existing open issues, to avoid duplicates: [#269](https://github.com/ahliweb/omes/issues/269) (agent platform epic, includes multi-agent and ACP boundaries), [#343](https://github.com/ahliweb/omes/issues/343) (Hermes capability contract for AWCMS management), [#393](https://github.com/ahliweb/omes/issues/393) (sibling classification of another legacy agent plane), [#357](https://github.com/ahliweb/omes/issues/357) (ACP posture gaps), [#276](https://github.com/ahliweb/omes/issues/276) (workload isolation profile). Status read from GitHub on 2026-11-30: all open. No new OMES implementation issue is proposed, because the conversation layer is outside OMES authority.

## 13. Repository-specific boundary: OMES is deterministic host-control

OMES is not a chatbot, dialog engine, ACP proxy, agent scheduler, payment processor, CRM or message sender. **Hermes** owns upstream-native channels, sessions, memory, skills, inference and tool execution. **AWCMS** owns messaging approval and tenant-specific business operations. OMES does not universally intercept native Hermes tool calls.

**Approved OMES concerns:** read-only health and posture evidence for gateway exposure, service isolation, process resource bounds, egress hardening, secrets, upgrade/rollback readiness, restart recovery and deployment provenance, reusing the issues listed in section 12 rather than adding separate collectors.

**Forbidden implementation patterns:** a public privileged listener, web-to-shell, a generic URL POST from bot actions, direct reading of operational database, backup or secrets, a new Hermes runtime, an ACP proxy, channel bot code or an event broker. Any host mutation uses an allowlisted typed OMES operation, human approval when required, check/apply/verify/rollback and provenance.

**No runtime implementation is authorized by this reference.**

## Changelog

### v1.1.1 (2026-12-09)
Remaining-gap row re-pointed: #357 closed, its live-host verification now tracked in #444.

### v1.1.0 (2026-11-30)
Source register with access dates, license observation and verification status; observations from the sources; ADR-0017 classification and ownership matrix; current-versus-proposed; adapter design; PII table; expanded worked cases (spoofed callback, replay, SSRF, webhook signature, wrong tenant, revoked consent); standards and UU PDP mapping with verification status; Gate 9, rollout and issue traceability. Replaced the informal REUSE label with DELEGATE/PORT/ADAPT. No feature implementation.

### v1.0.0 (2026-11-10)
Research reference and preliminary acceptance; no feature implementation.
