"""tests/py/agent/test_cli_cleanup.py - end-to-end `omes agent cleanup` CLI
tests (issue #276), driven in-process against tests/shims/docker.
No real docker daemon is contacted and nothing real is stopped or removed.
"""
from __future__ import annotations

import contextlib
import io
import json
import os
import shutil
import sys
import tempfile
import time
import types
import unittest
from pathlib import Path
from unittest import mock

from . import _pathfix  # noqa: F401

from agent import cleanup as cleanup_mod  # noqa: E402
from agent import cli  # noqa: E402
from agent import compose as compose_mod  # noqa: E402

OMES_ROOT = Path(_pathfix.OMES_ROOT)
PY_ROOT = OMES_ROOT / "lib" / "omes" / "py"
SHIMS = OMES_ROOT / "tests" / "shims"
DAY = 86400


def _ts(epoch: float) -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(epoch))


class CleanupCliTestCase(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.mkdtemp(prefix="omes-agent-cleanup-cli-test-")
        self.home = Path(self._tmp) / "home"
        self.home.mkdir()
        self.config_home = self.home / ".config"
        self.state_home = self.home / ".local" / "state"
        self.state_home.mkdir(parents=True)
        self.log = Path(self._tmp) / "docker.log"
        self.removed = Path(self._tmp) / "removed.txt"
        self.env = dict(os.environ)
        self.env.update(
            HOME=str(self.home),
            XDG_CONFIG_HOME=str(self.config_home),
            XDG_STATE_HOME=str(self.state_home),
            OMES_ROOT=str(OMES_ROOT),
            PYTHONPATH=str(PY_ROOT),
            PATH=f"{SHIMS}{os.pathsep}{os.environ.get('PATH', '')}",
            OMES_CONFIG_DIR=str(self.config_home / "omes"),
            OMES_STATE_DIR=str(self.state_home),
            OMES_TEST="1",
            OMES_FAKE_GROUPS="users",
            SHIM_DOCKER_CONTEXT="rootless",
            SHIM_DOCKER_ENDPOINT="unix:///run/user/1000/docker.sock",
            SHIM_DOCKER_SECURITY_OPTIONS="[name=seccomp,profile=default name=rootless]",
            SHIM_LOG=str(self.log),
            SHIM_DOCKER_REMOVED_FILE=str(self.removed),
        )
        self.env.pop("OMES_NONINTERACTIVE", None)
        self.manifests = self.config_home / "omes" / "agents"
        self.manifests.mkdir(parents=True)
        with mock.patch.dict(os.environ, {"OMES_STATE_DIR": str(self.state_home)}):
            self.instance = compose_mod.instance_id()

    def tearDown(self):
        shutil.rmtree(self._tmp, ignore_errors=True)

    def _run(self, *args, env=None):
        """Runs the CLI entry function in-process with the given environment
        (the docker shim is still reached through PATH), a non-tty stdin and
        captured stdout/stderr; returns an object with returncode/stdout/stderr."""
        out, err = io.StringIO(), io.StringIO()
        code = 0
        with mock.patch.dict(os.environ, env or self.env, clear=True), \
                mock.patch.object(sys, "stdin", io.StringIO("")), \
                contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            try:
                code = cli.main(list(args))
            except SystemExit as exc:  # argparse usage errors
                code = exc.code if isinstance(exc.code, int) else 1
        return types.SimpleNamespace(returncode=code, stdout=out.getvalue(), stderr=err.getvalue())

    def _orphan(self, n=1, age_days=40, status="exited"):
        cid = f"{n:064x}"
        running = status == "running"
        info = {
            "Id": cid,
            "Name": "/omes-agent-gone-gone",
            "Created": _ts(time.time() - age_days * DAY),
            "Config": {"Labels": {
                compose_mod.LABEL_MANAGED: "true", compose_mod.LABEL_INSTANCE: self.instance,
                compose_mod.LABEL_PROJECT: "omes-agent-gone", compose_mod.LABEL_COMPONENT: "agent",
                compose_mod.LABEL_AGENT: "gone", "com.docker.compose.project": "omes-agent-gone",
            }},
            "State": {"Status": status, "Running": running,
                      "FinishedAt": "0001-01-01T00:00:00Z" if running else _ts(time.time() - age_days * DAY)},
        }
        return cid, json.dumps([info])

    def _with_container(self, cid, inspect_json, **extra):
        env = dict(self.env)
        env.update(SHIM_DOCKER_PS_EXIT="0", SHIM_DOCKER_PS_OUTPUT=cid, SHIM_DOCKER_INSPECT_EXIT="0", SHIM_DOCKER_INSPECT_OUTPUT=inspect_json)
        env.update(extra)
        return env

    def _docker_calls(self):
        return self.log.read_text(encoding="utf-8").splitlines() if self.log.exists() else []

    def _mutations(self):
        return [c for c in self._docker_calls() if c.startswith(("docker rm ", "docker stop "))]

    def _fixture(self, name):
        fixtures = OMES_ROOT / "contracts" / "agent" / "v1" / "fixtures" / "agent-deployment"
        return json.loads((fixtures / name).read_text(encoding="utf-8"))


class TestCheck(CleanupCliTestCase):
    def test_reports_an_orphan_with_exit_7(self):
        cid, inspect = self._orphan()
        proc = self._run("cleanup", "check", "--json", env=self._with_container(cid, inspect))
        self.assertEqual(proc.returncode, 7, proc.stderr)
        out = json.loads(proc.stdout)
        self.assertEqual(out["status"], "findings")
        self.assertTrue(out["readOnly"])
        self.assertEqual(out["items"][0]["code"], "CONTAINER_REMOVABLE")
        self.assertEqual(out["policy"]["retentionDays"], 30)
        self.assertEqual(self._mutations(), [])

    def test_clean_host_is_ok_exit_0(self):
        env = dict(self.env, SHIM_DOCKER_PS_EXIT="0")
        proc = self._run("cleanup", "check", "--json", env=env)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(json.loads(proc.stdout)["status"], "ok")

    def test_unreachable_daemon_is_unknown_exit_7(self):
        proc = self._run("cleanup", "check", "--json")  # shim: docker ps fails by default
        self.assertEqual(proc.returncode, 7, proc.stderr)
        self.assertEqual(json.loads(proc.stdout)["status"], "unknown")

    def test_without_docker_on_path_workspaces_are_still_checked(self):
        empty_bin = Path(self._tmp) / "empty-bin"  # no docker anywhere on this PATH
        empty_bin.mkdir()
        env = dict(self.env, PATH=str(empty_bin))
        proc = self._run("cleanup", "check", "--json", env=env)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        out = json.loads(proc.stdout)
        self.assertEqual(out["containers"]["status"], "not_applicable")

    def test_invalid_retention_is_a_usage_error(self):
        for value in ("0", "-3", "99999", "abc"):
            proc = self._run("cleanup", "check", "--retention-days", value)
            self.assertEqual(proc.returncode, 2, (value, proc.stderr))

    def test_missing_subcommand_is_a_usage_error(self):
        self.assertEqual(self._run("cleanup").returncode, 2)

    def test_broken_manifest_makes_the_check_unknown(self):
        (self.manifests / "broken.json").write_text("{not json", encoding="utf-8")
        cid, inspect = self._orphan()
        proc = self._run("cleanup", "check", "--json", env=self._with_container(cid, inspect))
        self.assertEqual(proc.returncode, 7)
        out = json.loads(proc.stdout)
        self.assertEqual(out["status"], "unknown")
        self.assertEqual(out["items"], [])

    def test_a_declared_agent_container_is_not_an_orphan(self):
        manifest = self._fixture("valid-compose-generic.json")
        (self.manifests / "compose-worker.json").write_text(json.dumps(manifest), encoding="utf-8")
        with mock.patch.dict(os.environ, {k: self.env[k] for k in ("HOME", "XDG_CONFIG_HOME", "XDG_STATE_HOME", "OMES_CONFIG_DIR", "OMES_STATE_DIR")}):
            plan = compose_mod.build_plan(manifest)
        cid, inspect = self._orphan()
        data = json.loads(inspect)
        data[0]["Name"] = "/" + plan["containerName"]
        data[0]["Config"]["Labels"][compose_mod.LABEL_AGENT] = "compose-worker"
        data[0]["Config"]["Labels"][compose_mod.LABEL_PROJECT] = plan["project"]
        data[0]["Config"]["Labels"]["com.docker.compose.project"] = plan["project"]
        proc = self._run("cleanup", "check", "--json", env=self._with_container(cid, json.dumps(data)))
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertEqual(json.loads(proc.stdout)["containers"]["declared"], 1)

    def test_agent_state_without_manifest_keeps_its_container(self):
        (self.state_home / "agents" / "gone").mkdir(parents=True)
        cid, inspect = self._orphan()
        proc = self._run("cleanup", "check", "--json", env=self._with_container(cid, inspect))
        self.assertEqual(proc.returncode, 7)
        item = json.loads(proc.stdout)["items"][0]
        self.assertEqual(item["code"], "CONTAINER_AGENT_STATE_PRESENT")
        self.assertFalse(item["removable"])
        proc = self._run("cleanup", "apply", "--yes", "--json", env=self._with_container(cid, inspect))
        self.assertEqual(json.loads(proc.stdout)["status"], "noop")
        self.assertEqual(self._mutations(), [])

    def test_text_output_lists_items_and_not_owned(self):
        cid, inspect = self._orphan()
        proc = self._run("cleanup", "check", env=self._with_container(cid, inspect))
        self.assertEqual(proc.returncode, 7)
        self.assertIn("CONTAINER_REMOVABLE", proc.stdout)
        self.assertIn("agent cleanup: findings", proc.stdout)


class TestApply(CleanupCliTestCase):
    def test_non_interactive_without_yes_is_refused_and_changes_nothing(self):
        cid, inspect = self._orphan()
        proc = self._run("cleanup", "apply", env=self._with_container(cid, inspect))
        self.assertEqual(proc.returncode, 1, proc.stderr)
        self.assertIn("--yes", proc.stderr)
        self.assertEqual(self._mutations(), [])

    def test_dry_run_prints_the_plan_and_changes_nothing(self):
        cid, inspect = self._orphan()
        proc = self._run("cleanup", "apply", "--dry-run", "--json", env=self._with_container(cid, inspect))
        self.assertEqual(proc.returncode, 0, proc.stderr)
        out = json.loads(proc.stdout)
        self.assertEqual(out["status"], "dry_run")
        self.assertEqual(out["targets"][0]["id"], cid)
        self.assertTrue(out["idempotencyKey"])
        self.assertEqual(self._mutations(), [])
        self.assertFalse((self.state_home / "audit" / "agent-cleanup.jsonl").exists())

    def test_yes_removes_verifies_and_audits(self):
        cid, inspect = self._orphan()
        env = self._with_container(cid, inspect)
        proc = self._run("cleanup", "apply", "--yes", "--json", "--correlation-id", "ops-1", env=env)
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        out = json.loads(proc.stdout)
        self.assertEqual(out["status"], "ok")
        self.assertEqual(out["correlationId"], "ops-1")
        self.assertEqual(out["results"][0]["outcome"], "removed")
        self.assertTrue(out["results"][0]["verified"])
        self.assertEqual(self._mutations(), [f"docker rm {cid}"])
        audit = (self.state_home / "audit" / "agent-cleanup.jsonl").read_text(encoding="utf-8").splitlines()
        self.assertEqual([json.loads(line)["event"] for line in audit], ["cleanup.apply.started", "cleanup.target.removed", "cleanup.apply.finished"])
        self.assertTrue(all(json.loads(line)["job_id"] == "ops-1" for line in audit))

    def test_only_docker_ps_inspect_and_rm_are_used(self):
        cid, inspect = self._orphan()
        self._run("cleanup", "apply", "--yes", "--json", env=self._with_container(cid, inspect))
        for call in self._docker_calls():
            self.assertTrue(
                call.startswith(("docker ps ", "docker inspect ", "docker rm ", "docker context ", "docker info")), call
            )
            self.assertNotIn(" -f", call)
            self.assertNotIn("kill", call)

    def test_running_orphan_needs_the_flag_then_is_stopped_and_removed(self):
        cid, inspect = self._orphan(status="running")
        env = self._with_container(cid, inspect)
        proc = self._run("cleanup", "apply", "--yes", "--json", env=env)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(json.loads(proc.stdout)["status"], "noop")
        self.assertEqual(self._mutations(), [])
        proc = self._run("cleanup", "apply", "--yes", "--include-running", "--json", env=env)
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertEqual(self._mutations(), [f"docker stop --time 30 {cid}", f"docker rm {cid}"])

    def test_rootful_daemon_refuses_before_any_mutation(self):
        cid, inspect = self._orphan()
        env = self._with_container(
            cid, inspect, SHIM_DOCKER_CONTEXT="default", SHIM_DOCKER_ENDPOINT="unix:///var/run/docker.sock",
            SHIM_DOCKER_SECURITY_OPTIONS="[name=seccomp,profile=default]",
        )
        proc = self._run("cleanup", "apply", "--yes", "--json", env=env)
        self.assertEqual(proc.returncode, 4, proc.stdout + proc.stderr)
        out = json.loads(proc.stdout)
        self.assertEqual(out["status"], "refused")
        self.assertIn("rootless", out["reason"])
        self.assertEqual(self._mutations(), [])

    def test_unknown_check_refuses_with_exit_4(self):
        proc = self._run("cleanup", "apply", "--yes", "--json")  # docker ps fails by default
        self.assertEqual(proc.returncode, 4, proc.stderr)
        self.assertEqual(json.loads(proc.stdout)["status"], "refused")
        self.assertEqual(self._mutations(), [])

    def test_failed_removal_exits_6_and_is_reported(self):
        cid, inspect = self._orphan()
        proc = self._run("cleanup", "apply", "--yes", "--json", env=self._with_container(cid, inspect, SHIM_DOCKER_RM_EXIT="1"))
        self.assertEqual(proc.returncode, 6, proc.stdout)
        out = json.loads(proc.stdout)
        self.assertEqual(out["status"], "partial")
        self.assertEqual(out["results"][0]["retry"], "retryable")

    def test_unverified_removal_exits_7(self):
        cid, inspect = self._orphan()
        env = self._with_container(cid, inspect)
        env.pop("SHIM_DOCKER_REMOVED_FILE")  # the shim cannot then report the container as gone
        proc = self._run("cleanup", "apply", "--yes", "--json", env=env)
        self.assertEqual(proc.returncode, 7, proc.stdout)
        self.assertEqual(json.loads(proc.stdout)["results"][0]["outcome"], "verify_failed")

    def test_retention_flag_changes_what_is_removable(self):
        cid, inspect = self._orphan(age_days=10)
        env = self._with_container(cid, inspect)
        proc = self._run("cleanup", "apply", "--yes", "--json", env=env)
        self.assertEqual(json.loads(proc.stdout)["status"], "noop")
        proc = self._run("cleanup", "apply", "--yes", "--json", "--retention-days", "5", env=env)
        self.assertEqual(json.loads(proc.stdout)["status"], "ok")

    def test_bad_correlation_id_is_a_usage_error(self):
        proc = self._run("cleanup", "apply", "--dry-run", "--correlation-id", "bad id!")
        self.assertEqual(proc.returncode, 2)

    def test_expired_workspace_is_removed_through_the_cli(self):
        old = time.time() - 60 * DAY
        with mock.patch.dict(os.environ, {"OMES_STATE_DIR": str(self.state_home)}):
            directory = cleanup_mod.write_marker("agent-a", "job-1", now=old)
        (directory / "out").mkdir()
        (directory / "out" / "r.txt").write_text("x", encoding="utf-8")
        for root, dirs, files in os.walk(directory):
            for name in files + dirs:
                os.utime(os.path.join(root, name), (old, old))
        os.utime(directory, (old, old))
        env = dict(self.env, SHIM_DOCKER_PS_EXIT="0")
        proc = self._run("cleanup", "apply", "--yes", "--json", env=env)
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        out = json.loads(proc.stdout)
        self.assertEqual(out["results"][0]["outcome"], "removed")
        self.assertFalse(directory.exists())
        self.assertEqual(self._mutations(), [])


if __name__ == "__main__":
    unittest.main()
