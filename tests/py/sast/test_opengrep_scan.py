"""Unit tests for scripts/sast/opengrep-scan.py and scripts/sast/gitleaks-range.sh
(issue #411). Pure logic only: the OpenGrep binary is never started and nothing
is downloaded. Stdlib unittest, per ADR-0012."""
import importlib.util
import json
import os
import re
import subprocess
import unittest

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", ".."))
SCAN_PY = os.path.join(ROOT, "scripts", "sast", "opengrep-scan.py")
RANGE_SH = os.path.join(ROOT, "scripts", "sast", "gitleaks-range.sh")
WORKFLOW = os.path.join(ROOT, ".github", "workflows", "keamanan.yml")
BASELINE = os.path.join(ROOT, "scripts", "sast", "baseline.json")

_spec = importlib.util.spec_from_file_location("omes_sast_scan", SCAN_PY)
scan = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(scan)

SHA_A = "a" * 40
SHA_B = "b" * 40
ZERO = "0" * 40


def raw(rule, path, line, severity="ERROR", end=None, col=1):
    return {
        "check_id": rule,
        "path": path,
        "start": {"line": line, "col": col},
        "end": {"line": end or line, "col": col + 1},
        "extra": {"severity": severity, "message": "msg\nsecond line"},
    }


def reader(files):
    def read(path, start, end):
        return "\n".join(files[path].splitlines()[start - 1 : end])

    return read


class PureLogicTests(unittest.TestCase):
    def test_rule_id_prefix_is_stripped(self):
        self.assertEqual(
            scan.normalize_rule_id("scripts.sast.rules.upstream.bash.curl.security.x"),
            "upstream.bash.curl.security.x",
        )
        self.assertEqual(
            scan.normalize_rule_id("home.me.repo.scripts.sast.rules.local.forbid-pipe-to-shell"),
            "local.forbid-pipe-to-shell",
        )
        self.assertEqual(scan.normalize_rule_id("something.else"), "something.else")

    def test_fingerprint_survives_reindentation_and_line_moves(self):
        a = scan.build_findings([raw("r", "a.py", 3)], reader({"a.py": "x\ny\n    call(1)\n"}))
        b = scan.build_findings([raw("r", "a.py", 9)], reader({"a.py": "\n" * 8 + "\t\tcall(1)\n"}))
        self.assertEqual(a[0]["fingerprint"], b[0]["fingerprint"])

    def test_fingerprint_changes_with_text_rule_and_path(self):
        base = scan.fingerprint("r", "a.py", "call(1)", 0)
        self.assertNotEqual(base, scan.fingerprint("r", "a.py", "call(2)", 0))
        self.assertNotEqual(base, scan.fingerprint("s", "a.py", "call(1)", 0))
        self.assertNotEqual(base, scan.fingerprint("r", "b.py", "call(1)", 0))

    def test_identical_lines_get_distinct_stable_fingerprints(self):
        files = {"a.py": "call(1)\ncall(1)\n"}
        results = [raw("r", "a.py", 2), raw("r", "a.py", 1)]
        findings = scan.build_findings(results, reader(files))
        self.assertEqual([f["line"] for f in findings], [1, 2])
        self.assertEqual(len({f["fingerprint"] for f in findings}), 2)
        again = scan.build_findings(list(reversed(results)), reader(files))
        self.assertEqual([f["fingerprint"] for f in findings], [f["fingerprint"] for f in again])

    def test_unknown_severity_fails_closed_as_error(self):
        f = scan.build_findings([raw("r", "a.py", 1, severity="CRITICAL")], reader({"a.py": "x\n"}))
        self.assertEqual(f[0]["severity"], "ERROR")

    def baseline_for(self, findings):
        return {
            "version": 1,
            "entries": [
                {"rule": f["rule"], "path": f["path"], "fingerprint": f["fingerprint"], "reason": "reviewed"}
                for f in findings
            ],
        }

    def test_gate_fails_only_on_new_errors(self):
        files = {"a.py": "one()\ntwo()\nthree()\n"}
        known = scan.build_findings([raw("r", "a.py", 1)], reader(files))
        findings = scan.build_findings(
            [raw("r", "a.py", 1), raw("r", "a.py", 2), raw("w", "a.py", 3, severity="WARNING")],
            reader(files),
        )
        diff = scan.diff_baseline(findings, self.baseline_for(known))
        self.assertEqual([f["line"] for f in diff["new"]], [2])
        self.assertEqual([f["line"] for f in diff["covered"]], [1])
        self.assertEqual(diff["stale"], [])

    def test_warnings_and_info_never_gate(self):
        files = {"a.py": "x\ny\n"}
        findings = scan.build_findings(
            [raw("w", "a.py", 1, severity="WARNING"), raw("i", "a.py", 2, severity="INFO")], reader(files)
        )
        diff = scan.diff_baseline(findings, {"version": 1, "entries": []})
        self.assertEqual(diff["new"], [])
        self.assertEqual(scan.count_by_severity(findings), {"ERROR": 0, "WARNING": 1, "INFO": 1})

    def test_stale_entries_are_reported(self):
        stale = {"rule": "r", "path": "gone.py", "fingerprint": "f" * 64, "reason": "old"}
        diff = scan.diff_baseline([], {"version": 1, "entries": [stale]})
        self.assertEqual(diff["stale"], [stale])

    def test_prune_drops_stale_and_never_adds(self):
        files = {"a.py": "one()\ntwo()\n"}
        findings = scan.build_findings([raw("r", "a.py", 1), raw("r", "a.py", 2)], reader(files))
        old = self.baseline_for(findings[:1])
        old["entries"].append({"rule": "r", "path": "gone.py", "fingerprint": "f" * 64, "reason": "old"})
        new, dropped = scan.prune_baseline(old, findings)
        self.assertEqual([e["fingerprint"] for e in new["entries"]], [findings[0]["fingerprint"]])
        self.assertEqual([e["path"] for e in dropped], ["gone.py"])

    def test_baseline_validation_fails_closed(self):
        good = {"rule": "r", "path": "p", "fingerprint": "f", "reason": "why"}
        scan.parse_baseline({"version": 1, "entries": [good]})
        for bad in (
            None,
            {"version": 2, "entries": []},
            {"version": 1},
            {"version": 1, "entries": [{**good, "reason": " "}]},
            {"version": 1, "entries": [{k: v for k, v in good.items() if k != "reason"}]},
            {"version": 1, "entries": [good, good]},
        ):
            with self.assertRaises(scan.ToolError):
                scan.parse_baseline(bad)

    def test_create_baseline_is_error_only_and_sorted(self):
        files = {"b.py": "x\n", "a.py": "y\nz\n"}
        findings = scan.build_findings(
            [raw("r", "b.py", 1), raw("r", "a.py", 2), raw("w", "a.py", 1, severity="WARNING")], reader(files)
        )
        base = scan.create_baseline(findings, "2026-11-30")
        self.assertEqual([e["path"] for e in base["entries"]], ["a.py", "b.py"])
        scan.parse_baseline(base)


class PinTests(unittest.TestCase):
    def test_pins_are_well_formed(self):
        self.assertRegex(scan.OPENGREP_VERSION, r"^v\d+\.\d+\.\d+$")
        self.assertRegex(scan.RULES_COMMIT, r"^[0-9a-f]{40}$")
        for asset, sha in scan.OPENGREP_ASSETS.values():
            self.assertTrue(asset.startswith("opengrep_linux_"))
            self.assertRegex(sha, r"^[0-9a-f]{64}$")

    def test_rules_source_records_the_pinned_commit(self):
        with open(os.path.join(ROOT, "scripts", "sast", "rules", "SOURCE.md"), encoding="utf-8") as fh:
            self.assertIn(scan.RULES_COMMIT, fh.read())

    def test_gitleaks_pins_are_well_formed(self):
        with open(RANGE_SH, encoding="utf-8") as fh:
            text = fh.read()
        self.assertRegex(text, r'GITLEAKS_VERSION="\d+\.\d+\.\d+"')
        shas = re.findall(r'GITLEAKS_SHA256_[A-Z0-9]+="([0-9a-f]{64})"', text)
        self.assertEqual(len(shas), 2)

    def test_committed_baseline_is_valid_and_reasoned(self):
        with open(BASELINE, encoding="utf-8") as fh:
            base = scan.parse_baseline(json.load(fh))
        for entry in base["entries"]:
            self.assertGreater(len(entry["reason"]), 20)


class WorkflowTests(unittest.TestCase):
    def setUp(self):
        with open(WORKFLOW, encoding="utf-8") as fh:
            self.text = fh.read()
        self.code = "\n".join(line for line in self.text.splitlines() if not line.lstrip().startswith("#"))

    def test_least_privilege_and_no_dangerous_trigger(self):
        self.assertRegex(self.code, r"(?m)^permissions:\n  contents: read$")
        self.assertNotIn("pull_request_target", self.code)
        self.assertNotIn("codeql", self.code.lower())

    def test_required_check_name_and_triggers(self):
        self.assertIn("name: keamanan / sast-rahasia", self.code)
        for trigger in ("pull_request:", "push:", "workflow_dispatch:"):
            self.assertIn(f"  {trigger}", self.code)
        self.assertNotIn("paths:", self.code)

    def test_every_action_is_pinned_to_a_full_sha(self):
        uses = re.findall(r"uses:\s*(\S+)", self.code)
        self.assertTrue(uses)
        for ref in uses:
            self.assertRegex(ref, r"@[0-9a-f]{40}$")


class GitleaksRangeTests(unittest.TestCase):
    def compute(self, **env):
        full = {k: v for k, v in os.environ.items() if not k.startswith("SAST_")}
        full.update(env)
        proc = subprocess.run(
            ["bash", "-c", 'source "$1"; compute_range', "bash", RANGE_SH],
            capture_output=True,
            text=True,
            env=full,
            cwd=ROOT,
            check=False,
        )
        return proc.returncode, proc.stdout

    def test_pull_request_uses_base_and_head(self):
        rc, out = self.compute(SAST_EVENT="pull_request", SAST_PR_BASE=SHA_A, SAST_PR_HEAD=SHA_B)
        self.assertEqual((rc, out), (0, f"{SHA_A}..{SHA_B}"))

    def test_pull_request_without_shas_is_a_tool_error(self):
        rc, _ = self.compute(SAST_EVENT="pull_request", SAST_PR_BASE="", SAST_PR_HEAD=SHA_B)
        self.assertEqual(rc, 2)

    def test_push_uses_before_and_after(self):
        rc, out = self.compute(SAST_EVENT="push", SAST_BEFORE=SHA_A, SAST_AFTER=SHA_B)
        self.assertEqual((rc, out), (0, f"{SHA_A}..{SHA_B}"))

    def test_first_push_scans_the_tip_commit_only(self):
        for before in (ZERO, ""):
            rc, out = self.compute(SAST_EVENT="push", SAST_BEFORE=before, SAST_AFTER=SHA_B)
            self.assertEqual((rc, out), (0, f"-1 {SHA_B}"))

    def test_event_values_are_validated_not_executed(self):
        rc, _ = self.compute(SAST_EVENT="pull_request", SAST_PR_BASE="$(touch /tmp/x)", SAST_PR_HEAD=SHA_B)
        self.assertEqual(rc, 2)

    def test_dispatch_scans_the_tip_commit(self):
        rc, out = self.compute(SAST_EVENT="workflow_dispatch")
        self.assertEqual((rc, out), (0, "-1 HEAD"))


if __name__ == "__main__":
    unittest.main()
