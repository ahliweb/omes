# AI output quality and external concept adoption

## Metadata

- Version: v1.0.1
- Last updated: 2026-12-16
- Changeset: moved to docs/research, corrected scope, repository gate wording and concept-only licence wording
- Status: research proposal only (#472); no gate approval, no change to any module, job, contract, runtime or CI.
- Tracker: [#472](https://github.com/ahliweb/omes/issues/472)

## Scope and status

OMES is a Bash-based Ubuntu Server and Linux Mint compatibility layer and deployment toolkit that integrates Hermes Agent as its automation layer. This is a research proposal only: it changes no module, job, contract or runtime and adopts nothing. Follow AGENTS.md and existing ADRs. This document is self-contained: it neither depends on nor grants any procedure or permission outside this repository.

## Applicable procedure

Integrate evidence status into job acceptance in the `omes job` runner and at the AWCMS Control Center boundary (implemented in ahliweb/awcms, not here); Hermes owns agent runtime and skill execution. Do not duplicate runtime. Review UI only where applicable.

1. Define task, audience, constraints, acceptance criteria, approved stack and authority. For UI, require direction and real controls; verify keyboard, accessibility, responsive layout, loading/empty/error/permission states, truthful claims. For comments preserve rationale, legal notices and invariants; no executable edits in comment-only review.
2. For API/cloud tasks use current contracts, input validation, authorization, data isolation, retry/timeout, secret handling and negative tests. UI style rules do not apply to backend/data/infra/test-only work.
3. For educational/media/knowledge tasks verify source facts, rights, original content, data classification, provider/model provenance, reproducibility and human review. No copying protected expression. No paid or external execution without authorization.
4. Report PASS / FAIL / NOT RUN / N/A per applicable check, evidence path/command, environment, severity and remediation; justify N/A. Required FAIL/NOT RUN blocks readiness. Run native checks without weakening them. Independent review and mandatory CI precede merge. No production or runtime changes.

Future implementation remains subject to this repository's release gates (`docs/business/release-gates.md`) and the issue, one-branch, one-PR rules in CONTRIBUTING.md. This document approves no gate and records no UAT or legal authorization.

## Sources and license boundaries

Concept-only adoption; nothing imported.

- Anti-Slop (https://github.com/miqdadbadjuber/anti-slop), MIT, Copyright (c) 2026 Miqdad Badjuber, checked 2026-12-16: its seven skills were read as concepts only. No file, rule text, prompt or asset was copied or imported.
- Repositories of the public account davidalfasunarna (list: https://github.com/davidalfasunarna?tab=repositories, checked 2026-12-16) were read as concepts only; nothing was imported. 3d-engineering-video-claude-skills is GPL-3.0: no code, prompt or skill text may be copied here. Repositories with no declared licence grant no right to copy. social-media (MIT) is cited only as a concept reference. http-deep-linking is an empty repository and is not evidence of any implementation.
- [WCAG 2.2](https://www.w3.org/TR/WCAG22/) and [OWASP ASVS](https://owasp.org/www-project-application-security-verification-standard/) are used as vocabulary and checklists. ISO/IEC 25010, ISO/IEC 27001/27002/27005, ISO/IEC 20000-1 and ISO 22301 are named only as vocabulary. This document claims no mapping, conformance or certification and reproduces no ISO text.
- Before any future vendor import: pin the revision, audit dependencies and licence, retain notices and record provenance.

## Changelog

### 2026-12-16 - v1.0.1

- Moved to docs/research, corrected scope, gate and licence wording; indexed in docs/README.md; added change fragment.

### 2026-12-16 - v1.0.0

- Add task-specific evidence-first quality guidance.
