"""Tests for lib/omes/py/jobs/cancel.py and the runner's cancellation support
(issue #395): confirmed cancellation of a `running` host job.

Safety rules these tests keep: no test sends a signal to a process it did not
spawn. The signal function and every /proc probe are injected (`FakeProbes`);
the few tests that use a real process spawn their own child with Popen, keep
its pid from Popen and only ever signal that pid. The pure guard
`signal_target_refusal` is tested directly instead of calling the real signal
function with pid 0, 1, this process or its parent."""
import contextlib
import io
import json
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

from . import _pathfix  # noqa: F401

from jobs import audit, cancel, cli, identity, reconcile, runner, store  # noqa: E402

BOOT_A = "11111111-1111-1111-1111-111111111111"
BOOT_B = "22222222-2222-2222-2222-222222222222"
FAKE_PID = 424242
SIGNALS_REPORT = "signals"

READBACK_MATCH = {
    "ok": True,
    "timed_out": False,
    "parsed": {"ok": True, "desired": {"state": "complete"}, "observed": {"state": "complete"}},
    "output_tail": "",
}
READBACK_MISMATCH = {
    "ok": True,
    "timed_out": False,
    "parsed": {"ok": True, "desired": {"state": "complete"}, "observed": {"state": "partial"}},
    "output_tail": "",
}


def make_request(**overrides) -> dict:
    request = {
        "tenant_id": "tenant-acme",
        "correlation_id": "corr-1",
        "idempotency_key": "idem-0395",
        "actor": {"type": "user", "id": "op-1"},
        "operation": "backup",
        "target": {"server_id": "srv-1"},
    }
    request.update(overrides)
    return request


def runner_info(pid=FAKE_PID, boot_id=BOOT_A, ticks=1000, cancel_support=1) -> dict:
    info = {"pid": pid, "boot_id": boot_id, "started_at": "2026-12-08T00:00:00Z", "pid_start_ticks": ticks}
    if cancel_support is not None:
        info["cancel_support"] = cancel_support
    return info


class FakeProbes(cancel.Probes):
    """A scripted host: a fake clock (sleep advances it), a fake executor that
    exits `exit_after` seconds after a successful signal, and a recorded list
    of every signal request. Nothing here touches /proc or a real pid."""

    def __init__(
        self,
        *,
        boot=BOOT_A,
        liveness=identity.ALIVE,
        ticks=1000,
        state="S",
        protected=frozenset({0, 1, 900, 901}),
        signal_result="sent",
        exit_after=0.4,
        on_signal=None,
    ):
        self._boot = boot
        self._liveness = liveness
        self._ticks = ticks
        self._state = state
        self._protected = frozenset(protected)
        self._signal_result = signal_result
        self._exit_after = exit_after
        self._on_signal = on_signal
        self.signals: list[tuple[int, int, str]] = []
        self.clock = 0.0
        self.exit_at: float | None = None

    def boot_id(self):
        return self._boot

    def liveness(self, pid):
        if self.exit_at is not None and self.clock >= self.exit_at:
            return identity.DEAD
        return self._liveness

    def start_ticks(self, pid):
        return self._ticks

    def state(self, pid):
        return self._state

    def protected_pids(self):
        return self._protected

    def signal(self, pid, expected_ticks, expected_boot_id):
        self.signals.append((pid, expected_ticks, expected_boot_id))
        if self._on_signal is not None:
            self._on_signal()
        if self._signal_result == "sent" and self._exit_after is not None:
            self.exit_at = self.clock + self._exit_after
        return self._signal_result

    def sleep(self, seconds):
        self.clock += seconds

    def monotonic(self):
        return self.clock


class CancelTestBase(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.mkdtemp(prefix="omes-jobs-cancel-test-")
        self.root = Path(self._tmp) / "state"
        store.paths.ensure_layout(self.root)
        for var in ("OMES_JOBS_TENANT_ID", "OMES_JOBS_SERVER_ID", "OMES_JOBS_CANCEL_WAIT_SECONDS"):
            os.environ.pop(var, None)
        os.environ["OMES_JOBS_TENANT_ID"] = "tenant-acme"

    def tearDown(self):
        for var in ("OMES_JOBS_TENANT_ID", "OMES_JOBS_SERVER_ID", "OMES_JOBS_CANCEL_WAIT_SECONDS", "OMES_STATE_DIR"):
            os.environ.pop(var, None)
        shutil.rmtree(self._tmp, ignore_errors=True)

    def make_running(self, *, runner_value="default", key="idem-0395", **request_overrides) -> dict:
        record, _ = store.submit(make_request(idempotency_key=key, **request_overrides), root=self.root)
        store.apply_transition(record, "approved", "t")
        store.apply_transition(record, "running", "t")
        if runner_value == "default":
            record["runner"] = runner_info()
        elif runner_value is not None:
            record["runner"] = runner_value
        store.save_job(record, self.root)
        return record

    def audit_events(self) -> list[str]:
        path = store.paths.audit_log_path(self.root)
        return [json.loads(line)["event"] for line in path.read_text().splitlines() if line.strip()]

    def on_disk(self, record) -> dict:
        return store.load_job(record["job_id"], self.root)

    def cancel(self, record, probes, **kwargs):
        return cancel.cancel_running(store.load_job(record["job_id"], self.root), self.root, "op-1", probes=probes, wait_seconds=1.0, **kwargs)


class TestClassifyExecutor(unittest.TestCase):
    def classify(self, info, **probe_kwargs):
        return cancel.classify_executor(info, FakeProbes(**probe_kwargs))

    def test_matching_live_executor(self):
        self.assertEqual(self.classify(runner_info()), (cancel.MATCH, "executor_alive"))

    def test_boot_id_changed_is_gone(self):
        self.assertEqual(self.classify(runner_info(), boot=BOOT_B), (cancel.GONE, "boot_id_changed"))

    def test_dead_pid_is_gone(self):
        self.assertEqual(self.classify(runner_info(), liveness=identity.DEAD), (cancel.GONE, "pid_not_alive"))

    def test_different_start_ticks_is_gone_pid_reused(self):
        self.assertEqual(self.classify(runner_info(), ticks=2000), (cancel.GONE, "pid_reused"))

    def test_zombie_is_gone(self):
        self.assertEqual(self.classify(runner_info(), state="Z"), (cancel.GONE, "pid_zombie"))

    def test_missing_or_incomplete_identity_is_unverifiable(self):
        for info in (None, "x", {}, {"pid": FAKE_PID}, runner_info(ticks=None), {**runner_info(), "boot_id": ""}):
            with self.subTest(info=info):
                verdict, _ = self.classify(info)
                self.assertEqual(verdict, cancel.UNVERIFIABLE)

    def test_pid_one_zero_negative_and_bool_are_unverifiable(self):
        for pid in (0, 1, -1, True, "123", None):
            with self.subTest(pid=pid):
                verdict, _ = self.classify(runner_info(pid=pid))
                self.assertEqual(verdict, cancel.UNVERIFIABLE)

    def test_protected_pid_is_unverifiable(self):
        self.assertEqual(self.classify(runner_info(pid=900)), (cancel.UNVERIFIABLE, "protected_pid"))

    def test_unreadable_boot_id_start_ticks_or_liveness_is_unverifiable(self):
        self.assertEqual(self.classify(runner_info(), boot=None), (cancel.UNVERIFIABLE, "boot_id_unreadable"))
        self.assertEqual(self.classify(runner_info(), ticks=None), (cancel.UNVERIFIABLE, "start_ticks_unreadable"))
        self.assertEqual(
            self.classify(runner_info(), liveness=identity.UNKNOWN), (cancel.UNVERIFIABLE, "pid_liveness_unknown")
        )


class TestSignalTargetRefusal(unittest.TestCase):
    def test_refuses_non_integers_and_group_or_init_pids(self):
        for pid in (None, "12", 1.5, True, False, 0, 1, -1, -4242):
            with self.subTest(pid=pid):
                self.assertIsNotNone(cancel.signal_target_refusal(pid, frozenset()))

    def test_refuses_this_process_its_parent_and_ancestors(self):
        self.assertEqual(cancel.signal_target_refusal(os.getpid()), "protected_pid")
        self.assertEqual(cancel.signal_target_refusal(os.getppid()), "protected_pid")
        self.assertEqual(cancel.signal_target_refusal(777, frozenset({777})), "protected_pid")

    def test_accepts_an_ordinary_pid(self):
        self.assertIsNone(cancel.signal_target_refusal(FAKE_PID, frozenset({900})))

    def test_ancestor_chain_includes_parent_and_stops_at_init(self):
        chain = identity.ancestor_pids()
        self.assertIn(os.getppid(), chain)
        self.assertNotIn(os.getpid(), chain)


class TestCancelRunningVerifiedStop(CancelTestBase):
    def test_cancelled_only_after_identity_read_proves_the_executor_is_gone(self):
        record = self.make_running()
        probes = FakeProbes(exit_after=0.4)
        result = self.cancel(record, probes)

        self.assertEqual(result["outcome"], "cancelled")
        self.assertEqual(result["state"], "cancelled")
        self.assertEqual(result["reason"], cancel.REASON_STOP_VERIFIED)
        self.assertIsNone(result["error"])
        # Exactly one signal, to exactly the recorded identity.
        self.assertEqual(probes.signals, [(FAKE_PID, 1000, BOOT_A)])

        saved = self.on_disk(record)
        self.assertEqual(saved["state"], "cancelled")
        info = saved["cancellation"]
        self.assertEqual(info["status"], cancel.STATUS_STOPPED)
        self.assertEqual(info["requested_by"], "op-1")
        self.assertEqual(info["verified_by"], "pid_not_alive")
        self.assertTrue(info["partial_effects_possible"])  # backup mutates
        self.assertEqual(info["previous_runner"]["pid"], FAKE_PID)
        self.assertNotIn("previous_runner", result["cancellation"])
        self.assertEqual(saved["history"][-1]["to"], "cancelled")
        self.assertIsNone(saved["error"])

        self.assertEqual(self.audit_events()[-3:], ["cancel_requested", "cancel_signal_sent", "cancelled"])
        audit.verify_chain(self.root)

    def test_read_only_operation_reports_no_partial_effects(self):
        record = self.make_running(operation="status", key="idem-status")
        result = self.cancel(record, FakeProbes())
        self.assertEqual(result["outcome"], "cancelled")
        self.assertFalse(self.on_disk(record)["cancellation"]["partial_effects_possible"])

    def test_a_zombie_executor_counts_as_stopped(self):
        record = self.make_running()
        probes = FakeProbes(exit_after=None)
        probes._on_signal = lambda: setattr(probes, "_state", "Z")
        result = self.cancel(record, probes)
        self.assertEqual(result["outcome"], "cancelled")
        self.assertEqual(self.on_disk(record)["cancellation"]["verified_by"], "pid_zombie")

    def test_intent_is_persisted_and_audited_before_the_signal_is_sent(self):
        record = self.make_running()
        seen = {}

        def at_signal():
            saved = self.on_disk(record)
            seen["status"] = saved.get("cancellation", {}).get("status")
            seen["state"] = saved["state"]
            seen["events"] = self.audit_events()

        self.cancel(record, FakeProbes(on_signal=at_signal))
        self.assertEqual(seen["status"], cancel.STATUS_REQUESTED)
        self.assertEqual(seen["state"], "running")
        self.assertEqual(seen["events"][-1], "cancel_requested")


class TestCancelRunningNeverReportsSuccessWithoutProof(CancelTestBase):
    def test_executor_still_alive_at_the_deadline_is_outcome_unknown_and_stays_running(self):
        record = self.make_running()
        probes = FakeProbes(exit_after=None)  # SIGTERM accepted, process never exits
        result = self.cancel(record, probes)

        self.assertEqual(result["outcome"], "failed")
        self.assertEqual(result["state"], "running")
        self.assertEqual(result["error"]["code"], "outcome_unknown")
        self.assertTrue(result["error"]["retryable"])
        self.assertEqual(result["reason"], cancel.REASON_STOP_UNCONFIRMED)
        saved = self.on_disk(record)
        self.assertEqual(saved["state"], "running")
        self.assertEqual(saved["cancellation"]["status"], cancel.STATUS_STOP_UNCONFIRMED)
        # No escalation: exactly one SIGTERM, never a second signal or SIGKILL.
        self.assertEqual(len(probes.signals), 1)
        self.assertIn("cancel_not_confirmed", self.audit_events())
        self.assertNotIn("cancelled", self.audit_events())
        audit.verify_chain(self.root)

    def test_the_wait_is_bounded_by_the_fake_clock(self):
        record = self.make_running()
        probes = FakeProbes(exit_after=None)
        self.cancel(record, probes)
        self.assertGreaterEqual(probes.clock, 1.0)
        self.assertLess(probes.clock, 1.0 + 2 * cancel.POLL_INTERVAL_SECONDS)

    def test_unverifiable_identity_is_never_signalled(self):
        cases = {
            "legacy record without runner": dict(runner_value=None),
            "no start ticks": dict(runner_value=runner_info(ticks=None)),
            "no boot id": dict(runner_value={**runner_info(), "boot_id": None}),
            "pid 1": dict(runner_value=runner_info(pid=1)),
        }
        for label, kwargs in cases.items():
            with self.subTest(label), tempfile.TemporaryDirectory() as td:
                self.root = Path(td) / "state"
                store.paths.ensure_layout(self.root)
                record = self.make_running(**kwargs)
                probes = FakeProbes()
                result = self.cancel(record, probes)
                self.assertEqual(probes.signals, [])
                self.assertEqual(result["outcome"], "failed")
                self.assertEqual(result["error"]["code"], "outcome_unknown")
                self.assertFalse(result["error"]["retryable"])
                self.assertEqual(result["state"], "running")
                self.assertEqual(self.on_disk(record)["cancellation"]["status"], cancel.STATUS_REFUSED)

    def test_protected_pid_is_never_signalled(self):
        record = self.make_running(runner_value=runner_info(pid=901))
        probes = FakeProbes()
        result = self.cancel(record, probes)
        self.assertEqual(probes.signals, [])
        self.assertEqual(result["reason"], "protected_pid")
        self.assertEqual(self.on_disk(record)["state"], "running")

    def test_executor_without_cancel_support_is_never_signalled(self):
        for support in (None, 0, True, "1"):
            with self.subTest(support=support), tempfile.TemporaryDirectory() as td:
                self.root = Path(td) / "state"
                store.paths.ensure_layout(self.root)
                record = self.make_running(runner_value=runner_info(cancel_support=support))
                probes = FakeProbes()
                result = self.cancel(record, probes)
                self.assertEqual(probes.signals, [])
                self.assertEqual(result["reason"], cancel.REASON_CANCEL_UNSUPPORTED)
                self.assertEqual(result["state"], "running")

    def test_signal_failures_leave_the_job_running(self):
        for outcome in ("denied", "unsupported", "error", "refused"):
            with self.subTest(outcome), tempfile.TemporaryDirectory() as td:
                self.root = Path(td) / "state"
                store.paths.ensure_layout(self.root)
                record = self.make_running()
                result = self.cancel(record, FakeProbes(signal_result=outcome))
                self.assertEqual(result["outcome"], "failed")
                self.assertEqual(result["reason"], f"signal_{outcome}")
                self.assertEqual(self.on_disk(record)["state"], "running")

    def test_identity_that_changes_at_signal_time_and_stays_unprovable_is_refused(self):
        record = self.make_running()
        result = self.cancel(record, FakeProbes(signal_result="identity_mismatch"))
        self.assertEqual(result["outcome"], "failed")
        self.assertEqual(result["reason"], cancel.REASON_IDENTITY_CHANGED)
        self.assertEqual(self.on_disk(record)["state"], "running")


class TestCancelRunningExecutorAlreadyGone(CancelTestBase):
    """The executor ended without our help: nothing was stopped, so the
    result is never `cancelled`; read-back reconciliation decides."""

    @contextlib.contextmanager
    def host_gone(self, readback):
        with mock.patch.object(identity, "current_boot_id", return_value=BOOT_A), \
             mock.patch.object(identity, "pid_liveness", return_value=identity.DEAD), \
             mock.patch.object(identity, "process_start_ticks", return_value=None), \
             mock.patch.object(runner, "_run_argv", return_value=readback) as run_argv:
            yield run_argv

    def test_already_dead_executor_goes_to_reconcile_not_cancelled(self):
        record = self.make_running()
        probes = FakeProbes(liveness=identity.DEAD)
        with self.host_gone(READBACK_MISMATCH):
            result = self.cancel(record, probes)
        self.assertEqual(probes.signals, [])
        self.assertEqual(result["outcome"], "reconciled")
        self.assertEqual(result["state"], "failed")
        self.assertEqual(result["error"]["code"], "reconciliation_mismatch")
        self.assertTrue(result["reason"].startswith("executor_already_gone:"))
        saved = self.on_disk(record)
        self.assertEqual(saved["state"], "failed")
        self.assertEqual(saved["cancellation"]["status"], cancel.STATUS_EXECUTOR_GONE)
        self.assertIn("reconciled_orphan", self.audit_events())
        self.assertNotIn("cancelled", self.audit_events())

    def test_already_dead_executor_with_matching_readback_is_succeeded_not_cancelled(self):
        record = self.make_running()
        with self.host_gone(READBACK_MATCH):
            result = self.cancel(record, FakeProbes(liveness=identity.DEAD))
        self.assertEqual(result["state"], "succeeded")
        self.assertNotEqual(result["outcome"], "cancelled")

    def test_boot_id_change_is_handled_the_same_way(self):
        record = self.make_running()
        with self.host_gone(READBACK_MATCH):
            result = self.cancel(record, FakeProbes(boot=BOOT_B))
        self.assertEqual(result["state"], "succeeded")

    def test_gone_at_signal_time_falls_back_to_reconcile(self):
        record = self.make_running()
        probes = FakeProbes(signal_result="gone")
        # Classified MATCH first (alive), then the signal reports `gone`, then
        # re-classification proves it gone.
        calls = {"n": 0}

        def liveness(pid):
            calls["n"] += 1
            return identity.ALIVE if calls["n"] == 1 else identity.DEAD

        probes.liveness = liveness  # type: ignore[method-assign]
        with self.host_gone(READBACK_MISMATCH):
            result = self.cancel(record, probes)
        self.assertEqual(result["outcome"], "reconciled")
        self.assertEqual(len(probes.signals), 1)


class TestCancelRunningRaces(CancelTestBase):
    def test_runner_finishing_before_the_stop_is_finalized_is_never_overwritten(self):
        record = self.make_running()

        def runner_saves_terminal_state_then_exits():
            current = store.load_job(record["job_id"], self.root)
            store.apply_transition(current, "succeeded", "system", note="finished just in time")
            store.save_job(current, self.root)

        result = self.cancel(record, FakeProbes(on_signal=runner_saves_terminal_state_then_exits))
        self.assertEqual(result["outcome"], "unchanged")
        self.assertEqual(result["state"], "succeeded")
        self.assertEqual(self.on_disk(record)["state"], "succeeded")
        self.assertNotIn("cancelled", self.audit_events())

    def test_a_retry_that_replaced_the_runner_identity_is_not_touched(self):
        record = self.make_running()

        def new_run_started():
            current = store.load_job(record["job_id"], self.root)
            current["runner"] = runner_info(pid=FAKE_PID + 1, ticks=5000)
            store.save_job(current, self.root)

        result = self.cancel(record, FakeProbes(on_signal=new_run_started))
        self.assertEqual(result["outcome"], "unchanged")
        saved = self.on_disk(record)
        self.assertEqual(saved["state"], "running")
        self.assertEqual(saved["runner"]["pid"], FAKE_PID + 1)

    def test_reconcile_leaves_a_record_with_a_cancellation_in_progress_alone(self):
        record = self.make_running()
        saved = self.on_disk(record)
        saved["cancellation"] = {"status": cancel.STATUS_REQUESTED, "requested_at": store.now_iso(), "requested_by": "op-1"}
        store.save_job(saved, self.root)
        with mock.patch.object(runner, "_run_argv") as run_argv, \
             mock.patch.object(identity, "current_boot_id", return_value=BOOT_B):
            result = reconcile.reconcile_job(self.on_disk(record), self.root)
        run_argv.assert_not_called()
        self.assertEqual(result["outcome"], "unchanged")
        self.assertEqual(result["reason"], reconcile.REASON_CANCELLATION_IN_PROGRESS)
        self.assertEqual(self.on_disk(record)["state"], "running")

    def test_reconcile_resumes_when_the_cancellation_intent_is_stale(self):
        record = self.make_running()
        saved = self.on_disk(record)
        stale = (datetime.now(timezone.utc) - timedelta(days=1)).strftime("%Y-%m-%dT%H:%M:%SZ")
        saved["cancellation"] = {"status": cancel.STATUS_SIGNALLED, "requested_at": stale, "requested_by": "op-1"}
        store.save_job(saved, self.root)
        self.assertFalse(cancel.cancellation_in_progress(saved))
        with mock.patch.object(runner, "_run_argv", return_value=READBACK_MISMATCH), \
             mock.patch.object(identity, "current_boot_id", return_value=BOOT_B):
            result = reconcile.reconcile_job(self.on_disk(record), self.root)
        self.assertEqual(result["outcome"], "reconciled")


class TestCancelRunningGuards(CancelTestBase):
    def test_no_local_tenant_is_refused_before_anything_is_written(self):
        record = self.make_running()
        before = store.paths.audit_log_path(self.root).read_text()
        os.environ.pop("OMES_JOBS_TENANT_ID")
        probes = FakeProbes()
        with self.assertRaises(store.TenantNotConfiguredError):
            self.cancel(record, probes)
        self.assertEqual(probes.signals, [])
        self.assertNotIn("cancellation", self.on_disk(record))
        self.assertEqual(store.paths.audit_log_path(self.root).read_text(), before)

    def test_another_tenants_job_is_refused(self):
        record = self.make_running()
        os.environ["OMES_JOBS_TENANT_ID"] = "tenant-other"
        probes = FakeProbes()
        with self.assertRaises(store.CrossTenantError):
            self.cancel(record, probes)
        self.assertEqual(probes.signals, [])
        self.assertNotIn("cancellation", self.on_disk(record))

    def test_another_server_is_refused(self):
        record = self.make_running()
        os.environ["OMES_JOBS_SERVER_ID"] = "srv-other"
        with self.assertRaises(store.CrossTenantError):
            self.cancel(record, FakeProbes())

    def test_a_job_that_is_not_running_is_rejected(self):
        record, _ = store.submit(make_request(idempotency_key="idem-queued"), root=self.root)
        with self.assertRaises(store.InvalidTransitionError):
            cancel.cancel_running(record, self.root, "op-1", probes=FakeProbes())

    def test_store_cancel_primitive_still_rejects_running(self):
        record = self.make_running()
        with self.assertRaises(store.InvalidTransitionError):
            store.cancel(self.on_disk(record), actor="op-1", root=self.root)

    def test_running_to_cancelled_is_a_valid_transition(self):
        self.assertIn("cancelled", store.TRANSITIONS["running"])
        record = store.new_job_record(make_request())
        store.apply_transition(record, "approved", "t")
        store.apply_transition(record, "running", "t")
        store.apply_transition(record, "cancelled", "t")
        self.assertEqual(record["state"], "cancelled")

    def test_wait_seconds_env_is_bounded(self):
        self.assertEqual(cancel.stop_wait_seconds(), cancel.DEFAULT_STOP_WAIT_SECONDS)
        for raw, expected in (("5", 5.0), ("0", 30.0), ("-1", 30.0), ("301", 30.0), ("abc", 30.0), ("300", 300.0)):
            os.environ["OMES_JOBS_CANCEL_WAIT_SECONDS"] = raw
            self.assertEqual(cancel.stop_wait_seconds(), expected, raw)


class TestCancelCli(CancelTestBase):
    def setUp(self):
        super().setUp()
        os.environ["OMES_STATE_DIR"] = str(Path(self._tmp) / "state")

    def run_cli(self, *argv):
        buf, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(err):
            code = cli.main(list(argv))
        return code, buf.getvalue(), err.getvalue()

    def test_running_job_is_routed_to_cancel_running_and_exit_0_only_when_cancelled(self):
        record = self.make_running()
        cancelled = {"job_id": record["job_id"], "outcome": "cancelled", "state": "cancelled", "reason": "stop_verified", "error": None}
        with mock.patch.object(cancel, "cancel_running", return_value=cancelled) as stub:
            code, out, _ = self.run_cli("cancel", record["job_id"], "--actor", "op-1", "--json")
        self.assertEqual(code, cli.EX_OK)
        self.assertEqual(json.loads(out)["outcome"], "cancelled")
        self.assertEqual(stub.call_args.kwargs["actor"], "op-1")

        failed = {
            "job_id": record["job_id"], "outcome": "failed", "state": "running", "reason": "stop_not_confirmed_before_deadline",
            "error": {"code": "outcome_unknown", "message": "not proven", "retryable": True},
        }
        with mock.patch.object(cancel, "cancel_running", return_value=failed):
            code, out, _ = self.run_cli("cancel", record["job_id"], "--actor", "op-1", "--json")
        self.assertEqual(code, cli.EX_ERROR)
        self.assertEqual(json.loads(out)["error"]["code"], "outcome_unknown")

        with mock.patch.object(cancel, "cancel_running", return_value=failed):
            code, out, err = self.run_cli("cancel", record["job_id"], "--actor", "op-1")
        self.assertEqual(code, cli.EX_ERROR)
        self.assertIn("not cancelled", out)
        self.assertIn("outcome_unknown", err)

    def test_running_cancel_without_a_tenant_reports_tenant_not_configured(self):
        record = self.make_running()
        os.environ.pop("OMES_JOBS_TENANT_ID")
        code, out, _ = self.run_cli("cancel", record["job_id"], "--actor", "op-1", "--json")
        self.assertEqual(code, cli.EX_ERROR)
        self.assertEqual(json.loads(out)["error"], "tenant_not_configured")
        self.assertEqual(self.on_disk(record)["state"], "running")

    def test_running_cancel_cross_tenant_reports_cross_tenant_rejected(self):
        record = self.make_running()
        os.environ["OMES_JOBS_TENANT_ID"] = "tenant-other"
        code, out, _ = self.run_cli("cancel", record["job_id"], "--actor", "op-1", "--json")
        self.assertEqual(code, cli.EX_ERROR)
        self.assertEqual(json.loads(out)["error"], "cross_tenant_rejected")

    def test_queued_job_cancel_is_unchanged(self):
        record, _ = store.submit(make_request(idempotency_key="idem-queued-cli"), root=self.root)
        with mock.patch.object(cancel, "cancel_running") as stub:
            code, out, _ = self.run_cli("cancel", record["job_id"], "--actor", "op-1")
        stub.assert_not_called()
        self.assertEqual(code, cli.EX_OK)
        self.assertIn("cancelled by op-1", out)
        self.assertEqual(self.on_disk(record)["state"], "cancelled")

    def test_run_command_reports_a_cancellation_stop_and_leaves_the_record_running(self):
        record, _ = store.submit(make_request(operation="status", idempotency_key="idem-run-cancelled"), root=self.root)
        with mock.patch.object(runner, "_run_argv", side_effect=runner.RunCancelledError("stopped")):
            code, out, err = self.run_cli("run", record["job_id"], "--json")
        self.assertEqual(code, cli.EX_ERROR)
        self.assertEqual(json.loads(out)["state"], "running")
        self.assertIn("cancellation request", err)
        self.assertEqual(self.on_disk(record)["state"], "running")


class TestRunnerCancellationSupport(CancelTestBase):
    def test_run_records_cancel_support_and_installs_then_restores_the_handler(self):
        record, _ = store.submit(make_request(operation="status", idempotency_key="idem-support"), root=self.root)
        before = signal.getsignal(signal.SIGTERM)
        seen = {}

        def fake_run_argv(argv):
            seen["handler"] = signal.getsignal(signal.SIGTERM)
            seen["runner"] = store.load_job(record["job_id"], self.root).get("runner")
            return {"ok": True, "timed_out": False, "duration_seconds": 0.0, "parsed": {"ok": True}, "output_tail": ""}

        with mock.patch.object(runner, "_run_argv", side_effect=fake_run_argv):
            runner.run(record, actor="op-1", root=self.root)
        self.assertIs(seen["handler"], runner._on_cancel_signal)
        self.assertEqual(seen["runner"]["cancel_support"], runner.CANCEL_SUPPORT_VERSION)
        self.assertEqual(signal.getsignal(signal.SIGTERM), before)

    def test_cancel_request_stops_only_the_runners_own_child_and_leaves_the_record_running(self):
        record, _ = store.submit(make_request(operation="status", idempotency_key="idem-child"), root=self.root)
        children: list[subprocess.Popen] = []
        real_popen = subprocess.Popen

        def tracking_popen(*args, **kwargs):
            proc = real_popen(*args, **kwargs)
            children.append(proc)
            return proc

        env = {"OMES_JOBS_TEST_MODE": "1", "OMES_JOBS_TEST_ARGV_OVERRIDE": json.dumps(["sleep", "30"])}
        # Simulates the delivery of SIGTERM to this runner by calling its
        # handler from a timer thread: no real signal is sent to anything.
        timer = threading.Timer(0.5, runner._on_cancel_signal, args=(signal.SIGTERM, None))
        try:
            with mock.patch.dict(os.environ, env), mock.patch.object(runner.subprocess, "Popen", side_effect=tracking_popen):
                timer.start()
                with self.assertRaises(runner.RunCancelledError):
                    runner.run(record, actor="op-1", root=self.root)
        finally:
            timer.cancel()
            for child in children:
                if child.poll() is None:
                    child.kill()
                    child.wait()
        self.assertEqual(len(children), 1)
        self.assertEqual(children[0].returncode, -signal.SIGTERM)
        saved = self.on_disk(record)
        self.assertEqual(saved["state"], "running")
        self.assertEqual(saved["runner"]["cancel_support"], runner.CANCEL_SUPPORT_VERSION)
        self.assertFalse(runner._CANCEL["requested"])

    def test_child_that_ignores_sigterm_is_killed_after_the_grace_period(self):
        record, _ = store.submit(make_request(operation="status", idempotency_key="idem-stubborn"), root=self.root)
        children: list[subprocess.Popen] = []
        real_popen = subprocess.Popen

        def tracking_popen(*args, **kwargs):
            proc = real_popen(*args, **kwargs)
            children.append(proc)
            return proc

        stubborn = [sys.executable, "-c", "import signal,time; signal.signal(signal.SIGTERM, signal.SIG_IGN); time.sleep(30)"]
        env = {"OMES_JOBS_TEST_MODE": "1", "OMES_JOBS_TEST_ARGV_OVERRIDE": json.dumps(stubborn)}
        timer = threading.Timer(1.0, runner._on_cancel_signal, args=(signal.SIGTERM, None))
        try:
            with mock.patch.dict(os.environ, env), \
                 mock.patch.object(runner.subprocess, "Popen", side_effect=tracking_popen), \
                 mock.patch.object(runner, "CHILD_TERM_GRACE_SECONDS", 0.5):
                timer.start()
                with self.assertRaises(runner.RunCancelledError):
                    runner.run(record, actor="op-1", root=self.root)
        finally:
            timer.cancel()
            for child in children:
                if child.poll() is None:
                    child.kill()
                    child.wait()
        self.assertEqual(children[0].returncode, -signal.SIGKILL)

    def test_cancel_requested_before_the_command_starts_never_spawns_it(self):
        runner._CANCEL["requested"] = True
        try:
            with mock.patch.object(runner.subprocess, "Popen") as popen:
                with self.assertRaises(runner.RunCancelledError):
                    runner._run_argv(["status", "--json"])
            popen.assert_not_called()
        finally:
            runner._CANCEL["requested"] = False

    def test_timeout_still_classified_retryable_with_the_popen_based_wait(self):
        env = {"OMES_JOBS_TEST_MODE": "1", "OMES_JOBS_TEST_ARGV_OVERRIDE": json.dumps(["sleep", "5"]), "OMES_JOBS_TIMEOUT_SECONDS": "0.3"}
        with mock.patch.dict(os.environ, env):
            result = runner._run_argv(["status", "--json"])
        self.assertTrue(result["timed_out"])
        self.assertFalse(result["ok"])
        self.assertTrue(result["error"]["retryable"])


@unittest.skipUnless(
    hasattr(os, "pidfd_open") and hasattr(signal, "pidfd_send_signal") and identity.current_boot_id(),
    "needs pidfd and a readable boot id",
)
class TestRealSpawnedChild(unittest.TestCase):
    """Uses a real child this test spawned (`sleep`); only that Popen pid is
    ever signalled, and it is always reaped in `finally`."""

    def spawn(self) -> subprocess.Popen:
        return subprocess.Popen(["sleep", "30"])

    def test_verified_sigterm_stops_the_matching_child(self):
        proc = self.spawn()
        try:
            ticks = identity.process_start_ticks(proc.pid)
            self.assertIsNotNone(ticks)
            self.assertEqual(cancel.send_verified_sigterm(proc.pid, ticks, identity.current_boot_id()), "sent")
            self.assertEqual(proc.wait(timeout=10), -signal.SIGTERM)
        finally:
            if proc.poll() is None:
                proc.kill()
                proc.wait()

    def test_mismatching_start_ticks_or_boot_id_sends_nothing(self):
        proc = self.spawn()
        try:
            ticks = identity.process_start_ticks(proc.pid)
            boot = identity.current_boot_id()
            self.assertEqual(cancel.send_verified_sigterm(proc.pid, ticks + 1, boot), "identity_mismatch")
            self.assertEqual(cancel.send_verified_sigterm(proc.pid, ticks, BOOT_B), "identity_mismatch")
            self.assertIsNone(proc.poll())  # still running: nothing was sent
        finally:
            proc.kill()
            proc.wait()

    def test_end_to_end_cancel_of_a_real_executor_with_default_probes(self):
        tmp = tempfile.mkdtemp(prefix="omes-jobs-cancel-real-")
        root = Path(tmp) / "state"
        store.paths.ensure_layout(root)
        os.environ["OMES_JOBS_TENANT_ID"] = "tenant-acme"
        proc = self.spawn()
        try:
            record, _ = store.submit(make_request(idempotency_key="idem-real"), root=root)
            store.apply_transition(record, "approved", "t")
            store.apply_transition(record, "running", "t")
            record["runner"] = runner_info(
                pid=proc.pid, boot_id=identity.current_boot_id(), ticks=identity.process_start_ticks(proc.pid)
            )
            store.save_job(record, root)
            result = cancel.cancel_running(store.load_job(record["job_id"], root), root, "op-1", wait_seconds=10)
            self.assertEqual(result["outcome"], "cancelled", result)
            self.assertEqual(store.load_job(record["job_id"], root)["state"], "cancelled")
            self.assertEqual(proc.wait(timeout=10), -signal.SIGTERM)
        finally:
            os.environ.pop("OMES_JOBS_TENANT_ID", None)
            if proc.poll() is None:
                proc.kill()
                proc.wait()
            shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    unittest.main()
