"""lib/omes/py/jobs/store.py - the durable job record store and state
machine for `omes job` (issue #90).

See docs/jobs.md for the design this module implements: the operation
allowlist, the state machine and its validation table, the approval
policy, idempotency, and tenant-scope enforcement. Stdlib only
(ADR-0012).
"""
from __future__ import annotations

import json
import os
import re
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Iterable

from . import audit, correlation, decisions, paths

SCHEMA_VERSION = 1

# Mirrors contracts/control-center/v1/deployment.request.schema.json's
# `backup_id`/`rollback_ref` pattern exactly: must start with an
# alphanumeric character, so a value can never be mistaken for a CLI
# option (e.g. "--yes", "-rf") once it is placed into an argv list after
# a flag like `--from` (runner.py's build_argv). The schema already
# rejects this at `omes job submit` time; this constant lets runner.py
# re-check the SAME rule against a job record immediately before
# execution, so a record loaded from disk - however it got there - is
# never trusted just because it is sitting in the job store.
SAFE_ARGV_VALUE_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.:-]{0,127}$")


class UnsafeArgvValueError(Exception):
    """Raised when a job record field that will be placed into a
    `bin/omes` argv does not match SAFE_ARGV_VALUE_RE - most importantly,
    when it looks like a CLI option (starts with "-"). This must never
    happen for a record that passed schema validation at submit time;
    it exists as a second, independent gate directly at execution time."""

    def __init__(self, field: str, value: Any):
        super().__init__(f"{field}={value!r} does not look like a safe argv value (rejected before execution)")
        self.field = field
        self.value = value


def require_safe_argv_value(field: str, value: Any) -> str:
    """Returns `value` unchanged if it is a string matching
    SAFE_ARGV_VALUE_RE; raises UnsafeArgvValueError otherwise. Called by
    runner.py immediately before any record-derived value is appended to
    a `bin/omes` argv."""
    if not isinstance(value, str) or not SAFE_ARGV_VALUE_RE.match(value):
        raise UnsafeArgvValueError(field, value)
    return value

# The 12-operation allowlist. This MUST stay in sync with
# contracts/control-center/v1/deployment.request.schema.json's `operation`
# enum (tests/py/jobs/test_store.py asserts the two match) - #89 owns the
# wire contract, this module owns what OMES actually does with it.
OPERATIONS = (
    "preflight",
    "install",
    "configure",
    "start",
    "stop",
    "restart",
    "update",
    "status",
    "health_resources",
    "backup",
    "restore",
    "rollback",
)

STATES = (
    "queued",
    "approved",
    "running",
    "succeeded",
    "failed",
    "cancelled",
    "expired",
    "rolled_back",
)

TERMINAL_STATES = frozenset({"succeeded", "failed", "cancelled", "expired", "rolled_back"})

# Validation table (docs/jobs.md "State machine"): the only transitions
# `apply_transition` accepts, other than the special retry re-entry from
# `failed` handled separately in runner.py (a retryable failure may run
# again while attempts remain, which is not a generic "failed is not
# terminal" rule - it is retry policy, kept out of this table on purpose
# so the table stays a true description of *state* reachability, not of
# retry policy).
TRANSITIONS: dict[str, frozenset[str]] = {
    "queued": frozenset({"approved", "cancelled", "expired"}),
    "approved": frozenset({"running", "cancelled", "expired"}),
    # `running -> cancelled` is reachable ONLY through cancel.cancel_running()
    # (issue #395), after the recorded executor was proven stopped; nothing in
    # runner.py or reconcile.py uses it.
    "running": frozenset({"succeeded", "failed", "rolled_back", "cancelled"}),
    "succeeded": frozenset(),
    "failed": frozenset({"running"}),  # retry re-entry only; runner.py gates this on error.retryable and attempts
    "cancelled": frozenset(),
    "expired": frozenset(),
    "rolled_back": frozenset(),
}

# Operations that require an explicit `omes job approve` before `run`,
# unless the operation name is listed in OMES_JOBS_AUTO_APPROVE
# (docs/jobs.md "Approval policy"). `configure` is included because OMES
# cannot yet distinguish a benign configuration change from an
# uninstall-like one; the conservative default is to require approval for
# every `configure` job until that distinction exists.
DESTRUCTIVE_OPERATIONS = frozenset({"restore", "rollback", "stop", "configure"})

# `health_resources` (issue #404) is a read-only capacity snapshot, like `status`.
DEFAULT_AUTO_APPROVE = frozenset({"preflight", "status", "health_resources", "backup"})

DEFAULT_TTL_SECONDS = 3600
DEFAULT_MAX_ATTEMPTS = 3


class JobsError(Exception):
    """Base class for job-store errors."""


class UnknownJobError(JobsError):
    pass


class InvalidCorrelationError(JobsError):
    """An inbound correlation/trace identifier is malformed (issue #356).
    Raised before anything is written; the message never echoes the value."""


class InvalidTransitionError(JobsError):
    def __init__(self, from_state: str, to_state: str):
        super().__init__(f"invalid transition: {from_state!r} -> {to_state!r}")
        self.from_state = from_state
        self.to_state = to_state


class ApprovalRequiredError(JobsError):
    pass


class CrossTenantError(JobsError):
    pass


class TenantNotConfiguredError(CrossTenantError):
    """No local tenant is configured, so no request can be tenant-scoped.
    Subclasses CrossTenantError so every existing `except CrossTenantError`
    handler stays fail-closed (issue #279)."""


class ValidationFailedError(JobsError):
    pass


class PolicyDeniedError(JobsError):
    """The composed policy decision is `deny` (issue #358). `reason_code`
    is the closed winning code; the message never echoes request values."""

    def __init__(self, reason_code: str, authority: str | None):
        super().__init__(f"policy decision deny ({reason_code}) by {authority or 'unknown authority'}")
        self.reason_code = reason_code
        self.authority = authority


class PolicyUnavailableError(JobsError):
    """The composed policy decision is `unavailable` (stale or unknown
    evidence, missing required authority, invalid or mixed-tenant decisions):
    never treated as allow (issue #358, fail closed)."""

    def __init__(self, reason_code: str):
        super().__init__(f"policy decision unavailable ({reason_code}); failing closed")
        self.reason_code = reason_code


def now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def now_stamp() -> str:
    return datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")


def make_job_id(idempotency_key: str, stamp: str | None = None) -> str:
    import hashlib

    digest = hashlib.sha256(idempotency_key.encode("utf-8")).hexdigest()[:12]
    return f"job-{digest}-{stamp or now_stamp()}"


def atomic_write_json(path: Path, data: dict[str, Any]) -> None:
    """Copied (not imported) from lib/omes/py/content/jobs.py's helper of
    the same name - see audit.py's module docstring for why packages copy
    this small helper instead of importing across each other."""
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=".tmp-", suffix=".json", dir=str(path.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(data, fh, indent=2, sort_keys=True)
            fh.write("\n")
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp_name, path)
    except BaseException:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        raise


def local_tenant_id() -> str | None:
    return os.environ.get("OMES_JOBS_TENANT_ID") or None


def local_server_id() -> str | None:
    return os.environ.get("OMES_JOBS_SERVER_ID") or None


def resolve_local_tenant(enrolled_tenant_id: str | None = None, action: str = "submitting jobs") -> str:
    """The single resolver for the effective local tenant (issues #279, #318).

    Precedence: `enrolled_tenant_id` when the caller has one (the pull worker
    passes its enrolled credentials' tenant), otherwise OMES_JOBS_TENANT_ID.
    An unset or empty value of either counts as "not set". If neither
    yields a tenant this raises TenantNotConfiguredError (default-deny):
    there is no implicit "any tenant is fine" mode. `action` only words the
    error message. Used by both `submit()` and `assert_record_in_local_scope()`
    so the two paths cannot drift."""
    tenant = enrolled_tenant_id or local_tenant_id()
    if tenant is None:
        raise TenantNotConfiguredError(
            "no local tenant configured: set OMES_JOBS_TENANT_ID (or enroll the "
            f"pull worker with 'omes worker enroll --tenant') before {action}"
        )
    return tenant


def assert_record_in_local_scope(record: dict[str, Any], *, enrolled_tenant_id: str | None = None) -> None:
    """Same default-deny tenant/server scope rule `submit()` applies to a
    request, applied to an existing job record (used by orphan
    reconciliation, issues #271/#318). The local tenant comes from
    `resolve_local_tenant()`: if none is configured this raises
    TenantNotConfiguredError, and a record whose tenant_id differs from
    (or is missing next to) the local tenant raises CrossTenantError, so
    it is never touched. If OMES_JOBS_SERVER_ID is set, a record for
    another server is refused too."""
    tenant = resolve_local_tenant(enrolled_tenant_id, action="reconciling jobs")
    if record.get("tenant_id") != tenant:
        raise CrossTenantError(
            f"job tenant_id={record.get('tenant_id')!r} does not match local tenant {tenant!r}"
        )
    server_id = local_server_id()
    record_server = (record.get("target") or {}).get("server_id")
    if server_id is not None and record_server not in (None, server_id):
        raise CrossTenantError(
            f"job target.server_id={record_server!r} does not match local server {server_id!r}"
        )


def auto_approve_allowlist() -> frozenset[str]:
    raw = os.environ.get("OMES_JOBS_AUTO_APPROVE")
    if raw is None:
        return DEFAULT_AUTO_APPROVE
    return frozenset(x.strip() for x in raw.split(",") if x.strip())


def ttl_seconds() -> int:
    raw = os.environ.get("OMES_JOBS_TTL_SECONDS")
    if raw:
        try:
            return int(raw)
        except ValueError:
            pass
    return DEFAULT_TTL_SECONDS


# ---------------------------------------------------------------------------
# Idempotency index: idempotency_key -> job_id
# ---------------------------------------------------------------------------


def _load_idempotency_index(root: Path | None) -> dict[str, str]:
    path = paths.idempotency_index_path(root)
    if not path.is_file():
        return {}
    try:
        with path.open("r", encoding="utf-8") as fh:
            return json.load(fh)
    except (json.JSONDecodeError, OSError):
        return {}


def _save_idempotency_index(root: Path | None, index: dict[str, str]) -> None:
    atomic_write_json(paths.idempotency_index_path(root), index)
    os.chmod(paths.idempotency_index_path(root), 0o600)


def find_job_by_idempotency_key(idempotency_key: str, root: Path | None = None) -> dict[str, Any] | None:
    index = _load_idempotency_index(root)
    job_id = index.get(idempotency_key)
    if job_id is None:
        return None
    try:
        return load_job(job_id, root)
    except UnknownJobError:
        return None


# ---------------------------------------------------------------------------
# CRUD
# ---------------------------------------------------------------------------


def new_job_record(request: dict[str, Any], job_id: str | None = None) -> dict[str, Any]:
    ts = now_iso()
    job_id = job_id or make_job_id(request["idempotency_key"])
    record: dict[str, Any] = {
        "schema_version": SCHEMA_VERSION,
        "job_id": job_id,
        "state": "queued",
        "tenant_id": request["tenant_id"],
        "correlation_id": request["correlation_id"],
        # Issue #356: optional causation/trace/span ids, validated and (for
        # trace/span, when absent) locally generated by correlation.resolve().
        **correlation.resolve(request),
        "idempotency_key": request["idempotency_key"],
        "actor": request["actor"],
        "operation": request["operation"],
        "target": request["target"],
        "backup_id": request.get("backup_id"),
        "rollback_ref": request.get("rollback_ref"),
        "parameters": request.get("parameters", {}),
        "attempts": 0,
        "max_attempts": DEFAULT_MAX_ATTEMPTS,
        "error": None,
        "evidence": {},
        "created_at": ts,
        "updated_at": ts,
        "history": [{"ts": ts, "from": None, "to": "queued", "actor": request["actor"]["id"], "note": "submitted"}],
    }
    return record


def save_job(record: dict[str, Any], root: Path | None = None) -> Path:
    path = paths.job_record_path(record["job_id"], root)
    atomic_write_json(path, record)
    os.chmod(path, 0o600)
    return path


def load_job(job_id: str, root: Path | None = None) -> dict[str, Any]:
    path = paths.job_record_path(job_id, root)
    if not path.is_file():
        raise UnknownJobError(job_id)
    with path.open("r", encoding="utf-8") as fh:
        return json.load(fh)


def list_jobs(root: Path | None = None) -> list[dict[str, Any]]:
    jobs_dir = paths.jobs_root(root)
    if not jobs_dir.is_dir():
        return []
    records = []
    for entry in sorted(jobs_dir.glob("job-*.json")):
        try:
            with entry.open("r", encoding="utf-8") as fh:
                records.append(json.load(fh))
        except (json.JSONDecodeError, OSError):
            continue
    return records


def record_history(record: dict[str, Any], to_state: str, actor: str, note: str = "") -> None:
    record["history"].append(
        {"ts": now_iso(), "from": record.get("state"), "to": to_state, "actor": actor, "note": note}
    )
    record["state"] = to_state
    record["updated_at"] = now_iso()


def apply_transition(record: dict[str, Any], to_state: str, actor: str, note: str = "") -> None:
    allowed = TRANSITIONS.get(record["state"])
    if allowed is None or to_state not in allowed:
        raise InvalidTransitionError(record["state"], to_state)
    record_history(record, to_state, actor, note)


# ---------------------------------------------------------------------------
# Submission (idempotency + tenant/target validation)
# ---------------------------------------------------------------------------


def _enforce_policy(
    request: dict[str, Any],
    *,
    enrolled_tenant_id: str | None,
    external_decisions: Iterable[Any] | None,
    required_authorities: Iterable[str],
) -> tuple[dict[str, Any], dict[str, Any]]:
    """The submit-time consumer (issue #358). Produces OMES's own decision
    envelopes from the facts this module already decides, composes them with
    `external_decisions` and raises on `deny` / `unavailable`. Returns
    (record evidence, audit summary). Not a policy engine: it records and
    composes; the allowlist, tenant resolver and approval policy above stay
    the only sources of those facts."""
    try:
        tenant: str | None = resolve_local_tenant(enrolled_tenant_id)
        tenant_message = ""
    except TenantNotConfiguredError as exc:
        tenant, tenant_message = None, str(exc)
    try:
        correlation.validate_inbound(request)
    except correlation.CorrelationError as exc:
        # A request that cannot be described by an envelope keeps the
        # pre-#358 precedence: tenant scope first, then the correlation error.
        if tenant is None:
            raise TenantNotConfiguredError(tenant_message) from exc
        if request["tenant_id"] != tenant:
            raise CrossTenantError(
                f"request tenant_id={request['tenant_id']!r} does not match local tenant {tenant!r}"
            ) from exc
        raise InvalidCorrelationError(str(exc)) from exc
    now = datetime.now(timezone.utc)
    omes = decisions.omes_decisions(
        request,
        operations=OPERATIONS,
        local_tenant=tenant,
        destructive=is_destructive(request["operation"]),
        auto_approvable=can_auto_approve(request["operation"]),
        now=now,
    )
    # External decisions: those the caller passes in process plus those the
    # request itself carries in `policy_decisions` (contract
    # operation-request.schema.json). A malformed carried field is not
    # evaluated; it fails closed below unless a deny already decided it.
    carried = decisions.carried_decisions(request)
    external = list(external_decisions or []) + (carried or [])
    composed = decisions.evaluate(
        omes, external, required_authorities=required_authorities, now=now
    )
    outcome = composed["decision"]
    if carried is None and outcome != "deny":
        raise PolicyUnavailableError(decisions.REASON_POLICY_DECISION_INVALID)
    if outcome == "deny":
        if composed["winning_authority"] == decisions.AUTHORITY:
            by_reason = {d["reason_code"]: d for d in omes if d["decision"] == "deny"}
            if decisions.REASON_TENANT_NOT_CONFIGURED in by_reason:
                raise TenantNotConfiguredError(tenant_message)
            if decisions.REASON_TENANT_MISMATCH in by_reason:
                raise CrossTenantError(
                    f"request tenant_id={request['tenant_id']!r} does not match local tenant {tenant!r}"
                )
            raise ValidationFailedError(f"operation {request['operation']!r} is not in the allowlist")
        raise PolicyDeniedError(composed["winning_reason_code"], composed["winning_authority"])
    if outcome == "unavailable":
        raise PolicyUnavailableError(composed["winning_reason_code"])
    return decisions.evidence_for_record(composed, omes, external), decisions.audit_detail(composed)


def submit(
    request: dict[str, Any],
    root: Path | None = None,
    actor_for_audit: str | None = None,
    *,
    enrolled_tenant_id: str | None = None,
    external_decisions: Iterable[Any] | None = None,
    required_authorities: Iterable[str] = decisions.REQUIRED_AUTHORITIES,
) -> tuple[dict[str, Any], bool]:
    """Creates (or replays) a job for `request` (already schema-validated
    by the caller). Returns (record, replayed).

    Tenant scope is default-deny (issue #279). The effective local tenant
    is `enrolled_tenant_id` when the caller has one (the pull worker passes
    its enrolled credentials' tenant), otherwise OMES_JOBS_TENANT_ID. If
    neither is set, raises TenantNotConfiguredError; if the request's
    tenant_id does not match, raises CrossTenantError. Neither rejection
    is written to the job audit log (no job exists to attach it to). Both
    checks run before anything is written and before the idempotency
    replay lookup, so a rejected request leaves no job record, index
    entry, or audit line. OMES_JOBS_SERVER_ID stays optional: when unset
    the target server is not checked.

    Policy decisions (issue #358): the operation allowlist, tenant scope and
    approval requirement are recorded as policy-decision envelopes
    (`decisions.omes_decisions`) and composed with `external_decisions`
    (in-process, e.g. a fake provider) and with the decisions the request
    carries in its optional `policy_decisions` array by the existing pure
    composer (an external decision claiming authority `omes`, another
    tenant, correlation or action, stale or expired evidence or an unknown
    shape fails closed; `runner.run` re-checks the stored external
    decisions before executing). A
    composed `deny` raises (the existing TenantNotConfiguredError /
    CrossTenantError for OMES's own tenant decision, ValidationFailedError
    for the allowlist, else PolicyDeniedError); `unavailable` raises
    PolicyUnavailableError. `allow` and `approval_required` queue the job
    exactly as before (an approval-required job waits for `omes job
    approve`). The new record carries the evidence as `policy` and the
    `submitted` audit line a closed summary."""
    policy_evidence, policy_audit = _enforce_policy(
        request,
        enrolled_tenant_id=enrolled_tenant_id,
        external_decisions=external_decisions,
        required_authorities=required_authorities,
    )
    try:
        correlation.validate_inbound(request)
    except correlation.CorrelationError as exc:
        raise InvalidCorrelationError(str(exc)) from exc
    paths.ensure_layout(root)
    server_id = local_server_id()
    if server_id is not None and request["target"].get("server_id") not in (None, server_id):
        raise CrossTenantError(
            f"request target.server_id={request['target'].get('server_id')!r} "
            f"does not match local server {server_id!r}"
        )

    existing = find_job_by_idempotency_key(request["idempotency_key"], root)
    if existing is not None:
        audit.append(
            root,
            actor=actor_for_audit or request["actor"]["id"],
            job_id=existing["job_id"],
            event="replayed",
            detail={"idempotency_key": request["idempotency_key"]},
            ids=correlation.audit_fields(existing),
        )
        return existing, True

    record = new_job_record(request)
    record["policy"] = policy_evidence
    save_job(record, root)
    index = _load_idempotency_index(root)
    index[request["idempotency_key"]] = record["job_id"]
    _save_idempotency_index(root, index)
    audit.append(
        root,
        actor=actor_for_audit or request["actor"]["id"],
        job_id=record["job_id"],
        event="submitted",
        to_state="queued",
        detail={"operation": record["operation"], "target": record["target"], "policy": policy_audit},
        ids=correlation.audit_fields(record),
    )
    return record, False


# ---------------------------------------------------------------------------
# Approval
# ---------------------------------------------------------------------------


def is_destructive(operation: str) -> bool:
    return operation in DESTRUCTIVE_OPERATIONS


def can_auto_approve(operation: str) -> bool:
    if is_destructive(operation):
        return False
    return operation in auto_approve_allowlist()


def approve(record: dict[str, Any], actor: str, root: Path | None = None, note: str = "") -> None:
    if record["state"] != "queued":
        raise InvalidTransitionError(record["state"], "approved")
    if is_destructive(record["operation"]):
        if record["operation"] in ("restore", "rollback"):
            if not (record.get("backup_id") or record.get("rollback_ref")):
                raise ApprovalRequiredError(
                    f"{record['operation']} approval requires a backup_id or rollback_ref on the job"
                )
    apply_transition(record, "approved", actor, note=note or f"approved by {actor}")
    save_job(record, root)
    audit.append(root, actor=actor, job_id=record["job_id"], event="approved", from_state="queued", to_state="approved", ids=correlation.audit_fields(record))


def cancel(record: dict[str, Any], actor: str, root: Path | None = None, note: str = "") -> None:
    """Cancels a `queued`/`approved` job (nothing is executing). A `running`
    job is NOT cancelled here: stopping its executor needs identity checks,
    a signal and read-back proof, which live in `cancel.cancel_running()`
    (issue #395); this primitive keeps rejecting `running`."""
    if record["state"] not in ("queued", "approved"):
        raise InvalidTransitionError(record["state"], "cancelled")
    from_state = record["state"]
    apply_transition(record, "cancelled", actor, note=note or "cancelled by operator")
    save_job(record, root)
    audit.append(root, actor=actor, job_id=record["job_id"], event="cancelled", from_state=from_state, to_state="cancelled", ids=correlation.audit_fields(record))


def expire_stale_jobs(root: Path | None = None, ttl: int | None = None) -> list[str]:
    """Transitions every queued/approved job older than `ttl` seconds
    (default OMES_JOBS_TTL_SECONDS) to `expired`. Returns the list of
    expired job ids."""
    ttl = ttl if ttl is not None else ttl_seconds()
    cutoff = datetime.now(timezone.utc) - timedelta(seconds=ttl)
    expired: list[str] = []
    for record in list_jobs(root):
        if record["state"] not in ("queued", "approved"):
            continue
        created = datetime.strptime(record["created_at"], "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
        if created < cutoff:
            from_state = record["state"]
            apply_transition(record, "expired", actor="system", note=f"TTL {ttl}s exceeded")
            save_job(record, root)
            audit.append(root, actor="system", job_id=record["job_id"], event="expired", from_state=from_state, to_state="expired", ids=correlation.audit_fields(record))
            expired.append(record["job_id"])
    return expired
