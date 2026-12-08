"""tests/py/agent/test_egress_sidecar_drift.py - read-only drift check of the
`egress: "allowlist"` proxy sidecar (issue #276), exercised through an injected
fake runner. No docker daemon is ever contacted.
"""
from __future__ import annotations

import copy
import json
import unittest
from pathlib import Path

from . import _pathfix  # noqa: F401

from agent import compose, egress_sidecar_drift, isolation_drift  # noqa: E402

from .test_isolation_drift import _healthy_inspect  # noqa: E402

OMES_ROOT = Path(_pathfix.OMES_ROOT)
FIXTURES = OMES_ROOT / "contracts" / "agent" / "v1" / "fixtures" / "agent-deployment"
PROXY_IMAGE = "registry.example.com/proxy/tinyproxy@sha256:" + "b" * 64


def _plan(hosts=("models.example.org", "api.example.com")) -> dict:
    data = json.loads((FIXTURES / "valid-compose-generic.json").read_text(encoding="utf-8"))
    c = data["spec"]["compose"]
    c.pop("ports", None)
    c["egress"] = "allowlist"
    c["egressAllowlist"] = list(hosts)
    c["egressProxyImage"] = PROXY_IMAGE
    return compose.build_plan(data)


def _agent_net(plan):
    return f"{plan['project']}_{plan['network']}"


def _egress_net(plan):
    return f"{plan['project']}_{plan['egressNetwork']}"


def _healthy_proxy_inspect(plan: dict) -> dict:
    return {
        "State": {"Running": True},
        "Config": {
            "Image": plan["egressProxyImage"],
            "User": compose.PROXY_USER,
            "Labels": dict(plan["egressProxyLabels"]),
        },
        "HostConfig": {
            "CapDrop": ["ALL"],
            "CapAdd": None,
            "ReadonlyRootfs": True,
            "SecurityOpt": ["no-new-privileges:true"],
            "Devices": None,
            "Privileged": False,
            "NetworkMode": _agent_net(plan),
            "PidMode": "",
        },
        "Mounts": [
            {"Type": "bind", "Source": "/tmp/cfg/a", "Destination": compose.PROXY_CONF_TARGET, "RW": False},
            {"Type": "bind", "Source": "/tmp/cfg/b", "Destination": compose.PROXY_FILTER_TARGET, "RW": False},
            {"Type": "tmpfs", "Source": "", "Destination": "/tmp", "RW": True},
        ],
        "NetworkSettings": {"Networks": {_agent_net(plan): {}, _egress_net(plan): {}}},
    }


class FakeDocker:
    """Answers per container / network name; records every argv."""

    def __init__(self, plan, agent=None, proxy=None, networks=None, proxy_rc=0, proxy_err=""):
        self.calls = []
        self.plan = plan
        self.agent = agent if agent is not None else _healthy_inspect(plan)
        self.agent.setdefault("NetworkSettings", {})["Networks"] = {_agent_net(plan): {}}
        self.proxy = proxy if proxy is not None else _healthy_proxy_inspect(plan)
        self.networks = networks if networks is not None else {_agent_net(plan): True, _egress_net(plan): False}
        self.proxy_rc = proxy_rc
        self.proxy_err = proxy_err

    def __call__(self, cmd, timeout):
        self.calls.append(list(cmd))
        if cmd[:4] == ["docker", "inspect", "--type", "container"]:
            if cmd[4] == self.plan["containerName"]:
                return 0, json.dumps([self.agent]), ""
            if cmd[4] == self.plan["egressProxyContainerName"]:
                if self.proxy_rc != 0:
                    return self.proxy_rc, "", self.proxy_err
                return 0, json.dumps([self.proxy]), ""
        if cmd[:3] == ["docker", "network", "inspect"]:
            internal = self.networks.get(cmd[3])
            if internal is None:
                return 1, "[]", "Error: No such network"
            return 0, json.dumps([{"Internal": internal}]), ""
        return -1, "", "unexpected command"


def _by_code(result):
    return {f["code"]: f for f in result["findings"] if f.get("code")}


class TestSidecarOk(unittest.TestCase):
    def test_matching_sidecar_is_ok(self):
        plan = _plan()
        fake = FakeDocker(plan)
        result = isolation_drift.check(plan, runner=fake)
        self.assertEqual(result["status"], "ok", result)
        self.assertEqual(result["findings"], [])
        self.assertEqual(result["unverified"], [])
        self.assertEqual(result["sidecar"]["container"], plan["egressProxyContainerName"])
        self.assertTrue(result["sidecar"]["running"])
        self.assertEqual(result["sidecar"]["allowlistSha256"], plan["egressAllowlistSha256"])
        self.assertTrue(any(s.startswith("sidecar.allowlistContent") for s in result["skipped"]))

    def test_only_fixed_read_only_argv_is_used(self):
        plan = _plan()
        fake = FakeDocker(plan)
        isolation_drift.check(plan, runner=fake)
        self.assertEqual(
            fake.calls,
            [
                ["docker", "inspect", "--type", "container", plan["containerName"]],
                ["docker", "network", "inspect", _agent_net(plan)],
                ["docker", "inspect", "--type", "container", plan["egressProxyContainerName"]],
                ["docker", "network", "inspect", _egress_net(plan)],
            ],
        )

    def test_no_sidecar_section_for_other_egress_modes(self):
        data = json.loads((FIXTURES / "valid-compose-generic.json").read_text(encoding="utf-8"))
        plan = compose.build_plan(data)
        result = isolation_drift.check(plan, runner=lambda cmd, t: (1, "", "No such container"))
        self.assertNotIn("sidecar", result)

    def test_order_of_attached_networks_is_irrelevant(self):
        plan = _plan()
        proxy = _healthy_proxy_inspect(plan)
        proxy["NetworkSettings"]["Networks"] = {_egress_net(plan): {}, _agent_net(plan): {}}
        self.assertEqual(isolation_drift.check(plan, runner=FakeDocker(plan, proxy=proxy))["status"], "ok")


class TestSidecarDrift(unittest.TestCase):
    def _drift(self, mutate, networks=None):
        plan = _plan()
        proxy = _healthy_proxy_inspect(plan)
        mutate(proxy, plan)
        result = isolation_drift.check(plan, runner=FakeDocker(plan, proxy=proxy, networks=networks))
        self.assertEqual(result["status"], "drift", result)
        return _by_code(result), result

    def test_image_digest_mismatch(self):
        other = "registry.example.com/proxy/tinyproxy@sha256:" + "c" * 64
        findings, _ = self._drift(lambda p, plan: p["Config"].update(Image=other))
        self.assertEqual(findings["SIDECAR_IMAGE_MISMATCH"]["declared"], PROXY_IMAGE)
        self.assertEqual(findings["SIDECAR_IMAGE_MISMATCH"]["observed"], other)
        self.assertEqual(findings["SIDECAR_IMAGE_MISMATCH"]["severity"], "high")
        self.assertEqual(findings["SIDECAR_IMAGE_MISMATCH"]["component"], "egress-proxy")

    def test_allowlist_digest_mismatch_after_manifest_edit(self):
        # the container was created from an older allowlist
        old = _plan(("old.example.org",))
        findings, _ = self._drift(lambda p, plan: p["Config"]["Labels"].update(
            {compose.LABEL_ALLOWLIST_SHA: old["egressAllowlistSha256"]}))
        f = findings["SIDECAR_ALLOWLIST_DIGEST_MISMATCH"]
        self.assertEqual(f["declared"], _plan()["egressAllowlistSha256"])
        self.assertEqual(f["observed"], old["egressAllowlistSha256"])

    def test_proxy_config_digest_mismatch(self):
        findings, _ = self._drift(lambda p, plan: p["Config"]["Labels"].update({compose.LABEL_PROXY_CONFIG_SHA: "0" * 64}))
        self.assertIn("SIDECAR_PROXY_CONFIG_DIGEST_MISMATCH", findings)

    def test_user_root_is_critical(self):
        findings, _ = self._drift(lambda p, plan: p["Config"].update(User="0:0"))
        self.assertEqual(findings["SIDECAR_USER_MISMATCH"]["severity"], "critical")
        findings, _ = self._drift(lambda p, plan: p["Config"].update(User="1000:1000"))
        self.assertEqual(findings["SIDECAR_USER_MISMATCH"]["severity"], "high")

    def test_cap_drop_and_cap_add(self):
        findings, _ = self._drift(lambda p, plan: p["HostConfig"].update(CapDrop=["NET_RAW"], CapAdd=["SYS_ADMIN"]))
        self.assertEqual(findings["SIDECAR_CAP_DROP_MISMATCH"]["observed"], ["NET_RAW"])
        self.assertEqual(findings["SIDECAR_CAP_ADD"]["severity"], "critical")

    def test_cap_drop_prefix_is_normalised(self):
        plan = _plan()
        proxy = _healthy_proxy_inspect(plan)
        proxy["HostConfig"]["CapDrop"] = ["CAP_ALL"]
        self.assertEqual(isolation_drift.check(plan, runner=FakeDocker(plan, proxy=proxy))["status"], "ok")

    def test_writable_rootfs_and_missing_no_new_privileges(self):
        findings, _ = self._drift(lambda p, plan: p["HostConfig"].update(ReadonlyRootfs=False, SecurityOpt=None))
        self.assertIn("SIDECAR_ROOTFS_WRITABLE", findings)
        self.assertIn("SIDECAR_NO_NEW_PRIVILEGES_MISSING", findings)

    def test_privileged_host_network_host_pid_devices(self):
        device = {"PathOnHost": "/dev/fuse", "PathInContainer": "/dev/fuse", "CgroupPermissions": "rwm"}
        findings, _ = self._drift(lambda p, plan: p["HostConfig"].update(
            Privileged=True, NetworkMode="host", PidMode="host", Devices=[device]))
        for code in ("SIDECAR_PRIVILEGED", "SIDECAR_HOST_NETWORK", "SIDECAR_HOST_PID", "SIDECAR_DEVICES"):
            self.assertIn(code, findings)
        self.assertEqual(findings["SIDECAR_HOST_NETWORK"]["severity"], "critical")

    def test_docker_socket_and_undeclared_mounts(self):
        def mutate(p, plan):
            p["Mounts"].append({"Type": "bind", "Source": "/run/user/1000/docker.sock", "Destination": "/var/run/docker.sock", "RW": True})
            p["Mounts"].append({"Type": "bind", "Source": "/home/u", "Destination": "/data", "RW": True})
        findings, result = self._drift(mutate)
        self.assertEqual(findings["SIDECAR_DOCKER_SOCKET_MOUNT"]["severity"], "critical")
        self.assertEqual(findings["SIDECAR_UNDECLARED_MOUNT"]["observed"], "/home/u:/data")

    def test_default_bridge_attachment_is_drift(self):
        def mutate(p, plan):
            p["NetworkSettings"]["Networks"]["bridge"] = {}
        findings, _ = self._drift(mutate)
        f = findings["SIDECAR_NETWORK_ATTACHMENT_MISMATCH"]
        self.assertIn("bridge", f["observed"])
        self.assertEqual(f["severity"], "high")

    def test_missing_egress_network_attachment_is_drift(self):
        plan = _plan()

        def mutate(p, _plan_):
            p["NetworkSettings"]["Networks"] = {_agent_net(plan): {}}
        findings, _ = self._drift(mutate)
        self.assertIn("SIDECAR_NETWORK_ATTACHMENT_MISMATCH", findings)

    def test_egress_network_internal_is_reported(self):
        plan = _plan()
        findings, _ = self._drift(lambda p, pl: None, networks={_agent_net(plan): True, _egress_net(plan): True})
        self.assertEqual(findings["SIDECAR_EGRESS_NETWORK_INTERNAL"]["severity"], "medium")

    def test_agent_attached_to_default_bridge_is_drift_with_stable_code(self):
        plan = _plan()
        fake = FakeDocker(plan)
        fake.agent["NetworkSettings"]["Networks"] = {_agent_net(plan): {}, "bridge": {}}
        result = isolation_drift.check(plan, runner=fake)
        self.assertEqual(result["status"], "drift")
        self.assertIn("AGENT_NETWORK_ATTACHMENT_MISMATCH", _by_code(result))

    def test_agent_network_not_internal_in_allowlist_mode(self):
        plan = _plan()
        fake = FakeDocker(plan, networks={_agent_net(plan): False, _egress_net(plan): False})
        result = isolation_drift.check(plan, runner=fake)
        self.assertEqual(result["status"], "drift")
        f = _by_code(result)["AGENT_NETWORK_INTERNAL_MISMATCH"]
        self.assertEqual((f["declared"], f["observed"], f["severity"]), (True, False, "high"))

    def test_agent_host_network_and_docker_socket_codes(self):
        plan = _plan()
        fake = FakeDocker(plan)
        fake.agent["HostConfig"]["NetworkMode"] = "host"
        fake.agent["Mounts"].append({"Type": "bind", "Source": "/run/docker.sock", "Destination": "/run/docker.sock", "RW": True})
        codes = _by_code(isolation_drift.check(plan, runner=fake))
        self.assertIn("AGENT_HOST_NETWORK", codes)
        self.assertIn("AGENT_DOCKER_SOCKET_MOUNT", codes)

    def test_every_emitted_code_is_registered(self):
        plan = _plan()
        proxy = _healthy_proxy_inspect(plan)
        proxy["Config"].update(Image="x@sha256:" + "d" * 64, User="0")
        proxy["Config"]["Labels"].update({compose.LABEL_ALLOWLIST_SHA: "1" * 64, compose.LABEL_PROXY_CONFIG_SHA: "2" * 64})
        proxy["HostConfig"].update(CapDrop=[], CapAdd=["ALL"], ReadonlyRootfs=False, SecurityOpt=[], Privileged=True,
                                   NetworkMode="host", PidMode="host", Devices=[{"PathOnHost": "/dev/x"}])
        proxy["Mounts"].append({"Type": "bind", "Source": "/x", "Destination": "/docker.sock", "RW": True})
        proxy["Mounts"].append({"Type": "volume", "Source": "v", "Destination": "/v", "RW": True})
        proxy["NetworkSettings"]["Networks"]["bridge"] = {}
        result = isolation_drift.check(plan, runner=FakeDocker(plan, proxy=proxy, networks={_agent_net(plan): True, _egress_net(plan): True}))
        codes = {f["code"] for f in result["findings"] if f["field"].startswith("sidecar.")}
        self.assertTrue(codes)
        self.assertTrue(codes <= set(egress_sidecar_drift.CODES), codes - set(egress_sidecar_drift.CODES))
        self.assertEqual(len(codes), len(egress_sidecar_drift.CODES) - 2)  # SIDECAR_ABSENT and SIDECAR_NOT_RUNNING return early and are tested separately


class TestSidecarUnknown(unittest.TestCase):
    def test_absent_sidecar_is_drift_not_ok(self):
        plan = _plan()
        fake = FakeDocker(plan, proxy_rc=1, proxy_err="Error: No such container: x")
        result = isolation_drift.check(plan, runner=fake)
        self.assertEqual(result["status"], "drift")
        self.assertIn("SIDECAR_ABSENT", _by_code(result))
        self.assertFalse(result["sidecar"]["running"])

    def test_inspect_failure_other_than_absent_is_unknown(self):
        plan = _plan()
        fake = FakeDocker(plan, proxy_rc=-2, proxy_err="docker inspect timed out after 10s")
        result = isolation_drift.check(plan, runner=fake)
        self.assertEqual(result["status"], "unknown")
        self.assertIn("sidecar.inspect", result["unverified"])

    def test_malformed_inspect_is_unknown(self):
        plan = _plan()

        def runner(cmd, timeout):
            if cmd[:4] == ["docker", "inspect", "--type", "container"] and cmd[4] == plan["egressProxyContainerName"]:
                return 0, "not json", ""
            return FakeDocker(plan)(cmd, timeout)
        result = isolation_drift.check(plan, runner=runner)
        self.assertEqual(result["status"], "unknown")
        self.assertIn("sidecar.inspect", result["unverified"])

    def test_stopped_sidecar_is_a_finding(self):
        plan = _plan()
        proxy = _healthy_proxy_inspect(plan)
        proxy["State"]["Running"] = False
        result = isolation_drift.check(plan, runner=FakeDocker(plan, proxy=proxy))
        self.assertEqual(result["status"], "drift")
        self.assertEqual(_by_code(result)["SIDECAR_NOT_RUNNING"]["severity"], "medium")

    def test_missing_digest_label_is_unverified_never_ok(self):
        plan = _plan()
        proxy = _healthy_proxy_inspect(plan)
        del proxy["Config"]["Labels"][compose.LABEL_ALLOWLIST_SHA]
        result = isolation_drift.check(plan, runner=FakeDocker(plan, proxy=proxy))
        self.assertEqual(result["status"], "unknown")
        self.assertEqual(result["unverified"], ["sidecar.allowlistDigest"])

    def test_missing_fields_are_unverified(self):
        plan = _plan()
        for path, expected in (
            (("HostConfig", "CapAdd"), "sidecar.capAdd"),
            (("HostConfig", "ReadonlyRootfs"), "sidecar.readOnlyRootfs"),
            (("HostConfig", "Privileged"), "sidecar.privileged"),
            (("HostConfig", "NetworkMode"), "sidecar.networkMode"),
            (("HostConfig", "Devices"), "sidecar.devices"),
            (("Config", "User"), "sidecar.user"),
            (("Config", "Image"), "sidecar.image"),
            (("Mounts",), "sidecar.mounts"),
            (("NetworkSettings",), "sidecar.network.attached"),
        ):
            with self.subTest(path=path):
                proxy = _healthy_proxy_inspect(plan)
                node = proxy
                for key in path[:-1]:
                    node = node[key]
                del node[path[-1]]
                result = isolation_drift.check(plan, runner=FakeDocker(plan, proxy=proxy))
                self.assertEqual(result["status"], "unknown", result)
                self.assertIn(expected, result["unverified"])

    def test_unreadable_egress_network_is_unverified(self):
        plan = _plan()
        fake = FakeDocker(plan, networks={_agent_net(plan): True})  # egress network inspect fails
        result = isolation_drift.check(plan, runner=fake)
        self.assertEqual(result["status"], "unknown")
        self.assertIn("sidecar.network.egressInternal", result["unverified"])

    def test_drift_wins_over_unverified(self):
        plan = _plan()
        proxy = _healthy_proxy_inspect(plan)
        proxy["HostConfig"]["Privileged"] = True
        del proxy["HostConfig"]["CapAdd"]
        result = isolation_drift.check(plan, runner=FakeDocker(plan, proxy=proxy))
        self.assertEqual(result["status"], "drift")
        self.assertIn("sidecar.capAdd", result["unverified"])

    def test_runner_never_receives_a_mutating_command(self):
        plan = _plan()
        proxy = _healthy_proxy_inspect(plan)
        proxy["HostConfig"]["Privileged"] = True
        fake = FakeDocker(plan, proxy=proxy)
        isolation_drift.check(plan, runner=fake)
        for call in fake.calls:
            self.assertIn(call[1], ("inspect", "network"))
            if call[1] == "network":
                self.assertEqual(call[2], "inspect")
            self.assertEqual(call[0], "docker")


class TestPlanIsNotMutated(unittest.TestCase):
    def test_plan_is_unchanged_by_check(self):
        plan = _plan()
        before = copy.deepcopy(plan)
        isolation_drift.check(plan, runner=FakeDocker(plan))
        self.assertEqual(plan, before)


if __name__ == "__main__":
    unittest.main()
