"""lib/omes/py/jobs/runner.py - executes an approved job by mapping its
allowlisted operation to a FIXED argv of `bin/omes` itself (issue #90).

This module never builds a command from free-form request fields, never
invokes a shell, and never accepts a "command" field from anywhere - the
argv for each operation is a Python literal in this file. See
docs/jobs.md "Operation -> command table" for the authoritative mapping
and docs/control-center-contracts.md section 2.2 for why the wire
contract already forbids a free-form command field one layer up.
"""
from __future__ import annotations

import json
import os
import signal
import subprocess
import threading
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, NamedTuple

from . import audit, correlation, decisions, identity, store

DEFAULT_TIMEOUT_SECONDS = 120


def _omes_root() -> Path:
    env = os.environ.get("OMES_ROOT")
    if env:
        return Path(env)
    # lib/omes/py/jobs/runner.py -> jobs -> py -> omes -> lib -> <repo root>
    return Path(__file__).resolve().parents[4]


def _bin_omes() -> Path:
    return _omes_root() / "bin" / "omes"


class NotImplementedOperationError(Exception):
    pass


class RunCancelledError(Exception):
    """Raised out of `run()` when this process received a cancellation
    request (SIGTERM) while executing a job (issue #395). The record is
    deliberately left `running` and unwritten: `omes job cancel` proves this
    process is gone and only then moves it to `cancelled`, so a stop is never
    self-reported by the process that is being stopped."""


# Cancellation support (issue #395). While `run()` executes a job, SIGTERM is
# not "die now" but "stop this run": the handler only sets a flag;
# `_spawn_and_wait` (main thread) then terminates THIS process's own direct
# child and `_run_argv` raises RunCancelledError. The handler never signals
# anything itself, and the only process ever signalled from here is the Popen
# child this module spawned (never a pid read from a record, never a process
# group).
_CANCEL = {"requested": False}

# Seconds the runner waits after SIGTERM to its own child before SIGKILL to
# that same child, and the poll cadence of the wait loop.
CHILD_TERM_GRACE_SECONDS = 5.0
_WAIT_POLL_SECONDS = 0.2

# Value of `runner.cancel_support` recorded with the executor identity: tells
# `omes job cancel` that this executor stops its child on SIGTERM. A record
# without it (written before #395) is never signalled.
CANCEL_SUPPORT_VERSION = 1


def _on_cancel_signal(signum: int, frame: Any) -> None:  # noqa: ARG001 - signal handler signature
    _CANCEL["requested"] = True


def _can_install_cancel_handler() -> bool:
    return threading.current_thread() is threading.main_thread()


def build_argv(record: dict[str, Any]) -> list[str] | None:
    """Returns the fixed argv (without the `bin/omes` prefix) for
    `record`'s operation, or None if the operation has no existing OMES
    command yet (issue #90: "implement it as not_implemented, never as
    shell")."""
    operation = record["operation"]
    if operation == "preflight":
        return ["check", "--json"]
    if operation == "status":
        return ["status", "--json"]
    if operation == "health_resources":
        # Issue #404: read-only capacity snapshot; no record-derived value in argv.
        return ["health", "resources", "--json"]
    if operation == "backup":
        return ["backup", "--json", "--yes"]
    if operation == "restore":
        argv = ["restore", "--json", "--yes"]
        if record.get("backup_id"):
            argv += ["--from", store.require_safe_argv_value("backup_id", record["backup_id"])]
        return argv
    if operation == "rollback":
        # docs/rollback.md: `omes restore --from <timestamp>` IS the
        # rollback mechanism this repository ships; there is no separate
        # `omes rollback` verb to invent.
        return [
            "restore",
            "--json",
            "--yes",
            "--from",
            store.require_safe_argv_value("rollback_ref", record["rollback_ref"]),
        ]
    # install, configure, update, start, stop, restart: no existing OMES
    # command targets a remote/logical deployment yet (docs/jobs.md
    # "Left for awcms-one" / future OMES work).
    return None


def readback_argv(record: dict[str, Any]) -> list[str] | None:
    """The command to re-run after a mutation to verify desired vs.
    observed state. Returns None when the operation is itself read-only
    (no mutation to verify)."""
    operation = record["operation"]
    if operation in ("backup", "restore", "rollback"):
        return ["status", "--json"]
    return None


def _test_argv_override() -> list[str] | None:
    """Test-only hook (issue #90 acceptance criterion: "timeout (fake
    slow operation via a test hook env)"). Honored ONLY when
    OMES_JOBS_TEST_MODE=1 is also set, so a stray environment variable
    can never silently redirect a real job's execution in production."""
    if os.environ.get("OMES_JOBS_TEST_MODE") != "1":
        return None
    raw = os.environ.get("OMES_JOBS_TEST_ARGV_OVERRIDE")
    if not raw:
        return None
    try:
        return json.loads(raw)
    except json.JSONDecodeError:
        return None


def _timeout_seconds() -> float:
    raw = os.environ.get("OMES_JOBS_TIMEOUT_SECONDS")
    if raw:
        try:
            return float(raw)
        except ValueError:
            pass
    return DEFAULT_TIMEOUT_SECONDS


# Every literal token build_argv() ever emits as a fixed flag/subcommand
# (never a record-derived value). _run_argv()'s blanket check below
# treats anything NOT in this set as record-derived, so any current or
# future value smuggled into argv without going through
# store.require_safe_argv_value() is still caught here as a second,
# independent gate - not just at the two call sites in build_argv().
_KNOWN_FIXED_ARGV_TOKENS = frozenset({"check", "status", "health", "resources", "backup", "restore", "--json", "--yes", "--from"})


class UnsafeArgvError(Exception):
    """Raised by _run_argv() when an argv element that is not one of the
    fixed literal tokens build_argv() emits looks like a CLI option
    (starts with "-"). This is the blanket, second-layer version of
    store.require_safe_argv_value()'s per-field check."""


def _reject_option_like_argv(argv: list[str]) -> None:
    for element in argv:
        if element in _KNOWN_FIXED_ARGV_TOKENS:
            continue
        if element.startswith("-"):
            raise UnsafeArgvError(f"argv element {element!r} looks like a CLI option; refusing to execute")


class _SpawnTimeout(Exception):
    """The child exceeded its deadline; carries whatever output it produced."""

    def __init__(self, stdout: str | None, stderr: str | None) -> None:
        super().__init__("operation timed out")
        self.stdout = stdout
        self.stderr = stderr


class _SpawnResult(NamedTuple):
    returncode: int
    stdout: str
    stderr: str


def _spawn_and_wait(full_argv: list[str], timeout: float) -> _SpawnResult:
    """Equivalent of `subprocess.run(..., capture_output=True, text=True,
    timeout=timeout, check=False)` (raising `_SpawnTimeout` instead of
    `subprocess.TimeoutExpired`) that also honours a cancellation request
    (issue #395): on request it sends SIGTERM to its own child, then SIGKILL to
    that same child after CHILD_TERM_GRACE_SECONDS. Only `proc` (spawned here
    and still unreaped, so its pid cannot have been reused) is ever signalled."""
    proc = subprocess.Popen(  # noqa: S603 - fixed literal argv list, never a shell
        full_argv,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    deadline = time.monotonic() + timeout
    term_sent_at: float | None = None
    try:
        while True:
            now = time.monotonic()
            if _CANCEL["requested"]:
                if term_sent_at is None:
                    term_sent_at = now
                    try:
                        proc.terminate()
                    except OSError:
                        pass
                elif now - term_sent_at >= CHILD_TERM_GRACE_SECONDS:
                    try:
                        proc.kill()
                    except OSError:
                        pass
            remaining = deadline - now
            if remaining <= 0:
                proc.kill()
                stdout, stderr = proc.communicate()
                raise _SpawnTimeout(stdout, stderr)
            try:
                stdout, stderr = proc.communicate(timeout=min(_WAIT_POLL_SECONDS, remaining))
                break
            except subprocess.TimeoutExpired:
                continue
    except BaseException:
        if proc.poll() is None:
            proc.kill()
            proc.communicate()
        raise
    return _SpawnResult(proc.returncode, stdout, stderr)


def _run_argv(argv: list[str]) -> dict[str, Any]:
    """Runs `argv` (a bin/omes subcommand, or a test-hook override argv)
    and returns a classified, redacted result. Never raises for a
    subprocess-level failure - always returns a result dict so callers
    have a single code path. Exception: UnsafeArgvError, from the
    defensive check below, which callers must never swallow into a
    generic "operation_failed" - see run()'s handling."""
    _reject_option_like_argv(argv)
    override = _test_argv_override()
    full_argv = override if override is not None else [str(_bin_omes())] + argv
    if _CANCEL["requested"]:
        raise RunCancelledError("cancellation requested before the command started")
    started = time.monotonic()
    try:
        completed = _spawn_and_wait(full_argv, _timeout_seconds())
    except _SpawnTimeout as exc:
        return {
            "ok": False,
            "timed_out": True,
            "duration_seconds": time.monotonic() - started,
            "error": {
                "code": "timeout",
                "message": f"operation did not complete within {_timeout_seconds()}s",
                "retryable": True,
            },
            "output_tail": audit.capped_redacted_tail((exc.stdout or "") + (exc.stderr or "")),
        }
    except (OSError, FileNotFoundError) as exc:
        return {
            "ok": False,
            "timed_out": False,
            "duration_seconds": time.monotonic() - started,
            "error": {"code": "environment_error", "message": str(exc), "retryable": False},
            "output_tail": "",
        }

    if _CANCEL["requested"]:
        raise RunCancelledError("cancellation requested; the command was stopped")
    duration = time.monotonic() - started
    output_tail = audit.capped_redacted_tail((completed.stdout or "") + (completed.stderr or ""))
    parsed_stdout: dict[str, Any] | None = None
    try:
        parsed_stdout = json.loads(completed.stdout) if completed.stdout else None
    except json.JSONDecodeError:
        parsed_stdout = None

    if completed.returncode == 0:
        return {
            "ok": True,
            "timed_out": False,
            "duration_seconds": duration,
            "exit_code": completed.returncode,
            "parsed": parsed_stdout,
            "output_tail": output_tail,
        }

    # Non-zero exit: classify using the stable OMES exit-code contract
    # (docs/cli.md). 8 = network required but unavailable -> retryable
    # transport failure. Everything else is treated as non-retryable
    # (validation/policy/module failure) per issue #90's retry
    # classification requirement.
    retryable = completed.returncode == 8
    return {
        "ok": False,
        "timed_out": False,
        "duration_seconds": duration,
        "exit_code": completed.returncode,
        "parsed": parsed_stdout,
        "error": {
            "code": "transport_error" if retryable else "operation_failed",
            "message": f"bin/omes exited {completed.returncode}",
            "retryable": retryable,
        },
        "output_tail": output_tail,
    }


def _compare_desired_observed(record: dict[str, Any], readback_result: dict[str, Any]) -> tuple[bool, str]:
    """Compares the desired outcome of a mutation to the observed
    read-back result. A timeout is NEVER treated as success (issue #90's
    explicit requirement)."""
    if readback_result.get("timed_out"):
        return False, "read-back timed out; timeout is never treated as success"
    if not readback_result.get("ok"):
        return False, f"read-back command failed: {readback_result.get('error')}"
    parsed = readback_result.get("parsed") or {}
    if parsed.get("ok") is False:
        return False, "read-back reports ok=false"

    # Older OMES status commands expose only `ok`; preserve that contract.
    # When a backend supplies the stronger desired/observed pair, require
    # both sides and compare them exactly so a partial observation cannot be
    # reported as a successful mutation.
    desired = parsed.get("desired")
    observed = parsed.get("observed")
    if desired is not None or observed is not None:
        if not isinstance(desired, dict) or not isinstance(observed, dict):
            return False, "read-back has an incomplete desired/observed state pair"
        if desired != observed:
            return False, "read-back observed state does not match desired state"
    return True, "read-back confirms observed state matches desired outcome"


def _fail(
    record: dict[str, Any],
    root: Path | None,
    *,
    code: str,
    message: str,
    retryable: bool = False,
    note: str | None = None,
) -> dict[str, Any]:
    """Shared terminal-failure path: sets record["error"], transitions to
    `failed`, saves, and appends one audit entry (including whatever
    execute/readback evidence has already been recorded on `record` by
    the caller). Every failure branch in run() goes through this so the
    audit/evidence shape is consistent."""
    record["error"] = {"code": code, "message": message, "retryable": retryable}
    store.apply_transition(record, "failed", actor="system", note=note or code)
    store.save_job(record, root)
    audit.append(
        root,
        actor="system",
        job_id=record["job_id"],
        event="failed",
        to_state="failed",
        detail={"error": record["error"], "evidence": record.get("evidence") or {}},
        ids=correlation.audit_fields(record),
    )
    return record


def _utcnow() -> datetime:
    """The clock of the run-time policy re-check (a seam for tests)."""
    return datetime.now(timezone.utc)


def _refuse_policy(
    record: dict[str, Any], root: Path | None, from_state: str, recheck: dict[str, Any]
) -> dict[str, Any]:
    """Terminal path of the run-time policy re-check (issue #358): the job did
    NOT run (no executor identity, no `run_started`, no attempt counted, no
    command spawned). It ends `failed` with a non-retryable `policy_denied` or
    `policy_unavailable` error that names only the closed reason code, because
    the stored decisions cannot change on a retry. The state machine's table is
    untouched: this is the one controlled exit from `queued`, `approved` and a
    retryable `failed` that happens before any execution."""
    code = "policy_denied" if recheck["decision"] == "deny" else "policy_unavailable"
    reason = recheck["winning_reason_code"]
    summary = {**decisions.audit_detail(recheck), "evaluated_at": recheck.get("evaluated_at")}
    record["error"] = {
        "code": code,
        "message": f"policy re-check at run time: decision {recheck['decision']} ({reason}); the job did not run",
        "retryable": False,
    }
    record["evidence"]["policy_recheck"] = summary
    store.record_history(record, "failed", "system", note="policy re-check refused the run")
    store.save_job(record, root)
    audit.append(
        root,
        actor="system",
        job_id=record["job_id"],
        event="failed",
        from_state=from_state,
        to_state="failed",
        detail={"error": record["error"], "policy": summary},
        ids=correlation.audit_fields(record),
    )
    return record


def run(record: dict[str, Any], actor: str, root: Path | None = None) -> dict[str, Any]:
    """Executes `record` (which must be `approved`, or `failed` with a
    retryable error and remaining attempts - see docs/jobs.md's retry
    policy) and returns the updated record. Every branch ends in a
    `save_job` + audit entry; this function never leaves a job in a state
    that does not match what was persisted - with one deliberate exception:
    if this process is asked to stop (SIGTERM, issue #395) it raises
    RunCancelledError and leaves the record `running` for `omes job cancel`
    to verify and finalize (see `RunCancelledError`).

    SIGTERM handling is installed for the whole call, before the record is
    persisted as `running`, so a cancellation can never arrive in a window
    where the identity is recorded but the handler is not. It is only
    installed on the main thread; elsewhere the record carries no
    `cancel_support` and `omes job cancel` will not signal this process."""
    _CANCEL["requested"] = False
    previous_handler: Any = None
    installed = False
    if _can_install_cancel_handler():
        try:
            previous_handler = signal.signal(signal.SIGTERM, _on_cancel_signal)
            installed = True
        except (ValueError, OSError):
            installed = False
    try:
        return _run(record, actor, root, cancel_support=installed)
    finally:
        if installed:
            signal.signal(signal.SIGTERM, previous_handler if previous_handler is not None else signal.SIG_DFL)
        _CANCEL["requested"] = False


def _run(record: dict[str, Any], actor: str, root: Path | None, *, cancel_support: bool) -> dict[str, Any]:
    state = record["state"]
    # Gate 1: the state and approval rules, unchanged. Nothing is mutated yet.
    if state == "failed":
        error = record.get("error") or {}
        if not error.get("retryable"):
            raise store.InvalidTransitionError(state, "running")
        if record["attempts"] >= record.get("max_attempts", store.DEFAULT_MAX_ATTEMPTS):
            raise store.JobsError(f"job {record['job_id']} has exhausted max_attempts")
    elif state == "queued":
        if not store.can_auto_approve(record["operation"]):
            raise store.ApprovalRequiredError(
                f"operation {record['operation']!r} requires `omes job approve` before it can run"
            )
    elif state != "approved":
        raise store.InvalidTransitionError(state, "running")

    # Gate 2 (issue #358): re-check the stored policy decisions with the
    # current clock. None means nothing to re-check (no external decision and
    # no extra required authority), which leaves the behaviour unchanged.
    recheck = decisions.recheck(record.get("policy"), now=_utcnow())
    if recheck is not None:
        if recheck["decision"] in ("deny", "unavailable"):
            return _refuse_policy(record, root, state, recheck)
        if recheck["decision"] == "approval_required" and state == "queued":
            # An external authority requires an approval that OMES has not
            # recorded; the auto-approval rule must not run past it. The
            # operator's `omes job approve` is the (existing) approval step.
            raise store.ApprovalRequiredError(
                f"operation {record['operation']!r} has an external approval requirement; "
                "run `omes job approve` before it can run"
            )

    if state == "failed":
        store.apply_transition(record, "running", actor, note="retry")
    elif state == "queued":
        store.apply_transition(record, "approved", actor="system", note="auto-approved (policy)")
        audit.append(root, actor="system", job_id=record["job_id"], event="approved", from_state="queued", to_state="approved", detail={"auto": True}, ids=correlation.audit_fields(record))
        store.apply_transition(record, "running", actor, note="run started")
    else:
        store.apply_transition(record, "running", actor, note="run started")

    # Executor identity (issue #271): lets `omes job reconcile` prove this
    # record is orphaned if this process dies before reaching a terminal state.
    record["runner"] = identity.runner_identity()
    if cancel_support:
        record["runner"]["cancel_support"] = CANCEL_SUPPORT_VERSION
    store.save_job(record, root)
    audit.append(root, actor=actor, job_id=record["job_id"], event="run_started", to_state="running", ids=correlation.audit_fields(record))

    record["attempts"] += 1

    # build_argv() re-validates backup_id/rollback_ref against the exact
    # same pattern the #89 contract enforces at submit time
    # (store.require_safe_argv_value()), so a job record is never
    # trusted just because it is already sitting in the store - this is
    # the second, independent gate the schema's stricter pattern alone
    # cannot guarantee for a record however it reached disk.
    try:
        argv = build_argv(record)
    except store.UnsafeArgvValueError as exc:
        return _fail(record, root, code="invalid_argument", message=str(exc), note="invalid_argument")

    if argv is None:
        return _fail(
            record,
            root,
            code="not_implemented",
            message=f"operation {record['operation']!r} has no existing OMES command yet",
            note="not_implemented",
        )

    try:
        result = _run_argv(argv)
    except UnsafeArgvError as exc:
        # Blanket second-layer catch (see _reject_option_like_argv): this
        # should be unreachable given the per-field check above, but a
        # future build_argv() branch that forgets to call
        # require_safe_argv_value() still fails safe here instead of
        # executing.
        return _fail(record, root, code="invalid_argument", message=str(exc), note="invalid_argument")

    record["evidence"]["execute"] = {
        "argv": argv,
        "ok": result.get("ok"),
        "duration_seconds": result.get("duration_seconds"),
        "output_tail": result.get("output_tail"),
    }

    if not result.get("ok"):
        error = result["error"]
        return _fail(record, root, code=error["code"], message=error["message"], retryable=error.get("retryable", False), note=error["code"])

    rb_argv = readback_argv(record)
    if rb_argv is None:
        record["error"] = None
        store.apply_transition(record, "succeeded", actor="system", note="no read-back required")
        store.save_job(record, root)
        audit.append(root, actor="system", job_id=record["job_id"], event="succeeded", to_state="succeeded", ids=correlation.audit_fields(record))
        return record

    try:
        readback_result = _run_argv(rb_argv)
    except UnsafeArgvError as exc:
        return _fail(record, root, code="invalid_argument", message=str(exc), note="invalid_argument")

    record["evidence"]["readback"] = {
        "argv": rb_argv,
        "ok": readback_result.get("ok"),
        "output_tail": readback_result.get("output_tail"),
    }
    matches, reason = _compare_desired_observed(record, readback_result)
    if not matches:
        # A rollback whose read-back mismatches did not actually reach the
        # desired rolled-back state - report `failed` with evidence, never
        # a false `rolled_back`. `rolled_back` is reserved for a rollback
        # job whose read-back DID confirm success (see the success branch
        # below).
        return _fail(record, root, code="reconciliation_mismatch", message=reason, note="reconciliation_mismatch")

    record["error"] = None
    to_state = "rolled_back" if record["operation"] == "rollback" else "succeeded"
    store.apply_transition(record, to_state, actor="system", note="read-back confirmed")
    store.save_job(record, root)
    audit.append(root, actor="system", job_id=record["job_id"], event=to_state, to_state=to_state, ids=correlation.audit_fields(record))
    return record
