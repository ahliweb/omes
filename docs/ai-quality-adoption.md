# AI output quality and external concept adoption

## Metadata

- Version: `v1.0.0`
- Last updated: `2026-12-16`
- Changeset: `Add task-specific evidence-first quality guidance`

## Scope and status
Agent orchestration. Documentation proposal only; follow AGENTS.md where present and existing ADRs. Use available internal cross-portfolio skill procedures; no duplicate canonical skill registry or permission grant.

## Applicable procedure
Integrate evidence status into job acceptance and mission control; Hermes owns agent runtime and skill execution. Do not duplicate runtime. Consider video jobs as a future provider-neutral workflow with approved budget, cancellation, sandbox and traceable QA. Review UI only where applicable.

1. Define task, audience, constraints, acceptance criteria, approved stack and authority. For UI, require direction and real controls; verify keyboard, accessibility, responsive layout, loading/empty/error/permission states, truthful claims. For comments preserve rationale, legal notices and invariants; no executable edits in comment-only review.
2. For API/cloud tasks use current contracts, input validation, authorization, data isolation, retry/timeout, secret handling and negative tests. UI style rules do not apply to backend/data/infra/test-only work.
3. For educational/media/knowledge tasks verify source facts, rights, original content, data classification, provider/model provenance, reproducibility and human review. No copying protected expression. No paid or external execution without authorization.
4. Report PASS / FAIL / NOT RUN / N/A per applicable check, evidence path/command, environment, severity and remediation; justify N/A. Required FAIL/NOT RUN blocks readiness. Run native checks without weakening them. Independent review and mandatory CI precede merge; future implementation remains subject to applicable AWSES gates 9/15. No production or runtime changes in this PR.

## Sources and license boundaries
- [Anti-Slop](https://github.com/miqdadbadjuber/anti-slop), MIT (Miqdad Badjuber, 2026); concepts only, seven skills reviewed.
- [David Alfa Sunarna public repositories](https://github.com/davidalfasunarna?tab=repositories), including [3D Engineering Video](https://github.com/davidalfasunarna/3d-engineering-video-claude-skills) GPL v3; no code or skill copied. Other historical repositories with missing license are concepts only; social-media MIT defense reference; empty http-deep-linking has no implementation evidence.
- [WCAG 2.2](https://www.w3.org/TR/WCAG22/), [OWASP ASVS](https://owasp.org/www-project-application-security-verification-standard/). ISO/IEC 25010, 27001/27002/27005, 20000-1 and 22301 mapping where applicable, not certification. Audit and pin any future vendor imports; retain notices and record provenance.

## Changelog

### 2026-12-16 - v1.0.0

- Add task-specific evidence-first quality guidance.
