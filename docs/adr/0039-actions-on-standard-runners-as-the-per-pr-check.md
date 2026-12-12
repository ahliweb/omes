# ADR-0039 — GitHub Actions on Standard Runners as the Per-PR Check

- **Status:** Accepted
- **Date:** 2026-12-13
- **Decision maker:** @ahliweb (internal cross-portfolio standard DL-170, 2026-12-13; implemented in [Issue #468](https://github.com/ahliweb/omes/issues/468))
- **Related:** [ADR-0034](0034-local-ci-as-the-per-pr-check.md), ADR-0009, ADR-0010, [ADR-0026](0026-upstream-drift-automation.md), [docs/ci.md](../ci.md) sections 1 and 10, [docs/business/release-gates.md](../business/release-gates.md), [Issue #312](https://github.com/ahliweb/omes/issues/312), [Issue #315](https://github.com/ahliweb/omes/issues/315).
- **Supersedes / Amends:** Amends ADR-0034 decisions 2 and 3: GitHub Actions on standard GitHub-hosted runners is the per-PR check again (Option A of the ADR-0034 options table). ADR-0034 decision 1 (the local runner) and decision 4 (the fail-closed release gate) stay in force.

---

## Context

The internal cross-portfolio standard (DL-170) requires every public repository to run all CI and GitHub Actions jobs, including the required per-PR checks, on standard GitHub-hosted runners, which are free for public repositories. Larger runners and self-hosted runners are not allowed for public repositories. Local CI stays as a supplement and must not be the only merge gate.

This repository is public. ADR-0034 made `scripts/ci-local.sh` the per-PR check and made `lint.yml` and `compatibility.yml` manual-only, so per-PR results were self-reported and not enforced by GitHub. That deviates from the standard.

## Decision

1. `lint.yml` and `compatibility.yml` trigger on `pull_request`, on `push` to `main` and on `workflow_dispatch`. `keamanan.yml` already does (issue #411). No job uses a `paths` filter, so every job can be a required check.
2. All jobs stay on standard GitHub-hosted runners (`ubuntu-24.04`). No larger or self-hosted runner label is added.
3. `scripts/ci-local.sh` remains a local pre-push aid and the source of SHA-bound evidence for the release gate (ADR-0034 decision 4, issue #315). It is no longer the per-PR gate. Its `workflow-sync` job keeps every workflow job paired with a local counterpart.
4. `upstream-drift.yml` stays manual-only. It is advisory, it is not a merge gate, and it needs an `issues: write` token that would fail on fork pull requests (ADR-0026). The weekly schedule of `compatibility.yml` stays removed, so `graphify-real-smoke` still runs only on manual dispatch.
5. Marking the new check names as required in branch protection is an owner action outside the repository files. No pull request changes it.

## Consequences

- GitHub enforces the per-PR checks again. Dependabot pull requests get check runs again.
- A pull request still carries its `scripts/ci-local.sh` summary as supplementary evidence, but a pasted summary is no longer the merge gate.
- Actions minutes are free for a public repository, so the cost reason behind ADR-0034 no longer applies.
- Reversing this decision again would deviate from the internal cross-portfolio standard and needs a new owner decision.
