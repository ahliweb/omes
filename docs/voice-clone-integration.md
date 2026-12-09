# Consented voice cloning and cloned-voice text-to-speech: integration design, PRD and threat model

- Version: 0.1.0
- Last updated: 2026-12-09
- Changeset: `changes/335-voice-clone-design.md`
- Status: **Proposed design input only (#335, epic #332).** [ADR-0035](adr/0035-consented-voice-cloning-via-hermes-command-provider.md) is Proposed, the [DPIA draft](voice-clone-dpia-draft.md) is pending controller and data protection officer acceptance, and the [engine evaluation](voice-clone-engine-evaluation.md) is desk research with every run `NOT_RUN`. **Every capability in this document is Not implemented yet** (tracked in #336 to #342). No code, contract, module, voice recording or model download exists. Nothing here is a release gate, an approval or a legal opinion.
- Related issues: #332 (epic), #333 (Hermes evidence), #334 (engines), #335 (this design), #336 contracts, #337 engine module, #338 enrollment, #339 synthesis, #340 health, #341 revocation and erasure, #342 release gate, #215, #236

## 1. Authority summary

| Concern | Owner | Notes |
|---|---|---|
| TTS provider selection, runtime, audio delivery to channels, voice bubbles, Hermes audio cache and Hermes configuration | **Hermes** (DELEGATE) | `tts.providers.<name>` with `type: command` is documented and code-read at `v2026.9.24`, not live-verified ([evidence](hermes-tts-command-provider-evidence.md)). OMES does not reimplement any of it and does not read Hermes internal data. |
| Pinned engine install and lifecycle, model-artifact provenance, Restricted egress-denied posture, voice-profile and consent-evidence store, allowlisted synthesis wrapper, health evidence, retention, revocation, erasure, rollback | **OMES** (host plane) | Staged, see section 13. Not implemented yet (tracked in #337 to #341). |
| Consent registry and approval UI for customer-facing use | **AWCMS**, later and optional | Out of scope for the first release. Not implemented yet (no issue yet). |
| Consent itself, and the right to revoke it | **The speaker** | The speaker is the authority over consent. |
| Data controller duties, DPIA acceptance, lawful basis, breach notification | **Controller and data protection officer** | Human and legal acts outside this repository's automation. |

OMES must not add a TTS runtime, a model or provider router, a messaging channel, a scheduler, a broker, a listener or an agent runtime. OMES is not an interception point for Hermes tool calls: anyone with Hermes access can call the command provider directly, so the wrapper enforces its own policy ([architecture.md §18.2](architecture.md#182-limitations--read-this-before-assuming-omes-mediates-agent-behavior)).

## 2. Planes

| Plane | Participant | Execution semantics |
|---|---|---|
| Business and governance | Controller, data protection officer, speaker, counsel (and AWCMS later) | External authority |
| Host control | OMES: enrollment, profile store, wrapper, posture, provenance, retention, erasure | Deterministic |
| Agent runtime | Hermes: provider selection, TTS command invocation, channel delivery | Probabilistic |
| Tool and data | Local engine (pinned, no network), speaker-verification and ASR models, watermarker | Logical boundary, not OMES-shipped models |
| Infrastructure | Ubuntu or Mint host, systemd, ffmpeg, optional GPU | Deterministic |
| Observability | OMES metadata-only evidence | Observational |

## 3. Data classification

Voice recordings, consent recordings, speaker embeddings, derived voice profiles and synthesized audio that carries a voice identity are `RESTRICTED` for model egress (ADR-0029): local or private processing only, cloud denied. Synthesis input text keeps its own classification and unknown is treated as `RESTRICTED`. The per-item inventory, proposed retention and erasure paths are in the [DPIA draft](voice-clone-dpia-draft.md) section 4 (a **blocking defect** if any `RESTRICTED` item lacks retention or an erasure path).

## 4. Dataflow: enrollment (CLI only in v1)

```text
operator --(enrollment recording, consent recording: local files)--> omes voice enroll   [Not implemented yet, #338]
  1. validate audio (format, rate, duration, clipping, noise, single speaker)        -> typed refusal
  2. generate a random challenge phrase id; the speaker reads the versioned consent statement + phrase
  3. local ASR transcript of the consent clip must match statement + phrase          -> typed refusal
  4. same-speaker check: consent clip vs enrollment clip (threshold from #334)       -> typed refusal
  5. operator attests identity, scope and exclusion rules (no minors, etc.)
  6. create profile (state active), write consent evidence (hashes, scores, ids) + audit record   [contracts: #336]
  7. store reference audio + embedding under an OMES-owned directory, encrypted per profile
  8. delete consent audio after verification (PROPOSED retention, DPIA section 4)
  9. operator adds one Hermes provider entry for the profile through the supported Hermes config path
```

Enrollment through a Hermes channel (for example a Telegram voice note) is out of scope for v1 and would be Hermes-owned intake with its own issue.

## 5. Dataflow: synthesis through the Hermes command provider

```text
Hermes channel/agent --> tts.providers.omes-voice-<profile> (type: command, static {voice}/profile)
   --> omes voice speak --profile <id> --text-file {input_path} --out {output_path} --format {format}   [Not implemented yet, #339]
        a. profile exists, state active, inside consent scope and expiry   -> else typed refusal, no audio
        b. text length, wall-clock, output cap, per-profile rate limit      -> else typed refusal
        c. engine run (pinned, egress denied, resource limits), cold per request
        d. watermark embedded, AI-generated disclosure metadata written; unwatermarked output is never released
        e. metadata-only audit record (keyed text hash, length, duration, watermark id, correlation id)
   --> Hermes converts to Ogg/Opus when voice_compatible, delivers (voice bubble), keeps its own audio cache
```

The command line Hermes renders contains only the operator's template, the profile, the paths and the format; user text arrives only through the `{input_path}` file. The exact keys must match the released Hermes version verified in #333, which is not live-verified yet.

## 6. Consent model

- **Evidence, not assertion.** A profile is created only with verified consent: a spoken, versioned consent statement plus a random challenge phrase, a local transcript check, a same-speaker comparison and the operator's attestation. The record stores hashes, scores, versions and identifiers, **never raw audio or a raw transcript**.
- **Similarity is not consent.** A same-speaker check on its own passes when both clips come from one third-party recording. The challenge phrase, the attestation and, if the chosen engine allows, a presentation-attack check reduce that risk; the residual risk is recorded (VC-01, VC-04) and is for the controller to accept.
- **Scope and expiry.** Consent states permitted uses, channels and an expiry. The wrapper re-checks the profile at every call. Expired or revoked consent blocks synthesis.
- **Revocation.** The speaker can revoke at any time. Revocation blocks new synthesis at once and starts erasure (section 9).
- **Excluded subjects.** Minors, persons lacking capacity, deceased persons and employees (where consent may not be freely given) are excluded from the first release unless the data protection officer decides otherwise (DPIA checklist C7).
- **Consent text.** Wording, language and versioning are the controller's decision (DPIA checklist C5). Not implemented yet (tracked in #338).

## 7. Disclosure rules

Every output is watermarked (engine-native or an evaluated external watermarker) and disclosed as AI-generated in file metadata and in the channel caption. Watermark survival after Opus and MP3 transcoding is **unverified** until the evaluation and #342 run, and the survival threshold is a #334 proposal the owner has not accepted. Outputs must not be used for voice authentication or high-stakes decisions. Whether EU AI Act Article 50 duties apply depends on whether outputs reach EU users; this is for counsel (DPIA checklist C4).

## 8. Error states (PROPOSED reason codes)

The names below are proposals for the #336 contract. The `synthesis-audit` result categories listed in #336 (`ok`, `refused_revoked`, `refused_rate_limit`, `failed_engine`, `timeout`) are fewer than the states here and must be reconciled there. Every refusal writes no audio.

| Proposed code | Meaning | Where |
|---|---|---|
| `VOICE_NO_CONSENT` / `VOICE_CONSENT_PHRASE_MISMATCH` | Consent recording missing, or transcript does not match the statement and challenge phrase | Enrollment |
| `VOICE_SPEAKER_MISMATCH` | Same-speaker score below the accepted threshold | Enrollment |
| `VOICE_AUDIO_INVALID` (with sub-reason) | Format, duration, clipping, noise or multiple speakers | Enrollment |
| `VOICE_PROFILE_UNKNOWN` / `VOICE_PROFILE_REVOKED` / `VOICE_PROFILE_EXPIRED` | Profile not allowlisted, revoked, or past its consent expiry | Synthesis |
| `VOICE_SCOPE_DENIED` | Use or channel outside the consent scope | Synthesis |
| `VOICE_RATE_LIMITED` / `VOICE_TEXT_TOO_LONG` / `VOICE_TIMEOUT` | Bounds exceeded | Synthesis |
| `VOICE_LANGUAGE_UNSUPPORTED` | Language not accepted for this engine and profile | Synthesis |
| `VOICE_ENGINE_FAILED` / `VOICE_WATERMARK_FAILED` | Engine error, or watermark could not be applied (output withheld) | Synthesis |
| `VOICE_POSTURE_DRIFT` / `VOICE_ARTIFACT_MISMATCH` | Egress posture drifted from local-only, or weights digest differs from the pinned record | Health, synthesis |
| `VOICE_ERASURE_MANUAL_INTERVENTION` | Hermes-side copies cannot be erased through a supported interface | Erasure |

## 9. Revocation, erasure, retention and backup

- `omes voice revoke` blocks synthesis immediately. `omes voice erase` deletes reference audio, embeddings, OMES-held cached outputs and the profile, and keeps only the minimal consent and audit metadata that the DPIA decides. Not implemented yet (tracked in #341).
- Retention timers per data item come from the accepted DPIA. Values in the draft are **PROPOSED**.
- Backups: voice data is excluded from general backups by default (#235). If a controller opts in, each profile is encrypted with its own key that is excluded from backups, and the key is deleted at revocation (crypto-shredding). Restoring a backup must not resurrect an erased or revoked profile.
- **Hermes audio cache.** Hermes keeps a copy of delivered audio and exposes no supported interface to erase a specific file (finding F6). Erasure of those copies is a `manual_intervention` action for the operator using supported Hermes means, and a documented residual risk until an upstream interface is confirmed.

## 10. Observability

Audit and health output is **metadata only**: profile identifier, keyed hash (HMAC, key held outside the log) of the text, text length, audio duration, watermark identifier, result category, correlation identifier, counts of profiles by state, consent expiring soon, overdue erasures, egress posture, provenance status. Raw audio, raw text, speaker identity and credentials never appear in logs, JSON output, fixtures, issues or PRs. Health uses a **synthetic built-in profile**, never a real speaker. `omes health voice` Not implemented yet (tracked in #340). Correlation follows the existing envelope (#272, #356); this work does not duplicate it.

### 10.1 Operational runbook (draft; none of these procedures exist yet)

| Procedure | Outline | Tracked in |
|---|---|---|
| Enroll a speaker | Obtain the signed consent text and the two recordings; run enrollment; check refusals; record the Hermes provider entry. | #338 |
| Revoke | Run revoke, confirm refusal on a test call, begin erasure. | #341 |
| Erase | Run erase; confirm local deletion; list Hermes-side cached copies as `manual_intervention`; confirm backup status (excluded or key deleted). | #341 |
| Suspected misuse or profile exfiltration | Revoke the profile, rotate the key, preserve evidence (metadata), and start the **voice-data breach procedure**: the owner's research cites a 3 x 24 hour clock under UU 27/2022 Art. 46 and 72 hours under GDPR Art. 33 where applicable. Counsel must confirm; the contact list and notification template have no owner yet (DPIA checklist C16). | #341 and controller |
| Swap the engine | New digest-pinned artifact, new provenance record, re-run the evaluation gates; old profiles are re-enrolled or re-validated, never silently reused. | #337 |
| Rollback | Remove only what the module created; never touch Hermes data. | #337 |

## 11. Threat model: voice-specific abuse cases

Scope: threats specific to consented voice cloning, in addition to the general host and Hermes threats in [threat-model.md](threat-model.md) and [security.md](security.md). [threat-model.md §5.z5](threat-model.md#5z5-consented-voice-cloning-threat-delta-issue-335-adr-0035) points here. Status of every mitigation: **Not implemented yet** (tracked in the issue named), so each row is a requirement, not a shipped property. Likelihood and severity are for the DPIA to rate (checklist C14).

| Id | STRIDE | Abuse case | Proposed mitigation | Residual risk | Owner | Tracked in |
|---|---|---|---|---|---|---|
| VC-01 | Spoofing | Cloning without genuine consent: forged, replayed or synthetic consent clip; third-party recording of a real person | Random challenge phrase per enrollment; local transcript check; same-speaker check; operator attestation; no URL or third-party source; presentation-attack check where the engine allows | A skilled attacker can still produce a convincing consent clip; similarity does not prove consent | Controller accepts risk; OMES implements | #338, #342 |
| VC-02 | Repudiation | The operator falsely attests identity or scope | Attestation stores operator identifier, time, statement version; consent evidence is append-only metadata; two-person attestation is an open option | A trusted but malicious operator | Controller | #338 |
| VC-03 | Spoofing | Impersonation and fraud: voice phishing, bypassing voice authentication, misleading a third party | Watermark and disclosure on every output; scope and channel limits; per-profile rate limit; policy that outputs are not used for authentication | Outputs copied out of the platform; downstream removal of the disclosure; detection depends on the watermark surviving | Controller and operator | #339, #342 |
| VC-04 | Spoofing | Replay or presentation attack at enrollment: a recording or a synthetic voice played to the microphone path | Fresh random phrase per attempt; short validity of the phrase; optional presentation-attack detection (ISO/IEC 30107 family, to be assessed) | Liveness cannot be proven from files alone | Controller | #338 |
| VC-05 | Information disclosure | Profile or embedding exfiltration through host compromise, backups, logs or the Hermes audio cache | Dedicated service account, strict permissions, per-profile encryption at rest, voice data excluded from default backups (#235), metadata-only logs | Host compromise by an attacker with root; Hermes-side copies | OMES; Hermes for its cache | #337, #341 |
| VC-06 | Tampering | Watermark stripping or loss after Opus, MP3, resampling or noise | Engine-native or evaluated external watermark; survival thresholds tested in #342; unwatermarked output never released | Survival is unverified; a determined attacker may remove it | OMES; evaluation in #334 | #334, #342 |
| VC-07 | Elevation of privilege | Direct use of the Hermes command provider or a changed provider entry bypasses OMES policy | The wrapper enforces the allowlist, consent state, bounds and rate limit itself; no trust in Hermes; OMES does not claim interception | Anyone who can edit Hermes configuration can point it at another command | Hermes and operator for configuration; OMES for the wrapper | #339 |
| VC-08 | Elevation of privilege | Prompt-driven misuse through Hermes channels: an agent or channel user, or injected text, drives synthesis of harmful or impersonating content in an enrolled voice | Per-profile scope and permitted channels; rate limit; disclosure caption; Hermes channel allowlists (Hermes-owned); the model is never an authorization authority (ADR-0029); OMES performs no text moderation and does not claim to | Content of the text is not judged by OMES | Hermes and operator | #339 |
| VC-09 | Tampering | Shell or argument injection through the text or profile identifier | Text read only from the file; profile identifier matched against the allowlist; no free-form arguments; Hermes shell-quotes placeholders | Operator-written templates are trusted local input | OMES | #339, #342 |
| VC-10 | Denial of service | Resource exhaustion (CPU, GPU, memory) or idle-timeout reset through steady output | Wrapper wall-clock limit and output cap (Hermes `timeout` is an idle timeout); systemd resource limits; per-profile rate limit; one job at a time | Shared host contention with other workloads | OMES | #337, #339 |
| VC-11 | Tampering | Model supply chain: unpinned weights, `trust_remote_code`, remote code, non-commercial weights used commercially | Digest-pinned artifacts and provenance (#236); no runtime downloads or remote code; licence screen (#334) | Upstream compromise before pinning; licence interpretation needs counsel | OMES; counsel | #337, #334 |
| VC-12 | Information disclosure | Voice data or biometric-derived content reaches a cloud model or an external service | Egress denied for the engine unit; no cloud fallback; classification `RESTRICTED` and the egress evaluator; Restricted posture (#215) | A misconfigured Hermes provider elsewhere is outside OMES control | OMES; Hermes for its own providers | #337, #340 |
| VC-13 | Information disclosure | Leakage through logs, fixtures, issues, PRs, CI artifacts or test recordings | Metadata-only audit with keyed hash; synthetic fixtures only; no real voices in the repository; secret scan in CI | Human error in evaluation recordings | OMES and evaluators | #336, #342 |
| VC-14 | Repudiation and information disclosure | Retention or erasure failure: backups, Hermes copies, a restore that resurrects a profile | Per-profile crypto-shredding for any backup with voice data; erasure tests incl. restore; Hermes copy handled as `manual_intervention` | Hermes-side copies until upstream offers an interface | OMES; controller | #341 |
| VC-15 | Information disclosure | Consent validity for minors, persons lacking capacity, deceased persons and employees | Excluded from the first release; operator attestation field | Operator error | Controller and DPO | #338 |
| VC-16 | Repudiation | Audit tampering or reversible audit hashes | Keyed hash (HMAC) with the key outside the log; append-only local records | Local root can edit files | OMES | #336, #339 |
| VC-17 | Information disclosure | The engine evaluation and release tests process consented speakers' voices | Signed terms and deletion for test speakers, synthetic data where possible, recordings never committed | Evaluator handling | Controller (DPIA C13) | #334, #342 |
| VC-18 | Tampering | Race between revocation and an in-flight synthesis | Revocation blocks new calls at once; in-flight work is bounded by the wall-clock limit; the check runs at call start and before output release | A short window equal to the wall-clock limit | OMES | #341 |

## 12. Product requirements (PRD)

Every requirement has an owner, a contract or module, and a planned test. Contracts and modules are future (#336 for schemas under `contracts/voice/v1/`, #337 to #341 for modules); tests are future (#342 unless another issue is named). None exists today.

| Req | Requirement | Owner | Contract or module (future) | Planned test (future) | Tracked in |
|---|---|---|---|---|---|
| REQ-ENR-01 | No profile is created without verified consent: challenge-phrase transcript match, same-speaker check and operator attestation | OMES | consent-evidence schema (#336); `omes voice enroll` | Mismatched-speaker, wrong-statement, missing-consent and replayed-consent enrollments are refused (#342, #338) | #338 |
| REQ-ENR-02 | Enrollment audio is validated (format, rate, duration, clipping, noise, single speaker); invalid input gets a typed refusal | OMES | `omes voice enroll`; error codes in #336 | Too-short, noisy and multi-speaker fixtures refused (#338) | #338 |
| REQ-ENR-03 | Enrollment accepts only operator-supplied local files: no URL, no third-party or public-figure source | OMES | `omes voice enroll` argument schema | Attempt with URL or non-local path refused (#338) | #338 |
| REQ-ENR-04 | The operator attests identity, scope and that the speaker is not an excluded subject (minor, lacking capacity, deceased, employee unless decided) | OMES with controller policy | consent-evidence attestation fields (#336) | Missing attestation refused (#338) | #338 |
| REQ-ENR-05 | Raw audio and raw transcripts never appear on stdout, in logs or in JSON output | OMES | `omes voice enroll` output conventions | Canary audio and text absent from all outputs (#342) | #338 |
| REQ-SYN-01 | The wrapper is the only command Hermes names; it accepts an allowlisted profile identifier and a text file only | OMES | `omes voice speak`; wrapper argument contract | Extra-argument and unknown-profile calls refused (#339, #342) | #339 |
| REQ-SYN-02 | Every call checks that the profile exists, is `active`, and is inside consent scope and expiry; otherwise it refuses and writes no audio | OMES | `omes voice speak`; voice-profile schema state machine (#336) | Revoked, expired, unknown and out-of-scope calls produce no audio file (#342) | #339 |
| REQ-SYN-03 | The wrapper bounds text length, wall-clock time and output size, and rate-limits per profile | OMES | `omes voice speak`; limits in module configuration | Oversized text, slow engine and rate-limit exhaustion cases (#342) | #339 |
| REQ-SYN-04 | User text is read only from the file; it is never on a command line, never in a shell, never persisted by OMES | OMES | `omes voice speak` | Shell-metacharacter and oversized-input tests show no injection (#342) | #339 |
| REQ-SYN-05 | One Hermes provider entry per profile; OMES does not write Hermes `config.yaml` | OMES documents; Hermes owns config | Runbook (section 10.1); optional allowlisted job | Documentation check; static check that OMES code never edits Hermes config (#339) | #339 |
| REQ-SYN-06 | Delivery uses the Hermes command provider and appears as a Telegram voice bubble on a released, OMES-supported Hermes version | Hermes (delivery); OMES (wrapper output format) | Wrapper `--format`; pinned Hermes version | End-to-end in a disposable environment on the pinned version (#342) | #339, #333 |
| REQ-DSC-01 | Every output is watermarked; an output that cannot be watermarked is withheld | OMES | Wrapper; watermark identifier in synthesis-audit (#336) | Detection on every output; forced watermark failure releases no audio (#342) | #339 |
| REQ-DSC-02 | Every output carries AI-generated disclosure metadata, and the channel caption convention is documented | OMES (metadata); Hermes (caption delivery) | Wrapper; disclosure flag in synthesis-audit (#336) | Metadata present after transcoding where the container allows (#342) | #339 |
| REQ-DSC-03 | Watermark detection meets the threshold the owner accepts after Opus, MP3, resampling and noise | OMES; threshold from #334 | Evaluation script (later) | Watermark-survival suite (#342) | #342 |
| REQ-DSC-04 | Outputs are documented as not for voice authentication or high-stakes decisions | OMES documentation; controller policy | This document; DPIA C17 | Documentation check | #335 |
| REQ-LNG-01 | Indonesian and English are supported only where the engine meets the accepted thresholds; otherwise a typed language refusal applies | OMES | Language list in profile schema (#336) | Quality-regression suite on the fixed synthetic set (#342) | #339, #334 |
| REQ-REV-01 | Revocation blocks new synthesis immediately | OMES | `omes voice revoke`; profile state machine | Synthesis after revocation refused (#342) | #341 |
| REQ-REV-02 | Erasure deletes reference audio, embeddings, OMES-held outputs and the profile, keeping only the minimal metadata the DPIA decides | OMES | `omes voice erase` | Erasure test with synthetic data; restore does not resurrect (#342) | #341 |
| REQ-REV-03 | Hermes-side cached audio is handled as `manual_intervention` using supported Hermes interfaces; OMES never reads or deletes inside Hermes data | OMES documents; Hermes owns data | Runbook; `VOICE_ERASURE_MANUAL_INTERVENTION` | Static check that OMES touches no Hermes data path (#341) | #341, #333 |
| REQ-REV-04 | Backups exclude voice data by default; if included, per-profile keys outside backups are deleted at revocation | OMES; controller decides inclusion | Backup scope gate (#235); key handling (#341) | Backup and restore drill on synthetic data (#342) | #341 |
| REQ-REV-05 | Each data item has a retention timer set by the accepted DPIA | OMES; controller sets values | Module configuration (#341) | Expiry tests with fixtures (#341) | #341 |
| REQ-SEC-01 | The engine runs with network egress denied; no cloud fallback, no runtime model download, no `trust_remote_code`; artifacts digest-pinned | OMES | Engine module (#337); provenance (#236) | Outbound connection blocked and reported; provenance verification (#337, #342) | #337 |
| REQ-SEC-02 | Voice profiles live in an OMES-owned directory under a dedicated service account with strict permissions, encrypted per profile at rest | OMES | Engine module and profile store (#337, #338) | Permission and encryption checks (#337) | #337, #338 |
| REQ-SEC-03 | Audit records are metadata only with a keyed text hash; the key stays outside the log | OMES | synthesis-audit schema (#336) | Canary text absent; hash is keyed (#342) | #336 |
| REQ-SEC-04 | No real voice, no personal voice data and no model download in fixtures or CI | OMES contributors | Repository policy; secret scan | Secret and fixture scan in CI | #342 |
| REQ-SEC-05 | The wrapper does not trust Hermes; OMES is never described as an interception point | OMES | Wrapper; documentation | Direct invocation test with a forged request (#342) | #339 |
| REQ-SEC-06 | The engine unit has CPU, memory, task and, where applicable, GPU limits | OMES | Engine module (#337) | Limit verification on a disposable host (#337) | #337 |
| REQ-PRV-01 | Every `RESTRICTED` item has a retention and an erasure path in the accepted DPIA | Controller; OMES implements | DPIA section 4 | Documentation review gate (#335) | #335 |
| REQ-PRV-02 | A voice-data breach is a named incident class with an owner, contacts, a template and the notification clock | Controller and DPO | Runbook; DPIA C16 | Tabletop exercise (human) | #335 |
| REQ-PRV-03 | A data-subject-rights procedure exists: request intake, identity verification, deadlines, actors | Controller | DPIA C12 | Human review | #335 |
| REQ-PRV-04 | The DPIA is accepted by the controller and data protection officer before any implementation PR merges | Controller and DPO | DPIA acceptance record (human act) | Not testable by OMES | #335 |
| REQ-OPS-01 | `omes health voice` reports readiness through a synthetic built-in profile, watermark detection, egress posture, provenance status and counts only | OMES | Health evidence schema (#340) | FAIL, WARN and BLOCKED fixtures (#340) | #340 |
| REQ-OPS-02 | The engine module follows check, apply, verify and rollback; rollback removes only what it created and never touches Hermes data | OMES | Module (#337) | Idempotent apply and rollback tests with command shims (#337) | #337 |
| REQ-OPS-03 | Each mutating call carries a correlation identifier and an idempotency key and writes audit evidence | OMES | synthesis-audit schema (#336) | Replay of the same key does not duplicate (#339) | #336, #339 |
| REQ-GOV-01 | The capability is registered `staged` only until #342 passes | OMES | `architecture/capabilities.json` | `scripts/check-architecture.py` | #335, #342 |
| REQ-GOV-02 | No implementation PR merges before ADR-0035 and the DPIA are accepted | Maintainer and controller | Epic rule | Process check on each PR | #332 |
| REQ-GOV-03 | Documentation states `Not implemented yet (tracked in #N)` for every future feature and makes no unverified quality, legal or benchmark claim | OMES contributors | This document set | Link and review checks | #335 |

### 12.1 Non-goals

- **NG-01** No voice conversion of a third party and no cloning from audio that is not an enrolled, consenting speaker's.
- **NG-02** No real-time call cloning.
- **NG-03** No public-figure or deceased-person voices.
- **NG-04** No cloud fallback and no cloud voice-cloning API for `RESTRICTED` data.
- **NG-05** No second TTS runtime, model or provider router, listener, scheduler or broker in OMES (ADR-0017, ADR-0032, registry rule R9).
- **NG-06** No use of cloned voices for authentication or high-stakes decisions.
- **NG-07** No multi-tenant or customer-facing use in the first release; that needs a new DPIA review and the AWCMS consent registry.
- **NG-08** No enrollment through a Hermes channel in v1.
- **NG-09** No minors, persons lacking capacity, deceased persons or employees in the first release unless the data protection officer decides otherwise.

## 13. Capability registry

One entry, `omes.voice.consented_profile_wrapper`: authority `omes`, plane `host_control`, execution semantics `deterministic`, status `staged`, no OMES module yet, ADR-0035. Hermes delivery stays Hermes-owned and is not registered as an OMES capability. Moving the entry out of `staged` happens only after #342 passes.

## 14. Open points

- Maintainer decisions M1 to M3 are recorded in ADR-0035 and are open.
- Controller and data protection officer decisions C1 to C20 are in the [DPIA draft](voice-clone-dpia-draft.md) and are open.
- Key custody for per-profile encryption, whether an upstream Hermes audio-cache erasure interface exists, the engine and its Indonesian quality, and the accepted thresholds are open and tracked in #333, #334, #336, #337 and #341.

## Changelog

- 0.1.0 (2026-12-09): initial proposed design, PRD and threat model for #335.
