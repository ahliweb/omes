#!/usr/bin/env python3
"""Pinned OpenGrep SAST gate (issue #411). Python 3 stdlib only (ADR-0012).

Runs a version- and SHA256-pinned OpenGrep binary over the repository with the
vendored opengrep-rules subsets (scripts/sast/rules/upstream) plus the local
rules (scripts/sast/rules/local), and compares the findings with the reviewed
baseline (scripts/sast/baseline.json).

Gate: the run FAILS only on ERROR findings whose fingerprint is not in the
baseline. WARNING and INFO findings are reported and never fail the run.

Usage:
  scripts/sast/opengrep-scan.py [scan] [--output DIR] [--root DIR]
  scripts/sast/opengrep-scan.py baseline --create   (only when baseline.json is absent)
  scripts/sast/opengrep-scan.py baseline --prune    (drops stale entries, never adds)

Exit status: 0 pass, 1 new ERROR findings, 2 tool error (fails closed).

No CodeQL, no registry rules (p/...), no telemetry, no network access other than
the one pinned binary download (verified by SHA256 before it is made executable).
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import platform
import re
import shutil
import stat
import subprocess
import sys
import tempfile
import urllib.request
from pathlib import Path

# ---------------------------------------------------------------- pins
# Change a pin only through a reviewed PR: download, compare with the release
# digest, run the tests, update docs/ci.md section 11 in the same PR.
OPENGREP_VERSION = "v2.1.0"
OPENGREP_ASSETS = {
    "x86_64": (
        "opengrep_linux_x86",
        "d6a68a84c01a3d8ee933f60847decf1b4d0fd7791a26833b32b95922baf28974",
    ),
    "aarch64": (
        "opengrep_linux_aarch64",
        "3abfc87d66f208efd143a1b408d489af934cea7d9968ab1f37dca001f9886092",
    ),
}
OPENGREP_URL = "https://github.com/opengrep/opengrep/releases/download/{version}/{asset}"
RULES_COMMIT = "f1d2b562b414783763fd02a6ed2736eaed622efa"  # opengrep/opengrep-rules

SAST_DIR = "scripts/sast"
RULES_REL = f"{SAST_DIR}/rules"
BASELINE_REL = f"{SAST_DIR}/baseline.json"
EXCLUDES = (
    ".git",
    "node_modules",
    "graphify-out",
    "*.min.js",
    RULES_REL,
)
SEVERITIES = ("ERROR", "WARNING", "INFO")
RULE_ID_RE = re.compile(r"(?:^|\.)rules\.((?:upstream|local)\..+)$")


class ToolError(Exception):
    """Internal or environment error (exit status 2)."""


# ---------------------------------------------------------------- pure logic
def normalize_line(text: str) -> str:
    """Collapse whitespace so re-indentation does not change a fingerprint."""
    return " ".join(text.split())


def normalize_path(path: str) -> str:
    path = path.replace("\\", "/")
    while path.startswith("./"):
        path = path[2:]
    return path


def normalize_rule_id(rule_id: str) -> str:
    """The engine prefixes the rule id with the dotted path of the rules
    directory; strip it so a fingerprint is stable wherever the repo lives."""
    match = RULE_ID_RE.search(rule_id)
    return match.group(1) if match else rule_id


def fingerprint(rule: str, path: str, line_text: str, occurrence: int) -> str:
    payload = f"{rule}\n{path}\n{normalize_line(line_text)}\n{occurrence}"
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def to_severity(value: object) -> str:
    upper = str(value or "").upper()
    # An unknown severity is treated as ERROR: fail closed.
    return upper if upper in SEVERITIES else "ERROR"


def build_findings(results, read_source) -> list[dict]:
    """Turn raw engine results into fingerprinted findings.

    `read_source(path, start, end)` returns the source text of lines
    start..end (1-based). The occurrence index counts identical
    (rule, path, text) triples in line/column order, so duplicates stay distinct
    and stable.
    """
    prepared = []
    for r in results:
        prepared.append(
            (
                normalize_path(r["path"]),
                int(r["start"]["line"]),
                int(r["start"].get("col") or 0),
                normalize_rule_id(r["check_id"]),
                r,
            )
        )
    prepared.sort(key=lambda t: (t[0], t[1], t[2], t[3]))
    seen: dict[tuple[str, str, str], int] = {}
    findings = []
    for path, line, _col, rule, r in prepared:
        text = normalize_line(read_source(path, line, int(r["end"]["line"])))
        key = (rule, path, text)
        n = seen.get(key, 0)
        seen[key] = n + 1
        extra = r.get("extra") or {}
        message = (extra.get("message") or "").split("\n")[0]
        findings.append(
            {
                "rule": rule,
                "path": path,
                "severity": to_severity(extra.get("severity")),
                "line": line,
                "end_line": int(r["end"]["line"]),
                "message": message,
                "fingerprint": fingerprint(rule, path, text, n),
            }
        )
    return findings


def parse_baseline(raw: object) -> dict:
    """Validate the baseline shape; raise when broken (fail closed)."""
    if not isinstance(raw, dict) or raw.get("version") != 1 or not isinstance(raw.get("entries"), list):
        raise ToolError('baseline is broken: need {"version": 1, "entries": [...]}')
    seen: set[str] = set()
    for entry in raw["entries"]:
        for key in ("rule", "path", "fingerprint", "reason"):
            value = entry.get(key) if isinstance(entry, dict) else None
            if not isinstance(value, str) or not value.strip():
                raise ToolError(f'baseline entry without "{key}" (a reason is mandatory): {entry!r}')
        if entry["fingerprint"] in seen:
            raise ToolError(f"duplicate baseline entry: {entry['fingerprint']}")
        seen.add(entry["fingerprint"])
    return raw


def sort_entries(entries) -> list[dict]:
    return sorted(entries, key=lambda e: (e["path"], e["rule"], e["fingerprint"]))


def diff_baseline(findings, baseline) -> dict:
    errors = [f for f in findings if f["severity"] == "ERROR"]
    known = {e["fingerprint"] for e in baseline["entries"]}
    present = {f["fingerprint"] for f in errors}
    return {
        "new": [f for f in errors if f["fingerprint"] not in known],
        "covered": [f for f in errors if f["fingerprint"] in known],
        "stale": [e for e in baseline["entries"] if e["fingerprint"] not in present],
    }


def create_baseline(findings, today: str) -> dict:
    entries = [
        {
            "rule": f["rule"],
            "path": f["path"],
            "fingerprint": f["fingerprint"],
            "reason": f"adoption baseline {today}: pending owner review (issue #411)",
            "line": f["line"],
        }
        for f in findings
        if f["severity"] == "ERROR"
    ]
    return {"version": 1, "entries": sort_entries(entries)}


def prune_baseline(old, findings):
    """Drop stale entries; keep the rest as they are. Never adds."""
    present = {f["fingerprint"] for f in findings if f["severity"] == "ERROR"}
    kept = [e for e in old["entries"] if e["fingerprint"] in present]
    dropped = [e for e in old["entries"] if e["fingerprint"] not in present]
    return {"version": 1, "entries": sort_entries(kept)}, dropped


def count_by_severity(findings) -> dict:
    counts = {s: 0 for s in SEVERITIES}
    for f in findings:
        counts[f["severity"]] += 1
    return counts


# ---------------------------------------------------------------- binary
def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def pinned_asset() -> tuple[str, str]:
    if platform.system() != "Linux" or platform.machine() not in OPENGREP_ASSETS:
        raise ToolError(
            f"no pinned OpenGrep binary for {platform.system()}/{platform.machine()} (linux x86_64 and aarch64 only)"
        )
    return OPENGREP_ASSETS[platform.machine()]


def cache_dir(override: str | None = None) -> Path:
    if override:
        return Path(override)
    base = os.environ.get("XDG_CACHE_HOME") or str(Path.home() / ".cache")
    return Path(base) / "omes" / "opengrep" / OPENGREP_VERSION


def ensure_opengrep(cache_override: str | None = None) -> Path:
    """Return a verified pinned binary. Download to `.part`, verify, then rename;
    a cached binary is trusted only after it is verified again."""
    asset, expected = pinned_asset()
    directory = cache_dir(cache_override)
    exe = directory / "opengrep"
    if exe.is_file() and sha256_file(exe) == expected:
        return exe
    directory.mkdir(parents=True, exist_ok=True)
    part = directory / "opengrep.part"
    for stale in (part, exe):
        if stale.exists():
            stale.unlink()
    url = OPENGREP_URL.format(version=OPENGREP_VERSION, asset=asset)
    try:
        with urllib.request.urlopen(url, timeout=120) as response, part.open("wb") as out:  # noqa: S310 (fixed https URL)
            shutil.copyfileobj(response, out, 1 << 20)
    except OSError as exc:
        raise ToolError(f"download of the pinned OpenGrep binary failed: {exc}") from exc
    actual = sha256_file(part)
    if actual != expected:
        part.unlink()
        raise ToolError(f"OpenGrep checksum mismatch: expected {expected}, got {actual}; binary rejected")
    part.chmod(part.stat().st_mode | stat.S_IXUSR)
    part.rename(exe)
    return exe


# ---------------------------------------------------------------- engine
def jobs_from_env() -> int:
    try:
        n = int(os.environ.get("CI_LOCAL_CPUS", ""))
    except ValueError:
        return 4
    return n if n > 0 else 4


def count_rule_files(directory: Path) -> int:
    n = 0
    for _root, _dirs, files in os.walk(directory):
        n += sum(1 for f in files if re.search(r"\.ya?ml$", f))
    return n


def run_engine(root: Path, cache_override: str | None, tmp: Path) -> tuple[list[dict], list[dict], int]:
    rules = root / RULES_REL
    rule_files = count_rule_files(rules) if rules.is_dir() else 0
    if rule_files == 0:
        raise ToolError(f"no rule files under {rules}")
    exe = ensure_opengrep(cache_override)
    json_out = tmp / "opengrep.json"
    cmd = [
        str(exe),
        "scan",
        f"--config={RULES_REL}",
        f"--jobs={jobs_from_env()}",
        "--disable-version-check",
        "--x-ignore-semgrepignore-files",
        "--json",
        f"--json-output={json_out}",
        "--quiet",
        *[f"--exclude={p}" for p in EXCLUDES],
        ".",
    ]
    env = {**os.environ, "SEMGREP_SEND_METRICS": "off"}
    proc = subprocess.run(cmd, cwd=root, env=env, capture_output=True, text=True, check=False)
    if not json_out.is_file():
        raise ToolError(f"OpenGrep produced no JSON (exit {proc.returncode}): {proc.stderr[-1000:]}")
    # OpenGrep exits 0 or 1 when it ran; anything else, or engine errors, fails closed.
    data = json.loads(json_out.read_text(encoding="utf-8"))
    errors = data.get("errors") or []
    if proc.returncode not in (0, 1):
        raise ToolError(f"OpenGrep exited {proc.returncode}: {proc.stderr[-1000:]}")
    fatal = [e for e in errors if str(e.get("level", "")).lower() == "error"]
    if fatal:
        sample = "; ".join(str(e.get("message", e.get("type", "?")))[:200] for e in fatal[:3])
        raise ToolError(f"OpenGrep reported {len(fatal)} engine error(s): {sample}")

    cache: dict[str, list[str]] = {}

    def read_source(path: str, start: int, end: int) -> str:
        if path not in cache:
            try:
                cache[path] = (root / path).read_text(encoding="utf-8", errors="replace").splitlines()
            except OSError:
                cache[path] = []
        lines = cache[path]
        return "\n".join(lines[max(start - 1, 0) : end])

    findings = build_findings(data.get("results") or [], read_source)
    scanned = len((data.get("paths") or {}).get("scanned") or [])
    return findings, errors, scanned


def load_baseline(path: Path):
    if not path.is_file():
        return None
    try:
        return parse_baseline(json.loads(path.read_text(encoding="utf-8")))
    except json.JSONDecodeError as exc:
        raise ToolError(f"baseline is not valid JSON: {exc}") from exc


def write_json(path: Path, payload: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def today() -> str:
    import datetime

    return datetime.date.today().isoformat()


# ---------------------------------------------------------------- commands
def cmd_scan(root: Path, args) -> int:
    baseline = load_baseline(root / BASELINE_REL)
    if baseline is None:
        raise ToolError(f"baseline missing: {root / BASELINE_REL}")
    with tempfile.TemporaryDirectory(prefix="omes-sast-") as tmp:
        findings, _errors, scanned = run_engine(root, args.cache, Path(tmp))
    diff = diff_baseline(findings, baseline)
    counts = count_by_severity(findings)
    print(
        f"opengrep {OPENGREP_VERSION}, rules commit {RULES_COMMIT[:12]}: {scanned} file(s) scanned, "
        f"{counts['ERROR']} ERROR / {counts['WARNING']} WARNING / {counts['INFO']} INFO"
    )
    print(f"baseline: {len(diff['covered'])} ERROR covered, {len(diff['stale'])} stale entr(ies)")
    for f in findings:
        if f["severity"] != "ERROR":
            print(f"  {f['severity']:7} {f['path']}:{f['line']} {f['rule']} (reported only)")
    if diff["stale"]:
        print("stale baseline entries (run `baseline --prune` in a reviewed PR):")
        for e in diff["stale"]:
            print(f"  {e['path']} {e['rule']} {e['fingerprint'][:12]}")
    if args.output:
        out = Path(args.output)
        write_json(
            out / "sast-summary.json",
            {
                "opengrep": OPENGREP_VERSION,
                "rules_commit": RULES_COMMIT,
                "counts": counts,
                "new_errors": len(diff["new"]),
                "findings": findings,
            },
        )
    if diff["new"]:
        print(f"FAIL: {len(diff['new'])} new ERROR finding(s) outside the baseline:", file=sys.stderr)
        for f in diff["new"]:
            print(f"  ERROR {f['path']}:{f['line']} {f['rule']}\n        {f['message']}\n        fingerprint {f['fingerprint']}", file=sys.stderr)
        return 1
    print("PASS: no new ERROR findings outside the baseline")
    return 0


def cmd_baseline(root: Path, args) -> int:
    path = root / BASELINE_REL
    if args.create == args.prune:
        raise ToolError("baseline needs exactly one of --create or --prune")
    with tempfile.TemporaryDirectory(prefix="omes-sast-") as tmp:
        findings, _errors, _scanned = run_engine(root, args.cache, Path(tmp))
    if args.create:
        if path.exists():
            raise ToolError(f"{path} already exists; --create only runs for the adoption baseline")
        baseline = create_baseline(findings, today())
        write_json(path, baseline)
        print(f"baseline created: {len(baseline['entries'])} ERROR entr(ies) -> {path}")
        return 0
    old = load_baseline(path)
    if old is None:
        raise ToolError(f"baseline missing: {path}")
    new, dropped = prune_baseline(old, findings)
    write_json(path, new)
    print(f"baseline pruned: {len(dropped)} stale entr(ies) dropped, {len(new['entries'])} kept")
    return 0


def repo_root() -> Path:
    try:
        out = subprocess.run(["git", "rev-parse", "--show-toplevel"], capture_output=True, text=True, check=True)
    except (OSError, subprocess.CalledProcessError) as exc:
        raise ToolError(f"not inside a git checkout: {exc}") from exc
    return Path(out.stdout.strip())


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Pinned OpenGrep SAST gate (issue #411).")
    parser.add_argument("command", nargs="?", choices=("scan", "baseline"), default="scan")
    parser.add_argument("--root", help="repository root (default: git top level)")
    parser.add_argument("--output", help="directory for sast-summary.json")
    parser.add_argument("--cache", help="directory for the verified OpenGrep binary")
    parser.add_argument("--create", action="store_true", help="baseline: create the adoption baseline (only when absent)")
    parser.add_argument("--prune", action="store_true", help="baseline: drop stale entries, never add")
    args = parser.parse_args(argv)
    try:
        root = Path(args.root).resolve() if args.root else repo_root()
        if args.command == "baseline":
            return cmd_baseline(root, args)
        return cmd_scan(root, args)
    except ToolError as exc:
        print(f"TOOL ERROR: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
