# Hermes TTS command-provider evidence for voice cloning (#333)

- Version: 0.1.0
- Date: 2026-12-02
- Status: research only (evidence for #332 and ADR-0035 in #335; nothing here is an adopted rule, a gate decision, or approval to implement)
- Related issues: #333 (owner), #332, #335
- Method: read-only comparison of upstream docs and source at released tags, fetched with `gh api repos/NousResearch/hermes-agent/contents/<path>?ref=<tag>`. Nothing was installed or run: no Hermes, ffmpeg, Telegram, or NeuTTS instance was used, so "documented" and "code-read" below are not live-verified behaviour.

## Pin and sources

OMES supports Hermes release `v2026.9.24` (see `docs/configuration.md` `OMES_HERMES_VERSION` and `modules/hermes/module.sh`). Every claim below is stated for that tag unless another tag is named. Upstream `main` was not used.

| Tag | Commit | Use here |
|---|---|---|
| `v2026.9.24` | `f97608f178d1ffeca59860195ab7da295f7c8e5f` | Pinned baseline: docs and source read |
| `v2026.4.30` | `73bf3ab1b22314ed9dfecbb59242c03742fe72af` | First tag with command providers: docs, source, release notes |
| `v2026.4.23` | `bf196a3fc0fd1f79353369e8732051db275c6276` | Last tag before: docs and source have no command provider |
| `v0.23.6` | `a6d60eda2aa6d0bf59189a79647ca8e35600a141` | Latest stable on 2026-12-02: docs only |

Source files at `v2026.9.24`: `tools/tts_command_provider.py`, `tools/tts_tool.py`, `tools/tts_tool_delivery.py`, `tools/tts_tool_lifecycle.py`, `tools/tts_tool_openai.py`, `tools/neutts_synth.py`, `tools/tts_tool_local.py`, `gateway/platforms/base.py`, `gateway/run.py`, and `website/docs/user-guide/features/tts.md`. At `v0.23.6` the file `tools/tts_command_provider.py` returns 404, so the module layout changed and the source was not compared; only its docs page was.

## Capability matrix

Status values: `documented` (upstream docs at the tag), `code-read` (source read at the tag), `not run` (no execution), `unknown` (no evidence found).

| Feature | First released tag | Evidence at `v2026.9.24` | Status |
|---|---|---|---|
| `tts.providers.<name>` with `type: command` | `v2026.4.30` | Docs and `tools/tts_command_provider.py` | documented, code-read |
| Placeholders input, output, format, voice, model, speed | `v2026.4.30` | Docs table; `_generate_command_tts` builds them | documented, code-read |
| `timeout` as idle timeout | `v2026.7.30` (docs) | Docs "Idle seconds"; `run_command_provider` | documented, code-read |
| `max_text_length` splits into ordered chunks | `v2026.8.13` (docs) | Docs; `_resolve_max_text_length` | documented, code-read |
| `env_passthrough` and scrubbed child env | `v2026.7.30` (docs) | Docs; `run_command_provider` | documented, code-read |
| `warm_command` and `release_command` | `v2026.9.7` (docs) | Docs; `_signal_user_tts_provider` | documented, code-read |
| `voice_compatible` opt-in | `v2026.4.30` | Docs; `_finalize_voice_delivery` | documented, code-read |
| NeuTTS `ref_audio` and `ref_text` keys | `v2026.4.30` (docs) | Docs config; `neutts_synth.py` | documented, code-read, not run |
| `tts.openai.consent_attestation` | `v2026.9.21` (docs) | Docs; `_openai_extra_body` | documented, code-read |

"First released tag" is the earliest stable tag whose docs page shows the feature, checked across all 43 stable tags from `v2026.4.30` to `v0.23.6`; code-level first appearance was checked only for the command provider itself. The release notes of `v2026.4.30` list "TTS provider registry" (`tts.providers.<name>`, PR 17843).

## Answers to the six questions

### 1. First release and semantics

- Command providers first appear in `v2026.4.30`; the docs and source at `v2026.4.23` have none.
- `{input_path}` and its alias `{text_path}` are a temporary UTF-8 file holding the text; `{output_path}` is where the command must write audio; `{format}` is the declared output format; `{voice}`, `{model}`, `{speed}` come from configuration.
- `timeout` defaults to 120 seconds. At `v2026.9.24` it is an idle timeout: output on stdout or stderr resets the deadline, and the process tree is killed on inactivity. At `v2026.4.30` the docs describe a plain timeout.
- `max_text_length` defaults to 5000. At `v2026.4.30` the docs say input is truncated; at `v2026.9.24` longer text is split into ordered chunks.
- `warm_command` and `release_command` run in a background thread when speech output is toggled on, and when the last lease is released. They are best-effort; failures are logged at debug level only.
- `voice_compatible` defaults to `false`. Without it, command output is delivered as a document attachment.

### 2. Execution and environment

- Code-read: `subprocess.Popen(command, shell=True, ...)` runs one rendered string through a shell, with stdin set to `DEVNULL` and its own process group.
- Placeholders are shell-quoted for the quote context at their position in the template (bare, single-quoted, double-quoted). `{{` and `}}` stay literal.
- User text does not reach the command line: it is written only to the `{input_path}` file. The command line is built from the operator's template plus paths, `format`, `voice`, `model`, and `speed`, all from configuration or generated by Hermes. The template itself is trusted local input, per the upstream security note.
- The child environment starts from `hermes_subprocess_env(inherit_credentials=False)` and `delegated_child_subprocess_env`; docs say gateway bot tokens, LLM provider keys, and internal relay credentials are removed, while `PATH`, `HOME`, and locale are kept. Names in `env_passthrough` are copied back from the Hermes process environment.
- Unknown: the exact list of scrubbed variable names. It lives in `tools/environments/local.py`, which was not read.

### 3. Telegram voice bubbles

- Code-read: with `voice_compatible: true`, a non-`.ogg` result is converted by `_convert_to_opus` to Ogg/Opus at 48k through `transcode_to_ogg_opus` in `gateway/platforms/base.py`, and the tool result carries an `[[audio_as_voice]]` media tag. The docs state that Telegram needs Opus/OGG, and that ffmpeg is needed to convert.
- The WAV path uses ffmpeg arguments `-acodec libopus -ac 1 -b:a 48k -vbr on -application voip`, so an ffmpeg build with `libopus` is implied there. The arguments inside `transcode_to_ogg_opus` were not read.
- Unknown: that Telegram actually renders a voice bubble on the pinned version (the Telegram adapter was not read and nothing was run), and any minimum ffmpeg version (neither docs nor source state one).

### 4. NeuTTS reference voice

- Code-read: `tools/neutts_synth.py` takes `--ref-audio` and `--ref-text`, fails if either file is missing, encodes the reference with `NeuTTS.encode_reference`, and calls `infer(text, reference, ref_text)`. This is a reference-conditioned call, which is the mechanism cloning would use. When the config keys are empty, Hermes falls back to its bundled sample `jo.wav` and `jo.txt`.
- Not run: the model was not downloaded and no output was heard, so cloning quality is not shown.
- Unknown: supported languages. The Hermes docs list NeuTTS (input cap 2000 characters) without a language list, and the upstream model's language support was not verified here.

### 5. `consent_attestation`

- Code-read at `v2026.9.24`: it is an optional `tts.openai` key. When set, `_openai_extra_body` copies the string verbatim into the request body of the OpenAI-compatible endpoint. The docs say it is for self-hosted servers that reject a cloned voice with `400 consent_required`, and that Hermes forwards it on whole-file, streaming, and desktop client-direct paths.
- In the files read, nothing validates the text or ties it to a speaker, a request, or a stored record. It is one static configuration string, and it does not apply to command providers.
- Assessment (inference, not upstream text): it is a transport field for a downstream server, not a place to hold or check OMES consent evidence. OMES consent evidence needs a separate mechanism, which is for ADR-0035 to decide.

### 6. Audio cache

- Docs: CLI output is saved under `~/.hermes/audio_cache/`. Code-read: the default output directory comes from `get_hermes_dir("cache/audio", "audio_cache")`, so a `cache/audio` layout may also exist; which one applies on a given host was not checked.
- Retention: the gateway housekeeping job `_housekeeping_media_caches` in `gateway/run.py` calls `cleanup_audio_cache(max_age_hours=24)`, described in its docstring as hourly, and deletes files older than 24 hours by modification time.
- Unknown: whether the same cleanup runs when only the CLI is used, since only the gateway call site was found.
- The temporary `{input_path}` text file lives in a `TemporaryDirectory` that is removed after the command finishes.
- Erasure: OMES must not read Hermes internal data (AGENTS.md). No supported Hermes CLI or API for deleting a specific audio-cache file was found in the docs read, so an erasure request cannot be completed by OMES alone within the supported interfaces. This is recorded as a gap for ADR-0035: `manual_intervention` until an upstream interface is confirmed, not a workaround.

## Classification for the epic

- `released_supported` at `v2026.9.24`, documented and code-read but not live-verified: command providers, placeholders, scrubbed environment with `env_passthrough`, idle timeout, chunking, `warm_command` and `release_command`, `voice_compatible` conversion to Ogg/Opus.
- Not established: Telegram voice-bubble rendering, ffmpeg minimum version, NeuTTS cloning quality and languages, and OMES-side erasure of cached audio. A live check needs a disposable host and is a human or later task.
- `v0.23.6` docs show the same command-provider keys, idle timeout, `warm_command`, and `consent_attestation`; source was not compared and OMES does not pin it.

## Not covered

The Proposed design that consumes this evidence is [voice-clone-integration.md](voice-clone-integration.md) with [ADR-0035](adr/0035-consented-voice-cloning-via-hermes-command-provider.md) (#335); neither decides anything here. Reference-audio consent, storage, and deletion policy, provider choice, and any OMES behaviour belong to #332 and ADR-0035 and are not decided here. No code, dependency, CI, or normative rule changes.

## Changelog

- 0.1.0 (2026-12-02): initial evidence matrix for #333.
