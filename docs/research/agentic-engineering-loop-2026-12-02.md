# Agentic Engineering Loop — OMES: orchestration boundary and durable evidence

## Metadata
- Version: v0.2.1
- Last updated: 2026-12-02
- Changeset: corrected external references against a verification pass, verified internal handoff, reviewer-isolation and runtime-boundary claims against the repository, replaced the baseline SHA, added the change fragment and the docs index entry.
- Status: research/reference only (proposed); no Gate 9/15 approval, no install or deployment, no change to any rule, contract, code, dependency or CI.
- Tracker: [#419](https://github.com/ahliweb/omes/issues/419) (open; draft PR #420)
- Read baseline: `origin/main` `7886c024a70c133b2847e17202d87684418f8f8d` (commit date 2026-11-30, read from a local clone on 2026-12-02). This is a documentation read, not a code, migration or CI audit.
- Authority: repo ADRs, AGENTS.md and the internal cross-portfolio standard take precedence over this document.

## Repository disposition (proposed)

OMES owns host compatibility, install, service lifecycle, health, backup, restore and provenance. Hermes owns agent runtime behavior, reasoning, sessions, memory and delegation ([AGENTS.md §2](../../AGENTS.md), [ADR-0013](../adr/0013-agent-runtime-boundary.md), [ADR-0017](../adr/0017-upstream-first-ownership-and-boundary-enforcement.md), [ADR-0032](../adr/0032-multi-agent-control-patterns-boundary.md)). This document therefore proposes no OMES scheduler, coordinator, handoff store, review engine or budget meter.

Disposition per concept, using the repo vocabulary (DELEGATE, ADAPT, DEFER, REJECT):

- Handoff of an agent run across a restart or a context reset: DELEGATE to Hermes. At the pinned Hermes baseline a running child is not resumed and becomes `unknown`; OMES only consumes that state as non-success.
- Handoff of a host operation: OMES already owns it through the job store, the idempotency index and `omes job reconcile`.
- Isolated review context: DELEGATE. Hermes children start with fresh context and return only a final summary. Whether a review is independent is a process rule of the repo, not an OMES capability.
- Per-writer workspace: DELEGATE. The Hermes switch is `delegation.worktree_isolation`, default `false` at the baseline.
- Budget evidence: OMES reports configured limits only (`omes health budget`); token and spend usage are unobservable and reported as unknown.
- Approval evidence: carry an opaque `approval_ref` only; OMES never creates or infers an approval.
- Anything beyond these (a handoff schema, a reviewer-isolation check, a context-budget meter): DEFER until an approved interface exists. A candidate would extend [#355](https://github.com/ahliweb/omes/issues/355) or [#276](https://github.com/ahliweb/omes/issues/276) rather than open a parallel issue.

## Local verification of internal claims (2026-12-02)

Evidence class **R**: read in this repository at the baseline above. GitHub issue states were read on the same day.

- R: ownership split OMES versus Hermes is stated in AGENTS.md §2 and enforced by linter rule R9 (reserves `acp`, `coordinator`, `subagent(s)`); AGENTS.md §2 states OMES does not mediate all Hermes-native tool execution.
- R: [docs/multi-agent-control-patterns.md](../multi-agent-control-patterns.md) records that a running Hermes child is not resumed after a restart (its attempt becomes `unknown`), that children start with fresh context and the parent receives only the final summary, and that `delegation.worktree_isolation` defaults to `false`. Those statements cite the Hermes `v2026.9.24` delegation page; they were not re-read upstream here.
- R: host-job handoff exists: `lib/omes/py/jobs/` holds the job store, idempotency index (replay returns the original job) and orphan reconciliation; confirmed cancellation of a running job is not implemented yet (tracked in #271, closed).
- R: `omes health budget` reports configured Hermes run limits only; usage is unobservable (documented in docs/cli.md and the multi-agent doc §4.1).
- R: the policy-decision envelope carries only an opaque `approval_ref` (`contracts/observability/v1/policy-decision.schema.json`); wiring into emitting authorities is not implemented yet (tracked in #274, closed).
- R: no handoff manifest, reviewer-isolation check or context-budget meter exists in OMES. No open issue owns them; the closest open items are #355 (coordinator tier policy and conflict keys) and #276 (workload isolation). Issue #419 itself is research only.
- R: AGENTS.md §4 places product work on the internal development flow v2.0.0 and cites its step 4 (operator-facing interface) and step 11 (interface, then host logic, then integration). The 18-step list and Gates 9 and 15 are not reproduced in this repository, so the lifecycle table below is a proposed mapping, not a verified one.
- R: per-PR verification is `./scripts/ci-local.sh`; GitHub Actions run only on manual dispatch since #312 ([docs/ci.md](../ci.md)). Documentation-only changes need the link checker, `git diff --check` and change-fragment validation (AGENTS.md §6).

## Candidate pilot (not run)

Synthetic interruption in an isolated environment, using a fake provider and no real host mutation. Validate pinned refs, worktree isolation, restart and handoff, denial of unapproved egress, duplicate task replay, stale approval and missing evidence. Show that the host is not mutated without an authorized action. Record the actual provider capability observed. No result exists; nothing here claims the scenario passes today.

- Pilot rollback: the pilot is synthetic, in an isolated environment with a fake provider and no real host mutation. Rollback means stopping the pilot run and discarding its artifacts, worktrees and branch. No host state needs to be restored, and no rule, contract or code changes.
- Pass criteria: every run leaves a handoff note with commit SHA, commands and real exit codes; an independent reviewer finds no skipped gate; unapproved egress is denied and a stale approval is rejected; the host is not mutated without an authorized action; no rule or code change results.
- Fail criteria: evidence is missing, a gate was bypassed, or a claim has no source. On failure the pilot is stopped, rolled back as above, and the finding recorded on #419.

## Evidence and decision status

Labels follow the verification pass of 2026-12-02. VERIFIED means the cited page or metadata was read in that pass. Pages that refused automated access (iso.org and the INFORMS site returned HTTP 403) are reported as "reported by source, not verified directly".

- VERIFIED (source content): the Dosen Ngoding article (26 November 2026) describes one loop from requirements interview (grilling) to retrospective. Its "Step 0, choose the stack first" is stated by the author to be the author's own addition. It runs one ticket per session and runs unblocked tickets in parallel sub-agents. "Task graph" is this report's paraphrase, not the article's term. It also describes review in a fresh-context sub-agent against the spec and code standards, risk-based human review ("merge danger"), stacked diffs, and a preference for deterministic feedback (lint, type check, tests, CI).
- VERIFIED (source metadata): the Matt Pocock skills repository at commit `fe3b143d813e0d9f0b22531e4e4c5f239745d643` (2026-11-30, GPG verified); the root LICENSE is MIT. The AI Hero skills page lists the main flow skills; the detailed order is on linked pages not read here. AI Hero's v1.3 changelog entry (2026-10-05) records renaming the consumer convention `CONTEXT.md` to `GLOSSARY.md`; the git commit that renamed the repository's own file is dated 2026-09-17 (author date 2026-08-15). The file did not change on 2026-10-05. No external source code is copied or installed. Pin provenance and review third-party notices before any adoption.
- VERIFIED (research metadata, via DOI and Crossref): Cui et al., Management Science vol. 72 (2026): three field experiments, 4,867 developers, +26.08% completed tasks (standard error 10.3%); the abstract states each experiment is noisy and results vary across experiments (Microsoft, Accenture and one Fortune 100 company).
- VERIFIED (abstract): Becker et al. (METR, 2025, arXiv 2507.09089): 16 developers with moderate AI experience, 246 tasks in mature projects, 19% longer completion time. The two studies have different outcomes and settings and their effect sizes are not comparable.
- VERIFIED (page read): the METR update of 2026-02-24 says developers are now more sped up, that data gives only very weak evidence of the size, and that selection bias likely biases the speed-up estimate downward, with other measurement problems.
- VERIFIED (citation): Liu et al., "Lost in the Middle", TACL vol. 12 (2024): performance is best when relevant information is at the start or end of the context and degrades in the middle. The statement that no universal 120–150k token threshold exists is this report's own, not a claim of that paper; the issue treats 120–150k only as a heuristic.
- VERIFIED (page read): Anthropic, "Effective context engineering for AI agents" (29 September 2025) discusses compaction, structured note-taking and sub-agent architectures.
- VERIFIED (page read): DORA 2025 states that AI's primary role is that of an amplifier, "magnifying the strengths of high-performing organizations".
- VERIFIED (page read): NIST SP 800-218 SSDF v1.1, final, February 2022.
- PROPOSED: adaptive context budget calibrated by model, issue and evidence, independent review dimensions, and a retrospective-to-guardrail workflow. No policy, benchmark result or production capability is asserted.
- DEFERRED: installation, product code, dependency changes, model routing change, global rollout, automatic merge or deploy, and policy changes, pending applicable review and owner decision.

## Lifecycle mapping and operational method

Proposed mapping of the loop onto the internal development flow (steps as named by the standard; not reproduced in this repo):

- Stack and ownership: step 1. Artifact: existing ADR, owner and boundaries.
- Grilling: steps 1–8. Artifact: open questions, requirements, glossary, ADR, prototype.
- Spec and tickets: steps 9–10. Artifact: Definition of Ready record, atomic issue and dependency graph.
- Implement: step 11. Artifact: TDD vertical slice, diff and tests.
- Review: step 12. Artifact: independent spec, standards, security and applicable performance review.
- Release: steps 13–17. Artifact: applicable staging and UAT, Gate 15, evidence and recovery.
- Retro: step 18 and after a session. Artifact: root cause, proposed guardrail, follow-up issue.

Small changes use the existing approved short path only when its criteria are met. No code before Gate 9 where applicable. No mega-PR and no automatic merge in conflict with repo policy (one issue, one branch, one PR; CONTRIBUTING.md §3). Risk-based human review does not replace required approvals. Feature flags and stacked diffs are options only if individually testable and approved; production testing never substitutes for mandatory checks. A prototype is a marked disposable spike, not automatically production code. Keep this repo's stack and terms; do not create a competing glossary or standard.

## Context, verification and retrospective

Suggested handoff record, proposed and owned by the agent runtime or the issue tracker, not by OMES: schema version, repository, issue, base and head SHA, stage, approved spec and ADR refs, permitted files and actions, changed files, actual test commands and results, failures, unresolved questions, next action and approval status. Store references rather than sensitive session contents. Validate live refs and scope at resume. Never infer approval from a summary. Use a fresh reviewer context pinned to the diff and spec. Use deterministic tests, lint and CI for mechanical violations rather than growing prompts; shrink-only baselines only where the repo allows. Retro findings return to the owning lifecycle step and require re-review where relevant.

## Risk and controls

- Untrusted content or skill: treat as data (AGENTS.md §8); least privilege, pin and review. Evidence: provenance and an adversarial test.
- Context loss: adaptive budget and verified handoff. Evidence: a resume scenario and rejection of a stale SHA.
- Scope creep: issue boundary and an isolated worktree. Evidence: diff and a negative test.
- False test claim: independent verification. Evidence: exact command, exit status and commit SHA.
- Security regression: threat and control trace, deny by default. Evidence: negative test and CI.
- Irreversible change: risk gate and recovery proof. Evidence: approved decision and restore or rollback.
- Data exposure: redaction, purpose limitation and retention. Evidence: synthetic privacy test.

## Pilot measurement

Compare matched issue strata (risk, complexity, codebase familiarity, model and tool, date). Record lead time, human review time, first-pass acceptance, rework, escaped defects, security regressions, context resets, handoff failures, actual cost and equivalent API cost separately, change failure and recovery. Do not use lines of code or issue count alone. Baseline and thresholds require an owner decision; no gains are invented. Report missing data and confounders. Pilot only when authorized.

## Standards and references

Applicability mapping, not certification and not a clause-level audit.

Edition labels are reported by secondary sources and were not verified on iso.org (HTTP 403):

- ISO/IEC 42001:2023, AI management system (published; IEC webstore).
- ISO/IEC 27001:2022: not verified in the verification pass; edition stated from general knowledge only.
- ISO/IEC 27002:2022 (current edition, replaces 2013).
- ISO/IEC 27005: 2022 listed; whether it is the current edition is not confirmed.
- ISO/IEC 27017:2026 and ISO/IEC 27018:2025 (edition 3), ISO/IEC 27701:2025 (edition 2): reported by secondary sources.
- ISO/IEC 27034 series: part and year not verified; cite a part and year before any use.
- ISO/IEC 20000-1: 2018 with Amd 1:2024 observed; latest edition not confirmed.
- ISO 22301: 2019 with Amd 1:2024 observed; latest edition not confirmed.
- ISO/IEC 15408: edition not verified; none is stated here.
- ISO/IEC/IEEE 12207:2026 (lifecycle): reported by secondary sources, published 2026-04.

Other frameworks: NIST SSDF v1.1 (secure SDLC), OWASP Top 10 for Agentic Applications and the Agent Control Standard (both referenced in the OWASP GenAI announcement of 1 September 2026). Indonesia: UU 27/2022 PDP, PP 71/2019 PSE, and UU 1/2024 (second amendment of UU 11/2008 on ITE). The JDIH page for UU 27/2022 shows inconsistent status fields (metadata "Berlaku", status section "Belum Tersedia"). Assess sector rules and later changes before any compliance claim.

1. Dosen Ngoding, *Kuliah AI Engineering pakai mattpocock/skills*: https://dosenngoding.com/blog/ai-engineering (article retrieved 2026-12-02; no byline, footer credits the site owner).
2. Video: https://www.youtube.com/watch?v=Zr6_B27mMZc (only metadata verified: title, channel, upload date 2026-12-01; no transcript read and no content claimed).
3. Matt Pocock, skills: https://github.com/mattpocock/skills/tree/fe3b143d813e0d9f0b22531e4e4c5f239745d643 ; https://www.aihero.dev/skills
4. Cui et al., Management Science (2026): https://doi.org/10.1287/mnsc.2025.00535 (INFORMS page refused automated access; metadata via Crossref).
5. Becker et al., METR (2025): https://arxiv.org/abs/2507.09089 ; update: https://metr.org/blog/2026-02-24-uplift-update/
6. Liu et al., TACL (2024): https://aclanthology.org/2024.tacl-1.9/
7. Anthropic: https://www.anthropic.com/research/effective-context-engineering-for-ai-agents
8. DORA: https://dora.dev/research/publications/
9. NIST: https://csrc.nist.gov/pubs/sp/800/218/final
10. ISO (not opened directly; HTTP 403): https://www.iso.org/standard/42001 ; https://www.iso.org/standard/27001 ; https://www.iso.org/standard/27017 ; https://www.iso.org/standard/27701 ; https://www.iso.org/standard/90219.html (ISO/IEC/IEEE 12207:2026; the page 63712 is the 2017 edition, not 2026).
11. OWASP official announcement: https://genai.owasp.org/2026/09/01/owasp-genai-security-project-unveils-2026-top-10-for-llm-applications-new-agent-control-standard-and-sponsors-as-community-tops-30000-members/
12. JDIH BPK: https://peraturan.bpk.go.id/Details/229798/uu-no-27-tahun-2022 ; https://peraturan.bpk.go.id/Details/122030/pp-no-71-tahun-2019 ; https://peraturan.bpk.go.id/details/274494/uu-no-1-tahun-2024

## Verification and rollback

Documentation-only. Checks run for this revision are listed in the PR description. Reviewer checks: source links, claim labels, confidentiality, metadata, and the docs index entry. Revert this documentation PR if inconsistent. Acceptance: evidence for each proposed pilot before any normative adoption. No runtime changes, migration, deployment or production evidence.

## Changelog
- v0.2.1 (2026-12-02): pilot gains rollback and pass/fail criteria (issue acceptance).
- v0.2.0 (2026-12-02): reference corrections from a verification pass; verified internal claims; new baseline SHA; ISO editions downgraded to reported-by-source; fragment and index entry added.
- v0.1.0 (2026-12-02): initial non-binding research and pilot proposal.
