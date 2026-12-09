# Local voice-cloning engine evaluation (desk research, #334)

- Version: 0.1.1
- Last updated: 2026-12-10
- Changeset: `changes/334-voice-engine-evaluation.md`
- Status: **Draft desk research; no benchmarks run; licence and quality claims must be re-verified from primary sources before any decision.** Nothing here selects an engine, accepts a threshold, or approves implementation. Every evaluation run below is `NOT_RUN`.
- Related issues: #334 (owner), #332 (epic), #335 (ADR-0035, PRD, threat model, DPIA draft), #333 (Hermes compatibility evidence, [hermes-tts-command-provider-evidence.md](hermes-tts-command-provider-evidence.md))
- Method: read-only fetch of public model cards, repository `LICENSE` and `README` files and registry metadata on 2026-12-09. Nothing was installed or executed. No model weights, no audio and no voice data were downloaded, recorded or used. No engine code was run.

## 1. Purpose and boundary

[#332](https://github.com/ahliweb/omes/issues/332) needs a local, consent-gated voice-cloning engine behind a Hermes `type: command` TTS provider and an OMES allowlisted wrapper. This document does three things: it screens candidate engines by licence and by what their own documentation says about Indonesian and watermarking; it defines the evaluation protocol and the human gates; and it proposes thresholds for the owner to accept or change.

It does **not** choose an engine, run a benchmark, or claim any quality figure of its own. Hermes owns TTS provider routing and runtime; OMES must not become a TTS runtime or router (ADR-0017, [AGENTS.md](../AGENTS.md) §2). Voice recordings and derived profiles are `RESTRICTED` ([ai-data-privacy-and-model-security.md](ai-data-privacy-and-model-security.md) §4): cloud voice-cloning APIs are out of scope by [ADR-0029](adr/0029-ai-data-boundary-and-private-inference.md).

## 2. How to read the evidence

| Label | Meaning |
|---|---|
| `card` | Stated on the Hugging Face model card or its metadata (licence field, language list). A card can disagree with the code repository; see section 4. |
| `repo` | Stated in the upstream repository `LICENSE` or `README` file. |
| `code-read` | Read in the upstream source at the recorded commit. Not executed. |
| `vendor-reported` | A number or ranking published by the engine's authors. Not reproduced here and not a basis for a decision. |
| `UNVERIFIED` | Not fetched, not confirmable from a primary source, or contradictory. Never to be read as permissive. |

All fetches are dated 2026-12-09. Revisions are the head of the default branch at that date (or the Hugging Face `sha`); they are for reproducibility, not pins. A pin needs a release tag, a weights digest and a [#236](https://github.com/ahliweb/omes/issues/236) provenance record, which is #337 work.

## 3. Candidate table

"Commercial path" means use inside a business, product or service (including internal operations), which is how the non-commercial exclusion in #334 is applied here. Whether any given OMES deployment is commercial is for counsel and the owner.

| Engine | Licence (code / weights), primary source | Indonesian per its own documentation | Watermark per its own documentation | Commercial-path screen |
|---|---|---|---|---|
| Chatterbox / Chatterbox Multilingual V3 (Resemble AI), 0.5B | Code: MIT (`repo`, GitHub licence metadata `MIT`, commit `ab55923c27757c90cfcc407baa57dc25a7d25217`, tag `v0.1.2`). Weights: `license: mit` (`card`, `ResembleAI/chatterbox`, HF sha `5bb1f6ee58e50c3b8d408bc82a6d3740c2db6e18`) | **Not listed.** The card lists 23 languages including Malay (`ms`) but not Indonesian (`id`); `SUPPORTED_LANGUAGES` in `src/chatterbox/mtl_tts.py` at the commit above has the same 23 and no `id` (`code-read`). Cross-language use with an Indonesian text is untested. | Perth watermark applied to every output (`card`; `code-read`: `apply_watermark` in `tts.py` and `mtl_tts.py`). The card says it "survives MP3 compression" and has "nearly 100% detection accuracy": `vendor-reported`, no Opus result stated. | Licence passes the screen. Indonesian gap. |
| Chatterbox Indonesian community fine-tune `grandhigh/Chatterbox-TTS-Indonesian` | `license: apache-2.0` (`card`, HF sha `15027c10d34ac7bbb2796ec5cd727a17a3bf862b`, last modified 2025-10-22). Base model `ResembleAI/chatterbox`. The card says the licence of the training dataset `grandhigh/SuaraGabungan-ID` is Apache-2.0 overall, with parts under MIT (Espeak-ID-5K), CC BY 4.0 (FLEURS) and Apache-2.0 (ind_famal) (`card`; the dataset card repeats it, dataset sha `7f0ebe64b81e57830094dce8b7c1a219a30c3263`). | Indonesian is the stated purpose (`card`). No quality number is published on the card. | The card does not say whether the Perth watermark is applied by this fine-tune; the base package applies it at inference (`code-read`, above). Retention on the fine-tune is `UNVERIFIED`. | Licence rows are the card's own words only. Training-data provenance is not independently verified: the Espeak-ID-5K name suggests synthetic (eSpeak) speech, which would limit naturalness; that is an inference, not a source statement. Author is an individual maintainer: supply-chain review needed. |
| dots.tts-soar (2B), `studio-dots-ai/dots.tts` | Code: Apache-2.0 (`repo`, GitHub metadata, commit `4cf7d6b13f42066f97784e7d7cf2a9ed5f956997`, tag `v0.3.1`). Weights: `license: apache-2.0` (`card`, `dots-studio/dots.tts-soar`, HF sha `2f9b3e18d70d670d4c701da2dc55ded5755815ce`). Licences of bundled components (for example the CAM++ speaker encoder named in the card) are `UNVERIFIED`. | Indonesian appears in the authors' own 24-language MiniMax test table (`vendor-reported`): dots.tts (SOAR) WER 2.96, SIM 80.8; the card also says WER is higher on under-represented languages and names Arabic, Hindi, Turkish and Vietnamese, not Indonesian. Reproduction `NOT_RUN`. **Corrections to the issue text (#334 was wrong on two points; sources fetched 2026-12-09).** (1) The issue says Indonesian is "listed only by a third party": the authors' own README lists Indonesian in its 24-language MiniMax table (`studio-dots-ai/dots.tts` `README.md` at commit `4cf7d6b13f42066f97784e7d7cf2a9ed5f956997`, per-language table, Indonesian row, `vendor-reported`). (2) The issue attributes dots.tts to `rednote-hilab`: neither the repository nor the model card shows that organisation. The repository is `studio-dots-ai/dots.tts` (GitHub licence metadata and README) and the model card is `dots-studio/dots.tts-soar` (Hugging Face API, sha `2f9b3e18d70d670d4c701da2dc55ded5755815ce`). Any link between those organisations and `rednote-hilab` is `UNVERIFIED`. | **None stated.** Neither the card nor the README describes a built-in watermark; both advise adding "content watermarking" downstream. An external watermarker (section 5.4) would be required. | Licence passes the screen on the card and repo. Watermark is a gap. 2B parameters and a 48 kHz decoder suggest a GPU need: `NOT_RUN`. |
| CosyVoice 3 (`Fun-CosyVoice3-0.5B-2512`), `FunAudioLLM/CosyVoice` (now `QwenAudio/CosyVoice`) | Code: Apache-2.0 (`repo`, commit `074ca6dc9e80a2f424f1f74b48bdd7d3fea531cc`, latest tag seen `v2.0`). Weights: `license: apache-2.0` (`card`, HF sha `29e01c4e8d000f4bcd70751be16fa94bf3d85a18`). | **Not listed.** Card: 9 languages (Chinese, English, Japanese, Korean, German, Spanish, French, Italian, Russian) plus Chinese dialects. | None stated in the card or README read. | Licence passes the screen. No Indonesian: only usable as an English baseline. |
| F5-TTS (`SWivid/F5-TTS`) | Code: MIT (`repo`, commit `aed054c8d7f5f2ad1d9e87901b45bb8b1edbe3ba`, tag `1.2.0`). Weights: **`license: cc-by-nc-4.0`** (`card`, HF sha `84e5a410d9cead4de2f847e7c9369a6440bdfaca`); the card lists the Emilia dataset. | Not stated on the card. The #334 note "mainly zh/en" was not re-checked. | None stated. | **Disqualified for the commercial path:** the pretrained weights are CC BY-NC 4.0 on the card, so the MIT code licence does not cover them. |
| NeuTTS Air (`neuphonic/neutts-air`, ~360M active) | Per-model licensing: the README table lists Air as Apache-2.0 and the Nano and 2E models as "NeuTTS Open License 1.0" (`repo`, commit `ac69851f28fc63a487917e7c2e27f0d75c759cba`, no tag). The Air card says `license: apache-2.0` (`card`, HF sha `3bf9403646f0ca46a3f2250355d2ce4d1f70559c`, gated: accepting terms and entering affiliation is required to download). The repository-level `LICENSE` file is the NeuTTS Open License v1.0 (commercial use only below USD 5,000,000 annual revenue). | The README lists English, Spanish, German, French "model-dependent"; which applies to Air is `UNVERIFIED`. English is the only documented Air language on the cards read. **Not Indonesian.** | Perth watermark by default (`card`, `repo`); the README warns that an install path (`uv sync`) disables it with only a warning (`repo`). | Licence is **unresolved**, not clean: the Air card lists `amphion/Emilia-Dataset` as training data and, in a 2026-12-09 reading of that dataset page, its terms restrict Emilia to non-commercial use. Whether that reaches Air's weights is a question for counsel. Already a native Hermes provider (#333), so a useful baseline of the pipeline, not a candidate for Indonesian. |
| IndexTTS2 (`index-tts/index-tts`, `IndexTeam/IndexTTS-2`) | Custom "bilibili Model Use License Agreement" (`repo`, commit `d9e41aac89fd00b3d71497fddb287b7f24613712`, tag `v2.5.0`). It requires a separate licence above 100 million monthly active users or RMB 1 billion annual revenue, and bars using the model or derivatives to improve other AI models except non-commercial ones (`repo`). The HF card has no licence field (`card`). Not an OSI licence. | The HF card lists `en` and `zh` only; the README mentions a multilingual IndexTTS2.5 with language selection but no Indonesian was found. | None found. | **Not clean:** custom terms, no licence field on the card, no Indonesian. Excluded from the shortlist pending counsel review. |
| Fish Speech / OpenAudio (S1-mini) | Hugging Face `fishaudio/s1-mini`: `license: cc-by-nc-sa-4.0` (`card`, sha `f4b445029346701e082b60bb63fcc2d1bb17a0e2`, gated). The repository `fishaudio/fish-speech` carries a "Fish Audio Community License" v1.0 (`repo`, commit `0f8a12e8a651062fdee9c33a894bdccd3a8513f1`, latest tag seen `v3.0.0-beta`): free for research and non-commercial use; commercial use only while annual revenue is below USD 500,000; **any "Hosted Service" and any other commercial use needs a separate written licence**. The two sources disagree, so the stricter one governs until counsel decides. | 13 languages on the s1-mini card; Indonesian not among them. The card read was the gated one, so this is the metadata list only. | Not stated. | **Excluded** from the commercial path, as #334 anticipated, with the primary sources above. The #334 label "CC-BY-NC family" is correct for the Hugging Face weights card and incomplete for the repository, which now uses a custom community licence. |

Every row was fetched on 2026-12-09; repository revisions are branch heads at that date and will move.

## 4. What the table does and does not support

- **Licence screen only.** Three engines pass on the cards and repositories read: Chatterbox (MIT), dots.tts-soar (Apache-2.0) and CosyVoice 3 (Apache-2.0), plus the Indonesian fine-tune (Apache-2.0 per its card, with provenance questions). NeuTTS Air is unresolved. Passing the screen is not legal clearance: counsel must read the licences, including bundled components and training-data terms, before any decision.
- **No candidate is verified for Indonesian.** Chatterbox does not list it. dots.tts lists it only in the authors' own benchmark. The community fine-tune targets it but publishes no number. CosyVoice 3 and NeuTTS Air do not list it. This is a desk finding; only the section 5 protocol can establish Indonesian quality.
- **Watermarks differ.** Only the Chatterbox family and NeuTTS Air state a built-in watermark. For dots.tts and CosyVoice 3 an external, separately evaluated watermarker would be required. AudioSeal's repository states an MIT licence including weights (`repo`, `facebookresearch/audioseal`, commit `1496f7662d6aa625602bb0dcd1b4997b63b47609`, README line dated 2024-04-02 "full MIT license (including the license for the model weights)"). Its survival after Opus is `NOT_RUN` here.
- **Card versus repository.** The NeuTTS and Fish rows show that a model card and a repository `LICENSE` can differ. The recorded decision must name which artifact (weights, code, bundled encoder, training data) each licence covers.

### 4.1 Evaluation tooling licences

| Tool | Licence, source | Note |
|---|---|---|
| Seed-TTS-eval (`BytedanceSpeech/seed-tts-eval`, commit `752f4297f090c46bb1a55a1f7439e5944ddefe8d`, last push 2024-06-14) | **No licence detected** by GitHub metadata (`repo`) | Use as a protocol reference only until counsel decides whether its scripts may be run or copied. |
| Whisper-large-v3 (`openai/whisper-large-v3`, HF sha `06f233fe06e710322aca913c1bc4249a0d71fce1`) | `license: apache-2.0` (`card`) | WER engine named by the Seed-TTS-eval README for English. That README names Paraformer-zh for Mandarin and defines no Indonesian procedure; the Indonesian text normalisation in section 5.2 is this document's proposal. |
| WavLM-large speaker-verification checkpoint | `UNVERIFIED`. Seed-TTS-eval links the checkpoint from Google Drive. The `microsoft/wavlm-large` card has no licence field (`card`). | Resolve the checkpoint licence before use. |
| UTMOS | Code: `tarepan/SpeechMOS` MIT (`repo`). Weights licence: `UNVERIFIED`. | UTMOS was trained for English; its scores are not valid evidence for Indonesian naturalness (section 5.3). |
| Perth (`resemble-ai/Perth`) | MIT (`repo`, commit `ff1c8ac55a976971245cdd53c18d6131ca00d993`, tag `v1.0.1`) | Detector for the Chatterbox and NeuTTS watermark. |

## 5. Evaluation protocol (proposed; every run `NOT_RUN`)

### 5.1 Data

- Test speakers are **consented**: each signs terms before recording that state purpose (engine evaluation only), storage location, retention, deletion on request and who sees results. Synthetic or already-licensed speech may replace live speakers; either needs the controller's approval of the terms (the DPIA draft planned in #335 lists this as checklist item C13; it is not part of this change).
- Recordings, reference clips, transcripts and generated audio stay off the repository, off CI and off cloud services. Only aggregate numbers are committed. Raw audio never appears in issues or PRs ([AGENTS.md](../AGENTS.md) §3).
- Text set: Indonesian and English sentences covering numbers and dates, personal and place names, code-switching, long text (to match Hermes `max_text_length` chunking, #333), and rare tokens. The set is written and fixed before any run.
- Reference conditions: clip length and noise level are varied on purpose (clean 10 s, 30 s, telephone-band, noisy).

### 5.2 Objective metrics

Follow the Seed-TTS-eval structure (WER by ASR, SIM by speaker-verification cosine) and keep **one fixed model for each metric across all engines** so numbers are comparable.

| Metric | Method |
|---|---|
| WER and CER, Indonesian and English | Whisper-large-v3 transcription of generated audio against the input text, after a written normalisation (case, punctuation, number words, common abbreviations). Report CER as well, because Indonesian agglutination and name spelling distort WER. Run a human-read audio baseline through the same pipeline to estimate the ASR floor. |
| Speaker similarity (SIM) | Cosine similarity of speaker embeddings between generated audio and the enrolled reference, using one fixed speaker-verification model. Report a same-speaker versus different-speaker distribution so the number can be interpreted, not only the mean. |
| Naturalness proxy | UTMOS for English only, as a tie-breaker. Not used as evidence for Indonesian. |
| Consent-verification same-speaker check | Separate from SIM: measure equal-error rate of the chosen embedding on consented test speakers for the enrollment gate #338 needs, including impostor attempts with a recorded or synthesised consent phrase. |

### 5.3 Subjective evaluation

Blind, randomised MOS and similarity-MOS (reference versus output) with native Indonesian listeners, including the engines under test, a human recording and a non-cloned baseline voice. Fix panel size, rating instructions, attention checks and exclusion rules before listening. Listeners hear generated audio only; listener data is minimal and stored separately from speaker data.

### 5.4 Watermark survival

For each engine, and for any external watermarker where the engine has none, embed on a fixed set of generated clips and measure detection (true positive rate at a stated false-positive rate on unwatermarked speech) after: Ogg/Opus at 48 kHz and a Telegram-like voice bitrate (Hermes converts with `libopus` at 48 kbps, #333), MP3, resampling to 16 kHz and 8 kHz, additive noise, trimming and re-encoding, and speed or pitch change. Also test detection on unwatermarked human speech. Watermark presence alone does not prove origin; strip resistance and key handling are out of scope for the desk phase.

### 5.5 Operations

Per engine: time to first audio and real-time factor on CPU-only and on a stated GPU; RAM and VRAM peak; model size on disk; **cold start** per request (needed for option C1 in ADR-0035); behaviour offline with egress denied; no runtime downloads; no `trust_remote_code`; dependency audit; pinned commit and weights digest ([#236](https://github.com/ahliweb/omes/issues/236)). Record the hardware exactly (CPU model, GPU model and memory, driver, library versions).

### 5.6 Reproducibility

A documented script runs the whole protocol from a manifest of local file paths and writes only an aggregate results table (no audio, no transcripts). The script is part of a later implementation issue; it does not exist today (`Not implemented yet (tracked in #334)`).

## 6. Proposed thresholds (PROPOSED; for the owner to accept or change)

These are starting proposals. None is derived from a measurement made here, and none is a release criterion until the owner accepts it in the epic. Calibrate each against the human-recording and baseline-voice results in sections 5.2 and 5.3 before use.

| Metric | PROPOSED threshold | Basis |
|---|---|---|
| WER, Indonesian and English | Not more than 5 percentage points above the human-recording ASR floor on the same text set; CER reported alongside | Relative to the measured floor, so ASR error on Indonesian is not charged to the engine |
| SIM (generated versus enrolled reference) | At or above a value set from the measured same-speaker and different-speaker distributions, with the lower end of the same-speaker 95% interval as the starting point | Absolute SIM numbers differ by embedding model; the vendor-reported SIM values in section 3 are not a target |
| Consent same-speaker gate | Operating point chosen from the equal-error-rate measurement; false-accept rate stated, not zero | A similarity check alone does not prove consent (see ADR-0035) |
| Human MOS (naturalness) | Mean of at least 3.5 on a 5-point scale with the lower 95% bound at 3.0 or above, and not significantly below the baseline voice | Panel and scale to be fixed in advance |
| Human similarity-MOS | Mean of at least 3.5 with lower 95% bound at 3.0 or above | Same |
| Watermark detection after Opus and MP3 | True positive rate at least 95% at a false-positive rate at most 0.1% on unwatermarked speech, for every transcoding in section 5.4 | The epic requires "above the agreed threshold"; this value is a proposal |
| Latency | No threshold proposed. Record cold start, time to first audio and RTF first; the owner sets limits after measurement, since option C1 loads weights per request | Hardware-dependent |
| Operations | No runtime network access; no unpinned download; no `trust_remote_code` | Binary |

## 7. Human gates (each is a human act, none is performed here)

1. **Consented test speakers** with signed terms (section 5.1) and controller approval of those terms.
2. **Blind native-listener MOS** panel with a fixed protocol.
3. **GPU host** and a disposable evaluation host, provided by the owner; no benchmark is run on the maintainer workstation (CI limits, EKS-22).
4. **Counsel review** of every licence in sections 3 and 4.1, including bundled components and training-data terms, and a decision on whether OMES use is a commercial path.
5. **Owner decisions:** accepting the thresholds, the engine shortlist and the fallback in section 8.

## 8. Recommendation status and fallbacks

**No engine is recommended.** The desk evidence supports only these statements:

- Three engines pass the licence screen on the cards and repositories read (Chatterbox, dots.tts-soar, CosyVoice 3), one more (NeuTTS Air) is unresolved, and three (F5-TTS weights, Fish Speech, IndexTTS2) are excluded or not clean for the commercial path.
- **No permissive candidate is shown to reach acceptable Indonesian quality.** Chatterbox lacks Indonesian in its official list, dots.tts has only the authors' own benchmark, and the community fine-tune has no published result.
- If the section 5 evaluation shows no permissive engine meets the section 6 Indonesian thresholds, the fallbacks are, in order of preference for the owner to weigh: (a) **English-only** synthesis with a documented language gate; (b) **fine-tuning** a permissively licensed base on consented Indonesian data, which is a separate effort with its own DPIA scope; (c) **DEFER** the Indonesian goal. A lower bar or a cloud fallback is not an option (ADR-0029).
- Trade-offs worth recording once data exists: Chatterbox brings a built-in watermark and a small footprint but no official Indonesian; dots.tts has the strongest vendor-reported multilingual similarity but needs an external watermark and likely a GPU; the fine-tune targets Indonesian but rests on an individual maintainer and unverified data provenance.

## 9. Not covered

No benchmark, listening test, install, download or code was produced. Hermes behaviour is covered only by [hermes-tts-command-provider-evidence.md](hermes-tts-command-provider-evidence.md). Consent, storage, retention and legal analysis belong to #335 and to the controller and counsel. This document is not legal advice and creates no adopted rule.

## Changelog

- 0.1.1 (2026-12-10): state explicitly that the #334 issue text was wrong on the dots.tts organisation and on Indonesian being listed only by a third party, with sources.
- 0.1.0 (2026-12-09): initial desk evaluation for #334: candidate licence screen from primary sources, protocol, proposed thresholds, human gates; all runs `NOT_RUN`.
