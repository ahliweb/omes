"""tests/py/provenance/test_release_bundle.py - unit tests for release SLSA
provenance, SBOM, and evidence bundle generation & verification (ADR-0010, issues #168, #173).
"""
from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent.parent.parent
PY_ROOT = REPO_ROOT / "lib" / "omes" / "py"
import sys

if str(PY_ROOT) not in sys.path:
    sys.path.insert(0, str(PY_ROOT))

from provenance import release_bundle  # noqa: E402


class ReleaseBundleTests(unittest.TestCase):
    def setUp(self) -> None:
        # The bundle embeds the worker compatibility manifest (issue #352), which is
        # derived from VERSION; the bundle version must therefore be VERSION.
        self.version = (REPO_ROOT / "VERSION").read_text(encoding="utf-8").strip()
        self.tag = f"v{self.version}"
        self.commit = "b0f5e2361665a04e90fe5ad0f6eb93fa91bb354c"
        self.date_str = "2026-09-21"

    def test_deterministic_generation(self) -> None:
        """Generating release bundle twice from fixed inputs produces byte-identical checksums."""
        with tempfile.TemporaryDirectory() as d1, tempfile.TemporaryDirectory() as d2:
            p1 = Path(d1)
            p2 = Path(d2)

            f1 = release_bundle.generate_bundle(
                REPO_ROOT, self.version, self.tag, self.commit, p1, date_str=self.date_str
            )
            f2 = release_bundle.generate_bundle(
                REPO_ROOT, self.version, self.tag, self.commit, p2, date_str=self.date_str
            )

            self.assertEqual(sorted(f1.keys()), sorted(f2.keys()))
            for name in f1.keys():
                h1 = release_bundle.sha256_file(f1[name])
                h2 = release_bundle.sha256_file(f2[name])
                self.assertEqual(h1, h2, f"Hash divergence for {name}")

            sums1 = (p1 / "SHA256SUMS").read_text(encoding="utf-8")
            sums2 = (p2 / "SHA256SUMS").read_text(encoding="utf-8")
            self.assertEqual(sums1, sums2)

    def test_checksum_verification_detects_tampering(self) -> None:
        """Modifying any artifact in the evidence bundle must fail verification."""
        with tempfile.TemporaryDirectory() as tmpdir:
            out = Path(tmpdir)
            release_bundle.generate_bundle(
                REPO_ROOT, self.version, self.tag, self.commit, out, date_str=self.date_str
            )

            # Initially passes
            errs = release_bundle.verify_bundle(out, expected_version=self.version, expected_commit=self.commit)
            self.assertEqual(errs, [], f"Expected clean verification, got {errs}")

            # Tamper with sbom.json
            sbom_file = out / "sbom.json"
            sbom_file.write_text(sbom_file.read_text(encoding="utf-8") + "\n# tamper\n", encoding="utf-8")

            errs = release_bundle.verify_bundle(out, expected_version=self.version, expected_commit=self.commit)
            self.assertTrue(
                any("checksum mismatch for sbom.json" in e for e in errs),
                f"Expected tampering detection for sbom.json, got: {errs}",
            )

    def test_source_commit_tag_mismatch_fails_generation(self) -> None:
        """Mismatched tag or invalid commit SHA fails generation with ValueError."""
        with tempfile.TemporaryDirectory() as tmpdir:
            out = Path(tmpdir)
            with self.assertRaises(ValueError):
                release_bundle.generate_bundle(
                    REPO_ROOT, self.version, "v9.9.9", self.commit, out, date_str=self.date_str
                )
            with self.assertRaises(ValueError):
                release_bundle.generate_bundle(
                    REPO_ROOT, self.version, self.tag, "not-a-sha", out, date_str=self.date_str
                )

    def test_secret_canary_detection(self) -> None:
        """Secret canary injected into any artifact fails verification."""
        with tempfile.TemporaryDirectory() as tmpdir:
            out = Path(tmpdir)
            release_bundle.generate_bundle(
                REPO_ROOT, self.version, self.tag, self.commit, out, date_str=self.date_str
            )

            # Inject canary
            lim_file = out / "limitations.json"
            content = lim_file.read_text(encoding="utf-8")
            lim_file.write_text(content.replace("docker_mint_parity", "ghp_super_secret_token"), encoding="utf-8")
            # Update SHA256SUMS to isolate secret scan test from checksum test
            new_hash = release_bundle.sha256_file(lim_file)
            sums_lines = []
            for line in (out / "SHA256SUMS").read_text(encoding="utf-8").splitlines():
                if "limitations.json" in line:
                    sums_lines.append(f"{new_hash}  limitations.json")
                else:
                    sums_lines.append(line)
            (out / "SHA256SUMS").write_text("\n".join(sums_lines) + "\n", encoding="utf-8")

            errs = release_bundle.verify_bundle(out)
            self.assertTrue(
                any("detected potential credential leak" in e for e in errs),
                f"Expected canary leak detection, got: {errs}",
            )

    def test_missing_compatibility_evidence_cannot_be_pass(self) -> None:
        """Tier 3 arm64 claiming PASS without evidence must fail verification."""
        with tempfile.TemporaryDirectory() as tmpdir:
            out = Path(tmpdir)
            release_bundle.generate_bundle(
                REPO_ROOT, self.version, self.tag, self.commit, out, date_str=self.date_str
            )

            compat_file = out / "compatibility-evidence.json"
            data = release_bundle.schema_mod.load_json(compat_file)
            for p in data["platforms"]:
                if p["platform"] == "arm64":
                    p["status"] = "PASS"
            import json

            compat_file.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
            new_hash = release_bundle.sha256_file(compat_file)
            sums_lines = []
            for line in (out / "SHA256SUMS").read_text(encoding="utf-8").splitlines():
                if "compatibility-evidence.json" in line:
                    sums_lines.append(f"{new_hash}  compatibility-evidence.json")
                else:
                    sums_lines.append(line)
            (out / "SHA256SUMS").write_text("\n".join(sums_lines) + "\n", encoding="utf-8")

            errs = release_bundle.verify_bundle(out)
            self.assertTrue(
                any("tier 3 arm64 cannot be rendered as PASS" in e for e in errs),
                f"Expected arm64 PASS rejection, got: {errs}",
            )


class WorkerCompatManifestInBundleTests(unittest.TestCase):
    """Issue #352: the worker compatibility manifest is a bundle artifact whose
    integrity is SHA256SUMS + release-manifest.json (no separate signing key)."""

    NAME = "worker-compatibility-manifest.json"

    def setUp(self) -> None:
        self.version = (REPO_ROOT / "VERSION").read_text(encoding="utf-8").strip()
        self.tag = f"v{self.version}"
        self.commit = "b0f5e2361665a04e90fe5ad0f6eb93fa91bb354c"
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.out = Path(self.tmp.name)
        release_bundle.generate_bundle(REPO_ROOT, self.version, self.tag, self.commit, self.out, date_str="2026-09-21")

    def verify(self) -> list[str]:
        return release_bundle.verify_bundle(self.out, expected_version=self.version, expected_commit=self.commit)

    def rewrite_sums(self, name: str) -> None:
        digest = release_bundle.sha256_file(self.out / name)
        lines = []
        for line in (self.out / "SHA256SUMS").read_text(encoding="utf-8").splitlines():
            lines.append(f"{digest}  {name}" if line.endswith(f"  {name}") else line)
        (self.out / "SHA256SUMS").write_text("\n".join(lines) + "\n", encoding="utf-8")

    def mutate(self, fn) -> None:
        path = self.out / self.NAME
        data = json.loads(path.read_text(encoding="utf-8"))
        fn(data)
        path.write_text(json.dumps(data, indent=2, sort_keys=True) + "\n", encoding="utf-8")

    def test_bundle_lists_and_verifies_the_manifest(self) -> None:
        self.assertEqual(self.verify(), [])
        sums = (self.out / "SHA256SUMS").read_text(encoding="utf-8")
        self.assertIn(f"{release_bundle.sha256_file(self.out / self.NAME)}  {self.NAME}", sums)
        rm = json.loads((self.out / "release-manifest.json").read_text(encoding="utf-8"))
        self.assertIn(self.NAME, [a["filename"] for a in rm["artifacts"]])
        manifest = json.loads((self.out / self.NAME).read_text(encoding="utf-8"))
        self.assertEqual(manifest["channel"], "stable")
        self.assertEqual(manifest["integrity"]["signature_status"], "checksummed_release_bundle")
        self.assertEqual(manifest["product_version"], self.version)
        self.assertEqual(manifest["release_tag"], self.tag)
        self.assertEqual(manifest["commit_sha"], self.commit)
        # Nothing invented.
        self.assertEqual(manifest["installer"], {"status": "not_published"})
        self.assertEqual(manifest["awcms_omes_control"]["verified_builds"], [])

    def test_slsa_provenance_covers_the_manifest(self) -> None:
        slsa = json.loads((self.out / "provenance.slsa.json").read_text(encoding="utf-8"))
        digest = release_bundle.sha256_file(self.out / self.NAME)
        self.assertIn({"name": self.NAME, "digest": {"sha256": digest}}, slsa["subject"])

    def test_slsa_subject_mismatch_or_absence_fails(self) -> None:
        path = self.out / "provenance.slsa.json"
        slsa = json.loads(path.read_text(encoding="utf-8"))
        slsa["subject"] = [s for s in slsa["subject"] if s["name"] != self.NAME]
        path.write_text(json.dumps(slsa, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        self.rewrite_sums("provenance.slsa.json")
        self.assertTrue(any("does not list" in e for e in self.verify()))
        slsa["subject"].append({"name": self.NAME, "digest": {"sha256": "0" * 64}})
        path.write_text(json.dumps(slsa, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        self.rewrite_sums("provenance.slsa.json")
        self.assertTrue(any("subject digest" in e for e in self.verify()))

    def test_missing_manifest_fails_closed(self) -> None:
        (self.out / self.NAME).unlink()
        errs = self.verify()
        self.assertTrue(any(f"missing {self.NAME}" in e for e in errs), errs)

    def test_manifest_dropped_from_sha256sums_fails(self) -> None:
        lines = [l for l in (self.out / "SHA256SUMS").read_text(encoding="utf-8").splitlines() if not l.endswith(self.NAME)]
        (self.out / "SHA256SUMS").write_text("\n".join(lines) + "\n", encoding="utf-8")
        errs = self.verify()
        self.assertTrue(any("not listed in SHA256SUMS" in e for e in errs), errs)

    def test_tampered_manifest_fails_checksum(self) -> None:
        self.mutate(lambda d: d["capability_posture"].update(hermes_baseline="v0.0.1"))
        errs = self.verify()
        self.assertTrue(any(f"checksum mismatch for {self.NAME}" in e for e in errs), errs)

    def test_tampered_manifest_with_rewritten_sums_still_fails_release_manifest(self) -> None:
        self.mutate(lambda d: d["capability_posture"].update(hermes_baseline="v0.0.1"))
        self.rewrite_sums(self.NAME)
        errs = self.verify()
        self.assertTrue(any("checksum mismatch against release-manifest.json" in e for e in errs), errs)

    def test_version_mismatch_fails(self) -> None:
        self.mutate(lambda d: d.update(product_version="9.9.9"))
        self.rewrite_sums(self.NAME)
        errs = self.verify()
        self.assertTrue(any("productVersion mismatch" in e for e in errs), errs)

    def test_release_tag_mismatch_fails(self) -> None:
        self.mutate(lambda d: d.update(release_tag="v9.9.9"))
        self.rewrite_sums(self.NAME)
        errs = self.verify()
        self.assertTrue(any("releaseTag mismatch" in e for e in errs), errs)

    def test_unreleased_manifest_in_bundle_is_refused(self) -> None:
        def to_unreleased(d):
            d["channel"] = "unreleased"
            d["integrity"]["signature_status"] = "unsigned"
            for k in ("release_tag", "release_time", "commit_sha"):
                d.pop(k)

        self.mutate(to_unreleased)
        self.rewrite_sums(self.NAME)
        errs = self.verify()
        self.assertTrue(any("channel must be stable" in e for e in errs), errs)
        self.assertTrue(any("signature_status must be checksummed_release_bundle" in e for e in errs), errs)

    def test_schema_violation_fails(self) -> None:
        self.mutate(lambda d: d["integrity"].update(signature_status="sigstore"))
        self.rewrite_sums(self.NAME)
        self.assertTrue(self.verify())

    def test_generation_refuses_version_that_differs_from_checkout(self) -> None:
        with tempfile.TemporaryDirectory() as d:
            with self.assertRaises(ValueError):
                release_bundle.generate_bundle(REPO_ROOT, "9.9.9", "v9.9.9", self.commit, Path(d), date_str="2026-09-21")

    def test_main_build_cannot_produce_release_status(self) -> None:
        # Main/unreleased mode is always `unsigned`, and the reference consumer
        # refuses an unreleased manifest that claims release-bundle integrity.
        import importlib.util

        spec = importlib.util.spec_from_file_location("gen_compat_bundle_test", REPO_ROOT / "scripts" / "generate-worker-compat-manifest.py")
        gen = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(gen)
        main_manifest = gen.build_manifest()
        self.assertEqual(main_manifest["channel"], "unreleased")
        self.assertEqual(main_manifest["integrity"]["signature_status"], "unsigned")
        main_manifest["integrity"]["signature_status"] = "checksummed_release_bundle"
        verdict = gen.evaluate_compatibility(main_manifest)
        self.assertFalse(verdict["compatible"])
        self.assertIn("unsupported_channel", verdict["reason_codes"])
        self.assertIn("integrity_channel_mismatch", verdict["reason_codes"])

    def test_cli_verifier_exit_codes(self) -> None:
        import contextlib
        import importlib.util
        import io

        spec = importlib.util.spec_from_file_location(
            "verify_release_bundle_cli", REPO_ROOT / "scripts" / "verify-release-bundle.py"
        )
        cli = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(cli)
        argv = ["--bundle-dir", str(self.out), "--version", self.version, "--commit", self.commit]
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(cli.main(argv), 0)
            (self.out / self.NAME).unlink()
            self.assertEqual(cli.main(argv), 1)


if __name__ == "__main__":
    unittest.main()
