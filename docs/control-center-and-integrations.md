# OMES Control Center and External Integrations

> Status: normative for the web control-plane and provider integrations, tracked in [milestone `Domain and Integration Services`](https://github.com/ahliweb/omes/milestone/8), issues [#89](https://github.com/ahliweb/omes/issues/89)–[#102](https://github.com/ahliweb/omes/issues/102), and epic [#195](https://github.com/ahliweb/omes/issues/195).
>
> The **web Control Center now exists**, but not in this repository: the `omes_control` module, its owner/operator API and its `/admin/omes/*` screens are implemented canonically in `ahliweb/awcms` (eight originally under epic #195; the verified baseline was 14 screens and Mission Control is the 15th, see §11.1 and [ui-ux-design-system.md §5](ui-ux-design-system.md#5-screen-inventory-and-specifications) and [control-center-release-closeout.md](control-center-release-closeout.md)). This repository still contains no web GUI code — it owns the versioned contracts, the job runner, and the outbound pull worker.
>
> This document does **not** claim that the billing service, registrar adapters, or GitHub adapter exist anywhere. Every unimplemented capability is explicitly tracked in §11 and §11.2.

## 1. Purpose and boundary

OMES may provide a web-based **Control Center** based on the AWCMS/awcms-one foundation. The Control Center is an operator and customer-facing control plane for:

- tenants, users, and permissions;
- service catalog, subscriptions, invoices, and entitlements;
- server and deployment inventory;
- idempotent OMES control jobs;
- health/readiness evidence;
- backup and rollback requests;
- domain orders and provider reconciliation;
- GitHub repository and deployment metadata;
- support and operational reporting.

The Control Center does not replace the three existing authorities:

| Concern | Authority |
|---|---|
| Host installation, service lifecycle, hardening, backup, rollback, compatibility, and provenance | OMES |
| Agent reasoning, messaging, sessions, memory, skills, delegation, and model/provider routing | Hermes Agent |
| Tenant, customer, catalog, subscription, invoice, payment, entitlement, and portal state | Control Center/AWCMS, when implemented |
| Registrar state | Cloudflare Registrar or SRS-X |
| DNS state | The selected DNS provider |
| Repository, workflow, release, and deployment observations | GitHub |
| Delegated Coolify resource state | Coolify for the external resource; OMES for logical intent and policy |

Under [ADR-0017](adr/0017-upstream-first-ownership-and-boundary-enforcement.md) and issue [#171](https://github.com/ahliweb/omes/issues/171):
- OMES core modules (`agent`, `jobs`, `health`, `provenance`, `architecture`) must never import or depend directly on commercial/domain modules (`content`, `domains`, `billing`).
- The Control Center must never execute arbitrary shell commands; mutations are restricted to typed, allowlisted OMES jobs.
- Domain-level content orchestration is decoupled from OMES core under [ADR-0024](adr/0024-content-workflow-boundary-and-migration.md) ([#179](https://github.com/ahliweb/omes/issues/179)); content publishing intent, business approvals, and records transition to AWCMS Control Center, while reasoning and browser automation transition to Hermes Agent.
- The Control Center must never become a second Hermes runtime, arbitrary remote shell, or replacement for the OMES local recovery path.

### 1.1 UI/UX Design System and Screen Architecture
Under [ADR-0023](adr/0023-control-center-ui-ux-design-system.md) and [docs/ui-ux-design-system.md](ui-ux-design-system.md), the Control Center UI/UX baseline is governed by a canonical 9-screen architecture and interactive prototype in [`ui/control-center/index.html`](../ui/control-center/index.html). The interface establishes two-role RBAC (`Owner` approval gate vs `Operator` proposal), allowlisted operation runner drawer (`Cmd+K`), dark high-density styling (`#0E1216`), and dedicated screens for fleet overview, servers/drift, deployments, operations/jobs, Hermes orchestration, health, backup, audit, and pull-worker enrollment.

The prototype in this repository is a non-functional design reference. The functional screens are implemented upstream in `ahliweb/awcms`: verified on 2026-10-02 against `ahliweb/awcms` `main` (`76f5ded`), the baseline is exactly **14** `/admin/omes/*` screens — eight under [#200](https://github.com/ahliweb/omes/issues/200) and [#201](https://github.com/ahliweb/omes/issues/201), the enrollment-token management screen under [#233](https://github.com/ahliweb/omes/issues/233), AI Privacy under [#232](https://github.com/ahliweb/omes/issues/232), and Hermes, Live Orchestration, Architecture, and Hermes Repository Progress under [#246](https://github.com/ahliweb/omes/issues/246)/[#249](https://github.com/ahliweb/omes/issues/249) (§11.1; the canonical route table is in [docs/ui-ux-design-system.md](ui-ux-design-system.md) §5). The additional 3D Mission Control workspace ([ADR-0031](adr/0031-mission-control-compositional-projection.md), epic [#263](https://github.com/ahliweb/omes/issues/263)) is a composition over these screens, not a replacement, and has **shipped** in `ahliweb/awcms` as the 15th screen (PRs [#880](https://github.com/ahliweb/awcms/pull/880), [#881](https://github.com/ahliweb/awcms/pull/881), [#882](https://github.com/ahliweb/awcms/pull/882); §11.1). The redesign of the prototype driven by v1 contract fixtures **shipped** in commit `0820e6e` (PR [`ahliweb/omes#212`](https://github.com/ahliweb/omes/pull/212), closing [#211](https://github.com/ahliweb/omes/issues/211)); `ui/control-center/index.html` on `main` is now the v2, fixture-generated prototype (see [docs/ui-ux-design-system.md](ui-ux-design-system.md)).


## 2. Component model

```text
Browser / operator / customer
             │ HTTPS
             ▼
     AWCMS-based Control Center
     - identity and tenant scope
     - catalog and billing
     - approvals and audit
     - portal and reports
             │ versioned API/events
             ▼
       OMES Control API / job boundary
       - allowlisted operations
       - idempotency and correlation
       - preflight/plan/apply/verify
       - desired/observed reconciliation
             │ local socket, mTLS, or pull worker
             ▼
          OMES installation
          - systemd
          - rootless Compose
          - optional Coolify adapter
             │
             ▼
       Hermes runtime and host services

Control Center provider adapters:
  ├── Cloudflare Registrar + Cloudflare DNS
  ├── SRS-X Registrar and optional DNS/DNSSEC
  └── GitHub App / webhooks / Actions observations
```

The production implementation must prefer an authenticated local or pull-based OMES boundary over exposing a privileged host API to the public internet. A CMS request must never translate directly into an arbitrary shell command.

## 3. Integration contract

The versioned boundary is owned by issue [#89](https://github.com/ahliweb/omes/issues/89). The first implementation must define:

- tenant and resource scope;
- authenticated actor or service identity;
- operation name from an allowlist;
- target resource identity;
- desired state or provider action;
- correlation ID;
- idempotency key;
- contract version;
- timeout and retry class;
- sanitized outcome;
- observed state and evidence reference.

A mutation follows this shape:

```text
request
  → authenticate and authorize
  → validate tenant and target
  → check idempotency
  → create audited job
  → preflight / plan
  → approval where required
  → execute one allowlisted operation
  → verify provider/host state
  → reconcile desired and observed state
  → emit result and audit event
```

The external provider is never called inside the database transaction that creates the order, invoice, or job. The database records intent and the outbox/job runner performs the external call.

## 4. Idempotent job rules

Issue [#90](https://github.com/ahliweb/omes/issues/90) owns the job contract. All provider and deployment operations must:

- have an idempotency key;
- return the original result for a replayed request;
- distinguish queued, running, succeeded, failed, cancelled, expired, and rolled-back states;
- classify errors as retryable, non-retryable, or action-required;
- record actor, tenant, target, operation, correlation ID, and timestamps;
- redact secrets and sensitive provider responses;
- verify the target after a mutation;
- never report an unknown timeout as success;
- preserve a manual fallback path when provider capability is absent.

A provider request that may already have been accepted must not be retried blindly. The adapter must first reconcile the provider-side operation or require an operator action.

### 4.1 Outbound Pull-Worker Transport (ADR-0027, issue #192)

Under [ADR-0027](adr/0027-control-center-pull-worker-transport.md) and issue [#192](https://github.com/ahliweb/omes/issues/192), OMES implements an outbound-only pull-worker transport (`omes worker` / `lib/omes/py/jobs/worker.py`) connecting managed nodes to the AWCMS Control Center.

Key properties:
- **Zero Inbound Attack Surface**: Nodes maintain zero listening ports for Control Center communication. All traffic is outbound TLS to the Control Center API.
- **Mutual Authentication & Enrollment**: Challenge-based enrollment (`omes worker enroll`) establishes host credentials stored under `<state-dir>/worker/credentials.json` (mode `0600`).
- **Fixed-Argv Execution**: Polled jobs pass through `lib/omes/py/jobs/store.py` and `lib/omes/py/jobs/runner.py`. Arbitrary commands and shell invocation are strictly prohibited.
- **Sanitized Results & Liveness**: The worker posts sanitized results and telemetry heartbeats (`omes worker heartbeat`), validating payloads against `contracts/control-center/v1/worker-*.schema.json`.

The former defect in the v1 worker contracts — `worker-result.request` requiring a `job_id` the v1 contract never supplied, and `worker-poll.response.job` having no declared shape — is **fixed** as of commit `62c3b01` (PR [`ahliweb/omes#222`](https://github.com/ahliweb/omes/pull/222), closing [#221](https://github.com/ahliweb/omes/issues/221)): `job_id` was removed from `worker-result.request`, `worker-poll.response.job` now has a closed schema (`tenant_id`, `correlation_id`, `idempotency_key`, `actor`, `operation`, `target`, `permission`, plus optional `backup_id`/`rollback_ref`/`parameters`), and `lib/omes/py/jobs/worker.py` no longer fabricates a `job_id`. Correlation binds on `idempotency_key`. This was applied as a v1-in-place amendment, not a v2 cut, since v1 has exactly one known consumer (AWCMS) pinned by commit hash with a CI drift gate (#197).

### 4.2 Hermes Subagent Orchestration & Process Observability (ADR-0028, issue #183)

Under [ADR-0028](adr/0028-hermes-orchestration-visualization.md) and issue [#183](https://github.com/ahliweb/omes/issues/183), OMES visualizes live Hermes delegated-task subagent process trees in the Control Center Screen 6.

Key properties:
- **Upstream Delegation Authority**: Hermes owns task delegation (`delegate_task`), child concurrency (up to 10 child agents per batch), model routing, and execution. OMES provides an **observability projection only**.
- **Observer Hook Ingestion**: Collects read-only events from `hermes.observer.v1` (`subagent_start`, `subagent_stop`, `subagent_step`) and validates against `contracts/control-center/v1/hermes-orchestration-event.schema.json`.
- **Hierarchical Process Trees**: Assembles nested parent-child hierarchies from opaque correlation IDs (`session_id`, `parent_subagent_id`, `subagent_id`).
- **Privacy & Sanitization**: Prohibits chain-of-thought, raw prompts, full transcripts, shell commands, or credentials. Binds goals and summaries to 512 characters with HTML escaping.
- **Freshness & Staleness**: The tree reports `freshness: stale` when an active subagent has not been observed for more than 300 seconds (a per-node `STALE` state is **not planned**: owner decision 2026-11-10, #387; ADR-0028's implementation note records that only tree-level freshness exists, and Hermes `UNKNOWN` is consumed as terminal non-success).

## 5. Domain provider abstraction

Issue [#98](https://github.com/ahliweb/omes/issues/98) owns the provider-neutral domain contract. Registrar and DNS are separate adapters:

```text
RegistrarAdapter
  search
  checkAvailability
  getPrice
  register
  getRegistration
  renew
  transfer
  updateContacts
  reconcile

DnsAdapter
  createZone
  listRecords
  upsertRecord
  deleteRecord
  getDnssec
  enableDnssec
  reconcile
```

Capabilities are provider- and extension-specific. OMES must not route by suffix alone. It must resolve a capability record using provider account, extension, operation, and current provider configuration.

A domain order stores an immutable checkout snapshot:

```text
tenant_id
normalized_domain
extension
provider
term
currency
provider_cost
customer_price
tax_class
premium_flag
capability_snapshot
idempotency_key
```

The following states must remain separate:

```text
registrar_state
billing_state
entitlement_state
dns_state
deployment_state
```

A paid invoice is not proof that registration succeeded. A successful registration is not proof that DNS or deployment is healthy.

## 6. Cloudflare integration

Issue [#99](https://github.com/ahliweb/omes/issues/99) owns Cloudflare Registrar and DNS integration for supported international extensions.

Required sequence:

```text
search (discovery only)
  → authoritative availability and price check
  → customer confirmation
  → invoice/payment/approval
  → idempotent registration job
  → synchronous or asynchronous status polling
  → provider read/reconciliation
  → DNS zone/record operation, if requested
  → DNSSEC operation, if supported
```

Cloudflare Registrar API limitations must remain visible in the UI and documentation:

- the API is beta and supports only a subset of dashboard extensions;
- dashboard support does not guarantee API registration support;
- renewals, transfers, and contact updates must not be advertised as automated until the current API capability is verified;
- registration can return an asynchronous operation;
- Cloudflare Registrar domains use Cloudflare nameservers;
- Cloudflare currently documents restrictions around IDN/Unicode and contact data.

The adapter must support `extension_not_supported_via_api` and route the order to manual handling rather than attempting an unapproved alternative.

Cloudflare credentials are secret references with least-privilege scope. A customer browser never receives the registrar token. Registration requires an explicit final confirmation of domain, term, price, registrant contact, and provider terms because a completed registration may be non-refundable.

Authoritative sources:

- [Cloudflare Registrar API](https://developers.cloudflare.com/registrar/registrar-api/)
- [Cloudflare Registrar API reference](https://developers.cloudflare.com/api/resources/registrar/)
- [Register a new domain](https://developers.cloudflare.com/registrar/get-started/register-domain/)

## 7. SRS-X integration for `.id`

Issue [#100](https://github.com/ahliweb/omes/issues/100) owns the SRS-X adapter for supported Indonesian extensions.

The adapter configuration is a secret reference plus non-secret provider metadata:

```text
provider: srsx
reseller_id
api_endpoint
sandbox_or_live
credential_reference
authorized_egress_ip
```

SRS-X access requires reseller API configuration and authorized source IP address. Production operations must run from a stable, approved egress path. The adapter must use HTTPS and must never log the API password, request body containing credentials, or raw provider response containing personal data.

A `.id` registration may require a document workflow. The Control Center must distinguish:

```text
registered_pending_documents
 documents_required
 upload_pending
 documents_submitted
 under_review
 rejected
 active
 action_required
```

Document handling requires encrypted approved object storage, short-lived upload capability, tenant-scoped access, access audit, retention, and deletion/legal-hold rules. A short-lived SRS-X upload URL is a capability, not a permanent record.

SRS-X capability and policy must be verified against the actual reseller account before production enablement. Public documentation is not evidence that every `.id` extension, renewal, transfer, DNS, or DNSSEC operation is available for every account.

Authoritative sources:

- [SRS-X API documentation](https://kb.srs-x.com/en/)
- [SRS-X domain API](https://kb.srs-x.com/en/api/domain)
- [SRS-X register domain](https://kb.srs-x.com/en/api/domain/register-domain)
- [SRS-X renew domain](https://kb.srs-x.com/en/api/domain/renew-domain)
- [SRS-X upload document link](https://kb.srs-x.com/en/api/domain/upload-document-link)
- [IANA `.id` delegation data](https://www.iana.org/domains/root/db/.id)

## 8. GitHub integration

Issue [#101](https://github.com/ahliweb/omes/issues/101) owns the GitHub integration. GitHub is an external repository and CI/CD provider, not the OMES billing source of truth.

The preferred authentication model is a GitHub App with minimum organization/repository permissions. OAuth may be used where user identity or consent requires it. The adapter must support:

- installation and removal;
- repository and organization selection;
- environment and branch mapping;
- webhook signature and delivery replay verification;
- repository, commit, release, workflow-run, and deployment metadata;
- linkage to OMES project, domain, and deployment;
- revoked-App and permission-loss handling;
- redacted audit events.

OMES may sell a managed GitHub integration add-on, but it must not mirror GitHub's subscription ledger or claim control of GitHub billing. Provider billing observations, if added later, remain explicitly provider-sourced.

### 8.1 First concrete consumer: repository progress (issue #249, ADR-0030)

Issue [#249](https://github.com/ahliweb/omes/issues/249) (split from issue #246 part 2, closed) is the first concrete Control Center consumer of this GitHub observation model: the "Progres Hermes" view, showing milestone and issue progress for a tenant's configured repository. [ADR-0030](adr/0030-repository-progress-projection.md) decides the fetch path — **AWCMS polls the GitHub REST API** on a schedule (default 15 minutes), read-only, with authentication optional (none for a public repository; a read-only fine-grained token or GitHub App installation token via `secret_reference` otherwise) — rather than an OMES host worker fetching on AWCMS's behalf (wrong authority plane: repository progress is a GitHub observation for AWCMS to project, not host-control state OMES owns) or a static committed snapshot (a stale, false copy of provider truth). The wire contract, `repository-progress-view.schema.json`, is defined in [docs/control-center-contracts.md §2.12](control-center-contracts.md#212-repository-progress-view-issue-249-adr-0030) and is implemented in this repository. **AWCMS consumption is shipped** in `ahliweb/awcms` PR [#845](https://github.com/ahliweb/awcms/pull/845) (squash `8de1782d`): the polling job `omes:repository-progress:poll` (`*/15 * * * *`, ETag-conditional, rate-limit-aware, `ssrfSafeFetch`, fail-closed schema validation), migrations sql/166–167 (FORCE RLS), the routes under `/api/v1/omes/repository-progress`, and the screen `/admin/omes/progres-hermes` with unconfigured/fresh/stale/error states. Per ADR-0030, the `github_webhook` source, per-tenant distinct credentials, and GitHub App installation tokens remain deferred. A follow-up UI polish PR for that screen is in flight in `ahliweb/awcms`. Production rollout to `omes-cms.ahlikoding.com` is tracked separately in `ahliweb/serv-dinkesdocker` `docs/24`, not by this document.

Authoritative sources:

- [GitHub Apps](https://docs.github.com/en/apps/creating-github-apps/about-creating-github-apps)
- [Validating webhook deliveries](https://docs.github.com/en/webhooks/using-webhooks/validating-webhook-deliveries)
- [GitHub deployments](https://docs.github.com/en/actions/deployment/about-deployments)

## 9. Billing and reconciliation

Issue [#102](https://github.com/ahliweb/omes/issues/102) extends issues [#92](https://github.com/ahliweb/omes/issues/92), [#93](https://github.com/ahliweb/omes/issues/93), [#94](https://github.com/ahliweb/omes/issues/94), and [#95](https://github.com/ahliweb/omes/issues/95).

Domain products may include:

- registration;
- renewal;
- transfer/manual handling;
- DNS management;
- DNSSEC;
- managed deployment linkage;
- GitHub deployment integration.

The invoice must preserve the provider/customer price snapshot, term, currency, premium status, tax class, and provider capability at checkout. Renewal reminders should be generated at policy-defined windows such as 90, 30, and 7 days, but the exact schedule is a product policy and must be configurable.

Billing state, registrar state, and entitlement state reconcile asynchronously:

```text
invoice paid
  ≠ registration succeeded
registration succeeded
  ≠ DNS configured
DNS configured
  ≠ deployment healthy
```

Unsupported automation must become a visible manual task. A provider success that is non-refundable must be reflected in cancellation/refund policy before checkout.

## 10. Control Center security rules

The following are mandatory design gates for issues #89–#102:

- no arbitrary shell endpoint;
- no public privileged OMES listener by default;
- local socket, mTLS, or pull worker preferred;
- tenant and resource scope validated server-side;
- AWCMS RLS/ABAC is reused rather than duplicated;
- registrar, DNS, GitHub, payment, and OMES credentials are secret references;
- no secrets in browser payloads, logs, audit bodies, issue text, or backups;
- PII and `.id` documents are encrypted, minimized, retained, and access-audited;
- registration and destructive deployment require explicit confirmation/approval;
- webhook signatures and provider event IDs are verified;
- all external calls are outside database transactions;
- all mutations are idempotent and reconciled;
- provider state cannot overwrite OMES policy or entitlement state;
- service suspension does not automatically stop healthy deployments unless an explicit policy and approval gate permits it.

The Control Center adds a new network-facing trust boundary. It must be added to the threat model before a public pilot.

## 11. Delivery sequence and status

| Phase | Deliverable | Issue | Status in current OMES branch |
|---|---|---:|---|
| D1 | provider abstraction, capabilities, catalog, price snapshot, fallback | #98 | Contracts and stdlib routing/state-machine/fake-provider delivered: [docs/domain-providers.md](domain-providers.md), [`contracts/domains/v1/`](../contracts/domains/v1/), `lib/omes/py/domains/`. No live Cloudflare/SRS-X adapter in this repository yet (see #99/#100). |
| D2 | Cloudflare Registrar and DNS | #99 | Capability profile (as data), preflight, polling/reconciliation, and DNS-drift contracts delivered: [docs/domain-providers.md](domain-providers.md) section 2, `lib/omes/py/domains/profiles/cloudflare.py`. No live Cloudflare client in this repository. |
| D2 | SRS-X `.id` and documents | #100 | Capability profile (as data), preflight, document-lifecycle, upload-reference, and safe-retry-classification contracts delivered: [docs/domain-providers.md](domain-providers.md) section 3, `lib/omes/py/domains/profiles/srsx.py`. No live SRS-X client in this repository. |
| D2 | GitHub App/repository integration | #101 | Installation/mapping/webhook-envelope/observation contracts and a stdlib HMAC-SHA256 webhook verifier delivered: [docs/domain-providers.md](domain-providers.md) section 4, `lib/omes/py/domains/github.py`. No live GitHub App or webhook receiver in this repository. |
| D3 | domain billing and reconciliation | #102 | Product/checkout/reminder/dedupe/refund/reconciliation/report contracts and a stdlib billing-rules module delivered: [docs/domain-providers.md](domain-providers.md) section 5, `lib/omes/py/domains/billing.py`, with Cloudflare and SRS-X end-to-end fake-provider tests. No live payment/registrar integration in this repository. |
| Foundation | Control Center boundary | #89 | Contracts and threat model delivered: [docs/control-center-contracts.md](control-center-contracts.md), [docs/control-center-threat-model.md](control-center-threat-model.md), [`contracts/control-center/v1/`](../contracts/control-center/v1/). No AWCMS producer/consumer implementation in this repository. |
| Foundation | idempotent audited jobs | #90 | Implemented: job runner, atomic store, approval policy, and read-back reconciliation delivered in [docs/jobs.md](jobs.md), `lib/omes/py/jobs/runner.py`, `lib/omes/py/jobs/store.py`, [`contracts/control-center/v1/`](../contracts/control-center/v1/). |
| Foundation | AWCMS Control Center | #91 | OMES wire contracts delivered: `operation-request.schema.json`, `deployment-view.schema.json` in [`contracts/control-center/v1/`](../contracts/control-center/v1/), [docs/control-center-foundation.md](control-center-foundation.md). The web GUI and tenant DB are implemented in `ahliweb/awcms`, not here — see §11.1. |
| Foundation | service catalog/entitlements | #92 | Implemented: pure `evaluate()` policy, backend eligibility enforcement, and subscription/entitlement contracts delivered in `lib/omes/py/jobs/entitlement.py`, `lib/omes/py/jobs/states.py`, [`contracts/control-center/v1/`](../contracts/control-center/v1/). |
| Security | AI privacy posture and policy-decision projection | #217 (closed, commit `ce44b0a`, PR #231); #232 (closed, `ahliweb/awcms` PR [#830](https://github.com/ahliweb/awcms/pull/830), `37d4d818`) | OMES-side wire contracts and pure projection/authorization logic delivered: [docs/control-center-contracts.md](control-center-contracts.md) section 2.10, `ai-privacy-posture-view.schema.json`, `ai-egress-approval.request/response.schema.json` in [`contracts/control-center/v1/`](../contracts/control-center/v1/), `lib/omes/py/privacy/posture_projection.py`. AWCMS-side screen/API/database consumption **shipped** in `ahliweb/awcms` PR #830: the `/admin/omes/ai-privacy` screen and the `GET /api/v1/omes/ai-privacy/posture` / `POST /api/v1/omes/ai-privacy/egress-approvals` API. |
| Billing | manual billing ledger | #93 | Implemented: immutable price snapshots, integer-minor currency arithmetic, and reconciliation helpers delivered in `lib/omes/py/jobs/ledger.py`, [`contracts/control-center/v1/`](../contracts/control-center/v1/). Rendering/email remain in awcms-one. |
| Billing | recurring billing and webhooks | #94 | Implemented: webhook signature verification, replay protection, grace periods, and suspension policy delivered in `lib/omes/py/jobs/recurring.py`, [`contracts/control-center/v1/`](../contracts/control-center/v1/). Gateway adapters remain external. |
| Billing | reporting projections | #95 | Implemented: pure fixture-based usage, billing, and revenue projection contracts delivered in `lib/omes/py/jobs/projections.py`, [`contracts/control-center/v1/`](../contracts/control-center/v1/). |
| Isolation | rootless Docker Compose | #96 | Implemented: rootless Compose isolation backend, manifest schema, and doctor integration delivered in `lib/omes/py/compose/`, [docs/agent-deployment.md](agent-deployment.md), `bin/omes agent`. |
| Multi-server | optional Coolify adapter | #97 | Implemented: contracts, API client, instance registry persistence, and audit logging delivered in `lib/omes/py/coolify/`, [docs/coolify-adapter.md](coolify-adapter.md), [`contracts/coolify/v1/`](../contracts/coolify/v1/). Live provider HTTP integration is external. |

The current OMES repository remains a Bash CLI and host toolkit. For the provider rows above (#98–#102) this document remains a design and traceability artifact, not evidence that those features have landed. For the web control plane, see §11.1.

### 11.1 AWCMS-side Control Center implementation (epic #195)

Epic [#195](https://github.com/ahliweb/omes/issues/195) tracks the web Control Center. Its owning issues live in this repository; the implementation landed in `ahliweb/awcms`. All six implementation children are closed and merged:

| OMES issue | Scope | Upstream PR | Merge commit |
|---|---|---|---|
| [#196](https://github.com/ahliweb/omes/issues/196) | `omes_control` module schema, FORCE RLS, 13 default-deny permissions, descriptor | `ahliweb/awcms#814` | `34c7ea69` |
| [#197](https://github.com/ahliweb/omes/issues/197) | Pinned OMES v1 contract consumption, fail-closed validator, drift gate | `ahliweb/awcms#816` | `a82d8e60` |
| [#198](https://github.com/ahliweb/omes/issues/198) | Owner/operator API for servers, deployments, jobs, health, backups, audit | `ahliweb/awcms#815` | `64506d65` |
| [#199](https://github.com/ahliweb/omes/issues/199) | Worker enrollment, poll, result, heartbeat ingestion | `ahliweb/awcms#823` | `a43f7268` |
| [#200](https://github.com/ahliweb/omes/issues/200) | Overview, Servers, Deployments, Operations, Jobs screens | `ahliweb/awcms#822` | `6bb6d491` |
| [#201](https://github.com/ahliweb/omes/issues/201) | Health, Backup/recovery, Audit screens; module promoted to `active` | `ahliweb/awcms#824` | `52e8f8b4` |

The two OMES-side dependencies are merged on this repository's `main`: the outbound pull-worker transport ([#192](https://github.com/ahliweb/omes/issues/192), commit `18129dd`) and the Hermes orchestration visualization ([#183](https://github.com/ahliweb/omes/issues/183), commit `0824f98`). Neither is blocked or pending.

`ahliweb/awcms-one` is an integration/reference deployment whose `apps/cms` directory is a `git subtree` of `ahliweb/awcms`. Its last sync (`awcms-one#216`, to `2d29a446`) predates `a43f7268`, `6bb6d491` and `52e8f8b4`, so #199, #200 and #201 are **not yet present in `awcms-one`**. That sync is owned by that repository.

The close-out record — verification gates, ownership-boundary checks, operator flow, permissions, recovery guidance and release metadata — is [docs/control-center-release-closeout.md](control-center-release-closeout.md) (issue [#202](https://github.com/ahliweb/omes/issues/202)).

Issue [#246](https://github.com/ahliweb/omes/issues/246) (Control Panel parity with the redesign)
is **closed**. It owned bringing `.omes-cc` design parity and four missing AWCMS-side views —
Hermes, Orkestrasi langsung, Arsitektur, and Progres Hermes — up to the reference redesign,
including an AWCMS-side **Architecture view** consumer contract rendering
[docs/architecture.md §18](architecture.md#18-layered-reference-architecture-and-deterministic-execution-boundary)'s
layered reference architecture (planes, guardrail ownership, `implementation_status`) by projecting
`architecture/capabilities.json` (schema `1.1.0`) rather than hard-coding a copy of that diagram or
table in AWCMS. Part 1 (the `.omes-cc` design system, `ahliweb/awcms` PR
[#829](https://github.com/ahliweb/awcms/pull/829), `2d40f5ce`) and part 1b (design-system polish,
`ahliweb/awcms` PR [#832](https://github.com/ahliweb/awcms/pull/832), `6d3bf18b`; sidebar clipping
split out as [`ahliweb/awcms#831`](https://github.com/ahliweb/awcms/issues/831), still open, not
part of #246's closure) **shipped**. Part 2 (Hermes, Orkestrasi langsung, Progres Hermes)
**shipped** in `ahliweb/awcms` PR [#834](https://github.com/ahliweb/awcms/pull/834) (`1dde8027`,
sql/163–164, permission `hermes_orchestration.read`, worker routes
`POST /api/v1/omes/worker/hermes-orchestration-{tree,event}`, read API
`GET /api/v1/omes/hermes-orchestration/{tree,events}`), with render fixes in PR
[#835](https://github.com/ahliweb/awcms/pull/835) (`221cf599`) and PR
[#837](https://github.com/ahliweb/awcms/pull/837) (`4a7416ac`). Part 3, the OMES-side read-only
projection contract the Arsitektur screen consumes (`architecture-capabilities-view.schema.json`,
its fixtures, its generator, and registry guard AV1 — see
[docs/control-center-contracts.md §2.11](control-center-contracts.md#211-architecture-capabilities-view-issue-246-part-3)),
**shipped** in this repository (`ahliweb/omes` PR [#251](https://github.com/ahliweb/omes/pull/251),
`339f2f37`), and the consuming AWCMS-side screen `/admin/omes/arsitektur` **shipped** in
`ahliweb/awcms` PR [#836](https://github.com/ahliweb/awcms/pull/836) (`d9e1ef4b`, sql/165,
permission `omes_control.architecture.read`). Full evidence is in
[docs/control-center-release-closeout.md](control-center-release-closeout.md). The real GitHub
repository-progress projection for Progres Hermes ([#249](https://github.com/ahliweb/omes/issues/249))
has since shipped in `ahliweb/awcms` PR [#845](https://github.com/ahliweb/awcms/pull/845)
(`8de1782d`) and the sidebar clipping fix (`ahliweb/awcms#831`) has since shipped in
`ahliweb/awcms` PR [#842](https://github.com/ahliweb/awcms/pull/842); the Hermes screen's
`planner`/step `budget` fields are permanently not reported because Hermes, not OMES/AWCMS, owns
model routing (ADR-0017). Production deployment of these AWCMS changes into
`omes-cms.ahlikoding.com` is tracked separately in `ahliweb/serv-dinkesdocker` `docs/24`, not by
this document.

The dedicated enrollment-token management screen ([#233](https://github.com/ahliweb/omes/issues/233)) has also **shipped**: `ahliweb/awcms` PR [#825](https://github.com/ahliweb/awcms/pull/825) (merged as `eff72e87`) adds `/admin/omes/enrollments`, gated on `omes_control.enrollments.manage` and reusing #198's tenant-scoped issue/revoke endpoints; the raw single-use challenge is revealed once via `textContent` and never persisted (only `enrollment_challenge_hash` is stored), with cross-tenant integration tests. Verified on 2026-10-02 against `ahliweb/awcms` `main` (`76f5ded`), `omes_control` therefore exposes exactly 14 `/admin/omes/*` screens (navigation orders 90–103 in `src/modules/omes-control/module.ts`).

**3D Mission Control (epic [#263](https://github.com/ahliweb/omes/issues/263)) — shipped.** The additional integrated workspace at `/admin/omes/mission-control` presents the same existing projections as a navigable 3D organizational digital twin. It is a derived presentation composition, not a new authority and not a replacement for any screen above: every object deep-links to its canonical 2D screen, and every action reuses an existing endpoint, permission, `Idempotency-Key`, audit record, and workflow approval ([ADR-0031](adr/0031-mission-control-compositional-projection.md), [docs/control-center-contracts.md §2.13](control-center-contracts.md#213-mission-control-scene-view-and-replay-window-issue-264-adr-0031)). `omes_control` therefore exposes **15** `/admin/omes/*` screens: the 14-screen baseline plus Mission Control (navigation order 104, guarded by the existing `omes_control.servers.read`; no new permission, table, or migration). The canonical route inventory remains the 14-screen table in [docs/ui-ux-design-system.md](ui-ux-design-system.md) §5 plus the Mission Control entry there.

- **#265 (workspace):** `ahliweb/awcms` PR [#880](https://github.com/ahliweb/awcms/pull/880) (squash `953414f`) — `GET /api/v1/omes/mission-control/scene`, server-side composition with per-source read gating (an unreadable source is `unavailable` and never queried), fail-closed schema validation, a hand-written WebGL2 renderer (lazy chunk, no three.js, no React), and an accessible server-rendered object list as the canonical non-3D view.
- **#266 (history mode):** `ahliweb/awcms` PR [#881](https://github.com/ahliweb/awcms/pull/881) (squash `3c239ca`) — `GET /api/v1/omes/mission-control/replay` and `?as_of=` on the scene route, bounded to 24 h and 500 events per page, explicit retention gaps, `current_only` kinds never back-dated, and `sql/168` (index-only, OMES tables only).
- **#267 (contextual actions):** `ahliweb/awcms` PR [#882](https://github.com/ahliweb/awcms/pull/882) (squash `27e62b3`) — the advisory `GET /api/v1/omes/mission-control/actions` endpoint (the action availability is deliberately not in the scene contract) and mutations only through the four existing endpoints, with `accepted`/`approval_required`/`rejected`/`unknown` outcomes and approvals only in `/admin/approvals`.
- **#264 (OMES contract surface):** landed in OMES PR [#268](https://github.com/ahliweb/omes/pull/268). The AWCMS `PIN.json` currently pins the contract content at commit `a4026e6` of the #268 branch; the hashed file contents are identical on `main` after the squash merge, so AWCMS should re-pin to the squash commit (provenance change only).

Full evidence, measured client-asset budgets, and the source-action matrix are in [docs/control-center-release-closeout.md](control-center-release-closeout.md) §6.2.

### 11.2 Deferred Control Center work

All of the following, previously deferred, have shipped and are removed from this list:

- Prototype redesign v2 driven by v1 contract fixtures — **shipped**, commit `0820e6e` (PR [`ahliweb/omes#212`](https://github.com/ahliweb/omes/pull/212), closing #211).
- v1 worker contract fix (`worker-result.request` `job_id`, `worker-poll.response.job` shape) — **shipped**, commit `62c3b01` (PR [`ahliweb/omes#222`](https://github.com/ahliweb/omes/pull/222), closing #221).
- AI data-privacy boundary, machine-readable egress policy, restricted local-only inference posture, privacy-posture evidence and projection, and the matching regression coverage — **shipped**, commit `ce44b0a` (PR [`ahliweb/omes#231`](https://github.com/ahliweb/omes/pull/231), closing #213, #214, #215, #216, #217, #218). See [docs/ai-data-privacy-and-model-security.md](ai-data-privacy-and-model-security.md).
- AWCMS-side screen/API/database consumption of the AI privacy posture and egress-approval contracts (§2.10 of [docs/control-center-contracts.md](control-center-contracts.md)) — **shipped**, `ahliweb/awcms` PR [#830](https://github.com/ahliweb/awcms/pull/830) (`37d4d818`), closing [#232](https://github.com/ahliweb/omes/issues/232).
- Control Panel parity with the redesign: `.omes-cc` design system, and the Hermes, Orkestrasi langsung, Arsitektur, and Progres Hermes views — **shipped**, closing [#246](https://github.com/ahliweb/omes/issues/246). See §11.1 above and [docs/control-center-release-closeout.md](control-center-release-closeout.md).
- The GitHub repository-progress projection for the Progres Hermes view — **shipped**, `ahliweb/awcms` PR [#845](https://github.com/ahliweb/awcms/pull/845) (`8de1782d`), closing [#249](https://github.com/ahliweb/omes/issues/249). See §8.1 above.
- 3D Mission Control workspace, historical replay mode, and contextual actions over existing paths (epic [#263](https://github.com/ahliweb/omes/issues/263), children #265, #266, #267) — **shipped**, `ahliweb/awcms` PRs [#880](https://github.com/ahliweb/awcms/pull/880) (`953414f`), [#881](https://github.com/ahliweb/awcms/pull/881) (`3c239ca`), and [#882](https://github.com/ahliweb/awcms/pull/882) (`27e62b3`). See §11.1 above.
- The dedicated enrollment-token management screen (`omes_control.enrollments.manage`) — **shipped**, `ahliweb/awcms` PR [#825](https://github.com/ahliweb/awcms/pull/825) (`eff72e87`), closing [#233](https://github.com/ahliweb/omes/issues/233). See §11.1 below.
- The Control Panel sidebar clipping fix — **shipped**, `ahliweb/awcms` PR [#842](https://github.com/ahliweb/awcms/pull/842), closing [`ahliweb/awcms#831`](https://github.com/ahliweb/awcms/issues/831).

Genuinely still deferred:

- Enforcing stale-target, decommissioned-target, and unverified-backup conditions in the canonical operation, job, and backup-restore endpoints — a possible follow-up **proposal**, not tracked by a numbered issue. Mission Control shows these conditions as non-blocking advisories because the canonical endpoints do not enforce them today ([release close-out §6.2.1](control-center-release-closeout.md#621-source-action-matrix)).
- Live Cloudflare, SRS-X, and GitHub provider clients — Not implemented yet (tracked in #396; #99–#101 are closed); only contracts, capability profiles as data, and fake-provider tests exist here.
- The `github_webhook` source, per-tenant distinct credentials, and GitHub App installation tokens for the repository-progress projection — deferred per ADR-0030, not tracked by a numbered issue.

## 12. Related documents

- [Architecture](architecture.md)
- [Scope](scope.md)
- [Agent orchestration roadmap](agent-orchestration-roadmap.md)
- [Security baseline](security.md)
- [Threat model](threat-model.md)
- [Disaster recovery](disaster-recovery.md)
- [Business model](business/business-model.md)
- [Release gates](business/release-gates.md)
- [ADR-0011](adr/0011-control-center-and-provider-boundaries.md)
- [Web-panel reference evaluation](web-panel-reference-evaluation.md)
- [ADR-0016](adr/0016-herman-web-panel-reference.md)
- [Control Center release close-out](control-center-release-closeout.md) (#202 / epic #195)
- [Control Center contracts](control-center-contracts.md) (#89)
- [Control Center threat model](control-center-threat-model.md) (#89)
- [`contracts/control-center/v1/`](../contracts/control-center/v1/) — JSON Schema contracts and fixtures (#89)

## AWCMS Bun realtime integration boundary (clarification, 2026-10-24)

For CRM email/WhatsApp/Telegram/social broadcast and notification workloads, AWCMS is the source-of-truth business backend and uses its own **repository-pinned Bun** to run queues, dispatchers and any future approved authenticated SSE/WebSocket status projection. **Outbound provider delivery uses Bun worker → provider HTTPS**; SSE/WS is only an optional operator-facing progress transport. See [AWCMS Bun integration boundary](awcms-bun-channel-realtime-boundary.md), [AWCMS #1167](https://github.com/ahliweb/awcms/issues/1167) and [#1168](https://github.com/ahliweb/awcms/issues/1168).

**Unchanged by this policy:** OMES's host `omes worker` is a **Python outbound-only HTTPS pull-client** per [ADR-0027](adr/0027-control-center-pull-worker-transport.md) (the worker signs its requests, issue #362; Control Center verification of those signatures: Not implemented yet, tracked in [#362](https://github.com/ahliweb/omes/issues/362)) and must not expose inbound privileged WebSocket listeners. Hermes Agent keeps its native runtime. No host-level operations, private agent data or tokens may transit a generic browser status socket.
