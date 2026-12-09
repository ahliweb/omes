# Data protection impact assessment (DPIA) draft: consented voice cloning

> **Draft — pending controller and data protection officer (DPO) acceptance. Not legal advice. Article references are an engineering mapping and must be checked by counsel against the official texts before use.** Accepting a DPIA is a legal act of the data controller together with the DPO. An AI agent cannot accept, approve or sign it, and nothing in this document records an acceptance.

- Version: 0.1.0
- Last updated: 2026-12-09
- Changeset: `changes/335-voice-clone-design.md`
- Status: **Draft; every decision below is open.** No processing described here exists: Not implemented yet (tracked in #336 to #342).
- Related: [ADR-0035](adr/0035-consented-voice-cloning-via-hermes-command-provider.md) (Proposed), [voice-clone-integration.md](voice-clone-integration.md), [voice-clone-engine-evaluation.md](voice-clone-engine-evaluation.md), [ai-data-privacy-and-model-security.md](ai-data-privacy-and-model-security.md) sections 4 and 15, issues #332 and #335
- Method: structure follows ISO/IEC 29134 (prepare, perform, follow up) and risk wording follows ISO/IEC 27005, as alignment only. No certification is implied. **Retention values are PROPOSALS for the controller to decide, not decisions.**

## 1. Purpose and scope

Assess the processing in epic #332: a consenting speaker records a consent statement and an enrollment recording; the host stores a voice profile; text is synthesized in that voice for delivery through Hermes channels, on operator-controlled hardware only. Out of scope: any customer-facing or multi-tenant use (needs a new review), enrollment through chat channels, and any cloud processing of voice data.

## 2. Roles (to be confirmed, checklist C1 to C4)

| Role | Proposed reading | Decision |
|---|---|---|
| Controller | The operator organisation that decides the purposes and means of the voice processing | **Open (C1)** |
| Processor | Any hosting party or the OMES maintainers, if they process on the controller's behalf | **Open (C1)** |
| DPO | Whether one is required depends on the conditions in the applicable law | **Open (C2)** |
| Data subjects | The enrolled speakers; recipients of synthesized audio; evaluation test speakers (#334, #342) | n/a |
| Audience | Internal operator use only; customer-facing use needs a new DPIA review | **Open (C3)** |
| EU nexus | Whether EU data subjects or an EU establishment are involved, and whether EU AI Act Article 50 applies | **Open (C4)** |

## 3. Description of the processing

1. **Enrollment.** Two local recordings (consent and enrollment) are validated, the consent clip is transcribed locally and checked against a statement and a random challenge phrase, a speaker-similarity check compares the two clips, and the operator attests. A voice profile (reference audio and a derived speaker embedding) is stored encrypted per profile.
2. **Synthesis.** A Hermes command provider invokes an allowlisted OMES wrapper with a profile identifier and a text file; a local engine with network egress denied produces audio, watermarked and marked as AI-generated; Hermes delivers it and keeps its own audio cache.
3. **Revocation and erasure.** The speaker can revoke consent at any time; synthesis is blocked at once and the data are erased according to section 4.
4. **Evaluation.** The engine evaluation and release tests may process consented test speakers' voices, or synthetic data.

The speaker-similarity step is itself biometric processing and is in the scope of this assessment. Similarity alone does not prove consent; see the risk register.

## 4. Data inventory, PROPOSED retention and erasure

All voice items are `RESTRICTED` (ADR-0029). "PROPOSED" values are suggestions for the controller (checklist C9 and C10) and may be changed or rejected. Every `RESTRICTED` item has a retention and an erasure path here; a missing one is a blocking defect.

| Data item (class) | Purpose | Location | PROPOSED retention | Erasure path | Backup treatment |
|---|---|---|---|---|---|
| Consent statement clip (`RESTRICTED`) | Prove consent and run the same-speaker check | OMES profile store, encrypted per profile | Verification period only: delete when the enrollment decision is recorded, at most 7 days | Delete at verification end or at revocation | Excluded by default (#235) |
| Enrollment and reference audio (`RESTRICTED`) | Engine conditioning | OMES profile store, encrypted per profile | Life of the profile; review interval PROPOSED at 12 months, aligned with consent expiry | Immediate at revocation | Excluded; if the controller opts in, a per-profile key deleted at revocation |
| Speaker embedding and derived profile (`RESTRICTED`) | Synthesis | Same | Life of the profile | Immediate at revocation | Same as above |
| Speaker-verification score (internal) | Gate decision | Audit and consent-evidence metadata | With the consent-evidence record | Follows the evidence policy | Normal log policy |
| Synthesized output, OMES-held (confidential or higher, depends on the text) | Delivery | Output path given by Hermes; OMES keeps no copy | None held by OMES (PROPOSED: zero retention in OMES) | n/a for OMES; see the next row | Excluded |
| Synthesized output, Hermes-held audio cache (confidential or higher) | Delivery by Hermes | Hermes audio cache (evidence: files older than 24 hours are removed in the gateway path; CLI-only behaviour unknown) | Set by Hermes, not by OMES | **`manual_intervention`:** no supported Hermes interface found to erase a specific file; residual risk (checklist C11) | Excluded |
| Input text | Synthesis | Never persisted by OMES | None | n/a | n/a |
| Audit record (metadata: profile id, keyed text hash, length, duration, watermark id, result, correlation id) | Accountability | OMES audit log | PROPOSED 12 months, aligned with the security-log policy | Per the audit policy | Normal log policy |
| Consent evidence record (hashes, scores, statement and phrase versions, operator id, time; no audio, no transcript) | Evidence of consent | OMES evidence store | **Open tension:** proof of consent versus erasure. PROPOSED: keep for the life of the profile plus 24 months, with no audio. Counsel to decide (checklist C9) | Per the decision | Normal |
| Operator attestation and consent-text version | Evidence | Evidence store | Same as the consent evidence record | Same | Normal |
| Test speakers' recordings and generated test audio (`RESTRICTED`) | Evaluation (#334, #342) | Disposable evaluation host only; never committed | Until the evaluation report is complete, PROPOSED at most 30 days, then deleted | On request and at the end of the evaluation | Excluded |
| Listener-panel ratings (internal) | Subjective evaluation | Aggregate only | Aggregates only; no per-listener identity | n/a | n/a |

Design note: a plain hash of short text can be reversed by dictionary guessing, so the audit text hash is a **keyed hash (HMAC)** with the key held outside the log.

## 5. Necessity and proportionality (to be confirmed)

- **Purpose limitation:** cloned-voice speech for the consented uses and channels in the consent scope; no other use.
- **Minimisation:** no input text is stored by OMES; audit is metadata only; consent audio is deleted after verification (PROPOSED).
- **Alternatives considered:** options A to F in ADR-0035. A cloud API is denied for `RESTRICTED` data; English-only synthesis (option F) is the fallback if no permissive engine reaches acceptable Indonesian quality.
- **Local-only processing:** the engine runs with egress denied, with no cloud fallback.

## 6. Lawful basis and consent (to be confirmed)

Explicit, specific consent of the speaker is the proposed basis (checklist C5, with the consent wording, languages and versioning to be approved; ISO/IEC 29184 guides notice design). Indonesian UU 27/2022 classes biometric data as specific personal data (Art. 4(2) as read in the repository's own mapping, [ai-data-privacy-and-model-security.md](ai-data-privacy-and-model-security.md) section 15). Whether voice used only for synthesis counts as biometric data in the Indonesian definition (unique identification) is for the DPO; the conservative reading is used here (checklist C6). Consent proof duties versus erasure (Arts. 20 to 24 as cited in the owner's analysis) need counsel. Where EU data subjects are involved, GDPR Arts. 6, 7 and 9 apply and need the same check.

Consent validity concerns that remain open: minors, persons lacking capacity, deceased persons and employees under a power imbalance. The proposal is to exclude all of them from the first release (checklist C7).

## 7. Data subject rights (to be confirmed)

Information, rectification, access, erasure, withdrawal of consent, restriction, objection and portability (PDP Arts. 5 to 15 and GDPR Arts. 12 to 22 as cited in the owner's analysis, to be checked by counsel). Mapping: revocation and erasure are designed in the PRD (REQ-REV-01 to REQ-REV-05); request intake, identity verification, deadlines and actors are not designed (checklist C12). Limits: backups (excluded by default or crypto-shredded) and Hermes-side copies (`manual_intervention`).

## 8. Transfers, processors and subprocessors

Cross-border transfer is prohibited by design: no cloud voice-cloning API, no cloud fallback and no subprocessor for voice data (PDP Art. 56 and GDPR Chapter V as cited, to be checked). Controller and processor allocation, if the operator hosts for others, is open (checklist C1, C18).

## 9. Risk register (ISO/IEC 27005 wording; to be rated by the controller)

Likelihood, severity and residual ratings are **not filled in by this draft**; the controller rates them (checklist C14). Mitigations refer to the threat model in [voice-clone-integration.md §11](voice-clone-integration.md#11-threat-model-voice-specific-abuse-cases).

| Id | Risk | Proposed treatment | Threat ids | Likelihood / severity / residual |
|---|---|---|---|---|
| R1 | Cloning without genuine consent: forged, replayed or synthetic consent clip; third-party recording | Challenge phrase, same-speaker check, operator attestation, presentation-attack check where possible | VC-01, VC-02, VC-04 | To be rated |
| R2 | Impersonation and fraud: voice phishing, bypass of voice authentication; watermark stripping or loss after Opus or MP3 (unverified until #334 and #342) | Watermark, disclosure, scope limits, no use for authentication | VC-03, VC-06 | To be rated |
| R3 | Profile or embedding exfiltration through host compromise, backups, logs or the Hermes audio cache | Per-profile encryption, backup exclusion, metadata-only logs | VC-05, VC-13 | To be rated |
| R4 | Direct access to the Hermes command provider skipping OMES policy | Wrapper-side enforcement | VC-07, VC-08 | To be rated |
| R5 | Text or shell injection into the wrapper; resource exhaustion | Allowlist, file-only text, wall-clock and output caps | VC-09, VC-10 | To be rated |
| R6 | Model supply chain: unpinned weights, `trust_remote_code`, licence terms | Digest pinning, no remote code, licence screen | VC-11 | To be rated |
| R7 | Special populations: minors, persons lacking capacity, deceased persons, employees | Exclusion from the first release | VC-15 | To be rated |
| R8 | Failure of erasure: backups and Hermes-side copies | Crypto-shredding, restore tests, `manual_intervention` for Hermes copies | VC-14, VC-18 | To be rated |
| R9 | Test data: the evaluation processes consented test speakers' voices | Signed terms, synthetic data where possible | VC-17 | To be rated |

## 9a. Breach notification

A voice-data breach (profile exfiltration, unauthorised synthesis) must be a named incident class with an owner, contact list and template. The owner's analysis cites written notice within 3 x 24 hours under UU 27/2022 Art. 46 and 72 hours to the authority under GDPR Art. 33 where applicable; counsel must confirm the figures and the triggers. **Not designed yet** (checklist C16).

## 10. EU AI Act Article 50

Disclosure and machine-readable marking duties for AI-generated audio may apply where outputs reach EU users. The date given in the epic (2 August 2026) and any amendments must be checked by counsel (checklist C4, C17). The design provides an engine-native or external watermark plus file metadata and a channel caption; watermark survival is unverified.

## 11. Standards mapping (alignment only, not certification)

ISO/IEC 27001:2022 Annex A and 27002 controls for inventory, classification, access control, deletion, backup, logging, network segregation, cryptography and test information; ISO/IEC 27701 for lawful basis, consent records, rights and retention (numbering differs between editions, so map before citing); ISO/IEC 29134 and 27005 for this assessment's method; optionally ISO/IEC 29184 (consent notices), 24745 (biometric information protection), 30107 (presentation-attack detection), 42001 and 23894 (AI governance and risk) and NIST AI RMF. None of this implies certification or compliance.

## 12. Controller and DPO checklist (all open)

Each item is to be answered in writing (accept, change or reject), and the answers recorded in section 13. Boxes are unchecked on purpose.

**Roles and scope**
- [ ] C1. Identify the **data controller** and any **processors**; state whether the OMES maintainers or any hosting party are processors.
- [ ] C2. Confirm whether a **DPO is required** and who holds the role (PDP Art. 53 as cited).
- [ ] C3. Confirm the **intended use and audience** (internal operator use versus customer-facing; customer-facing needs a new DPIA review).
- [ ] C4. Confirm whether **EU data subjects or an EU establishment** are involved (GDPR Arts. 3, 9 and 35) and whether EU AI Act Art. 50 duties apply.

**Lawfulness and consent**
- [ ] C5. Confirm the **lawful basis** (explicit consent) and approve the **consent wording**, languages and version control.
- [ ] C6. Decide whether voice used only for synthesis is treated as **biometric or specific personal data** (this draft recommends yes).
- [ ] C7. Decide the rule for **minors, persons lacking capacity, deceased persons and employees** (this draft recommends excluding all from the first release).
- [ ] C8. Approve the **consent-verification method** (challenge phrase, same-speaker check, operator attestation) and accept or reject its residual risk of forged or replayed consent.

**Data inventory, retention and rights**
- [ ] C9. Approve or change the **retention for every item** in section 4, including the tension between **proof of consent** and **erasure**.
- [ ] C10. Approve the **erasure path** for every `RESTRICTED` item and the **backup rule** (excluded by default, or included with per-profile crypto-shredding).
- [ ] C11. Decide how to handle **Hermes-side copies** of synthesized audio: require a supported Hermes erasure interface, or accept and document a residual risk.
- [ ] C12. Approve the **data-subject rights procedure**: intake, identity verification, deadlines and actors.
- [ ] C13. Approve the **recording-consent and deletion terms for test speakers** in #334 and #342, or confirm that the evaluation uses synthetic data only.

**Security and incident response**
- [ ] C14. Accept or reject the **risk register** and each residual risk, using the method the organisation uses.
- [ ] C15. Approve the **security measures**: local-only processing, egress denied, digest-pinned artifacts, access control to the profile store, audit scope.
- [ ] C16. Name the **breach-response owner**, contacts and template, and confirm that the **3 x 24 hour** process covers voice-data incidents.
- [ ] C17. Confirm the **disclosure and watermark policy**: every output marked as AI-generated in the file and in the channel caption, and no use for authentication or high-stakes decisions.

**Governance**
- [ ] C18. Confirm that **cross-border transfer** is prohibited (no cloud fallback) and that no subprocessor is used for voice data.
- [ ] C19. Set the **review triggers** for this DPIA (new engine, new channel, customer-facing use, incident, change in law, annual review).
- [ ] C20. Record the **accepting person, role, date and version**. This signature is made by the controller and DPO outside this repository's automation.

## 13. Acceptance record

| Field | Value |
|---|---|
| Accepted by (controller and DPO) | **None. Not accepted.** |
| Role, date, version accepted | n/a |
| Answers to C1 to C20 | Open |

This table is filled in only by the controller and DPO. Until it is, the epic rule stands: no implementation PR merges before #335 is accepted.

## Changelog

- 0.1.0 (2026-12-09): initial draft for #335; inventory with PROPOSED retention, risk register without ratings, checklist C1 to C20 open.
