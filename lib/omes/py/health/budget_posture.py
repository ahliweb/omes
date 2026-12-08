#!/usr/bin/env python3
"""lib/omes/py/health/budget_posture.py - `omes health budget` read-only
report of the CONFIGURED Hermes run-budget limits, plus an honest statement
of what is NOT observable (issue #275, ADR-0032 rule 8, epic #269).

Standard library only (ADR-0012). Budget POLICY belongs to AWCMS; budget
ENFORCEMENT belongs to Hermes (turn, run-time, loop and delegation limits,
provider limits) and to infrastructure (cgroup limits). OMES is not a second
LLM router and never meters model calls (ADR-0029). This module therefore
only REPORTS posture. It adds no metering, no enforcement, no policy engine
and no model routing, never reads Hermes files or databases, and never
touches prompts, transcripts or credentials.

What is observable through supported interfaces, read through the shared
allowlisted reader (`hermes config get <key> --json`, hermes_config.py;
https://github.com/NousResearch/hermes-agent/blob/v2026.9.24/website/docs/reference/cli-commands.md):

- `agent.max_turns` and `agent.run_budget_seconds`. Upstream defaults to
  null (unlimited) for both. An explicit `null` is reported as
  `{"state": "value", "value": null}` (configured unlimited), which is a
  different fact from `absent` (Hermes says the key is not set; OMES does
  not hardcode what that means, so a required key that is absent makes the
  status `unknown`, exactly like `omes health agent-runtime`) and from
  `unknown` (could not be read or invalid).
- `agent.loop_caps.max_subagents` and `agent.loop_caps.max_web_searches`
  (per-turn caps) are reported as information; an unreadable one does not
  change the status.
- Delegation limits (concurrency, depth, iterations, child timeout) are
  already reported by `omes health agent-runtime` (#270) and are NOT read
  again here; the report only points to that command.

What is NOT observable, and therefore never reported as a number:

- Token usage, spend and cost. No Hermes configuration key defines a token,
  spend or cost ceiling; `hermes insights` has no JSON output; `hermes usage
  --json` reports provider rate-limit windows through a network call that
  uses the operator's provider credentials. None of those is run here. The
  report always carries `usage: {tokens: "unknown", cost: "unknown", source:
  "none", confidence: "none"}`. Unknown usage is never zero.
- Host cgroup limits (issue #359 item 1). `MemoryMax`, `CPUQuota` and
  `TasksMax` are rendered by modules/hermes-gateway/hardening.sh (opt-in
  drop-in, default off) and enforced by the kernel through systemd. They are
  read back with one fixed argv, `systemctl [--user] show hermes-gateway -p
  LoadState -p MemoryMax -p CPUQuotaPerSecUSec -p TasksMax`, through the
  shared bounded no-shell runner (provenance.versions._run), never with
  sudo, never mutating. The values are labelled
  `scope: "systemctl_runtime_property"`: they are the unit properties as the
  service manager reports them, NOT a read of the kernel cgroup files, so
  they are not proof of the effective limit. `infinity`, an absent value or
  an unreadable one maps to `unlimited` or `unknown`, never to a bounded or
  ok state. A host without the gateway unit reports `not_applicable`. Host
  limits are informational and never change the overall status or exit code.
- Compose limits (issue #359 item 2). For every compose-backed agent manifest
  OMES manages (`<config dir>/agents/*.json`, planned through
  agent/compose.py `build_plan`, so the manifest and the rendered file stay
  one source of truth), the DECLARED `mem_limit`, `cpus` and `pids_limit` are
  read from the OMES-rendered `compose.yaml` on disk (read-only text parse,
  no PyYAML) and the OBSERVED ones from one fixed argv, `docker inspect
  --type container --format <HostConfig.Memory NanoCpus PidsLimit> <name>`,
  through the same bounded no-shell runner. Nothing is started, stopped or
  mutated and no compose command is run. An unreadable file, a missing
  container or an unparseable value is `unknown`, never `ok`; Docker's 0, -1
  or `<nil>` (no limit) is `unlimited`. A host with no compose-backed manifest
  reports `not_applicable`. Each limit names its deciding authority (the
  operator's agent manifest) and its enforcing authority (the container
  runtime cgroup). Compose limits are informational and never change the
  overall status or exit code.

Run-limit values are CONFIGURED ones, so the report carries `scope: "configured"`.
`ok` therefore means "the two run-limit keys were read and set to finite
values", never "spend is bounded".

Status: `ok`, `warn` (at least one warning finding) or `unknown` (a required
key was absent, unreadable or invalid). `ok` is never reported without
evidence for every required key.

Usage:
  python3 budget_posture.py [--profile-home PATH] [--json]

Exit codes (mirrors agent_runtime_posture.py): 0 status is ok or warn, 7
status is unknown.
"""
from __future__ import annotations

import argparse
import datetime
import json
import os
import re
import sys
from typing import Any, Optional

_HEALTH_DIR = os.path.dirname(os.path.abspath(__file__))
if _HEALTH_DIR not in sys.path:
    sys.path.insert(0, _HEALTH_DIR)
import hermes_config  # noqa: E402

_PY_ROOT = os.path.dirname(_HEALTH_DIR)  # lib/omes/py
if _PY_ROOT not in sys.path:
    sys.path.insert(0, _PY_ROOT)
# The one existing bounded, no-shell, fixed-argv runner (also used by
# hermes_config.py); this module has no process-spawning code of its own.
from provenance.versions import _run  # noqa: E402
from agent import compose as _compose  # noqa: E402  (plan only; no docker call)
from agent import paths as _agent_paths  # noqa: E402  (config dir resolution only)

EXIT_HEALTHY = 0
EXIT_NOT_HEALTHY = 7

STATUS_OK = "ok"
STATUS_WARN = "warn"
STATUS_UNKNOWN = "unknown"

SEV_INFO = "info"
SEV_WARN = "warn"

SCOPE = "configured"
SCOPE_NOTE = (
    "Values are the configured settings as resolved by `hermes config get` (including Hermes built-in defaults). "
    "Environment-variable overrides and runtime state are not observed. Token usage, spend and cost are not "
    "observable through any supported Hermes interface and are reported as unknown, never zero. Budget policy "
    "belongs to AWCMS; enforcement belongs to Hermes and infrastructure; OMES enforces no spend ceiling and "
    "never meters model calls (ADR-0029, ADR-0032 rule 8)."
)

KEY_MAX_TURNS = "agent.max_turns"
KEY_RUN_BUDGET_SECONDS = "agent.run_budget_seconds"
KEY_MAX_SUBAGENTS = "agent.loop_caps.max_subagents"
KEY_MAX_WEB_SEARCHES = "agent.loop_caps.max_web_searches"

_INT_CEILING = 2**31 - 1

# (key, nullable, required). `nullable` keys accept an explicit JSON null,
# which upstream treats as "unlimited". Only `required` keys can make the
# overall status unknown.
_SPECS = (
    (KEY_MAX_TURNS, True, True),
    (KEY_RUN_BUDGET_SECONDS, True, True),
    (KEY_MAX_SUBAGENTS, False, False),
    (KEY_MAX_WEB_SEARCHES, False, False),
)

#: Always-present usage statement. There is no supported interface for it.
USAGE_UNKNOWN = {"tokens": "unknown", "cost": "unknown", "source": "none", "confidence": "none"}

HOST_UNIT = "hermes-gateway"
HOST_SCOPE = "systemctl_runtime_property"
HOST_STATE_RUNTIME = "runtime_properties"
HOST_STATE_NOT_APPLICABLE = "not_applicable"
HOST_STATE_UNKNOWN = "unknown"
_UINT64_MAX = 2**64 - 1

# (report name, systemctl property, unit of the reported number)
_HOST_LIMITS = (
    ("memory_max", "MemoryMax", "bytes"),
    ("cpu_quota", "CPUQuotaPerSecUSec", "percent_of_one_cpu"),
    ("tasks_max", "TasksMax", "tasks"),
)
_HOST_PROPS = ("LoadState",) + tuple(p for _n, p, _u in _HOST_LIMITS)
_HOST_DECIDING = "operator, or the OMES hermes-gateway hardening drop-in when OMES_HERMES_HARDENING is enabled"
_HOST_ENFORCING = "kernel cgroup via systemd"

COMPOSE_STATE_PRESENT = "compose_services"
COMPOSE_STATE_NOT_APPLICABLE = "not_applicable"
COMPOSE_STATE_UNKNOWN = "unknown"
_COMPOSE_NAMES = ("mem_limit", "cpus", "pids_limit")
_COMPOSE_DECIDING = "operator, through the OMES agent manifest `resources` rendered into compose.yaml by OMES"
_COMPOSE_ENFORCING = "container runtime cgroup (Docker)"
_MEM_RE = re.compile(r"^(\d+)([kmg]?)$")
_MEM_MULT = {"": 1, "k": 1024, "m": 1024 ** 2, "g": 1024 ** 3}
_INSPECT_FORMAT = "{{.HostConfig.Memory}} {{.HostConfig.NanoCpus}} {{.HostConfig.PidsLimit}}"

#: Where the delegation limits live; this check does not duplicate those reads.
RELATED_CHECKS = {"delegation_limits": "omes health agent-runtime"}


def _now_iso() -> str:
    return datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


_TIME_UNITS_USEC = {"us": 1, "ms": 1000, "s": 1_000_000, "min": 60_000_000, "h": 3_600_000_000}
_TIME_TOKEN = re.compile(r"^(\d+(?:\.\d+)?)(us|ms|min|s|h)$")


def _parse_count(raw: str) -> dict:
    """MemoryMax / TasksMax: infinity (or uint64 max, which older systemd
    prints for it) is unlimited; a decimal integer is bounded; anything else,
    including an empty or `[not set]` value, is unknown."""
    raw = raw.strip()
    if raw == "infinity" or raw == str(_UINT64_MAX):
        return {"state": "unlimited"}
    if raw.isdigit() and 0 < int(raw) < _UINT64_MAX:
        return {"state": "bounded", "value": int(raw)}
    return {"state": "unknown", "reason": "unparseable_value"}


def _parse_cpu_quota(raw: str) -> dict:
    """CPUQuotaPerSecUSec is a systemd timespan per second ("1s" is 100%
    of one CPU, "500ms" is 50%) or `infinity`."""
    raw = raw.strip()
    if raw == "infinity":
        return {"state": "unlimited"}
    total = 0.0
    tokens = raw.split()
    if not tokens:
        return {"state": "unknown", "reason": "unparseable_value"}
    for token in tokens:
        match = _TIME_TOKEN.match(token)
        if not match:
            return {"state": "unknown", "reason": "unparseable_value"}
        total += float(match.group(1)) * _TIME_UNITS_USEC[match.group(2)]
    if total <= 0:
        return {"state": "unknown", "reason": "unparseable_value"}
    return {"state": "bounded", "value": round(total / 10_000, 2)}


def _parse_show(stdout: str) -> dict:
    props: dict = {}
    for line in stdout.splitlines():
        name, sep, value = line.partition("=")
        if sep and name in _HOST_PROPS:
            props[name] = value
    return props


def _show_argv(manager_scope: str) -> list:
    argv = ["systemctl"]
    if manager_scope == "user":
        argv.append("--user")
    argv += ["show", HOST_UNIT]
    for prop in _HOST_PROPS:
        argv += ["-p", prop]
    return argv


def _host_envelope(state: str, manager_scope: Optional[str], reason: Optional[str], limits: Optional[dict]) -> dict:
    out: dict = {
        "state": state,
        "scope": HOST_SCOPE,
        "scope_note": "unit properties as reported by the service manager, not a read of the kernel cgroup files; "
                      "not proof of the effective limit",
        "unit": HOST_UNIT,
        "manager_scope": manager_scope,
        "source": "systemctl show",
        "limits": limits or {},
    }
    if reason:
        out["reason"] = reason
    return out


def collect_host_limits(timeout: Optional[float] = None) -> dict:
    """Read-only host cgroup limit posture of the gateway unit. Tries the
    user manager, then the system manager (the module supports both); the
    first scope that has the unit loaded wins. Absence of the unit in every
    scope is `not_applicable`; a scope that could not be queried and no loaded
    unit elsewhere is `unknown`."""
    timeout = timeout if timeout is not None else hermes_config.default_timeout()
    unreadable: list = []
    for manager_scope in ("user", "system"):
        rc, out, _err = _run(_show_argv(manager_scope), timeout=timeout)
        if rc != 0:
            unreadable.append("systemctl_not_found" if rc == -1 else "systemctl_timeout" if rc == -2 else "systemctl_failed")
            continue
        props = _parse_show(out)
        load_state = props.get("LoadState", "").strip()
        if load_state == "not-found":
            continue
        if load_state != "loaded":
            unreadable.append("unit_load_state_unreadable")
            continue
        limits: dict = {}
        for name, prop, unit in _HOST_LIMITS:
            if prop not in props:
                entry = {"state": "unknown", "reason": "property_absent"}
            elif prop == "CPUQuotaPerSecUSec":
                entry = _parse_cpu_quota(props[prop])
            else:
                entry = _parse_count(props[prop])
            if entry["state"] == "bounded":
                entry["unit"] = unit
            entry["deciding_authority"] = _HOST_DECIDING
            entry["enforcing_authority"] = _HOST_ENFORCING
            limits[name] = entry
        return _host_envelope(HOST_STATE_RUNTIME, manager_scope, None, limits)
    if unreadable:
        return _host_envelope(HOST_STATE_UNKNOWN, None, unreadable[0], None)
    return _host_envelope(HOST_STATE_NOT_APPLICABLE, None, "gateway_unit_not_loaded", None)


def _host_findings(host: dict) -> list:
    """Info-only findings: host limits never change the overall status."""
    state = host.get("state")
    if state == HOST_STATE_NOT_APPLICABLE:
        return [_finding("budget.host_limits_not_applicable", SEV_INFO,
                         f"the {HOST_UNIT} unit is not loaded in the user or system manager, so no host cgroup limit applies to it")]
    if state != HOST_STATE_RUNTIME:
        return [_finding("budget.host_limits_unknown", SEV_INFO,
                         f"host cgroup limits could not be read ({host.get('reason')}); reported as unknown, never as bounded or ok")]
    findings = []
    for name, entry in (host.get("limits") or {}).items():
        if entry["state"] == "unlimited":
            findings.append(_finding(
                "budget.host_limit_unlimited", SEV_INFO,
                f"host {name} is unlimited (infinity) in the unit properties; no cgroup ceiling is configured for it",
                name))
        elif entry["state"] == "unknown":
            findings.append(_finding(
                "budget.host_limit_unknown", SEV_INFO,
                f"host {name} could not be read ({entry.get('reason')}); reported as unknown", name))
    return findings


def _unknown(reason: str) -> dict:
    return {"state": "unknown", "reason": reason}


def _declared_from_text(text: str, service: str) -> dict:
    """Parse mem_limit/cpus/pids_limit of one service out of the flat compose
    file OMES renders (compose.render_compose_yaml). A missing or unparseable
    key is `unknown`."""
    block: dict = {}
    in_service = False
    for line in text.splitlines():
        if line.startswith("  ") and not line.startswith("    ") and line.strip().endswith(":"):
            in_service = line.strip() == f"{service}:"
            continue
        if in_service and line.startswith("    ") and not line.startswith("     "):
            key, sep, value = line.strip().partition(":")
            if sep and key in _COMPOSE_NAMES:
                block[key] = value.strip().strip('"')
    out: dict = {}
    mem = block.get("mem_limit")
    match = _MEM_RE.match(mem) if mem is not None else None
    if match and int(match.group(1)) > 0:
        out["mem_limit"] = {"state": "bounded", "value": int(match.group(1)) * _MEM_MULT[match.group(2)], "unit": "bytes"}
    else:
        out["mem_limit"] = _unknown("property_absent" if mem is None else "unparseable_value")
    cpus = block.get("cpus")
    try:
        cpu_val = float(cpus) if cpus is not None else None
    except ValueError:
        cpu_val = -1.0
    if cpu_val is None:
        out["cpus"] = _unknown("property_absent")
    elif cpu_val > 0:
        out["cpus"] = {"state": "bounded", "value": cpu_val, "unit": "cpus"}
    else:
        out["cpus"] = _unknown("unparseable_value")
    pids = block.get("pids_limit")
    if pids is None:
        out["pids_limit"] = _unknown("property_absent")
    elif pids.isdigit() and int(pids) > 0:
        out["pids_limit"] = {"state": "bounded", "value": int(pids), "unit": "pids"}
    else:
        out["pids_limit"] = _unknown("unparseable_value")
    return out


def _observed_from_inspect(stdout: str) -> dict:
    parts = stdout.split()
    if len(parts) != 3:
        return {name: _unknown("unparseable_value") for name in _COMPOSE_NAMES}
    mem, nano, pids = parts
    out: dict = {}
    if mem.isdigit():
        out["mem_limit"] = {"state": "unlimited"} if int(mem) == 0 else {"state": "bounded", "value": int(mem), "unit": "bytes"}
    else:
        out["mem_limit"] = _unknown("unparseable_value")
    if nano.isdigit():
        out["cpus"] = {"state": "unlimited"} if int(nano) == 0 else {
            "state": "bounded", "value": round(int(nano) / 1_000_000_000, 4), "unit": "cpus"}
    else:
        out["cpus"] = _unknown("unparseable_value")
    if pids in ("<nil>", "0", "-1"):
        out["pids_limit"] = {"state": "unlimited"}
    elif pids.isdigit():
        out["pids_limit"] = {"state": "bounded", "value": int(pids), "unit": "pids"}
    else:
        out["pids_limit"] = _unknown("unparseable_value")
    return out


def _with_authorities(limits: dict) -> dict:
    for entry in limits.values():
        entry["deciding_authority"] = _COMPOSE_DECIDING
        entry["enforcing_authority"] = _COMPOSE_ENFORCING
    return limits


def _compose_plans() -> tuple:
    """(plans, reason). Plans of the compose-backed agent manifests OMES
    manages; `reason` is set when a manifest could not be read (never
    silently skipped)."""
    cfg = _agent_paths.agents_config_dir()
    if not cfg.is_dir():
        return [], None
    plans: list = []
    reason = None
    for path in sorted(cfg.glob("*.json")):
        try:
            with open(path, encoding="utf-8") as fh:
                manifest = json.load(fh)
            backend = ((manifest.get("spec") or {}).get("backend")
                       or (manifest.get("placement") or {}).get("backend"))
            if backend != "compose":
                continue
            plans.append(_compose.build_plan(manifest))
        except Exception:  # noqa: BLE001 - an unreadable manifest is unknown evidence, not a crash
            reason = "manifest_unreadable"
    return plans, reason


def _comparable(entry: dict) -> tuple:
    return (entry.get("state"), entry.get("value"))


def collect_compose_limits(timeout: Optional[float] = None) -> dict:
    """Read-only compose limit posture of the compose-backed Hermes agents
    OMES manages. Never runs a compose command and never mutates."""
    timeout = timeout if timeout is not None else hermes_config.default_timeout()
    plans, reason = _compose_plans()
    base = {
        "scope": "declared_compose_file+docker_inspect_hostconfig",
        "scope_note": "declared: parsed from the compose.yaml OMES rendered; observed: docker inspect HostConfig of the "
                      "named container. Neither is proof of the effective kernel limit",
        "source": "compose.yaml + docker inspect",
    }
    if not plans:
        if reason:
            return dict(base, state=COMPOSE_STATE_UNKNOWN, reason=reason, agents=[])
        return dict(base, state=COMPOSE_STATE_NOT_APPLICABLE, reason="no_compose_backed_manifest", agents=[])
    agents = []
    for plan in plans:
        try:
            with open(plan["composeFile"], encoding="utf-8") as fh:
                declared = _declared_from_text(fh.read(), plan["serviceName"])
        except OSError:
            declared = {name: _unknown("compose_file_unreadable") for name in _COMPOSE_NAMES}
        rc, out, _err = _run(["docker", "inspect", "--type", "container", "--format", _INSPECT_FORMAT,
                              plan["containerName"]], timeout=timeout)
        if rc != 0:
            why = "docker_not_found" if rc == -1 else "docker_timeout" if rc == -2 else "container_not_inspectable"
            observed = {name: _unknown(why) for name in _COMPOSE_NAMES}
        else:
            observed = _observed_from_inspect(out)
        agreement = {}
        for name in _COMPOSE_NAMES:
            if "unknown" in (declared[name]["state"], observed[name]["state"]):
                agreement[name] = "unknown"
            else:
                agreement[name] = "match" if _comparable(declared[name]) == _comparable(observed[name]) else "differs"
        agents.append({
            "agent": plan["agent"],
            "service": plan["serviceName"],
            "container": plan["containerName"],
            "declared": _with_authorities(declared),
            "observed": _with_authorities(observed),
            "agreement": agreement,
        })
    return dict(base, state=COMPOSE_STATE_PRESENT, agents=agents)


def _compose_findings(compose: dict) -> list:
    """Info-only findings: compose limits never change the overall status."""
    state = compose.get("state")
    if state == COMPOSE_STATE_NOT_APPLICABLE:
        return [_finding("budget.compose_limits_not_applicable", SEV_INFO,
                         "no compose-backed agent manifest is managed by OMES here, so no compose limit applies")]
    if state != COMPOSE_STATE_PRESENT:
        return [_finding("budget.compose_limits_unknown", SEV_INFO,
                         f"compose limits could not be read ({compose.get('reason')}); reported as unknown, never as bounded or ok")]
    findings = []
    for agent in compose["agents"]:
        for name in _COMPOSE_NAMES:
            label = f"{agent['agent']}.{name}"
            for side in ("declared", "observed"):
                entry = agent[side][name]
                if entry["state"] == "unlimited":
                    findings.append(_finding("budget.compose_limit_unlimited", SEV_INFO,
                                             f"compose {side} {label} is unlimited; no container ceiling applies to it", label))
                elif entry["state"] == "unknown":
                    findings.append(_finding("budget.compose_limit_unknown", SEV_INFO,
                                             f"compose {side} {label} could not be read ({entry.get('reason')}); reported as unknown", label))
            if agent["agreement"][name] == "differs":
                findings.append(_finding("budget.compose_limit_drift", SEV_INFO,
                                         f"compose {label} differs between the rendered file and the running container; "
                                         "OMES reports the drift and does not change it", label))
    return findings


def _validate(nullable: bool, value: Any) -> Optional[str]:
    """None when `value` is acceptable, else a bounded reason code. A
    positive integer is required; null is accepted only for nullable keys."""
    if value is None:
        return None if nullable else "invalid_type"
    if isinstance(value, bool) or not isinstance(value, int):
        return "invalid_type"
    if value < 1 or value > _INT_CEILING:
        return "out_of_range"
    return None


def _read_key(key: str, nullable: bool, hermes_home: Optional[str], timeout: Optional[float]) -> dict:
    read = hermes_config.config_get_json(key, hermes_home=hermes_home, timeout=timeout)
    if read.state == hermes_config.STATE_UNKNOWN:
        return {"state": "unknown", "reason": read.reason}
    if read.state == hermes_config.STATE_ABSENT:
        return {"state": "absent"}
    problem = _validate(nullable, read.value)
    if problem:
        # The offending value is deliberately not echoed back.
        return {"state": "unknown", "reason": problem}
    return {"state": "value", "value": read.value}


def _finding(finding_id: str, severity: str, message: str, key: Optional[str] = None, value: Any = None) -> dict:
    finding: dict = {"id": finding_id, "severity": severity, "message": message}
    if key is not None:
        finding["key"] = key
    if value is not None:
        finding["value"] = value
    return finding


def _is_configured_unlimited(entry: dict) -> bool:
    return entry.get("state") == "value" and entry.get("value") is None


def evaluate(keys: dict) -> dict:
    """Pure evaluator over per-key results (as built by `_read_key`).
    Unit-testable without Hermes."""
    findings: list = []
    unknown_reasons: list = []
    required_not_read = False

    for key, _nullable, required in _SPECS:
        entry = keys.get(key) or {"state": "unknown", "reason": "not_collected"}
        if entry["state"] == "value":
            continue
        if required:
            required_not_read = True
            unknown_reasons.append(entry.get("reason") or entry["state"])
        elif entry["state"] == "unknown":
            findings.append(_finding(
                "budget.optional_key_unavailable", SEV_INFO,
                f"optional setting {key} could not be read ({entry.get('reason')}); it does not affect the overall status",
                key,
            ))

    if _is_configured_unlimited(keys.get(KEY_MAX_TURNS) or {}):
        findings.append(_finding(
            "budget.unlimited_turns", SEV_WARN,
            "agent.max_turns is explicitly null (unlimited); a looping agent run is bounded only by "
            "other limits such as a run time budget, provider limits or host limits. Hermes enforces this "
            "limit; OMES only reports it",
            KEY_MAX_TURNS,
        ))
    if _is_configured_unlimited(keys.get(KEY_RUN_BUDGET_SECONDS) or {}):
        findings.append(_finding(
            "budget.no_run_time_budget", SEV_WARN,
            "agent.run_budget_seconds is explicitly null (no wall-clock budget per run); Hermes enforces "
            "this limit, OMES only reports it",
            KEY_RUN_BUDGET_SECONDS,
        ))

    for key in (KEY_MAX_SUBAGENTS, KEY_MAX_WEB_SEARCHES):
        entry = keys.get(key) or {}
        if entry.get("state") == "value":
            findings.append(_finding(
                "budget.loop_cap_configured", SEV_INFO,
                f"{key} is {entry['value']} (per-turn cap enforced by Hermes)",
                key, entry["value"],
            ))

    findings.append(_finding(
        "budget.token_spend_unobservable", SEV_INFO,
        "token usage, spend and cost are not observable through any supported Hermes interface (no config key "
        "defines a token or spend ceiling, `hermes insights` has no JSON output, and `hermes usage --json` "
        "reports provider rate-limit windows through a network call that uses provider credentials); they are "
        "reported as unknown, never zero. OMES enforces no spend ceiling and never meters model calls",
    ))
    findings.append(_finding(
        "budget.policy_authority_awcms", SEV_INFO,
        "budget policy (per tenant, project, user or worker class) belongs to AWCMS; enforcement belongs to "
        "Hermes (turn, time, loop and delegation limits, provider limits) and infrastructure (cgroup limits). "
        "OMES reports configured evidence only (ADR-0032 rule 8)",
    ))

    if required_not_read:
        status = STATUS_UNKNOWN
    elif any(f["severity"] == SEV_WARN for f in findings):
        status = STATUS_WARN
    else:
        status = STATUS_OK

    reason_codes = sorted({f["id"] for f in findings} | {f"budget.required_key_{r}" for r in unknown_reasons})
    return {"status": status, "findings": findings, "reason_codes": reason_codes}


def collect(hermes_home: Optional[str] = None, timeout: Optional[float] = None) -> dict:
    keys = {key: _read_key(key, nullable, hermes_home, timeout) for key, nullable, _req in _SPECS}
    result = evaluate(keys)
    host = collect_host_limits(timeout)
    host_findings = _host_findings(host)
    compose = collect_compose_limits(timeout)
    extra = host_findings + _compose_findings(compose)
    result["findings"].extend(extra)
    result["reason_codes"] = sorted(set(result["reason_codes"]) | {f["id"] for f in extra})
    return {
        "check": "budget_posture",
        "status": result["status"],
        "scope": SCOPE,
        "scope_note": SCOPE_NOTE,
        "source": "hermes config get --json",
        "profile_home_override": bool(hermes_home),
        "observed_at": _now_iso(),
        "keys": keys,
        "usage": dict(USAGE_UNKNOWN),
        "host_limits": host,
        "compose_limits": compose,
        "related_checks": dict(RELATED_CHECKS),
        "findings": result["findings"],
        "reason_codes": result["reason_codes"],
    }


def run(argv: Optional[list] = None) -> dict:
    parser = argparse.ArgumentParser(prog="budget-posture")
    parser.add_argument("--json", action="store_true")
    parser.add_argument("--profile-home", default=None)
    args = parser.parse_args(argv)
    _ = args.json  # the bash caller decides human vs JSON rendering
    return collect(hermes_home=args.profile_home or None)


def main(argv: Optional[list] = None) -> int:
    result = run(argv)
    print(json.dumps(result))
    return EXIT_HEALTHY if result["status"] in (STATUS_OK, STATUS_WARN) else EXIT_NOT_HEALTHY


if __name__ == "__main__":
    sys.exit(main())
