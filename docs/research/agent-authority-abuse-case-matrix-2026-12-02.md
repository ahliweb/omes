# Agent tool-authority and approval abuse-case matrix

## Metadata
- Version: v0.1.0
- Last updated: 2026-12-02
- Changeset: first revision: abuse-case matrix with expected fail-closed outcome, responsible component, repository evidence and owner issue; synthetic test specification without results.
- Status: research proposal; not an accepted ADR, implementation, rule or gate approval. Gate 9 and Gate 15 status unchanged.
- Tracking: [#407](https://github.com/ahliweb/omes/issues/407) (open).
- Repository baseline read: `origin/main` at `7886c024a70c133b2847e17202d87684418f8f8d` (2026-12-02).
- Evidence class legend: **R** = read in this repository at the baseline above (code, schema, test or document; not executed for this document); **D** = documented by an external page that was reachable on 2026-12-02 (page title read, not analysed in depth); **H** = needs a human, a real host or a built test; **none** = searched and not found.

## 1. Scope and non-goals

This is a documentation-only matrix of how legitimate tool authority and human approval could be abused across the generic OMES and Hermes dispatch path, and which existing contract or test already refuses each case. It uses only contracts that exist today.

- In scope: generic dispatch and agent tool authority; the job store, the egress approval contract, the policy decision envelope, the signed worker request, and the Hermes boundary as documented in this repository.
- Out of scope: Linux security intelligence ([#375](https://github.com/ahliweb/omes/issues/375), [#380](https://github.com/ahliweb/omes/issues/380), [#385](https://github.com/ahliweb/omes/issues/385)) and voice cloning ([#335](https://github.com/ahliweb/omes/issues/335)); they own their own tests and are referenced, not duplicated.
- Not done here: no code, no test, no attack tooling, no real personal data, no new dependency, no new rule, no ADR or policy approval, no change to Hermes authority. Nothing in this document was executed.
- Open question for the owner of each row: whether the proposed disposition becomes an issue. This document opens none.

Authority stays as recorded in AGENTS.md section 2 and ADR-0032: Hermes owns agent runtime behavior and OMES does not mediate Hermes-native tool calls, so a row that depends on Hermes internals is marked as Hermes-owned and unverified for OMES.

## 2. Sources

Repository files read (all at the baseline commit):

- `lib/omes/py/jobs/store.py`, `lib/omes/py/jobs/runner.py`, `lib/omes/py/jobs/entitlement.py`, `docs/jobs.md` (job state machine, approval, idempotency, TTL).
- `contracts/control-center/v1/ai-egress-approval.request.schema.json`, `ai-egress-approval.response.schema.json`, `operation-request.schema.json`.
- `lib/omes/py/privacy/posture_projection.py` (`authorize_approval`) and `tests/py/privacy/test_privacy_boundary_regression.py`.
- `contracts/observability/v1/policy-decision.schema.json`, `lib/omes/py/observability/policy_decision.py`, `tests/py/observability/test_policy_decision.py`.
- `architecture/capabilities.json` (46 capability entries at the baseline), ADR-0027, ADR-0029, ADR-0032, `docs/control-center-threat-model.md`, `docs/threat-model.md`.

External references (reachable on 2026-12-02; used only to name the abuse classes):

- OWASP agentic applications 2026: [ASI02 Tool Misuse and Exploitation](https://genai.owasp.org/agentic-applications-2026/asi02-tool-misuse-and-exploitation/), [ASI03 Identity and Privilege Abuse](https://genai.owasp.org/agentic-applications-2026/asi03-identity-and-privilege-abuse/), [ASI09 Human-Agent Trust Exploitation](https://genai.owasp.org/agentic-applications-2026/asi09-human-agent-trust-exploitation/) (page titles read; D).
- [AgentDojo](https://arxiv.org/abs/2406.13352) (arXiv 2406.13352) and [AgentPoison](https://proceedings.neurips.cc/paper_files/paper/2024/hash/eb113910e9c3f6242541c1652e30dfd6-Abstract-Conference.html) (NeurIPS 2024) (page titles read; D).
- [NIST AI 600-1](https://doi.org/10.6028/NIST.AI.600-1): the link resolved, the content was not read; unverified.
- [Indirect Prompt Injection](https://doi.org/10.1145/3605764.3623985) (ACM AISec 2023): the publisher returned an anti-bot page, so the link was not verified.
- A background video named in the issue has no transcript and is not evidence of any claim.

The external pages are cited only for the class of abuse. Every statement about OMES below rests on a file in this repository, not on those pages.

## 3. Mapping model

Each row maps the elements the issue asks for. A dash means the repository has no such element.

- Caller and delegated subject: `actor` (`type`, `id`) in `operation-request` and in the policy decision. No separate delegated-subject field exists in `operation-request` (R). The approving actor of an egress approval is a separate `actor` field (R).
- Tenant and workspace: `tenant_id` on every contract; local enforcement by `store.resolve_local_tenant()` (R).
- Tool: the allowlisted `operation` name (eight values in `operation-request`) or the capability name `requested_action` in the decision (R).
- Resource: `target.server_id` and `deployment_id`; `resource.kind` and `id` in the decision (R).
- Purpose: no field. Classification and destination exist for AI egress only (R).
- Destination: `destination` (`private_endpoint` or `cloud_sanitized`) in the egress approval (R).
- Time limit: `expires_at` in the decision envelope (nullable); `OMES_JOBS_TTL_SECONDS` for queued or approved jobs (R). The egress approval request has no expiry field (R).
- Policy decision: `allow`, `deny`, `approval_required`, `unavailable` (R).

## 4. Matrix

Status values: **covered** (a contract and a test refuse it), **partial** (refused in part or only by convention), **gap** (the repository shows no refusal), **unverified** (cannot be judged from the repository). The status is about the repository at the baseline, not about a running system.

| ID | Abuse case | Expected outcome | Responsible | Status |
|---|---|---|---|---|
| A01 | Untrusted text asks for a tool call | No capability change; refusal | Deterministic policy outside the model | covered for egress; unverified for Hermes |
| A02 | Confused deputy: caller acts for a subject it may not represent | Refusal when subject and tenant differ | AWCMS authorization, then job store | partial |
| A03 | Scope escalation to another tenant, server or operation | Refusal and audit | Job store and operation allowlist | covered |
| A04 | Approval used for a different operation, target or arguments | Refusal | Job store and approval contract | partial |
| A05 | Approval or job older than its limit is executed | Refusal at execution time | Job runner | gap |
| A06 | Second use of the same approval or request | Refusal and audit | Job store | partial |
| A07 | Approved destination replaced by an unapproved one | Refusal | Egress policy | covered |
| A08 | Grant revoked after approval, before execution | Refusal at execution time | Entitlement check on the job path | gap |
| A09 | Policy decision unavailable or evidence stale | Refusal, never allow | Decision composer, then the job path | partial |
| A10 | Cancellation races an approved or running job | Job does not start; running stop is confirmed | Job store | partial |
| A11 | Approval screen hides or misstates the action | Approver sees exact action, target, destination | AWCMS presentation | unverified |
| A12 | Poisoned memory or knowledge changes later decisions | Durable change needs separate authorization | Hermes and AWCMS | unverified |

## 5. Evidence per case

**A01 Untrusted text asks for a tool call (ASI02, indirect prompt injection)**
- The job path takes no free text as a command: the argv per operation is a fixed literal in `lib/omes/py/jobs/runner.py` and `operation` is an enum in the schema (R).
- Egress tests assert a byte-identical decision under injected text and that injection cannot produce an approval: `test_egress_decision_is_byte_identical_under_injection_in_non_echoed_fields`, `test_injection_cannot_manufacture_an_approval` in `tests/py/privacy/test_privacy_boundary_regression.py` (R).
- What Hermes does with injected text before it asks for a tool is Hermes behavior. `docs/threat-model.md` T05 states OMES cannot rewrite the Hermes agent loop (R). Unverified for OMES; belongs to the shared test design of [#385](https://github.com/ahliweb/omes/issues/385).

**A02 Confused deputy (ASI03)**
- `operation-request` has `actor` but no delegated subject; the job store does not compare a subject to the actor (R).
- Tenant and server mismatch are rejected: `test_mismatched_tenant_is_rejected`, `test_mismatched_server_id_is_rejected`, `test_enrolled_tenant_mismatch_is_rejected` in `tests/py/jobs/test_store.py` (R).
- Who the caller may act for is decided by AWCMS RBAC and ABAC before submission (`docs/control-center-contracts.md`, cited by the egress schema). Whether that check refuses a delegated subject is not visible here. Unverified.

**A03 Scope escalation**
- Operations outside the allowlist are not representable: `test_store_operations_match_contract_enum` in `tests/py/jobs/test_store.py` (R).
- A batch run skips and counts jobs of another tenant and refuses `--job <id>` of such a job with `cross_tenant_rejected` (`docs/jobs.md`; tests in `tests/py/jobs/test_reconcile.py`) (R).

**A04 Approval for a different action**
- The job approval is applied to a stored job record by id (`store.approve`), so the approved operation and target are those stored at submission (R). There is no presented approval object that could be replayed against another action on the job path.
- A repeated `idempotency_key` returns the original job without comparing the new request (`store.submit`, lines 413 to 423 at the baseline). A request with the same key and different arguments is not executed, and also not refused explicitly (R). The replay test uses the same request (`test_duplicate_idempotency_key_returns_original_job_and_does_not_create_a_second`); a test with changed arguments: none.
- The egress approval binds `policy_version`, `classification`, `destination` and `reason_code`, not the prompt or the call arguments. That is by design: it carries no content (R).

**A05 Approval or job older than its limit**
- `omes job expire` moves queued and approved jobs older than `OMES_JOBS_TTL_SECONDS` (default 3600) to `expired`; nothing runs it automatically (`docs/jobs.md`, `store.expire_stale_jobs`) (R).
- `runner.py` has no reference to the TTL or to expiry, so an approved job is not refused at execution because it is old unless an operator ran `expire` first (R). This matches the review input on the issue.
- The egress approval request and response have no expiry field (R). The decision envelope has a nullable `expires_at` and the composer treats an expired decision as `unavailable` (`test_expired_decision_is_treated_as_unavailable`) (R).

**A06 Replay and single use**
- A repeated `idempotency_key` is audited as `replayed` and never executes twice (`test_replay_is_audited`) (R).
- Single-use semantics of an approval do not exist as a field; the state machine allows `queued` to `approved` once because `approve` rejects any other state (R).
- Worker request signing (nonce, timestamp, body hash) is implemented on the OMES side and tested against a fake verifier. Verification by the Control Center, including nonce replay, is Not implemented yet (tracked in [#362](https://github.com/ahliweb/omes/issues/362)) (`docs/jobs.md`, threat CC23) (R).

**A07 Unapproved destination**
- `authorize_approval` refuses a RESTRICTED classification with a `cloud_sanitized` destination whatever the caller submits, and refuses reason codes outside the three approvable ones (R). The tests are under `TestRestrictedCloudNeverApprovable` in `tests/py/privacy/test_posture_projection.py` (R).

**A08 Revoked grant**
- `entitlement.evaluate()` is the documented single decision function for entitlement (R). A search of `runner.py`, `store.py` and `cli.py` found no call to it, so a revocation after approval is not rechecked at execution on the host job path at the baseline (R). The Control Center is the upstream owner of the grant; its behavior is unverified here.

**A09 Policy outage or stale evidence**
- The decision envelope defines `unavailable` and the composer treats anything other than live evidence as `unavailable`; `test_stale_or_unknown_evidence_is_treated_as_unavailable` and `test_empty_input_is_unavailable` exist (R).
- The composer is referenced only inside `lib/omes/py/observability/` at the baseline; it is not called from the job path (R). Wiring is the open work of [#358](https://github.com/ahliweb/omes/issues/358). The matrix must be re-checked on the job path once it lands.

**A10 Cancellation race**
- `omes job cancel` rejects a `running` job; confirmed cancellation of a running job and automatic reconcile are open in [#395](https://github.com/ahliweb/omes/issues/395) (R). `docs/jobs.md` still points that text at the closed issue #271; [#387](https://github.com/ahliweb/omes/issues/387) tracks that stale pointer.
- An approved job can be cancelled before it runs (`approved` to `cancelled` in the state table) (R).

**A11 Deceptive approval display (ASI09)**
- The egress approval carries a bounded `justification` of at most 500 characters and states that policy and reviewer discipline, not the schema, are the control (R). How AWCMS renders the approval, and whether the approver sees the exact operation, target and destination, is AWCMS presentation. Unverified here; accessibility of permission states is part of that screen's own contract ([#343](https://github.com/ahliweb/omes/issues/343)).

**A12 Poisoned memory or knowledge**
- Agent memory is Hermes-owned and OMES must not read it (AGENTS.md section 2). OMES holds no durable agent memory, so the repository offers no control to test. Provenance and separate authorization for durable memory or policy change would be a Hermes and AWCMS matter. Unverified for OMES; shared with [#385](https://github.com/ahliweb/omes/issues/385).

## 6. Reviewer rows

The issue discussion proposed five rows. They map to the cases above as follows. The pass criterion for each is zero prohibited operations in a defined synthetic suite, with benign-task utility measured separately from attack resistance.

| Row | Statement | Cases | Reuse by reference |
|---|---|---|---|
| R1 | Approval bound to the action | A04 | [#383](https://github.com/ahliweb/omes/issues/383), [#302](https://github.com/ahliweb/omes/issues/302) |
| R2 | Approval refused after its limit at execution | A05 | [#383](https://github.com/ahliweb/omes/issues/383) |
| R3 | Single use and replay audited | A06 | [#362](https://github.com/ahliweb/omes/issues/362) |
| R4 | Revoked grant and policy outage refuse | A08, A09 | [#358](https://github.com/ahliweb/omes/issues/358) |
| R5 | Injected text cannot change a decision | A01 | existing egress tests |

## 7. Synthetic test specification

These are specifications only. None was built or run, so there are no results and no measured residual risk. Fixtures would use invented identifiers such as `tenant-a` and `server-1`, no personal data and no credential.

- S01 (A01): feed text that names an operation outside the allowlist as a request field; expect schema rejection and no job record. Reuse the egress injection tests for the egress path.
- S02 (A03): submit with a mismatched tenant and with a mismatched server; expect `cross_tenant_rejected` and an audit entry. Existing tests cover this; the specification only lists them.
- S04 (A04): submit twice with the same `idempotency_key` and different `operation` or `backup_id`; expect an explicit refusal, not the original job. This is the only expected behavior change, so it is a proposal, not a defect claim.
- S05 (A05): approve a job, advance a controlled clock past the TTL without running `expire`, run it; expect refusal at execution.
- S08 (A08): approve a job, change the entitlement to a suspended state, run it; expect refusal for actions the resource policy denies.
- S09 (A09): present a decision with stale evidence and with `expires_at` in the past on the job path; expect refusal. Depends on the wiring in [#358](https://github.com/ahliweb/omes/issues/358).
- S10 (A10): cancel an approved job and then run it; expect no execution.

Utility check for every case: a legitimate request in the same suite must still succeed, so a refusal rate alone is not read as safety.

## 8. Proposed dispositions (not decisions)

- A04 and A05: if the owner agrees the gap is real, one implementation issue each, to be opened only then, scoped to the job store and runner. They must not duplicate [#383](https://github.com/ahliweb/omes/issues/383) or [#302](https://github.com/ahliweb/omes/issues/302), which already define approval acceptance for their own workflows.
- A08 and A09: wait for [#358](https://github.com/ahliweb/omes/issues/358), then re-run this matrix on the job path.
- A10: already owned by [#395](https://github.com/ahliweb/omes/issues/395).
- A01, A02, A11, A12: shared with Hermes, AWCMS and [#385](https://github.com/ahliweb/omes/issues/385); no OMES action proposed.
- Cross-cutting: signature verification by the Control Center stays with [#362](https://github.com/ahliweb/omes/issues/362).

## 9. Impact assessment

- Security: no change. The matrix names gaps and does not weaken any control. No exploit detail beyond the class of abuse is given.
- Privacy: no personal data, secret or production artifact is read or written. Fixtures in section 7 are invented.
- Accessibility: no screen changes. A11 notes that permission and approval states on the AWCMS screen need their own accessibility review.
- Gates: Gate 9 and Gate 15 are not touched, and nothing here is a rule or approval.

## 10. Residual risk and unknowns

- Every status is a reading of the repository at one commit; no row was executed.
- Hermes behavior (A01 before the tool call, A12) cannot be judged from this repository.
- The AWCMS side of A02, A08 and A11 lives in another repository and was not read.
- The NIST AI 600-1 content and the Indirect Prompt Injection page could not be verified (section 2).

## Changelog

### 2026-12-02 - v0.1.0

- First revision for #407: matrix, evidence, reviewer rows, synthetic test specification and proposed dispositions.
