# OMES Control Center threat model (issue #89)

> Status: design-stage threat model for a boundary that does not have a
> running implementation in this repository yet, except the OMES-side job
> runner (issue #90, `lib/omes/py/jobs/`). See
> [docs/threat-model.md](threat-model.md) for the existing, implemented
> OMES/Hermes/Telegram threat model; this document is scoped to the *new*
> trust boundary the Control Center adds, per
> [docs/control-center-and-integrations.md](control-center-and-integrations.md)
> §10 ("The Control Center adds a new network-facing trust boundary. It
> must be added to the threat model before a public pilot."). This
> document does not redefine the contracts owned by #79, #82, #83, #84, or
> #87; it links to them.

## 1. System description

```text
 Browser / operator / customer
             │ HTTPS (AWCMS-owned; not implemented in this repository)
             ▼
     AWCMS-based Control Center
     - identity, tenant scope, RBAC/ABAC
     - catalog, billing, entitlements
     - approvals, audit, portal
             │ contracts/control-center/v1/*  (this document's boundary)
             ▼
   OMES job boundary  (lib/omes/py/jobs/, issue #90)
   - schema validation (rejects free-form command)
   - idempotency, correlation, audit
   - approval gate for destructive operations
   - allowlisted operation -> fixed argv mapping
             │ local socket / mTLS / pull worker (not a public listener)
             ▼
        OMES installation (bin/omes, lib/omes/*.sh, modules/*)
             │
             ▼
        Hermes runtime and host services
```

## 2. Trust boundaries

| Boundary | Crossed by | Trust change |
|---|---|---|
| B1: Browser ↔ Control Center | HTTPS | Untrusted internet client → authenticated tenant session (AWCMS-owned; not in this repository) |
| B2: Control Center ↔ OMES job boundary | Local socket / mTLS / pull worker | A remote-controlled service process → a process with host-mutation capability |
| B3: OMES job runner ↔ `bin/omes` | In-process argv construction from an allowlisted operation | Validated job intent → actual host command execution |
| B4: OMES ↔ Hermes runtime | Existing OMES/Hermes boundary (docs/threat-model.md) | Unchanged by this document |

B2 is the boundary this document adds. B1, B3 (already governed by
AGENTS.md §3's "no arbitrary shell" rule and issue #90's allowlist), and
B4 (docs/threat-model.md) are referenced, not redefined.

## 3. Assets

Reuses `docs/threat-model.md` §4's asset list (A1–A9) plus:

- **A10**: Control Center contract payloads (requests, responses, events)
  in transit and in any OMES-side audit log.
- **A11**: the job idempotency/audit store (`<state-dir>/jobs/`,
  `audit.jsonl`) — issue #90.
- **A12**: tenant-scope correctness (a request must never mutate a target
  outside its stated tenant).

## 4. STRIDE threat table

| ID | Threat | STRIDE | Asset(s) | Likelihood | Impact | Mitigation | OMES control | Implementing issue |
|---|---|---|---|---|---|---|---|---|
| CC01 | A `deployment.request` carries a free-form `command`/`args` field that gets executed as shell | Elevation of Privilege, Tampering | A4, A10 | M | H | `deployment.request.schema.json` uses `additionalProperties: false` with a closed `operation` enum; no schema in this contract set has a command/argv field; `scripts/check-contracts.py` fixture `invalid-free-form-command.json` asserts this is rejected specifically for "additional properties not allowed" | implemented-in-OMES (contract); job runner never builds argv from request fields other than the allowlisted operation name (issue #90) | #89, #90 |
| CC02 | A replayed or duplicated request (network retry, double-click, webhook redelivery) executes a destructive operation twice | Tampering | A11, A7 | H | H | Every mutating request requires `idempotency_key`; the job store returns the original job and records a `replayed` audit event on a repeat key, never re-executing (issue #90) | implemented-in-OMES (job runner) | #90 |
| CC03 | A request targets a server/deployment belonging to a different tenant than the caller | Tampering, Elevation of Privilege | A12, A11 | M | H | `tenant_id` is required on every mutating request; `store.submit()` checks the request's `tenant_id` against the local tenant (`OMES_JOBS_TENANT_ID`, or the pull worker's enrolled tenant) before any job record is created, refuses every request when no local tenant is configured (`tenant_not_configured`, default-deny, issue #279), and rejects a mismatch as `cross_tenant_rejected`; the rejection is not written to the job audit log (no job exists), so auditing the rejected call is the Control Center's responsibility (issue #90) | implemented-in-OMES (job runner) | #90 |
| CC04 | A raw secret (API token, password) is embedded directly in a request/response/event body, log, or audit line | Information Disclosure | A1, A2, A10, A11 | M | H | `secret_ref` object indirection is the only allowed shape behind a secret-like field name; `lib/omes/py/jobs/schema.py`'s `scan_for_raw_secrets()` runs unconditionally on every validated instance; job runner redacts logs/errors before writing audit entries (reuses the redaction pattern of `lib/omes/py/content/reports.py`, issue #68/#84 lineage) | implemented-in-OMES (contract + job runner) | #89, #90, #84 |
| CC05 | The OMES side of this boundary is exposed as a public, unauthenticated listener | Spoofing, Elevation of Privilege | A4, A11 | M | H | §5 of docs/control-center-contracts.md and ADR-0011 decision 2 require local socket / mTLS / pull worker; no listener exists in this repository | not-implemented-yet (no transport exists); documented requirement for whoever implements the transport | #89 |
| CC06 | A destructive operation (`restore`, `rollback`, a stop that removes availability) executes without an operator approval step | Elevation of Privilege, Repudiation | A7, A11 | M | H | Job runner requires `omes job approve <id> --actor <id>` for destructive operations before `run`, unless the operation name is in the documented `OMES_JOBS_AUTO_APPROVE` allowlist policy; approval is audited with actor attribution | implemented-in-OMES (job runner) | #90 |
| CC07 | A job reports success after a timeout or an unconfirmed asynchronous provider/host operation | Repudiation, Tampering | A11, A7 | M | H | Job runner performs a read-back verification (re-running the corresponding status/health command) and compares desired vs. observed state before reporting `succeeded`; a timeout is classified as retryable-or-failed, never success | implemented-in-OMES (job runner) | #90 |
| CC08 | The audit log (`audit.jsonl`) is edited after the fact to hide a rejected/failed operation | Repudiation, Tampering | A11 | L | M | Append-only, hash-chained audit log (same pattern as `lib/omes/py/content/reports.py`'s `audit_append`/`_line_hash`); a chain-integrity check can detect any rewritten line | implemented-in-OMES (job runner) | #90, #84 |
| CC09 | An event (`entitlement.changed`, `backup.completed`, ...) is spoofed or replayed to make OMES believe a state changed that did not | Spoofing, Tampering | A10, A12 | L | M | Every event carries `idempotency_key` and `correlation_id`; OMES treats `entitlement.changed` as consumed-only (never authoritative for its own state, per the ownership matrix) — a spoofed event can at most be ignored, never elevate privilege, because OMES never grants a capability solely because an event arrived | not-implemented-yet (no event consumer exists); documented requirement | #89 |
| CC10 | Job status/health responses leak host filesystem paths, environment details, or raw command stdout/stderr beyond what is necessary | Information Disclosure | A1, A2, A10 | M | M | Job runner caps and redacts any command output surfaced in errors (a bounded, redacted tail, never raw command output); `health-readiness.response` only carries the layers/signals/proves shape from issue #79, never raw process output | implemented-in-OMES (job runner) | #90, #79 |
| CC11 | Mission Control composes records across tenants, or a viewer sees another tenant's servers, jobs, or agents in the 3D scene (issue #264, ADR-0031) | Information Disclosure, Elevation of Privilege | A4, A10, A12 | M | H | A scene is single-tenant by contract (`tenant_id` required; no node or relation spans tenants); AWCMS must authorize per request and apply FORCE RLS on every source query before composing; the scene carries references and bounded fields only (source-map `allowed_fields`) | implemented-in-OMES (contract, source map) and implemented upstream (`ahliweb/awcms` PR #880): the scene route composes server-side with per-source read gating via `authorizeInTransaction` (an unreadable source is `unavailable` and never queried), schema-validated and fail-closed | #264, #265 |
| CC12 | Stored XSS or UI injection through a label, Hermes goal, or summary rendered in the scene or object list (e.g. an `<img onerror>` payload) | Tampering, Elevation of Privilege | A4, A10 | M | H | Every label/goal/summary is untrusted text: schema-bounded length, output-encoded, never injected as HTML; the strict CSP (`script-src 'self'`) is not weakened; `fixtures/mission-control-scene-view/valid-04-xss-label.json` carries an `<img onerror>` label so consumers can test encoding | implemented-in-OMES (contract, fixture) and implemented upstream (`ahliweb/awcms` PR #880): the accessible object list is server-rendered and the renderer is hand-written with no third-party 3D or UI framework; the scene is schema-validated before use, so an over-long or unexpected field is rejected (fail closed) | #264, #265 |
| CC13 | A stale or unreachable source is drawn as healthy (a last-known success shown as current, or a missing source shown as an empty healthy scene) | Spoofing, Repudiation | A7, A11 | M | H | The deterministic state rule: unmapped state is `unknown`; freshness `unknown` is `unknown`; stale keeps `failed`/`warning` and otherwise becomes `stale`; `sources[]` reports `stale`/`unavailable` explicitly; animation never carries state; guard MC4/MC8 reject unmapped upstream states and mis-derived fixtures | implemented-in-OMES (map, rule, guard) and implemented upstream (`ahliweb/awcms` PR #880): server-side derivation, per-source `unavailable`/`stale` reporting, and a missed refresh window ages the retained scene to stale (`ageOutScene`) | #264, #265 |
| CC14 | Fabricated or back-dated replay: historical mode presents a state the retained evidence does not prove | Repudiation, Tampering | A11 | M | M | Every replay event references retained evidence (`evidence_kind` + `evidence_id`), is deduplicated and deterministically ordered, is labelled `late_arrival` when it revises history, and gaps are explicit (`not_retained`, `retention_expired`, `source_unavailable`, `before_first_observation`) and never interpolated; `current_only` sources are never back-dated; no retention extension | implemented-in-OMES (contract) and implemented upstream (`ahliweb/awcms` PR #881): dedupe by `(evidence_kind, evidence_id)`, deterministic order, page-local `late_arrival`, explicit gaps from the module's data-lifecycle descriptors, `current_only` kinds never back-dated, `sql/168` index-only; 47 PostgreSQL integration tests | #264, #266 |
| CC15 | A forged, replayed, or cross-tenant client action issued from the 3D scene (a crafted request that claims an action the viewer may not take) | Spoofing, Tampering, Elevation of Privilege | A4, A7, A10 | M | H | Action availability is not in the scene contract; AWCMS re-authorizes server-side per selected object and per request, every mutation goes through the existing endpoint with its own `Idempotency-Key`, audit record, and workflow approval, only candidate actions listed in the source map exist, no new operation name is allowed (guard MC7), and historical mode exposes no actions | implemented-in-OMES (source map, guard MC7) and implemented upstream (`ahliweb/awcms` PR #882): mutations call only the four existing endpoints, which re-authorize every request; the advisory actions endpoint grants nothing; forged-POST integration tests assert 403/404 with state unchanged | #264, #267 |
| CC16 | Approval bypass: a destructive operation (stop, rollback, backup restore) is approved or executed from the scene without the workflow approval | Elevation of Privilege, Repudiation | A7, A11 | M | H | Approval decisions are made only in the canonical `/admin/approvals` inbox (workflow key `omes_control.destructive_operation`); the scene may only deep-link to it (`approval.open_in_inbox`); there is no second approval surface and Hermes agents are read-only | implemented-in-OMES (source map) and implemented upstream (`ahliweb/awcms` PR #882): approvals only through a link to `/admin/approvals`; a request needing approval reports `approval_required`, never success | #264, #267 |
| CC17 | Raw sensitive data (prompts, transcripts, reasoning, tool arguments or results, tokens, secrets, shell commands) reaches the renderer through a composed field | Information Disclosure | A1, A2, A10 | M | H | Per-kind `allowed_fields` allowlist, schema `additionalProperties: false` at every object level, registry guard C1 (no command/shell/exec property keys), and guard MC9 (forbidden field terms) | implemented-in-OMES (contracts, map, guard) and implemented upstream (`ahliweb/awcms` PR #880): the composed scene is validated against the vendored schema (`additionalProperties: false`) and fails closed | #264, #265 |
| CC18 | Denial of service through unbounded history or scene size (an unbounded replay range or a very large node/relation set) | Denial of Service | A10 | M | M | Scene `nodes` max 500 and `relations` max 1000 with explicit `truncated` counts; replay pages max 500 events with a keyset cursor and a capped window; `evidence_gaps` max 64; the browser never loads unbounded history | implemented-in-OMES (contract bounds) and implemented upstream (`ahliweb/awcms` PRs #880, #881): bounds from the vendored schema, replay window at most 24 h, at most 500 events per page with a keyset cursor, and unknown parameters rejected 400 | #264, #265, #266 |
| CC19 | The CSP is weakened to make WebGL or a 3D library work (`unsafe-eval`, `blob:` workers, remote CDN scripts or assets) | Elevation of Privilege, Tampering | A4, A10 | L | H | Forbidden by ADR-0031: the renderer must work under the existing strict CSP (`script-src 'self'`, no `blob:`/`worker-src`), assets are bundled same-origin and procedural, a no-WebGL fallback is mandatory, and any client-asset budget change must be measured and justified in the AWCMS repository, never silent | decision recorded (ADR-0031) and implemented upstream (`ahliweb/awcms` PR #880): a hand-written WebGL2 renderer in a lazy same-origin chunk (no three.js, no React), with `APP_BUDGET_BYTES` raised only by measured amounts (27,596 B in #880, 10,786 B in #881, 8,829 B in #882) | #264, #265 |
| CC20 | A forged action request is sent through the advisory actions endpoint (a crafted `kind`/`id`, or a direct POST to a canonical endpoint claiming an action the advisory did not offer) (issue #267) | Spoofing, Tampering, Elevation of Privilege | A4, A7, A10 | M | H | The advisory endpoint is not an authority: it grants nothing, and every mutation goes to one of the four existing endpoints (`operations`, `jobs/{id}/cancel`, `jobs/{id}/approve`, `backups/{id}/restore`), which authorize, tenant-scope, and idempotency-check the request themselves; strict query parameters; one `Idempotency-Key` per intent | implemented upstream (`ahliweb/awcms` PR #882): forged-POST integration tests assert 403/404 with state unchanged | #267 |
| CC21 | An existence oracle: the advisory endpoint reveals whether an object exists in another tenant or in a source the viewer may not read (issue #267) | Information Disclosure | A4, A12 | M | M | Uniform `not_found` for an unknown id, an other-tenant id, and an unreadable-source id, so the three cases are indistinguishable; an unreadable source is never queried | implemented upstream (`ahliweb/awcms` PR #882): uniform `not_found` as described | #267 |
| CC22 | A host or network attacker impersonates an enrolled pull worker, or enrolls a key it does not hold (issue #362) | Spoofing | A4, A10, A11 | M | H | The worker generates a real Ed25519 key locally (OpenSSL 3, private key in its own `0600` file, never in `credentials.json`, logs, payloads or backups) and proves possession by signing a versioned string that binds the single-use enrollment challenge to the tenant, server and public key. The key file and `credentials.json` are replaced as one recoverable step, so a crash or save failure cannot leave a silently used key/credentials mismatch. Credentials from the earlier fabricated-key scheme are refused and never migrated. | OMES side implemented (`lib/omes/py/jobs/worker.py`, `worker_signing.py`); Control Center verification of the challenge signature Not implemented yet (tracked in #362). A root-level attacker on the host can still read the key file; rotation and local revocation are CC24. | #362 |
| CC23 | A captured poll, result or heartbeat request is replayed, or its body or path is altered in transit or by an intermediary (issue #362) | Tampering, Spoofing, Repudiation | A10, A11 | M | H | Every request is signed over method, path, SHA-256 of the exact body bytes, a fresh nonce and a timestamp (`OMES-WORKER-SIG-V1`), carried in `X-OMES-*` headers; the verifier must reject a bad signature, a reused nonce and a timestamp outside a 300 s skew. A request that cannot be signed is not sent. | OMES side implemented and tested against a fake verifier (tampered body, changed path, reused nonce, stale timestamp all rejected there). Real Control Center signature, nonce and clock-skew verification Not implemented yet (tracked in #362); until then replay protection rests on `idempotency_key` (CC02) and TLS only. | #362 |
| CC24 | A pull worker's key is replaced or retired badly: a hijacked or replayed rotation installs an attacker key, a lost answer strands the worker with a key the Control Center no longer trusts, a revoked or compromised key keeps signing, or key material leaks through rotation state (issue #362) | Spoofing, Tampering, Denial of Service, Information Disclosure | A10, A11 | M | H | A rotation (`OMES-WORKER-ROTATE-V1`) binds worker, tenant, server, old key id, new public key, idempotency key, correlation id, nonce and timestamp and is signed by the old key (continuity) and the new key (possession); the verifier must reject a bad signature, a reused nonce and a stale timestamp and apply the registry update atomically. The worker switches only after a verified success answer, keeps both keys on a timeout or unverifiable answer and retries idempotently (`already_rotated`), never discards the new key after an unknown attempt, and rolls a confirmed switch forward only. Local revocation writes its marker first so a revoked key signs nothing (including after a crash), says when the Control Center was not told and can resend the notice; no key material appears in output, logs, audit, state files or fixtures; no new subprocess call and no job operation is added. | OMES side implemented and tested against a fake verifier (tampered body, wrong old-key or new-key signature, replayed nonce, stale timestamp, timeout, lost answer, rejection after an unknown attempt, revoked key refuses to sign). Control Center verification, key registry update, `already_rotated` idempotency, response signing and the AWCMS re-vendor Not implemented yet (tracked in #362). An attacker holding the current private key can still rotate it until the Control Center verifies and an operator revokes; the old key file is unlinked, not securely erased. | #362 |

## 5. Residual risk

- The transport for B2 (local socket / mTLS / pull worker) is not
  implemented in this repository. Every control above that depends on
  "no public listener" is a documented requirement, not yet an enforced
  one, until a transport lands.
- Tenant isolation (CC03) depends on the Control Center correctly scoping
  `tenant_id` on outbound requests; OMES can only reject a mismatch it can
  detect against its own local state, not prove the Control Center itself
  is honest. This mirrors ADR-0011's rejected-alternative note that OMES
  cannot and should not trust a remote caller's tenant claim without
  local verification.
- Advisories that the canonical endpoints do not enforce (stale target, decommissioned target, unverified backup) are shown by Mission Control as non-blocking; enforcing them in the endpoints is a possible follow-up proposal, not tracked by a numbered issue. This is residual risk, not a Mission Control bypass: the canonical endpoints remain the enforcement point.
- The CC11–CC21 "implemented upstream" statements describe the `ahliweb/awcms` pull requests named in each row (merge evidence in [control-center-release-closeout.md](control-center-release-closeout.md) §6.2); this repository does not re-run those tests. The vendored OMES contracts there are pinned at commit `a4026e6` of the OMES PR #268 branch; the hashed contents are identical on `main` after the squash merge, so AWCMS should re-pin to the squash commit.
- This document does not evaluate the AWCMS/awcms-one codebase's own
  security posture (out of scope: it is a separate repository); it only
  evaluates the contract and the OMES-side job runner.

## 6. Related documents

- [docs/threat-model.md](threat-model.md) — the existing OMES/Hermes/Telegram threat model this document extends.
- [docs/control-center-contracts.md](control-center-contracts.md) — the contracts these threats apply to.
- [docs/control-center-and-integrations.md](control-center-and-integrations.md) §10 — the mandatory design gates this document evidences.
- [ADR-0011](adr/0011-control-center-and-provider-boundaries.md).
- [`docs/jobs.md`](jobs.md) — the implemented OMES-side job runner (issue #90), referenced throughout the mitigation column. The HTTP/API transport, tenant database, web RBAC/ABAC, and UI remain outside this repository.
