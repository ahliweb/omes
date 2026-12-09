# ADR-0035 — Consented local voice cloning is delivered through the Hermes command TTS provider and an OMES allowlisted wrapper

- **Status:** Proposed. Accepting this record is the maintainer's decision, and accepting the companion DPIA is a legal act of the data controller and the data protection officer. This document does not mark itself accepted, and no reviewer or agent may mark it accepted on the owner's behalf.
- **Date:** 2026-12-09
- **Decision owner:** @ahliweb (review required)
- **Issue:** [#335](https://github.com/ahliweb/omes/issues/335); parent epic [#332](https://github.com/ahliweb/omes/issues/332)
- **Related:** [ADR-0017](0017-upstream-first-ownership-and-boundary-enforcement.md) (upstream-first ownership), [ADR-0029](0029-ai-data-boundary-and-private-inference.md) (AI data boundary), [ADR-0032](0032-multi-agent-control-patterns-boundary.md) (multi-agent boundary), [ADR-0037](0037-security-intelligence-zero-database-access-boundary.md) (precedent for a Proposed ADR), issue [#247](https://github.com/ahliweb/omes/issues/247) (registry invariants R1-R9), [#215](https://github.com/ahliweb/omes/issues/215), [#235](https://github.com/ahliweb/omes/issues/235), [#236](https://github.com/ahliweb/omes/issues/236), [#333](https://github.com/ahliweb/omes/issues/333) and [#334](https://github.com/ahliweb/omes/issues/334); documents [voice-clone-integration.md](../voice-clone-integration.md), [voice-clone-dpia-draft.md](../voice-clone-dpia-draft.md), [voice-clone-engine-evaluation.md](../voice-clone-engine-evaluation.md), [hermes-tts-command-provider-evidence.md](../hermes-tts-command-provider-evidence.md), [ai-inference-serving-architecture.md](../ai-inference-serving-architecture.md) section 6
- **Supersedes / Amends:** None. Adds this record, the integration document with its PRD and threat model, the DPIA draft and one `staged` registry entry. It changes no runtime behavior.
- **Number:** 0035, the number held for voice cloning ([#335](https://github.com/ahliweb/omes/issues/335)) while 0036 and 0037 were allocated.
- **Implementation:** Phase 0 only (documents and a registry entry). Every capability below is **Not implemented yet** until its own child issue (#336-#342) lands code, tests and evidence. Nothing here is evidence of shipped functionality, and the epic rule "no implementation PR merges before #335 is accepted" stays in force.

---

## Context

Epic #332 asks for consented enrollment of a speaker from recorded audio, and text-to-speech in the cloned voice, delivered through Hermes channels, on operator-controlled hardware. Voice recordings, speaker embeddings and derived profiles are raw biometric data, so they are `RESTRICTED` ([ai-data-privacy-and-model-security.md](../ai-data-privacy-and-model-security.md) section 4): local or private processing only, and cloud voice-cloning APIs are denied by default (ADR-0029). Under Indonesian law biometric data is specific personal data (UU 27/2022); this record uses the conservative reading and leaves the legal determination to the controller and counsel.

Verified repository and upstream facts (read on 2026-12-09 at `main` `89e02e8`):

- No voice-clone code, contract, module, ADR file or registry entry existed before this change; ADR number 0035 was reserved.
- The Hermes evidence in [hermes-tts-command-provider-evidence.md](../hermes-tts-command-provider-evidence.md) (#333) is documented and code-read at the pinned tag `v2026.9.24`, **not live-verified**. It establishes the findings F1 to F6 used below.
- The engine evaluation ([voice-clone-engine-evaluation.md](../voice-clone-engine-evaluation.md), #334) is a desk screen: no engine is selected, no benchmark was run, and no permissive candidate is shown to reach acceptable Indonesian quality.
- The Restricted posture (#215), the default-backup gate for Restricted data (#235) and model-artifact provenance (#236) are shipped and reusable.

### Findings from #333 that shape the design

| Finding | Consequence for this decision |
|---|---|
| `tts.providers.<name>` with `type: command` is released at `v2026.9.24`; the command is a shell template, and user text reaches the command only through the `{input_path}` file (documented, code-read). The template is trusted local input. | The OMES wrapper must be the only thing the template names and must take no free-form arguments. |
| `{voice}` is a **static** value of the provider entry, not a per-request value. | A per-request profile choice means **one provider entry per profile** (or per allowlisted profile set), written into Hermes configuration through a supported Hermes path by the operator. OMES does not write Hermes `config.yaml` directly. |
| `timeout` is an **idle** timeout: output on stdout or stderr resets it. | The wrapper enforces its own hard wall-clock limit and output cap and does not rely on Hermes. |
| `consent_attestation` exists only for `tts.openai` and is one static string that nothing ties to a speaker or record. It is not available to command providers. | It is not a hook for OMES consent evidence. Consent is verified at enrollment and re-checked by the wrapper at every call. |
| CLI output is saved under the Hermes audio cache, hourly housekeeping deletes files older than 24 hours in the gateway path, and no supported interface to erase a specific cached file was found. | OMES must not read Hermes internal data (AGENTS.md). Erasure of Hermes-side copies cannot be completed by OMES alone: it is a `manual_intervention` path and a documented residual risk until an upstream interface is confirmed. |

---

## Options considered

Rating scale: **+** favourable, **0** neutral, **-** unfavourable. A rating that depends on #334 evidence is marked *(TBV)*, to be verified.

- **Option A — Cloud voice-cloning API** (for example ElevenLabs or xAI). The voiceprint leaves the host.
- **Option B — Hermes-native NeuTTS with `ref_audio` only.** Local, but no consent, profile lifecycle or audit layer.
- **Option C1 — Hermes `type: command` provider invoking an OMES allowlisted wrapper around a pinned, digest-verified local engine, run cold per request, no listener, egress denied.**
- **Option C2 — C1 plus `warm_command` or a resident engine.**
- **Option D — OMES-run loopback HTTP model server.**
- **Option E — OMES implements its own TTS runtime or router.**
- **Option F — Defer, or English-only NeuTTS with synthetic data.**

| Criterion | A — cloud API | B — NeuTTS `ref_audio` | **C1 — command provider, cold CLI** | C2 — warm resident | D — loopback server | E — OMES runtime | F — defer / English-only |
|---|---|---|---|---|---|---|---|
| Security | - voiceprint leaves the host | 0 local, but no allowlist or rate limit around profiles | **+** no listener, egress denied, one narrow entry point | 0 resident process holds the voice model | - larger network surface (SSRF, auth, routes) | - | + minimal |
| Privacy | **- denied** for `RESTRICTED` by ADR-0029; cross-border transfer and subprocessors | 0 local, no consent or erasure control | **+** consent, erasure and audit under our control | 0 | 0 | - | + minimal |
| Performance | + | 0 | - weights load on every call *(TBV)* | + warm latency | + best warm | - | 0 |
| Maintainability | + vendor-managed | + upstream-owned | + thin OMES layer, engine swappable | 0 | - new service to own | - duplicates Hermes | + |
| Compatibility | + | - English only on the evidence read *(TBV)* | 0 multilingual depends on the engine *(TBV)* | 0 | + | n/a | 0 |
| UI/UX | + | + simple | + native Hermes delivery | + | + | n/a | 0 |
| Operational complexity | + low | + low | 0 medium: one module, one wrapper, one profile store | - lifecycle, memory, GPU lease | - high | - high | + low |
| Long-term | - vendor and legal dependency; consent and erasure not auditable by us | - gaps stay | + fits ADR-0017 | 0 crosses into serving-backend territory | - needs the section 6 go-decision | **rejected** by ADR-0017 | 0 does not deliver the epic goal; useful as a pipeline baseline |

Cross-cutting points that the table cannot carry:

- **OMES is not an interception point.** Anyone with Hermes access can call the command provider directly, bypassing AWCMS and OMES ([architecture.md §18.2](../architecture.md#182-limitations--read-this-before-assuming-omes-mediates-agent-behavior)). Under C1 the wrapper therefore enforces profile allowlist, consent state, text bound, rate limit, wall-clock bound and output cap **itself**, and never trusts Hermes to have checked.
- **Similarity alone does not prove consent.** If the consent clip and the enrollment clip come from the same third-party recording, a speaker-similarity check passes. The design adds a random challenge phrase per enrollment, an operator attestation and, where the engine allows it, a presentation-attack check. The residual risk is recorded, not removed.
- **Erasure in backups.** Per-profile **crypto-shredding** (one key per profile, key excluded from backups, key deleted at revocation) is the practical way to show erasure inside backups. The default stays "voice data excluded from general backups" (#235).
- **Scalability.** Operator-scale only. Concurrent, multi-tenant or customer-facing use needs a new DPIA review and an AWCMS consent registry that does not exist (epic: "later, optional").

---

## Decision (proposed)

We **recommend Option C1**. This is a recommendation to design for C1, conditioned on evidence that does not exist yet; it is not a claim that C1 works.

1. **Hermes delivers; OMES owns the host plane (DELEGATE then ADAPT, ADR-0017).** Hermes owns TTS provider selection, runtime, audio delivery to channels and its own data. OMES owns pinned engine installation and lifecycle, model-artifact provenance (#236), the egress-denied posture (#215 pattern), on-host storage of voice profiles and consent evidence, one typed allowlisted wrapper, health evidence, retention, revocation and erasure, and rollback. OMES adds no TTS runtime, model or provider router, messaging channel, scheduler, broker or listener.
2. **The wrapper is the only command Hermes may name.** It accepts an allowlisted profile identifier and a text file path only. User text is never placed on a command line or in a shell. It checks that the profile exists, is `active`, and is inside its consent scope and expiry; otherwise it refuses with a typed reason and writes no audio. It enforces text length, a hard wall-clock limit, an output cap and a per-profile rate limit.
3. **One provider entry per profile (F3).** Profile lifecycle touches Hermes configuration only through the supported `hermes config` path, as an operator step or an allowlisted OMES job. OMES does not edit `config.yaml`.
4. **Consent is verified at enrollment and re-checked per call (F5).** A random challenge phrase, a local transcript check, a same-speaker check between the consent and enrollment clips, and the operator's attestation. No profile exists without verified consent, and there is no path from third-party audio, a URL or a public figure.
5. **Every output is watermarked and disclosed.** Engine-native watermark where the engine has one, an external watermarker otherwise, plus AI-generated disclosure in file metadata and in the channel caption. Survival after Opus and MP3 transcoding is **unverified** until #334 and #342 run.
6. **`RESTRICTED` voice data never reaches a cloud model.** There is no cloud fallback, no runtime model download, no `trust_remote_code`. The engine runs with network egress denied. Weights are digest-pinned (#236). The licence screen in #334 disqualifies non-commercial weights for the commercial path.
7. **Audit is metadata only**: profile identifier, a **keyed hash (HMAC)** of the text with the key held outside the log (a plain hash of short text can be reversed by dictionary guessing), text length, audio duration, watermark identifier, result category and correlation identifier. Raw audio and raw text never appear in logs, fixtures, issues or PRs.
8. **Hermes-side audio-cache erasure is a `manual_intervention` path (F6).** Until an upstream interface is confirmed, an erasure request lists the Hermes-side copies as a documented residual risk and an operator action; OMES does not delete inside Hermes data and does not claim otherwise.
9. **Crypto-shredding is a design requirement for any backup that includes voice data.** Default: voice data is excluded from general backups (#235). Where a controller opts in, each profile is encrypted with its own key, the key is excluded from backups, and revocation deletes the key. Key custody is an open design point for #336, #337 and #341.
10. **Minors, persons lacking capacity, deceased persons and employees are excluded from the first release** unless the data protection officer decides otherwise (DPIA checklist C7).
11. **The capability is registered as `staged` only** (`omes.voice.consented_profile_wrapper`, authority `omes`, plane `host_control`, execution semantics `deterministic`). Nothing is described as shipped.

### Options not adopted, and why

- **A** is denied for `RESTRICTED` data by ADR-0029, and consent and erasure would not be auditable by us.
- **B** has no consent, profile or audit layer, and its language coverage is unverified. It stays useful as a pipeline baseline.
- **C2 and D** need the explicit go-decision in [ai-inference-serving-architecture.md §6](../ai-inference-serving-architecture.md#6-future-admission-criteria-never-implicit-activation). Revisit C2 only if #334 shows that cold-start latency is unacceptable.
- **E** is rejected by ADR-0017 and AGENTS.md: it would duplicate Hermes.
- **F** is the stated fallback if no permissive engine meets the Indonesian-quality threshold: English-only or DEFER, not a lower bar and not a cloud fallback.

---

## Open owner decisions (maintainer, separate from the legal acceptance)

These are recorded as **open**. Nothing below is decided by this document.

| Id | Decision | Recommendation in this record |
|---|---|---|
| M1 | Does a cold per-request CLI engine count as a "model-serving backend" under [ai-inference-serving-architecture.md §6](../ai-inference-serving-architecture.md#6-future-admission-criteria-never-implicit-activation)? | The proposed reading is **no**: section 6 is written for deferred long-running serving adapters (vLLM #289, Kubernetes #290), and C1 has no listener, no resident process and no router. C2 and D **would** be serving backends and would need the go-decision. This is a reading, not a ruling: the maintainer records the determination. |
| M2 | Confirm Option C1 as the decision, once #333 and #334 results are in. | Wait for runtime confirmation of the #333 findings on the supported Hermes release (including audio-cache behaviour) and for the #334 evaluation (licence of the weights, Indonesian quality, watermark survival, cold start). Until then, C1 is a design target. |
| M3 | Confirm that the capability is registered as `staged` only, with no shipped claim. | `staged`, as in this change. |

---

## Consequences

### Positive

- The consent check, profile allowlist, rate limit and audit are in code OMES owns, with no listener and no resident process.
- The engine stays swappable behind one wrapper contract, and Hermes keeps channel, provider and delivery ownership.
- Erasure and revocation have an explicit design, including backups, and the Hermes-side gap is stated rather than hidden.

### Negative and cost

- Every call loads the weights: cold-start latency is unknown and may be unacceptable on CPU (TBV, #334).
- One Hermes provider entry per profile adds an operator step to profile lifecycle.
- OMES gains one module, one wrapper, one profile store, a key-custody question and revocation and erasure runbooks.
- Erasure of Hermes-side cached audio cannot be guaranteed by OMES until upstream provides an interface.

### Residual risks (owners in the threat model)

Forged or replayed consent, impersonation that survives watermark stripping, Hermes-side copies, and direct Hermes use that bypasses the wrapper's policy are reduced, not removed. They are listed with owners in [voice-clone-integration.md §11](../voice-clone-integration.md#11-threat-model-voice-specific-abuse-cases) and rated in the DPIA draft.

---

## Conditions before this record can be accepted (human acts)

1. The maintainer answers M1 to M3 and accepts or changes this ADR.
2. The controller and the data protection officer accept the DPIA ([voice-clone-dpia-draft.md](../voice-clone-dpia-draft.md)), outside this repository's automation.
3. #333 findings are confirmed at runtime on the supported Hermes release, and #334 produces results against the accepted thresholds.
4. Counsel checks the legal references and every licence.

## Revisit triggers

A new engine, a new delivery channel, customer-facing use, a Hermes release that changes command-provider semantics or adds an audio-cache interface, an incident, a change in applicable law, and an annual review.

## Standards and compliance note

References to ISO/IEC 27001, 27005, 27701, 29134, 29184, 24745, 30107, 42001, NIST AI RMF, UU 27/2022 and EU AI Act Article 50 are for mapping and alignment only. No certification or legal compliance follows from this record (ADR-0029 rule 14), and article numbers must be checked by counsel against the official texts.
