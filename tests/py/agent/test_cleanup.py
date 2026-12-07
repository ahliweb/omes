"""tests/py/agent/test_cleanup.py - orphan container cleanup and workspace
retention for OMES-owned agent workloads (issue #276).

Containers are driven through an injected fake runner (no docker daemon is
ever contacted); workspaces use a temporary OMES_STATE_DIR. Nothing real is
stopped, removed or signalled.
"""
from __future__ import annotations

import json
import os
import shutil
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from . import _pathfix  # noqa: F401

from agent import cleanup, compose  # noqa: E402

DAY = 86400
NOW = 1_800_000_000.0  # fixed "now" (2027-01-15)


def _ts(epoch: float) -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%S.123456789Z", time.gmtime(epoch))


def _cid(n: int) -> str:
    return f"{n:064x}"


class Env(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.mkdtemp(prefix="omes-cleanup-test-")
        self.state = Path(self._tmp) / "state"
        self.state.mkdir()
        patcher = mock.patch.dict(os.environ, {"OMES_STATE_DIR": str(self.state)})
        patcher.start()
        self.addCleanup(patcher.stop)
        self.addCleanup(shutil.rmtree, self._tmp, ignore_errors=True)
        self.instance = compose.instance_id()


def _container(
    n: int, name: str, *, agent: str = "gone", status: str = "exited", age_days: float = 40, stopped_days: float = None,
    component: str = "agent", instance: str = None, project: str = None, compose_project="same", labels_extra=None, managed="true",
) -> dict:
    project = project or f"omes-agent-{agent}"
    running = status in ("running", "paused", "restarting")
    labels = {
        compose.LABEL_MANAGED: managed,
        compose.LABEL_INSTANCE: instance,
        compose.LABEL_PROJECT: project,
        compose.LABEL_COMPONENT: component,
        compose.LABEL_AGENT: agent,
    }
    if compose_project == "same":
        labels["com.docker.compose.project"] = project
    elif compose_project is not None:
        labels["com.docker.compose.project"] = compose_project
    if labels_extra:
        labels.update(labels_extra)
    stopped = age_days if stopped_days is None else stopped_days
    return {
        "Id": _cid(n),
        "Name": "/" + name,
        "Created": _ts(NOW - age_days * DAY),
        "Config": {"Labels": labels},
        "State": {
            "Status": status,
            "Running": running,
            "FinishedAt": "0001-01-01T00:00:00Z" if running else _ts(NOW - stopped * DAY),
        },
    }


class FakeDocker:
    def __init__(self, containers, ps_rc=0, inspect_rc=0, rm_rc=0, stop_rc=0, keep_after_rm=False):
        self.containers = {c["Id"]: c for c in containers}
        self.calls = []
        self.ps_rc, self.inspect_rc, self.rm_rc, self.stop_rc = ps_rc, inspect_rc, rm_rc, stop_rc
        self.keep_after_rm = keep_after_rm

    def __call__(self, cmd, timeout):
        self.calls.append(list(cmd))
        sub = cmd[1]
        if sub == "ps":
            if self.ps_rc != 0:
                return self.ps_rc, "", "Cannot connect to the Docker daemon"
            return 0, "\n".join(self.containers), ""
        if sub == "inspect":
            if self.inspect_rc != 0:
                return self.inspect_rc, "", "daemon error"
            ids = cmd[4:]
            missing = [i for i in ids if i not in self.containers]
            if missing:
                return 1, "[]", f"Error: No such container: {missing[0]}"
            return 0, json.dumps([self.containers[i] for i in ids]), ""
        if sub == "stop":
            if self.stop_rc != 0:
                return self.stop_rc, "", "stop failed"
            self.containers[cmd[-1]]["State"].update(Running=False, Status="exited", FinishedAt=_ts(NOW))
            return 0, cmd[-1], ""
        if sub == "rm":
            if self.rm_rc != 0:
                return self.rm_rc, "", "cannot remove"
            if cmd[-1] not in self.containers:
                return 1, "", f"Error: No such container: {cmd[-1]}"
            if self.containers[cmd[-1]]["State"]["Running"]:
                return 1, "", "cannot remove a running container"
            if not self.keep_after_rm:
                del self.containers[cmd[-1]]
            return 0, cmd[-1], ""
        return -1, "", "unexpected command"

    def mutating(self):
        return [c for c in self.calls if c[1] in ("stop", "rm")]


def _declared(containers=(), agents=(), errors=(), unmatched=()):
    return {"containers": set(containers), "agents": set(agents), "unmatchedStateAgents": set(unmatched), "errors": list(errors)}


class TestRetentionValidation(unittest.TestCase):
    def test_validate_retention_days(self):
        self.assertIsNone(cleanup.validate_retention_days(1))
        self.assertIsNone(cleanup.validate_retention_days(30))
        self.assertIsNone(cleanup.validate_retention_days(3650))
        for bad in (0, -1, 3651, "7", 7.5, True, None):
            self.assertIsNotNone(cleanup.validate_retention_days(bad), bad)

    def test_default_is_the_conservative_window(self):
        self.assertEqual(cleanup.DEFAULT_RETENTION_DAYS, 30)
        self.assertEqual(cleanup.MIN_RETENTION_DAYS, 1)

    def test_check_rejects_a_bad_window(self):
        with self.assertRaises(ValueError):
            cleanup.check(_declared(), retention_days=0)


class TestContainerClassification(Env):
    def _check(self, containers, declared=None, include_running=False, **kw):
        fake = FakeDocker(containers, **kw)
        report = cleanup.check(declared or _declared(), include_running=include_running, runner=fake, now=NOW)
        return report, fake

    def test_orphan_of_absent_agent_past_window_is_removable(self):
        c = _container(1, "omes-agent-gone-gone", instance=self.instance)
        report, fake = self._check([c])
        self.assertEqual(report["status"], "findings")
        [item] = report["items"]
        self.assertTrue(item["removable"])
        self.assertEqual(item["action"], "remove")
        self.assertEqual(item["code"], "CONTAINER_REMOVABLE")
        self.assertEqual(item["orphanReason"], "ORPHAN_AGENT_ABSENT")
        self.assertEqual(item["id"], _cid(1))
        self.assertEqual(report["removable"], 1)
        self.assertEqual(report["notOwned"], [])

    def test_check_is_read_only_and_uses_fixed_argv(self):
        c = _container(1, "omes-agent-gone-gone", instance=self.instance)
        _report, fake = self._check([c])
        self.assertEqual(fake.mutating(), [])
        self.assertEqual(
            fake.calls,
            [
                ["docker", "ps", "-a", "--no-trunc", "--filter", "label=com.ahliweb.omes.managed=true", "--format", "{{.ID}}"],
                ["docker", "inspect", "--type", "container", _cid(1)],
            ],
        )

    def test_orphan_inside_window_is_kept(self):
        c = _container(1, "omes-agent-gone-gone", instance=self.instance, age_days=40, stopped_days=5)
        report, _ = self._check([c])
        [item] = report["items"]
        self.assertFalse(item["removable"])
        self.assertEqual(item["code"], "CONTAINER_RETAINED_WITHIN_WINDOW")
        self.assertIn("eligibleAt", item)
        self.assertEqual(report["status"], "findings")

    def test_window_is_configurable_and_boundary_is_strict(self):
        c = _container(1, "n", instance=self.instance, age_days=40, stopped_days=10)
        for days, removable in ((9, True), (10, True), (11, False)):
            with self.subTest(days=days):
                fake = FakeDocker([c])
                report = cleanup.check(_declared(), retention_days=days, runner=fake, now=NOW)
                self.assertEqual(report["items"][0]["removable"], removable)

    def test_declared_container_is_never_an_orphan(self):
        c = _container(1, "omes-agent-live-live", agent="live", status="running", age_days=400, instance=self.instance)
        report, fake = self._check([c], declared=_declared(containers=["omes-agent-live-live"], agents=["live"]))
        self.assertEqual(report["status"], "ok")
        self.assertEqual(report["items"], [])
        self.assertEqual(report["containers"]["declared"], 1)

    def test_leftover_proxy_sidecar_of_a_declared_agent(self):
        c = _container(1, "omes-agent-live-live-egress-proxy", agent="live", component="egress-proxy", instance=self.instance)
        report, _ = self._check([c], declared=_declared(containers=["omes-agent-live-live"], agents=["live"]))
        [item] = report["items"]
        self.assertEqual(item["orphanReason"], "ORPHAN_SERVICE_NOT_DECLARED")
        self.assertTrue(item["removable"])

    def test_agent_with_state_but_no_manifest_is_kept(self):
        c = _container(1, "omes-agent-gone-gone", agent="gone", instance=self.instance)
        report, fake = self._check([c], declared=_declared(unmatched=["gone"]))
        [item] = report["items"]
        self.assertEqual(item["code"], "CONTAINER_AGENT_STATE_PRESENT")
        self.assertFalse(item["removable"])
        self.assertEqual(report["status"], "findings")
        result = cleanup.apply(report, _declared(unmatched=["gone"]), runner=fake, now=NOW, correlation_id="c",
                               audit_path=self.state / "audit" / "a.jsonl")
        self.assertEqual(result["status"], "noop")
        self.assertEqual(fake.mutating(), [])

    def test_shared_container_is_kept_while_any_agent_lacks_its_manifest(self):
        shared = _container(1, "omes-shared-hermes-hermes", component="shared-agent", instance=self.instance)
        shared["Config"]["Labels"].pop(compose.LABEL_AGENT)
        report, _ = self._check([shared], declared=_declared(unmatched=["other"]))
        self.assertEqual(report["items"][0]["code"], "CONTAINER_AGENT_STATE_PRESENT")
        report, _ = self._check([shared], declared=_declared())
        self.assertEqual(report["items"][0]["code"], "CONTAINER_REMOVABLE")

    def test_foreign_instance_is_never_touched(self):
        c = _container(1, "other", instance="0" * 16)
        report, _ = self._check([c])
        self.assertEqual(report["items"], [])
        [other] = report["notOwned"]
        self.assertEqual(other["code"], "CONTAINER_FOREIGN_INSTANCE")
        self.assertFalse(other["removable"])
        self.assertEqual(report["status"], "ok")

    def test_unproven_ownership_is_never_touched(self):
        cases = {
            "managed not true": _container(1, "a", instance=self.instance, managed="false"),
            "no instance label": _container(2, "b", instance=None),
            "unknown component": _container(3, "c", instance=self.instance, component="database"),
            "compose project mismatch": _container(4, "d", instance=self.instance, compose_project="someone-else"),
            "no compose project label": _container(5, "e", instance=self.instance, compose_project=None),
        }
        # an instance of None renders as a JSON null label, which must also not match
        for label, container in cases.items():
            with self.subTest(label):
                report, fake = self._check([container])
                self.assertEqual(report["items"], [])
                [other] = report["notOwned"]
                self.assertIn(other["code"], ("CONTAINER_OWNERSHIP_UNPROVEN", "CONTAINER_FOREIGN_INSTANCE"))
                self.assertFalse(other["removable"])
                self.assertEqual(fake.mutating(), [])

    def test_container_without_labels_is_unproven(self):
        c = _container(1, "plain", instance=self.instance)
        c["Config"]["Labels"] = None
        report, _ = self._check([c])
        self.assertEqual(report["notOwned"][0]["code"], "CONTAINER_OWNERSHIP_UNPROVEN")

    def test_running_orphan_needs_the_flag(self):
        c = _container(1, "omes-agent-gone-gone", status="running", age_days=40, instance=self.instance)
        report, _ = self._check([c])
        [item] = report["items"]
        self.assertFalse(item["removable"])
        self.assertEqual(item["code"], "CONTAINER_RUNNING_REQUIRES_FLAG")
        report, _ = self._check([c], include_running=True)
        [item] = report["items"]
        self.assertTrue(item["removable"])
        self.assertEqual(item["action"], "stop_and_remove")

    def test_running_orphan_inside_window_is_kept_even_with_the_flag(self):
        c = _container(1, "n", status="running", age_days=2, instance=self.instance)
        report, _ = self._check([c], include_running=True)
        self.assertEqual(report["items"][0]["code"], "CONTAINER_RETAINED_WITHIN_WINDOW")
        self.assertFalse(report["items"][0]["removable"])

    def test_unreadable_times_and_state_are_not_removable(self):
        c = _container(1, "n", instance=self.instance)
        c["Created"] = "garbage"
        c["State"]["FinishedAt"] = "0001-01-01T00:00:00Z"
        report, _ = self._check([c])
        self.assertEqual(report["items"][0]["code"], "CONTAINER_AGE_UNKNOWN")
        self.assertFalse(report["items"][0]["removable"])
        d = _container(2, "m", instance=self.instance)
        d["State"] = {"Running": "yes"}
        report, _ = self._check([d])
        self.assertEqual(report["items"][0]["code"], "CONTAINER_STATE_UNKNOWN")
        self.assertFalse(report["items"][0]["removable"])

    def test_stopped_never_started_uses_creation_time(self):
        c = _container(1, "n", status="created", instance=self.instance, age_days=40)
        c["State"]["FinishedAt"] = "0001-01-01T00:00:00Z"
        report, _ = self._check([c])
        self.assertTrue(report["items"][0]["removable"])

    def test_incomplete_declared_set_is_unknown_and_classifies_nothing(self):
        c = _container(1, "omes-agent-live-live", agent="live", instance=self.instance)
        report, fake = self._check([c], declared=_declared(errors=["manifest 'live' is invalid"]))
        self.assertEqual(report["status"], "unknown")
        self.assertEqual(report["items"], [])
        self.assertEqual(fake.calls, [])  # not even a docker call: nothing can be decided

    def test_docker_failures_are_unknown_never_ok(self):
        c = _container(1, "n", instance=self.instance)
        for kw in ({"ps_rc": 1}, {"inspect_rc": 1}, {"ps_rc": -2}):
            with self.subTest(kw=kw):
                report, _ = self._check([c], **kw)
                self.assertEqual(report["status"], "unknown")
                self.assertEqual(report["containers"]["status"], "unknown")
                self.assertEqual(report["items"], [])

    def test_unexpected_listing_is_unknown(self):
        def runner(cmd, timeout):
            return 0, "not-a-container-id", ""
        self.assertEqual(cleanup.check(_declared(), runner=runner, now=NOW)["status"], "unknown")

        c = _container(1, "n", instance=self.instance)

        def mismatch(cmd, timeout):
            if cmd[1] == "ps":
                return 0, _cid(1), ""
            return 0, json.dumps([dict(c, Id=_cid(2))]), ""
        self.assertEqual(cleanup.check(_declared(), runner=mismatch, now=NOW)["status"], "unknown")

        def not_json(cmd, timeout):
            return (0, _cid(1), "") if cmd[1] == "ps" else (0, "nope", "")
        self.assertEqual(cleanup.check(_declared(), runner=not_json, now=NOW)["status"], "unknown")

    def test_too_many_containers_is_unknown(self):
        listing = "\n".join(_cid(i) for i in range(1, cleanup.MAX_CONTAINERS + 2))
        report = cleanup.check(_declared(), runner=lambda cmd, t: (0, listing, ""), now=NOW)
        self.assertEqual(report["status"], "unknown")

    def test_docker_not_installed_is_not_applicable_not_unknown(self):
        runner = mock.Mock()
        report = cleanup.check(_declared(), docker_available=False, runner=runner, now=NOW)
        self.assertEqual(report["status"], "ok")
        self.assertEqual(report["containers"]["status"], "not_applicable")
        runner.assert_not_called()

    def test_no_containers_is_ok(self):
        report, _ = self._check([])
        self.assertEqual(report["status"], "ok")
        self.assertIsNotNone(report["planDigest"])

    def test_timestamps_with_offsets(self):
        self.assertAlmostEqual(cleanup._parse_ts("2027-01-15T12:00:00+02:00"), cleanup._parse_ts("2027-01-15T10:00:00Z"))
        self.assertAlmostEqual(cleanup._parse_ts("2027-01-15T12:00:00-02:00"), cleanup._parse_ts("2027-01-15T14:00:00Z"))
        self.assertIsNone(cleanup._parse_ts("0001-01-01T00:00:00Z"))
        self.assertIsNone(cleanup._parse_ts("2027-13-45T00:00:00Z"))
        self.assertIsNone(cleanup._parse_ts(None))


class TestApplyContainers(Env):
    def _plan(self, containers, **kw):
        include_running = kw.pop("include_running", False)
        fake = FakeDocker(containers, **kw)
        declared = _declared()
        report = cleanup.check(declared, include_running=include_running, runner=fake, now=NOW)
        return fake, declared, report

    def _apply(self, fake, declared, report, **kw):
        kw.setdefault("audit_path", self.state / "audit" / "agent-cleanup.jsonl")
        kw.setdefault("correlation_id", "test-corr-1")
        return cleanup.apply(report, declared, runner=fake, now=NOW, **kw)

    def test_removes_a_stopped_orphan_and_verifies_it(self):
        c = _container(1, "omes-agent-gone-gone", instance=self.instance)
        fake, declared, report = self._plan([c])
        result = self._apply(fake, declared, report)
        self.assertEqual(result["status"], "ok", result)
        [r] = result["results"]
        self.assertEqual((r["outcome"], r["verified"], r["retry"]), ("removed", True, "none"))
        self.assertEqual(fake.mutating(), [["docker", "rm", _cid(1)]])  # full id, no -f, no -v
        self.assertEqual(fake.containers, {})
        self.assertEqual(result["idempotencyKey"], report["planDigest"])
        self.assertEqual(result["correlationId"], "test-corr-1")
        self.assertFalse(result["dryRun"])

    def test_running_orphan_is_stopped_through_docker_then_removed(self):
        c = _container(1, "n", status="running", instance=self.instance)
        fake, declared, report = self._plan([c], include_running=True)
        result = self._apply(fake, declared, report)
        self.assertEqual(result["status"], "ok", result)
        self.assertEqual(fake.mutating(), [["docker", "stop", "--time", "30", _cid(1)], ["docker", "rm", _cid(1)]])

    def test_only_removable_targets_are_touched(self):
        removable = _container(1, "n1", instance=self.instance)
        recent = _container(2, "n2", instance=self.instance, stopped_days=3)
        foreign = _container(3, "n3", instance="f" * 16)
        running = _container(4, "n4", status="running", instance=self.instance)
        declared_c = _container(5, "keep", agent="live", instance=self.instance)
        fake = FakeDocker([removable, recent, foreign, running, declared_c])
        declared = _declared(containers=["keep"], agents=["live"])
        report = cleanup.check(declared, runner=fake, now=NOW)
        result = self._apply(fake, declared, report)
        self.assertEqual(result["status"], "ok", result)
        self.assertEqual(fake.mutating(), [["docker", "rm", _cid(1)]])
        self.assertEqual(sorted(fake.containers), sorted([_cid(i) for i in (2, 3, 4, 5)]))

    def test_dry_run_changes_nothing_and_writes_no_audit(self):
        c = _container(1, "n", instance=self.instance)
        fake, declared, report = self._plan([c])
        audit = self.state / "audit" / "agent-cleanup.jsonl"
        result = self._apply(fake, declared, report, dry_run=True)
        self.assertEqual(result["status"], "dry_run")
        self.assertEqual(len(result["targets"]), 1)
        self.assertEqual(fake.mutating(), [])
        self.assertFalse(audit.exists())

    def test_noop_when_nothing_is_removable(self):
        fake, declared, report = self._plan([])
        result = self._apply(fake, declared, report)
        self.assertEqual(result["status"], "noop")
        self.assertEqual(fake.mutating(), [])

    def test_refuses_an_unknown_report(self):
        c = _container(1, "n", instance=self.instance)
        fake = FakeDocker([c])
        declared = _declared(errors=["bad manifest"])
        report = cleanup.check(declared, runner=fake, now=NOW)
        result = self._apply(fake, declared, report)
        self.assertEqual(result["status"], "refused")
        self.assertEqual(fake.mutating(), [])
        self.assertFalse((self.state / "audit" / "agent-cleanup.jsonl").exists())

    def test_ownership_is_reproved_immediately_before_removal(self):
        c = _container(1, "n", instance=self.instance)
        fake, declared, report = self._plan([c])
        # between check and apply the container is now declared by a manifest
        declared["containers"].add("n")
        result = self._apply(fake, declared, report)
        self.assertEqual(result["results"][0]["outcome"], "skipped_changed")
        self.assertEqual(fake.mutating(), [])
        # or it lost/changed its label
        c2 = _container(2, "m", instance=self.instance)
        fake, declared, report = self._plan([c2])
        c2["Config"]["Labels"][compose.LABEL_INSTANCE] = "e" * 16
        result = self._apply(fake, declared, report)
        self.assertEqual(result["results"][0]["outcome"], "skipped_changed")
        self.assertEqual(fake.mutating(), [])
        self.assertEqual(result["status"], "partial")

    def test_container_vanishing_before_apply_is_already_absent(self):
        c = _container(1, "n", instance=self.instance)
        fake, declared, report = self._plan([c])
        fake.containers.clear()
        result = self._apply(fake, declared, report)
        self.assertEqual(result["results"][0]["outcome"], "already_absent")
        self.assertEqual(result["status"], "ok")
        self.assertEqual(fake.mutating(), [])

    def test_remove_failure_is_retryable_and_reported(self):
        c = _container(1, "n", instance=self.instance)
        fake, declared, report = self._plan([c])
        fake.rm_rc = 1
        result = self._apply(fake, declared, report)
        [r] = result["results"]
        self.assertEqual((r["outcome"], r["retry"], r["verified"]), ("failed", "retryable", False))
        self.assertEqual(result["status"], "partial")

    def test_stop_failure_prevents_removal(self):
        c = _container(1, "n", status="running", instance=self.instance)
        fake, declared, report = self._plan([c], include_running=True)
        fake.stop_rc = 1
        result = self._apply(fake, declared, report)
        self.assertEqual(result["results"][0]["outcome"], "failed")
        self.assertEqual(fake.mutating(), [["docker", "stop", "--time", "30", _cid(1)]])

    def test_post_removal_verification_failure_is_not_success(self):
        c = _container(1, "n", instance=self.instance)
        fake, declared, report = self._plan([c], keep_after_rm=True)
        result = self._apply(fake, declared, report)
        [r] = result["results"]
        self.assertEqual((r["outcome"], r["verified"], r["retry"]), ("verify_failed", False, "manual"))
        self.assertEqual(result["status"], "partial")

    def test_audit_evidence_is_hash_chained_and_complete(self):
        c = _container(1, "n", instance=self.instance)
        fake, declared, report = self._plan([c])
        audit = self.state / "audit" / "agent-cleanup.jsonl"
        self._apply(fake, declared, report)
        lines = [json.loads(line) for line in audit.read_text(encoding="utf-8").splitlines()]
        self.assertEqual([e["event"] for e in lines], ["cleanup.apply.started", "cleanup.target.removed", "cleanup.apply.finished"])
        self.assertTrue(all(e["job_id"] == "test-corr-1" for e in lines))
        self.assertEqual(lines[0]["detail"]["planDigest"], report["planDigest"])
        prev = cleanup.AUDIT_GENESIS
        import hashlib
        for e in lines:
            body = {k: v for k, v in e.items() if k != "line_hash"}
            self.assertEqual(e["prev_hash"], prev)
            self.assertEqual(e["line_hash"], hashlib.sha256((json.dumps(body, sort_keys=True) + prev).encode()).hexdigest())
            prev = e["line_hash"]
        self.assertEqual(oct(audit.stat().st_mode & 0o777), "0o600")
        text = audit.read_text(encoding="utf-8")
        self.assertNotIn("stderr", text)

    def test_unwritable_audit_aborts_before_any_mutation(self):
        c = _container(1, "n", instance=self.instance)
        fake, declared, report = self._plan([c])
        blocker = self.state / "blocked"
        blocker.write_text("a file, not a directory", encoding="utf-8")
        result = self._apply(fake, declared, report, audit_path=blocker / "agent-cleanup.jsonl")
        self.assertEqual(result["status"], "refused")
        self.assertIn("audit", result["reason"])
        self.assertEqual(fake.mutating(), [])

    def test_second_run_is_idempotent(self):
        c = _container(1, "n", instance=self.instance)
        fake, declared, report = self._plan([c])
        first = self._apply(fake, declared, report)
        self.assertEqual(first["status"], "ok")
        again = cleanup.check(declared, runner=fake, now=NOW)
        self.assertEqual(again["status"], "ok")
        second = self._apply(fake, declared, again)
        self.assertEqual(second["status"], "noop")

    def test_digest_is_stable_for_the_same_targets_and_differs_with_policy(self):
        c = _container(1, "n", instance=self.instance)
        a = cleanup.check(_declared(), runner=FakeDocker([c]), now=NOW)
        b = cleanup.check(_declared(), runner=FakeDocker([c]), now=NOW)
        self.assertEqual(a["planDigest"], b["planDigest"])
        d = cleanup.check(_declared(), retention_days=20, runner=FakeDocker([c]), now=NOW)
        self.assertNotEqual(a["planDigest"], d["planDigest"])

    def test_no_signal_or_force_flag_is_ever_passed(self):
        running = _container(1, "n", status="running", instance=self.instance)
        stopped = _container(2, "m", instance=self.instance)
        fake, declared, report = self._plan([running, stopped], include_running=True)
        self._apply(fake, declared, report)
        for call in fake.calls:
            self.assertEqual(call[0], "docker")
            self.assertIn(call[1], ("ps", "inspect", "stop", "rm"))
            for flag in ("-f", "--force", "-v", "--volumes", "kill", "--signal", "-s"):
                self.assertNotIn(flag, call)


def _make_workspace(env, agent="agent-a", wid="job-1", age_days=40, hold=False, files=None):
    old = NOW - age_days * DAY
    directory = cleanup.write_marker(agent, wid, now=old, hold=hold)
    for rel, content in (files or {"out/result.txt": "x"}).items():
        target = directory / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content, encoding="utf-8")
    _age(directory, old)
    return directory


def _age(directory: Path, epoch: float) -> None:
    for root, dirs, files in os.walk(directory):
        for name in files + dirs:
            os.utime(os.path.join(root, name), (epoch, epoch), follow_symlinks=False)
    os.utime(directory, (epoch, epoch))


class TestWorkspaces(Env):
    def _check(self, declared=None, **kw):
        return cleanup.check(declared or _declared(), docker_available=False, now=NOW, **kw)

    def test_expired_workspace_is_removable(self):
        directory = _make_workspace(self)
        report = self._check()
        self.assertEqual(report["status"], "findings")
        [item] = report["items"]
        self.assertEqual(item["code"], "WORKSPACE_EXPIRED")
        self.assertTrue(item["removable"])
        self.assertEqual(item["path"], str(directory))
        self.assertEqual(item["agent"], "agent-a")
        self.assertFalse(item["agentDeclared"])
        self.assertGreater(item["entries"], 0)

    def test_workspace_within_retention_is_not_reported(self):
        _make_workspace(self, age_days=3)
        report = self._check()
        self.assertEqual(report["status"], "ok")
        self.assertEqual(report["workspaces"]["retained"], 1)
        self.assertEqual(report["items"], [])

    def test_recent_activity_inside_keeps_an_old_workspace(self):
        directory = _make_workspace(self, age_days=60)
        fresh = directory / "out" / "result.txt"
        os.utime(fresh, (NOW - DAY, NOW - DAY))
        report = self._check()
        self.assertEqual(report["items"], [])
        self.assertEqual(report["workspaces"]["retained"], 1)

    def test_hold_exempts_an_expired_workspace(self):
        _make_workspace(self, hold=True)
        report = self._check()
        [item] = report["items"]
        self.assertEqual(item["code"], "WORKSPACE_HELD")
        self.assertFalse(item["removable"])

    def test_declared_agent_flag_follows_the_declared_set(self):
        _make_workspace(self, agent="agent-a")
        report = self._check(declared=_declared(agents=["agent-a"]))
        self.assertTrue(report["items"][0]["agentDeclared"])

    def test_not_owned_things_under_workspaces_are_left_alone(self):
        root = cleanup.workspaces_root("agent-a")
        root.mkdir(parents=True)
        (root / "no-marker").mkdir()
        (root / "no-marker" / "f").write_text("x", encoding="utf-8")
        (root / "plain-file").write_text("x", encoding="utf-8")
        outside = Path(self._tmp) / "outside"
        outside.mkdir()
        (outside / "precious").write_text("keep", encoding="utf-8")
        (root / "link").symlink_to(outside, target_is_directory=True)
        # a forged marker for another agent / another instance / bad schema
        for wid, mutate in (
            ("forged-agent", lambda m: m.update(agent="agent-b")),
            ("forged-id", lambda m: m.update(id="other")),
            ("forged-instance", lambda m: m.update(instance="0" * 16)),
            ("forged-schema", lambda m: m.update(schema="x/v9")),
            ("forged-time", lambda m: m.update(createdAt="yesterday")),
            ("forged-hold", lambda m: m.update(hold="yes")),
        ):
            d = cleanup.write_marker("agent-a", wid, now=NOW - 90 * DAY)
            marker = json.loads((d / cleanup.MARKER_NAME).read_text(encoding="utf-8"))
            mutate(marker)
            (d / cleanup.MARKER_NAME).write_text(json.dumps(marker), encoding="utf-8")
            _age(d, NOW - 90 * DAY)
        report = self._check()
        self.assertEqual(report["items"], [])
        self.assertEqual(len(report["notOwned"]), 9)
        self.assertTrue(all(i["code"] == "WORKSPACE_OWNERSHIP_UNPROVEN" and not i["removable"] for i in report["notOwned"]))
        self.assertEqual(report["status"], "ok")

    def test_symlinked_marker_and_oversized_marker_are_unproven(self):
        d = cleanup.write_marker("agent-a", "sym", now=NOW - 90 * DAY)
        real = d / "real-marker"
        shutil.move(str(d / cleanup.MARKER_NAME), str(real))
        (d / cleanup.MARKER_NAME).symlink_to(real)
        big = cleanup.write_marker("agent-a", "big", now=NOW - 90 * DAY)
        (big / cleanup.MARKER_NAME).write_text(" " * (cleanup.MARKER_MAX_BYTES + 1), encoding="utf-8")
        report = self._check()
        self.assertEqual(report["items"], [])
        self.assertEqual({i["id"] for i in report["notOwned"]}, {"sym", "big"})

    def test_other_owner_is_unproven(self):
        _make_workspace(self)
        with mock.patch("agent.cleanup.os.geteuid", return_value=os.geteuid() + 1):
            report = self._check()
        self.assertEqual(report["items"], [])
        self.assertEqual(report["notOwned"][0]["code"], "WORKSPACE_OWNERSHIP_UNPROVEN")

    def test_symlinked_workspaces_root_is_never_followed(self):
        agent_dir = self.state / "agents" / "agent-a"
        agent_dir.mkdir(parents=True)
        outside = Path(self._tmp) / "outside2"
        elsewhere = outside / "j"
        elsewhere.mkdir(parents=True)
        (agent_dir / "workspaces").symlink_to(outside, target_is_directory=True)
        report = self._check()
        self.assertEqual(report["items"], [])
        self.assertEqual(report["notOwned"][0]["code"], "WORKSPACE_OWNERSHIP_UNPROVEN")

    def test_tree_crossing_a_mount_point_is_unsafe_and_not_removable(self):
        directory = _make_workspace(self)
        with mock.patch("agent.cleanup.os.path.ismount", side_effect=lambda p: str(p).endswith("out")):
            report = self._check()
        [item] = report["items"]
        self.assertEqual(item["code"], "WORKSPACE_TREE_UNSAFE")
        self.assertFalse(item["removable"])
        self.assertTrue(directory.exists())

    def test_huge_tree_is_not_removable(self):
        _make_workspace(self, files={f"f{i}": "x" for i in range(5)})
        with mock.patch.object(cleanup, "MAX_WORKSPACE_ENTRIES", 3):
            report = self._check()
        self.assertEqual(report["items"][0]["code"], "WORKSPACE_TREE_TOO_LARGE")
        self.assertFalse(report["items"][0]["removable"])

    def test_write_marker_validates_names_and_never_overwrites(self):
        for agent, wid in (("../x", "a"), ("agent-a", "../x"), ("agent-a", "A"), ("agent-a", "")):
            with self.assertRaises(ValueError):
                cleanup.write_marker(agent, wid)
        cleanup.write_marker("agent-a", "one", now=NOW)
        with self.assertRaises(FileExistsError):
            cleanup.write_marker("agent-a", "one", now=NOW)
        d = cleanup.workspaces_root("agent-a") / "one"
        self.assertEqual(oct(d.stat().st_mode & 0o777), "0o700")
        self.assertEqual(oct((d / cleanup.MARKER_NAME).stat().st_mode & 0o777), "0o600")


class TestApplyWorkspaces(Env):
    def _run(self, **kw):
        declared = _declared()
        report = cleanup.check(declared, docker_available=False, now=NOW)
        result = cleanup.apply(
            report, declared, now=NOW, correlation_id="ws-1", audit_path=self.state / "audit" / "agent-cleanup.jsonl", **kw
        )
        return report, declared, result

    def test_removes_the_tree_without_following_symlinks(self):
        directory = _make_workspace(self)
        outside = Path(self._tmp) / "outside"
        outside.mkdir()
        (outside / "precious").write_text("keep", encoding="utf-8")
        (directory / "out" / "link-dir").symlink_to(outside, target_is_directory=True)
        (directory / "link-file").symlink_to(outside / "precious")
        _age(directory, NOW - 40 * DAY)
        _report, _declared_, result = self._run()
        self.assertEqual(result["status"], "ok", result)
        [r] = result["results"]
        self.assertEqual((r["outcome"], r["verified"]), ("removed", True))
        self.assertFalse(os.path.lexists(directory))
        self.assertEqual((outside / "precious").read_text(encoding="utf-8"), "keep")

    def test_dry_run_leaves_the_workspace(self):
        directory = _make_workspace(self)
        _report, _d, result = self._run(dry_run=True)
        self.assertEqual(result["status"], "dry_run")
        self.assertTrue(directory.exists())
        self.assertFalse((self.state / "audit" / "agent-cleanup.jsonl").exists())

    def test_held_and_unowned_workspaces_survive_apply(self):
        held = _make_workspace(self, wid="held", hold=True)
        root = cleanup.workspaces_root("agent-a")
        (root / "foreign").mkdir()
        (root / "foreign" / "data").write_text("mine", encoding="utf-8")
        expired = _make_workspace(self, wid="old")
        _report, _d, result = self._run()
        self.assertEqual(result["status"], "ok")
        self.assertTrue(held.exists())
        self.assertTrue((root / "foreign" / "data").exists())
        self.assertFalse(expired.exists())

    def test_hold_set_between_check_and_apply_is_respected(self):
        directory = _make_workspace(self)
        declared = _declared()
        report = cleanup.check(declared, docker_available=False, now=NOW)
        marker = json.loads((directory / cleanup.MARKER_NAME).read_text(encoding="utf-8"))
        marker["hold"] = True
        (directory / cleanup.MARKER_NAME).write_text(json.dumps(marker), encoding="utf-8")
        _age(directory, NOW - 40 * DAY)
        result = cleanup.apply(report, declared, now=NOW, correlation_id="c", audit_path=self.state / "audit" / "a.jsonl")
        self.assertEqual(result["results"][0]["outcome"], "skipped_changed")
        self.assertTrue(directory.exists())

    def test_swapped_for_a_symlink_between_check_and_apply_is_refused(self):
        directory = _make_workspace(self)
        declared = _declared()
        report = cleanup.check(declared, docker_available=False, now=NOW)
        outside = Path(self._tmp) / "outside3"
        outside.mkdir()
        (outside / "precious").write_text("keep", encoding="utf-8")
        shutil.rmtree(directory)
        directory.symlink_to(outside, target_is_directory=True)
        result = cleanup.apply(report, declared, now=NOW, correlation_id="c", audit_path=self.state / "audit" / "a.jsonl")
        self.assertEqual(result["results"][0]["outcome"], "skipped_changed")
        self.assertEqual((outside / "precious").read_text(encoding="utf-8"), "keep")

    def test_partial_failure_keeps_the_marker_so_it_can_be_retried(self):
        directory = _make_workspace(self, files={"a.txt": "1", "b/c.txt": "2"})
        real_unlink = os.unlink

        def flaky(path, *a, **kw):
            if str(path).endswith("c.txt"):
                raise PermissionError("denied")
            return real_unlink(path, *a, **kw)

        with mock.patch("agent.cleanup.os.unlink", side_effect=flaky):
            _report, declared, result = self._run()
        [r] = result["results"]
        self.assertEqual((r["outcome"], r["retry"]), ("failed", "retryable"))
        self.assertEqual(result["status"], "partial")
        self.assertTrue((directory / cleanup.MARKER_NAME).exists())
        # retry succeeds and the workspace is still provably OMES-owned
        report2 = cleanup.check(declared, docker_available=False, now=NOW)
        self.assertEqual(report2["items"][0]["code"], "WORKSPACE_EXPIRED")
        result2 = cleanup.apply(report2, declared, now=NOW, correlation_id="ws-2", audit_path=self.state / "audit" / "agent-cleanup.jsonl")
        self.assertEqual(result2["status"], "ok")
        self.assertFalse(directory.exists())

    def test_apply_is_idempotent(self):
        _make_workspace(self)
        _report, declared, result = self._run()
        self.assertEqual(result["status"], "ok")
        again = cleanup.check(declared, docker_available=False, now=NOW)
        self.assertEqual(again["status"], "ok")
        self.assertEqual(cleanup.apply(again, declared, now=NOW, correlation_id="x", audit_path=self.state / "audit" / "a.jsonl")["status"], "noop")

    def test_only_owned_paths_under_the_state_dir_are_ever_removed(self):
        before = Path(self._tmp) / "sibling"
        before.mkdir()
        (before / "keep").write_text("k", encoding="utf-8")
        agent_dir = self.state / "agents" / "agent-a"
        (agent_dir / "data").mkdir(parents=True)
        (agent_dir / "data" / "sessions.db").write_text("hermes", encoding="utf-8")
        (agent_dir / "compose-backups" / "t1").mkdir(parents=True)
        (agent_dir / "compose-backups" / "t1" / "compose.yaml").write_text("b", encoding="utf-8")
        _make_workspace(self)
        _report, _d, result = self._run()
        self.assertEqual(result["status"], "ok")
        self.assertTrue((agent_dir / "data" / "sessions.db").exists())
        self.assertTrue((agent_dir / "compose-backups" / "t1" / "compose.yaml").exists())
        self.assertTrue((before / "keep").exists())


if __name__ == "__main__":
    unittest.main()
