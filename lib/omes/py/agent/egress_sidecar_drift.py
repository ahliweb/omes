"""lib/omes/py/agent/egress_sidecar_drift.py - read-only declared-versus-running
drift check for the `egress: "allowlist"` proxy sidecar (issue #276).

`isolation_drift.check()` calls `compare()` here only when the declared plan
has `egress: "allowlist"`. The declaration comes from `compose.build_plan()`:
a digest-pinned proxy image, a hostname-only allowlist (rendered to a tinyproxy
config whose sha256 digests are stamped on the container as labels), the
sidecar attached to exactly the agent's internal network plus the dedicated
`<network>-egress` network, and a sidecar hardened like the agent (non-root,
`cap_drop: [ALL]`, read-only rootfs, `no-new-privileges`, no Docker socket, no
host network, no device, no mount other than its two config files).

The observed state is read with the same two fixed-argv, timeout-bounded,
read-only commands the agent check uses (never a shell string, never a
mutation, never `sudo`):

    docker inspect --type container <proxy container name>
    docker network inspect <project>_<network>-egress

Every mismatch is a finding with a stable `code` (listed in `CODES`) beside the
existing `field`/`declared`/`observed`/`severity`. A value that cannot be read
(a missing label, a missing or wrongly typed field, a failed command) is
`unverified`, never assumed to be the safe value, so the overall status can
never be `ok` on missing evidence.

What this does not prove (Not implemented yet, tracked in #276): the allowlist
is compared through the digest label recorded when the container was created,
not read back from the file inside the running container, so it detects a
manifest edited after the last apply and a container created from a different
configuration, not an in-place edit of the mounted file; and there is no
runtime egress probe.

Authority: OMES/infrastructure for OS-level isolation evidence only. Stdlib
only (ADR-0012).
"""
from __future__ import annotations

import json
from typing import Any, Callable, Dict, List, Optional, Tuple

from . import compose as compose_mod

Runner = Callable[[List[str], float], Tuple[int, str, str]]

SEVERITY_CRITICAL = "critical"
SEVERITY_HIGH = "high"
SEVERITY_MEDIUM = "medium"

# Stable reason codes. They are part of the `--json` contract: add, never
# rename.
CODES = (
    "SIDECAR_ABSENT",
    "SIDECAR_NOT_RUNNING",
    "SIDECAR_IMAGE_MISMATCH",
    "SIDECAR_ALLOWLIST_DIGEST_MISMATCH",
    "SIDECAR_PROXY_CONFIG_DIGEST_MISMATCH",
    "SIDECAR_USER_MISMATCH",
    "SIDECAR_CAP_DROP_MISMATCH",
    "SIDECAR_CAP_ADD",
    "SIDECAR_ROOTFS_WRITABLE",
    "SIDECAR_NO_NEW_PRIVILEGES_MISSING",
    "SIDECAR_PRIVILEGED",
    "SIDECAR_HOST_NETWORK",
    "SIDECAR_HOST_PID",
    "SIDECAR_DEVICES",
    "SIDECAR_DOCKER_SOCKET_MOUNT",
    "SIDECAR_UNDECLARED_MOUNT",
    "SIDECAR_NETWORK_ATTACHMENT_MISMATCH",
    "SIDECAR_EGRESS_NETWORK_INTERNAL",
)

_ALLOWED_MOUNT_DESTINATIONS = frozenset({compose_mod.PROXY_CONF_TARGET, compose_mod.PROXY_FILTER_TARGET})


def _finding(field: str, code: str, declared: Any, observed: Any, severity: str) -> Dict[str, Any]:
    return {"field": field, "code": code, "declared": declared, "observed": observed, "severity": severity, "component": "egress-proxy"}


def _norm_cap(cap: Any) -> str:
    text = str(cap).upper()
    return text[4:] if text.startswith("CAP_") else text


def _str_list(value: Any) -> Optional[List[str]]:
    if value is None:
        return []
    if isinstance(value, list) and all(isinstance(v, str) for v in value):
        return list(value)
    return None


def _short(text: str, limit: int = 80) -> str:
    return text if len(text) <= limit else text[: limit - 3] + "..."


def _no_new_privileges(security_opt: List[str]) -> bool:
    for opt in security_opt:
        key, _, value = opt.replace("=", ":", 1).partition(":")
        if key == "no-new-privileges" and value.lower() in ("", "true", "1"):
            return True
    return False


def _parse_single(stdout: str) -> Optional[Dict[str, Any]]:
    try:
        data = json.loads(stdout)
    except (json.JSONDecodeError, ValueError):
        return None
    if not isinstance(data, list) or len(data) != 1 or not isinstance(data[0], dict):
        return None
    return data[0]


def compare(
    plan: Dict[str, Any],
    run: Runner,
    timeout: float,
    findings: List[Dict[str, Any]],
    unverified: List[str],
    skipped: List[str],
) -> Dict[str, Any]:
    """Appends sidecar findings/unverified/skipped to the caller's lists and
    returns a compact `sidecar` summary for the result object. Only called for
    `egress: "allowlist"` plans."""
    name = plan["egressProxyContainerName"]
    summary: Dict[str, Any] = {
        "container": name,
        "image": plan["egressProxyImage"],
        "allowlistSha256": plan["egressAllowlistSha256"],
        "proxyConfigSha256": plan["egressProxyConfigSha256"],
        "running": None,
    }
    skipped.append(
        "sidecar.allowlistContent: compared through the digest label recorded at container creation, "
        "not read back from the file inside the running container"
    )

    rc, out, err = run(["docker", "inspect", "--type", "container", name], timeout)
    if rc != 0:
        text = f"{err} {out}".lower()
        if "no such" in text:
            findings.append(_finding("sidecar.present", "SIDECAR_ABSENT", name, None, SEVERITY_HIGH))
            summary["running"] = False
        else:
            unverified.append("sidecar.inspect")
        return summary
    inspect = _parse_single(out)
    if inspect is None:
        unverified.append("sidecar.inspect")
        return summary

    state = inspect.get("State")
    if not isinstance(state, dict) or not isinstance(state.get("Running"), bool):
        unverified.append("sidecar.running")
        return summary
    summary["running"] = state["Running"]
    if not state["Running"]:
        findings.append(_finding("sidecar.running", "SIDECAR_NOT_RUNNING", True, False, SEVERITY_MEDIUM))
        return summary

    config = inspect.get("Config") if isinstance(inspect.get("Config"), dict) else None
    host = inspect.get("HostConfig") if isinstance(inspect.get("HostConfig"), dict) else None
    _compare_config(plan, config, findings, unverified)
    _compare_host(host, findings, unverified)
    _compare_mounts(inspect, findings, unverified)
    _compare_networks(plan, inspect, run, timeout, findings, unverified)
    return summary


def _compare_config(plan: Dict[str, Any], config: Optional[Dict[str, Any]], findings: List[Dict[str, Any]], unverified: List[str]) -> None:
    if config is None:
        unverified.extend(["sidecar.image", "sidecar.user", "sidecar.allowlistDigest", "sidecar.proxyConfigDigest"])
        return
    if isinstance(config.get("Image"), str):
        if config["Image"] != plan["egressProxyImage"]:
            findings.append(_finding("sidecar.image", "SIDECAR_IMAGE_MISMATCH", plan["egressProxyImage"], config["Image"], SEVERITY_HIGH))
    else:
        unverified.append("sidecar.image")

    if isinstance(config.get("User"), str):
        if config["User"] != compose_mod.PROXY_USER:
            root = config["User"].strip() in ("", "0", "root") or config["User"].startswith(("0:", "root:"))
            findings.append(
                _finding("sidecar.user", "SIDECAR_USER_MISMATCH", compose_mod.PROXY_USER, config["User"], SEVERITY_CRITICAL if root else SEVERITY_HIGH)
            )
    else:
        unverified.append("sidecar.user")

    labels = config.get("Labels")
    if not isinstance(labels, dict):
        unverified.extend(["sidecar.allowlistDigest", "sidecar.proxyConfigDigest"])
        return
    for label, declared_key, field, code, unverified_key in (
        (compose_mod.LABEL_ALLOWLIST_SHA, "egressAllowlistSha256", "sidecar.allowlistDigest", "SIDECAR_ALLOWLIST_DIGEST_MISMATCH", "sidecar.allowlistDigest"),
        (compose_mod.LABEL_PROXY_CONFIG_SHA, "egressProxyConfigSha256", "sidecar.proxyConfigDigest", "SIDECAR_PROXY_CONFIG_DIGEST_MISMATCH", "sidecar.proxyConfigDigest"),
    ):
        observed = labels.get(label)
        if not isinstance(observed, str) or not observed:
            # No creation-time record (for example a container created before
            # the labels existed): not evidence either way.
            unverified.append(unverified_key)
        elif observed != plan[declared_key]:
            findings.append(_finding(field, code, plan[declared_key], _short(observed, 71), SEVERITY_HIGH))


def _compare_host(host: Optional[Dict[str, Any]], findings: List[Dict[str, Any]], unverified: List[str]) -> None:
    if host is None:
        unverified.extend(
            ["sidecar.capDrop", "sidecar.capAdd", "sidecar.readOnlyRootfs", "sidecar.noNewPrivileges", "sidecar.privileged",
             "sidecar.networkMode", "sidecar.pidMode", "sidecar.devices"]
        )
        return

    dropped = _str_list(host["CapDrop"]) if "CapDrop" in host else None
    if dropped is None:
        unverified.append("sidecar.capDrop")
    elif sorted(_norm_cap(c) for c in dropped) != ["ALL"]:
        findings.append(_finding("sidecar.capDrop", "SIDECAR_CAP_DROP_MISMATCH", ["ALL"], sorted(_norm_cap(c) for c in dropped), SEVERITY_HIGH))

    added = _str_list(host["CapAdd"]) if "CapAdd" in host else None
    if added is None:
        unverified.append("sidecar.capAdd")
    elif added:
        observed_added = sorted({_norm_cap(c) for c in added})
        severity = SEVERITY_CRITICAL if {"ALL", "SYS_ADMIN"} & set(observed_added) else SEVERITY_HIGH
        findings.append(_finding("sidecar.capAdd", "SIDECAR_CAP_ADD", [], observed_added, severity))

    if isinstance(host.get("ReadonlyRootfs"), bool):
        if not host["ReadonlyRootfs"]:
            findings.append(_finding("sidecar.readOnlyRootfs", "SIDECAR_ROOTFS_WRITABLE", True, False, SEVERITY_HIGH))
    else:
        unverified.append("sidecar.readOnlyRootfs")

    opts = _str_list(host["SecurityOpt"]) if "SecurityOpt" in host else None
    if opts is None:
        unverified.append("sidecar.noNewPrivileges")
    elif not _no_new_privileges(opts):
        findings.append(_finding("sidecar.noNewPrivileges", "SIDECAR_NO_NEW_PRIVILEGES_MISSING", True, False, SEVERITY_HIGH))

    privileged = host.get("Privileged")
    if not isinstance(privileged, bool):
        unverified.append("sidecar.privileged")
    elif privileged:
        findings.append(_finding("sidecar.privileged", "SIDECAR_PRIVILEGED", False, True, SEVERITY_CRITICAL))

    for key, field, code in (("NetworkMode", "sidecar.networkMode", "SIDECAR_HOST_NETWORK"), ("PidMode", "sidecar.pidMode", "SIDECAR_HOST_PID")):
        value = host.get(key)
        if not isinstance(value, str):
            unverified.append(field)
        elif value == "host":
            findings.append(_finding(field, code, "not host", "host", SEVERITY_CRITICAL))

    if "Devices" not in host or not (host["Devices"] is None or isinstance(host["Devices"], list)):
        unverified.append("sidecar.devices")
    else:
        mapped: List[str] = []
        parseable = True
        for device in host["Devices"] or []:
            if isinstance(device, dict) and isinstance(device.get("PathOnHost"), str):
                mapped.append(f"{device['PathOnHost']}:{device.get('PathInContainer') or ''}:{device.get('CgroupPermissions') or ''}")
            else:
                parseable = False
        if mapped:
            findings.append(_finding("sidecar.devices", "SIDECAR_DEVICES", [], sorted(mapped), SEVERITY_HIGH))
        if not parseable:
            unverified.append("sidecar.devices")


def _compare_mounts(inspect: Dict[str, Any], findings: List[Dict[str, Any]], unverified: List[str]) -> None:
    mounts = inspect.get("Mounts")
    if not isinstance(mounts, list):
        unverified.append("sidecar.mounts")
        return
    parseable = True
    for mount in mounts:
        if not isinstance(mount, dict):
            parseable = False
            continue
        source = mount.get("Source")
        destination = mount.get("Destination")
        if not isinstance(destination, str):
            parseable = False
            continue
        if "docker.sock" in destination or (isinstance(source, str) and "docker.sock" in source):
            findings.append(_finding("sidecar.mounts.dockerSocket", "SIDECAR_DOCKER_SOCKET_MOUNT", "no Docker socket mount", f"{source}:{destination}", SEVERITY_CRITICAL))
            continue
        if mount.get("Type") == "tmpfs" or destination in _ALLOWED_MOUNT_DESTINATIONS:
            continue
        findings.append(_finding("sidecar.mounts.undeclared", "SIDECAR_UNDECLARED_MOUNT", "config files only", _short(f"{source}:{destination}"), SEVERITY_HIGH))
    if not parseable:
        unverified.append("sidecar.mounts")


def _compare_networks(
    plan: Dict[str, Any], inspect: Dict[str, Any], run: Runner, timeout: float,
    findings: List[Dict[str, Any]], unverified: List[str],
) -> None:
    agent_net = f"{plan['project']}_{plan['network']}"
    egress_net = f"{plan['project']}_{plan['egressNetwork']}"
    settings = inspect.get("NetworkSettings")
    networks = settings.get("Networks") if isinstance(settings, dict) else None
    if not isinstance(networks, dict):
        unverified.extend(["sidecar.network.attached", "sidecar.network.egressInternal"])
        return
    expected = sorted([agent_net, egress_net])
    attached = sorted(str(k) for k in networks)
    if attached != expected:
        findings.append(_finding("sidecar.network.attached", "SIDECAR_NETWORK_ATTACHMENT_MISMATCH", expected, attached, SEVERITY_HIGH))
    if egress_net not in networks:
        unverified.append("sidecar.network.egressInternal")
        return

    rc, out, _err = run(["docker", "network", "inspect", egress_net], timeout)
    internal: Optional[bool] = None
    if rc == 0:
        try:
            data = json.loads(out)
            if isinstance(data, list) and len(data) == 1 and isinstance(data[0], dict) and isinstance(data[0].get("Internal"), bool):
                internal = data[0]["Internal"]
        except (json.JSONDecodeError, ValueError):
            internal = None
    if internal is None:
        unverified.append("sidecar.network.egressInternal")
    elif internal:
        # The declared egress network is the one network with a route out; if
        # it is internal the proxy cannot reach the allowlisted hosts. That
        # removes no protection, so it is reported at medium severity.
        findings.append(_finding("sidecar.network.egressInternal", "SIDECAR_EGRESS_NETWORK_INTERNAL", False, True, SEVERITY_MEDIUM))
