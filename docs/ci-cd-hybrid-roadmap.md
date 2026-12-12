# Agent orchestration and portable CI/CD: plan and boundaries

## Metadata

- Version: `v1.2.0`
- Last updated: `2026-12-12`
- Changeset: `Reconciled with ADR-0034, jobs.md and the authority boundaries; typed provider and Ansible integration marked as candidates, not implemented.`
- Tipe: `referensi`

Status: proposed plan, nothing here is implemented. Tracker: [#463](https://github.com/ahliweb/omes/issues/463). Every runtime claim below is `Not implemented yet (tracked in #463)`; a control that has not been run is `NOT_RUN`, never "verified".

## 1. What already exists (verified 2026-12-12 against `main` `89e02e8`)

Reuse these; this plan adds no parallel mechanism.

- **Job interface.** `omes job submit|approve|run|status|cancel|list|expire|reconcile` with an idempotency key, a derived job ID, a required `correlation_id`, external policy decisions that are re-checked at run time, and a fixed allowlisted operation table ([docs/jobs.md](jobs.md)).
- **Per-PR check.** `scripts/ci-local.sh` is the required per-PR check. The workflows in `.github/workflows/` run only on manual `workflow_dispatch` on GitHub-hosted `ubuntu-24.04` runners ([ADR-0034](adr/0034-local-ci-as-the-per-pr-check.md), [docs/ci.md](ci.md)). Per-PR results are self-reported; the release gate (`scripts/release.sh`) fails closed on SHA-bound evidence.
- **Security leg.** Secret scanning and SAST are in the existing `keamanan` workflow and `docs/ci.md`; CodeQL is not used. This plan adds no scanner.
- **Optional adapter precedent.** Coolify is an optional later deployment adapter with fake-provider contracts and no live integration ([docs/coolify-adapter.md](coolify-adapter.md)).
- **Architecture gate.** New capabilities are recorded in `architecture/capabilities.json` and checked by `scripts/check-architecture.py` (AGENTS.md section 2, ADR-0017).

## 2. Authority boundaries (unchanged)

```mermaid
flowchart LR
    Agent[Orchestrating agent] -->|requests a job| Jobs[OMES job interface]
    Jobs -->|allowlisted operation| Host[OMES host lifecycle]
    Ext[External provider, optional] -.->|observe_only for OMES resources| Host
    Human[Human approval and release lock] --> Jobs
```

The diagram shows that an agent only requests jobs, a human approval and release lock gate deployment, and an external provider is limited to observing OMES-owned resources.

- An agent requests a job; it never approves its own request and never holds a production secret. Deny by default.
- OMES keeps the lifecycle of its own host (install, service, hardening, backup, rollback). A candidate external provider is `observe_only` for resources OMES owns: it may inspect and report, and it may not plan or execute changes on them.
- A timeout or an accepted asynchronous request is not success; reconcile state before reporting (AGENTS.md section 3).
- Public CI stays on GitHub-hosted runners; any additional execution place is an optional, independent adapter and is never required to pass a PR.

## 3. Candidate work for #463 (not implemented)

1. **Audit first.** Compare this plan with `docs/agent-orchestration-roadmap.md`, `docs/jobs.md`, `docs/coolify-adapter.md` and the open issues, and consolidate rather than duplicate. Not done in this document.
2. **Evidence model.** Evidence bound to the exact commit SHA and a pipeline digest, with artifact digests and an explicit state separating `NOT_RUN`, `stale` and `verified`. Extends the existing release-gate evidence; needs a contract change under `contracts/` with schema, fixtures and `scripts/check-contracts.py`.
3. **Adapter semantics.** Submit, status and cancel map to the existing `omes job` commands; any new operation name needs the schema, fixtures and upstream enum test together (AGENTS.md section 5).
4. **Failure tests.** Provider outage, duplicate dispatch and resume without a double deploy, using fake providers; no live credentials in default CI.
5. **Human gate and release lock** before any deployment; the lock itself is owned by the deployment system, not by OMES.

Any new capability needs an entry in `architecture/capabilities.json` and, if it adds a boundary, an ADR.

## 4. Optional Ansible provider and DevSecOps controls (candidate)

No Ansible contract, adapter or provider exists in this repository today, and there is no agreed provider contract yet: this section proposes one for review.

- **Typed provider operations** (proposal): `capabilities`, `validate`, `inspect`, `plan`, `execute`, `verify`, `evidence`. The provider is optional; OMES must work, and its tests must pass, without it.
- **Never accepted from an agent or a PR:** free-form shell, free-form extra variables, secrets. Unauthorized operations are denied; the agent does not approve its own operation.
- **Plan then execute** with an approval bound to the plan, target and digest; a stale plan is rejected; duplicate requests are idempotent; rollback and recovery are tested.
- **Operator rules if Ansible is used:** reviewed roles and inventory, a pinned isolated execution environment, check mode is not a sandbox, preview credentials are read-only, syntax and lint checks, two convergence runs and postcondition checks.
- **DevSecOps chain:** threat model and data classification, review, secret/SAST/SCA and IaC lint per ecosystem using the existing pipeline, pinned dependencies and toolchain, SBOM/provenance/signing per artifact, negative and integration tests, release gate with least-privilege deployment, then monitoring, drift, CVE, incident and rollback handling. Reuse the canonical pipeline and existing controls; add no redundant scanner.
- **Evidence:** exact SHA, toolchain, policy and artifact digests; `NOT_RUN` is not verified.

## 5. Acceptance criteria (all open)

- [ ] Existing ADRs, workflows and issues audited and consolidated (section 3 item 1).
- [ ] Atomic implementation with normal and failure tests, SHA and artifact evidence, and `scripts/ci-local.sh` evidence at the PR head.
- [ ] Runbook, changelog fragment, index and rollback updated; no server, secret or permission changed without the owner's procedure.
- [ ] Review by the repository owner: this PR is `REVIEW_REQUIRED` and is not approved by the agent that edits it.

## 6. References

[GitHub self-hosted runners](https://docs.github.com/en/actions/reference/runners/self-hosted-runners) · [Secure use](https://docs.github.com/en/actions/reference/security/secure-use) · [Docker security](https://docs.docker.com/engine/security/) · [Ansible check mode](https://docs.ansible.com/projects/ansible/latest/playbook_guide/playbooks_checkmode.html) · [NIST SSDF](https://csrc.nist.gov/pubs/sp/800/218/final) · [SLSA](https://slsa.dev/)

## Changelog

### 2026-12-12 - v1.2.0

- Rewritten in English and reconciled with ADR-0034, `docs/jobs.md` and the authority boundaries; added what already exists; typed provider and Ansible integration marked as candidates with no existing contract; removed the claim of an agreed contract.

### 2026-12-12 - v1.1.0

- DevSecOps and Ansible plan and acceptance criteria (Indonesian draft).

### 2026-12-12 - v1.0.0

- Baseline roadmap; no runtime change.
