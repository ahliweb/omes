"""lib/omes/py/agent/cleanup.py - orphan container cleanup and temporary
workspace retention for agent workloads OMES itself created (issue #276,
docs/agent-deployment.md section 9.8).

Two read/write halves share one classifier:

- `check()` is strictly read-only: fixed-argv, timeout-bounded `docker ps` and
  `docker inspect` plus filesystem `lstat`/`scandir`. It reports what would be
  removed and why, and what was seen but is NOT OMES-owned.
- `apply()` is opt-in, re-proves ownership of every target immediately before
  touching it, records audit evidence, and verifies each removal afterwards.

OWNERSHIP IS PROVEN, NEVER INFERRED. Nothing is a candidate unless it carries
OMES's own marker, and a missing or ambiguous marker means "not ours":

- Container: the engine reports the label `com.ahliweb.omes.managed=true`, the
  label `com.ahliweb.omes.instance` equal to this installation's identifier
  (`compose.instance_id()`, a digest of its state directory), a known
  `com.ahliweb.omes.component`, and a `com.ahliweb.omes.project` equal to the
  Docker Compose project label the engine itself recorded. A container labelled
  by another installation is `CONTAINER_FOREIGN_INSTANCE`; any other mismatch
  is `CONTAINER_OWNERSHIP_UNPROVEN`. Neither is ever removed. Containers
  created before the labels existed carry none and are therefore never touched
  (re-apply the agent to label them).
- Workspace: a real (non-symlink) directory owned by the invoking user,
  directly under `<state>/agents/<agent>/workspaces/<id>/` (the id is the
  directory name), containing a regular, same-owner `.omes-workspace.json`
  marker whose schema, agent, id and instance all match. Anything else under a
  `workspaces/` directory is `WORKSPACE_OWNERSHIP_UNPROVEN` and left alone.

ORPHAN means: owned (as above) but not in the set of containers the *current,
valid* agent manifests declare. If any manifest cannot be read or validated the
declared set is incomplete and the whole report is `unknown`; `apply` refuses.

RETENTION (the most conservative defaults; override with an explicit flag):
a 30 day window (`DEFAULT_RETENTION_DAYS`, minimum 1 day) applies to both.
An orphan container is removable only when it is stopped and has been stopped
(or, if it never ran, has existed) for longer than the window; a running orphan
is reported and removed only with `include_running` (stop, then remove), and
only after the same window measured from its creation. A workspace is expired
when the newest of its marker `createdAt` and the newest file modification time
inside it is older than the window; `hold: true` in the marker exempts it.

WHAT IS NEVER DONE: no signal is sent to any host process (container stop and
removal go through `docker stop` / `docker rm` against a verified full
container id only); no `-f`, no `-v`, no volume, network, image, bind-mounted
host path, HERMES_HOME, backup or compose backup is removed; no `sudo`.

SECURE DELETION - what is and is not guaranteed. Removing a workspace unlinks
its files and directories. It does NOT overwrite data blocks, so contents may
remain recoverable from the device, from journal or copy-on-write filesystem
metadata, from snapshots, from backups taken earlier, and on SSDs from
wear-levelled cells. Removing a container deletes its writable layer through
the engine, with the same limits. Data that must not survive needs encryption
at rest and key destruction, which OMES does not provide here. This module
guarantees only that the verified path or container no longer exists
afterwards.

Threat model: the invoking user's own account. A process running as that same
user could race a swap of a path between verification and removal; this is not
a defence against that and does not claim to be. Authority: OMES/OS for host
and container lifecycle hygiene; agent sessions, memory and worktrees are
Hermes-owned and never inspected here. Stdlib only (ADR-0012).
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import stat
import time
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

from . import compose as compose_mod
from . import compose_preflight
from . import paths

Runner = Callable[[List[str], float], Tuple[int, str, str]]

OPERATION_CHECK = "agent.cleanup.check"
OPERATION_APPLY = "agent.cleanup.apply"

DEFAULT_RETENTION_DAYS = 30
MIN_RETENTION_DAYS = 1
MAX_RETENTION_DAYS = 3650
DAY_SECONDS = 86400

WORKSPACES_DIRNAME = "workspaces"
MARKER_NAME = ".omes-workspace.json"
MARKER_SCHEMA = "omes.agent-workspace/v1"
MARKER_MAX_BYTES = 4096
MAX_WORKSPACE_ENTRIES = 50000
MAX_CONTAINERS = 200
STOP_TIMEOUT_SECONDS = 30

WORKSPACE_ID_RE = re.compile(r"^[a-z0-9][a-z0-9._-]{0,63}$")
AGENT_DIR_RE = re.compile(r"^[a-z0-9][a-z0-9._-]{0,63}$")
CONTAINER_ID_RE = re.compile(r"^[0-9a-f]{64}$")
CORRELATION_ID_RE = re.compile(r"^[A-Za-z0-9_.:-]{1,128}$")
_TS_RE = re.compile(r"^(\d{4})-(\d{2})-(\d{2})T(\d{2}):(\d{2}):(\d{2})(?:\.\d+)?(Z|[+-]\d{2}:\d{2})$")

# Stable codes: part of the `--json` contract; add, never rename.
CODES = (
    "CONTAINER_REMOVABLE",
    "CONTAINER_RETAINED_WITHIN_WINDOW",
    "CONTAINER_RUNNING_REQUIRES_FLAG",
    "CONTAINER_AGE_UNKNOWN",
    "CONTAINER_STATE_UNKNOWN",
    "CONTAINER_AGENT_STATE_PRESENT",
    "CONTAINER_FOREIGN_INSTANCE",
    "CONTAINER_OWNERSHIP_UNPROVEN",
    "WORKSPACE_EXPIRED",
    "WORKSPACE_HELD",
    "WORKSPACE_TREE_UNSAFE",
    "WORKSPACE_TREE_TOO_LARGE",
    "WORKSPACE_OWNERSHIP_UNPROVEN",
)
ORPHAN_REASONS = ("ORPHAN_AGENT_ABSENT", "ORPHAN_SERVICE_NOT_DECLARED")
OUTCOMES = ("removed", "already_absent", "skipped_changed", "failed", "verify_failed")

AUDIT_GENESIS = "0" * 64


def empty_declared() -> Dict[str, Any]:
    """`containers`: container names the valid manifests declare; `agents`:
    names with a valid manifest; `unmatchedStateAgents`: names that still have
    an OMES state directory but no manifest (an agent that was not removed
    properly, or a manifest directory that is not the one it was applied
    from); `errors`: why the declared set is incomplete."""
    return {"containers": set(), "agents": set(), "unmatchedStateAgents": set(), "errors": []}


def validate_retention_days(value: Any) -> Optional[str]:
    """Returns why `value` is not an acceptable retention window, or None."""
    if isinstance(value, bool) or not isinstance(value, int):
        return "retention days must be an integer"
    if value < MIN_RETENTION_DAYS or value > MAX_RETENTION_DAYS:
        return f"retention days must be between {MIN_RETENTION_DAYS} and {MAX_RETENTION_DAYS}"
    return None


def _parse_ts(value: Any) -> Optional[float]:
    """RFC 3339 (Docker's `Created` / `FinishedAt`) to epoch seconds, or None
    when unparseable or the zero time Docker reports for "never"."""
    if not isinstance(value, str):
        return None
    match = _TS_RE.match(value)
    if not match:
        return None
    year, month, day, hour, minute, second, zone = match.groups()
    if int(year) < 1970:
        return None
    try:
        stamp = datetime(int(year), int(month), int(day), int(hour), int(minute), int(second), tzinfo=timezone.utc)
    except ValueError:
        return None
    if zone != "Z":
        offset = timedelta(hours=int(zone[1:3]), minutes=int(zone[4:6]))
        stamp = stamp - offset if zone[0] == "+" else stamp + offset
    return stamp.timestamp()


def _iso(epoch: float) -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(epoch))


def _no_such(err: str, out: str) -> bool:
    return "no such" in f"{err} {out}".lower()


def _digest(items: List[Dict[str, Any]], retention_days: int, include_running: bool) -> str:
    targets = sorted(
        (str(i["kind"]), str(i.get("id") or i.get("path")), str(i.get("action"))) for i in items if i.get("removable")
    )
    payload = json.dumps({"targets": targets, "retentionDays": retention_days, "includeRunning": include_running}, sort_keys=True)
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


# --------------------------------------------------------------------
# Containers
# --------------------------------------------------------------------

def _discover_containers(run: Runner, timeout: float) -> Tuple[Optional[List[Dict[str, Any]]], Optional[str]]:
    """The inspect objects of every container the engine says carries the OMES
    managed label, or (None, reason). The label filter only narrows the list;
    ownership is re-proven from each inspected object by `classify_container`."""
    rc, out, err = run(
        ["docker", "ps", "-a", "--no-trunc", "--filter", f"label={compose_mod.LABEL_MANAGED}=true", "--format", "{{.ID}}"], timeout
    )
    if rc != 0:
        return None, f"docker ps failed: {_short(err or out or 'exit ' + str(rc))}"
    ids: List[str] = []
    for line in out.splitlines():
        line = line.strip()
        if not line:
            continue
        if not CONTAINER_ID_RE.match(line):
            return None, "docker ps returned an unexpected container id"
        ids.append(line)
    ids = sorted(set(ids))
    if len(ids) > MAX_CONTAINERS:
        return None, f"more than {MAX_CONTAINERS} labelled containers; refusing to classify them"
    if not ids:
        return [], None
    rc, out, err = run(["docker", "inspect", "--type", "container", *ids], timeout)
    if rc != 0:
        return None, f"docker inspect failed: {_short(err or out or 'exit ' + str(rc))}"
    try:
        data = json.loads(out)
    except (json.JSONDecodeError, ValueError):
        return None, "docker inspect did not return JSON"
    if not isinstance(data, list) or not all(isinstance(d, dict) for d in data):
        return None, "docker inspect did not return a list of container objects"
    if sorted(str(d.get("Id")) for d in data) != ids:
        return None, "docker inspect returned a different set of containers than docker ps listed"
    return data, None


def _short(text: str, limit: int = 160) -> str:
    text = " ".join(str(text).split())
    return text if len(text) <= limit else text[: limit - 3] + "..."


def classify_container(
    info: Dict[str, Any],
    *,
    declared: Dict[str, Any],
    instance: str,
    retention_days: int,
    include_running: bool,
    now: float,
) -> Tuple[str, Optional[Dict[str, Any]]]:
    """Classifies one inspected container. Returns (bucket, item) where bucket
    is `declared` (item None), `orphan` (item has `removable` set), or
    `not_owned` (item says why it is left alone)."""
    cid = info.get("Id")
    name = str(info.get("Name") or "").lstrip("/")
    config = info.get("Config")
    labels = config.get("Labels") if isinstance(config, dict) else None
    base: Dict[str, Any] = {"kind": "container", "id": cid if isinstance(cid, str) else None, "name": name, "removable": False, "action": None}

    def not_owned(code: str, why: str) -> Tuple[str, Dict[str, Any]]:
        return "not_owned", dict(base, code=code, reason=why)

    if not isinstance(cid, str) or not CONTAINER_ID_RE.match(cid) or not name or not isinstance(labels, dict):
        return not_owned("CONTAINER_OWNERSHIP_UNPROVEN", "container id, name or labels are not readable")
    if labels.get(compose_mod.LABEL_MANAGED) != "true":
        return not_owned("CONTAINER_OWNERSHIP_UNPROVEN", "managed label is not 'true'")
    if labels.get(compose_mod.LABEL_INSTANCE) != instance:
        return not_owned("CONTAINER_FOREIGN_INSTANCE", "labelled by a different OMES installation")
    component = labels.get(compose_mod.LABEL_COMPONENT)
    project = labels.get(compose_mod.LABEL_PROJECT)
    if component not in compose_mod.COMPONENTS or not isinstance(project, str) or not project:
        return not_owned("CONTAINER_OWNERSHIP_UNPROVEN", "component or project label missing or unknown")
    if labels.get("com.docker.compose.project") != project:
        return not_owned("CONTAINER_OWNERSHIP_UNPROVEN", "project label does not match the compose project the engine recorded")

    base.update({"project": project, "component": component, "agent": labels.get(compose_mod.LABEL_AGENT)})
    if name in declared["containers"]:
        return "declared", None

    agent = labels.get(compose_mod.LABEL_AGENT)
    base["orphanReason"] = "ORPHAN_AGENT_ABSENT" if agent and agent not in declared["agents"] else "ORPHAN_SERVICE_NOT_DECLARED"

    # An agent that still has an OMES state directory but no manifest is not
    # provably gone (`omes agent remove` deletes that directory). A container
    # of such an agent, or a shared container while any such agent exists, is
    # kept: the declared set cannot be trusted to be complete for it.
    unmatched = declared.get("unmatchedStateAgents", set())
    if (agent and agent in unmatched) or (not agent and unmatched):
        return "orphan", dict(
            base, code="CONTAINER_AGENT_STATE_PRESENT",
            reason="its agent still has an OMES state directory but no manifest; restore the manifest or run 'omes agent remove'",
        )

    state = info.get("State")
    status = state.get("Status") if isinstance(state, dict) else None
    running_flag = state.get("Running") if isinstance(state, dict) else None
    if not isinstance(status, str) or not isinstance(running_flag, bool):
        return "orphan", dict(base, code="CONTAINER_STATE_UNKNOWN", state=None, reason="container state is not readable")
    running = running_flag or status in ("running", "paused", "restarting", "removing")
    base["state"] = status

    created = _parse_ts(info.get("Created"))
    # A running container's age is measured from creation; a stopped one's from
    # when it stopped (its creation if it never ran).
    finished = None if running else _parse_ts(state.get("FinishedAt"))
    reference = finished if finished is not None else created
    if reference is None:
        return "orphan", dict(base, code="CONTAINER_AGE_UNKNOWN", reason="creation and stop times are not readable")
    age = max(0.0, now - reference)
    base["ageSeconds"] = int(age)
    window = retention_days * DAY_SECONDS
    if age < window:
        return "orphan", dict(
            base, code="CONTAINER_RETAINED_WITHIN_WINDOW", eligibleAt=_iso(reference + window),
            reason=f"orphan, but inside the {retention_days} day retention window",
        )
    if running and not include_running:
        return "orphan", dict(base, code="CONTAINER_RUNNING_REQUIRES_FLAG", reason="orphan but still running; pass --include-running to stop and remove it")
    return "orphan", dict(
        base, code="CONTAINER_REMOVABLE", removable=True, action="stop_and_remove" if running else "remove",
        reason="orphan past the retention window",
    )


# --------------------------------------------------------------------
# Workspaces
# --------------------------------------------------------------------

def workspaces_root(agent: str) -> Path:
    return paths.agent_state_dir(agent) / WORKSPACES_DIRNAME


def write_marker(agent: str, workspace_id: str, *, now: Optional[float] = None, hold: bool = False) -> Path:
    """Creates `<state>/agents/<agent>/workspaces/<id>/` (0700, must not exist)
    with its OMES ownership marker (0600, written atomically) and returns the
    directory. This is the only sanctioned way to create an OMES-owned
    workspace; nothing in `omes agent apply` calls it yet (Not implemented yet,
    tracked in #276), so today OMES creates no temporary workspaces."""
    if not AGENT_DIR_RE.match(agent) or not WORKSPACE_ID_RE.match(workspace_id):
        raise ValueError("invalid agent name or workspace id")
    root = workspaces_root(agent)
    root.mkdir(parents=True, exist_ok=True)
    directory = root / workspace_id
    directory.mkdir(mode=0o700)
    marker = {
        "schema": MARKER_SCHEMA,
        "agent": agent,
        "id": workspace_id,
        "instance": compose_mod.instance_id(),
        "createdAt": _iso(now if now is not None else time.time()),
        "hold": bool(hold),
    }
    tmp = directory / (MARKER_NAME + ".tmp")
    fd = os.open(str(tmp), os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as fh:
        json.dump(marker, fh, sort_keys=True)
        fh.write("\n")
    os.replace(tmp, directory / MARKER_NAME)
    return directory


def _read_marker(directory: Path, agent: str, workspace_id: str, instance: str) -> Tuple[Optional[Dict[str, Any]], str]:
    marker_path = directory / MARKER_NAME
    try:
        info = os.lstat(marker_path)
    except OSError:
        return None, "no ownership marker"
    if not stat.S_ISREG(info.st_mode) or info.st_uid != os.geteuid():
        return None, "marker is not a regular file owned by the invoking user"
    if info.st_size > MARKER_MAX_BYTES:
        return None, "marker is too large"
    try:
        with open(marker_path, "r", encoding="utf-8") as fh:
            data = json.load(fh)
    except (OSError, ValueError):
        return None, "marker is not readable JSON"
    if not isinstance(data, dict) or data.get("schema") != MARKER_SCHEMA:
        return None, "marker schema is not recognised"
    if data.get("agent") != agent or data.get("id") != workspace_id:
        return None, "marker agent or id does not match the path"
    if data.get("instance") != instance:
        return None, "marker belongs to a different OMES installation"
    if _parse_ts(data.get("createdAt")) is None:
        return None, "marker createdAt is not a valid timestamp"
    if "hold" in data and not isinstance(data["hold"], bool):
        return None, "marker hold is not a boolean"
    return data, ""


def _tree_stats(directory: Path, root_dev: int) -> Tuple[Optional[float], int, int, str]:
    """(newest mtime, entry count, total bytes, problem). `problem` is
    "unsafe" for a symlink-free tree that crosses a filesystem or mount point,
    "too_large" past MAX_WORKSPACE_ENTRIES, else "". Symlinks are counted, never
    followed."""
    newest = 0.0
    count = 0
    total = 0
    stack = [directory]
    while stack:
        current = stack.pop()
        try:
            with os.scandir(current) as it:
                entries = list(it)
        except OSError:
            return None, count, total, "unsafe"
        for entry in entries:
            count += 1
            if count > MAX_WORKSPACE_ENTRIES:
                return None, count, total, "too_large"
            try:
                st = entry.stat(follow_symlinks=False)
            except OSError:
                return None, count, total, "unsafe"
            newest = max(newest, st.st_mtime)
            total += st.st_size if stat.S_ISREG(st.st_mode) else 0
            if stat.S_ISDIR(st.st_mode):
                if st.st_dev != root_dev or os.path.ismount(entry.path):
                    return None, count, total, "unsafe"
                stack.append(Path(entry.path))
    return newest, count, total, ""


def classify_workspace(
    path: Path, agent: str, *, declared: Dict[str, Any], instance: str, retention_days: int, now: float
) -> Tuple[str, Optional[Dict[str, Any]]]:
    """Returns (bucket, item): `not_owned`, `retained` (item None), or
    `orphan` (item says expired/held/unsafe)."""
    base: Dict[str, Any] = {"kind": "workspace", "path": str(path), "agent": agent, "id": path.name, "removable": False, "action": None}

    def not_owned(why: str) -> Tuple[str, Dict[str, Any]]:
        return "not_owned", dict(base, code="WORKSPACE_OWNERSHIP_UNPROVEN", reason=why)

    try:
        info = os.lstat(path)
    except OSError:
        return not_owned("not readable")
    if not stat.S_ISDIR(info.st_mode):
        return not_owned("not a real directory (symlink or file)")
    if info.st_uid != os.geteuid():
        return not_owned("not owned by the invoking user")
    if not WORKSPACE_ID_RE.match(path.name):
        return not_owned("directory name is not a valid workspace id")
    marker, why = _read_marker(path, agent, path.name, instance)
    if marker is None:
        return not_owned(why)

    created = _parse_ts(marker["createdAt"]) or 0.0
    base["agentDeclared"] = agent in declared["agents"]
    newest, entries, size, problem = _tree_stats(path, info.st_dev)
    base["entries"] = entries
    base["bytes"] = size
    if problem == "unsafe":
        return "orphan", dict(base, code="WORKSPACE_TREE_UNSAFE", reason="the tree crosses a filesystem or mount point or is unreadable; it is not removed")
    if problem == "too_large":
        return "orphan", dict(base, code="WORKSPACE_TREE_TOO_LARGE", reason=f"more than {MAX_WORKSPACE_ENTRIES} entries; activity cannot be established")
    last_activity = max(created, newest or 0.0, info.st_mtime)
    age = max(0.0, now - last_activity)
    base["ageSeconds"] = int(age)
    if age < retention_days * DAY_SECONDS:
        return "retained", None
    if marker.get("hold") is True:
        return "orphan", dict(base, code="WORKSPACE_HELD", reason="marker hold is set; exempt from retention")
    return "orphan", dict(base, code="WORKSPACE_EXPIRED", removable=True, action="remove_tree", reason="past the retention window")


def _scan_workspaces(
    declared: Dict[str, Any], instance: str, retention_days: int, now: float
) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]], int, int, List[str]]:
    items: List[Dict[str, Any]] = []
    not_owned: List[Dict[str, Any]] = []
    errors: List[str] = []
    scanned = 0
    retained = 0
    root = paths.agents_state_dir()
    try:
        root_info = os.lstat(root)
    except FileNotFoundError:
        return items, not_owned, scanned, retained, errors
    except OSError as exc:
        return items, not_owned, scanned, retained, [f"agents state directory is not readable: {exc.strerror}"]
    if not stat.S_ISDIR(root_info.st_mode):
        return items, not_owned, scanned, retained, ["agents state path is not a real directory"]
    try:
        agent_dirs = sorted(p for p in root.iterdir() if AGENT_DIR_RE.match(p.name))
    except OSError as exc:
        return items, not_owned, scanned, retained, [f"agents state directory is not readable: {exc.strerror}"]
    for agent_dir in agent_dirs:
        try:
            agent_info = os.lstat(agent_dir)
        except OSError:
            continue
        if not stat.S_ISDIR(agent_info.st_mode):
            continue
        ws_root = agent_dir / WORKSPACES_DIRNAME
        try:
            ws_info = os.lstat(ws_root)
        except FileNotFoundError:
            continue
        except OSError as exc:
            errors.append(f"{ws_root}: not readable: {exc.strerror}")
            continue
        if not stat.S_ISDIR(ws_info.st_mode):
            not_owned.append({
                "kind": "workspace", "path": str(ws_root), "agent": agent_dir.name, "id": None, "removable": False, "action": None,
                "code": "WORKSPACE_OWNERSHIP_UNPROVEN", "reason": "workspaces path is not a real directory",
            })
            continue
        try:
            children = sorted(ws_root.iterdir())
        except OSError as exc:
            errors.append(f"{ws_root}: not readable: {exc.strerror}")
            continue
        for child in children:
            scanned += 1
            bucket, item = classify_workspace(child, agent_dir.name, declared=declared, instance=instance, retention_days=retention_days, now=now)
            if bucket == "not_owned":
                not_owned.append(item or {})
            elif bucket == "retained":
                retained += 1
            elif item is not None:
                items.append(item)
    return items, not_owned, scanned, retained, errors


# --------------------------------------------------------------------
# check
# --------------------------------------------------------------------

def check(
    declared: Dict[str, Any],
    *,
    retention_days: int = DEFAULT_RETENTION_DAYS,
    include_running: bool = False,
    docker_available: bool = True,
    runner: Optional[Runner] = None,
    timeout: float = 10.0,
    now: Optional[float] = None,
) -> Dict[str, Any]:
    """Read-only report of OMES-owned orphans and expired workspaces.

    `declared` is {"containers": set of container names the valid manifests
    declare, "agents": set of declared agent names, "errors": [str]}. Any entry
    in `errors` makes the report `unknown`."""
    problem = validate_retention_days(retention_days)
    if problem:
        raise ValueError(problem)
    run: Runner = runner or compose_preflight._run
    stamp = time.time() if now is None else now
    instance = compose_mod.instance_id()
    errors: List[str] = list(declared.get("errors", []))

    report: Dict[str, Any] = {
        "operation": OPERATION_CHECK,
        "readOnly": True,
        "status": "unknown",
        "policy": {
            "retentionDays": retention_days,
            "includeRunning": bool(include_running),
            "instance": instance,
            "ownership": "container: OMES labels + matching instance + compose project label; workspace: marker file under <state>/agents/<agent>/workspaces/<id>",
        },
        "containers": {"status": "unknown", "reason": None, "inspected": 0, "declared": 0},
        "workspaces": {"status": "unknown", "reason": None, "scanned": 0, "retained": 0},
        "items": [],
        "notOwned": [],
        "removable": 0,
        "errors": errors,
        "planDigest": None,
    }
    items: List[Dict[str, Any]] = []
    not_owned: List[Dict[str, Any]] = []

    # containers
    if declared.get("errors"):
        report["containers"]["reason"] = "the declared set is incomplete (an agent manifest could not be read or validated)"
    elif not docker_available:
        report["containers"].update(status="not_applicable", reason="docker is not installed; no OMES container can exist on this host")
    else:
        infos, why = _discover_containers(run, timeout)
        if infos is None:
            report["containers"]["reason"] = why
            errors.append(f"containers: {why}")
        else:
            report["containers"]["status"] = "ok"
            report["containers"]["inspected"] = len(infos)
            declared_count = 0
            for info in infos:
                bucket, item = classify_container(
                    info, declared=declared, instance=instance, retention_days=retention_days, include_running=include_running, now=stamp
                )
                if bucket == "declared":
                    declared_count += 1
                elif item is not None:
                    (not_owned if bucket == "not_owned" else items).append(item)
            report["containers"]["declared"] = declared_count

    # workspaces
    ws_items, ws_not_owned, scanned, retained, ws_errors = _scan_workspaces(declared, instance, retention_days, stamp)
    items.extend(ws_items)
    not_owned.extend(ws_not_owned)
    errors.extend(ws_errors)
    report["workspaces"].update(
        status="unknown" if ws_errors else "ok",
        reason="; ".join(ws_errors) or None,
        scanned=scanned,
        retained=retained,
    )

    report["items"] = items
    report["notOwned"] = not_owned
    report["removable"] = sum(1 for i in items if i.get("removable"))
    report["planDigest"] = _digest(items, retention_days, include_running)
    if errors or report["containers"]["status"] == "unknown" or report["workspaces"]["status"] == "unknown":
        report["status"] = "unknown"
    elif items:
        report["status"] = "findings"
    else:
        report["status"] = "ok"
    return report


# --------------------------------------------------------------------
# audit
# --------------------------------------------------------------------

def audit_log_path() -> Path:
    return paths.state_dir() / "audit" / "agent-cleanup.jsonl"


def _audit_last_hash(path: Path) -> str:
    last = AUDIT_GENESIS
    if not path.is_file():
        return last
    with path.open("r", encoding="utf-8") as fh:
        for line in fh:
            line = line.strip()
            if not line:
                continue
            try:
                last = json.loads(line).get("line_hash", last)
            except ValueError:
                continue
    return last


def audit_append(path: Path, *, correlation_id: str, event: str, detail: Dict[str, Any], to_state: Optional[str] = None) -> Dict[str, Any]:
    """Appends one hash-chained JSON line (the same record shape as the jobs,
    content and Coolify audit logs: ts, actor, job_id, event, from, to, detail,
    prev_hash, line_hash). `job_id` carries the correlation id. Details carry
    identifiers, codes and counts only; never command output."""
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        os.chmod(path.parent, 0o700)
    except OSError:
        pass
    entry: Dict[str, Any] = {
        "ts": _iso(time.time()),
        "actor": "omes-agent-cleanup",
        "job_id": correlation_id,
        "event": event,
        "from": None,
        "to": to_state,
        "detail": detail,
    }
    prev = _audit_last_hash(path)
    entry["prev_hash"] = prev
    entry["line_hash"] = hashlib.sha256((json.dumps(entry, sort_keys=True) + prev).encode("utf-8")).hexdigest()
    fd = os.open(str(path), os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o600)
    with os.fdopen(fd, "a", encoding="utf-8") as fh:
        fh.write(json.dumps(entry, sort_keys=True) + "\n")
    return entry


# --------------------------------------------------------------------
# apply
# --------------------------------------------------------------------

def new_correlation_id() -> str:
    return f"cleanup-{uuid.uuid4().hex}"


def _remove_tree(directory: Path) -> Optional[str]:
    """Unlinks everything under `directory` and then the directory, without
    following symlinks and without crossing a filesystem boundary. The
    ownership marker is removed last so a partial failure leaves a workspace
    that is still provably OMES-owned and can be retried. Returns an error
    code or None."""
    try:
        root_dev = os.lstat(directory).st_dev
    except OSError:
        return "stat_failed"

    def clear(current: Path, top: bool) -> Optional[str]:
        try:
            with os.scandir(current) as it:
                entries = sorted(it, key=lambda e: e.name)
        except OSError:
            return "scandir_failed"
        for entry in entries:
            if top and entry.name == MARKER_NAME:
                continue
            try:
                st = entry.stat(follow_symlinks=False)
            except OSError:
                return "stat_failed"
            try:
                if stat.S_ISDIR(st.st_mode):
                    if st.st_dev != root_dev or os.path.ismount(entry.path):
                        return "crosses_filesystem"
                    failure = clear(Path(entry.path), False)
                    if failure:
                        return failure
                    os.rmdir(entry.path)
                else:
                    os.unlink(entry.path)
            except OSError:
                return "unlink_failed"
        return None

    failure = clear(directory, True)
    if failure:
        return failure
    try:
        os.unlink(directory / MARKER_NAME)
        os.rmdir(directory)
    except OSError:
        return "unlink_failed"
    return None


def _result(item: Dict[str, Any], outcome: str, verified: bool, retry: str, detail: str = "") -> Dict[str, Any]:
    out = {
        "kind": item["kind"],
        "id": item.get("id"),
        "name": item.get("name"),
        "path": item.get("path"),
        "action": item.get("action"),
        "code": item.get("code"),
        "outcome": outcome,
        "verified": verified,
        "retry": retry,
    }
    if detail:
        out["detail"] = detail
    return out


def _act_container(
    item: Dict[str, Any], declared: Dict[str, Any], *, instance: str, retention_days: int, include_running: bool,
    run: Runner, timeout: float, now: float,
) -> Dict[str, Any]:
    cid = item["id"]
    rc, out, err = run(["docker", "inspect", "--type", "container", cid], timeout)
    if rc != 0:
        if _no_such(err, out):
            return _result(item, "already_absent", True, "none")
        return _result(item, "skipped_changed", False, "retryable", "ownership could not be re-verified")
    try:
        data = json.loads(out)
    except (ValueError, json.JSONDecodeError):
        return _result(item, "skipped_changed", False, "retryable", "ownership could not be re-verified")
    if not isinstance(data, list) or len(data) != 1 or not isinstance(data[0], dict) or data[0].get("Id") != cid:
        return _result(item, "skipped_changed", False, "retryable", "ownership could not be re-verified")
    bucket, fresh = classify_container(
        data[0], declared=declared, instance=instance, retention_days=retention_days, include_running=include_running, now=now
    )
    if bucket != "orphan" or fresh is None or not fresh.get("removable") or fresh.get("action") != item.get("action"):
        return _result(item, "skipped_changed", False, "none", "no longer a removable OMES-owned orphan")

    if fresh["action"] == "stop_and_remove":
        rc, out, err = run(["docker", "stop", "--time", str(STOP_TIMEOUT_SECONDS), cid], STOP_TIMEOUT_SECONDS + 15.0)
        if rc != 0 and not _no_such(err, out):
            return _result(item, "failed", False, "retryable", f"docker stop failed (rc {rc})")
    rc, out, err = run(["docker", "rm", cid], timeout)
    if rc != 0 and not _no_such(err, out):
        return _result(item, "failed", False, "retryable", f"docker rm failed (rc {rc})")

    rc, out, err = run(["docker", "inspect", "--type", "container", cid], timeout)
    if rc != 0 and _no_such(err, out):
        return _result(item, "removed", True, "none")
    return _result(item, "verify_failed", False, "manual", "container still present or unreadable after removal")


def _act_workspace(
    item: Dict[str, Any], declared: Dict[str, Any], *, instance: str, retention_days: int, now: float
) -> Dict[str, Any]:
    path = Path(item["path"])
    agent = item["agent"]
    if not os.path.lexists(path):
        return _result(item, "already_absent", True, "none")
    expected = (paths.agents_state_dir() / agent / WORKSPACES_DIRNAME / path.name)
    # Every parent must be a real directory and the resolved path must be the
    # expected one, so a symlinked parent can never redirect the removal.
    chain = [paths.agents_state_dir(), paths.agents_state_dir() / agent, paths.agents_state_dir() / agent / WORKSPACES_DIRNAME]
    if path != expected or any(os.path.islink(p) or not os.path.isdir(p) for p in chain) or os.path.realpath(path) != os.path.realpath(expected):
        return _result(item, "skipped_changed", False, "none", "path is no longer the expected workspace location")
    bucket, fresh = classify_workspace(path, agent, declared=declared, instance=instance, retention_days=retention_days, now=now)
    if bucket != "orphan" or fresh is None or not fresh.get("removable"):
        return _result(item, "skipped_changed", False, "none", "no longer a removable OMES-owned workspace")
    failure = _remove_tree(path)
    if failure:
        return _result(item, "failed", False, "manual" if failure == "crosses_filesystem" else "retryable", f"removal stopped: {failure}")
    if os.path.lexists(path):
        return _result(item, "verify_failed", False, "manual", "path still exists after removal")
    return _result(item, "removed", True, "none")


def apply(
    report: Dict[str, Any],
    declared: Dict[str, Any],
    *,
    dry_run: bool = False,
    correlation_id: Optional[str] = None,
    runner: Optional[Runner] = None,
    timeout: float = 20.0,
    now: Optional[float] = None,
    audit_path: Optional[Path] = None,
) -> Dict[str, Any]:
    """Removes the removable items of a fresh `check()` report. Preconditions
    (confirmation, rootless-daemon preflight) belong to the caller; this
    function still refuses an `unknown` report, re-proves ownership of every
    target immediately before touching it, writes audit evidence before the
    first mutation (a failed audit write aborts), and verifies every removal.

    `planDigest` is the idempotency key: the same targets and policy give the
    same digest, and a repeat run finds nothing left to remove."""
    run: Runner = runner or compose_preflight._run
    stamp = time.time() if now is None else now
    cid = correlation_id or new_correlation_id()
    policy = report["policy"]
    retention_days = policy["retentionDays"]
    include_running = policy["includeRunning"]
    instance = policy["instance"]
    targets = [i for i in report["items"] if i.get("removable")]
    path = audit_path or audit_log_path()

    result: Dict[str, Any] = {
        "operation": OPERATION_APPLY,
        "correlationId": cid,
        "idempotencyKey": report["planDigest"],
        "dryRun": bool(dry_run),
        "status": "refused",
        "policy": policy,
        "targets": [{k: i.get(k) for k in ("kind", "id", "name", "path", "action", "code", "orphanReason")} for i in targets],
        "results": [],
        "audit": str(path),
        "reason": None,
    }
    if report["status"] == "unknown":
        result["reason"] = "the check is unknown (ownership or the declared set could not be established); nothing was changed"
        return result
    if not targets:
        result["status"] = "noop"
        return result
    if dry_run:
        result["status"] = "dry_run"
        return result

    try:
        audit_append(path, correlation_id=cid, event="cleanup.apply.started", to_state="running", detail={
            "operation": OPERATION_APPLY, "planDigest": report["planDigest"], "retentionDays": retention_days,
            "includeRunning": include_running, "instance": instance,
            "targets": [{"kind": t["kind"], "id": t.get("id"), "name": t.get("name"), "path": t.get("path"), "action": t["action"]} for t in targets],
        })
    except OSError as exc:
        result["reason"] = f"audit evidence could not be written ({exc.strerror}); nothing was changed"
        return result

    results: List[Dict[str, Any]] = []
    audit_failed = False
    for target in targets:
        if audit_failed:
            results.append(_result(target, "skipped_changed", False, "retryable", "skipped: audit log became unwritable"))
            continue
        if target["kind"] == "container":
            outcome = _act_container(
                target, declared, instance=instance, retention_days=retention_days, include_running=include_running,
                run=run, timeout=timeout, now=stamp,
            )
        else:
            outcome = _act_workspace(target, declared, instance=instance, retention_days=retention_days, now=stamp)
        results.append(outcome)
        try:
            audit_append(path, correlation_id=cid, event=f"cleanup.target.{outcome['outcome']}", detail={
                "kind": outcome["kind"], "id": outcome["id"], "name": outcome["name"], "path": outcome["path"],
                "action": outcome["action"], "code": outcome["code"], "verified": outcome["verified"], "retry": outcome["retry"],
            })
        except OSError:
            audit_failed = True

    counts: Dict[str, int] = {}
    for r in results:
        counts[r["outcome"]] = counts.get(r["outcome"], 0) + 1
    ok = all(r["outcome"] in ("removed", "already_absent") for r in results)
    result["results"] = results
    result["counts"] = counts
    result["status"] = "ok" if ok and not audit_failed else "partial"
    if audit_failed:
        result["reason"] = "the audit log became unwritable during the run; remaining targets were skipped"
    try:
        audit_append(path, correlation_id=cid, event="cleanup.apply.finished", to_state=result["status"], detail={"counts": counts})
    except OSError:
        result["status"] = "partial"
        result["reason"] = result["reason"] or "the final audit record could not be written"
    return result
