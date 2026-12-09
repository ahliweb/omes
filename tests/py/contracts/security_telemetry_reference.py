"""tests/py/contracts/security_telemetry_reference.py - test-side reference checker for the
security telemetry contracts (issue #377, ADR-0037 rules 5a and 7; SIR-01, SIR-02,
SIR-09, SIR-10, SIR-13).

CONTRACT CHECKER ONLY, TEST-SIDE. ADR-0037 is PROPOSED (Gate 9 is not passed) and
the owner chose "contracts only" for #377, so this reference lives under tests/ and
is NOT imported by anything under lib/omes (same pattern as the other test-side
conformance references). It is not a collector, a sanitiser, an egress gate or a
detector. #380 may promote it into lib/ once the ADR is accepted. It exists so the contract set in
contracts/security-telemetry/v1/ has an executable reading of the rules that the
validator subset of JSON Schema cannot express (comparing two fields, comparing
with a clock): every other rule lives in the schemas themselves and is checked by
scripts/check-contracts.py.

Not implemented yet (tracked in #378, #379, #380): any producer, the active
sanitiser that rejects an event before it is stored or emitted, and the denied
access tests.

What `validate_record()` adds on top of the schema:

- Fail-closed major-version gate and a record_type -> schema dispatch (an unknown
  record_type is an error, never a pass).
- Forbidden field names at any depth (database content, query text, headers,
  bodies, raw log lines, raw addresses, file content, commands). The closed schema
  already rejects every unlisted key; this list names the reason and is also
  asserted against the schemas' own property names so a future edit cannot add
  one.
- Control characters in any string, and calendar-invalid timestamps (the schema
  only checks the `Z` shape; `2026-02-31T...` matches it).
- Timestamp skew (`MAX_CLOCK_SKEW_SECONDS`, the same 300 s as the signed worker
  request window) and staleness: a record that claims `freshness: live` while its
  `observed_at` is older than the caller's `max_age_seconds`, or that is dated in
  the future, is rejected. `now` and `max_age_seconds` are parameters; there is no
  clock and no default window here (the window is policy, not contract).
- Scope: every reference carries the pointed-to record's tenant and host, which must
  equal the referencing record's (mixed-tenant rejection, SIR-13).
- Consistency a status field would otherwise hide: `status: ok` is never reported
  with unknown or reachable isolation, a revoked or expired scope, an expired policy
  or a canary that did not pass; `unknown` is never promoted to a healthy value.
- Egress reason codes must be members of the existing evaluator's pinned
  `REASON_CODES` (no second vocabulary).

Pure: no I/O besides loading the checked-in schemas, no clock, no network.
Standard library only (ADR-0012).
"""
from __future__ import annotations

import datetime
import re
import sys
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[3]
PY_ROOT = REPO_ROOT / "lib" / "omes" / "py"
if str(PY_ROOT) not in sys.path:
    sys.path.insert(0, str(PY_ROOT))

from jobs import schema as schema_mod  # noqa: E402
from observability import envelope as envelope_mod  # noqa: E402
from privacy import egress_policy  # noqa: E402

CONTRACT_DIR = REPO_ROOT / "contracts" / "security-telemetry" / "v1"

#: record_type -> schema name (file `<name>.schema.json` in CONTRACT_DIR).
SCHEMA_BY_RECORD_TYPE: dict[str, str] = {
    "security_event": "security-event",
    "security_finding": "security-finding",
    "collector_posture": "collector-posture",
    "privacy_evidence": "privacy-evidence",
    "recommendation": "recommendation",
    "reference_provenance": "reference-provenance",
}

#: Largest accepted distance between two timestamps of one record, and between a
#: record and the caller's clock. Same value as the signed worker request window
#: (docs/jobs.md; contracts/README.md `OMES-WORKER-SIG-V1`).
MAX_CLOCK_SKEW_SECONDS = 300

#: Field names that would open a database-content, query, credential, header, body,
#: raw-address, file-content, free-text or command channel. Compared
#: case-insensitively with the exact key at any depth. Includes the Control Center
#: guard C1 keys.
FORBIDDEN_FIELD_NAMES = frozenset({
    # C1 (command smuggling)
    "command", "cmd", "shell", "script", "exec", "argv", "shell_command", "raw_command",
    # database content, queries and connection material
    "sql", "query", "queries", "query_string", "querystring", "statement", "row", "rows", "db_row", "db_rows",
    "record_content", "table", "schema_dump", "database", "db", "dsn", "connection_string", "database_url", "db_url",
    "db_user", "db_password",
    # HTTP content and identifying metadata
    "body", "request_body", "response_body", "payload", "post_data", "uri", "url_path", "path_literal", "request_uri",
    "headers", "request_headers", "response_headers", "cookie", "cookies", "authorization", "auth_header",
    "user_agent", "referer", "referrer", "session", "session_id",
    # raw logs and files
    "raw", "raw_line", "raw_lines", "log_line", "log_lines", "line", "lines", "message", "file_content", "file_contents",
    "content", "contents", "text", "narrative", "description", "title", "hypothesis",
    # raw network identity and accounts
    "ip", "ip_address", "source_ip", "client_ip", "remote_addr", "remote_ip", "address", "username", "user_name", "user",
    "account", "email",
    # model material and credentials
    "prompt", "transcript", "reasoning", "chain_of_thought", "tool_args", "tool_result", "token", "secret", "password",
    "credential", "api_key", "private_key",
})

_CONTROL_CHAR_RE = re.compile(r"[\x00-\x1f\x7f]")

#: Keys whose string value is a timestamp (checked for calendar validity at any depth).
_TIMESTAMP_KEYS = frozenset({
    "observed_at", "source_timestamp", "collected_at", "retrieved_at", "policy_expires_at", "expires_at",
    "scope_expires_at", "last_collected_at", "reviewed_at", "first_source_timestamp", "last_source_timestamp",
    "start", "end",
})

_schema_cache: dict[str, dict[str, Any]] = {}


def load_schema(name: str) -> dict[str, Any]:
    """Loads and subset-checks `contracts/security-telemetry/v1/<name>.schema.json`."""
    if name not in _schema_cache:
        schema = schema_mod.load_json(CONTRACT_DIR / f"{name}.schema.json")
        schema_mod.validate_schema(schema)
        _schema_cache[name] = schema
    return _schema_cache[name]


def scan_forbidden(node: Any, path: str = "$") -> list[str]:
    """Forbidden field names at any depth, plus the repo's shared raw-secret scan."""
    errors: list[str] = []

    def walk(value: Any, where: str) -> None:
        if isinstance(value, dict):
            for key, child in value.items():
                if isinstance(key, str) and key.lower() in FORBIDDEN_FIELD_NAMES:
                    errors.append(
                        f"{where}.{key}: forbidden field; telemetry contracts carry enums, counters and bounded "
                        "identifiers only, never database content, queries, credentials, bodies, raw log lines, "
                        "raw addresses, file content or commands"
                    )
                walk(child, f"{where}.{key}")
        elif isinstance(value, list):
            for index, child in enumerate(value):
                walk(child, f"{where}[{index}]")

    walk(node, path)
    errors.extend(schema_mod.scan_for_raw_secrets(node, path))
    return _unique(errors)


def forbidden_schema_property_names(schema: Any) -> list[str]:
    """Property names declared anywhere in a schema that are on the forbidden list."""
    found: list[str] = []

    def walk(node: Any) -> None:
        if isinstance(node, dict):
            props = node.get("properties")
            if isinstance(props, dict):
                for key in props:
                    if key.lower() in FORBIDDEN_FIELD_NAMES:
                        found.append(key)
            for value in node.values():
                walk(value)
        elif isinstance(node, list):
            for item in node:
                walk(item)

    walk(schema)
    return sorted(set(found))


def _unique(items: list[str]) -> list[str]:
    seen: set[str] = set()
    out: list[str] = []
    for item in items:
        if item not in seen:
            seen.add(item)
            out.append(item)
    return out


def _walk_strings(node: Any, path: str = "$"):
    if isinstance(node, dict):
        for key, value in node.items():
            yield from _walk_strings(value, f"{path}.{key}")
    elif isinstance(node, list):
        for index, value in enumerate(node):
            yield from _walk_strings(value, f"{path}[{index}]")
    elif isinstance(node, str):
        yield path, node


def _walk_timestamps(node: Any, path: str = "$"):
    if isinstance(node, dict):
        for key, value in node.items():
            if key in _TIMESTAMP_KEYS and isinstance(value, str):
                yield f"{path}.{key}", value
            else:
                yield from _walk_timestamps(value, f"{path}.{key}")
    elif isinstance(node, list):
        for index, value in enumerate(node):
            yield from _walk_timestamps(value, f"{path}[{index}]")


def _parse(record: dict[str, Any], key: str) -> datetime.datetime | None:
    value = record.get(key)
    if not isinstance(value, str):
        return None
    try:
        return envelope_mod.parse_timestamp(value)
    except ValueError:
        return None


def _seconds(delta: datetime.timedelta) -> float:
    return delta.total_seconds()


def _check_time(record: dict[str, Any], now: datetime.datetime, max_age_seconds: int) -> list[str]:
    errors: list[str] = []
    observed = _parse(record, "observed_at")
    source = _parse(record, "source_timestamp")
    collected = _parse(record, "collected_at")
    skew = datetime.timedelta(seconds=MAX_CLOCK_SKEW_SECONDS)
    if observed is not None:
        if observed > now + skew:
            errors.append(f"$.observed_at: {record['observed_at']!r} is in the future beyond the {MAX_CLOCK_SKEW_SECONDS}s skew limit")
        if record.get("freshness") == "live" and _seconds(now - observed) > max_age_seconds:
            errors.append(
                f"$.freshness: 'live' but observed_at {record['observed_at']!r} is older than {max_age_seconds}s; "
                "a stale record must say `stale` or `unknown`, never `live`"
            )
        if source is not None and source > observed + skew:
            errors.append(f"$.source_timestamp: {record['source_timestamp']!r} is later than observed_at beyond the {MAX_CLOCK_SKEW_SECONDS}s skew limit")
        if collected is not None and collected > observed + skew:
            errors.append(f"$.collected_at: {record['collected_at']!r} is later than observed_at beyond the {MAX_CLOCK_SKEW_SECONDS}s skew limit")
        retrieved = _parse(record, "retrieved_at")
        if retrieved is not None and retrieved > observed + skew:
            errors.append(f"$.retrieved_at: {record['retrieved_at']!r} is later than observed_at beyond the {MAX_CLOCK_SKEW_SECONDS}s skew limit")
    return errors


def _check_refs(record: dict[str, Any], key: str) -> list[str]:
    errors: list[str] = []
    refs = record.get(key)
    if not isinstance(refs, list):
        return errors
    for index, ref in enumerate(refs):
        if not isinstance(ref, dict):
            continue
        if ref.get("tenant_id") != record.get("tenant_id"):
            errors.append(
                f"$.{key}[{index}].tenant_id: {ref.get('tenant_id')!r} differs from the record's tenant "
                f"{record.get('tenant_id')!r}; mixed-tenant references are rejected"
            )
        if "host_id" in record and ref.get("host_id") != record.get("host_id"):
            errors.append(
                f"$.{key}[{index}].host_id: {ref.get('host_id')!r} differs from the record's host "
                f"{record.get('host_id')!r}; a record references one host only"
            )
    return errors


def _check_finding(record: dict[str, Any], now: datetime.datetime) -> list[str]:
    errors = _check_refs(record, "evidence_refs")
    window = record.get("evidence_window")
    if isinstance(window, dict):
        first = _parse(window, "first_source_timestamp")
        last = _parse(window, "last_source_timestamp")
        if first is not None and last is not None and first > last:
            errors.append("$.evidence_window: first_source_timestamp is later than last_source_timestamp")
    integrity = record.get("integrity")
    if isinstance(integrity, dict):
        expires = _parse(integrity, "expires_at")
        if expires is not None and expires < now and integrity.get("comparison") in ("changed", "unchanged"):
            errors.append(
                "$.integrity: the comparison result has expired; an expired integrity result is `unknown`, "
                f"never {integrity.get('comparison')!r}"
            )
    return errors


def _check_posture(record: dict[str, Any], now: datetime.datetime) -> list[str]:
    errors: list[str] = []
    grant = record.get("scope_grant") if isinstance(record.get("scope_grant"), dict) else {}
    isolation = record.get("isolation") if isinstance(record.get("isolation"), dict) else {}
    state = record.get("collector_state")
    if grant.get("state") in ("expired", "revoked") and state in ("running", "degraded"):
        errors.append(
            f"$.collector_state: {state!r} although the scope grant is {grant.get('state')!r}; "
            "revoked or expired scope stops collection"
        )
    if record.get("status") == "ok":
        problems: list[str] = []
        if state != "running":
            problems.append(f"collector_state={state!r}")
        if grant.get("state") != "authorized":
            problems.append(f"scope_grant.state={grant.get('state')!r}")
        if isolation.get("runs_as_non_root") != "yes":
            problems.append(f"isolation.runs_as_non_root={isolation.get('runs_as_non_root')!r}")
        for key in ("database_client_reachable", "database_route_reachable", "database_file_readable",
                    "container_runtime_socket_reachable"):
            if isolation.get(key) != "denied":
                problems.append(f"isolation.{key}={isolation.get(key)!r}")
        expires = _parse(record, "policy_expires_at")
        if expires is None:
            problems.append("policy_expires_at=null")
        elif expires < now:
            problems.append("policy expired (policy_expires_at is in the past)")
        if record.get("freshness") != "live":
            problems.append(f"freshness={record.get('freshness')!r}")
        if problems:
            errors.append("$.status: 'ok' is not allowed while " + "; ".join(problems) + " (unknown is never healthy)")
    return errors


def _check_privacy(record: dict[str, Any]) -> list[str]:
    errors: list[str] = []
    by_reason = record.get("rejected_by_reason")
    total = record.get("rejected_total")
    if isinstance(by_reason, dict) and isinstance(total, int):
        counted = sum(v for v in by_reason.values() if isinstance(v, int))
        if counted != total:
            errors.append(f"$.rejected_total: {total} does not equal the sum of rejected_by_reason ({counted})")
    window = record.get("window")
    if isinstance(window, dict):
        start, end = _parse(window, "start"), _parse(window, "end")
        if start is not None and end is not None and start > end:
            errors.append("$.window: start is later than end")
    codes = record.get("egress_reason_codes")
    if isinstance(codes, list):
        for index, code in enumerate(codes):
            if code not in egress_policy.REASON_CODES:
                errors.append(f"$.egress_reason_codes[{index}]: {code!r} is not one of the existing pinned egress reason codes")
    canary = record.get("canary_run")
    if record.get("status") == "ok" and isinstance(canary, dict) and canary.get("state") != "passed":
        errors.append(f"$.status: 'ok' is not allowed while canary_run.state is {canary.get('state')!r}; not_run and unknown are never passed")
    return errors


def validate_record(record: Any, *, now: datetime.datetime, max_age_seconds: int) -> list[str]:
    """Validates one record. Returns error strings (empty means valid). Never raises
    for a bad record. `now` must be an aware UTC datetime; `max_age_seconds` is the
    caller's freshness window (policy, not contract)."""
    if now.tzinfo is None:
        raise ValueError("now must be timezone-aware (UTC)")
    errors = envelope_mod.check_major_version(record)
    if errors:
        return errors
    record_type = record.get("record_type")
    schema_name = SCHEMA_BY_RECORD_TYPE.get(record_type) if isinstance(record_type, str) else None
    if schema_name is None:
        return [f"$.record_type: {record_type!r} is not a known security telemetry record type (fail closed)"]

    errors = list(scan_forbidden(record))
    errors.extend(schema_mod.validate(record, load_schema(schema_name)))
    for path, value in _walk_strings(record):
        if _CONTROL_CHAR_RE.search(value):
            errors.append(f"{path}: control characters are not allowed")
    for path, value in _walk_timestamps(record):
        try:
            envelope_mod.parse_timestamp(value)
        except ValueError:
            errors.append(f"{path}: {value!r} is not a valid UTC RFC 3339 timestamp")

    errors.extend(_check_time(record, now, max_age_seconds))
    if record_type == "security_finding":
        errors.extend(_check_finding(record, now))
    elif record_type == "recommendation":
        errors.extend(_check_refs(record, "finding_refs"))
    elif record_type == "collector_posture":
        errors.extend(_check_posture(record, now))
    elif record_type == "privacy_evidence":
        errors.extend(_check_privacy(record))
    return _unique(errors)
