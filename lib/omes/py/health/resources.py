#!/usr/bin/env python3
"""lib/omes/py/health/resources.py - `omes health resources`: a typed,
read-only, bounded host CAPACITY snapshot (issue #404; the `health_resources`
safe operation of the control-job allowlist).

Standard library only (ADR-0012). What this is and is not:

- It reports capacity facts a control plane needs to plan ahead: CPU cores,
  utilisation and load average; memory and swap; disk space and inodes per
  mounted real filesystem; cumulative network counters per interface;
  CPU/memory/restarts/uptime of running Docker containers and of the OMES
  managed `hermes-gateway` systemd unit; the observation time, the
  configured host alias and the OMES version; and, only when the caller
  supplies a previous snapshot, the delta since then.
- It is NOT a time series, exporter, dashboard, alert or scaling action
  (those stay separate, approval-gated typed operations). It writes nothing:
  no state file, no cache. The previous snapshot for the delta is read from
  a caller-supplied file (`--previous <file>`); without it the delta is
  `unavailable` (reason `no_previous_snapshot`).
- Everything is read from /proc and `os.statvfs`, plus two fixed-argv read-only commands (`docker stats` /
  `docker inspect` with a Go template that selects named fields, and
  `systemctl show -p <fixed properties>`), through the shared bounded
  no-shell runner `provenance.versions._run` (argv list, stdin closed,
  timeout). No `sudo`, no shell, no environment value, no command line,
  image, label, mount option or file content is ever read into the output.
- Honesty rule: a value that cannot be read is the string `unavailable`
  (never 0, never an estimate); the section is then `partial` or
  `unavailable` with a bounded reason code. Swap total 0 is a real zero
  (the kernel reports no swap), not a missing value.
- Bounded: at most 64 mounts, 64 interfaces, 50 containers; one 0.25 s CPU
  sampling interval; docker 8 s and systemctl 3 s timeouts; the printed
  document is far below 256 KiB.

Usage:
  python3 resources.py [--json] [--previous <snapshot.json>]

Exit codes: 0 collection is `complete` or `partial`; 7 collection is
`unavailable` (not even CPU and memory could be read).
"""
from __future__ import annotations

import argparse
import datetime
import json
import os
import re
import sys
import time
from typing import Any, Callable, Optional

_HEALTH_DIR = os.path.dirname(os.path.abspath(__file__))
_PY_ROOT = os.path.dirname(_HEALTH_DIR)  # lib/omes/py
if _PY_ROOT not in sys.path:
    sys.path.insert(0, _PY_ROOT)
from provenance.versions import _run  # noqa: E402  the one bounded no-shell runner

EXIT_OK = 0
EXIT_UNAVAILABLE = 7

SCHEMA_VERSION = "1.0.0"
KIND = "health_resources"
UNAVAILABLE = "unavailable"

CPU_SAMPLE_SECONDS = 0.25
DOCKER_TIMEOUT_SECONDS = 8.0
SYSTEMCTL_TIMEOUT_SECONDS = 3.0
MAX_MOUNTS = 64
MAX_INTERFACES = 64
MAX_CONTAINERS = 50
MAX_PREVIOUS_BYTES = 1024 * 1024
MANAGED_UNIT = "hermes-gateway"

#: Real, block-backed filesystems only. Pseudo (proc, sysfs, cgroup, devtmpfs,
#: tmpfs, overlay, squashfs, ...) filesystems are not capacity evidence.
REAL_FSTYPES = frozenset(
    {"ext2", "ext3", "ext4", "xfs", "btrfs", "zfs", "f2fs", "vfat", "exfat", "ntfs", "ntfs3", "fuseblk", "jfs", "reiserfs"}
)

_ALIAS_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.:-]{0,62}$")
_VERSION_RE = re.compile(r"^[0-9A-Za-z][0-9A-Za-z._+-]{0,63}$")
_IFACE_RE = re.compile(r"^[A-Za-z0-9_.:@-]{1,32}$")
_NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.:@/-]{0,127}$")
_UNSET_U64 = 18446744073709551615

COUNTERS_NOTE = "cumulative since boot; a rate needs two snapshots (see delta and --previous)"


def _now_dt() -> datetime.datetime:
    return datetime.datetime.now(datetime.timezone.utc).replace(microsecond=0)


def _iso(dt: datetime.datetime) -> str:
    return dt.strftime("%Y-%m-%dT%H:%M:%SZ")


def _read_text(path: str, limit: int = 1024 * 1024) -> Optional[str]:
    """Reads a kernel interface file; None when it cannot be read. The
    content is parsed by the callers and never copied into the output."""
    try:
        with open(path, "r", encoding="utf-8", errors="replace") as fh:
            return fh.read(limit)
    except OSError:
        return None


def _state_of(values: list) -> str:
    n = sum(1 for v in values if v == UNAVAILABLE)
    if n == 0:
        return "available"
    return "unavailable" if n == len(values) else "partial"


def _round(value: float, digits: int = 2) -> float:
    return round(value, digits)


# --------------------------------------------------------------------- cpu
def _parse_cpu_stat(text: Optional[str]) -> tuple:
    """(busy, total, cores) from /proc/stat; (None, None, None) if unreadable."""
    if not text:
        return None, None, None
    total = busy = None
    cores = 0
    for line in text.splitlines():
        if line.startswith("cpu "):
            try:
                f = [int(x) for x in line.split()[1:9]]
            except ValueError:
                return None, None, None
            if len(f) < 4:
                return None, None, None
            f += [0] * (8 - len(f))
            idle = f[3] + f[4]  # idle + iowait
            total = sum(f)
            busy = total - idle
        elif re.match(r"^cpu[0-9]+ ", line):
            cores += 1
    if total is None:
        return None, None, None
    return busy, total, (cores or None)


def collect_cpu(proc: str, sleep: Callable[[float], None]) -> dict:
    first = _read_text(os.path.join(proc, "stat"))
    b1, t1, cores = _parse_cpu_stat(first)
    util: Any = UNAVAILABLE
    sample = 0.0
    if t1 is not None:
        sleep(CPU_SAMPLE_SECONDS)
        sample = CPU_SAMPLE_SECONDS
        b2, t2, _ = _parse_cpu_stat(_read_text(os.path.join(proc, "stat")))
        if t2 is not None and t2 > t1 and b2 is not None and b2 >= b1:
            util = _round(100.0 * (b2 - b1) / (t2 - t1))
    load = {"1m": UNAVAILABLE, "5m": UNAVAILABLE, "15m": UNAVAILABLE}
    text = _read_text(os.path.join(proc, "loadavg"))
    if text:
        parts = text.split()
        try:
            load = {"1m": float(parts[0]), "5m": float(parts[1]), "15m": float(parts[2])}
        except (ValueError, IndexError):
            pass
    out: dict = {
        "cores": cores if cores else UNAVAILABLE,
        "utilisation_percent": util,
        "sample_seconds": sample,
        "load_average": load,
    }
    vals = [out["cores"], util, *load.values()]
    out["state"] = _state_of(vals)
    if out["state"] != "available":
        out["reason"] = "proc_unreadable" if out["state"] == "unavailable" else "some_values_unreadable"
    return out


# ------------------------------------------------------------------ memory
def _meminfo(text: Optional[str]) -> dict:
    out: dict = {}
    for line in (text or "").splitlines():
        name, sep, rest = line.partition(":")
        if not sep:
            continue
        parts = rest.split()
        if len(parts) >= 1 and parts[0].isdigit():
            mult = 1024 if len(parts) > 1 and parts[1].lower() == "kb" else 1
            out[name.strip()] = int(parts[0]) * mult
    return out


def collect_memory(proc: str) -> dict:
    info = _meminfo(_read_text(os.path.join(proc, "meminfo")))
    total = info.get("MemTotal", UNAVAILABLE)
    avail = info.get("MemAvailable", UNAVAILABLE)  # never estimated from MemFree
    used: Any = total - avail if total != UNAVAILABLE and avail != UNAVAILABLE and total >= avail else UNAVAILABLE
    stotal = info.get("SwapTotal", UNAVAILABLE)
    sfree = info.get("SwapFree", UNAVAILABLE)
    sused: Any = stotal - sfree if stotal != UNAVAILABLE and sfree != UNAVAILABLE and stotal >= sfree else UNAVAILABLE
    out: dict = {
        "memory": {"total_bytes": total, "used_bytes": used, "available_bytes": avail},
        "swap": {"total_bytes": stotal, "used_bytes": sused, "free_bytes": sfree},
    }
    out["state"] = _state_of([total, used, avail, stotal, sused, sfree])
    if out["state"] != "available":
        out["reason"] = "proc_unreadable" if out["state"] == "unavailable" else "some_values_unreadable"
    return out


# -------------------------------------------------------------------- disk
def _unescape_mount(field: str) -> str:
    return re.sub(r"\\([0-7]{3})", lambda m: chr(int(m.group(1), 8)), field)


def _printable(s: str) -> bool:
    return bool(s) and len(s) <= 255 and all(32 <= ord(c) < 127 for c in s)


def collect_disks(proc: str, statvfs: Callable[[str], Any]) -> dict:
    text = _read_text(os.path.join(proc, "self", "mounts"))
    if text is None:
        text = _read_text(os.path.join(proc, "mounts"))
    if text is None:
        return {"state": "unavailable", "reason": "mounts_unreadable", "items": [], "truncated": False}
    seen: dict = {}
    for line in text.splitlines():
        f = line.split()
        if len(f) < 3 or f[2] not in REAL_FSTYPES:
            continue
        device, mount = f[0], _unescape_mount(f[1])
        if not _printable(mount):
            continue
        # bind mounts and btrfs subvolumes repeat one device: keep the shortest mount point
        prev = seen.get(device)
        if prev is None or len(mount) < len(prev[0]):
            seen[device] = (mount, f[2])
    entries = sorted(seen.values())
    truncated = len(entries) > MAX_MOUNTS
    items = []
    for mount, fstype in entries[:MAX_MOUNTS]:
        item: dict = {"mount": mount, "fstype": fstype}
        try:
            st = statvfs(mount)
        except OSError:
            item.update(
                state="unavailable", reason="statvfs_failed", total_bytes=UNAVAILABLE, used_bytes=UNAVAILABLE,
                free_bytes=UNAVAILABLE, used_percent=UNAVAILABLE, inodes_total=UNAVAILABLE, inodes_used=UNAVAILABLE,
                inodes_free=UNAVAILABLE,
            )
            items.append(item)
            continue
        fr = st.f_frsize or st.f_bsize
        total = st.f_blocks * fr
        free = st.f_bavail * fr
        used = (st.f_blocks - st.f_bfree) * fr
        denom = used + free
        item["total_bytes"] = total
        item["used_bytes"] = used
        item["free_bytes"] = free
        item["used_percent"] = _round(100.0 * used / denom) if denom > 0 else UNAVAILABLE
        if st.f_files > 0:
            item["inodes_total"] = st.f_files
            item["inodes_used"] = st.f_files - st.f_ffree
            item["inodes_free"] = st.f_favail
        else:  # e.g. btrfs reports no fixed inode table: unknown, not zero
            item["inodes_total"] = item["inodes_used"] = item["inodes_free"] = UNAVAILABLE
        item["state"] = _state_of([item[k] for k in ("total_bytes", "used_bytes", "free_bytes", "used_percent", "inodes_total", "inodes_used", "inodes_free")])
        if item["state"] != "available":
            item["reason"] = "inodes_not_reported" if item["used_percent"] != UNAVAILABLE else "some_values_unreadable"
        items.append(item)
    out: dict = {"items": items, "truncated": truncated}
    out["state"] = _state_of([i["state"] == "available" and 1 or UNAVAILABLE for i in items]) if items else "unavailable"
    if not items:
        out["reason"] = "no_real_filesystems_found"
    elif out["state"] != "available":
        out["reason"] = "some_values_unreadable"
    return out


# ----------------------------------------------------------------- network
_NET_FIELDS = (
    ("rx_bytes", 0), ("rx_packets", 1), ("rx_errors", 2), ("rx_dropped", 3),
    ("tx_bytes", 8), ("tx_packets", 9), ("tx_errors", 10), ("tx_dropped", 11),
)


def collect_network(proc: str) -> dict:
    text = _read_text(os.path.join(proc, "net", "dev"))
    base: dict = {"counters_note": COUNTERS_NOTE, "items": [], "truncated": False}
    if text is None:
        return {**base, "state": "unavailable", "reason": "net_dev_unreadable"}
    items = []
    for line in text.splitlines()[2:]:
        name, sep, rest = line.partition(":")
        name = name.strip()
        if not sep or not _IFACE_RE.match(name):
            continue
        cols = rest.split()
        item: dict = {"interface": name}
        for key, idx in _NET_FIELDS:
            item[key] = int(cols[idx]) if idx < len(cols) and cols[idx].isdigit() else UNAVAILABLE
        items.append(item)
    items.sort(key=lambda i: i["interface"])
    truncated = len(items) > MAX_INTERFACES
    items = items[:MAX_INTERFACES]
    out = {**base, "items": items, "truncated": truncated}
    vals = [v for i in items for k, v in i.items() if k != "interface"]
    out["state"] = _state_of(vals) if vals else "unavailable"
    if not vals:
        out["reason"] = "no_interfaces_found"
    elif out["state"] != "available":
        out["reason"] = "some_values_unreadable"
    return out


# --------------------------------------------------------------- containers
_SIZE_UNITS = {"b": 1, "kb": 1000, "mb": 1000**2, "gb": 1000**3, "tb": 1000**4,
               "kib": 1024, "mib": 1024**2, "gib": 1024**3, "tib": 1024**4}


def _parse_size(text: str) -> Any:
    m = re.match(r"^\s*([0-9]+(?:\.[0-9]+)?)\s*([A-Za-z]+)\s*$", text or "")
    if not m or m.group(2).lower() not in _SIZE_UNITS:
        return UNAVAILABLE
    return int(float(m.group(1)) * _SIZE_UNITS[m.group(2).lower()])


def _parse_percent(text: str) -> Any:
    m = re.match(r"^\s*([0-9]+(?:\.[0-9]+)?)%\s*$", text or "")
    return _round(float(m.group(1))) if m else UNAVAILABLE


def _parse_iso(ts: str) -> Optional[datetime.datetime]:
    m = re.match(r"^(\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2})(?:\.\d+)?Z$", ts or "")
    if not m:
        return None
    return datetime.datetime.strptime(m.group(1), "%Y-%m-%dT%H:%M:%S").replace(tzinfo=datetime.timezone.utc)


def collect_containers(runner: Callable, now: datetime.datetime) -> dict:
    base: dict = {"runtime": "docker", "items": [], "truncated": False}
    stats_fmt = "{{.Name}}\t{{.CPUPerc}}\t{{.MemUsage}}\t{{.MemPerc}}"
    rc, out, _err = runner(["docker", "stats", "--no-stream", "--format", stats_fmt], timeout=DOCKER_TIMEOUT_SECONDS)
    if rc == -1:
        return {**base, "state": "unavailable", "reason": "docker_not_found"}
    if rc == -2:
        return {**base, "state": "unavailable", "reason": "docker_timeout"}
    if rc != 0:
        return {**base, "state": "unavailable", "reason": "docker_unreachable_or_denied"}
    rows: dict = {}
    for line in out.splitlines():
        cols = line.split("\t")
        if len(cols) != 4 or not _NAME_RE.match(cols[0].strip()):
            continue
        usage, _, limit = cols[2].partition("/")
        rows[cols[0].strip()] = {
            "name": cols[0].strip(),
            "cpu_percent": _parse_percent(cols[1]),
            "memory_bytes": _parse_size(usage),
            "memory_limit_bytes": _parse_size(limit),
            "memory_percent": _parse_percent(cols[3]),
            "restart_count": UNAVAILABLE,
            "uptime_seconds": UNAVAILABLE,
        }
    names = sorted(rows)
    truncated = len(names) > MAX_CONTAINERS
    names = names[:MAX_CONTAINERS]
    if names:
        # Only these Go-template fields are selected: environment, command,
        # image and labels are never requested, so they cannot be echoed.
        insp_fmt = "{{.Name}}\t{{.RestartCount}}\t{{.State.StartedAt}}\t{{.State.Running}}"
        irc, iout, _ = runner(["docker", "inspect", "--format", insp_fmt, *names], timeout=DOCKER_TIMEOUT_SECONDS)
        if irc == 0:
            for line in iout.splitlines():
                cols = line.split("\t")
                if len(cols) != 4:
                    continue
                name = cols[0].strip().lstrip("/")
                row = rows.get(name)
                if row is None:
                    continue
                if cols[1].strip().isdigit():
                    row["restart_count"] = int(cols[1])
                started = _parse_iso(cols[2].strip())
                if started is not None and cols[3].strip() == "true" and now >= started:
                    row["uptime_seconds"] = int((now - started).total_seconds())
    items = [rows[n] for n in names]
    result: dict = {**base, "items": items, "truncated": truncated}
    if not items:
        result["state"] = "available"  # docker answered: zero running containers is a real zero
        return result
    vals = [v for i in items for k, v in i.items() if k != "name"]
    result["state"] = _state_of(vals)
    if result["state"] != "available":
        result["reason"] = "some_values_unreadable"
    return result


# --------------------------------------------------- managed systemd units
_UNIT_PROPS = ("LoadState", "ActiveState", "NRestarts", "ActiveEnterTimestampMonotonic", "MemoryCurrent", "CPUUsageNSec")
_ACTIVE_STATES = {"active", "inactive", "failed", "activating", "deactivating", "reloading", "maintenance"}


def _u64(value: Optional[str]) -> Any:
    if value is None or not value.strip().isdigit():
        return UNAVAILABLE
    n = int(value.strip())
    return UNAVAILABLE if n >= _UNSET_U64 else n


def collect_managed_services(runner: Callable, host_uptime: Any) -> dict:
    items = []
    reason: Optional[str] = None
    probed = False
    for scope in ("user", "system"):
        argv = ["systemctl"] + (["--user"] if scope == "user" else []) + ["show", MANAGED_UNIT]
        for p in _UNIT_PROPS:
            argv += ["-p", p]
        rc, out, _ = runner(argv, timeout=SYSTEMCTL_TIMEOUT_SECONDS)
        if rc != 0:
            reason = reason or ("systemctl_not_found" if rc == -1 else "systemctl_timeout" if rc == -2 else "systemctl_failed")
            continue
        probed = True
        props = {}
        for line in out.splitlines():
            k, sep, v = line.partition("=")
            if sep and k in _UNIT_PROPS:
                props[k] = v.strip()
        if props.get("LoadState") != "loaded":
            continue
        active = props.get("ActiveState", "")
        entered = _u64(props.get("ActiveEnterTimestampMonotonic"))
        uptime: Any = UNAVAILABLE
        if active == "active" and entered not in (UNAVAILABLE, 0) and host_uptime != UNAVAILABLE:
            up = host_uptime - entered / 1_000_000
            uptime = int(up) if up >= 0 else UNAVAILABLE
        items.append({
            "unit": MANAGED_UNIT,
            "manager_scope": scope,
            "active_state": active if active in _ACTIVE_STATES else "unknown",
            "restart_count": _u64(props.get("NRestarts")),
            "uptime_seconds": uptime,
            "memory_bytes": _u64(props.get("MemoryCurrent")),
            "cpu_usage_nanoseconds": _u64(props.get("CPUUsageNSec")),
        })
        break
    if items:
        vals = [v for i in items for k, v in i.items() if isinstance(v, (int, str)) and k in ("restart_count", "uptime_seconds", "memory_bytes", "cpu_usage_nanoseconds")]
        state = _state_of(vals)
        out_d: dict = {"state": state, "items": items}
        if state != "available":
            # accounting off or unit inactive: values not exported by the service manager
            out_d["reason"] = "some_values_unreadable"
        return out_d
    if probed:  # the unit is simply not installed: a real, empty answer
        return {"state": "available", "items": []}
    return {"state": "unavailable", "reason": reason or "systemctl_failed", "items": []}


# ------------------------------------------------------------------- host
def collect_host(proc: str, environ: dict, omes_root: str) -> dict:
    uptime: Any = UNAVAILABLE
    text = _read_text(os.path.join(proc, "uptime"))
    if text:
        try:
            uptime = int(float(text.split()[0]))
        except (ValueError, IndexError):
            pass
    host: dict = {"alias": UNAVAILABLE, "omes_version": UNAVAILABLE, "uptime_seconds": uptime}
    # The ONLY environment value this module reads, and only to emit it when it
    # matches a strict alias shape. Nothing else from the environment is read.
    alias = environ.get("OMES_HOST_ALIAS", "")
    if not alias:
        host["alias_reason"] = "alias_not_configured"
    elif _ALIAS_RE.match(alias):
        host["alias"] = alias
    else:
        host["alias_reason"] = "alias_invalid"
    version = _read_text(os.path.join(omes_root, "VERSION"), 128)
    if version and _VERSION_RE.match(version.strip()):
        host["omes_version"] = version.strip()
    return host


# ------------------------------------------------------------------- delta
def _num(v: Any) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool)


def compute_delta(current: dict, previous: Any, validate: Callable[[Any], list]) -> dict:
    def unavailable(reason: str) -> dict:
        return {"state": "unavailable", "reason": reason}

    if previous is None:
        return unavailable("no_previous_snapshot")
    if validate(previous):
        return unavailable("previous_invalid")
    prev_at = _parse_iso(previous["observed_at"])
    cur_at = _parse_iso(current["observed_at"])
    if prev_at is None or cur_at is None or cur_at <= prev_at:
        return unavailable("previous_not_older")
    interval = (cur_at - prev_at).total_seconds()
    if current["host"]["uptime_seconds"] != UNAVAILABLE and previous["host"]["uptime_seconds"] != UNAVAILABLE \
            and current["host"]["uptime_seconds"] < previous["host"]["uptime_seconds"]:
        return unavailable("host_rebooted_since_previous")

    unreadable = 0
    cm, pm = current["memory"]["memory"]["used_bytes"], previous["memory"]["memory"]["used_bytes"]
    mem_delta: Any = cm - pm if _num(cm) and _num(pm) else UNAVAILABLE
    unreadable += mem_delta == UNAVAILABLE

    prev_net = {i["interface"]: i for i in previous["network"]["items"]}
    net = []
    for cur in current["network"]["items"]:
        old = prev_net.get(cur["interface"])
        if old is None:
            continue
        entry: dict = {"interface": cur["interface"]}
        for k in ("rx_bytes", "tx_bytes"):
            c, p = cur[k], old[k]
            if _num(c) and _num(p) and c >= p:  # c < p is a counter reset: unknown, not negative
                entry[k] = c - p
                entry[k + "_per_second"] = _round((c - p) / interval)
            else:
                entry[k] = entry[k + "_per_second"] = UNAVAILABLE
                unreadable += 1
        net.append(entry)

    prev_disk = {i["mount"]: i for i in previous["disks"]["items"]}
    disks = []
    for cur in current["disks"]["items"]:
        old = prev_disk.get(cur["mount"])
        if old is None:
            continue
        c, p = cur["used_bytes"], old["used_bytes"]
        d: Any = c - p if _num(c) and _num(p) else UNAVAILABLE
        unreadable += d == UNAVAILABLE
        disks.append({"mount": cur["mount"], "used_bytes": d})

    prev_ct = {i["name"]: i for i in previous["containers"]["items"]}
    containers = []
    for cur in current["containers"]["items"]:
        old = prev_ct.get(cur["name"])
        if old is None:
            continue
        c, p = cur["restart_count"], old["restart_count"]
        d = c - p if _num(c) and _num(p) and c >= p else UNAVAILABLE
        unreadable += d == UNAVAILABLE
        containers.append({"name": cur["name"], "restart_count": d})

    out: dict = {
        "state": "partial" if unreadable else "available",
        "previous_observed_at": previous["observed_at"],
        "interval_seconds": interval,
        "memory_used_bytes": mem_delta,
        "network": net,
        "disks": disks,
        "containers": containers,
    }
    if unreadable:
        out["reason"] = "some_values_unreadable"
    return out


def load_previous(path: str) -> tuple:
    """(document|None, reason|None). Bounded read; the parsed document is only
    used for arithmetic and is never copied into the output."""
    try:
        size = os.path.getsize(path)
    except OSError:
        return None, "previous_unreadable"
    if size > MAX_PREVIOUS_BYTES:
        return None, "previous_too_large"
    text = _read_text(path, MAX_PREVIOUS_BYTES + 1)
    if text is None:
        return None, "previous_unreadable"
    try:
        return json.loads(text), None
    except ValueError:
        return None, "previous_invalid"


def _schema_validator() -> Callable[[Any], list]:
    from jobs import schema as schema_mod  # noqa: E402

    from pathlib import Path

    path = Path(_HEALTH_DIR).parents[3] / "contracts" / "control-center" / "v1" / "health-resources.snapshot.schema.json"
    schema = schema_mod.load_json(path)
    return lambda doc: schema_mod.validate(doc, schema)


# ---------------------------------------------------------------- collect
def collect(
    proc: str = "/proc",
    environ: Optional[dict] = None,
    omes_root: Optional[str] = None,
    runner: Optional[Callable] = None,
    statvfs: Callable[[str], Any] = os.statvfs,
    sleep: Callable[[float], None] = time.sleep,
    now: Optional[datetime.datetime] = None,
    previous: Any = None,
    previous_reason: Optional[str] = None,
    validate: Optional[Callable[[Any], list]] = None,
) -> dict:
    environ = os.environ if environ is None else environ
    omes_root = omes_root or os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(_HEALTH_DIR))))
    runner = runner or _run
    now = now or _now_dt()
    host = collect_host(proc, environ, omes_root)
    doc: dict = {
        "schema_version": SCHEMA_VERSION,
        "kind": KIND,
        "observed_at": _iso(now),
        "collection": "complete",
        "host": host,
        "cpu": collect_cpu(proc, sleep),
        "memory": collect_memory(proc),
        "disks": collect_disks(proc, statvfs),
        "network": collect_network(proc),
        "containers": collect_containers(runner, now),
        "managed_services": collect_managed_services(runner, host["uptime_seconds"]),
    }
    sections = ("cpu", "memory", "disks", "network", "containers", "managed_services")
    states = [doc[s]["state"] for s in sections]
    core = [doc["cpu"]["state"], doc["memory"]["state"]]
    if all(s == "unavailable" for s in core):
        doc["collection"] = "unavailable"
    elif any(s != "available" for s in states):
        doc["collection"] = "partial"
    if validate is None:
        validate = _schema_validator()
    if previous is None and previous_reason:
        doc["delta"] = {"state": "unavailable", "reason": previous_reason}
    else:
        doc["delta"] = compute_delta(doc, previous, validate)
    doc["reason_codes"] = sorted(
        {f"{s}_{doc[s]['reason']}" for s in sections if doc[s].get("reason")}
        | ({"delta_" + doc["delta"]["reason"]} if doc["delta"].get("reason") else set())
    )[:64]
    return doc


def render_human(doc: dict) -> str:
    def v(x: Any, unit: str = "") -> str:
        return UNAVAILABLE if x == UNAVAILABLE else f"{x}{unit}"

    cpu, mem = doc["cpu"], doc["memory"]
    lines = [
        f"[omes] health resources: collection={doc['collection']} observed_at={doc['observed_at']} "
        f"alias={v(doc['host']['alias'])} omes={v(doc['host']['omes_version'])}",
        f"[omes]   cpu     {cpu['state']} cores={v(cpu['cores'])} util={v(cpu['utilisation_percent'], '%')} "
        f"load={v(cpu['load_average']['1m'])}/{v(cpu['load_average']['5m'])}/{v(cpu['load_average']['15m'])}",
        f"[omes]   memory  {mem['state']} used={v(mem['memory']['used_bytes'])} available={v(mem['memory']['available_bytes'])} "
        f"total={v(mem['memory']['total_bytes'])} swap_used={v(mem['swap']['used_bytes'])} swap_total={v(mem['swap']['total_bytes'])} (bytes)",
        f"[omes]   disks   {doc['disks']['state']} mounts={len(doc['disks']['items'])}",
    ]
    for d in doc["disks"]["items"]:
        lines.append(f"[omes]     {d['mount']} {d['fstype']} used={v(d['used_percent'], '%')} inodes_free={v(d['inodes_free'])}")
    lines.append(f"[omes]   network {doc['network']['state']} interfaces={len(doc['network']['items'])} (cumulative counters)")
    lines.append(f"[omes]   containers {doc['containers']['state']} running={len(doc['containers']['items'])}"
                 + (f" reason={doc['containers']['reason']}" if doc["containers"].get("reason") else ""))
    for c in doc["containers"]["items"]:
        lines.append(f"[omes]     {c['name']} cpu={v(c['cpu_percent'], '%')} mem={v(c['memory_bytes'])} restarts={v(c['restart_count'])} uptime_s={v(c['uptime_seconds'])}")
    lines.append(f"[omes]   managed_services {doc['managed_services']['state']} units={len(doc['managed_services']['items'])}")
    lines.append(f"[omes]   delta   {doc['delta']['state']}" + (f" reason={doc['delta']['reason']}" if doc["delta"].get("reason") else ""))
    return "\n".join(lines)


def main(argv: Optional[list] = None) -> int:
    parser = argparse.ArgumentParser(prog="health-resources")
    parser.add_argument("--json", action="store_true")
    parser.add_argument("--previous", default=None)
    args = parser.parse_args(argv)
    previous, reason = (None, None)
    if args.previous:
        previous, reason = load_previous(args.previous)
    doc = collect(previous=previous, previous_reason=reason)
    errors = _schema_validator()(doc)
    if errors:  # a producer bug must never reach a consumer as if it were evidence
        print("health resources: internal error, snapshot failed its own schema: " + "; ".join(errors[:5]), file=sys.stderr)
        return 1
    print(json.dumps(doc) if args.json else render_human(doc))
    return EXIT_OK if doc["collection"] != "unavailable" else EXIT_UNAVAILABLE


if __name__ == "__main__":
    sys.exit(main())
