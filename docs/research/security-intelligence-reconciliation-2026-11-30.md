# Security intelligence reference reconciliation with the #376 to #382 backlog

## Metadata
- Version: v0.1.0
- Last updated: 2026-11-30
- Changeset: initial gap map to the existing issues #376 to #382, version-pinned source and licence register, per-recommendation status, owner, dependencies, rollback and monitoring.
- Status: research proposal only; no product code, no dependency, no approved ADR, no Gate 9 or Gate 15 decision. It does not allow product implementation or deployment.
- Tracking: [#409](https://github.com/ahliweb/omes/issues/409) (open). Parent epic: [#375](https://github.com/ahliweb/omes/issues/375).
- Evidence base: `main` at `4124c3ff2f4e12ac02b1afdeb5a5ca102c3959d0` (2026-11-28), issue bodies read on 2026-11-30, public pages read on 2026-11-30. No test, scan or install was run.
- Status legend for recommendations: **verified** (backed by a source or repository file read on 2026-11-30), **assumed** (reasoned but not demonstrated), **planned** (work that needs an owner and a gate), **deferred** (not for now, with the reason).

## 1. Purpose and relation to earlier research

[independent-intelligence-reference-2026-11-28.md](independent-intelligence-reference-2026-11-28.md) records original, vendor-neutral concepts, the intellectual-property guardrails, a first licence observation list and a reference register. This document does the reconciliation that issue #409 asks for: it maps each concept to the backlog that already exists, checks the claims about the repository, re-reads the sources that decide licence status, and states what must change in which existing issue. It creates no issue and no duplicate scope.

The commercial products that prompted the research are not named, evaluated or compared here, for the same reason as in the earlier document: their descriptions are vendor self-report and were not tested. Only general functional concepts and public standards are used. Nothing from any product, open-source or proprietary, is copied, ported, translated or used as an oracle; open-source components appear below only so that their licence status is recorded before anyone proposes using them.

## 2. Repository baseline (what exists and what does not)

Verified by reading the repository at the commit above (R) and the GitHub issue states on 2026-11-30.

| Item | Finding | Status |
|---|---|---|
| Epic and children | #375 and #376 to #385 are open; none has a milestone. #375 states that none of them is shipped functionality | verified |
| Security-intelligence artifacts in the repository | No `contracts/security-telemetry/`, no `modules/security-telemetry/`, no ADR-0037 file, no registry capability for it. `docs/adr/` ends at 0036 and 0035 is reserved by #335 (per the audit record in #375) | verified (search for `security-telemetry`, `security_telemetry` and `ADR-0037` found nothing) |
| Host exposure audit to reuse | `lib/omes/py/health/exposure.py` (issue #80) parses listeners and firewall state; `modules/security-baseline/module.sh` exists | verified |
| Privacy and egress to reuse | `lib/omes/py/privacy/` (`egress_policy.py`, `evidence_retention.py`, `restricted_posture.py`, `posture_evidence.py`, `posture_projection.py`); `contracts/ai-egress/v1`; `contracts/observability/v1` | verified |
| TLS posture reporting | A verifying TLS client exists for the inference-endpoint probe (`lib/omes/py/health/pinned_http.py`); no code reads or reports certificate expiry, chain or negotiated protocol as a posture finding (search found no certificate-field handling) | verified |
| Cross-host transport blocker | PR #373 ("sign worker requests", `Refs #362`) merged on 2026-11-10, but issue #362 is still open and the PR text says the change was not verified end to end and needed a security review. The #375 audit comment that calls #373 a draft is therefore stale; the blocker is treated as **still in force until #362 is closed with evidence** | verified (PR state read via the public API) |
| Trace continuity | #356 is open | verified |
| Earlier research PR | #410 merged on 2026-11-28; its "review draft PR #410" item in #409 is therefore stale as written | verified |

## 3. Gap map to #376 to #382

Concept IDs IND-01 to IND-06 are the provisional, unallocated labels from the earlier document; C-rows are concepts taken from the #409 addendum text. "Covered" means the existing issue text already requires the capability. "Gap" means the issue text does not state it and a recommendation in section 5 proposes adding it. Issues #383, #384 and #385 are named only where a concept belongs to them; they are outside the #376 to #382 range and receive no recommendation here.

| Concept | Owner issue today | Result | Detail |
|---|---|---|---|
| Source allowlist, closed enums, rejection of forbidden fields before storage or AI ingress | #377, #380 | Covered | #377 requires closed enums, forbidden fields and local rejection; #380 requires a fail-closed gateway |
| Zero database and payload access enforced technically | #376, #380, #378 | Covered | Stated as an invariant in #375 and as negative tests in #378 and #380 |
| Freshness; stale or unknown is not healthy | #377, #378 | Covered | Status enum includes stale and unknown; evidence shows freshness |
| Synthetic fixtures and replay | #377, #379, #380, #381 | Covered | Each lists valid and invalid fixtures or scenario sets |
| Resource budget and restart recovery | #378 | Covered | CPU, memory and I/O budgets and restart recovery are acceptance items |
| Host posture metadata (IND-02) | #378 | Covered | OS, services, ports, auth-failure counts, process names, container posture |
| Event normalization and correlation (IND-03) | #377 (shape), #381 (rules) | **Gap (partial)** | Correlation IDs are covered; rules that correlate across host and access sources, and the keys they use, are not specified |
| Integrity evidence by comparing an approved digest (IND-04) | #381 (rule on integrity metadata), #378 (collector) | **Gap** | #378 forbids files in application workspaces and lists no digest-comparison probe; no issue defines the approved-artifact list, baseline version, or baseline authorization |
| TLS posture, observation only (IND-01) | none | **Gap** | No issue lists it; the earlier document placed it with a consumer worker. It could be a #378 optional probe or stay outside OMES |
| Mobile posture (IND-05) | none | Not an OMES host concern | See disposition below |
| Risk, evidence and case workflow (IND-06) | #383 (outside range) | Adjacent | Severity, confidence and risk priority are separated in #383; no action in the #376 to #382 range except enrichment provenance (#381) |
| Scoped grant with expiry, revocation and informed consent | #376, #378, #380 | **Gap (partial)** | Opt-in and approval are required; a record of who authorized which scope, its expiry, and a test that revocation takes effect are not stated |
| Optional SIEM or runtime-sensor summaries | #381 | **Gap (partial)** | Optional adapter exists; it names two candidate producers but has no licence gate and no vendor-neutral summary contract |
| Automated monitoring versus analyst service | #376, #382 | **Gap** | Nothing says that automated detection is not a staffed 24/7 analyst service or an incident-response commitment |
| Vulnerability enrichment (CVSS, EPSS, KEV, SSVC) | #382 (CVE and NVD metadata in RAG), #383 (risk) | **Gap (partial)** | CVSS base score is not risk and EPSS is a 30-day exploitation probability; the issues do not say these are enrichment inputs with provenance, never a sole verdict |
| Active scanning of targets | #375 out-of-scope list | Rejected for OMES core | #375 excludes unauthorized scanning; any authorized scanner would need its own gate (deferred, no issue) |
| Offline backup and restore of collector policy and local evidence | #378 (rollback), existing `omes backup` | **Gap** | #378 covers uninstall; nothing says whether a local evidence store is a backup class or excluded, or how restore is tested |
| Regulatory incident-notification timing | #376 (mappings) | **Gap (flagged)** | Must not be hard-coded; see section 4 |
| Reference provenance with licence of retrieved corpora | #377 (`reference-provenance`), #382 | **Gap (partial)** | Publisher, URL, retrieval time and hash are required; licence and redistribution terms of each corpus are not |

Result: gaps exist, so #409 is not closable on the "no gap" branch. All gaps fit inside the existing issues; none needs a new issue.

## 4. Source and licence register

Access date for every row: 2026-11-30. "Revision" is the release tag read, with its commit; licence text was read in the repository file at that revision. SPDX identifiers below are the ones the file supports; where the file or repository metadata does not give one, it says so. Status **verified** means the file at that revision was read; **assumed** means not read.

### 4.1 Candidate software (nothing installed, linked, vendored or run)

| Component | Revision (commit) | Licence at that revision | SPDX | Status | Disposition |
|---|---|---|---|---|---|
| ZAP | `v2.17.1` (`4e3ddc14f423d433dccc6ebd81c474beb3f8078c`), release 2026-11-29 | Apache License, Version 2.0 ([LICENSE](https://github.com/zaproxy/zaproxy/blob/v2.17.1/LICENSE)) | Apache-2.0 | verified (file head); per-dependency and add-on terms assumed | Unapproved candidate; active scanning is outside #375 scope. Deferred |
| Nuclei | `v3.11.1` (`a8c88feb4a1c8e961b7902534ce3af97e9d524a4`), release 2026-08-08 | MIT ([LICENSE.md](https://github.com/projectdiscovery/nuclei/blob/v3.11.1/LICENSE.md)) | MIT | verified (file head) | Unapproved candidate; same scope limit. Deferred |
| Nuclei official templates | `v10.5.3` (`06e2a782a9a17331248f1d5b970e155b825213df`), release 2026-11-27 | MIT ([LICENSE.md](https://github.com/projectdiscovery/nuclei-templates/blob/v10.5.3/LICENSE.md)) | MIT | verified (file head); individual template provenance and safety assumed | Unapproved candidate; templates are active probes. Deferred |
| testssl.sh | `v3.2.5` (`4f17be931a9d60f3f987975aea8221f1a8eaf7aa`), release 2026-11-04 | GNU General Public License version 2 ([LICENSE](https://github.com/testssl/testssl.sh/blob/v3.2.5/LICENSE)); repository metadata reports `GPL-2.0` | GPL-2.0 (only-or-later not determined; per-file headers not read) | verified (file head) | HOLD pending human licence and distribution review |
| Wazuh, last stable tag | `v4.14.11` (`8305693956b88042917970c8d22b1277d41865cf`), release 2026-11-25 | The `LICENSE` file states the GNU General Public License version 2 and contains no Affero text; the README lists third-party components, including one under Affero GPL v3 ([LICENSE](https://github.com/wazuh/wazuh/blob/v4.14.11/LICENSE), [README](https://github.com/wazuh/wazuh/blob/v4.14.11/README.md)) | GPL-2.0-only for the project file (mixed with third-party terms); repository metadata reports no SPDX match | verified (file read) | HOLD pending per-component review |
| Wazuh, `main` (v5 line) | `main` at `1520ce2710350d4a2af6197ec72595f7a85fbda3` (2026-11-28); newest tag seen `v5.0.0-rc2`, a pre-release | `LICENSE` states two licences: the engine under `src/engine/` is AGPL-3.0-or-later; listed shared libraries are `GPL-2.0-only OR AGPL-3.0-or-later`; everything else is GPL-2.0 ([LICENSE](https://github.com/wazuh/wazuh/blob/1520ce2710350d4a2af6197ec72595f7a85fbda3/LICENSE)) | AGPL-3.0-or-later (engine); `GPL-2.0-only OR AGPL-3.0-or-later` (shared libraries); GPL-2.0 (rest) | verified for this commit; not a release | HOLD. **The licence differs between the stable tag and `main`**, so a licence statement is meaningless without the revision |
| MVT | `v2026.11.23` (`6ef66048ac345067747c6d7009ee207468a317e0`), release 2026-11-23 | MVT License 1.1, whose section 3.0 is a consensual-use restriction requiring the data owner's explicit consent ([LICENSE](https://github.com/mvt-project/mvt/blob/v2026.11.23/LICENSE)) | not an SPDX identifier (repository metadata reports no SPDX match) | verified (file read, section 3.0 located) | HOLD; informed, non-coerced owner consent is required regardless of implementation. Mobile posture is deferred |
| Falco | `0.45.2` (`7625e203c17c88c91fa1b1b8e2937907f22a1523`), release 2026-10-29 | Apache License, Version 2.0 ([LICENSE](https://github.com/falcosecurity/falco/blob/0.45.2/LICENSE)) | Apache-2.0 for this repository's file; separate driver and library repositories were not read | verified (file head); related repositories assumed | Optional producer named in #381; unapproved; needs its own gate |

The earlier document records the AGPL statement for Wazuh without a revision; the register above shows that statement holds for the `main` commit and not for the `v4.14.11` file. This is a correction to be carried into the earlier document at its next revision; it does not change any decision (everything stays on HOLD).

A GPL or AGPL licence is not a commercial ban and does not by itself rule a component out. A separate process does not remove licence obligations. Before any use: pinned tag or digest, SBOM, notices, commercial and network-use rights, feed and data terms, integration and exit plan, and a human licence review. That review needs a human; it is not performed here.

### 4.2 Standards, specifications and regulation

Rows marked "re-read" had their page title (and, where stated, a sentence) read on 2026-11-30. Rows marked "carried" repeat the 2026-11-28 takeover register and were not re-read.

| Reference | Status | Note |
|---|---|---|
| [NIST SP 800-61 Rev.3](https://csrc.nist.gov/pubs/sp/800/61/r3/final) | verified (re-read) | Page title: Incident Response Recommendations and Considerations for Cybersecurity Risk Management, a CSF 2.0 Community Profile |
| [NIST SP 800-115](https://csrc.nist.gov/pubs/sp/800/115/final) | verified (re-read) | Technical Guide to Information Security Testing and Assessment; dated 2008 in the earlier register (not re-read); used for scope boundaries only |
| [NIST SP 800-218A](https://csrc.nist.gov/pubs/sp/800/218/a/final) | verified (re-read) | SSDF community profile for generative AI and dual-use foundation models |
| [NIST Cybersecurity Framework](https://www.nist.gov/cyberframework) | verified (re-read, page exists) | CSF 2.0 naming and year as in the earlier register: partly supported |
| [FIRST EPSS](https://www.first.org/epss/) | verified (re-read) | The page describes the probability that a published CVE is exploited in the wild in the next 30 days; this is not a probability of asset compromise |
| [FIRST CVSS FAQ](https://www.first.org/cvss/faq) | verified (re-read) | The page is the CVSS v4.0 FAQ and states that base scores are not risk and should not be used alone for patch prioritization |
| [RFC 9846](https://www.rfc-editor.org/info/rfc9846/) | verified (re-read, title only) | TLS 1.3; the claim that it obsoletes RFC 8446 is carried from the takeover register |
| [ACM DOI 10.1145/3436242](https://doi.org/10.1145/3436242) (cited in the #409 addendum) | not verified | Fetch returned an access challenge (HTTP 403); title and content unknown. Do not cite its content |
| [UU 27/2022 on personal data protection](https://peraturan.bpk.go.id/Details/229798/uu-no-27-tahun-2022) | title verified (re-read); **article 46 not authenticated** | The #409 addendum cites article 46 for breach notification; the article text was not read. Do not hard-code a deadline; confirm with legal counsel |
| "PP 33/2026" (cited in the #409 addendum) | **not authenticated** | No authoritative page was located in this research; the issue itself says the claim is not authenticated. It must not be cited or relied on |
| OWASP ASVS 5.0.0, ISO/IEC 27035-1 and -2:2023, 27036-3:2023, 27037:2012, SP 800-92, SP 800-137, SP 800-53 Rev.5, SP 800-124 Rev.2, STIX 2.1, W3C PROV-O | carried | Supported or not verified exactly as in the earlier register; ISO catalogue access was refused there and edition years are not stated as fact here |

Mapping to ISO or NIST controls is guidance, not certification, and no compliance claim follows from this document.

## 5. Recommendations to existing issues

Each recommendation is addressed to an existing issue as text its owner may accept, amend or decline. This document changes no issue, label, milestone or status. The "Status" column uses the legend in the metadata. "Owner" is the proposed role, not a named person.

| ID | Issue | Recommendation | Status | Owner | Depends on | Rollback | Monitoring signal |
|---|---|---|---|---|---|---|---|
| R1 | #376 | In ADR-0037, define an authorization record for each monitored host and source: who authorized which scope, expiry, revocation and informed consent; state that revoked or expired scope stops collection | planned | OMES maintainer (decision: owner role) | ADR-0017, ADR-0029, ADR-0032, #247 | Revert the ADR text; no runtime exists to unwind | ADR review checklist includes a revocation test case before Gate 9 |
| R2 | #376 | State that automated detection is not a staffed 24/7 analyst service, incident-response commitment or SLA; keep regulatory timing, including UU 27/2022 article 46 and "PP 33/2026", as unverified mapping, not a hard-coded rule | planned | OMES maintainer; legal review is human | Section 4.2 | Revert the ADR text | Legal review recorded before any user-facing claim |
| R3 | #376, #382 | Adopt the independent-implementation rule from the earlier document as the admission rule: provenance record, source register, licence and SBOM review before any component; record that licence status is per revision (Wazuh example in section 4.1) | planned | OMES maintainer | Section 4.1, [independent-intelligence reference](independent-intelligence-reference-2026-11-28.md) | Revert the ADR text | Register row exists with revision and SPDX for every proposed component |
| R4 | #377 | Resolve the finding and recommendation schema ownership as already proposed in the #375 audit record (#377 owns finding and recommendation; the remediation proposal belongs to #383); add integrity-evidence (comparison result, approved-baseline reference and version, source identity, expiry), keeping `unknown` distinct from `changed` and `unchanged` | planned | OMES maintainer | R1, #375 audit record | Contract versions are additive; remove the added fields in the next minor if rejected | `scripts/check-contracts.py` and invalid-fixture tests reject unknown keys |
| R5 | #377 | Add `licence` and `terms` fields to `reference-provenance` so a retrieved corpus carries its publisher, URL, retrieval time, hash, licence identifier and redistribution status; unknown licence blocks indexing | planned | OMES maintainer with the #382 owner | Section 4 | As R4 | Fixture with unknown licence is rejected |
| R6 | #378 | Add two optional, read-only probe classes behind explicit allowlists: (a) digest comparison of an operator-approved list of configuration artifacts against an approved baseline, never application workspaces, `.env`, backups or databases; (b) TLS endpoint observation limited to negotiated version, chain validity and expiry, with `unknown` never counted as pass and no exploit probes. If the source needs more privilege, mark it unsupported and degrade | planned | OMES maintainer | #377 (R4), #380 | `module_rollback` removes only OMES-managed resources (#378 acceptance) | Collector evidence shows policy hash, freshness and unsupported-source reason |
| R7 | #378, #380 | Decide whether local security evidence is a backup class or explicitly excluded; if included, test an offline restore with synthetic data and confirm the pre-restore recovery point and rollback boundaries of `omes backup` | planned | OMES maintainer | Existing `omes backup` and `omes restore`; ADR-0020 for Hermes data classes | Restore from the pre-restore recovery point | Restore drill result recorded with synthetic evidence |
| R8 | #380 | Add negative tests that a revoked or expired scope stops ingestion and that stale policy fails closed; keep the sanitiser in front of the existing `egress_policy` evaluator and reuse its reason codes, as the #375 audit record proposes | planned | OMES maintainer | R1, existing `lib/omes/py/privacy/` | Disable the opt-in module; defaults are unchanged | Zero forbidden bytes across logs, exports and audit in the defined matrix |
| R9 | #381 | Specify the optional alert adapter as a vendor-neutral, metadata-only summary contract first, with named candidate producers listed only after a licence gate (section 4.1); keep it off by default; add the cross-source correlation keys for host plus access events; keep ATTEMPT and INDICATOR distinct from confirmed compromise | planned | OMES maintainer | #377, #379, #380, section 4.1 | Disable the adapter; the minimal baseline is unaffected | Adapter off by default verified in a fixture test |
| R10 | #381, #382 | Treat CVSS base score, EPSS and KEV or SSVC data as enrichment inputs with provenance and freshness, never as a sole risk verdict; label EPSS as a 30-day exploitation probability, not asset compromise | assumed | OMES maintainer; Hermes owns interpretation only | Section 4.2 | Remove the enrichment fields | Findings show severity, confidence and priority separately |
| R11 | #379 | No change: the issue already separates indication from compromise and requires payload-free fixtures. Keep the forwarded-header spoofing and canary tests as written | verified (covered, section 3) | OMES maintainer | #377, #380 | n/a | Canary tokens never reach contracts or AI |

Deferred, with no issue created: active scanning and any scanner based on templates (outside #375 scope); mobile device posture (consent-restricted licence on the candidate tool, no host-scope owner; belongs to product discovery before any issue); a full SIEM, XDR or forensics capability (explicit non-goal).

## 6. What this document does not do

- No test, scan, install, benchmark or measurement was run; the 19 of 19 synthetic tests reported by an earlier session (outside this repository) remain unverified here.
- No issue, label, milestone, project item or ADR was created or changed. Milestone and Projects coordination, and the stale "review draft PR #410" item in #409, are for the owner.
- Licence review of the candidate components, legal review of UU 27/2022 and any regulatory timing, and approval of an independent-implementation policy need a human. Gate 9 applies before implementation and Gate 15 before release.
- The cross-host blocker (#362) is read from issue state; whether the merged signing change is correct was not reviewed here.

## 7. Acceptance status for #409

| Criterion | Status |
|---|---|
| Gap map to existing issues, explicit allowlist, no database or payload access, consent and revocation, redaction, synthetic fixtures, audit, offline backup and restore | Met for the map (section 3); gaps found, so the research stays open; consent and revocation (R1, R8) and backup and restore (R7) are recommendations, not implemented |
| Source and licence register per version and SPDX; no vendor code, UI, assets or SDK; no new dependency, real data or unauthorized access | Met by section 4 and the guardrails above; human licence review still needed |
| Recommendations with status, owner, dependencies, rollback and monitoring | Met by section 5 |
| Reconcile #376 to #382 without duplicate runtime or collectors (addendum) | Met in this document; owners must still apply R1 to R10 in the issues |
| Review of draft PR #410, CI and docs checks, index, changelog, milestone and Projects coordination | #410 merged 2026-11-28; CI and index are covered by this PR; milestone and Projects coordination left to the owner (human) |

## Changelog
- v0.1.0 (2026-11-30): initial reconciliation, gap map, version-pinned licence register (including the Wazuh stable-versus-`main` difference), recommendations R1 to R11 with status, owner, dependencies, rollback and monitoring.
