# OMES inference-serving boundary and future deployment readiness

> **Status: architecture guidance / design only.** Primary issue: [#291](https://github.com/ahliweb/omes/issues/291) (2026-10-09). This file does **not** announce a deployed inference service, a new model/provider router, or a new deployment backend.
>
> **vLLM: Not implemented yet (tracked in #289). Kubernetes/OpenShift: Not implemented yet (tracked in #290).** Both are explicitly **DEFERRED — DO NOT IMPLEMENT** until a maintainer records a separate go-decision on their issues. Phase 1 of generic, read-only endpoint observation is implemented by [#292](https://github.com/ahliweb/omes/issues/292) as `omes health inference-endpoint` (section 3.1); the opt-in active synthetic probe is implemented by [#354](https://github.com/ahliweb/omes/issues/354) (`--active-probe`, section 3.2); credentialed endpoints (`--credential-ref`, section 3.2) are implemented by #354 as well; only operator-supplied or per-model fixtures remain **Not implemented yet (tracked in #354)**.

This is a *compatibility and ownership blueprint* informed by Red Hat's [AgentOps Unlocked Kubernetes demonstration](https://www.youtube.com/watch?v=6MuAOFfJk2w) and [companion repo](https://github.com/red-hat-ai-dev/agent-ops-series). That demonstration uses **LangGraph**, whereas OMES delegates agent behavior to **Hermes Agent**. Its chosen stack is **not** evidence of compatibility with Hermes or production readiness in OMES.

## 1. Non-negotiable architectural boundary

OMES is a host/deployment lifecycle and security-evidence toolkit; **it is not an inference gateway, agent scheduler or model router**. [ADR-0017](adr/0017-upstream-first-ownership-and-boundary-enforcement.md), [ADR-0018](adr/0018-runtimedeployment-v2-and-hermes-profile-references.md), [ADR-0022](adr/0022-consume-hermes-native-health.md), [ADR-0029](adr/0029-ai-data-boundary-and-private-inference.md), and [the existing agent-runtime boundary](agent-runtime-boundary.md) are authoritative. They already settle the trust boundary; this document introduces no new authority or ADR.

| Domain | Authority | OMES may do | OMES must not do |
| --- | --- | --- | --- |
| Agent identity, profile, reasoning, delegation, sessions, tools, MCP and provider/model selection | Hermes Agent | Consume released supported status/configuration interfaces; verify deployment posture | Persist or route prompts, provider API keys, model choices or tool calls; read Hermes private databases |
| Inference endpoint/model weights/serving behavior | The serving operator or external provider | Read-only, authorized host/service observations and OMES-owned service lifecycle **if separately implemented** | Claim model semantic correctness; install a serving stack without an approved adapter |
| Host OS, systemd and OMES-owned containers | OMES for its operations; OS/container engine for observed execution | Preflight, plan, backup, apply, verify, reconcile, health, recover/uninstall OMES-owned resources | Auto-escalate; mutate or delete unowned resources; expose privileged listeners |
| Kubernetes/OpenShift or Cloud AI provider | External platform/provider | Later, source-attributed observation or approved allowlisted adapter only | Claim cluster/provider authoritative state; automatically enable Kubernetes |
| Data security/egress policy evidence | Existing OMES AI-egress evaluator and responsible data controllers | Enforce host-side restrictions and record sanitized evidence | Let the model authorize data transfer or duplicate policy evaluators |
| Governance, tenants, approvals, Mission Control presentation | AWCMS / approved upstream records | Publish already-scoped, sanitized evidence/contracts | Introduce a second UI, authorization authority or operational source of truth |

### Conceptual relationships (not an installed topology)

```text
    Users via Hermes-supported channels             Authorized AWCMS operator
                      |                                        |
                      v                                        v
             Hermes Agent (upstream)                  Existing Control Center
         reasoning / sessions / tools                  approvals / safe jobs / UI
            |             |                                     |
            |             +----------------------+              |
            |       model/provider routing      |     allowlisted host operations
            v                                     v             v
     Local/remote model-serving              existing OMES host lifecycle/evidence
     endpoint (operator authority)           preflight / verify / audit / recovery
            |
     Ollama (existing host evidence)
     Other OpenAI-compatible endpoint (read-only evidence only: omes health inference-endpoint, #292)
     vLLM (DEFERRED #289)
     Kubernetes/OpenShift placement (DEFERRED #290, platform authority)
```

**Hermes-native tool execution is not universally mediated by OMES.** Both direct Hermes channel access and upstream-native tool execution remain possible. An OMES host control job is **always** mediated by OMES policy/allowlists; neither diagram nor downstream UI should claim a universal interception boundary.

## 2. Verified baseline versus proposed capabilities

| Concern | Evidence / status | Reuse or next action |
| --- | --- | --- |
| Hermes runtime and deployment | Implemented: #85, #174, [RuntimeDeployment v2 schema](../contracts/agent/v2/runtime-deployment.schema.json) | Keep `runtime.kind: hermes`; do not encode inference engines as agent runtimes |
| Native/systemd/rootless Compose placement | Implemented: #87, #96; existing schema has `native`, `systemd`, `compose` | Do not add Kubernetes to production enum |
| Optional Coolify adapter | Implemented in OMES contracts/adapters: #97 | No second PaaS/scheduler |
| Ollama health evidence | Implemented: #71; [Ollama health implementation](../lib/omes/py/health/ollama.py) | Retain CLI and JSON compatibility; synthetic checks only |
| Hermes-native source-attributed health | Implemented: #79, #178, ADR-0022; [health data model](../lib/omes/py/health/model.py) | Reuse source, authority, prove/do-not-prove semantics |
| Local-only Restricted posture, egress, provenance and privacy | Implemented controls: #214–#218, #235–#237; [AI data policy](ai-data-privacy-and-model-security.md) | Do not duplicate classification, provider assurance or egress engine |
| Generic, non-mutating inference endpoint evidence | Phase 1 implemented: #292, `omes health inference-endpoint` ([implementation](../lib/omes/py/health/inference_endpoint.py), section 3.1). Opt-in active synthetic probe: implemented by #354 (`--active-probe`, section 3.2); opt-in tool-call and streaming probes and `--credential-ref` credentialed endpoints: implemented by #354 (section 3.2); per-model or operator-supplied fixtures: **Not implemented yet (tracked in #354)** | Extends the existing health layer model additively (no new contract or authority); stays read-only and metadata-only |
| vLLM hosting/deployment and benchmark | **Not implemented yet (tracked in #289)**; **DEFERRED** | Explicit user/maintainer go decision and evidence gates |
| Kubernetes/OpenShift backend / KServe | **Not implemented yet (tracked in #290)**; **DEFERRED** | Comparative ADR, compatibility/security/cost proof and explicit go decision |
| Cross-plane correlation/Mission Control additions | Existing ownership: #263–#277, several PRs open | Reuse the authoritative correlation/source projection; no duplicate telemetry store, event broker or UI |

The phrase *implemented* above refers to the named OMES baseline components on `main`; it does **not** mean vLLM, Kubernetes, generic endpoint discovery, or related hardware support has been tested.

## 3. Neutral observation contract: design and phase-1 implementation

[#292](https://github.com/ahliweb/omes/issues/292) adds additive read-only evidence using the existing `lib/omes/py/health/model.py` layer (section 3.1). It introduces no distinct `inference-runtime` authority, no state store and no model-router selector. The following fields are the conceptual design; they are **not a published schema**, and section 3.1 states exactly which are realized:

| Evidence field | Semantics / default failure handling |
| --- | --- |
| `subject_ref`, `source_authority`, `observed_at`, `freshness` | Stable opaque scoped identity, provenance and temporal bounds; absent/stale -> `unknown` |
| `service_reachable`, `model_available` | Distinguish TCP/TLS success from valid API and configured model; never equate HTTP 200 to model readiness |
| `capability_results` | Per capability: `supported`, `unsupported`, `not_evaluated` based on safe evidence; model/template-sensitive |
| `health_status`, `proves`, `remediation` | Existing `pass`, `fail`, `not_applicable` plus explicit unknown mapping; accurately identify what a check does **not** prove |
| `endpoint_exposure`, `egress_policy_ref`, `artifact_provenance_ref` | Source-attributed references to existing network, AI privacy and provenance checks; do not copy sensitive payloads |
| `desired`, `observed`, `correlation_id`, `evidence_ref` | Only for OMES-owned host operations using current job/state/reconciliation contracts; unknown != success |

**Read-only probing rule:** default to metadata that requires no prompt and is obtainable through an existing supported and explicitly configured trusted endpoint. No active tool/chat request by default; synthetic fixtures only with an explicit opt-in. Use allowlisted URL schemes, local/private trust decisions, pinned expected destinations, DNS/redirect/IPv4/IPv6/SSRF protections, valid TLS certificates, bounded body sizes/timeouts, and no secrets in arguments, telemetry, state or output. If safe discovery or verification is unavailable, fail closed as `unknown` / `unsupported`, not guessed `healthy`.

### 3.1 Phase 1 as implemented (issue #292)

`omes health inference-endpoint` ([docs/cli.md §4.13](cli.md#413-omes-health-layered-healthreadiness-checks); controls in [security §8.9](security.md#89-inference-endpoint-observation-controls-issue-292); threats AI-09 to AI-16 in [threat-model §5.x](threat-model.md#5x-ai-model-and-data-egress-threat-delta-issue-213)) realizes the read-only rule above for an operator-configured, non-secret endpoint reference (`OMES_INFERENCE_ENDPOINT` or `--endpoint`). It extends the health model additively (`unknown` status, optional `reason`/`checked_at`) instead of adding a versioned contract: the existing structures can carry every field below, whereas a new schema would add a second evidence shape for the Control Center to track. The result is therefore a CLI evidence shape, not a published Control Center contract.

| Conceptual field | Phase-1 realization |
| --- | --- |
| `subject_ref`, `source_authority` | `endpoint` (redacted display form, `[REDACTED]` when rejected); per-layer `authority` (`omes-host` for OMES's own policy/clock evaluation, `external-provider` for what the endpoint reports) and `source` |
| `observed_at`, `freshness` | `checked_at`; `freshness.{state, max_age_seconds, expires_at}`; layer `freshness` (endpoint `Date` skew); `revalidate()` for stale/future/unparseable records |
| `service_reachable` | layers `network` (TCP to a vetted address) and `tls` (verified session, `https` only) |
| `model_available` | layer `api` (valid `GET /v1/models` list, never HTTP 200 alone) and layer `model` (configured id advertised, exact match) |
| `capability_results` | layer `active_probe`: `not_applicable` (`active_probe_not_run`) and no prompt sent by default; with the explicit `--active-probe` flag (issue [#354](https://github.com/ahliweb/omes/issues/354), section 3.2) one fixed synthetic chat request yields `pass|fail|unknown`; with the additional opt-in `--probe-tool-call` / `--probe-stream` flags (valid only with `--active-probe`, section 3.2) the extra layers `active_probe_tool_call` and `active_probe_stream` report one fixed tool-call and one fixed streaming fixture, present only when requested |
| `health_status`, `proves`, `remediation` | `status` (`pass`/`fail`/`not_applicable`/`unknown`), `proves` (what a pass does and does not establish), fixed redacted `remediation` |
| `endpoint_exposure` | layer `policy` (loopback/private scope; public, link-local, metadata, multicast and reserved addresses refused before any request); the host-wide listener audit stays with `omes audit exposure` |
| `egress_policy_ref`, `artifact_provenance_ref` | not copied: use `omes health ai-privacy` and `omes audit provenance --verify-artifacts` |
| `desired`, `observed`, `correlation_id`, `evidence_ref` | not applicable: nothing is mutated, so there is no OMES-owned operation to reconcile |

The only request is one `GET <prefix>/v1/models`; server-specific `/health`, `/version` and `/metrics` paths are intentionally excluded (not part of the OpenAI-compatible contract, extra surface). An endpoint that needs authentication yields `unknown` (`auth_required`); OMES never sends or reads a token, so authenticated endpoints remain covered by Hermes provider readiness.

For vLLM, upstream documentation specifically warns that `--api-key` does **not** protect every HTTP endpoint; it must not be treated as a sufficient perimeter control. See the [vLLM OpenAI-compatible API security notes](https://docs.vllm.ai/en/latest/serving/online_serving/openai_compatible_server/). This is a **future security requirement**, not permission to install vLLM.

### 3.2 Opt-in active synthetic probe (issue #354)

`omes health inference-endpoint --active-probe` adds the one thing the metadata `GET` cannot show: that the advertised model returns a completion at all. It is off by default and **only** the flag enables it (no environment variable). It is a bounded fixture check, not a benchmark or a quality evaluation.

| Property | Behavior |
| --- | --- |
| Trigger | Explicit `--active-probe`; otherwise `active_probe` is `not_applicable` (`active_probe_not_run`) and `limits.prompt_sent` is `false` |
| Ordering | Runs only if config, policy, network, api, model (and a not-`unknown` freshness) passed, so a refused destination or missing model never receives a prompt |
| Destination | Identical to the metadata `GET`: vetted loopback/private address, pinned connection with the original name as `Host`/SNI, no redirects, TLS verified, bounded deadline; metadata, link-local and public addresses are refused before any request |
| Request | One `POST <prefix>/v1/chat/completions`: constant message, validated model id, `max_tokens` 8, `temperature` 0, `stream` false, no tools; no user-supplied prompt or URL |
| Credentials | None are sent unless the operator also passes `--credential-ref` (below). Without it, authenticated endpoints answer 401/403 (`unknown`/`auth_required`) |
| Output | Only a bounded completion character count and an allowlisted `finish_reason`; the prompt and completion are never logged, persisted or printed |
| Interpretation | **Model-dependent.** `pass` (HTTP 200, non-empty `choices[0].message.content`) proves only that this fixture produced a well-formed completion at that moment. HTTP 200 alone proves nothing; timeout, 401/403, 3xx, 404/405/501, 5xx, malformed/oversized/content-encoded bodies and an empty completion are never `pass`. A requested probe must pass for `ready` |

**Opt-in capability probes (`--probe-tool-call`, `--probe-stream`).** Two further flags, valid only together with `--active-probe` (otherwise exit 2; no environment variable), add the layers `active_probe_tool_call` and `active_probe_stream`. They are separate flags so that `--active-probe` keeps its meaning and an endpoint that legitimately lacks tools or streaming is not failed unless the operator asks. The layers exist in the output only when requested, so existing output shapes are unchanged. Each requested layer must `pass` for `ready`.

| Property | Tool call (`--probe-tool-call`) | Streaming (`--probe-stream`) |
| --- | --- | --- |
| Ordering | After config, policy, network, api, model, freshness and the plain `active_probe` all passed; otherwise `skipped_prior_failure` and nothing is sent | Same |
| Transport | Identical to section 3.2 above: vetted address, pinned connection, no redirects, verified TLS, per-request deadline, 64 KiB cap, no credential header unless `--credential-ref` is passed | Same; `Accept: text/event-stream`; an endless or slow-drip stream ends as `response_too_large` or `timeout`; at most 256 events |
| Fixture | Constant message and one fixed harmless tool `omes_probe_echo` (one string argument restricted to `ok`; nothing is executed), `tool_choice` `auto`, `max_tokens` 64, no stream, no user data | Constant message, `max_tokens` 8, `stream` true, no tools, no user data |
| Pass | HTTP 200 and `tool_calls` is a bounded non-empty list whose every call has `type` `function`, a non-empty `id`, exactly that name and `arguments` equal to `{"value": "ok"}` | HTTP 200, `text/event-stream`, only well-formed `data:` OpenAI-style chunks with at least some text, ending with `data: [DONE]` |
| Never pass | text-only reply (`tool_call_missing`), other tool (`tool_call_wrong_name`), bad shape or arguments (`tool_call_invalid`), plus malformed, oversized, encoded, empty, timeout, 401/403, 3xx, 4xx/5xx | non-SSE body (`stream_not_sse`), `stream_malformed`, `stream_empty`, `stream_truncated`, `stream_too_long`, `empty_completion`, plus oversized, encoded, timeout, 401/403, 3xx, 4xx/5xx |
| Output | Call count and allowlisted `finish_reason` only; tool arguments, prompt and text are never logged or printed | Chunk count, character count and allowlisted `finish_reason` only; streamed text and prompt are never logged or printed |
| Interpretation | **Model-dependent.** Proves only this one fixture at that moment; not other tools, argument quality, parallel or multi-turn use, or correctness | **Model-dependent.** Proves only this one fixture streamed well-formed chunks; not long or sustained streams, backpressure, quality or correctness |

**Credentialed endpoints (`--credential-ref`).** Owner decision recorded on #354 (2026-12-08): a credentialed endpoint is referenced by a `secret_reference`, never by the secret. `--credential-ref file:<absolute path>` names an operator-owned regular file with no group/other bits (`0600`/`0400`, owner = effective uid); `--credential-ref systemd:<name>` names a file under `$CREDENTIALS_DIRECTORY` (systemd `LoadCredential=`). It is valid only with `--active-probe`, is flag-only (no environment variable carries or enables a credential), and is read only after the destination policy passed and immediately before the first request. The token is sent only as `Authorization: Bearer` on the same pinned, no-redirect, verified-TLS connection to the vetted address (the model-list `GET` and the probe POSTs of that run; never over plain `http` to a non-loopback address), and is never logged, persisted or echoed: the output reports only the reference kind, a `used`/`refused`/`not_used` status and a reason code. Any refusal (missing, symlink, not regular, wrong mode or owner, empty, over 4 KiB, malformed token, unset or traversing systemd reference) sends no request at all. The full flag, JSON and reason-code reference is in [docs/cli.md](cli.md); the threat rows are AI-11 and AI-15 in [docs/threat-model.md](threat-model.md). Hermes still owns provider and model routing and its own credentials; this command only attaches a token to the endpoint the operator named.

Per-model or operator-supplied fixtures are not provided: declined by the owner on [#354](https://github.com/ahliweb/omes/issues/354) (2026-12-09), because an operator-supplied prompt would break the fixed, non-sensitive fixture rule; a later need opens a new issue. It does not select a model, route requests or add vLLM (#289) or Kubernetes (#290); Hermes stays authoritative for provider routing.

## 4. Host service lifecycle principle (when individually authorized)

OMES-owned resources would follow:

```text
DETECT -> PREFLIGHT -> VALIDATE -> PLAN/DIFF -> BACKUP
       -> APPLY -> VERIFY -> RECORD -> HEALTH CHECK
Failure: CLASSIFY -> PRESERVE EVIDENCE -> SAFE ROLLBACK
       -> VERIFY ROLLBACK -> REPORT EXACT STATE
```

Key constraints:

1. Unsupported OS/backend/model-serving *adapter* must fail before mutation. The agent runtime remains Hermes; serving engines must never be inserted into `runtime.kind`.
2. Only explicit, allowlisted, scoped, idempotent operations may mutate **OMES-owned** resources. Keep root/user scope separate; never auto-`sudo` or execute untrusted downloaded scripts.
3. Host service deployment must verify artifact provenance and version, resource/port prerequisites, restricted-data posture, resource ownership, and roll-forward/rollback boundaries before apply.
4. The caller's model/provider routing settings stay with Hermes. OMES must not rewrite a Hermes profile to choose vLLM.
5. Provider acknowledgement, HTTP `202`, process status or exit code is **not** proof of a healthy model. Reconcile observed service, model/capability evidence, provenance and security posture, marking missing evidence unknown.
6. Undo only owned resources and always verify post-rollback state. Unsupported hardware/runtime is a non-mutating `BLOCKED` outcome.

No service deployment, Kubernetes manifest or endpoint enrollment is specified by this document; the only command it describes is the read-only `omes health inference-endpoint` observation (section 3.1), which never installs, configures or starts anything.

## 5. Five practical deployment cases

| Use case | Status / present approach | Required evidence before enabling new work |
| --- | --- | --- |
| A. Single Ubuntu/Mint developer, Ollama | Existing Ollama host checks (#71) + Hermes provider/runtime separation (#79). Model choice remains Hermes-owned | Model/capability-specific synthetic check; local exposure, RAM/VRAM and privacy posture |
| B. Private compatible endpoint operated outside OMES | Hermes config may reference a supported endpoint; OMES provides read-only observation via `omes health inference-endpoint` (#292, section 3.1); the opt-in active capability probe and credentialed endpoints (`--credential-ref`) are implemented by #354 (section 3.2) | Valid released Hermes API compatibility and safe observation source, trust roots and endpoint ownership |
| C. Multi-user shared inference service | External operator owns inference; no OMES-managed serving adapter is assumed | Benchmark latency/TTFT/p95, throughput, isolation/quotas, failure modes and SLO |
| D. Cloud model with local restricted-data plane | Existing classification/egress rules and provider assurance may apply; do not send `RESTRICTED` records to cloud | Sanitization/aggregate re-identification analysis, egress policy decision, provider assurance evidence |
| E. vLLM server or Kubernetes/OpenShift GPU cluster | **Both deferred:** Not implemented yet (tracked in #289); Not implemented yet (tracked in #290) | Explicit go decision, measured workload need, separate threat/ADR review, hardware/licensing and disposable integration tests |

## 6. Future admission criteria; never implicit activation

Before #289 or #290 may proceed, record: (i) an explicit operator/maintainer authorization on the relevant issue; (ii) a comparative workload and TCO study against Ollama/systemd/rootless Compose and current optional Coolify; (iii) a threat model for endpoint auth, unrestricted routes, SSRF, tenancy, secrets, model supply chain, prompt/tool data, GPU exhaustion, backup/log exposure and rollback; (iv) a pinned tested Hermes release/model/API feature matrix; (v) test evidence (static/security -> unit -> safe fixtures -> disposable host/container -> GPU host or cluster where claims require it); (vi) a reviewed ADR if crossing an existing trust/deployment boundary.

For vLLM benchmark *only after authorization*: compare the same or comparable model weights/quantization, tokenizer/chat templates and prompt workloads; measure TTFT, output tokens/s, error rate, p95/p99, concurrency scaling, tool-calling accuracy, GPU memory, power and total cost per successful result. Never assert vLLM is more intelligent than Ollama solely because of serving throughput.

For Kubernetes *only after authorization*: require multi-node HA/GPU scheduling need, supported cluster versions, least-privileged service account/RBAC, tenant namespaces, device plugins, admission/resource quotas, NetworkPolicy enforcement, verified TLS/secrets, workload recovery, and non-destructive uninstall of owned resources.

### Applicable control references

Use [OMES security](security.md) and [threat model](threat-model.md) for mandatory controls. Relevant standards for mapping, not certification claims: ISO/IEC 27001, 27002, 27005, 27017, 27018, 27034, 27701, 20000-1, 15408, 42001, 23894, ISO 22301, NIST AI RMF, and applicable Indonesian UU 27/2022 (personal data protection), PP 71/2019 (electronic systems), plus health-sector regulations when patient data is involved.

### Related work and sequencing

1. **Now:** document and review this neutral boundary via #291 (no changes to existing runtime schemas/enums).
2. **Phase 1 (implemented):** secure, generic, read-only inference endpoint observation in #292 as a *separate* issue, branch and PR on top of the #291 review. The opt-in active synthetic probe is implemented separately by [#354](https://github.com/ahliweb/omes/issues/354) (section 3.2).
3. **Not now:** keep #289 vLLM and #290 Kubernetes/OpenShift OPEN with **DEFERRED — DO NOT IMPLEMENT** until explicitly unblocked.
4. Existing #269/#272/#276/#277 and #263/#264/PR #268 own cross-plane trace, isolation and Mission Control; extend existing sources only after their coupled work merges.

Reference implementations and docs:
- [Red Hat AgentOps demo source](https://github.com/red-hat-ai-dev/agent-ops-series) (not an OMES runtime).
- [Ollama API compatibility](https://docs.ollama.com/api/openai-compatibility).
- [vLLM OpenAI-compatible serving](https://docs.vllm.ai/en/latest/serving/online_serving/openai_compatible_server/).
- [Kubernetes GPU device plugins](https://kubernetes.io/docs/concepts/extend-kubernetes/compute-storage-net/device-plugins/).
