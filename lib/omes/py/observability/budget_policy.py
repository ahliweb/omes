"""lib/omes/py/observability/budget_policy.py - validation and pure evaluation of the
AWCMS budget-policy and budget-usage-record contracts (issue #359, ADR-0032 rule 8).

THIS IS NOT A METER, A ROUTER OR A BUDGET DECISION ENGINE. AWCMS decides the
budget; Hermes routes models and enforces turn, time, loop and delegation
limits; infrastructure enforces cgroup limits. OMES has no supported source of
model usage and records none. This module only

1. validates a policy or a usage record that an authority supplied, and
2. evaluates a supplied policy against supplied usage records and a supplied
   concurrency count, so that OMES's OWN host-side admission (the limits whose
   `enforcing_authority` is `omes`, today only `concurrency`) can read the
   policy. Every other limit is reported as evidence with `enforced_here:
   false`; a crossed `hard_deny` limit of another authority is reported, never
   enforced by OMES.

It is pure: no I/O besides loading the checked-in schemas, no clock (`now` is a
parameter), no network, nothing stored. It is not wired into the job store, the
worker or any CLI: Not implemented yet (tracked in #359): usage intake from a
real source, AWCMS consumption of the contract, and a scoped emergency stop.

Contracts: contracts/budget/v1/budget-policy.schema.json and
budget-usage-record.schema.json, validated with the repo's stdlib validator
(jobs/schema.py). The major-version gate, forbidden field-name scan and
timestamp parser are reused from `observability.envelope`.

Rules (`evaluate`):

- Result decisions: `deny` > `unavailable` > `warn` > `allow`.
- An expired policy is `unavailable` (POLICY_EXPIRED); it is never a basis for
  allow. A `concurrency` limit needs a lease: a missing lease is `unavailable`
  (LEASE_MISSING), an expired lease is `deny` (LEASE_EXPIRED), a lease whose
  `holder_id` is not the requesting holder is `deny` (LEASE_HOLDER_MISMATCH).
  An unknown in-flight count is `unavailable` (CONCURRENCY_UNKNOWN), never 0.
- Usage with no record, or only `unknown` records, is `unknown`, never 0. A
  `hard_deny` usage limit with unknown usage is `unavailable`
  (USAGE_UNKNOWN); a `soft_warning` one is `warn`. A known lower bound that
  already crosses a limit is enough to cross it.
- Records are de-duplicated by `usage_id`. A retry chain (records linked by
  `retry_of`) is counted ONCE: a chain with an `exact` record counts the latest
  exact amount; a chain with only `estimated` or `ambiguous` records counts the
  largest single amount and is marked ambiguous, never the sum of attempts.
- Records for another policy, tenant or scope, or with an inconsistent shape
  (a number with source `none` or confidence `none`, `unknown` with a number
  confidence, a kind/unit mismatch), are rejected, not counted.
"""
from __future__ import annotations

import datetime
import re
import sys
from pathlib import Path
from typing import Any, Iterable, Optional

REPO_ROOT = Path(__file__).resolve().parent.parent.parent.parent.parent
PY_ROOT = REPO_ROOT / "lib" / "omes" / "py"
if str(PY_ROOT) not in sys.path:
    sys.path.insert(0, str(PY_ROOT))

from jobs import schema as schema_mod  # noqa: E402
from observability import envelope  # noqa: E402

CONTRACT_DIR = REPO_ROOT / "contracts" / "budget" / "v1"
POLICY_SCHEMA_PATH = CONTRACT_DIR / "budget-policy.schema.json"
USAGE_SCHEMA_PATH = CONTRACT_DIR / "budget-usage-record.schema.json"

PRECEDENCE = ("deny", "unavailable", "warn", "allow")
_RANK = {name: index for index, name in enumerate(PRECEDENCE)}

#: limit kind -> the only unit it may carry.
KIND_UNITS = {
    "model_tokens": "token",
    "model_cost": "usd_micro",
    "turns": "count",
    "run_seconds": "second",
    "tool_calls": "count",
    "concurrency": "task",
    "memory_bytes": "byte",
    "cpu_millicores": "millicore",
    "pids": "task",
}
USAGE_KINDS = frozenset({"model_tokens", "model_cost", "turns", "run_seconds", "tool_calls"})

_CONTROL_CHAR_RE = re.compile(r"[\x00-\x1f\x7f]")
_schemas: dict[str, dict[str, Any]] = {}


def _load(name: str, path: Path) -> dict[str, Any]:
    if name not in _schemas:
        schema = schema_mod.load_json(path)
        schema_mod.validate_schema(schema)
        _schemas[name] = schema
    return _schemas[name]


def _control_chars(node: Any, path: str) -> list[str]:
    errors: list[str] = []
    if isinstance(node, str):
        if _CONTROL_CHAR_RE.search(node):
            errors.append(f"{path}: control characters are not allowed")
    elif isinstance(node, dict):
        for key, value in node.items():
            errors.extend(_control_chars(value, f"{path}.{key}"))
    elif isinstance(node, list):
        for index, item in enumerate(node):
            errors.extend(_control_chars(item, f"{path}[{index}]"))
    return errors


def _timestamps(doc: dict, fields: Iterable[tuple[str, Any]]) -> tuple[dict[str, datetime.datetime], list[str]]:
    parsed: dict[str, datetime.datetime] = {}
    errors: list[str] = []
    for path, value in fields:
        if value is None:
            continue
        try:
            parsed[path] = envelope.parse_timestamp(value)
        except ValueError as exc:
            errors.append(f"{path}: {exc}")
    return parsed, errors


def _base_errors(doc: Any, schema: dict[str, Any]) -> list[str]:
    errors = envelope.check_major_version(doc)
    if errors:
        return errors
    errors = list(envelope.scan_forbidden(doc))
    errors.extend(schema_mod.validate(doc, schema))
    errors.extend(_control_chars(doc, "$"))
    return errors


def validate_policy(policy: Any) -> list[str]:
    """Error strings (empty means valid). Fail-closed; never raises for a bad
    policy."""
    errors = _base_errors(policy, _load("policy", POLICY_SCHEMA_PATH))
    if errors or not isinstance(policy, dict):
        return errors
    parsed, ts_errors = _timestamps(policy, (
        ("$.issued_at", policy.get("issued_at")),
        ("$.expires_at", policy.get("expires_at")),
        ("$.lease.issued_at", (policy.get("lease") or {}).get("issued_at")),
        ("$.lease.expires_at", (policy.get("lease") or {}).get("expires_at")),
    ))
    errors.extend(ts_errors)
    if "$.issued_at" in parsed and "$.expires_at" in parsed and parsed["$.expires_at"] <= parsed["$.issued_at"]:
        errors.append("$.expires_at: must be after issued_at")
    if "$.lease.issued_at" in parsed and "$.lease.expires_at" in parsed \
            and parsed["$.lease.expires_at"] <= parsed["$.lease.issued_at"]:
        errors.append("$.lease.expires_at: must be after the lease issued_at")
    kinds: list[str] = []
    for index, limit in enumerate(policy.get("limits") or []):
        kind = limit.get("kind")
        if KIND_UNITS.get(kind) != limit.get("unit"):
            errors.append(f"$.limits[{index}].unit: kind {kind!r} requires unit {KIND_UNITS.get(kind)!r}")
        if kind in kinds:
            errors.append(f"$.limits[{index}].kind: duplicate limit for kind {kind!r}")
        kinds.append(kind)
    if "concurrency" in kinds and "lease" not in policy:
        errors.append("$.lease: required when a concurrency limit is present")
    scope = policy.get("scope") or {}
    if scope.get("kind") == "tenant" and "parent" in scope:
        errors.append("$.scope.parent: a tenant scope has no parent")
    return errors


def validate_usage(record: Any) -> list[str]:
    """Error strings (empty means valid) for one usage record."""
    errors = _base_errors(record, _load("usage", USAGE_SCHEMA_PATH))
    if errors or not isinstance(record, dict):
        return errors
    _parsed, ts_errors = _timestamps(record, (("$.observed_at", record.get("observed_at")),))
    errors.extend(ts_errors)
    kind, unit = record.get("kind"), record.get("unit")
    if KIND_UNITS.get(kind) != unit:
        errors.append(f"$.unit: kind {kind!r} requires unit {KIND_UNITS.get(kind)!r}")
    amount, source, confidence = record.get("amount"), record.get("source"), record.get("confidence")
    if amount == "unknown":
        if confidence != "none":
            errors.append("$.confidence: an unknown amount must have confidence 'none'")
    else:
        if source == "none":
            errors.append("$.source: a numeric amount must name a real source, not 'none'")
        if confidence == "none":
            errors.append("$.confidence: a numeric amount cannot have confidence 'none'")
    if record.get("retry_of") == record.get("usage_id"):
        errors.append("$.retry_of: a record cannot be a retry of itself")
    if "retry_of" in record and "attempt" in record and record["attempt"] < 2:
        errors.append("$.attempt: a retry must have attempt 2 or higher")
    return errors


def _aggregate(records: list[dict]) -> dict:
    """Per-kind usage with retry chains counted once. Returns
    {"state": "unknown"|"partial"|"known", "amount": int|None,
    "ambiguous": bool, "chains": n}. `amount` is a lower bound when partial."""
    by_id: dict[str, dict] = {}
    for record in records:  # de-duplicate by usage_id; the first wins
        by_id.setdefault(record["usage_id"], record)

    def root(record: dict) -> str:
        seen = set()
        current = record
        while current.get("retry_of") and current["usage_id"] not in seen:
            seen.add(current["usage_id"])
            parent = by_id.get(current["retry_of"])
            if parent is None:
                return current["retry_of"]
            current = parent
        return current["usage_id"]

    chains: dict[str, list[dict]] = {}
    for record in by_id.values():
        chains.setdefault(root(record), []).append(record)

    total = 0
    unknown_chains = 0
    ambiguous = False
    for members in chains.values():
        numeric = [r for r in members if r["amount"] != "unknown"]
        if not numeric:
            unknown_chains += 1
            continue
        exact = [r for r in numeric if r["confidence"] == "exact"]
        if exact:
            latest = max(exact, key=lambda r: (envelope.parse_timestamp(r["observed_at"]), r.get("attempt", 1), r["usage_id"]))
            total += latest["amount"]
        else:
            total += max(r["amount"] for r in numeric)  # never the sum of attempts
            ambiguous = True
    if not chains or (unknown_chains == len(chains)):
        return {"state": "unknown", "amount": None, "ambiguous": False, "chains": len(chains)}
    state = "partial" if unknown_chains else "known"
    return {"state": state, "amount": total, "ambiguous": ambiguous, "chains": len(chains)}


def _matches(policy: dict, record: dict) -> bool:
    return (record.get("policy_id") == policy["policy_id"]
            and record.get("tenant_id") == policy["tenant_id"]
            and record.get("scope") == {"kind": policy["scope"]["kind"], "id": policy["scope"]["id"]})


def _worse(a: str, b: str) -> str:
    return a if _RANK[a] <= _RANK[b] else b


def evaluate(policy: Any, usage_records: Iterable[Any], now: datetime.datetime,
             concurrency_in_use: Optional[int] = None, holder_id: Optional[str] = None) -> dict:
    """Evaluate a policy against supplied evidence. Never raises for bad input:
    an invalid policy is `unavailable` with reason POLICY_INVALID. The input is
    not mutated and the result does not depend on record order."""
    errors = validate_policy(policy)
    if errors:
        return {"decision": "unavailable", "reason_codes": ["POLICY_INVALID"], "errors": errors,
                "limits": [], "usage": {}, "rejected_usage": []}
    if now.tzinfo is None:
        raise ValueError("now must be timezone-aware")

    decision = "allow"
    reasons: list[str] = []
    results: list[dict] = []

    def add(reason: str, level: str) -> None:
        nonlocal decision
        decision = _worse(decision, level)
        if reason not in reasons:
            reasons.append(reason)

    if envelope.parse_timestamp(policy["expires_at"]) <= now:
        add("POLICY_EXPIRED", "unavailable")

    accepted: dict[str, list[dict]] = {}
    rejected: list[dict] = []
    for index, record in enumerate(usage_records):
        problems = validate_usage(record)
        if not problems and not _matches(policy, record):
            problems = ["record belongs to another policy, tenant or scope"]
        if problems:
            rejected.append({"index": index, "usage_id": record.get("usage_id") if isinstance(record, dict) else None,
                             "errors": problems})
            continue
        accepted.setdefault(record["kind"], []).append(record)
    usage = {kind: _aggregate(accepted.get(kind, [])) for kind in sorted(USAGE_KINDS)}

    for limit in policy["limits"]:
        kind = limit["kind"]
        enforced_here = limit["enforcing_authority"] == "omes"
        hard = limit["enforcement"] == "hard_deny"
        code = limit.get("reason_code") or ("BUDGET_" + kind.upper() + "_EXCEEDED")
        item = {"kind": kind, "enforcement": limit["enforcement"], "enforcing_authority": limit["enforcing_authority"],
                "enforced_here": enforced_here, "state": "within_limit", "reason_code": None}
        level = "allow"
        reason = None
        if kind == "concurrency":
            lease = policy.get("lease")
            if lease is None:
                level, reason, item["state"] = "unavailable", "LEASE_MISSING", "unknown"
            elif envelope.parse_timestamp(lease["expires_at"]) <= now:
                level, reason, item["state"] = "deny", "LEASE_EXPIRED", "lease_expired"
            elif holder_id is not None and holder_id != lease["holder_id"]:
                level, reason, item["state"] = "deny", "LEASE_HOLDER_MISMATCH", "lease_holder_mismatch"
            elif concurrency_in_use is None or isinstance(concurrency_in_use, bool) or concurrency_in_use < 0:
                level, reason, item["state"] = "unavailable", "CONCURRENCY_UNKNOWN", "unknown"
            else:
                ceiling = min(limit["value"], lease["max_concurrency"])
                item["in_use"] = concurrency_in_use
                item["ceiling"] = ceiling
                if concurrency_in_use >= ceiling:
                    level, reason, item["state"] = ("deny" if hard else "warn"), code, "limit_reached"
        elif kind in USAGE_KINDS:
            agg = usage[kind]
            item["usage"] = dict(agg)
            if agg["state"] == "unknown":
                level, reason, item["state"] = ("unavailable" if hard else "warn"), "USAGE_UNKNOWN", "unknown"
            else:
                amount = agg["amount"]
                if amount >= limit["value"]:
                    level, reason, item["state"] = ("deny" if hard else "warn"), code, "limit_reached"
                elif "warn_at_percent" in limit and amount * 100 >= limit["value"] * limit["warn_at_percent"]:
                    level, reason, item["state"] = "warn", code, "warn_threshold"
                elif agg["state"] == "partial" and hard:
                    level, reason, item["state"] = "unavailable", "USAGE_PARTIAL", "partial"
        else:
            # Host cgroup limits are enforced and read elsewhere (the kernel,
            # `omes health budget`); there is nothing to evaluate here.
            item["state"] = "not_evaluated_here"
        if reason:
            item["reason_code"] = reason
            add(reason, level)
        results.append(item)

    return {"decision": decision, "reason_codes": reasons, "limits": results, "usage": usage,
            "rejected_usage": rejected}
