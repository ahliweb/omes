"""lib/omes/py/jobs/cancel.py - confirmed cancellation of a `running` host job
(issue #395, follow-up to #271).

`store.cancel()` only handles `queued`/`approved` jobs, where nothing is
executing. A `running` job has an executor: the `omes job run` (or `omes
worker poll`) process recorded by `runner.run()` as
`record["runner"] = {pid, boot_id, started_at, pid_start_ticks, cancel_support}`
(identity.py, #271). Cancelling it means asking that one process to stop and
then PROVING it stopped; this module never reports `cancelled` from the
signal alone, from a timeout, or from the passage of time.

State machine of `cancel_running()` (docs/jobs.md section 7.2):

    running --(intent saved)--> running + cancellation.status=requested
      executor identity classified by `classify_executor`:
        unverifiable ............ no signal; record stays `running`
                                  (cancellation.status=refused);
                                  result `failed` / `outcome_unknown`
        gone (already) .......... nothing to stop: the existing read-back
                                  reconciliation decides the outcome
                                  (`reconcile.reconcile_job`); NEVER reported
                                  as `cancelled`, because the operation may
                                  have completed
        executor alive, identity matches exactly, executor declares
        `cancel_support` ........ SIGTERM, delivered through a pidfd after
                                  re-verifying identity (see
                                  `send_verified_sigterm`), then a bounded wait
                                  re-reading identity:
            proven gone ......... `running -> cancelled` (read-back proof is
                                  recorded under `cancellation`)
            still alive at the
            deadline ............ record stays `running`
                                  (cancellation.status=stop_unconfirmed);
                                  result `failed` / `outcome_unknown`

Only the recorded executor is ever signalled (SIGTERM, never SIGKILL, never a
process group, never pid <= 1, this process, its parent or any ancestor), and
only while its boot id and process start time still match what the runner
recorded. Probes are injectable (`Probes`) so tests never signal a real
process they did not spawn. Stdlib only (ADR-0012).
"""
from __future__ import annotations

import os
import signal
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from . import audit, correlation, identity, runner, store

DEFAULT_STOP_WAIT_SECONDS = 30.0
MAX_STOP_WAIT_SECONDS = 300.0
POLL_INTERVAL_SECONDS = 0.2
# A cancellation younger than (wait + margin) is "in progress": `omes job
# reconcile` leaves such a record alone so the two cannot race for it.
IN_PROGRESS_MARGIN_SECONDS = 60.0

SIGNAL_NAME = "SIGTERM"

# classify_executor() verdicts.
MATCH = "match"
GONE = "gone"
UNVERIFIABLE = "unverifiable"

# `cancellation.status` values.
STATUS_REQUESTED = "requested"
STATUS_SIGNALLED = "signalled"
STATUS_STOPPED = "stopped"
STATUS_REFUSED = "refused"
STATUS_STOP_UNCONFIRMED = "stop_unconfirmed"
STATUS_EXECUTOR_GONE = "executor_already_gone"
IN_PROGRESS_STATUSES = frozenset({STATUS_REQUESTED, STATUS_SIGNALLED})

# Reasons (closed set; never free text from the host).
REASON_NO_LONGER_RUNNING = "no_longer_running"
REASON_CANCEL_UNSUPPORTED = "cancel_unsupported_by_executor"
REASON_IDENTITY_CHANGED = "identity_changed_at_signal"
REASON_STOP_VERIFIED = "stop_verified"
REASON_STOP_UNCONFIRMED = "stop_not_confirmed_before_deadline"

ERROR_OUTCOME_UNKNOWN = "outcome_unknown"


def stop_wait_seconds() -> float:
    """Bounded wait for the executor to exit after SIGTERM. Configurable via
    OMES_JOBS_CANCEL_WAIT_SECONDS (0 < value <= 300; default 30). It must
    exceed `runner.CHILD_TERM_GRACE_SECONDS` for the runner's own child to be
    escalated before this wait ends."""
    raw = os.environ.get("OMES_JOBS_CANCEL_WAIT_SECONDS")
    if raw:
        try:
            value = float(raw)
            if 0 < value <= MAX_STOP_WAIT_SECONDS:
                return value
        except ValueError:
            pass
    return DEFAULT_STOP_WAIT_SECONDS


def cancellation_in_progress(record: dict[str, Any], now: datetime | None = None) -> bool:
    """True while a recent `omes job cancel` is still working on `record`.
    A stale intent (the cancelling process crashed) stops counting after the
    wait window, so reconcile can then resolve the record normally."""
    info = record.get("cancellation")
    if not isinstance(info, dict) or info.get("status") not in IN_PROGRESS_STATUSES:
        return False
    try:
        requested = datetime.strptime(info["requested_at"], "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
    except (KeyError, TypeError, ValueError):
        return False
    current = now or datetime.now(timezone.utc)
    return (current - requested).total_seconds() <= stop_wait_seconds() + IN_PROGRESS_MARGIN_SECONDS


# ---------------------------------------------------------------------------
# Signal delivery
# ---------------------------------------------------------------------------


def signal_target_refusal(pid: Any, protected: frozenset[int] | None = None) -> str | None:
    """Pure guard: returns a reason when `pid` must never be signalled, else
    None. Refuses non-integers, bools, pid <= 1 (0 and negatives address
    process groups or everything), this process, its parent and every
    ancestor of this process."""
    if isinstance(pid, bool) or not isinstance(pid, int):
        return "pid_not_an_integer"
    if pid <= 1:
        return "pid_not_signalable"
    guarded = protected if protected is not None else (
        frozenset({os.getpid(), os.getppid()}) | identity.ancestor_pids()
    )
    if pid in guarded:
        return "protected_pid"
    return None


def send_verified_sigterm(pid: int, expected_ticks: int, expected_boot_id: str) -> str:
    """Delivers SIGTERM to `pid` only if it is still the recorded executor.

    Returns "sent", "gone", "identity_mismatch", "refused", "denied",
    "unsupported" or "error". TOCTOU-safe: a pidfd is opened FIRST, then the
    boot id and the process start time of `pid` are re-read; the signal goes
    through the pidfd, which names that exact process and never a recycled
    pid. If the executor died and its pid was reused between the pidfd open
    and the identity read, the start times differ and nothing is sent. There
    is deliberately no `os.kill` fallback: without pidfd support (Linux
    5.3+ / Python 3.9+) nothing is signalled."""
    if signal_target_refusal(pid) is not None:
        return "refused"
    if not (hasattr(os, "pidfd_open") and hasattr(signal, "pidfd_send_signal")):
        return "unsupported"
    try:
        fd = os.pidfd_open(pid)
    except ProcessLookupError:
        return "gone"
    except PermissionError:
        return "denied"
    except OSError:
        return "unsupported"
    try:
        if identity.current_boot_id() != expected_boot_id:
            return "identity_mismatch"
        if identity.process_start_ticks(pid) != expected_ticks:
            return "identity_mismatch"
        try:
            signal.pidfd_send_signal(fd, signal.SIGTERM)
        except ProcessLookupError:
            return "gone"
        except PermissionError:
            return "denied"
        except OSError:
            return "error"
        return "sent"
    finally:
        os.close(fd)


class Probes:
    """Every host interaction `cancel_running` performs, as overridable
    methods. The defaults read /proc and deliver the verified SIGTERM; tests
    override them so no real process is ever inspected or signalled."""

    def boot_id(self) -> str | None:
        return identity.current_boot_id()

    def liveness(self, pid: int) -> str:
        return identity.pid_liveness(pid)

    def start_ticks(self, pid: int) -> int | None:
        return identity.process_start_ticks(pid)

    def state(self, pid: int) -> str | None:
        return identity.process_state(pid)

    def protected_pids(self) -> frozenset[int]:
        return frozenset({0, 1, os.getpid(), os.getppid()}) | identity.ancestor_pids()

    def signal(self, pid: int, expected_ticks: int, expected_boot_id: str) -> str:
        return send_verified_sigterm(pid, expected_ticks, expected_boot_id)

    def sleep(self, seconds: float) -> None:
        time.sleep(seconds)

    def monotonic(self) -> float:
        return time.monotonic()


# ---------------------------------------------------------------------------
# Identity classification (read-only)
# ---------------------------------------------------------------------------


def _valid_int(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def classify_executor(info: Any, probes: Probes) -> tuple[str, str]:
    """Read-only. Returns (verdict, reason):

    - (GONE, ...)         the recorded executor is provably not running
                          (boot id changed, pid absent, pid reused by a
                          process with another start time, or a zombie);
    - (MATCH, ...)        a live process whose boot id and start time equal
                          the recorded identity exactly;
    - (UNVERIFIABLE, ...) anything else: missing or incomplete identity
                          (including records written before start times were
                          recorded), unreadable /proc, or a protected pid.
    Nothing is ever signalled from here, and uncertainty never counts as GONE
    or MATCH."""
    if not isinstance(info, dict):
        return UNVERIFIABLE, "no_executor_identity"
    pid, boot, ticks = info.get("pid"), info.get("boot_id"), info.get("pid_start_ticks")
    if not _valid_int(pid) or pid <= 1 or not isinstance(boot, str) or not boot or not _valid_int(ticks):
        return UNVERIFIABLE, "identity_incomplete"
    current_boot = probes.boot_id()
    if not current_boot:
        return UNVERIFIABLE, "boot_id_unreadable"
    if current_boot != boot:
        return GONE, "boot_id_changed"
    if pid in probes.protected_pids():
        return UNVERIFIABLE, "protected_pid"
    liveness = probes.liveness(pid)
    if liveness == identity.DEAD:
        return GONE, "pid_not_alive"
    if liveness != identity.ALIVE:
        return UNVERIFIABLE, "pid_liveness_unknown"
    current_ticks = probes.start_ticks(pid)
    if current_ticks is None:
        return UNVERIFIABLE, "start_ticks_unreadable"
    if current_ticks != ticks:
        return GONE, "pid_reused"
    if probes.state(pid) in ("Z", "X", "x"):
        return GONE, "pid_zombie"
    return MATCH, "executor_alive"


# ---------------------------------------------------------------------------
# Record helpers (re-read before every write; a re-check, not a lock)
# ---------------------------------------------------------------------------


def _reload_running(job_id: str, root: Path | None, expected_runner: Any = None, check_runner: bool = False) -> dict[str, Any] | None:
    try:
        fresh = store.load_job(job_id, root)
    except (store.UnknownJobError, OSError, ValueError):
        return None
    if fresh.get("state") != "running":
        return None
    if check_runner and fresh.get("runner") != expected_runner:
        return None
    return fresh


def _current_state(job_id: str, root: Path | None, fallback: str | None) -> str | None:
    try:
        return store.load_job(job_id, root).get("state")
    except (store.UnknownJobError, OSError, ValueError):
        return fallback


def _unchanged(job_id: str, root: Path | None, fallback_state: str | None) -> dict[str, Any]:
    return {
        "job_id": job_id,
        "outcome": "unchanged",
        "state": _current_state(job_id, root, fallback_state),
        "reason": REASON_NO_LONGER_RUNNING,
        "error": None,
    }


def _update_cancellation(
    job_id: str, root: Path | None, assessed_runner: Any, **fields: Any
) -> dict[str, Any] | None:
    """Re-reads the record, and only if it is still `running` under the same
    executor merges `fields` into `record["cancellation"]` and saves. Returns
    the saved record, or None if the job moved on (nothing is written)."""
    fresh = _reload_running(job_id, root, assessed_runner, check_runner=True)
    if fresh is None:
        return None
    info = fresh.get("cancellation") if isinstance(fresh.get("cancellation"), dict) else {}
    info.update(fields)
    fresh["cancellation"] = info
    fresh["updated_at"] = store.now_iso()
    store.save_job(fresh, root)
    return fresh


def _not_confirmed(
    record: dict[str, Any],
    root: Path | None,
    actor: str,
    *,
    status: str,
    reason: str,
    retryable: bool,
    event: str,
    verdict: str | None = None,
) -> dict[str, Any]:
    """The cancel could not be proven: the record stays `running` (a process
    that may still be executing is never recorded as terminal) and the result
    is `failed` / `outcome_unknown`."""
    job_id = record["job_id"]
    updated = _update_cancellation(
        job_id, root, record.get("runner"), status=status, reason=reason, checked_at=store.now_iso()
    )
    if updated is None:
        return _unchanged(job_id, root, record.get("state"))
    audit.append(
        root,
        actor=actor,
        job_id=job_id,
        event=event,
        from_state="running",
        to_state="running",
        detail={"status": status, "reason": reason, "verdict": verdict, "signal": SIGNAL_NAME},
        ids=correlation.audit_fields(updated),
    )
    return {
        "job_id": job_id,
        "outcome": "failed",
        "state": "running",
        "reason": reason,
        "error": {
            "code": ERROR_OUTCOME_UNKNOWN,
            "message": (
                f"the executor of this job was not proven stopped ({reason}); the job is still recorded as "
                "`running`; manual review required"
            ),
            "retryable": retryable,
        },
        "cancellation": updated.get("cancellation"),
    }


def _executor_already_gone(
    record: dict[str, Any], root: Path | None, actor: str, reason: str
) -> dict[str, Any]:
    """The executor ended before (or independently of) this cancel. Nothing
    was stopped, so this is not `cancelled`: the operation may have finished.
    The existing orphan reconciliation decides from read-back."""
    from . import reconcile  # lazy: reconcile imports this module

    job_id = record["job_id"]
    updated = _update_cancellation(
        job_id, root, record.get("runner"), status=STATUS_EXECUTOR_GONE, reason=reason, checked_at=store.now_iso()
    )
    if updated is None:
        return _unchanged(job_id, root, record.get("state"))
    result = reconcile.reconcile_job(updated, root, actor=actor)
    return {
        "job_id": job_id,
        "outcome": "reconciled" if result["outcome"] == "reconciled" else "unchanged",
        "state": result["state"],
        "reason": f"executor_already_gone:{reason}",
        "error": result.get("error"),
        "reconciliation": result,
    }


# ---------------------------------------------------------------------------
# The operation
# ---------------------------------------------------------------------------


def cancel_running(
    record: dict[str, Any],
    root: Path | None = None,
    actor: str = "system",
    *,
    probes: Probes | None = None,
    wait_seconds: float | None = None,
) -> dict[str, Any]:
    """Cancels a `running` job. Returns a result dict:

        {"job_id", "outcome": "cancelled" | "failed" | "reconciled" | "unchanged",
         "state", "reason", "error", ...}

    `outcome == "cancelled"` (and `state == "cancelled"`) only after the
    recorded executor was signalled (SIGTERM) AND a later read of its
    identity proved it gone. Every other outcome leaves the job in a state
    that makes no claim of having stopped it. See the module docstring.

    Raises store.TenantNotConfiguredError / store.CrossTenantError before
    anything is read back, written or audited (default-deny, same resolver as
    submit and reconcile), and store.InvalidTransitionError if the job is not
    `running`. Scope and state are checked on the snapshot passed in; the
    on-disk record is then re-read before every write."""
    probes = probes or Probes()
    wait = stop_wait_seconds() if wait_seconds is None else wait_seconds
    store.assert_record_in_local_scope(record)
    if record.get("state") != "running":
        raise store.InvalidTransitionError(str(record.get("state")), "cancelled")

    job_id = record["job_id"]
    fresh = _reload_running(job_id, root)
    if fresh is None:
        return _unchanged(job_id, root, record.get("state"))
    record = fresh
    assessed_runner = record.get("runner")

    # 1. Intent, persisted and audited before anything is signalled.
    record["cancellation"] = {
        "status": STATUS_REQUESTED,
        "requested_at": store.now_iso(),
        "requested_by": actor,
        "signal": SIGNAL_NAME,
    }
    record["updated_at"] = store.now_iso()
    store.save_job(record, root)
    audit.append(
        root,
        actor=actor,
        job_id=job_id,
        event="cancel_requested",
        from_state="running",
        to_state="running",
        detail={"signal": SIGNAL_NAME},
        ids=correlation.audit_fields(record),
    )

    # 2. Who is executing it, exactly?
    verdict, reason = classify_executor(assessed_runner, probes)
    if verdict == UNVERIFIABLE:
        return _not_confirmed(
            record, root, actor, status=STATUS_REFUSED, reason=reason, retryable=False,
            event="cancel_refused", verdict=verdict,
        )
    if verdict == GONE:
        return _executor_already_gone(record, root, actor, reason)

    # 3. Only an executor that declares it stops its child on SIGTERM is
    #    signalled; an older runner would die on SIGTERM and orphan the
    #    command it started.
    support = assessed_runner.get("cancel_support")
    if not _valid_int(support) or support < runner.CANCEL_SUPPORT_VERSION:
        return _not_confirmed(
            record, root, actor, status=STATUS_REFUSED, reason=REASON_CANCEL_UNSUPPORTED, retryable=False,
            event="cancel_refused", verdict=verdict,
        )

    # 4. Signal exactly that process (identity re-verified inside).
    pid, boot_id, ticks = assessed_runner["pid"], assessed_runner["boot_id"], assessed_runner["pid_start_ticks"]
    sent = probes.signal(pid, ticks, boot_id)
    if sent in ("gone", "identity_mismatch"):
        verdict2, reason2 = classify_executor(assessed_runner, probes)
        if verdict2 == GONE:
            return _executor_already_gone(record, root, actor, reason2)
        return _not_confirmed(
            record, root, actor, status=STATUS_REFUSED, reason=REASON_IDENTITY_CHANGED, retryable=False,
            event="cancel_refused", verdict=verdict2,
        )
    if sent != "sent":
        return _not_confirmed(
            record, root, actor, status=STATUS_REFUSED, reason=f"signal_{sent}", retryable=sent == "error",
            event="cancel_refused", verdict=verdict,
        )
    signalled_at = store.now_iso()
    marked = _update_cancellation(job_id, root, assessed_runner, status=STATUS_SIGNALLED, signalled_at=signalled_at)
    audit.append(
        root,
        actor=actor,
        job_id=job_id,
        event="cancel_signal_sent",
        from_state="running",
        to_state="running",
        detail={"signal": SIGNAL_NAME, "pid": pid, "boot_id": boot_id, "pid_start_ticks": ticks},
        ids=correlation.audit_fields(marked or record),
    )

    # 5. Bounded wait, re-reading identity; only a proven exit counts.
    deadline = probes.monotonic() + wait
    stopped_by: str | None = None
    last_verdict, last_reason = MATCH, "executor_alive"
    while True:
        last_verdict, last_reason = classify_executor(assessed_runner, probes)
        if last_verdict == GONE:
            stopped_by = last_reason
            break
        if probes.monotonic() >= deadline:
            break
        probes.sleep(POLL_INTERVAL_SECONDS)

    if stopped_by is None:
        return _not_confirmed(
            record, root, actor, status=STATUS_STOP_UNCONFIRMED, reason=REASON_STOP_UNCONFIRMED, retryable=True,
            event="cancel_not_confirmed", verdict=last_verdict,
        )

    # 6. Verified stop: finalize, unless the record moved on meanwhile (e.g.
    #    the runner finished and saved a terminal state just before exiting).
    latest = _reload_running(job_id, root, assessed_runner, check_runner=True)
    if latest is None:
        return _unchanged(job_id, root, record.get("state"))
    info = latest.get("cancellation") if isinstance(latest.get("cancellation"), dict) else {}
    info.update(
        status=STATUS_STOPPED,
        signalled_at=signalled_at,
        verified_at=store.now_iso(),
        verified_by=stopped_by,
        # A mutating operation may have been interrupted half way: `cancelled`
        # means the executor stopped, not that the host is unchanged.
        partial_effects_possible=runner.readback_argv(latest) is not None,
        previous_runner=assessed_runner if isinstance(assessed_runner, dict) else None,
    )
    latest["cancellation"] = info
    latest["error"] = None
    store.apply_transition(latest, "cancelled", actor=actor, note="cancelled by operator; executor stop verified")
    store.save_job(latest, root)
    audit.append(
        root,
        actor=actor,
        job_id=job_id,
        event="cancelled",
        from_state="running",
        to_state="cancelled",
        detail={"cancellation": info},
        ids=correlation.audit_fields(latest),
    )
    return {
        "job_id": job_id,
        "outcome": "cancelled",
        "state": "cancelled",
        "reason": REASON_STOP_VERIFIED,
        "error": None,
        # The executor identity stays on the local record and in the audit
        # entry; it is not echoed in the command result.
        "cancellation": {k: v for k, v in info.items() if k != "previous_runner"},
    }
