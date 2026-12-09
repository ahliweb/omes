# shellcheck shell=bash
# omes-help: layered health checks for Ollama, the Hermes agent/gateway, read-only inference endpoint evidence and an optional browser worker (issues #71, #79, #292, #298)
#
# lib/omes/cmd/health.sh - `omes health [agent|gateway|ollama|versions|ai-privacy|agent-runtime|inference-endpoint|acp|budget|resources|browser-worker]` dispatcher.
#
# Sourced by bin/omes's extension-command mechanism (lib/omes/cmd/README.md)
# after every lib/omes/*.sh library and with global flags already parsed.
# Read-only: this command never mutates host state and honors --dry-run
# trivially (there is nothing to dry-run for a health probe).

# shellcheck source=../runtime.sh
source "${OMES_ROOT}/lib/omes/runtime.sh"

# _health_py_script <name>
# Prints the path to a lib/omes/py/health/<name> entry point.
_health_py_script() {
  printf '%s/lib/omes/py/health/%s\n' "$OMES_ROOT" "$1"
}

# _health_usage
_health_usage() {
  cat <<'EOF'
Usage: omes health [agent|gateway|ollama|versions|ai-privacy|agent-runtime|inference-endpoint|acp|budget|resources|browser-worker] [options]

Targets:
  agent     (default) Layered host/runtime/gateway/provider/channel
            readiness model for the Hermes deployment (issue #79).
  gateway   Same model, scoped to the gateway/provider/channel layers
            (skips host/runtime).
            Options for agent|gateway: --json  --mode <user|system>
  ollama    Layered service/model/capability health checks for the
            optional Ollama local AI runtime (issue #71).
            Options: --json  --profile <name>  --model <id>
  versions  Runtime version/compatibility evidence: OMES, OS/arch/kernel,
            Hermes, gateway mode, python3, node, browser, ffmpeg, docker
            (client only), Ollama, and non-secret Hermes config keys
            (issue #83; see docs/compatibility-evidence.md). Options: --json
  ai-privacy  Read-only AI privacy posture/egress evidence: policy
            version, effective provider destination class
            (local/private/cloud/unknown), local endpoint network
            classification, cloud-fallback/network-isolation state,
            PASS/FAIL/WARN/BLOCKED with stable reason codes, the #215
            local-only posture source when available (issue #216), and the
            #236 model/runtime artifact provenance/integrity summary
            (declared/verified counts, checksum status, last verification
            time - never re-hashed on this call; see 'omes audit
            provenance --verify-artifacts' and
            docs/ai-data-privacy-and-model-security.md section 11). NEVER
            prints prompt text, response text, or credential values.
            Options: --json  --persist
            --persist is opt-in (issue #234): re-validates the evidence
            object against contracts/ai-egress/v1/privacy-posture-evidence.schema.json
            (refusing to write anything that fails - fail closed) and
            writes it to <state-dir>/ai-privacy-evidence/ (mode 0700/0600).
            Default behavior is unchanged: nothing is persisted without
            this flag.
  agent-runtime  Read-only report of the CONFIGURED Hermes delegation limits
            (max_concurrent_children, max_spawn_depth, max_iterations,
            child_timeout_seconds, subagent_auto_approve, delegation
            model/provider pin) read through `hermes config get <key>
            --json`, with findings and an ok|warn|unknown status (issue
            #270, ADR-0032 rule 2). Reports configured values only:
            environment overrides are not observed. OMES reports posture;
            Hermes owns delegation and OMES never routes models.
            Options: --json  --profile-home <path>
  ai-privacy prune  Retention/rotation for evidence persisted by
            --persist above (issue #234). Deletes records older than
            --max-age-days and/or beyond --max-count, confined to the
            OMES-owned <state-dir>/ai-privacy-evidence/ directory and only
            ever touching files matching this module's own naming
            pattern - never a symlink, never anything else in that
            directory. Idempotent; supports --dry-run.
            Options: --json  --dry-run  --max-age-days <N>  --max-count <N>
  inference-endpoint  Read-only, provider-neutral evidence for an
            already-configured local/private OpenAI-compatible inference
            endpoint (issue #292; complements, never replaces, 'ollama'
            and Hermes provider readiness). One metadata GET /v1/models
            only: no prompt, no credentials, no redirects followed, public/
            link-local/metadata destinations refused before any request,
            TLS always verified. Status pass|fail|not_applicable|unknown;
            never ready on timeout, 401/403, bad response, missing model
            or absent evidence. It never configures Hermes' provider.
            Options: --json  --endpoint <url>  --model <id>
            --scope <loopback|private>  --ca-file <path>  --active-probe
            [--probe-tool-call] [--probe-stream]
            [--credential-ref file:<abs path>|systemd:<name>]
            --active-probe (issue #354; off by default; flag only, no env
            var) sends ONE fixed, non-sensitive chat request (max_tokens 8,
            no credentials) through the same vetted path; a pass proves
            only that fixture, not general model capability.
            --probe-tool-call / --probe-stream (issue #354; only valid with
            --active-probe) add one fixed harmless tool-call request and one
            fixed stream:true request, as extra layers
            active_probe_tool_call / active_probe_stream.
            --credential-ref (issue #354; only valid with --active-probe; flag
            only, no env var) names a secret_reference, never the secret: an
            operator-owned 0600/0400 regular file (file:<absolute path>) or a
            file under $CREDENTIALS_DIRECTORY (systemd:<name>, systemd
            LoadCredential). The token is read at probe time, sent only as
            Authorization: Bearer to the vetted destination, and never
            printed; --json reports only the reference kind and a
            used|refused status with a reason code.
            (see docs/cli.md and docs/ai-inference-serving-architecture.md)
  acp       Read-only report of the CONFIGURED tool surface of Hermes'
            inbound ACP server (`hermes acp`): platform_toolsets.acp and
            agent.disabled_toolsets read through `hermes config get <key>
            --json`, plus a `hermes acp --version` installability hint
            (never evidence of exposure). Warns when the ACP tool surface
            includes terminal or code execution. Whether an ACP session is
            live or exposed through a bridge is not observable and is
            reported as unknown (issue #273, ADR-0032 rule 6). OMES is not
            an ACP server, client or proxy.
            Options: --json  --profile-home <path>
  budget    Read-only report of the CONFIGURED Hermes run-budget limits:
            agent.max_turns, agent.run_budget_seconds (null means
            unlimited and warns) and the per-turn agent.loop_caps.*
            values, read through `hermes config get <key> --json`.
            Token usage, spend and cost are not observable through any
            supported interface and are always reported as unknown,
            never zero. Host cgroup limits (MemoryMax, CPUQuota, TasksMax of the
            hermes-gateway unit) are read from `systemctl [--user] show`
            and labelled systemctl_runtime_property: unit properties, not
            proof of the kernel's effective limit. infinity is unlimited,
            an unreadable value is unknown, a missing unit is
            not_applicable; none of them changes the status or exit code.
            Budget policy belongs to AWCMS, enforcement to Hermes and
            infrastructure; OMES enforces no spend ceiling and never
            meters model calls (issue #275, ADR-0032 rule 8).
            Options: --json  --profile-home <path>
  resources Read-only, bounded host capacity snapshot (issue #404; the
            `health_resources` control-job operation): CPU cores, utilisation
            and load average; memory and swap; disk space and inodes per
            real mounted filesystem; cumulative network counters per
            interface; CPU/memory/restarts/uptime of running Docker
            containers and of the hermes-gateway unit where readable; the
            observation time, host alias (OMES_HOST_ALIAS, strict shape) and
            OMES version. A value that cannot be read is the string
            "unavailable", never 0. Writes nothing: --previous <file>
            supplies an earlier snapshot to compute a delta (otherwise the
            delta is unavailable). Output validates against
            contracts/control-center/v1/health-resources.snapshot.schema.json.
            Works without root. See docs/cli.md section 4.13.
            Options: --json  --previous <snapshot.json>
  browser-worker  Read-only host-readiness evidence for an OPTIONAL,
            separately installed browser worker (issue #298): state
            (ready|degraded|blocked|unsupported|unknown) with stable reason
            codes, browser runtime version label, CDP/MCP/Ollama listener
            binding, model readiness (reuses the 'ollama' check above),
            resource floors, orphan sessions/leftover profiles, and
            heartbeat freshness. Metadata only - never a cookie, profile
            content, URL, prompt or credential - and it never launches a
            browser. As root it refuses (BROWSER_BINARY_UNSAFE) a browser
            binary that is not root-owned or is group/world-writable rather
            than executing it. --json prints exactly the document that validates
            against contracts/browser-transfer/v1/browser-worker-readiness.schema.json.
            Per-job isolation evidence is Not implemented yet (tracked in
            #298, depends on #276), so the state is never 'ready' today.
            Options: --json  --worker-id <id>  --capability-profile
            <deterministic|ai_assisted>  --model <id>  --browser-sha256 <64 hex>
            (optional pin; the binary is hashed only when a pin is given).
            See docs/browser-worker-readiness.md.

Environment (see docs/configuration.md, docs/ollama.md, docs/hermes-integration.md):
  OMES_HEALTH_TIMEOUT           per-probe timeout in seconds (default 10)
  OMES_GATEWAY_MODE             agent|gateway target's systemd scope: user (default) or system
  OMES_HERMES_GATEWAY_HEALTH_URL       optional loopback-only gateway API health endpoint
  OMES_HERMES_GATEWAY_HEALTH_TOKEN_FILE  file path (never a value) holding its bearer token
  OMES_HEALTH_DISK_MIN_MB / OMES_HEALTH_MEM_MIN_MB  host-layer thresholds (default 512 / 256)
  OMES_HOST_ALIAS               resources: non-secret host alias echoed in the snapshot (^[A-Za-z0-9][A-Za-z0-9_.:-]{0,62}$; unset => unavailable)
  OLLAMA_HOST                   endpoint (default 127.0.0.1:11434)
  OMES_OLLAMA_MODEL             model id to check (or --model)
  OMES_OLLAMA_PROFILE           capability profile: text|structured|tools|embeddings|vision|full
  OMES_OLLAMA_PROFILE_FILE      path to a JSON profile file (overrides OMES_OLLAMA_PROFILE)
  OMES_OLLAMA_ALLOW_REMOTE=1    explicitly accept a non-loopback endpoint
  OMES_OLLAMA_EXPECT_PLACEMENT  expected runtime placement: gpu|cpu|any (default any)
  OMES_OLLAMA_LOAD_TIMEOUT      bounded model-load timeout in seconds (default 30)
  OMES_AI_PRIVACY_EXPECTED_POSTURE  override for ai.privacy.expected_posture state
                                 (restricted_local_only|unrestricted|unknown)
  OMES_AI_MODEL_ARTIFACTS       override JSON array for ai.model_artifacts.declared state
                                 (see 'omes audit provenance --verify-artifacts', issue #236)
  OMES_AI_PRIVACY_EVIDENCE_MAX_AGE_DAYS   'ai-privacy prune' default max age in days (default 90)
  OMES_AI_PRIVACY_EVIDENCE_MAX_COUNT      'ai-privacy prune' default max record count (default 500)
  OMES_INFERENCE_ENDPOINT       inference-endpoint: non-secret base URL, e.g. http://127.0.0.1:8000
                                 (no userinfo/query; unset => not_applicable, never guessed)
  OMES_INFERENCE_MODEL          inference-endpoint: model id that must be advertised (or --model)
  OMES_INFERENCE_ENDPOINT_SCOPE inference-endpoint: loopback | private (default private)
  OMES_INFERENCE_CA_FILE        inference-endpoint: path to a PEM CA bundle for a private https CA
  OMES_JOBS_TENANT_ID / OMES_JOBS_SERVER_ID / OMES_BROWSER_WORKER_ID
                                 browser-worker identity (all three required; none is ever invented)
  OMES_BROWSER_WORKER_*          browser-worker declarations and thresholds (docs/configuration.md section 15a)

Exit codes: agent/gateway: 0 ready, 7 not ready. ollama: 0 ready, 7 not ready, 4 service missing.
            ai-privacy: 0 status is PASS/WARN, 7 status is FAIL/BLOCKED.
            ai-privacy prune: 0 ok, 1 a delete failed, 2 usage error (including an
            invalid/out-of-range --max-age-days/--max-count).
            agent-runtime: 0 status is ok/warn, 7 status is unknown.
            inference-endpoint: 0 status is pass, 7 anything else (fail, unknown or
            not_applicable - see the JSON status), 2 usage error.
            acp: 0 status is ok/warn, 7 status is unknown, 2 usage error.
            budget: 0 status is ok/warn, 7 status is unknown, 2 usage error.
            resources: 0 collection is complete/partial, 7 collection is unavailable (CPU and memory unreadable), 2 usage error.
            browser-worker: 0 ready, 7 any other state, 4 not configured (no tenant/server/worker
            id: nothing is printed to stdout), 2 usage/invalid configuration value.
EOF
}

# _health_host_facts_json
# Prints a small JSON object with the host facts hermes.py's host layer
# needs (systemd presence, free disk, total memory) - computed from
# lib/omes/detect.sh, which this command already has sourced (it is
# loaded by bin/omes before any extension command runs), so the Python
# layer does not re-implement host detection (ADR-0012: Python for
# workflow-engine logic, bash/existing libs for host facts).
_health_host_facts_json() {
  local systemd_present="false"
  command -v systemctl >/dev/null 2>&1 && systemd_present="true"
  local disk_mb mem_mb
  disk_mb="$(detect_disk_free_mb "${HOME:-/}" 2>/dev/null || printf '0')"
  mem_mb="$(detect_mem_mb 2>/dev/null || printf '0')"
  json_obj \
    "$(json_kv systemd_present "$systemd_present" --raw)" \
    "$(json_kv disk_free_mb "$disk_mb" --raw)" \
    "$(json_kv mem_mb "$mem_mb" --raw)"
}

# _health_print_hermes_human <json>
# Prints a short human-readable summary of <json> (the agent/gateway
# health checker's output), including each layer's "proves"/remediation
# text so `omes health agent` is self-explanatory without --json. Takes
# the JSON as an argument (via an env var, not argv) rather than stdin -
# see _health_print_ollama_human's comment for why a heredoc script
# cannot also read the value from its own stdin.
_health_print_hermes_human() {
  OMES_HEALTH_JSON="$1" python3 -c '
import json
import os

try:
    d = json.loads(os.environ["OMES_HEALTH_JSON"])
except ValueError:
    print("[omes] health: the checker did not return valid JSON")
    raise SystemExit(0)

print("[omes] health: ready=%s connected=%s" % (d.get("ready"), d.get("connected")))
for name, layer in d.get("layers", {}).items():
    print("[omes]   %-10s %s" % (name + ":", layer.get("status", "unknown")))
    if layer.get("detail"):
        print("[omes]     detail: %s" % layer["detail"])
    if layer.get("status") == "fail" and layer.get("remediation"):
        print("[omes]     remediation: %s" % layer["remediation"])
'
}

# _health_run_hermes <target> [--json] [--mode <user|system>]
_health_run_hermes() {
  local target="$1"
  shift
  local want_json=0
  [[ "${OMES_JSON:-0}" == "1" ]] && want_json=1
  local mode="${OMES_GATEWAY_MODE:-user}"

  while [[ $# -gt 0 ]]; do
    case "$1" in
      --json)
        want_json=1
        shift
        ;;
      --mode)
        [[ $# -ge 2 ]] || omes_die "$OMES_EX_USAGE" "health ${target}: --mode requires a value"
        mode="$2"
        shift 2
        ;;
      -h | --help)
        _health_usage
        exit "$OMES_EX_OK"
        ;;
      *)
        omes_die "$OMES_EX_USAGE" "health ${target}: unknown argument: $1"
        ;;
    esac
  done

  case "$mode" in
    user | system) ;;
    *) omes_die "$OMES_EX_USAGE" "health ${target}: --mode must be 'user' or 'system' (got '${mode}')" ;;
  esac

  if ! command -v python3 >/dev/null 2>&1; then
    log_error "health ${target}: python3 not found (required for lib/omes/py/health/hermes.py)"
    exit "$OMES_EX_PREFLIGHT"
  fi

  local script
  script="$(_health_py_script hermes.py)"
  if [[ ! -r "$script" ]]; then
    log_error "health ${target}: ${script} not found"
    exit "$OMES_EX_PREFLIGHT"
  fi

  local hermes_home
  hermes_home="$(runtime_home hermes)"

  local output rc=0
  output="$(_health_host_facts_json | python3 "$script" --target "$target" --mode "$mode" --hermes-home "$hermes_home" 2>/dev/null)" || rc=$?

  if [[ -z "$output" ]]; then
    log_error "health ${target}: the health checker produced no output (exit ${rc})"
    exit "$OMES_EX_PREFLIGHT"
  fi

  if [[ "$want_json" -eq 1 ]]; then
    printf '%s\n' "$output"
  else
    _health_print_hermes_human "$output"
  fi

  exit "$rc"
}

# _health_print_ollama_human <json>
# Prints a short human-readable summary of <json> (the Ollama health
# checker's output). Never echoes prompts/outputs beyond what the
# checker itself already length-capped. Takes the JSON as an argument
# (via an env var, not argv, and not a heredoc) rather than reading it
# from stdin: a `python3 - <<'PY'` heredoc would consume the function's
# OWN stdin as the script source, leaving nothing for `sys.stdin` to
# read - passing the value explicitly avoids that trap entirely.
_health_print_ollama_human() {
  OMES_HEALTH_JSON="$1" python3 -c '
import json
import os

try:
    d = json.loads(os.environ["OMES_HEALTH_JSON"])
except ValueError:
    print("[omes] health ollama: the checker did not return valid JSON")
    raise SystemExit(0)

print(
    "[omes] health ollama: provider=%s profile=%s ready=%s"
    % (d.get("provider"), d.get("profile"), d.get("ready"))
)
svc = d.get("service", {})
print("[omes]   service:  %s" % svc.get("status", "unknown"))
model = d.get("model", {})
print("[omes]   model:    id=%s status=%s" % (model.get("id", ""), model.get("status", "unknown")))
caps = d.get("capabilities", {})
for name in ("chat", "structured_output", "tool_calling", "embeddings", "vision"):
    if name in caps:
        print("[omes]   capability:%-20s %s" % (name, caps[name]))
for chk in d.get("checks", []):
    if chk.get("status") not in ("pass", "not_applicable"):
        print("[omes]   WARN %s: %s" % (chk.get("name"), chk.get("detail")))
        if chk.get("remediation"):
            print("[omes]     remediation: %s" % chk["remediation"])
'
}

# _health_run_ollama [--json] [--profile <name>] [--model <id>]
_health_run_ollama() {
  local -a py_args=()
  local want_json=0
  [[ "${OMES_JSON:-0}" == "1" ]] && want_json=1

  while [[ $# -gt 0 ]]; do
    case "$1" in
      --json)
        want_json=1
        shift
        ;;
      --profile)
        [[ $# -ge 2 ]] || omes_die "$OMES_EX_USAGE" "health ollama: --profile requires a value"
        py_args+=(--profile "$2")
        shift 2
        ;;
      --model)
        [[ $# -ge 2 ]] || omes_die "$OMES_EX_USAGE" "health ollama: --model requires a value"
        py_args+=(--model "$2")
        shift 2
        ;;
      -h | --help)
        _health_usage
        exit "$OMES_EX_OK"
        ;;
      *)
        omes_die "$OMES_EX_USAGE" "health ollama: unknown argument: $1"
        ;;
    esac
  done

  if ! command -v python3 >/dev/null 2>&1; then
    log_error "health ollama: python3 not found (required for lib/omes/py/health/ollama.py)"
    exit "$OMES_EX_PREFLIGHT"
  fi

  local script
  script="$(_health_py_script ollama.py)"
  if [[ ! -r "$script" ]]; then
    log_error "health ollama: ${script} not found"
    exit "$OMES_EX_PREFLIGHT"
  fi

  local output rc=0
  output="$(python3 "$script" "${py_args[@]}" 2>/dev/null)" || rc=$?

  if [[ -z "$output" ]]; then
    log_error "health ollama: the Ollama health checker produced no output (exit ${rc})"
    exit "$OMES_EX_PREFLIGHT"
  fi

  if [[ "$want_json" -eq 1 ]]; then
    printf '%s\n' "$output"
  else
    _health_print_ollama_human "$output"
  fi

  exit "$rc"
}

# =============================================================================
# BEGIN omes health versions (issue #83) - see docs/compatibility-evidence.md
# =============================================================================
#
# `omes health versions` reports the same runtime/compatibility evidence
# lib/omes/versions.sh collects for modules/hermes/module.sh's
# module_doctor, as a standalone read-only report. This block is
# deliberately self-contained (its own usage text branch, its own
# runner) so it can be lifted out or extended without touching the
# agent/gateway/ollama targets above.

# shellcheck source=../versions.sh
source "${OMES_ROOT}/lib/omes/versions.sh"

# _health_print_versions_human <json>
# Prints a short human-readable summary of the versions.py evidence
# report, via the shared printer in lib/omes/versions.sh (also used by
# `omes status`'s evidence section so the two summaries never drift).
_health_print_versions_human() {
  versions_print_human_summary "$1" "health versions"
}

# _health_run_versions [--json]
_health_run_versions() {
  local want_json=0
  [[ "${OMES_JSON:-0}" == "1" ]] && want_json=1

  while [[ $# -gt 0 ]]; do
    case "$1" in
      --json)
        want_json=1
        shift
        ;;
      -h | --help)
        _health_usage
        exit "$OMES_EX_OK"
        ;;
      *)
        omes_die "$OMES_EX_USAGE" "health versions: unknown argument: $1"
        ;;
    esac
  done

  if ! command -v python3 >/dev/null 2>&1; then
    log_error "health versions: python3 not found (required for lib/omes/py/provenance/versions.py)"
    exit "$OMES_EX_PREFLIGHT"
  fi

  local output rc=0
  output="$(versions_collect_json 2>/dev/null)" || rc=$?

  if [[ -z "$output" ]]; then
    log_error "health versions: the evidence collector produced no output (exit ${rc})"
    exit "$OMES_EX_PREFLIGHT"
  fi

  if [[ "$want_json" -eq 1 ]]; then
    printf '%s\n' "$output"
  else
    _health_print_versions_human "$output"
  fi

  exit "$rc"
}
# =============================================================================
# END omes health versions (issue #83)
# =============================================================================

# =============================================================================
# BEGIN omes health ai-privacy (issue #216) - see
# docs/ai-data-privacy-and-model-security.md section 11
# =============================================================================
#
# `omes health ai-privacy` reports read-only AI privacy posture/egress
# evidence without ever reading prompt/response content, credentials, or
# internal Hermes databases. It reuses lib/omes/py/health/exposure.py's
# listener/firewall audit and lib/omes/py/provenance/versions.py's
# non-secret Hermes config-key allowlist rather than duplicating either,
# and hands the collected (bounded) observation to the pure evaluator in
# lib/omes/py/privacy/posture_evidence.py.
#
# This block is deliberately self-contained (own state-facts collector,
# own runner) so it can be extended or lifted out without touching the
# agent/gateway/ollama/versions targets above.

# _health_ai_privacy_state_facts_json
# Prints a small JSON object carrying OMES's OWN state (never a Hermes
# internal file) that lib/omes/py/health/ai_privacy.py needs: the
# operator-declared expected posture, and the #215 local-only-posture
# integration point (present only once #215 lands and writes these keys;
# absent today, which the evaluator treats as "unavailable", never as a
# healthy default - see posture_evidence.py's module docstring).
_health_ai_privacy_state_facts_json() {
  local expected_posture
  expected_posture="${OMES_AI_PRIVACY_EXPECTED_POSTURE:-}"
  if [[ -z "$expected_posture" ]]; then
    expected_posture="$(state_get "ai.privacy.expected_posture" 2>/dev/null || printf '')"
  fi

  local local_only_available="false"
  local local_only_status="unknown"
  if state_get "ai.local_only_posture.available" >/dev/null 2>&1; then
    local raw_available
    raw_available="$(state_get "ai.local_only_posture.available" 2>/dev/null || printf 'false')"
    [[ "$raw_available" == "true" ]] && local_only_available="true"
    local_only_status="$(state_get "ai.local_only_posture.status" 2>/dev/null || printf 'unknown')"
  fi

  local local_only_obj
  local_only_obj="$(json_obj \
    "$(json_kv available "$local_only_available" --raw)" \
    "$(json_kv status "$local_only_status")" \
    "$(json_kv source "local-only-posture-source:issue-215")")"

  json_obj \
    "$(json_kv expected_posture "${expected_posture:-unknown}")" \
    "$(json_kv local_only_posture_source "$local_only_obj" --raw)" \
    "$(json_kv model_artifact_provenance_source "$(_health_model_artifact_provenance_source_json)" --raw)"
}

# _health_model_artifact_provenance_source_json
# Issue #236 (threat AI-06): a cheap, hashing-free summary of every
# already-recorded `model-artifact:*` provenance record
# (lib/omes/py/provenance/artifacts.py's `summarize`, produced by `omes
# audit provenance --verify-artifacts` runs, never by this call itself).
# This function NEVER hashes artifact bytes - only stats/reads the small
# JSON records already on disk - so `omes health ai-privacy` stays cheap
# even when the declared artifacts are multi-gigabyte model files.
# Prints a fixed "unavailable" object (never fails, never blocks health)
# when python3 is missing or the summarizer errors.
_health_model_artifact_provenance_source_json() {
  if ! command -v python3 >/dev/null 2>&1; then
    json_obj \
      "$(json_kv available "false" --raw)" \
      "$(json_kv status "unknown")" \
      "$(json_kv reason "not_declared")" \
      "$(json_kv declared_count "0" --raw)" \
      "$(json_kv verified_count "0" --raw)" \
      "$(json_kv last_verified_at "null" --raw)"
    return 0
  fi

  local script state_dir output
  script="${OMES_ROOT}/lib/omes/py/provenance/artifacts.py"
  state_dir="$(omes_state_dir)"

  if [[ -r "$script" ]]; then
    output="$(python3 "$script" summarize --state-dir "$state_dir" 2>/dev/null)"
  fi

  if [[ -z "$output" ]]; then
    json_obj \
      "$(json_kv available "false" --raw)" \
      "$(json_kv status "unknown")" \
      "$(json_kv reason "not_declared")" \
      "$(json_kv declared_count "0" --raw)" \
      "$(json_kv verified_count "0" --raw)" \
      "$(json_kv last_verified_at "null" --raw)"
    return 0
  fi

  printf '%s\n' "$output"
}

# _health_print_ai_privacy_human <json>
# Prints a short human-readable summary, never echoing anything beyond the
# already-bounded fields the evidence JSON itself contains.
_health_print_ai_privacy_human() {
  OMES_HEALTH_JSON="$1" python3 -c '
import json
import os

try:
    d = json.loads(os.environ["OMES_HEALTH_JSON"])
except ValueError:
    print("[omes] health ai-privacy: the evidence collector did not return valid JSON")
    raise SystemExit(0)

print("[omes] health ai-privacy: status=%s destination_class=%s" % (d.get("status"), d.get("destination_class")))
print("[omes]   policy_version=%s classification_mode=%s" % (d.get("policy_version"), d.get("classification_mode")))
print("[omes]   local_endpoint=%s cloud_fallback=%s network_isolation=%s" % (
    d.get("local_endpoint_classification"), d.get("cloud_fallback_enabled"), d.get("network_isolation_active")
))
lop = d.get("local_only_posture", {})
print("[omes]   local_only_posture: available=%s status=%s" % (lop.get("available"), lop.get("status")))
map_ = d.get("model_artifact_provenance", {})
print("[omes]   model_artifact_provenance: available=%s status=%s reason=%s declared=%s verified=%s last_verified_at=%s" % (
    map_.get("available"), map_.get("status"), map_.get("reason"), map_.get("declared_count"), map_.get("verified_count"), map_.get("last_verified_at")
))
for code in d.get("reason_codes", []):
    print("[omes]   reason: %s" % code)
'
}

# _health_evidence_retention_py
# Issue #234: retention/rotation for AI-privacy evidence OMES itself
# persists - lib/omes/py/privacy/evidence_retention.py.
_health_evidence_retention_py() {
  printf '%s/lib/omes/py/privacy/evidence_retention.py\n' "$OMES_ROOT"
}

# _health_run_ai_privacy [--json] [--persist]
_health_run_ai_privacy() {
  if [[ "${1:-}" == "prune" ]]; then
    shift
    _health_run_ai_privacy_prune "$@"
    return $?
  fi

  local want_json=0 persist=0
  [[ "${OMES_JSON:-0}" == "1" ]] && want_json=1

  while [[ $# -gt 0 ]]; do
    case "$1" in
      --json)
        want_json=1
        shift
        ;;
      --persist)
        persist=1
        shift
        ;;
      -h | --help)
        _health_usage
        exit "$OMES_EX_OK"
        ;;
      *)
        omes_die "$OMES_EX_USAGE" "health ai-privacy: unknown argument: $1"
        ;;
    esac
  done

  if ! command -v python3 >/dev/null 2>&1; then
    log_error "health ai-privacy: python3 not found (required for lib/omes/py/health/ai_privacy.py)"
    exit "$OMES_EX_PREFLIGHT"
  fi

  local script
  script="$(_health_py_script ai_privacy.py)"
  if [[ ! -r "$script" ]]; then
    log_error "health ai-privacy: ${script} not found"
    exit "$OMES_EX_PREFLIGHT"
  fi

  local output rc=0
  output="$(_health_ai_privacy_state_facts_json | python3 "$script" 2>/dev/null)" || rc=$?

  if [[ -z "$output" ]]; then
    log_error "health ai-privacy: the evidence collector produced no output (exit ${rc})"
    exit "$OMES_EX_PREFLIGHT"
  fi

  # Issue #234: opt-in persistence. Default behavior (persist=0) is
  # completely unchanged from #216 - nothing is written anywhere. This
  # runs AFTER the report above is already computed/printed-decided, and
  # never changes stdout's JSON shape or the exit code the report itself
  # produced: persistence is a side effect logged to stderr only.
  if [[ "$persist" -eq 1 ]]; then
    local retention_script state_dir persist_output persist_rc=0
    retention_script="$(_health_evidence_retention_py)"
    state_dir="$(omes_state_dir)"
    if [[ ! -r "$retention_script" ]]; then
      log_warn "health ai-privacy --persist: ${retention_script} not found; evidence was NOT persisted"
    else
      persist_output="$(printf '%s' "$output" | python3 "$retention_script" persist --state-dir "$state_dir" 2>/dev/null)" || persist_rc=$?
      if [[ "$persist_rc" -ne 0 ]] || [[ -z "$persist_output" ]]; then
        log_warn "health ai-privacy --persist: could not persist evidence (exit ${persist_rc}): ${persist_output}"
      else
        OMES_AI_PRIVACY_PERSIST_JSON="$persist_output" python3 -c '
import json
import os

try:
    d = json.loads(os.environ["OMES_AI_PRIVACY_PERSIST_JSON"])
except ValueError:
    d = {}

if d.get("ok"):
    print("[omes] health ai-privacy --persist: wrote %s" % d.get("path"))
else:
    print("[omes] health ai-privacy --persist: refused to persist: %s" % d.get("error"))
' >&2
      fi
    fi
  fi

  if [[ "$want_json" -eq 1 ]]; then
    printf '%s\n' "$output"
  else
    _health_print_ai_privacy_human "$output"
  fi

  exit "$rc"
}

# _health_ai_privacy_prune_usage
_health_ai_privacy_prune_usage() {
  cat <<'EOF'
Usage: omes health ai-privacy prune [--max-age-days <N>] [--max-count <N>] [--dry-run] [--json]

Retention/rotation for AI-privacy evidence persisted by
`omes health ai-privacy --persist` (issue #234). Confined strictly to
the OMES-owned <state-dir>/ai-privacy-evidence/ directory: only files
matching this module's own naming pattern are ever candidates for
deletion, a symlink is never deleted regardless of its target, and a
resolved path that would escape that directory is refused. Idempotent -
running this twice with the same arguments is a no-op the second time.

Options:
  --max-age-days <N>   Delete records older than N days (default 90, or
                        OMES_AI_PRIVACY_EVIDENCE_MAX_AGE_DAYS).
  --max-count <N>       Keep at most the N most recently persisted
                        records (default 500, or
                        OMES_AI_PRIVACY_EVIDENCE_MAX_COUNT).
  --dry-run             Report what would be pruned without deleting it.
  --json                Print the full JSON result instead of a human summary.

A non-positive or absurdly large --max-age-days/--max-count value fails
closed with a usage error rather than being silently clamped.

Exit codes: 0 ok, 1 a delete failed, 2 usage error (including an
invalid/out-of-range --max-age-days/--max-count).
EOF
}

# _health_print_ai_privacy_prune_human <json>
_health_print_ai_privacy_prune_human() {
  OMES_HEALTH_PRUNE_JSON="$1" python3 -c '
import json
import os

try:
    d = json.loads(os.environ["OMES_HEALTH_PRUNE_JSON"])
except ValueError:
    print("[omes] health ai-privacy prune: the pruner did not return valid JSON")
    raise SystemExit(0)

mode = "dry-run" if d.get("dry_run") else "live"
print("[omes] health ai-privacy prune (%s): ok=%s dir=%s" % (mode, d.get("ok"), d.get("evidence_dir")))
print("[omes]   pruned=%d kept=%d skipped=%d" % (len(d.get("pruned", [])), len(d.get("kept", [])), len(d.get("skipped", []))))
for name in d.get("pruned", []):
    print("[omes]   pruned: %s" % name)
for s in d.get("skipped", []):
    print("[omes]   skipped: %s (%s)" % (s.get("name"), s.get("reason")))
'
}

# _health_run_ai_privacy_prune [--max-age-days <N>] [--max-count <N>] [--dry-run] [--json]
_health_run_ai_privacy_prune() {
  local want_json=0 dry_run=0
  [[ "${OMES_JSON:-0}" == "1" ]] && want_json=1
  local max_age_days="${OMES_AI_PRIVACY_EVIDENCE_MAX_AGE_DAYS:-90}"
  local max_count="${OMES_AI_PRIVACY_EVIDENCE_MAX_COUNT:-500}"

  while [[ $# -gt 0 ]]; do
    case "$1" in
      --json)
        want_json=1
        shift
        ;;
      --dry-run)
        dry_run=1
        shift
        ;;
      --max-age-days)
        [[ $# -ge 2 ]] || omes_die "$OMES_EX_USAGE" "health ai-privacy prune: --max-age-days requires a value"
        max_age_days="$2"
        shift 2
        ;;
      --max-count)
        [[ $# -ge 2 ]] || omes_die "$OMES_EX_USAGE" "health ai-privacy prune: --max-count requires a value"
        max_count="$2"
        shift 2
        ;;
      -h | --help)
        _health_ai_privacy_prune_usage
        exit "$OMES_EX_OK"
        ;;
      *)
        omes_die "$OMES_EX_USAGE" "health ai-privacy prune: unknown argument: $1"
        ;;
    esac
  done

  case "$max_age_days" in
    '' | *[!0-9]*)
      omes_die "$OMES_EX_USAGE" "health ai-privacy prune: --max-age-days must be a positive integer (got '${max_age_days}')"
      ;;
  esac
  case "$max_count" in
    '' | *[!0-9]*)
      omes_die "$OMES_EX_USAGE" "health ai-privacy prune: --max-count must be a positive integer (got '${max_count}')"
      ;;
  esac

  if ! command -v python3 >/dev/null 2>&1; then
    log_error "health ai-privacy prune: python3 not found (required for lib/omes/py/privacy/evidence_retention.py)"
    exit "$OMES_EX_PREFLIGHT"
  fi

  local script
  script="$(_health_evidence_retention_py)"
  if [[ ! -r "$script" ]]; then
    log_error "health ai-privacy prune: ${script} not found"
    exit "$OMES_EX_PREFLIGHT"
  fi

  local state_dir max_age_seconds
  state_dir="$(omes_state_dir)"
  max_age_seconds=$((max_age_days * 86400))

  local -a py_args=(prune --state-dir "$state_dir" --max-age-seconds "$max_age_seconds" --max-count "$max_count")
  [[ "$dry_run" -eq 1 ]] && py_args+=(--dry-run)

  local output rc=0
  output="$(python3 "$script" "${py_args[@]}" 2>/dev/null)" || rc=$?

  if [[ -z "$output" ]]; then
    log_error "health ai-privacy prune: the pruner produced no output (exit ${rc})"
    exit "$OMES_EX_PREFLIGHT"
  fi

  if [[ "$want_json" -eq 1 ]]; then
    printf '%s\n' "$output"
  else
    _health_print_ai_privacy_prune_human "$output"
  fi

  exit "$rc"
}
# =============================================================================
# END omes health ai-privacy (issue #216, retention issue #234)
# =============================================================================

# =============================================================================
# BEGIN omes health agent-runtime (issue #270) - see
# docs/multi-agent-control-patterns.md section 3 and ADR-0032 rule 2
# =============================================================================
#
# `omes health agent-runtime` reports the CONFIGURED Hermes delegation
# limits. Hermes owns delegation; this only reports posture and never
# enforces, schedules or routes models. Values come from `hermes config get
# <key> --json` through lib/omes/py/health/hermes_config.py (the shared,
# allowlisted reader); no Hermes file or database is read.

# _health_print_agent_runtime_human <json>
_health_print_agent_runtime_human() {
  OMES_HEALTH_JSON="$1" python3 -c '
import json
import os

try:
    d = json.loads(os.environ["OMES_HEALTH_JSON"])
except ValueError:
    print("[omes] health agent-runtime: the posture checker did not return valid JSON")
    raise SystemExit(0)

print("[omes] health agent-runtime: status=%s scope=%s" % (d.get("status"), d.get("scope")))
for key, entry in d.get("keys", {}).items():
    if entry.get("state") == "value":
        print("[omes]   %-38s %s" % (key, json.dumps(entry.get("value"))))
    else:
        detail = entry.get("reason") or entry.get("interpretation") or ""
        print("[omes]   %-38s %s %s" % (key, entry.get("state"), detail))
for f in d.get("findings", []):
    print("[omes]   %s %s: %s" % (f.get("severity", "").upper(), f.get("id"), f.get("message")))
print("[omes]   note: %s" % d.get("scope_note"))
'
}

# _health_run_agent_runtime [--json] [--profile-home <path>]
_health_run_agent_runtime() {
  local want_json=0
  [[ "${OMES_JSON:-0}" == "1" ]] && want_json=1
  local profile_home=""

  while [[ $# -gt 0 ]]; do
    case "$1" in
      --json)
        want_json=1
        shift
        ;;
      --profile-home)
        [[ $# -ge 2 ]] || omes_die "$OMES_EX_USAGE" "health agent-runtime: --profile-home requires a value"
        profile_home="$2"
        shift 2
        ;;
      -h | --help)
        _health_usage
        exit "$OMES_EX_OK"
        ;;
      *)
        omes_die "$OMES_EX_USAGE" "health agent-runtime: unknown argument: $1"
        ;;
    esac
  done

  # Same Hermes profile resolution as `omes health agent` (OMES_HERMES_HOME,
  # else ~/.hermes) unless --profile-home overrides it.
  [[ -n "$profile_home" ]] || profile_home="$(runtime_home hermes)"

  if ! command -v python3 >/dev/null 2>&1; then
    log_error "health agent-runtime: python3 not found (required for lib/omes/py/health/agent_runtime_posture.py)"
    exit "$OMES_EX_PREFLIGHT"
  fi

  local script
  script="$(_health_py_script agent_runtime_posture.py)"
  if [[ ! -r "$script" ]]; then
    log_error "health agent-runtime: ${script} not found"
    exit "$OMES_EX_PREFLIGHT"
  fi

  local output rc=0
  output="$(python3 "$script" --profile-home "$profile_home" 2>/dev/null)" || rc=$?

  if [[ -z "$output" ]]; then
    log_error "health agent-runtime: the posture checker produced no output (exit ${rc})"
    exit "$OMES_EX_PREFLIGHT"
  fi

  if [[ "$want_json" -eq 1 ]]; then
    printf '%s\n' "$output"
  else
    _health_print_agent_runtime_human "$output"
  fi

  exit "$rc"
}
# =============================================================================
# END omes health agent-runtime (issue #270)
# =============================================================================

# =============================================================================
# BEGIN omes health inference-endpoint (issue #292) - see
# docs/ai-inference-serving-architecture.md section 3 and docs/cli.md
# =============================================================================
#
# `omes health inference-endpoint` reports read-only evidence about an
# already-configured local/private OpenAI-compatible endpoint
# (lib/omes/py/health/inference_endpoint.py). It sends one metadata GET, no
# prompt and no credential unless the operator opts in with --active-probe
# (and, for credentialed endpoints, --credential-ref), and never touches
# Hermes configuration; the
# endpoint reference comes only from --endpoint or OMES_INFERENCE_ENDPOINT.
# This block is self-contained so the ollama/agent/gateway targets above
# are untouched.

# _health_print_inference_endpoint_human <json>
# Prints a short summary using only fields the checker already redacted.
_health_print_inference_endpoint_human() {
  OMES_HEALTH_JSON="$1" python3 -c '
import json
import os

try:
    d = json.loads(os.environ["OMES_HEALTH_JSON"])
except ValueError:
    print("[omes] health inference-endpoint: the checker did not return valid JSON")
    raise SystemExit(0)

print("[omes] health inference-endpoint: status=%s ready=%s endpoint=%s" % (d.get("status"), d.get("ready"), d.get("endpoint")))
for name, layer in d.get("layers", {}).items():
    reason = layer.get("reason")
    print("[omes]   %-12s %s%s" % (name + ":", layer.get("status", "unknown"), " (%s)" % reason if reason else ""))
    if layer.get("status") in ("fail", "unknown") and layer.get("remediation"):
        print("[omes]     remediation: %s" % layer["remediation"])
print("[omes]   note: a pass proves the model id is advertised by a policy-compliant endpoint, not that it can generate")
'
}

# _health_run_inference_endpoint [--json] [--endpoint <url>] [--model <id>] [--scope <s>] [--ca-file <path>] [--active-probe [--probe-tool-call] [--probe-stream] [--credential-ref <ref>]]
_health_run_inference_endpoint() {
  local -a py_args=()
  local want_json=0 have_active=0 have_extra=0 have_cred=0
  [[ "${OMES_JSON:-0}" == "1" ]] && want_json=1

  while [[ $# -gt 0 ]]; do
    case "$1" in
      --json)
        want_json=1
        shift
        ;;
      --active-probe)
        have_active=1
        py_args+=("$1")
        shift
        ;;
      --probe-tool-call | --probe-stream)
        have_extra=1
        py_args+=("$1")
        shift
        ;;
      --endpoint | --model | --scope | --ca-file)
        [[ $# -ge 2 ]] || omes_die "$OMES_EX_USAGE" "health inference-endpoint: $1 requires a value"
        py_args+=("$1" "$2")
        shift 2
        ;;
      --credential-ref)
        # The value is a secret_reference (kind:locator), never the secret;
        # it is still never echoed in a message, in case a token was pasted.
        [[ $# -ge 2 ]] || omes_die "$OMES_EX_USAGE" "health inference-endpoint: --credential-ref requires a value"
        have_cred=1
        py_args+=("$1" "$2")
        shift 2
        ;;
      -h | --help)
        _health_usage
        exit "$OMES_EX_OK"
        ;;
      *)
        omes_die "$OMES_EX_USAGE" "health inference-endpoint: unknown argument: $1"
        ;;
    esac
  done

  if [[ "$have_cred" == "1" && "$have_active" != "1" ]]; then
    omes_die "$OMES_EX_USAGE" "health inference-endpoint: --credential-ref requires --active-probe"
  fi

  if [[ "$have_extra" == "1" && "$have_active" != "1" ]]; then
    omes_die "$OMES_EX_USAGE" "health inference-endpoint: --probe-tool-call and --probe-stream require --active-probe"
  fi

  if ! command -v python3 >/dev/null 2>&1; then
    log_error "health inference-endpoint: python3 not found (required for lib/omes/py/health/inference_endpoint.py)"
    exit "$OMES_EX_PREFLIGHT"
  fi

  local script
  script="$(_health_py_script inference_endpoint.py)"
  if [[ ! -r "$script" ]]; then
    log_error "health inference-endpoint: ${script} not found"
    exit "$OMES_EX_PREFLIGHT"
  fi

  # stderr is discarded on purpose: the checker's own output is the
  # redacted evidence; nothing it could print to stderr is safer than that.
  local output rc=0
  output="$(python3 "$script" "${py_args[@]+"${py_args[@]}"}" 2>/dev/null)" || rc=$?

  if [[ -z "$output" ]]; then
    # argparse rejects a bad --scope with exit 2 and no stdout.
    [[ "$rc" -eq 2 ]] && omes_die "$OMES_EX_USAGE" "health inference-endpoint: invalid arguments (--scope must be 'loopback' or 'private'; --credential-ref must be file:<absolute path> or systemd:<name>)"
    log_error "health inference-endpoint: the checker produced no output (exit ${rc})"
    exit "$OMES_EX_PREFLIGHT"
  fi

  if [[ "$want_json" -eq 1 ]]; then
    printf '%s\n' "$output"
  else
    _health_print_inference_endpoint_human "$output"
  fi

  exit "$rc"
}
# =============================================================================
# END omes health inference-endpoint (issue #292)
# =============================================================================

# =============================================================================
# BEGIN omes health acp (issue #273) - see
# docs/multi-agent-control-patterns.md and ADR-0032 rule 6
# =============================================================================
#
# `omes health acp` reports the CONFIGURED tool surface of Hermes' inbound ACP
# server (`hermes acp`). Hermes owns ACP; OMES is not an ACP server, client
# or proxy and this only reports posture. Values come from `hermes config get
# <key> --json` through lib/omes/py/health/hermes_config.py (the shared,
# allowlisted reader); no Hermes file or database is read. Live ACP session
# exposure is not observable and is always reported as unknown.

# _health_print_acp_human <json>
_health_print_acp_human() {
  OMES_HEALTH_JSON="$1" python3 -c '
import json
import os

try:
    d = json.loads(os.environ["OMES_HEALTH_JSON"])
except ValueError:
    print("[omes] health acp: the posture checker did not return valid JSON")
    raise SystemExit(0)

print("[omes] health acp: status=%s scope=%s" % (d.get("status"), d.get("scope")))
for key, entry in d.get("keys", {}).items():
    if entry.get("state") == "value":
        print("[omes]   %-26s %s" % (key, json.dumps(entry.get("value"))))
    else:
        print("[omes]   %-26s %s %s" % (key, entry.get("state"), entry.get("reason") or ""))
print("[omes]   %-26s %s" % ("hermes acp installability", (d.get("installability") or {}).get("state")))
print("[omes]   %-26s %s" % ("session exposure", d.get("session_exposure")))
# Recorded gateway hardening / egress profile (issue #357). Anything absent,
# malformed or unrecognised renders as "unknown"; it is never shown as ok or
# safe, and a raw value is only echoed for the two recorded states below.
profile = d.get("profile")
if not isinstance(profile, dict):
    profile = {}
pstatus = profile.get("status")
if pstatus not in ("ok", "warn", "unknown"):
    pstatus = "unknown"
print("[omes]   %-26s %s (OMES-recorded intent, not live unit state)" % ("profile status", pstatus))
for name, label in (("hardening", "hardening profile"), ("egress", "egress profile")):
    item = profile.get(name)
    if not isinstance(item, dict):
        item = {}
    state = item.get("state")
    recorded = item.get("recorded")
    if state in ("present", "not_present") and recorded in ("off", "conservative", "strict", "deny_by_default"):
        text = "%s (%s)" % ("present" if state == "present" else "not present", recorded)
    else:
        reason = item.get("reason")
        if not (isinstance(reason, str) and reason.replace("_", "").isalnum()):
            reason = "not_reported"
        text = "unknown (%s)" % reason
    print("[omes]   %-26s %s" % (label, text))
for f in d.get("findings", []):
    print("[omes]   %s %s: %s" % (f.get("severity", "").upper(), f.get("id"), f.get("message")))
print("[omes]   note: %s" % d.get("scope_note"))
'
}

# _health_run_acp [--json] [--profile-home <path>]
_health_run_acp() {
  local want_json=0
  [[ "${OMES_JSON:-0}" == "1" ]] && want_json=1
  local profile_home=""

  while [[ $# -gt 0 ]]; do
    case "$1" in
      --json)
        want_json=1
        shift
        ;;
      --profile-home)
        [[ $# -ge 2 ]] || omes_die "$OMES_EX_USAGE" "health acp: --profile-home requires a value"
        profile_home="$2"
        shift 2
        ;;
      -h | --help)
        _health_usage
        exit "$OMES_EX_OK"
        ;;
      *)
        omes_die "$OMES_EX_USAGE" "health acp: unknown argument: $1"
        ;;
    esac
  done

  # Same Hermes profile resolution as `omes health agent` (OMES_HERMES_HOME,
  # else ~/.hermes) unless --profile-home overrides it.
  [[ -n "$profile_home" ]] || profile_home="$(runtime_home hermes)"

  if ! command -v python3 >/dev/null 2>&1; then
    log_error "health acp: python3 not found (required for lib/omes/py/health/acp_posture.py)"
    exit "$OMES_EX_PREFLIGHT"
  fi

  local script
  script="$(_health_py_script acp_posture.py)"
  if [[ ! -r "$script" ]]; then
    log_error "health acp: ${script} not found"
    exit "$OMES_EX_PREFLIGHT"
  fi

  local output rc=0
  output="$(python3 "$script" --profile-home "$profile_home" 2>/dev/null)" || rc=$?

  if [[ -z "$output" ]]; then
    log_error "health acp: the posture checker produced no output (exit ${rc})"
    exit "$OMES_EX_PREFLIGHT"
  fi

  if [[ "$want_json" -eq 1 ]]; then
    printf '%s\n' "$output"
  else
    _health_print_acp_human "$output"
  fi

  exit "$rc"
}
# =============================================================================
# END omes health acp (issue #273)
# =============================================================================

# =============================================================================
# BEGIN omes health budget (issue #275) - see
# docs/multi-agent-control-patterns.md section 4.1 and ADR-0032 rule 8
# =============================================================================
#
# `omes health budget` reports the CONFIGURED Hermes run-budget limits
# (agent.max_turns, agent.run_budget_seconds, agent.loop_caps.*). Budget policy
# is AWCMS's; enforcement is Hermes's and infrastructure's. OMES meters nothing
# and enforces nothing here. Values come from `hermes config get <key> --json`
# through lib/omes/py/health/hermes_config.py (the shared, allowlisted reader);
# no Hermes file or database is read, and `hermes usage` / `hermes insights`
# are never run. Token usage, spend and cost are always reported as unknown.

# _health_print_budget_human <json>
_health_print_budget_human() {
  OMES_HEALTH_JSON="$1" python3 -c '
import json
import os

try:
    d = json.loads(os.environ["OMES_HEALTH_JSON"])
except ValueError:
    print("[omes] health budget: the posture checker did not return valid JSON")
    raise SystemExit(0)

print("[omes] health budget: status=%s scope=%s" % (d.get("status"), d.get("scope")))
for key, entry in d.get("keys", {}).items():
    if entry.get("state") == "value":
        shown = json.dumps(entry.get("value"))
        if entry.get("value") is None:
            shown += " (unlimited)"
        print("[omes]   %-32s %s" % (key, shown))
    else:
        print("[omes]   %-32s %s %s" % (key, entry.get("state"), entry.get("reason") or ""))
usage = d.get("usage") or {}
print("[omes]   %-32s tokens=%s cost=%s" % ("usage", usage.get("tokens"), usage.get("cost")))
hl = d.get("host_limits") or {}
print("[omes]   %-32s %s (%s) %s" % ("host limits", hl.get("state"), hl.get("scope"), hl.get("reason") or ""))
for name, entry in (hl.get("limits") or {}).items():
    shown = entry.get("state")
    if entry.get("state") == "bounded":
        shown += " %s %s" % (entry.get("value"), entry.get("unit"))
    elif entry.get("reason"):
        shown += " " + entry["reason"]
    print("[omes]     %-30s %s" % (name, shown))
for f in d.get("findings", []):
    print("[omes]   %s %s: %s" % (f.get("severity", "").upper(), f.get("id"), f.get("message")))
print("[omes]   note: %s" % d.get("scope_note"))
'
}

# _health_run_budget [--json] [--profile-home <path>]
_health_run_budget() {
  local want_json=0
  [[ "${OMES_JSON:-0}" == "1" ]] && want_json=1
  local profile_home=""

  while [[ $# -gt 0 ]]; do
    case "$1" in
      --json)
        want_json=1
        shift
        ;;
      --profile-home)
        [[ $# -ge 2 ]] || omes_die "$OMES_EX_USAGE" "health budget: --profile-home requires a value"
        profile_home="$2"
        shift 2
        ;;
      -h | --help)
        _health_usage
        exit "$OMES_EX_OK"
        ;;
      *)
        omes_die "$OMES_EX_USAGE" "health budget: unknown argument: $1"
        ;;
    esac
  done

  # Same Hermes profile resolution as `omes health agent` (OMES_HERMES_HOME,
  # else ~/.hermes) unless --profile-home overrides it.
  [[ -n "$profile_home" ]] || profile_home="$(runtime_home hermes)"

  if ! command -v python3 >/dev/null 2>&1; then
    log_error "health budget: python3 not found (required for lib/omes/py/health/budget_posture.py)"
    exit "$OMES_EX_PREFLIGHT"
  fi

  local script
  script="$(_health_py_script budget_posture.py)"
  if [[ ! -r "$script" ]]; then
    log_error "health budget: ${script} not found"
    exit "$OMES_EX_PREFLIGHT"
  fi

  local output rc=0
  output="$(python3 "$script" --profile-home "$profile_home" 2>/dev/null)" || rc=$?

  if [[ -z "$output" ]]; then
    log_error "health budget: the posture checker produced no output (exit ${rc})"
    exit "$OMES_EX_PREFLIGHT"
  fi

  if [[ "$want_json" -eq 1 ]]; then
    printf '%s\n' "$output"
  else
    _health_print_budget_human "$output"
  fi

  exit "$rc"
}
# =============================================================================
# END omes health budget (issue #275)
# =============================================================================

# =============================================================================
# BEGIN omes health resources (issue #404)
# =============================================================================
#
# `omes health resources` prints the read-only capacity snapshot produced by
# lib/omes/py/health/resources.py. All logic (including the validation of the
# produced document against its own contract) lives there; this function only
# parses flags and forwards the exit code. It writes nothing and runs no
# command of its own.

# _health_run_resources [--json] [--previous <file>]
_health_run_resources() {
  local want_json=0
  [[ "${OMES_JSON:-0}" == "1" ]] && want_json=1
  local previous=""

  while [[ $# -gt 0 ]]; do
    case "$1" in
      --json)
        want_json=1
        shift
        ;;
      --previous)
        [[ $# -ge 2 ]] || omes_die "$OMES_EX_USAGE" "health resources: --previous requires a value"
        previous="$2"
        shift 2
        ;;
      -h | --help)
        _health_usage
        exit "$OMES_EX_OK"
        ;;
      *)
        omes_die "$OMES_EX_USAGE" "health resources: unknown argument: $1"
        ;;
    esac
  done

  if ! command -v python3 >/dev/null 2>&1; then
    log_error "health resources: python3 not found (required for lib/omes/py/health/resources.py)"
    exit "$OMES_EX_PREFLIGHT"
  fi

  local script
  script="$(_health_py_script resources.py)"
  if [[ ! -r "$script" ]]; then
    log_error "health resources: ${script} not found"
    exit "$OMES_EX_PREFLIGHT"
  fi

  local -a py_args=()
  [[ "$want_json" -eq 1 ]] && py_args+=(--json)
  [[ -n "$previous" ]] && py_args+=(--previous "$previous")

  local rc=0
  python3 "$script" "${py_args[@]+"${py_args[@]}"}" || rc=$?
  exit "$rc"
}
# =============================================================================
# END omes health resources (issue #404)
# =============================================================================

# =============================================================================
# BEGIN omes health browser-worker (issue #298) - see
# docs/browser-worker-readiness.md
# =============================================================================
#
# `omes health browser-worker` produces the read-only, metadata-only
# host-readiness document defined by
# contracts/browser-transfer/v1/browser-worker-readiness.schema.json. All of
# the logic lives in lib/omes/py/health/browser_worker.py, which REUSES the
# #71 Ollama probe, the #80 exposure audit, the #216 destination classifier
# and the #83 Hermes version probe instead of duplicating any of them. This
# wrapper only supplies the one host fact bash already owns (platform
# support, from lib/omes/detect.sh) and maps flags and exit codes. Nothing
# here mutates host state; it honours --dry-run trivially (it is read-only).

# _health_browser_worker_facts_json
# Prints {"platform":{"supported":<bool>,"tier":"<tier>"}} from
# detect_tier, the same platform-support decision `omes doctor` uses.
_health_browser_worker_facts_json() {
  local tier="" supported="false"
  detect_os >/dev/null 2>&1 || true
  detect_arch >/dev/null 2>&1 || true
  tier="$(detect_tier 2>/dev/null || true)"
  [[ -n "$tier" ]] || tier="unsupported"
  if [[ "$tier" != "unsupported" ]]; then
    supported="true"
  fi
  json_obj \
    "$(json_kv platform "$(json_obj "$(json_kv supported "$supported" --raw)" "$(json_kv tier "$tier")")" --raw)"
}

# _health_run_browser_worker [--json] [--worker-id <id>]
#   [--capability-profile <deterministic|ai_assisted>] [--model <id>]
#   [--browser-sha256 <64 hex>]
_health_run_browser_worker() {
  local -a py_args=()
  local want_json=0
  [[ "${OMES_JSON:-0}" == "1" ]] && want_json=1

  while [[ $# -gt 0 ]]; do
    case "$1" in
      --json)
        want_json=1
        shift
        ;;
      --worker-id)
        [[ $# -ge 2 ]] || omes_die "$OMES_EX_USAGE" "health browser-worker: --worker-id requires a value"
        py_args+=(--worker-id "$2")
        shift 2
        ;;
      --capability-profile)
        [[ $# -ge 2 ]] || omes_die "$OMES_EX_USAGE" "health browser-worker: --capability-profile requires a value"
        py_args+=(--capability-profile "$2")
        shift 2
        ;;
      --model)
        [[ $# -ge 2 ]] || omes_die "$OMES_EX_USAGE" "health browser-worker: --model requires a value"
        py_args+=(--model "$2")
        shift 2
        ;;
      --browser-sha256)
        [[ $# -ge 2 ]] || omes_die "$OMES_EX_USAGE" "health browser-worker: --browser-sha256 requires a value"
        py_args+=(--browser-sha256 "$2")
        shift 2
        ;;
      -h | --help)
        _health_usage
        exit "$OMES_EX_OK"
        ;;
      *)
        omes_die "$OMES_EX_USAGE" "health browser-worker: unknown argument: $1"
        ;;
    esac
  done

  if ! command -v python3 >/dev/null 2>&1; then
    log_error "health browser-worker: python3 not found (required for lib/omes/py/health/browser_worker.py)"
    exit "$OMES_EX_PREFLIGHT"
  fi

  local script
  script="$(_health_py_script browser_worker.py)"
  if [[ ! -r "$script" ]]; then
    log_error "health browser-worker: ${script} not found"
    exit "$OMES_EX_PREFLIGHT"
  fi

  py_args+=(--facts-stdin)
  if [[ "$want_json" -eq 1 ]]; then
    py_args+=(--format json)
  else
    py_args+=(--format human)
  fi

  # stderr is deliberately NOT discarded here: the producer explains a
  # "not configured" / invalid-value result there, while stdout stays the
  # document alone (docs/cli.md JSON contract).
  local output rc=0
  output="$(_health_browser_worker_facts_json | OMES_ROOT="$OMES_ROOT" python3 "$script" "${py_args[@]}")" || rc=$?

  case "$rc" in
    0 | 7) ;;
    *)
      # 4 = not configured, 2 = usage/invalid value, 1 = internal error.
      # The producer already explained on stderr and printed no stdout.
      exit "$rc"
      ;;
  esac

  if [[ -z "$output" ]]; then
    log_error "health browser-worker: the readiness producer produced no output (exit ${rc})"
    exit "$OMES_EX_PREFLIGHT"
  fi

  printf '%s\n' "$output"
  exit "$rc"
}
# =============================================================================
# END omes health browser-worker (issue #298)
# =============================================================================

cmd_health() {
  if [[ "${1:-}" == "-h" ]] || [[ "${1:-}" == "--help" ]]; then
    _health_usage
    return 0
  fi

  if [[ "${1:-}" == "versions" ]]; then
    shift
    _health_run_versions "$@"
    return 0
  fi

  if [[ "${1:-}" == "ai-privacy" ]]; then
    shift
    _health_run_ai_privacy "$@"
    return 0
  fi

  if [[ "${1:-}" == "agent-runtime" ]]; then
    shift
    _health_run_agent_runtime "$@"
    return 0
  fi

  if [[ "${1:-}" == "browser-worker" ]]; then
    shift
    _health_run_browser_worker "$@"
    return 0
  fi

  if [[ "${1:-}" == "acp" ]]; then
    shift
    _health_run_acp "$@"
    return 0
  fi

  if [[ "${1:-}" == "budget" ]]; then
    shift
    _health_run_budget "$@"
    return 0
  fi

  if [[ "${1:-}" == "resources" ]]; then
    shift
    _health_run_resources "$@"
    return 0
  fi

  # `omes health [agent|gateway|ollama|inference-endpoint] [options]` (issues #71, #79, #292): the
  # target may appear anywhere among the arguments (docs/cli.md §4.12
  # lets a global flag like --json sit either before or after it, e.g.
  # `omes health --json ollama` vs. `omes health ollama --json`), so scan
  # for the first known target name rather than assuming position 1;
  # everything else is passed through, in order, to that target's
  # handler. Defaults to "agent" (issue #79's `omes health [agent|gateway]`
  # makes the target optional) when none is named.
  local target="" a
  local -a rest=()
  for a in "$@"; do
    if [[ -z "$target" ]] && { [[ "$a" == "agent" ]] || [[ "$a" == "gateway" ]] || [[ "$a" == "ollama" ]] || [[ "$a" == "inference-endpoint" ]]; }; then
      target="$a"
      continue
    fi
    rest+=("$a")
  done
  [[ -z "$target" ]] && target="agent"

  case "$target" in
    ollama)
      _health_run_ollama "${rest[@]+"${rest[@]}"}"
      ;;
    inference-endpoint)
      _health_run_inference_endpoint "${rest[@]+"${rest[@]}"}"
      ;;
    agent | gateway)
      _health_run_hermes "$target" "${rest[@]+"${rest[@]}"}"
      ;;
  esac
}
