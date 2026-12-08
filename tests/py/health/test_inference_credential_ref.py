"""tests/py/health/test_inference_credential_ref.py - credentialed inference
endpoints for `omes health inference-endpoint` (issue #354, owner decision
2026-12-08): `--credential-ref file:<abs path>|systemd:<name>`.

Everything uses temp files created by the test and a loopback stub server
(or no connection at all); no real network, no hosted endpoint and no real
credential. The secret below is a throw-away marker that must never appear
in any output, exception text or recorded metadata.
"""

from __future__ import annotations

import copy
import io
import json
import os
import pickle
import stat
import tempfile
import traceback
import unittest
from contextlib import redirect_stderr, redirect_stdout
from unittest import mock

from tests.py.health import test_inference_endpoint as base  # noqa: E402  (also puts HEALTH_DIR on sys.path)

import credential_ref as cr  # noqa: E402
import inference_endpoint as ie  # noqa: E402

Stub = base.Stub
FakeResolver = base.FakeResolver
NoNetwork = base.NoNetwork
layer_states = base.layer_states

SECRET = "cred-SENTINEL-0001"


class TempDirCase(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory(prefix="omes-354-")
        self.dir = os.path.realpath(self._tmp.name)
        os.chmod(self.dir, 0o700)
        self.addCleanup(self._tmp.cleanup)

    def write(self, name, data=SECRET + "\n", mode=0o600):
        path = os.path.join(self.dir, name)
        raw = data if isinstance(data, bytes) else data.encode("utf-8")
        with open(path, "wb") as fh:
            fh.write(raw)
        os.chmod(path, mode)
        return path


def run_probe(url, ref, directory=None, **kw):
    kw.setdefault("timeout", 3.0)
    return ie.probe(url, "demo-model", active_probe=True, credential_ref_arg=ref, credentials_directory=directory, **kw)


def dumps(result):
    return json.dumps(result)


# ---------------------------------------------------------------------------
# credential_ref.py: the reader
# ---------------------------------------------------------------------------


class TestParseRef(unittest.TestCase):
    def test_only_two_kinds_and_no_echo_of_other_values(self):
        self.assertEqual(cr.parse_ref("file:/x"), "file")
        self.assertEqual(cr.parse_ref("systemd:name"), "systemd")
        for bad in ("", "sk-abc123", SECRET, "env:HOME", "FILE:/x", "http://x", "file", "systemd", " file:/x", None, 5):
            self.assertIsNone(cr.parse_ref(bad), repr(bad))


class TestReadFileForm(TempDirCase):
    def read(self, path, **kw):
        return cr.read_credential("file:" + path, {}, **kw)

    def refusal(self, path, **kw):
        with self.assertRaises(cr.CredentialRefused) as ctx:
            self.read(path, **kw)
        return ctx.exception.reason

    def test_reads_a_0600_file_and_strips_one_trailing_newline(self):
        self.assertEqual(self.read(self.write("a")).bearer_header(), "Bearer " + SECRET)
        self.assertEqual(self.read(self.write("b", SECRET)).bearer_header(), "Bearer " + SECRET)
        self.assertEqual(self.read(self.write("c", SECRET + "\r\n")).bearer_header(), "Bearer " + SECRET)

    def test_0400_is_accepted_because_it_has_no_extra_bits(self):
        self.assertEqual(self.read(self.write("ro", mode=0o400)).bearer_header(), "Bearer " + SECRET)

    def test_a_token_of_exactly_the_bound_is_accepted(self):
        self.assertTrue(self.read(self.write("big", "a" * cr.MAX_CREDENTIAL_BYTES)).bearer_header().endswith("a"))

    def test_missing_file(self):
        self.assertEqual(self.refusal(os.path.join(self.dir, "nope")), "credential_missing")
        self.assertEqual(self.refusal(os.path.join(self.dir, "a", "b")), "credential_missing")
        self.write("plain")
        self.assertEqual(self.refusal(os.path.join(self.dir, "plain", "x")), "credential_missing")

    def test_not_a_regular_file(self):
        self.assertEqual(self.refusal(self.dir), "credential_not_regular")
        fifo = os.path.join(self.dir, "fifo")
        os.mkfifo(fifo, 0o600)
        self.assertEqual(self.refusal(fifo), "credential_not_regular")
        self.assertEqual(self.refusal("/dev/null"), "credential_not_regular")

    def test_symlink_is_never_followed(self):
        target = self.write("target")
        link = os.path.join(self.dir, "link")
        os.symlink(target, link)
        self.assertEqual(self.refusal(link), "credential_symlink")
        dangling = os.path.join(self.dir, "dangling")
        os.symlink(os.path.join(self.dir, "gone"), dangling)
        self.assertEqual(self.refusal(dangling), "credential_symlink")

    def test_symlink_swapped_in_after_the_check_is_refused_by_o_nofollow(self):
        target = self.write("target")
        link = os.path.join(self.dir, "swap")
        os.symlink(target, link)
        real = os.lstat(target)
        # lstat reports a regular file (as if the link was swapped in later):
        with mock.patch.object(cr.os, "lstat", return_value=real):
            self.assertEqual(self.refusal(link), "credential_symlink")

    def test_a_file_replaced_between_lstat_and_open_is_refused(self):
        a = self.write("a")
        b = self.write("b")
        with mock.patch.object(cr.os, "lstat", return_value=os.lstat(b)):
            self.assertEqual(self.refusal(a), "credential_changed")

    def test_wrong_modes(self):
        for mode in (0o644, 0o640, 0o604, 0o660, 0o666, 0o700, 0o610, 0o4600, 0o2600, 0o1600):
            path = self.write(f"m{mode:o}", mode=mode)
            self.assertEqual(self.refusal(path), "credential_mode_too_open", oct(mode))

    def test_owner_must_be_the_effective_uid(self):
        path = self.write("owned")
        self.assertEqual(self.refusal(path, euid=lambda: os.geteuid() + 1), "credential_owner_mismatch")
        self.assertEqual(self.read(path, euid=os.geteuid).bearer_header(), "Bearer " + SECRET)

    def test_empty_and_newline_only(self):
        self.assertEqual(self.refusal(self.write("empty", "")), "credential_empty")
        self.assertEqual(self.refusal(self.write("nl", "\n")), "credential_empty")
        self.assertEqual(self.refusal(self.write("crlf", "\r\n")), "credential_empty")

    def test_oversized(self):
        self.assertEqual(self.refusal(self.write("huge", "a" * (cr.MAX_CREDENTIAL_BYTES + 1))), "credential_too_large")
        self.assertEqual(self.refusal(self.write("huge2", "a" * 100000)), "credential_too_large")

    def test_malformed_tokens(self):
        cases = {
            "space": "tok en",
            "lead": " token",
            "trail": "token \n",
            "tab": "tok\ten",
            "two-lines": "line1\nline2\n",
            "double-nl": "token\n\n",
            "cr": "tok\ren",
            "nul": "tok\x00en",
            "ctl": "tok\x07en",
            "del": "tok\x7fen",
            "nonascii": "tokén",
        }
        for name, content in cases.items():
            path = self.write(name, content.encode("utf-8"))
            self.assertEqual(self.refusal(path), "credential_malformed", name)

    def test_invalid_file_paths(self):
        for bad in ("", "relative/path", "./x", "/a/../b", "//x", "/a//b", "/a/", "/x\x00y", "/" + "a" * 5000):
            with self.assertRaises(cr.CredentialRefused) as ctx:
                cr.read_credential("file:" + bad, {})
            self.assertEqual(ctx.exception.reason, "credential_path_invalid", repr(bad[:20]))

    def test_unreadable_file(self):
        path = self.write("noperm", mode=0o600)
        with mock.patch.object(cr.os, "open", side_effect=PermissionError(13, "denied")):
            self.assertEqual(self.refusal(path), "credential_unreadable")


class TestReadSystemdForm(TempDirCase):
    def read(self, name, directory="__dir__", **kw):
        env = {} if directory is None else {"CREDENTIALS_DIRECTORY": self.dir if directory == "__dir__" else directory}
        return cr.read_credential("systemd:" + name, env, **kw)

    def refusal(self, name, directory="__dir__"):
        with self.assertRaises(cr.CredentialRefused) as ctx:
            self.read(name, directory)
        return ctx.exception.reason

    def test_reads_a_file_under_credentials_directory(self):
        self.write("api-token", mode=0o400)
        self.assertEqual(self.read("api-token").bearer_header(), "Bearer " + SECRET)

    def test_owner_check_is_for_the_file_form_only(self):
        self.write("tok")
        self.assertEqual(self.read("tok", euid=lambda: os.geteuid() + 1).bearer_header(), "Bearer " + SECRET)

    def test_credentials_directory_unset_or_empty(self):
        self.write("tok")
        self.assertEqual(self.refusal("tok", directory=None), "credentials_directory_unset")
        self.assertEqual(self.refusal("tok", directory=""), "credentials_directory_unset")

    def test_credentials_directory_must_be_absolute_and_normal(self):
        for bad in ("relative", "./x", self.dir + "/../x", "//x", self.dir + "/"):
            self.assertEqual(self.refusal("tok", directory=bad), "credentials_directory_invalid", bad)

    def test_path_traversal_and_bad_names(self):
        self.write("tok")
        for bad in ("", "../tok", "..", ".", "a/b", "/etc/passwd", ".hidden", "-lead", "a..b", "a\x00b", "a b", "tok/", "x" * 200, "%2e%2e"):
            self.assertEqual(self.refusal(bad), "credential_name_invalid", repr(bad))

    def test_file_checks_apply_to_the_systemd_file_too(self):
        self.assertEqual(self.refusal("absent"), "credential_missing")
        self.write("open", mode=0o640)
        self.assertEqual(self.refusal("open"), "credential_mode_too_open")
        self.write("empty", "")
        self.assertEqual(self.refusal("empty"), "credential_empty")
        self.write("bad", "a b")
        self.assertEqual(self.refusal("bad"), "credential_malformed")
        os.symlink(self.write("real"), os.path.join(self.dir, "lnk"))
        self.assertEqual(self.refusal("lnk"), "credential_symlink")
        os.mkdir(os.path.join(self.dir, "sub"))
        self.assertEqual(self.refusal("sub"), "credential_not_regular")


class TestCredentialObjectNeverPrints(unittest.TestCase):
    def test_redacted_everywhere(self):
        c = cr.Credential(SECRET)
        for text in (repr(c), str(c), f"{c}", "%s" % c, "%r" % c, format(c, ">40"), repr([c]), str({"k": c}), f"{c!r}"):
            self.assertNotIn(SECRET, text)
            self.assertIn("REDACTED", text)
        with self.assertRaises(TypeError):
            pickle.dumps(c)
        with self.assertRaises(TypeError):
            copy.copy(c)
        with self.assertRaises(TypeError):
            copy.deepcopy(c)
        with self.assertRaises(AttributeError):
            c.other = 1
        self.assertFalse(hasattr(c, "__dict__"))

    def test_refusal_exceptions_carry_only_a_code(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "bad")
            with open(path, "w") as fh:
                fh.write(SECRET + " with space\n")
            os.chmod(path, 0o600)
            with self.assertRaises(cr.CredentialRefused) as ctx:
                cr.read_credential("file:" + path, {})
        exc = ctx.exception
        rendered = "".join(traceback.format_exception(type(exc), exc, exc.__traceback__))
        self.assertEqual(str(exc), "credential_malformed")
        self.assertNotIn(SECRET, rendered + repr(exc) + repr(exc.args))
        self.assertNotIn(path, str(exc) + repr(exc.args))
        self.assertIsNone(exc.__cause__)


# ---------------------------------------------------------------------------
# End to end through probe(): what is sent, to whom, and what is reported
# ---------------------------------------------------------------------------


class TestCredentialIsSentOnlyAsBearer(TempDirCase):
    def test_file_form_attaches_one_bearer_header_to_every_request(self):
        path = self.write("tok")
        with Stub() as stub:
            result = run_probe(stub.url, "file:" + path, probe_tool_call=True, probe_stream=True)
        self.assertEqual(result["status"], "pass", layer_states(result))
        self.assertTrue(result["ready"])
        self.assertEqual([r["method"] for r in stub.requests], ["GET", "POST", "POST", "POST"])
        for req in stub.requests:
            self.assertEqual(req["headers"].get("authorization"), "Bearer " + SECRET)
            for other in ("cookie", "proxy-authorization", "x-api-key", "api-key"):
                self.assertNotIn(other, req["headers"])
            # never in the body or the path
            self.assertNotIn(SECRET, req["body"])
            self.assertNotIn(SECRET, req["path"])
        self.assertEqual(result["limits"]["credentials_sent"], True)
        self.assertEqual(result["limits"]["credential"], {"kind": "file", "status": "used", "reason": None})
        self.assertEqual(layer_states(result)["credential"], ("pass", None))
        self.assertEqual(result["layers"]["credential"]["signals"], {"kind": "file"})
        self.assertEqual(result["layers"]["credential"]["authority"], "omes-host")

    def test_systemd_form(self):
        self.write("api-token", mode=0o400)
        with Stub() as stub:
            result = run_probe(stub.url, "systemd:api-token", directory=self.dir)
        self.assertTrue(result["ready"], layer_states(result))
        self.assertEqual(stub.requests[0]["headers"]["authorization"], "Bearer " + SECRET)
        self.assertEqual(result["limits"]["credential"], {"kind": "systemd", "status": "used", "reason": None})

    def test_credential_layer_sits_after_policy_and_is_json_clean(self):
        path = self.write("tok")
        with Stub() as stub:
            result = run_probe(stub.url, "file:" + path)
        names = list(result["layers"])
        self.assertEqual(names[names.index("policy") + 1], "credential")
        text = dumps(result)
        self.assertNotIn(SECRET, text)
        self.assertNotIn(path, text)
        self.assertNotIn(self.dir, text)

    def test_the_token_is_never_followed_through_a_redirect(self):
        path = self.write("tok")
        with Stub() as elsewhere:
            with Stub(status=302, headers={"Location": elsewhere.url + "/v1/models"}) as stub:
                result = run_probe(stub.url, "file:" + path)
        self.assertEqual(result["layers"]["api"]["reason"], "redirect_not_followed")
        self.assertFalse(result["ready"])
        self.assertEqual(elsewhere.requests, [])
        self.assertEqual(len(stub.requests), 1)

    def test_the_credential_is_read_only_after_policy_and_only_once(self):
        path = self.write("tok")
        with Stub() as stub:
            with mock.patch.object(cr, "read_credential", wraps=cr.read_credential) as reader:
                run_probe(stub.url, "file:" + path, probe_tool_call=True, probe_stream=True)
        self.assertEqual(reader.call_count, 1)

    def test_a_401_with_the_credential_is_credential_rejected_never_ready(self):
        path = self.write("tok")
        for code in (401, 403):
            with Stub(status=code) as stub:
                result = run_probe(stub.url, "file:" + path)
            self.assertEqual(result["status"], "unknown")
            self.assertFalse(result["ready"])
            self.assertEqual(result["layers"]["api"]["reason"], "credential_rejected")
            self.assertEqual(result["limits"]["credential"]["status"], "used")
            self.assertTrue(result["limits"]["credentials_sent"])
            self.assertNotIn(SECRET, dumps(result))
            self.assertIn("credential", result["layers"]["api"]["remediation"])

    def test_a_401_on_the_probe_post_is_credential_rejected(self):
        path = self.write("tok")
        with Stub(chat_status=401) as stub:
            result = run_probe(stub.url, "file:" + path)
        self.assertEqual(layer_states(result)["active_probe"], ("unknown", "credential_rejected"))
        self.assertFalse(result["ready"])

    def test_without_the_flag_a_401_still_says_auth_required(self):
        with Stub(status=401) as stub:
            result = ie.probe(stub.url, "demo-model", active_probe=True, timeout=3.0)
        self.assertEqual(result["layers"]["api"]["reason"], "auth_required")
        self.assertNotIn("authorization", stub.requests[0]["headers"])


class TestRefusalsSendNothing(TempDirCase):
    def assertRefused(self, result, stub, reason, kind):
        self.assertEqual(stub.requests, [], "a refused credential must send no request at all")
        self.assertEqual(result["status"], "fail")
        self.assertFalse(result["ready"])
        self.assertEqual(layer_states(result)["credential"], ("fail", reason))
        self.assertEqual(layer_states(result)["network"][0], "not_applicable")
        self.assertEqual(layer_states(result)["active_probe"][1], "skipped_prior_failure")
        self.assertEqual(result["limits"]["credential"], {"kind": kind, "status": "refused", "reason": reason})
        self.assertIs(result["limits"]["credentials_sent"], False)
        self.assertIs(result["limits"]["prompt_sent"], False)
        self.assertTrue(result["layers"]["credential"]["remediation"])
        self.assertNotIn(SECRET, dumps(result))

    def check(self, ref, reason, directory=None, kind="file", setup=None):
        with Stub() as stub:
            result = run_probe(stub.url, ref, directory)
        self.assertRefused(result, stub, reason, kind)

    def test_every_file_form_refusal(self):
        os.mkfifo(os.path.join(self.dir, "fifo"), 0o600)
        os.symlink(self.write("real"), os.path.join(self.dir, "link"))
        cases = [
            ("file:" + os.path.join(self.dir, "missing"), "credential_missing"),
            ("file:" + self.dir, "credential_not_regular"),
            ("file:" + os.path.join(self.dir, "fifo"), "credential_not_regular"),
            ("file:" + os.path.join(self.dir, "link"), "credential_symlink"),
            ("file:" + self.write("wide", mode=0o644), "credential_mode_too_open"),
            ("file:" + self.write("empty", ""), "credential_empty"),
            ("file:" + self.write("big", "a" * 5000), "credential_too_large"),
            ("file:" + self.write("spaced", SECRET + " x"), "credential_malformed"),
            ("file:relative/path", "credential_path_invalid"),
            ("file:/a/../b", "credential_path_invalid"),
        ]
        for ref, reason in cases:
            with self.subTest(reason=reason, ref=ref.split(self.dir)[-1]):
                self.check(ref, reason)

    def test_owner_mismatch(self):
        path = self.write("tok")
        with mock.patch.object(cr.os, "geteuid", return_value=os.geteuid() + 1):
            self.check("file:" + path, "credential_owner_mismatch")

    def test_every_systemd_form_refusal(self):
        self.write("wide", mode=0o644)
        self.check("systemd:tok", "credentials_directory_unset", None, "systemd")
        self.check("systemd:tok", "credentials_directory_unset", "", "systemd")
        self.check("systemd:tok", "credentials_directory_invalid", "relative", "systemd")
        self.check("systemd:../tok", "credential_name_invalid", self.dir, "systemd")
        self.check("systemd:a/b", "credential_name_invalid", self.dir, "systemd")
        self.check("systemd:absent", "credential_missing", self.dir, "systemd")
        self.check("systemd:wide", "credential_mode_too_open", self.dir, "systemd")

    def test_no_unauthenticated_fallback_after_a_refusal(self):
        # The same endpoint is reachable and would answer a plain request, yet
        # a refused credential means no request is made.
        with Stub() as stub:
            result = run_probe(stub.url, "file:" + os.path.join(self.dir, "missing"))
        self.assertEqual(stub.requests, [])
        self.assertEqual(result["layers"]["api"]["status"], "not_applicable")


class TestCredentialPolicy(TempDirCase):
    def test_a_bearer_token_is_never_sent_over_plain_http_to_a_non_loopback_address(self):
        path = self.write("tok")
        with NoNetwork(), mock.patch.object(cr, "read_credential", side_effect=AssertionError("file must not be read")):
            result = run_probe("http://model.test:8000", "file:" + path, resolver=FakeResolver(["10.0.0.5"]))
        self.assertEqual(layer_states(result)["credential"], ("fail", "credential_plaintext_non_loopback"))
        self.assertEqual(result["limits"]["credential"], {"kind": "file", "status": "refused", "reason": "credential_plaintext_non_loopback"})
        self.assertFalse(result["ready"])

    def test_a_mixed_loopback_and_private_answer_over_http_is_refused_too(self):
        path = self.write("tok")
        with NoNetwork():
            result = run_probe("http://model.test:8000", "file:" + path, resolver=FakeResolver(["127.0.0.1", "10.0.0.5"]))
        self.assertEqual(layer_states(result)["credential"], ("fail", "credential_plaintext_non_loopback"))

    def test_the_credential_is_not_read_when_the_destination_is_refused(self):
        path = self.write("tok")
        with NoNetwork(), mock.patch.object(cr, "read_credential", side_effect=AssertionError("file must not be read")):
            for url, answers in (("http://model.test:8000", ["93.184.216.34"]), ("http://model.test:8000", ["169.254.169.254"])):
                result = run_probe(url, "file:" + path, resolver=FakeResolver(answers))
                self.assertEqual(layer_states(result)["credential"], ("not_applicable", "skipped_prior_failure"))
                self.assertEqual(result["limits"]["credential"], {"kind": "file", "status": "not_used", "reason": "skipped_prior_failure"})
                self.assertIs(result["limits"]["credentials_sent"], False)
                self.assertFalse(result["ready"])

    def test_config_failure_skips_the_credential(self):
        path = self.write("tok")
        with NoNetwork(), mock.patch.object(cr, "read_credential", side_effect=AssertionError("file must not be read")):
            result = run_probe("ftp://x", "file:" + path)
        self.assertEqual(layer_states(result)["credential"], ("not_applicable", "skipped_prior_failure"))

    def test_connection_refused_after_reading_reports_no_credential_sent(self):
        path = self.write("tok")
        result = run_probe("http://127.0.0.1:1", "file:" + path)
        self.assertFalse(result["ready"])
        self.assertEqual(result["limits"]["credential"]["status"], "used")
        self.assertIs(result["limits"]["credentials_sent"], False)
        self.assertNotIn(SECRET, dumps(result))

    def test_programming_misuse_raises_without_echoing_the_reference(self):
        with self.assertRaises(ValueError) as ctx:
            ie.probe("http://127.0.0.1:1", "m", credential_ref_arg="file:/x")  # no active_probe
        self.assertNotIn("/x", str(ctx.exception))
        with self.assertRaises(ValueError) as ctx:
            ie.probe("http://127.0.0.1:1", "m", active_probe=True, credential_ref_arg=SECRET)
        self.assertNotIn(SECRET, str(ctx.exception))


# ---------------------------------------------------------------------------
# No environment variable carries or enables a credential
# ---------------------------------------------------------------------------


class TestEnvironmentCannotEnableOrCarryACredential(TempDirCase):
    def test_no_environment_variable_enables_credential_use(self):
        path = self.write("tok")
        self.write("api-token")
        with Stub() as stub:
            env = {
                "OMES_INFERENCE_ENDPOINT": stub.url,
                "OMES_INFERENCE_MODEL": "demo-model",
                "OMES_INFERENCE_CREDENTIAL_REF": "file:" + path,
                "OMES_CREDENTIAL_REF": "file:" + path,
                "OMES_INFERENCE_CREDENTIAL": SECRET,
                "OMES_INFERENCE_API_KEY": SECRET,
                "OMES_INFERENCE_TOKEN": SECRET,
                "OPENAI_API_KEY": SECRET,
                "HERMES_API_KEY": SECRET,
                "CREDENTIALS_DIRECTORY": self.dir,
            }
            result = ie.run(["--active-probe"], env=env)
        self.assertEqual([r["method"] for r in stub.requests], ["GET", "POST"])
        for req in stub.requests:
            self.assertNotIn("authorization", req["headers"])
            self.assertNotIn(SECRET, json.dumps(req))
        self.assertNotIn("credential", result["layers"])
        self.assertNotIn("credential", result["limits"])
        self.assertIs(result["limits"]["credentials_sent"], False)
        self.assertNotIn(SECRET, dumps(result))

    def test_credentials_directory_alone_does_not_enable_anything_without_the_flag(self):
        self.write("tok")
        with Stub() as stub:
            ie.run([], env={"OMES_INFERENCE_ENDPOINT": stub.url, "OMES_INFERENCE_MODEL": "demo-model", "CREDENTIALS_DIRECTORY": self.dir})
        self.assertEqual(len(stub.requests), 1)
        self.assertNotIn("authorization", stub.requests[0]["headers"])

    def test_only_credentials_directory_is_read_and_only_for_the_systemd_form(self):
        path = self.write("tok")
        self.write("api-token")
        with Stub() as stub:
            env = {"OMES_INFERENCE_ENDPOINT": stub.url, "OMES_INFERENCE_MODEL": "demo-model", "CREDENTIALS_DIRECTORY": self.dir}
            result = ie.run(["--active-probe", "--credential-ref", "file:" + path], env=env)
            result2 = ie.run(["--active-probe", "--credential-ref", "systemd:api-token"], env=env)
        self.assertTrue(result["ready"])
        self.assertTrue(result2["ready"])
        self.assertEqual({r["headers"]["authorization"] for r in stub.requests}, {"Bearer " + SECRET})
        # the systemd form without the variable is refused, never guessed
        with Stub() as stub2:
            refused = ie.run(["--active-probe", "--credential-ref", "systemd:api-token"], env={"OMES_INFERENCE_ENDPOINT": stub2.url, "OMES_INFERENCE_MODEL": "demo-model"})
        self.assertEqual(refused["limits"]["credential"]["reason"], "credentials_directory_unset")
        self.assertEqual(stub2.requests, [])

    def test_credential_module_reads_no_environment_beyond_the_directory(self):
        with open(os.path.join(base.HEALTH_DIR, "credential_ref.py"), encoding="utf-8") as fh:
            src = fh.read()
        for forbidden in ("getenv", "os.environ[", "environ.items", "environ.keys", "environ.copy"):
            self.assertNotIn(forbidden, src)
        # the probe hands credential resolution a one-key mapping, nothing else
        with open(os.path.join(base.HEALTH_DIR, "inference_endpoint.py"), encoding="utf-8") as fh:
            src = fh.read()
        self.assertIn('{"CREDENTIALS_DIRECTORY": credentials_directory or ""}', src)


# ---------------------------------------------------------------------------
# Output hygiene through the real CLI, and the unchanged default output
# ---------------------------------------------------------------------------


class TestCli(TempDirCase):
    # Reuse the existing CLI runner of the active-probe tests (it only uses
    # the module-level SCRIPT), rather than a second direct subprocess call.
    run_cli = base.TestActiveProbeCli.run_cli

    def test_success_prints_no_secret_and_no_path_anywhere(self):
        path = self.write("tok")
        with Stub() as stub:
            proc = self.run_cli("--active-probe", "--probe-tool-call", "--probe-stream", "--credential-ref", "file:" + path, "--endpoint", stub.url, "--model", "demo-model")
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        combined = proc.stdout + proc.stderr
        self.assertNotIn(SECRET, combined)
        self.assertNotIn(path, combined)
        self.assertNotIn(self.dir, combined)
        out = json.loads(proc.stdout)
        self.assertEqual(out["limits"]["credential"], {"kind": "file", "status": "used", "reason": None})
        self.assertEqual(proc.stderr, "")

    def test_systemd_form_through_the_cli(self):
        self.write("api-token", mode=0o400)
        with Stub() as stub:
            proc = self.run_cli("--active-probe", "--credential-ref", "systemd:api-token", "--endpoint", stub.url, "--model", "demo-model", env={"CREDENTIALS_DIRECTORY": self.dir})
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertEqual(json.loads(proc.stdout)["limits"]["credential"]["kind"], "systemd")
        self.assertNotIn(SECRET, proc.stdout + proc.stderr)

    def test_refusal_exit_code_and_hygiene(self):
        path = self.write("bad", SECRET + " trailing words")
        with Stub() as stub:
            proc = self.run_cli("--active-probe", "--credential-ref", "file:" + path, "--endpoint", stub.url, "--model", "demo-model")
        self.assertEqual(proc.returncode, 7)
        self.assertNotIn(SECRET, proc.stdout + proc.stderr)
        self.assertEqual(json.loads(proc.stdout)["limits"]["credential"]["reason"], "credential_malformed")
        self.assertEqual(stub.requests, [])

    def test_usage_errors_exit_2_and_never_echo_the_value(self):
        path = self.write("tok")
        with Stub() as stub:
            no_active = self.run_cli("--credential-ref", "file:" + path, "--endpoint", stub.url, "--model", "demo-model")
            pasted = self.run_cli("--active-probe", "--credential-ref", SECRET, "--endpoint", stub.url, "--model", "demo-model")
            pasted_eq = self.run_cli("--active-probe", f"--credential-ref={SECRET}", "--endpoint", stub.url, "--model", "demo-model")
            env_kind = self.run_cli("--active-probe", "--credential-ref", "env:HOME", "--endpoint", stub.url, "--model", "demo-model")
            missing_value = self.run_cli("--active-probe", "--endpoint", stub.url, "--credential-ref")
        for proc in (no_active, pasted, pasted_eq, env_kind, missing_value):
            self.assertEqual(proc.returncode, 2, proc.stderr)
            self.assertEqual(proc.stdout, "")
            self.assertNotIn(SECRET, proc.stderr)
            self.assertNotIn(path, proc.stderr.replace("usage:", ""))
        self.assertEqual(stub.requests, [])

    def test_in_process_usage_error_does_not_echo_the_value(self):
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err), self.assertRaises(SystemExit) as ctx:
            ie.run(["--active-probe", "--credential-ref", SECRET], env={})
        self.assertEqual(ctx.exception.code, 2)
        self.assertNotIn(SECRET, out.getvalue() + err.getvalue())


class TestDefaultOutputIsUnchanged(unittest.TestCase):
    EXPECTED_LIMITS = ["allowed_probes", "scope", "timeout_seconds", "max_response_bytes", "redirects_followed", "prompt_sent", "credentials_sent"]

    def fixed_now(self):
        import datetime

        return lambda: datetime.datetime(2026, 12, 8, 0, 0, 0, tzinfo=datetime.timezone.utc)

    def test_default_and_active_outputs_have_no_credential_fields(self):
        with Stub() as stub:
            plain = ie.probe(stub.url, "demo-model", timeout=3.0)
            act = ie.probe(stub.url, "demo-model", timeout=3.0, active_probe=True)
        for result in (plain, act):
            self.assertEqual(list(result["layers"]), list(ie.LAYER_ORDER))
            self.assertNotIn("credential", result["limits"])
            self.assertIs(result["limits"]["credentials_sent"], False)
        self.assertEqual(list(plain["limits"]), self.EXPECTED_LIMITS)
        self.assertEqual(list(plain), ["target", "evidence_version", "endpoint", "status", "ready", "checked_at", "freshness", "layers", "limits"])
        for req in stub.requests:
            self.assertNotIn("authorization", req["headers"])

    def test_output_is_identical_with_and_without_ambient_credential_environment(self):
        now = self.fixed_now()
        with Stub() as stub:
            a = ie.run(["--active-probe", "--endpoint", stub.url, "--model", "demo-model"], env={}, now=now)
            b = ie.run(
                ["--active-probe", "--endpoint", stub.url, "--model", "demo-model"],
                env={"CREDENTIALS_DIRECTORY": "/nonexistent", "OMES_INFERENCE_CREDENTIAL_REF": "file:/nonexistent", "OPENAI_API_KEY": SECRET},
                now=now,
            )
        self.assertEqual(json.dumps(a, sort_keys=True), json.dumps(b, sort_keys=True))


if __name__ == "__main__":
    unittest.main()
