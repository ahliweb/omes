"""tests/py/health/test_resources.py - unit tests for
lib/omes/py/health/resources.py (issue #404, `omes health resources`).

Everything is driven through a fake /proc tree, a fake statvfs and a fake
command runner, so no real host state is needed. Main invariants:

- the produced document validates against
  contracts/control-center/v1/health-resources.snapshot.schema.json;
- a value that cannot be read is the string "unavailable", never 0 and never
  null, and the section degrades to partial/unavailable with a reason;
- no secret or environment value (other than the strictly shaped host alias)
  ever reaches the output, even when the environment is full of them;
- the delta is computed only from a validated previous snapshot, and a counter
  reset or reboot is never reported as a negative or zero rate;
- the only external commands are fixed argv lists with a timeout, never a
  shell, and never `docker exec` / `sudo`.
"""

from __future__ import annotations

import datetime
import json
import os
import sys
import tempfile
import types
import unittest

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", ".."))
HEALTH_DIR = os.path.join(ROOT, "lib", "omes", "py", "health")
PY_DIR = os.path.join(ROOT, "lib", "omes", "py")
for _p in (HEALTH_DIR, PY_DIR):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import resources  # noqa: E402
from jobs import schema as schema_mod  # noqa: E402

SCHEMA_PATH = os.path.join(ROOT, "contracts", "control-center", "v1", "health-resources.snapshot.schema.json")
SCHEMA = schema_mod.load_json(__import__("pathlib").Path(SCHEMA_PATH))
NOW = datetime.datetime(2026, 12, 8, 10, 0, 0, tzinfo=datetime.timezone.utc)

STAT_1 = "cpu  1000 0 500 8000 500 0 0 0 0 0\ncpu0 500 0 250 4000 250 0 0 0 0 0\ncpu1 500 0 250 4000 250 0 0 0 0 0\nintr 1\n"
STAT_2 = "cpu  1100 0 550 8300 550 0 0 0 0 0\ncpu0 550 0 275 4150 275 0 0 0 0 0\ncpu1 550 0 275 4150 275 0 0 0 0 0\nintr 1\n"
MEMINFO = "MemTotal:       8000000 kB\nMemFree:        1000000 kB\nMemAvailable:   5000000 kB\nSwapTotal:      2000000 kB\nSwapFree:       1500000 kB\n"
MOUNTS = (
    "/dev/sda1 / ext4 rw,relatime 0 0\n"
    "proc /proc proc rw 0 0\n"
    "tmpfs /run tmpfs rw 0 0\n"
    "/dev/sda2 /boot/efi vfat rw 0 0\n"
    "/dev/sda1 /var/lib/bind ext4 rw 0 0\n"
    "/dev/sdb1 /mnt/with\\040space ext4 rw 0 0\n"
)
NET_DEV = (
    "Inter-|   Receive                                                |  Transmit\n"
    " face |bytes    packets errs drop fifo frame compressed multicast|bytes    packets errs drop fifo colls carrier compressed\n"
    "    lo: 1000 10 0 0 0 0 0 0 1000 10 0 0 0 0 0 0\n"
    "  eth0: 5000 50 1 2 0 0 0 0 7000 70 3 4 0 0 0 0\n"
)

STATS_OUT = "web-1\t12.50%\t100MiB / 1GiB\t9.77%\ndb-1\t0.10%\t1.5GB / 2GiB\t70.00%\n"
INSPECT_OUT = "/web-1\t2\t2026-12-08T08:00:00.123456789Z\ttrue\n/db-1\t0\t2026-12-01T10:00:00Z\ttrue\n"
SHOW_OUT = (
    "LoadState=loaded\nActiveState=active\nNRestarts=1\nActiveEnterTimestampMonotonic=3600000000\n"
    "MemoryCurrent=104857600\nCPUUsageNSec=5000000000\n"
)


def make_proc(root, stat=STAT_1, meminfo=MEMINFO, mounts=MOUNTS, net_dev=NET_DEV, loadavg="0.50 0.40 0.30 1/200 999\n", uptime="7200.55 100.0\n"):
    def w(rel, text):
        if text is None:
            return
        path = os.path.join(root, rel)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w") as fh:
            fh.write(text)

    w("stat", stat)
    w("meminfo", meminfo)
    w("self/mounts", mounts)
    w("net/dev", net_dev)
    w("loadavg", loadavg)
    w("uptime", uptime)
    return root


def fake_statvfs(path):
    if path == "/mnt/with space":
        raise PermissionError(13, "denied")
    if path == "/boot/efi":  # FAT: no inode table
        return types.SimpleNamespace(f_frsize=4096, f_bsize=4096, f_blocks=1000, f_bfree=800, f_bavail=800, f_files=0, f_ffree=0, f_favail=0)
    return types.SimpleNamespace(f_frsize=4096, f_bsize=4096, f_blocks=1000, f_bfree=400, f_bavail=300, f_files=5000, f_ffree=4000, f_favail=3900)


class FakeRunner:
    def __init__(self, responses=None):
        self.responses = responses or {}
        self.calls = []

    def __call__(self, argv, timeout=None, env=None):
        self.calls.append((list(argv), timeout))
        key = argv[0] if argv[0] != "docker" else f"docker {argv[1]}"
        if argv[0] == "systemctl":
            key = "systemctl --user" if "--user" in argv else "systemctl"
        return self.responses.get(key, (-1, "", f"{argv[0]} not found on PATH"))


def default_runner():
    return FakeRunner({
        "docker stats": (0, STATS_OUT, ""),
        "docker inspect": (0, INSPECT_OUT, ""),
        "systemctl --user": (0, SHOW_OUT, ""),
    })


def _version():
    with open(os.path.join(ROOT, "VERSION")) as fh:
        return fh.read().strip()


def validate(doc):
    return schema_mod.validate(doc, SCHEMA)


def collect(tmp, **kw):
    proc = kw.pop("proc", None) or make_proc(tmp)
    # The CPU sampler reads /proc/stat twice: the fake `sleep` swaps in the second sample.
    def sleep(_s):
        with open(os.path.join(proc, "stat"), "w") as fh:
            fh.write(STAT_2)

    args = dict(
        proc=proc, environ={}, omes_root=ROOT, runner=default_runner(), statvfs=fake_statvfs,
        sleep=kw.pop("sleep", sleep), now=NOW, validate=validate,
    )
    args.update(kw)
    return resources.collect(**args)


class TmpCase(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = self._tmp.name
        self.addCleanup(self._tmp.cleanup)


class TestSnapshotContent(TmpCase):
    def test_full_snapshot_validates_and_has_expected_values(self):
        doc = collect(self.tmp, environ={"OMES_HOST_ALIAS": "ws-01"})
        self.assertEqual(validate(doc), [])
        self.assertEqual(doc["schema_version"], "1.0.0")
        self.assertEqual(doc["observed_at"], "2026-12-08T10:00:00Z")
        self.assertEqual(doc["host"]["alias"], "ws-01")
        self.assertEqual(doc["host"]["omes_version"], _version())
        self.assertEqual(doc["host"]["uptime_seconds"], 7200)
        cpu = doc["cpu"]
        self.assertEqual(cpu["cores"], 2)
        # busy delta 150 (non-idle ticks) of total delta 500 -> 30%
        self.assertEqual(cpu["utilisation_percent"], 30.0)
        self.assertEqual(cpu["load_average"], {"1m": 0.5, "5m": 0.4, "15m": 0.3})
        mem = doc["memory"]
        self.assertEqual(mem["memory"], {"total_bytes": 8000000 * 1024, "used_bytes": 3000000 * 1024, "available_bytes": 5000000 * 1024})
        self.assertEqual(mem["swap"], {"total_bytes": 2000000 * 1024, "used_bytes": 500000 * 1024, "free_bytes": 1500000 * 1024})
        self.assertEqual(doc["delta"], {"state": "unavailable", "reason": "no_previous_snapshot"})

    def test_disks_only_real_filesystems_deduped_and_escaped(self):
        doc = collect(self.tmp)
        mounts = [d["mount"] for d in doc["disks"]["items"]]
        self.assertEqual(mounts, ["/", "/boot/efi", "/mnt/with space"])  # no /proc, /run; bind mount deduped
        root = doc["disks"]["items"][0]
        self.assertEqual(root["total_bytes"], 1000 * 4096)
        self.assertEqual(root["used_bytes"], 600 * 4096)
        self.assertEqual(root["free_bytes"], 300 * 4096)
        self.assertEqual(root["used_percent"], 66.67)
        self.assertEqual((root["inodes_total"], root["inodes_used"], root["inodes_free"]), (5000, 1000, 3900))

    def test_unreadable_values_are_unavailable_never_zero(self):
        doc = collect(self.tmp)
        efi = doc["disks"]["items"][1]
        self.assertEqual(efi["inodes_total"], "unavailable")  # f_files == 0 is not a real zero
        self.assertEqual(efi["state"], "partial")
        denied = doc["disks"]["items"][2]
        self.assertEqual(denied["state"], "unavailable")
        self.assertEqual(denied["reason"], "statvfs_failed")
        self.assertEqual(denied["total_bytes"], "unavailable")
        self.assertEqual(doc["disks"]["state"], "partial")
        self.assertEqual(doc["collection"], "partial")
        self.assertEqual(validate(doc), [])

    def test_network_counters_are_cumulative_and_labelled(self):
        doc = collect(self.tmp)
        items = {i["interface"]: i for i in doc["network"]["items"]}
        self.assertEqual(items["eth0"]["rx_bytes"], 5000)
        self.assertEqual(items["eth0"]["tx_dropped"], 4)
        self.assertIn("cumulative", doc["network"]["counters_note"])

    def test_containers_and_managed_service(self):
        doc = collect(self.tmp)
        items = {c["name"]: c for c in doc["containers"]["items"]}
        self.assertEqual(items["web-1"]["cpu_percent"], 12.5)
        self.assertEqual(items["web-1"]["memory_bytes"], 100 * 1024 * 1024)
        self.assertEqual(items["web-1"]["memory_limit_bytes"], 1024**3)
        self.assertEqual(items["web-1"]["restart_count"], 2)
        self.assertEqual(items["web-1"]["uptime_seconds"], 7200)
        self.assertEqual(items["db-1"]["memory_bytes"], 1_500_000_000)
        self.assertEqual(items["db-1"]["uptime_seconds"], 7 * 86400)  # started 2026-12-01T10:00:00Z
        unit = doc["managed_services"]["items"][0]
        self.assertEqual(unit["unit"], "hermes-gateway")
        self.assertEqual(unit["manager_scope"], "user")
        self.assertEqual(unit["restart_count"], 1)
        self.assertEqual(unit["uptime_seconds"], 7200 - 3600)
        self.assertEqual(unit["memory_bytes"], 104857600)
        self.assertEqual(doc["managed_services"]["state"], "available")


class TestDegradation(TmpCase):
    def test_no_docker_and_no_systemctl_are_unavailable_with_reason(self):
        doc = collect(self.tmp, runner=FakeRunner())
        self.assertEqual(doc["containers"]["state"], "unavailable")
        self.assertEqual(doc["containers"]["reason"], "docker_not_found")
        self.assertEqual(doc["containers"]["items"], [])
        self.assertEqual(doc["managed_services"]["state"], "unavailable")
        self.assertEqual(doc["managed_services"]["reason"], "systemctl_not_found")
        self.assertEqual(doc["collection"], "partial")
        self.assertEqual(validate(doc), [])

    def test_docker_denied_or_timed_out_is_not_zero_containers(self):
        denied = collect(self.tmp, runner=FakeRunner({"docker stats": (1, "", "permission denied")}))
        self.assertEqual(denied["containers"]["state"], "unavailable")
        self.assertEqual(denied["containers"]["reason"], "docker_unreachable_or_denied")
        timeout = collect(self.tmp, runner=FakeRunner({"docker stats": (-2, "", "timed out")}))
        self.assertEqual(timeout["containers"]["reason"], "docker_timeout")

    def test_docker_answers_with_no_containers_is_a_real_empty_list(self):
        doc = collect(self.tmp, runner=FakeRunner({"docker stats": (0, "", ""), "systemctl --user": (0, "LoadState=not-found\n", ""), "systemctl": (0, "LoadState=not-found\n", "")}))
        self.assertEqual(doc["containers"], {"runtime": "docker", "items": [], "truncated": False, "state": "available"})
        self.assertEqual(doc["managed_services"], {"state": "available", "items": []})

    def test_inspect_failure_leaves_restarts_and_uptime_unavailable(self):
        runner = FakeRunner({"docker stats": (0, STATS_OUT, ""), "docker inspect": (1, "", "boom")})
        doc = collect(self.tmp, runner=runner)
        c = doc["containers"]["items"][0]
        self.assertEqual(c["restart_count"], "unavailable")
        self.assertEqual(c["uptime_seconds"], "unavailable")
        self.assertEqual(doc["containers"]["state"], "partial")

    def test_unset_systemd_accounting_is_unavailable(self):
        show = "LoadState=loaded\nActiveState=active\nNRestarts=0\nActiveEnterTimestampMonotonic=1000000\nMemoryCurrent=[not set]\nCPUUsageNSec=18446744073709551615\n"
        doc = collect(self.tmp, runner=FakeRunner({"docker stats": (0, "", ""), "systemctl --user": (0, show, "")}))
        unit = doc["managed_services"]["items"][0]
        self.assertEqual(unit["memory_bytes"], "unavailable")
        self.assertEqual(unit["cpu_usage_nanoseconds"], "unavailable")
        self.assertEqual(unit["restart_count"], 0)  # a real zero reported by the service manager
        self.assertEqual(doc["managed_services"]["state"], "partial")

    def test_empty_proc_is_unavailable_and_validates(self):
        empty = os.path.join(self.tmp, "empty")
        os.makedirs(empty)
        doc = collect(self.tmp, proc=empty, runner=FakeRunner())
        self.assertEqual(doc["collection"], "unavailable")
        self.assertEqual(doc["cpu"]["state"], "unavailable")
        self.assertEqual(doc["cpu"]["cores"], "unavailable")
        self.assertEqual(doc["cpu"]["utilisation_percent"], "unavailable")
        self.assertEqual(doc["memory"]["memory"]["total_bytes"], "unavailable")
        self.assertEqual(doc["disks"]["state"], "unavailable")
        self.assertEqual(doc["host"]["uptime_seconds"], "unavailable")
        self.assertEqual(validate(doc), [])
        self.assertNotIn(": 0,", json.dumps(doc).replace('"sample_seconds": 0.0', ""))

    def test_missing_memavailable_is_not_estimated(self):
        proc = make_proc(os.path.join(self.tmp, "p"), meminfo="MemTotal: 100 kB\nMemFree: 90 kB\nSwapTotal: 0 kB\nSwapFree: 0 kB\n")
        doc = collect(self.tmp, proc=proc)
        self.assertEqual(doc["memory"]["memory"]["available_bytes"], "unavailable")
        self.assertEqual(doc["memory"]["memory"]["used_bytes"], "unavailable")
        self.assertEqual(doc["memory"]["swap"]["total_bytes"], 0)  # the kernel reports no swap: a real zero

    def test_cpu_utilisation_unavailable_when_no_ticks_elapsed(self):
        doc = collect(self.tmp, sleep=lambda _s: None)  # second sample identical to the first
        self.assertEqual(doc["cpu"]["utilisation_percent"], "unavailable")
        self.assertEqual(doc["cpu"]["state"], "partial")


class TestBounds(TmpCase):
    def test_caps_and_output_size(self):
        net = NET_DEV + "".join(f"  if{i:03d}: 1 1 0 0 0 0 0 0 1 1 0 0 0 0 0 0\n" for i in range(200))
        proc = make_proc(os.path.join(self.tmp, "p"), net_dev=net)
        stats = "".join(f"c{i:03d}\t1.00%\t1MiB / 1GiB\t0.10%\n" for i in range(120))
        doc = collect(self.tmp, proc=proc, runner=FakeRunner({"docker stats": (0, stats, ""), "docker inspect": (0, "", "")}))
        self.assertEqual(len(doc["network"]["items"]), 64)
        self.assertTrue(doc["network"]["truncated"])
        self.assertEqual(len(doc["containers"]["items"]), 50)
        self.assertTrue(doc["containers"]["truncated"])
        self.assertLess(len(json.dumps(doc)), 256 * 1024)
        self.assertEqual(validate(doc), [])

    def test_commands_are_fixed_argv_lists_with_timeouts_and_no_exec_or_sudo(self):
        runner = default_runner()
        collect(self.tmp, runner=runner)
        self.assertTrue(runner.calls)
        for argv, timeout in runner.calls:
            self.assertIsInstance(argv, list)
            self.assertIn(argv[0], ("docker", "systemctl"))
            self.assertIsNotNone(timeout)
            self.assertLessEqual(timeout, 8.0)
            self.assertNotIn("exec", argv)
            self.assertNotIn("sudo", argv)
            self.assertNotIn("run", argv)
            if argv[0] == "docker":
                self.assertIn(argv[1], ("stats", "inspect"))
            else:
                self.assertIn("show", argv)
        # docker inspect selects named fields via a template: no env/config/labels
        inspect = [a for a, _ in runner.calls if a[:2] == ["docker", "inspect"]][0]
        fmt = inspect[inspect.index("--format") + 1]
        for banned in (".Config", ".Env", ".Labels", ".Args", ".Mounts"):
            self.assertNotIn(banned, fmt)

    def test_cpu_sampling_interval_is_bounded(self):
        slept = []
        collect(self.tmp, sleep=slept.append)
        self.assertEqual(slept, [resources.CPU_SAMPLE_SECONDS])
        self.assertLessEqual(resources.CPU_SAMPLE_SECONDS, 0.5)


class TestNoSecretsInOutput(TmpCase):
    SECRETS = {
        "OMES_API_TOKEN": "tok-SENTINEL-1111",
        "HERMES_BOT_PASSWORD": "pw-SENTINEL-2222",
        "AWS_SECRET_ACCESS_KEY": "aws-SENTINEL-3333",
        "DATABASE_URL": "postgres://user:SENTINEL-4444@db/app",
        "OMES_HOST_ALIAS": "ws-01",
    }

    def test_no_environment_value_other_than_the_alias_appears(self):
        # the "container" rows also try to smuggle extra columns / env-looking text
        stats = "web-1\t1.00%\t1MiB / 1GiB\t0.10%\tSECRET_ENV=SENTINEL-5555\n"
        inspect = "/web-1\t0\t2026-12-08T08:00:00Z\ttrue\tPASSWORD=SENTINEL-6666\n"
        runner = FakeRunner({"docker stats": (0, stats, ""), "docker inspect": (0, inspect, ""), "systemctl --user": (0, SHOW_OUT + "Environment=TOKEN=SENTINEL-7777\n", "")})
        doc = collect(self.tmp, environ=dict(self.SECRETS), runner=runner)
        blob = json.dumps(doc)
        self.assertNotIn("SENTINEL", blob)
        self.assertEqual(doc["host"]["alias"], "ws-01")
        for name in ("OMES_API_TOKEN", "HERMES_BOT_PASSWORD", "AWS_SECRET_ACCESS_KEY", "DATABASE_URL"):
            self.assertNotIn(name, blob)
        self.assertEqual(validate(doc), [])

    def test_real_process_environment_is_not_leaked(self):
        old = {k: os.environ.get(k) for k in self.SECRETS}
        try:
            for k, v in self.SECRETS.items():
                os.environ[k] = v
            doc = resources.collect(
                proc=make_proc(os.path.join(self.tmp, "p")), runner=default_runner(), statvfs=fake_statvfs,
                sleep=lambda _s: None, now=NOW, validate=validate,
            )
        finally:
            for k, v in old.items():
                if v is None:
                    os.environ.pop(k, None)
                else:
                    os.environ[k] = v
        self.assertNotIn("SENTINEL", json.dumps(doc))

    def test_alias_must_match_a_strict_shape(self):
        for bad in ("postgres://u:p@h/db", "a b", "x" * 80, "../etc", "tok$(id)"):
            doc = collect(self.tmp, environ={"OMES_HOST_ALIAS": bad})
            self.assertEqual(doc["host"]["alias"], "unavailable")
            self.assertEqual(doc["host"]["alias_reason"], "alias_invalid")
            self.assertNotIn(bad, json.dumps(doc))
        doc = collect(self.tmp, environ={})
        self.assertEqual(doc["host"]["alias"], "unavailable")
        self.assertEqual(doc["host"]["alias_reason"], "alias_not_configured")

    def test_hostile_container_and_mount_names_are_dropped(self):
        stats = "ok-1\t1.00%\t1MiB / 1GiB\t0.10%\n$(id)\t1.00%\t1MiB / 1GiB\t0.10%\nbad name\t1.00%\t1MiB / 1GiB\t0.10%\n"
        doc = collect(self.tmp, runner=FakeRunner({"docker stats": (0, stats, ""), "docker inspect": (0, "", "")}))
        self.assertEqual([c["name"] for c in doc["containers"]["items"]], ["ok-1"])
        proc = make_proc(os.path.join(self.tmp, "p"), mounts="/dev/sda1 /ok ext4 rw 0 0\n/dev/sdb1 /tab\\011x ext4 rw 0 0\n")
        doc = collect(self.tmp, proc=proc)
        self.assertEqual([d["mount"] for d in doc["disks"]["items"]], ["/ok"])


class TestDelta(TmpCase):
    def test_delta_from_previous_snapshot(self):
        one_mount = "/dev/sda1 / ext4 rw 0 0\n"
        prev = collect(self.tmp, proc=make_proc(os.path.join(self.tmp, "p1"), mounts=one_mount))
        net = NET_DEV.replace("eth0: 5000 50 1 2 0 0 0 0 7000", "eth0: 15000 50 1 2 0 0 0 0 9000")
        proc = make_proc(os.path.join(self.tmp, "p2"), mounts=one_mount, net_dev=net, meminfo=MEMINFO.replace("5000000 kB", "4000000 kB"))
        stats = STATS_OUT
        inspect = INSPECT_OUT.replace("/web-1\t2\t", "/web-1\t5\t")
        runner = FakeRunner({"docker stats": (0, stats, ""), "docker inspect": (0, inspect, ""), "systemctl --user": (0, SHOW_OUT, "")})
        doc = collect(self.tmp, proc=proc, runner=runner, previous=prev, now=NOW + datetime.timedelta(seconds=10))
        d = doc["delta"]
        self.assertEqual(d["state"], "available", d)
        self.assertEqual(d["interval_seconds"], 10)
        self.assertEqual(d["previous_observed_at"], prev["observed_at"])
        self.assertEqual(d["memory_used_bytes"], 1000000 * 1024)  # available fell by 1,000,000 kB
        eth = [n for n in d["network"] if n["interface"] == "eth0"][0]
        self.assertEqual((eth["rx_bytes"], eth["tx_bytes"]), (10000, 2000))
        self.assertEqual((eth["rx_bytes_per_second"], eth["tx_bytes_per_second"]), (1000.0, 200.0))
        web = [c for c in d["containers"] if c["name"] == "web-1"][0]
        self.assertEqual(web["restart_count"], 3)
        self.assertEqual(validate(doc), [])

    def test_counter_reset_is_unavailable_not_negative(self):
        prev = collect(self.tmp)
        net = NET_DEV.replace("eth0: 5000", "eth0: 10")
        doc = collect(self.tmp, proc=make_proc(os.path.join(self.tmp, "p2"), net_dev=net), previous=prev, now=NOW + datetime.timedelta(seconds=5))
        eth = [n for n in doc["delta"]["network"] if n["interface"] == "eth0"][0]
        self.assertEqual(eth["rx_bytes"], "unavailable")
        self.assertEqual(eth["rx_bytes_per_second"], "unavailable")
        self.assertEqual(doc["delta"]["state"], "partial")
        self.assertEqual(validate(doc), [])

    def test_reboot_since_previous_makes_delta_unavailable(self):
        prev = collect(self.tmp)
        proc = make_proc(os.path.join(self.tmp, "p2"), uptime="30.0 1.0\n")
        doc = collect(self.tmp, proc=proc, previous=prev, now=NOW + datetime.timedelta(seconds=60))
        self.assertEqual(doc["delta"], {"state": "unavailable", "reason": "host_rebooted_since_previous"})

    def test_invalid_or_newer_previous_is_unavailable(self):
        prev = collect(self.tmp)
        self.assertEqual(collect(self.tmp, previous={"kind": "x"})["delta"]["reason"], "previous_invalid")
        self.assertEqual(collect(self.tmp, previous=prev)["delta"]["reason"], "previous_not_older")  # same timestamp
        self.assertEqual(collect(self.tmp, previous=prev, previous_reason=None, now=NOW - datetime.timedelta(seconds=5))["delta"]["reason"], "previous_not_older")

    def test_load_previous_bounds_and_errors(self):
        path = os.path.join(self.tmp, "prev.json")
        self.assertEqual(resources.load_previous(path), (None, "previous_unreadable"))
        with open(path, "w") as fh:
            fh.write("{not json")
        self.assertEqual(resources.load_previous(path), (None, "previous_invalid"))
        with open(path, "w") as fh:
            fh.write(" " * (resources.MAX_PREVIOUS_BYTES + 10))
        self.assertEqual(resources.load_previous(path), (None, "previous_too_large"))
        with open(path, "w") as fh:
            json.dump({"a": 1}, fh)
        self.assertEqual(resources.load_previous(path), ({"a": 1}, None))
        doc = collect(self.tmp, previous=None, previous_reason="previous_unreadable")
        self.assertEqual(doc["delta"], {"state": "unavailable", "reason": "previous_unreadable"})

    def test_previous_snapshot_content_is_not_echoed(self):
        prev = collect(self.tmp)
        prev["host"]["alias"] = "prev-alias-SENTINEL"  # a hostile previous document must not flow through
        doc = collect(self.tmp, previous=prev, now=NOW + datetime.timedelta(seconds=5))
        self.assertNotIn("prev-alias-SENTINEL", json.dumps(doc))


class TestSchemaRejections(TmpCase):
    def test_null_in_place_of_unavailable_is_rejected(self):
        doc = collect(self.tmp)
        doc["memory"]["memory"]["total_bytes"] = None
        self.assertTrue(validate(doc))

    def test_free_form_or_extra_fields_are_rejected(self):
        doc = collect(self.tmp)
        doc["environment"] = {"A": "b"}
        self.assertTrue(validate(doc))
        doc = collect(self.tmp)
        doc["containers"]["items"][0]["env"] = ["X=1"]
        self.assertTrue(validate(doc))

    def test_unknown_string_is_not_a_valid_metric(self):
        doc = collect(self.tmp)
        doc["cpu"]["cores"] = "unknown"
        self.assertTrue(validate(doc))
        doc = collect(self.tmp)
        doc["cpu"]["utilisation_percent"] = -1
        self.assertTrue(validate(doc))


class TestRender(TmpCase):
    def test_human_rendering_mentions_unavailable_and_no_secret(self):
        doc = collect(self.tmp, environ={"OMES_HOST_ALIAS": "ws-01"})
        text = resources.render_human(doc)
        self.assertIn("collection=partial", text)
        self.assertIn("alias=ws-01", text)
        self.assertIn("inodes_free=unavailable", text)


if __name__ == "__main__":
    unittest.main()
