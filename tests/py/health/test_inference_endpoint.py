"""tests/py/health/test_inference_endpoint.py - unit tests for
lib/omes/py/health/{endpoint_guard,pinned_http,inference_endpoint}.py
(issue #292): read-only inference endpoint evidence.

No real network: every request goes to a stdlib stub server bound to
127.0.0.1 (ephemeral port) and every name lookup uses a fake resolver.
"""

from __future__ import annotations

import datetime
import json
import os
import shutil
import socket
import ssl
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from unittest import mock

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", ".."))
HEALTH_DIR = os.path.join(ROOT, "lib", "omes", "py", "health")
sys.path.insert(0, HEALTH_DIR)

import endpoint_guard as guard  # noqa: E402
import inference_endpoint as ie  # noqa: E402
import pinned_http  # noqa: E402
import model as health_model  # noqa: E402

SCRIPT = os.path.join(HEALTH_DIR, "inference_endpoint.py")

CHAT_OK = json.dumps({"object": "chat.completion", "choices": [{"index": 0, "message": {"role": "assistant", "content": "ok"}, "finish_reason": "stop"}]}).encode()
def _tool_resp(calls, content=None, finish="tool_calls"):
    return json.dumps({"choices": [{"index": 0, "message": {"role": "assistant", "content": content, "tool_calls": calls}, "finish_reason": finish}]}).encode()


def _call(name="omes_probe_echo", args='{"value": "ok"}', call_id="call_1", typ="function"):
    return {"id": call_id, "type": typ, "function": {"name": name, "arguments": args}}


def _sse(*events, done=True, eol="\n\n"):
    lines = [f"data: {json.dumps(e)}{eol}" for e in events]
    if done:
        lines.append(f"data: [DONE]{eol}")
    return "".join(lines).encode()


def _delta(text, finish=None):
    return {"choices": [{"index": 0, "delta": {"content": text}, "finish_reason": finish}]}


TOOL_OK = _tool_resp([_call()])
SSE_OK = _sse({"choices": [{"index": 0, "delta": {"role": "assistant"}, "finish_reason": None}]}, _delta("o"), _delta("k", "stop"))
MODELS_OK = json.dumps({"object": "list", "data": [{"id": "demo-model", "object": "model"}, {"id": "other"}]}).encode()


# ---------------------------------------------------------------------------
# Test doubles
# ---------------------------------------------------------------------------


class Stub:
    """A tiny configurable OpenAI-compatible stub that records requests."""

    def __init__(self, tls=None, **cfg):
        self.cfg = {"status": 200, "body": MODELS_OK}
        self.cfg.update(cfg)
        self.requests = []
        self.sni = []
        stub = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def handle_error(self, *_a):  # noqa: A003
                pass

            def do_GET(self):  # noqa: N802
                length = int(self.headers.get("Content-Length") or 0)
                raw = self.rfile.read(length) if length else b""
                stub.requests.append(
                    {
                        "method": self.command,
                        "path": self.path,
                        "headers": {k.lower(): v for k, v in self.headers.items()},
                        "body": raw.decode("utf-8", "replace"),
                    }
                )
                c = dict(stub.cfg)
                if self.command == "POST":
                    # chat_* keys override the shared config for the active probe;
                    # tool_* / stream_* do the same for the #354 capability probes.
                    kind = "chat"
                    if '"tools"' in stub.requests[-1]["body"]:
                        kind = "tool"
                    elif '"stream":true' in stub.requests[-1]["body"]:
                        kind = "stream"
                    prefix = kind + "_"
                    c.update({k[len(prefix):]: v for k, v in stub.cfg.items() if k.startswith(prefix)})
                    if prefix + "body" not in stub.cfg:
                        c["body"] = {"chat": CHAT_OK, "tool": TOOL_OK, "stream": SSE_OK}[kind]
                    if kind == "stream" and "stream_content_type" not in stub.cfg:
                        c["content_type"] = "text/event-stream"
                if c.get("delay"):
                    time.sleep(c["delay"])
                status = c["status"]
                if c.get("omit_date"):
                    self.send_response_only(status)
                else:
                    self.send_response(status)
                for key, value in (c.get("headers") or {}).items():
                    self.send_header(key, value)
                if c.get("endless"):
                    self.end_headers()
                    chunk = b"x" * 65536
                    try:
                        for _ in range(256):
                            self.wfile.write(chunk)
                    except OSError:
                        pass
                    return
                body = c["body"]
                if c.get("drip"):
                    self.send_header("Content-Type", c.get("content_type", "application/json"))
                    self.send_header("Content-Length", str(len(body)))
                    self.end_headers()
                    try:
                        for i in range(len(body)):
                            self.wfile.write(body[i : i + 1])
                            self.wfile.flush()
                            time.sleep(c["drip"])
                    except OSError:
                        pass
                    return
                self.send_header("Content-Type", c.get("content_type", "application/json"))
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            do_POST = do_PUT = do_DELETE = do_GET  # noqa: N815 - any verb is recorded

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.server.daemon_threads = True
        self.server.handle_error = lambda *_a: None  # clients that hit their deadline disconnect mid-write
        if tls:
            ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
            ctx.load_cert_chain(tls["cert"], tls["key"])

            def on_sni(_sock, name, _ctx):
                stub.sni.append(name)

            ctx.sni_callback = on_sni
            self.server.socket = ctx.wrap_socket(self.server.socket, server_side=True)
        self.thread = threading.Thread(target=self.server.serve_forever, kwargs={"poll_interval": 0.01}, daemon=True)

    def __enter__(self):
        self.thread.start()
        return self

    def __exit__(self, *exc):
        self.server.shutdown()
        self.server.server_close()

    @property
    def port(self) -> int:
        return self.server.server_address[1]

    @property
    def url(self) -> str:
        return f"http://127.0.0.1:{self.port}"


class FakeResolver:
    def __init__(self, *answers):
        self.answers = list(answers)
        self.calls = []

    def __call__(self, host, port):
        self.calls.append((host, port))
        idx = min(len(self.calls) - 1, len(self.answers) - 1)
        answer = self.answers[idx]
        if isinstance(answer, Exception):
            raise answer
        return list(answer)


def layer_states(result):
    return {name: (layer["status"], layer.get("reason")) for name, layer in result["layers"].items()}


def probe(url, model="demo-model", **kw):
    kw.setdefault("timeout", 3.0)
    return ie.probe(url, model, **kw)


class NoNetwork:
    """Context manager proving that no connection attempt is made."""

    def __enter__(self):
        self.patch = mock.patch.object(pinned_http, "get", side_effect=AssertionError("network used"))
        self.patch_request = mock.patch.object(pinned_http, "request", side_effect=AssertionError("network used"))
        self.mock = self.patch.start()
        self.patch_request.start()
        return self

    def __exit__(self, *exc):
        self.patch.stop()
        self.patch_request.stop()


# ---------------------------------------------------------------------------
# Endpoint parsing / URL attacks
# ---------------------------------------------------------------------------


class TestParseEndpoint(unittest.TestCase):
    def assertRejected(self, raw, reason=None):
        with self.assertRaises(guard.EndpointError) as cm:
            guard.parse_endpoint(raw)
        if reason:
            self.assertEqual(cm.exception.reason, reason, raw)

    def test_accepts_canonical_endpoints(self):
        cases = {
            "http://127.0.0.1:8000": ("http", "127.0.0.1", 8000, ""),
            "HTTP://LOCALHOST": ("http", "localhost", 80, ""),
            "https://localhost": ("https", "localhost", 443, ""),
            "http://[::1]:11434/v1": ("http", "::1", 11434, "/v1"),
            "http://10.0.0.5/prefix/": ("http", "10.0.0.5", 80, "/prefix"),
            "http://model_server.internal:8080": ("http", "model_server.internal", 8080, ""),
        }
        for raw, (scheme, host, port, base) in cases.items():
            ep = guard.parse_endpoint(raw)
            self.assertEqual((ep.scheme, ep.host, ep.port, ep.base_path), (scheme, host, port, base), raw)

    def test_hostile_schemes_are_rejected(self):
        for raw in (
            "file:///etc/passwd",
            "gopher://127.0.0.1:70/_x",
            "ftp://127.0.0.1/",
            "javascript:alert(1)",
            "data:text/plain,hi",
            "127.0.0.1:8000",  # no scheme: urlsplit reads the host as a scheme
            "localhost:8000",
            "ws://127.0.0.1:8000",
        ):
            self.assertRejected(raw, "scheme_not_allowed")

    def test_userinfo_is_rejected_and_never_echoed(self):
        for raw in ("http://a@b", "http://user:s3cret@127.0.0.1:8000", "http://127.0.0.1@evil.example/", "http://:tok@127.0.0.1"):
            self.assertRejected(raw, "userinfo_not_allowed")
            self.assertEqual(guard.redact_endpoint(raw), "[REDACTED]")

    def test_crlf_and_control_characters_are_rejected(self):
        for raw in (
            "http://127.0.0.1:8000/\r\nX-Injected: 1",
            "http://127.0.0.1:8000/\nGET / HTTP/1.1",
            "http://127.0.0.1:8000/\x00",
            "http://127.0.0.1:8000/ x",
            " http://127.0.0.1:8000",
            "http://127.0.0.1:8000\t",
            "http://127.0.0.1:8000/\x7f",
            "http://127.0.0.1\\@evil.example/",
        ):
            self.assertRejected(raw, "invalid_url")

    def test_non_ascii_and_oversized_urls_are_rejected(self):
        self.assertRejected("http://ｌocalhost/", "invalid_url")
        self.assertRejected("http://" + "a" * 3000, "invalid_url")

    def test_query_fragment_and_odd_paths_are_rejected(self):
        self.assertRejected("http://127.0.0.1:8000/?a=b", "query_not_allowed")
        self.assertRejected("http://127.0.0.1:8000/#frag", "query_not_allowed")
        self.assertRejected("http://127.0.0.1:8000?x", "query_not_allowed")
        for raw in ("http://localhost/../x", "http://localhost//x", "http://localhost/%2e%2e/", "http://localhost/a;b", "http://localhost/./a"):
            self.assertRejected(raw, "invalid_path")

    def test_bad_ports_and_hosts(self):
        self.assertRejected("http://127.0.0.1:99999", "invalid_port")
        self.assertRejected("http://127.0.0.1:0", "invalid_port")
        self.assertRejected("http://127.0.0.1:abc", "invalid_port")
        self.assertRejected("http://[::1", "invalid_url")
        self.assertRejected("http://", "invalid_url")
        self.assertRejected("http://[fe80::1%25eth0]/", "invalid_host")
        self.assertRejected("http://bad_-.host-/", "invalid_host")

    def test_numeric_encoded_hosts_are_rejected(self):
        for raw in ("http://2130706433/", "http://0x7f.1/", "http://0177.0.0.1/", "http://127.1/", "http://127.000.000.001/", "http://0x7f000001/"):
            self.assertRejected(raw, "non_canonical_ip_host")

    def test_non_string_input(self):
        for raw in (None, "", 7, b"http://127.0.0.1", ["http://127.0.0.1"]):
            self.assertRejected(raw)

    def test_probe_path_is_allowlisted_and_not_duplicated(self):
        self.assertEqual(guard.parse_endpoint("http://127.0.0.1:1").probe_path, "/v1/models")
        self.assertEqual(guard.parse_endpoint("http://127.0.0.1:1/v1").probe_path, "/v1/models")
        self.assertEqual(guard.parse_endpoint("http://127.0.0.1:1/proxy").probe_path, "/proxy/v1/models")
        self.assertEqual(guard.ALLOWED_PROBES, (("GET", "/v1/models"),))

    def test_host_header_forms(self):
        self.assertEqual(guard.parse_endpoint("http://localhost").host_header, "localhost")
        self.assertEqual(guard.parse_endpoint("https://localhost:8443").host_header, "localhost:8443")
        self.assertEqual(guard.parse_endpoint("http://[::1]:81").host_header, "[::1]:81")

    def test_redact_never_echoes_rejected_input(self):
        for raw in ("http://u:p@127.0.0.1/?k=sk-secret#f", "file:///etc/shadow", "http://127.0.0.1/\r\nHost: x"):
            self.assertEqual(guard.redact_endpoint(raw), "[REDACTED]")
        self.assertEqual(guard.redact_endpoint("HTTP://LocalHost:8000/v1/"), "http://localhost:8000/v1")

    def test_path_prefix_is_never_echoed(self):
        """A path prefix may carry a gateway token; only "" and "/v1" are shown."""
        cases = {
            "http://127.0.0.1:8000": "http://127.0.0.1:8000",
            "http://127.0.0.1:8000/v1": "http://127.0.0.1:8000/v1",
            "http://127.0.0.1:8000/sk-CANARY123/v1": "http://127.0.0.1:8000/[REDACTED]/v1",
            "http://127.0.0.1:8000/gateway/CANARY456": "http://127.0.0.1:8000/[REDACTED]",
        }
        for raw, shown in cases.items():
            self.assertEqual(guard.redact_endpoint(raw), shown)
            self.assertNotIn("CANARY", guard.redact_endpoint(raw))
        # The real prefix is still what gets probed.
        self.assertEqual(guard.parse_endpoint("http://127.0.0.1:8000/sk-CANARY123/v1").probe_path, "/sk-CANARY123/v1/models")

    def test_model_id_alphabet(self):
        self.assertEqual(guard.validate_model_id("org/model-7b:q4_K.M@v1"), "org/model-7b:q4_K.M@v1")
        for bad in ("", "a b", "a;b", "a\nb", "x" * 300, None, "$(id)", "a`b"):
            self.assertIsNone(guard.validate_model_id(bad))


# ---------------------------------------------------------------------------
# Address classification / resolution policy
# ---------------------------------------------------------------------------


class TestClassifyIp(unittest.TestCase):
    def test_classes(self):
        table = {
            "127.0.0.1": "loopback",
            "127.5.5.5": "loopback",
            "::1": "loopback",
            "::ffff:127.0.0.1": "loopback",
            "10.1.2.3": "private",
            "172.16.0.1": "private",
            "172.31.255.255": "private",
            "192.168.1.1": "private",
            "::ffff:10.0.0.1": "private",
            "fd12:3456::1": "private",
            "fc00::1": "private",
            "172.32.0.1": "public_address",
            "8.8.8.8": "public_address",
            "::ffff:8.8.8.8": "public_address",
            "2001:4860:4860::8888": "public_address",
            "169.254.169.254": "metadata_address",
            "::ffff:169.254.169.254": "metadata_address",
            "fd00:ec2::254": "metadata_address",
            "100.100.100.200": "metadata_address",
            "169.254.170.2": "metadata_address",
            "169.254.1.1": "link_local_address",
            "fe80::1": "link_local_address",
            "0.0.0.0": "unspecified_address",
            "0.1.2.3": "unspecified_address",
            "::": "unspecified_address",
            "224.0.0.1": "multicast_address",
            "ff02::1": "multicast_address",
            "100.64.0.1": "reserved_address",
            "192.0.2.1": "reserved_address",
            "255.255.255.255": "reserved_address",
            "64:ff9b::7f00:1": "reserved_address",
            "2002:7f00:1::1": "reserved_address",
            "::7f00:1": "reserved_address",
            "not-an-ip": "unparseable_address",
            "fe80::1%eth0": "unparseable_address",
            "": "unparseable_address",
        }
        for value, expected in table.items():
            self.assertEqual(guard.classify_ip(value)[1], expected, value)

    def test_ipv4_mapped_is_unwrapped_to_canonical_ipv4(self):
        self.assertEqual(guard.classify_ip("::ffff:127.0.0.1"), ("127.0.0.1", "loopback"))
        self.assertEqual(guard.classify_ip("::ffff:7f00:1"), ("127.0.0.1", "loopback"))

    def test_scope(self):
        self.assertTrue(guard.address_allowed("loopback", guard.SCOPE_LOOPBACK))
        self.assertFalse(guard.address_allowed("private", guard.SCOPE_LOOPBACK))
        self.assertTrue(guard.address_allowed("private", guard.SCOPE_PRIVATE))
        for klass in ("public_address", "metadata_address", "link_local_address", "reserved_address", "unspecified_address", "multicast_address"):
            self.assertFalse(guard.address_allowed(klass, guard.SCOPE_PRIVATE))


class TestPolicyBlocksBeforeAnyRequest(unittest.TestCase):
    """policy-layer fail => pinned_http.get is never reached (no request)."""

    def run_policy(self, answers, scope="private", url="http://model.test:8000"):
        with NoNetwork():
            return probe(url, resolver=FakeResolver(answers), scope=scope)

    def assertBlocked(self, result, reason):
        self.assertEqual(result["status"], "fail")
        self.assertFalse(result["ready"])
        self.assertEqual(result["layers"]["policy"]["status"], "fail")
        self.assertEqual(result["layers"]["policy"]["reason"], reason)
        self.assertEqual(result["layers"]["network"]["status"], "not_applicable")

    def test_public_literal_ip(self):
        with NoNetwork():
            result = probe("http://8.8.8.8:8000")
        self.assertBlocked(result, "public_address")

    def test_public_hostname(self):
        self.assertBlocked(self.run_policy(["93.184.216.34"]), "public_address")

    def test_metadata_link_local_multicast_unspecified(self):
        self.assertBlocked(self.run_policy(["169.254.169.254"]), "metadata_address")
        self.assertBlocked(self.run_policy(["169.254.10.10"]), "link_local_address")
        self.assertBlocked(self.run_policy(["fe80::1"]), "link_local_address")
        self.assertBlocked(self.run_policy(["224.0.0.251"]), "multicast_address")
        self.assertBlocked(self.run_policy(["0.0.0.0"]), "unspecified_address")

    def test_ipv6_and_ipv4_mapped_ipv6(self):
        self.assertBlocked(self.run_policy(["2606:4700::1111"]), "public_address")
        self.assertBlocked(self.run_policy(["::ffff:8.8.8.8"]), "public_address")
        self.assertBlocked(self.run_policy(["::ffff:169.254.169.254"]), "metadata_address")
        with NoNetwork():
            self.assertBlocked(probe("http://[::ffff:8.8.8.8]:8000"), "public_address")

    def test_every_resolved_address_is_checked(self):
        self.assertBlocked(self.run_policy(["127.0.0.1", "93.184.216.34"]), "public_address")
        self.assertBlocked(self.run_policy(["93.184.216.34", "127.0.0.1"]), "public_address")
        self.assertBlocked(self.run_policy(["10.0.0.5", "::ffff:169.254.169.254"]), "metadata_address")

    def test_loopback_scope_rejects_private_ranges(self):
        self.assertBlocked(self.run_policy(["10.0.0.5"], scope="loopback"), "private_address_outside_scope")

    def test_private_scope_allows_rfc1918_and_ula(self):
        for address in ("10.0.0.5", "192.168.1.9", "fd12::5"):
            with self.subTest(address=address):
                # policy passes; the (refused) connection is what fails afterwards
                result = probe("http://model.test:1", resolver=FakeResolver([address]), timeout=0.5)
                self.assertEqual(result["layers"]["policy"]["status"], "pass")

    def test_resolution_failure_and_timeout(self):
        result = self.run_policy(socket.gaierror("nope"))
        self.assertEqual(result["layers"]["policy"]["reason"], "dns_resolution_failed")
        self.assertEqual(result["status"], "fail")
        result = self.run_policy([])
        self.assertEqual(result["layers"]["policy"]["reason"], "dns_resolution_failed")

        def hang(host, port):
            time.sleep(2)
            return ["127.0.0.1"]

        started = time.monotonic()
        with NoNetwork():
            result = probe("http://model.test:8000", resolver=hang, timeout=0.3)
        self.assertLess(time.monotonic() - started, 1.5)
        self.assertEqual(result["layers"]["policy"]["status"], "unknown")
        self.assertEqual(result["layers"]["policy"]["reason"], "dns_timeout")
        self.assertFalse(result["ready"])

    def test_system_resolver_is_not_used_for_ip_literals(self):
        with mock.patch.object(guard, "system_resolver", side_effect=AssertionError("resolver used")):
            ep = guard.parse_endpoint("http://127.0.0.1:9")
            self.assertEqual(guard.resolve_and_vet(ep, "private", None, 1.0), ["127.0.0.1"])


# ---------------------------------------------------------------------------
# End-to-end against the stub
# ---------------------------------------------------------------------------


class TestHappyPath(unittest.TestCase):
    def test_ready_when_model_is_advertised(self):
        with Stub() as stub:
            result = probe(stub.url)
        self.assertEqual(result["status"], "pass", layer_states(result))
        self.assertTrue(result["ready"])
        states = layer_states(result)
        self.assertEqual(states["config"][0], "pass")
        self.assertEqual(states["policy"][0], "pass")
        self.assertEqual(states["network"][0], "pass")
        self.assertEqual(states["tls"], ("not_applicable", "plaintext_http_loopback"))
        self.assertEqual(states["api"][0], "pass")
        self.assertEqual(states["model"][0], "pass")
        self.assertEqual(states["freshness"][0], "pass")
        self.assertEqual(states["active_probe"], ("not_applicable", "active_probe_not_run"))
        self.assertEqual(result["limits"]["prompt_sent"], False)
        self.assertEqual(result["limits"]["credentials_sent"], False)

    def test_exactly_one_allowlisted_read_only_request_without_credentials(self):
        with Stub() as stub:
            probe(stub.url)
        self.assertEqual(len(stub.requests), 1)
        req = stub.requests[0]
        self.assertEqual((req["method"], req["path"]), ("GET", "/v1/models"))
        for forbidden in ("authorization", "cookie", "proxy-authorization", "x-api-key", "content-length", "transfer-encoding"):
            self.assertNotIn(forbidden, req["headers"])
        self.assertEqual(req["headers"]["accept-encoding"], "identity")
        self.assertEqual(req["headers"]["host"], f"127.0.0.1:{stub.port}")

    def test_environment_credentials_and_proxies_are_never_used(self):
        env = {
            "HTTP_PROXY": "http://127.0.0.1:9",
            "http_proxy": "http://127.0.0.1:9",
            "OPENAI_API_KEY": "CANARY-openai-never-sent",
            "HF_TOKEN": "CANARY-hf-never-sent",
        }
        with Stub() as stub, mock.patch.dict(os.environ, env):
            result = probe(stub.url)
        self.assertTrue(result["ready"])
        self.assertEqual(len(stub.requests), 1)
        blob = json.dumps(stub.requests)
        self.assertNotIn("never-sent", blob)

    def test_base_path_prefix(self):
        with Stub() as stub:
            probe(stub.url + "/v1")
            probe(stub.url + "/gateway/")
        self.assertEqual([r["path"] for r in stub.requests], ["/v1/models", "/gateway/v1/models"])

    def test_dns_name_uses_vetted_address_and_original_host_header(self):
        with Stub() as stub:
            resolver = FakeResolver(["127.0.0.1"])
            result = probe(f"http://model.test:{stub.port}", resolver=resolver)
        self.assertTrue(result["ready"], layer_states(result))
        self.assertEqual(resolver.calls, [("model.test", stub.port)])
        self.assertEqual(stub.requests[0]["headers"]["host"], f"model.test:{stub.port}")

    def test_ipv4_mapped_loopback_connects_via_unwrapped_ipv4(self):
        with Stub() as stub:
            result = probe(f"http://model.test:{stub.port}", resolver=FakeResolver(["::ffff:127.0.0.1"]))
        self.assertTrue(result["ready"], layer_states(result))

    def test_non_loopback_private_http_is_flagged_but_not_a_failure(self):
        layer = ie._plaintext_layer({"private"}, "2026-01-01T00:00:00Z")
        self.assertEqual(layer["status"], "not_applicable")
        self.assertEqual(layer["reason"], "plaintext_http_non_loopback")
        self.assertIn("https", layer["remediation"])


class TestNotConfiguredAndInvalid(unittest.TestCase):
    def test_nothing_configured_is_not_applicable_and_not_ready(self):
        with NoNetwork():
            for empty in (None, ""):
                result = ie.probe(empty, "demo-model")
                self.assertEqual(result["status"], "not_applicable")
                self.assertFalse(result["ready"])
                self.assertIsNone(result["endpoint"])
                self.assertEqual(result["layers"]["config"]["reason"], "endpoint_not_configured")
                for name in ("policy", "network", "tls", "api", "model", "freshness"):
                    self.assertEqual(result["layers"][name]["status"], "not_applicable")
                    self.assertIsNone(result["layers"][name]["remediation"])

    def test_invalid_endpoints_fail_in_config_without_a_request(self):
        with NoNetwork():
            for raw, reason in (
                ("file:///etc/passwd", "scheme_not_allowed"),
                ("http://a@b", "userinfo_not_allowed"),
                ("http://127.0.0.1:1/\r\nX: y", "invalid_url"),
                ("http://2130706433/", "non_canonical_ip_host"),
            ):
                result = ie.probe(raw, "demo-model")
                self.assertEqual(result["status"], "fail", raw)
                self.assertEqual(result["layers"]["config"]["reason"], reason, raw)
                self.assertEqual(result["endpoint"], "[REDACTED]")
                self.assertFalse(result["ready"])

    def test_invalid_model_id_and_scope(self):
        with NoNetwork():
            self.assertEqual(ie.probe("http://127.0.0.1:1", "a b;c")["layers"]["config"]["reason"], "invalid_model_id")
            self.assertEqual(ie.probe("http://127.0.0.1:1", "m", scope="public")["layers"]["config"]["reason"], "invalid_scope")

    def test_missing_ca_file_fails_closed_for_https(self):
        with NoNetwork():
            result = ie.probe("https://localhost:8443", "m", ca_file="/nonexistent/ca.pem")
        self.assertEqual(result["layers"]["config"]["reason"], "ca_file_invalid")
        self.assertFalse(result["ready"])


class TestResponseHandling(unittest.TestCase):
    def check(self, expected_status, api_reason, model="demo-model", **cfg):
        with Stub(**cfg) as stub:
            result = probe(stub.url, model)
        self.assertFalse(result["ready"], layer_states(result))
        self.assertEqual(result["status"], expected_status, layer_states(result))
        self.assertEqual(result["layers"]["api"].get("reason"), api_reason, layer_states(result))
        return result

    def test_redirects_are_never_followed(self):
        with Stub() as target:
            with Stub(status=302, headers={"Location": f"http://127.0.0.1:{target.port}/v1/models"}) as redirector:
                result = probe(redirector.url)
        self.assertEqual(result["status"], "fail")
        self.assertEqual(result["layers"]["api"]["reason"], "redirect_not_followed")
        self.assertEqual(len(redirector.requests), 1)
        self.assertEqual(target.requests, [])
        for code in (301, 303, 307, 308):
            self.check("fail", "redirect_not_followed", status=code, headers={"Location": "http://169.254.169.254/latest"})

    def test_redirect_location_is_not_echoed(self):
        result = self.check("fail", "redirect_not_followed", status=302, headers={"Location": "http://169.254.169.254/latest/meta-data"})
        self.assertNotIn("169.254", json.dumps(result))

    def test_auth_required_is_unknown(self):
        for code in (401, 403):
            result = self.check("unknown", "auth_required", status=code, body=b'{"error":"unauthorized"}')
            self.assertEqual(result["layers"]["model"]["status"], "not_applicable")

    def test_unsupported_api_and_server_errors(self):
        self.check("fail", "unsupported_api", status=404, body=b"not found")
        self.check("fail", "unsupported_api", status=405)
        self.check("fail", "server_error", status=500)
        self.check("fail", "server_error", status=503)
        self.check("fail", "http_status", status=418)
        self.check("fail", "unexpected_status", status=204, body=b"")

    def test_malformed_and_unexpected_json(self):
        self.check("fail", "malformed_json", body=b"{not json")
        self.check("fail", "malformed_json", body=b"\xff\xfe")
        self.check("fail", "malformed_json", body=b"[" * 200000)  # recursion bomb, under the size cap
        self.check("fail", "invalid_response", body=b'{"data": "x"}')
        self.check("fail", "invalid_response", body=b'["a"]')
        self.check("fail", "invalid_response", body=b'{"data": [{"name": "no-id"}]}')
        self.check("fail", "invalid_response", body=b'{"data": [{"id": 7}]}')
        self.check("fail", "invalid_response", body=b'{"models": [{"id": "demo-model"}]}')
        self.check("fail", "invalid_response", headers={"Content-Encoding": "gzip"})

    def test_oversized_declared_and_streamed_bodies(self):
        with mock.patch.object(ie, "MAX_RESPONSE_BYTES", 2048):
            self.check("fail", "response_too_large", body=b"x" * 5000)
            self.check("fail", "response_too_large", endless=True)
            huge = json.dumps({"data": [{"id": "demo-model"}], "pad": "x" * 5000}).encode()
            self.check("fail", "response_too_large", body=huge)

    def test_oversized_response_is_bounded_in_time_and_memory(self):
        started = time.monotonic()
        self.check("fail", "response_too_large", endless=True)
        self.assertLess(time.monotonic() - started, 5)

    def test_timeout_is_unknown_not_ready(self):
        started = time.monotonic()
        with Stub(delay=3) as stub:
            result = probe(stub.url, timeout=0.5)
        self.assertLess(time.monotonic() - started, 2.5)
        self.assertEqual(result["status"], "unknown")
        self.assertFalse(result["ready"])
        self.assertEqual(result["layers"]["api"]["status"], "unknown")
        self.assertEqual(result["layers"]["api"]["reason"], "timeout")

    def test_slow_drip_cannot_extend_the_deadline(self):
        started = time.monotonic()
        with Stub(drip=0.2, body=MODELS_OK) as stub:
            result = probe(stub.url, timeout=0.8)
        self.assertLess(time.monotonic() - started, 2.5)
        self.assertEqual(result["status"], "unknown")
        self.assertEqual(result["layers"]["api"]["reason"], "timeout")

    def test_connection_refused_is_fail(self):
        sock = socket.socket()
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
        sock.close()
        result = probe(f"http://127.0.0.1:{port}")
        self.assertEqual(result["status"], "fail")
        self.assertEqual(result["layers"]["network"]["reason"], "connection_refused")
        self.assertFalse(result["ready"])

    def test_connection_that_closes_without_a_response(self):
        listener = socket.socket()
        listener.bind(("127.0.0.1", 0))
        listener.listen(1)

        def accept_and_close():
            conn, _ = listener.accept()
            conn.close()

        t = threading.Thread(target=accept_and_close, daemon=True)
        t.start()
        try:
            result = probe(f"http://127.0.0.1:{listener.getsockname()[1]}")
        finally:
            listener.close()
        self.assertEqual(result["status"], "fail")
        self.assertEqual(result["layers"]["api"]["reason"], "connection_reset")

    def test_non_http_garbage_is_invalid_response(self):
        listener = socket.socket()
        listener.bind(("127.0.0.1", 0))
        listener.listen(1)

        def serve():
            conn, _ = listener.accept()
            conn.recv(4096)
            conn.sendall(b"\x16\x03\x01garbage-not-http\r\n\r\n")
            conn.close()

        threading.Thread(target=serve, daemon=True).start()
        try:
            result = probe(f"http://127.0.0.1:{listener.getsockname()[1]}")
        finally:
            listener.close()
        self.assertEqual(result["status"], "fail")
        self.assertEqual(result["layers"]["api"]["reason"], "invalid_response")

    def test_model_missing_not_configured_and_present(self):
        with Stub() as stub:
            missing = probe(stub.url, "no-such-model")
            unset = probe(stub.url, "")
            present = probe(stub.url, "other")
            prefix = probe(stub.url, "demo")  # ids are matched exactly, never by prefix
        self.assertEqual((missing["status"], missing["layers"]["model"]["reason"]), ("fail", "model_missing"))
        self.assertEqual((unset["status"], unset["layers"]["model"]["reason"]), ("unknown", "model_not_configured"))
        self.assertEqual(unset["layers"]["api"]["status"], "pass")
        self.assertFalse(missing["ready"] or unset["ready"])
        self.assertTrue(present["ready"])
        self.assertEqual(prefix["status"], "fail")

    def test_http_200_alone_never_means_ready(self):
        with Stub(body=b'{"data": []}') as stub:
            result = probe(stub.url)
        self.assertEqual(result["layers"]["api"]["status"], "pass")
        self.assertFalse(result["ready"])
        self.assertEqual(result["layers"]["model"]["reason"], "model_missing")


class TestDnsRebinding(unittest.TestCase):
    def test_resolver_is_consulted_once_and_the_vetted_address_is_used(self):
        # First answer is private (vetted), any later answer would be a public address.
        with Stub() as stub:
            resolver = FakeResolver(["127.0.0.1"], ["93.184.216.34"])
            result = probe(f"http://rebind.test:{stub.port}", resolver=resolver)
        self.assertEqual(len(resolver.calls), 1)
        self.assertTrue(result["ready"], layer_states(result))
        self.assertEqual(len(stub.requests), 1)
        self.assertEqual(stub.requests[0]["headers"]["host"], f"rebind.test:{stub.port}")

    def test_public_first_answer_is_rejected_even_if_later_answer_is_private(self):
        with Stub() as stub:
            resolver = FakeResolver(["93.184.216.34"], ["127.0.0.1"])
            result = probe(f"http://rebind.test:{stub.port}", resolver=resolver)
        self.assertEqual(len(resolver.calls), 1)
        self.assertEqual(result["layers"]["policy"]["reason"], "public_address")
        self.assertEqual(stub.requests, [])

    def test_get_refuses_an_unexpected_peer(self):
        # Defence in depth: if the OS ever connected somewhere other than the
        # vetted address, the response is not used.
        real_socket = socket.socket

        class Wrapper:
            def __init__(self, family, kind):
                self.inner = real_socket(family, kind)

            def __getattr__(self, name):
                return getattr(self.inner, name)

            def getpeername(self):
                return ("10.9.9.9", 1)

        with Stub() as stub, mock.patch.object(pinned_http.socket, "socket", Wrapper):
            result = probe(stub.url)
        self.assertEqual(result["layers"]["network"]["reason"], "peer_mismatch")
        self.assertFalse(result["ready"])


class TestFreshness(unittest.TestCase):
    def http_date(self, offset_seconds):
        from email.utils import formatdate

        return formatdate(time.time() + offset_seconds, usegmt=True)

    def test_server_clock_skew_makes_evidence_unknown(self):
        for offset in (3600, -3600):
            with Stub(headers={"Date": self.http_date(offset)}, omit_date=True) as stub:
                result = probe(stub.url)
            self.assertEqual(result["layers"]["freshness"]["reason"], "clock_skew_exceeded")
            self.assertEqual(result["status"], "unknown")
            self.assertFalse(result["ready"])
            self.assertEqual(result["layers"]["api"]["status"], "pass")

    def test_small_skew_is_tolerated(self):
        with Stub(headers={"Date": self.http_date(30)}, omit_date=True) as stub:
            result = probe(stub.url)
        self.assertTrue(result["ready"])

    def test_invalid_date_is_unknown_and_missing_date_is_not_applicable(self):
        with Stub(headers={"Date": "yesterday-ish"}, omit_date=True) as stub:
            invalid = probe(stub.url)
        self.assertEqual(invalid["layers"]["freshness"]["reason"], "server_date_invalid")
        self.assertFalse(invalid["ready"])
        with Stub(omit_date=True) as stub:
            missing = probe(stub.url)
        self.assertEqual(missing["layers"]["freshness"]["reason"], "server_date_unavailable")
        self.assertTrue(missing["ready"])

    def test_checked_at_uses_the_injected_clock_and_freshness_block(self):
        fixed = datetime.datetime(2026, 10, 14, 12, 0, 0, tzinfo=datetime.timezone.utc)
        with NoNetwork():
            result = ie.probe("http://8.8.8.8:1", "m", now=lambda: fixed)
        self.assertEqual(result["checked_at"], "2026-10-14T12:00:00Z")
        self.assertEqual(result["freshness"]["expires_at"], "2026-10-14T12:05:00Z")
        self.assertEqual(result["layers"]["policy"]["checked_at"], "2026-10-14T12:00:00Z")

    def ready_result(self):
        with Stub() as stub:
            return probe(stub.url)

    def test_revalidate_downgrades_stale_future_and_unparseable_evidence(self):
        result = self.ready_result()
        checked = ie._parse_iso(result["checked_at"])
        original = json.dumps(result, sort_keys=True)

        fresh = ie.revalidate(result, now=lambda: checked + datetime.timedelta(seconds=10))
        self.assertTrue(fresh["ready"])
        self.assertEqual(fresh["freshness"]["state"], "fresh")

        stale = ie.revalidate(result, now=lambda: checked + datetime.timedelta(seconds=ie.MAX_AGE_SECONDS + 1))
        self.assertFalse(stale["ready"])
        self.assertEqual(stale["status"], "unknown")
        self.assertEqual(stale["freshness"]["state"], "stale")

        future = ie.revalidate(result, now=lambda: checked - datetime.timedelta(seconds=ie.MAX_CLOCK_SKEW_SECONDS + 60))
        self.assertFalse(future["ready"])
        self.assertEqual(future["freshness"]["state"], "future_timestamp")

        broken = dict(result, checked_at="not-a-time")
        out = ie.revalidate(broken)
        self.assertFalse(out["ready"])
        self.assertEqual(out["freshness"]["state"], "unparseable_timestamp")

        # Input is never mutated; a non-ready result keeps its (worse) status.
        self.assertEqual(json.dumps(result, sort_keys=True), original)
        failed = ie.probe("file:///x")
        again = ie.revalidate(failed, now=lambda: ie._parse_iso(failed["checked_at"]) + datetime.timedelta(days=2))
        self.assertEqual(again["status"], "fail")
        self.assertFalse(again["ready"])


class TestRedactionAndOutputHygiene(unittest.TestCase):
    SECRETS = ("hunter2", "admin", "sk-secret", "S3CRETFRAG", "tok3n", "Bearer", "INJECTED")

    def test_credentials_in_the_endpoint_never_reach_output(self):
        for raw in (
            "http://admin:hunter2@127.0.0.1:9/v1?key=sk-secret#S3CRETFRAG",
            "http://admin:hunter2@127.0.0.1:9/",
            "https://127.0.0.1:9/v1?api_key=sk-secret",
            "http://127.0.0.1:9/#S3CRETFRAG",
            "http://127.0.0.1:9/\r\nAuthorization: Bearer tok3n\r\nX: INJECTED",
        ):
            with NoNetwork():
                result = ie.probe(raw, "demo-model")
            blob = json.dumps(result)
            for secret in self.SECRETS:
                self.assertNotIn(secret, blob, raw)
            self.assertEqual(result["endpoint"], "[REDACTED]")

    def test_invalid_model_id_is_not_echoed(self):
        with NoNetwork():
            result = ie.probe("http://127.0.0.1:1", "sk-secret;$(id)")
        self.assertNotIn("sk-secret", json.dumps(result))

    def test_invalid_scope_value_is_not_echoed(self):
        with NoNetwork():
            result = ie.probe("http://127.0.0.1:1", "m", scope="sk-secret")
        self.assertNotIn("sk-secret", json.dumps(result))
        self.assertEqual(result["limits"]["scope"], "invalid")

    def test_every_layer_follows_the_health_model(self):
        with Stub() as stub:
            result = probe(stub.url)
        for name, layer in result["layers"].items():
            self.assertIn(layer["status"], ("pass", "fail", "not_applicable", "unknown"), name)
            for key in ("signals", "proves", "remediation", "detail", "authority", "source", "compatibility_fallback"):
                self.assertIn(key, layer, name)
            self.assertTrue(layer["proves"], name)
            self.assertIn(layer["authority"], ("omes-host", "external-provider"), name)
            self.assertIs(layer["compatibility_fallback"], False)
        self.assertEqual(list(result["layers"]), list(ie.LAYER_ORDER))
        self.assertEqual(result["layers"]["api"]["authority"], "external-provider")
        self.assertEqual(result["layers"]["policy"]["authority"], "omes-host")
        self.assertIn("Model-dependent", result["layers"]["active_probe"]["proves"])
        self.assertIn("Without the flag no prompt", result["layers"]["active_probe"]["proves"])

    def test_every_failure_reason_has_redacted_remediation(self):
        for reason in (
            "public_address", "metadata_address", "link_local_address", "connection_refused", "timeout",
            "tls_untrusted_certificate", "auth_required", "unsupported_api", "redirect_not_followed",
            "response_too_large", "malformed_json", "invalid_response", "model_missing", "model_not_configured",
            "clock_skew_exceeded", "scheme_not_allowed", "userinfo_not_allowed",
        ):
            self.assertTrue(ie._REMEDIATION.get(reason), reason)
            self.assertNotRegex(ie._REMEDIATION[reason], r"[A-Za-z0-9+/]{32,}")


# ---------------------------------------------------------------------------
# TLS
# ---------------------------------------------------------------------------


@unittest.skipUnless(shutil.which("openssl"), "openssl binary required to mint a throwaway test certificate")
class TestTls(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp(prefix="omes-t292-")
        cls.cert = os.path.join(cls.tmp, "cert.pem")
        cls.key = os.path.join(cls.tmp, "key.pem")
        subprocess.run(
            [
                "openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-keyout", cls.key, "-out", cls.cert,
                "-days", "2", "-subj", "/CN=localhost",
                "-addext", "subjectAltName=DNS:localhost,DNS:model.test,IP:127.0.0.1",
            ],
            check=True,
            capture_output=True,
            stdin=subprocess.DEVNULL,
        )

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def tls_stub(self, **cfg):
        return Stub(tls={"cert": self.cert, "key": self.key}, **cfg)

    def test_untrusted_certificate_fails_by_default(self):
        with self.tls_stub() as stub:
            result = probe(f"https://127.0.0.1:{stub.port}")
        self.assertEqual(result["status"], "fail")
        self.assertEqual(result["layers"]["tls"]["reason"], "tls_untrusted_certificate")
        self.assertEqual(result["layers"]["network"]["status"], "pass")
        self.assertEqual(result["layers"]["api"]["status"], "not_applicable")
        self.assertEqual(stub.requests, [])  # no HTTP request over an unverified channel
        self.assertFalse(result["ready"])

    def test_trusted_ca_file_passes_with_verification_enabled(self):
        with self.tls_stub() as stub:
            result = probe(f"https://127.0.0.1:{stub.port}", ca_file=self.cert)
        self.assertTrue(result["ready"], layer_states(result))
        self.assertEqual(result["layers"]["tls"]["status"], "pass")
        self.assertRegex(result["layers"]["tls"]["detail"], r"TLSv1\.[23]")

    def test_original_hostname_is_used_for_sni_host_header_and_verification(self):
        with self.tls_stub() as stub:
            resolver = FakeResolver(["127.0.0.1"])
            result = probe(f"https://model.test:{stub.port}", resolver=resolver, ca_file=self.cert)
        self.assertTrue(result["ready"], layer_states(result))
        self.assertEqual(stub.sni, ["model.test"])
        self.assertEqual(stub.requests[0]["headers"]["host"], f"model.test:{stub.port}")

    def test_hostname_mismatch_fails(self):
        with self.tls_stub() as stub:
            result = probe(f"https://other.test:{stub.port}", resolver=FakeResolver(["127.0.0.1"]), ca_file=self.cert)
        self.assertEqual(result["layers"]["tls"]["reason"], "tls_hostname_mismatch")
        self.assertFalse(result["ready"])
        self.assertEqual(stub.requests, [])

    def test_https_to_a_plain_http_server_is_a_handshake_failure(self):
        with Stub() as stub:
            result = probe(f"https://127.0.0.1:{stub.port}", ca_file=self.cert)
        self.assertEqual(result["layers"]["tls"]["status"], "fail")
        self.assertEqual(result["layers"]["tls"]["reason"], "tls_handshake_failed")
        self.assertFalse(result["ready"])

    def test_http_to_a_tls_server_is_not_ready(self):
        with self.tls_stub() as stub:
            result = probe(f"http://127.0.0.1:{stub.port}", timeout=1.5)
        self.assertFalse(result["ready"])
        self.assertIn(result["status"], ("fail", "unknown"))

    def test_expired_and_other_verify_codes_map_to_stable_reasons(self):
        for code, reason in ((10, "tls_certificate_expired"), (62, "tls_hostname_mismatch"), (18, "tls_untrusted_certificate"), (20, "tls_untrusted_certificate")):
            exc = ssl.SSLCertVerificationError(1, "verify failed")
            exc.verify_code = code
            self.assertEqual(pinned_http._tls_reason(exc), reason)
        self.assertEqual(pinned_http._tls_reason(ssl.SSLError(1, "x")), "tls_handshake_failed")

    def test_context_never_disables_verification(self):
        ctx = pinned_http.make_ssl_context()
        self.assertEqual(ctx.verify_mode, ssl.CERT_REQUIRED)
        self.assertTrue(ctx.check_hostname)
        self.assertGreaterEqual(ctx.minimum_version, ssl.TLSVersion.TLSv1_2)
        with open(os.path.join(HEALTH_DIR, "pinned_http.py"), encoding="utf-8") as fh:
            src = fh.read()
        for needle in ("CERT_NONE", "_create_unverified_context", "check_hostname = False", "verify=False"):
            self.assertNotIn(needle, src)


# ---------------------------------------------------------------------------
# CLI wiring (python entry point) and env handling
# ---------------------------------------------------------------------------


class TestCli(unittest.TestCase):
    def run_script(self, args, env_extra=None):
        env = {k: v for k, v in os.environ.items() if not k.startswith("OMES_INFERENCE") and k not in ("OMES_HEALTH_TIMEOUT",)}
        env["OMES_HEALTH_TIMEOUT"] = "3"
        env.update(env_extra or {})
        return subprocess.run([sys.executable, "-I", SCRIPT] + args, capture_output=True, text=True, env=env, stdin=subprocess.DEVNULL, timeout=30)

    def test_ready_exit_zero_with_env_reference(self):
        with Stub() as stub:
            proc = self.run_script([], {"OMES_INFERENCE_ENDPOINT": stub.url, "OMES_INFERENCE_MODEL": "demo-model"})
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        data = json.loads(proc.stdout)
        self.assertTrue(data["ready"])
        self.assertEqual(data["status"], "pass")
        self.assertEqual(data["endpoint"], stub.url)
        self.assertEqual(proc.stdout.count("\n"), 1)

    def test_flags_override_env(self):
        with Stub() as stub:
            proc = self.run_script(["--endpoint", stub.url, "--model", "other", "--scope", "loopback"], {"OMES_INFERENCE_ENDPOINT": "http://8.8.8.8", "OMES_INFERENCE_MODEL": "x"})
        self.assertEqual(proc.returncode, 0, proc.stdout)

    def test_not_configured_is_exit_7_with_status_not_applicable(self):
        proc = self.run_script([])
        self.assertEqual(proc.returncode, 7)
        data = json.loads(proc.stdout)
        self.assertEqual(data["status"], "not_applicable")
        self.assertFalse(data["ready"])

    def test_failure_exit_7_and_secret_free_output(self):
        proc = self.run_script(["--endpoint", "http://admin:hunter2@127.0.0.1:9/"])
        self.assertEqual(proc.returncode, 7)
        self.assertNotIn("hunter2", proc.stdout + proc.stderr)

    def test_usage_error_exits_2(self):
        proc = self.run_script(["--scope", "public"])
        self.assertEqual(proc.returncode, 2)
        self.assertEqual(proc.stdout, "")

    def test_timeout_env_is_clamped(self):
        self.assertEqual(ie._timeout_from_env(None), 10.0)
        self.assertEqual(ie._timeout_from_env("abc"), 10.0)
        self.assertEqual(ie._timeout_from_env("nan"), 10.0)
        self.assertEqual(ie._timeout_from_env("inf"), 10.0)
        self.assertEqual(ie._timeout_from_env("-3"), 10.0)
        self.assertEqual(ie._timeout_from_env("0.001"), ie.MIN_TIMEOUT_SECONDS)
        self.assertEqual(ie._timeout_from_env("9999"), ie.MAX_TIMEOUT_SECONDS)
        self.assertEqual(ie._timeout_from_env("2.5"), 2.5)

    def test_run_accepts_injected_env_without_touching_os_environ(self):
        with Stub() as stub:
            result = ie.run([], env={"OMES_INFERENCE_ENDPOINT": stub.url, "OMES_INFERENCE_MODEL": "demo-model", "OMES_HEALTH_TIMEOUT": "3"})
        self.assertTrue(result["ready"])

    def test_module_never_reads_hermes_state_or_credentials(self):
        quoted_authorization = 0
        for name in ("endpoint_guard.py", "pinned_http.py", "inference_endpoint.py", "credential_ref.py"):
            with open(os.path.join(HEALTH_DIR, name), encoding="utf-8") as fh:
                src = fh.read()
            for needle in ("messages.db", "sqlite3", "HERMES_HOME", ".hermes", "subprocess", "urllib.request"):
                self.assertNotIn(needle, src, f"{name}: {needle}")
            # Issue #354: an Authorization header exists in exactly one place,
            # pinned_http.py, and only from an explicit Credential object.
            quoted_authorization += src.count('"Authorization"') + src.count("'Authorization'")
            if name != "pinned_http.py":
                self.assertNotIn("headers[", src, f"{name}: header construction belongs in pinned_http.py")
        self.assertEqual(quoted_authorization, 1)


# ---------------------------------------------------------------------------
# Shared health model and `omes health ollama` regressions
# ---------------------------------------------------------------------------


class TestHealthModelCompatibility(unittest.TestCase):
    def test_layer_result_is_unchanged_for_existing_callers(self):
        res = health_model.layer_result(health_model.STATUS_PASS, proves="p")
        self.assertEqual(
            res,
            {
                "status": "pass",
                "signals": {},
                "proves": "p",
                "remediation": None,
                "detail": "",
                "authority": "omes-host",
                "source": "omes",
                "compatibility_fallback": False,
            },
        )
        self.assertNotIn("reason", res)
        self.assertNotIn("checked_at", res)

    def test_optional_fields_are_emitted_only_when_given(self):
        res = health_model.layer_result(health_model.STATUS_UNKNOWN, reason="timeout", checked_at="2026-01-01T00:00:00Z")
        self.assertEqual((res["status"], res["reason"], res["checked_at"]), ("unknown", "timeout", "2026-01-01T00:00:00Z"))

    def test_unknown_blocks_readiness_fail_closed(self):
        unknown = health_model.layer_result(health_model.STATUS_UNKNOWN)
        ok = health_model.layer_result(health_model.STATUS_PASS)
        layers = {"host": ok, "runtime": ok, "gateway": ok, "provider": ok, "channel": ok}
        self.assertEqual(health_model.aggregate(layers), (True, True))
        for name in ("host", "runtime", "gateway", "provider"):
            self.assertEqual(health_model.aggregate(dict(layers, **{name: unknown}))[0], False, name)
        self.assertEqual(health_model.aggregate(dict(layers, channel=unknown))[1], False)


class TestOllamaHealthUnchanged(unittest.TestCase):
    """`omes health ollama` (issue #71) must be byte-for-byte unaffected."""

    @classmethod
    def setUpClass(cls):
        import ollama  # noqa: PLC0415 - loaded lazily, exactly as hermes.py does

        cls.ollama = ollama

    def setUp(self):
        self._env = dict(os.environ)
        for key in list(os.environ):
            if key.startswith("OMES_OLLAMA") or key == "OLLAMA_HOST":
                del os.environ[key]

    def tearDown(self):
        os.environ.clear()
        os.environ.update(self._env)

    def run_ollama(self, fake):
        with mock.patch.object(self.ollama, "request_json", fake), mock.patch.object(self.ollama.shutil, "which", return_value="/usr/bin/ollama"):
            return self.ollama.run(["--model", "llama3"])

    def test_ready_result_shape_is_golden(self):
        responses = {
            "/api/version": {"version": "0.1.0"},
            "/api/tags": {"models": [{"name": "llama3:latest"}]},
            "/api/generate": {"response": "pong"},
            "/api/ps": {"models": [{"name": "llama3", "processor": "100% GPU"}]},
        }

        def fake(url, method="GET", payload=None, timeout=10.0):
            return responses[url.split("11434", 1)[1]]

        expected = {
            "provider": "ollama-local",
            "profile": "text",
            "service": {"status": "pass"},
            "model": {"id": "llama3", "status": "pass", "processor": "100% GPU"},
            "capabilities": {"chat": "pass", "structured_output": "not_applicable", "tool_calling": "not_applicable", "embeddings": "not_applicable", "vision": "not_applicable"},
            "checks": [
                {"name": "service:binary", "status": "pass", "detail": "ollama binary found on PATH", "remediation": None},
                {"name": "service:bind_policy", "status": "pass", "detail": "endpoint host '127.0.0.1' is loopback", "remediation": None},
                {"name": "service:version", "status": "pass", "detail": "reachable, version=0.1.0", "remediation": None},
                {"name": "model:present", "status": "pass", "detail": "model 'llama3' found in local catalog (1 model(s) present)", "remediation": None},
                {"name": "model:load_and_smoke", "status": "pass", "detail": "model loaded and returned a non-empty response", "remediation": None},
                {"name": "model:placement", "status": "pass", "detail": "observed placement='100% GPU' (no expectation set)", "remediation": None},
                {"name": "capability:chat", "status": "pass", "detail": "non-empty response", "remediation": None},
            ],
            "ready": True,
            "exit_code": 0,
        }
        self.assertEqual(self.run_ollama(fake), expected)

    def test_unreachable_result_shape_is_golden(self):
        def fake(url, method="GET", payload=None, timeout=10.0):
            raise self.ollama.HttpJsonError("unreachable", "refused")

        result = self.run_ollama(fake)
        self.assertEqual(result["exit_code"], 4)
        self.assertEqual(result["service"], {"status": "fail", "reason": "unreachable"})
        self.assertEqual(result["model"], {"id": "llama3", "status": "not_applicable"})
        self.assertFalse(result["ready"])
        self.assertEqual(sorted(result), ["capabilities", "checks", "exit_code", "model", "profile", "provider", "ready", "service"])

    def test_ollama_and_httpjson_do_not_depend_on_the_new_modules(self):
        for name in ("ollama.py", "httpjson.py", "hermes.py"):
            with open(os.path.join(HEALTH_DIR, name), encoding="utf-8") as fh:
                src = fh.read()
            for new in ("inference_endpoint", "endpoint_guard", "pinned_http"):
                self.assertNotIn(new, src, f"{name} must not reference {new}")
        self.assertIs(self.ollama.request_json.__module__, "httpjson")

    def test_importing_the_new_modules_does_not_change_ollama_endpoint_resolution(self):
        self.assertEqual(self.ollama.resolve_endpoint(), "http://127.0.0.1:11434")
        os.environ["OLLAMA_HOST"] = "10.1.2.3:9"
        self.assertEqual(self.ollama.resolve_endpoint(), "http://10.1.2.3:9")


if __name__ == "__main__":
    unittest.main()


# ---------------------------------------------------------------------------
# Opt-in active synthetic probe (issue #354)
# ---------------------------------------------------------------------------


def active(url, model="demo-model", **kw):
    kw.setdefault("timeout", 3.0)
    return ie.probe(url, model, active_probe=True, **kw)


class TestActiveProbeOffByDefault(unittest.TestCase):
    def test_no_post_and_not_run_without_the_flag(self):
        with Stub() as stub:
            result = probe(stub.url)
        self.assertEqual([r["method"] for r in stub.requests], ["GET"])
        self.assertEqual(layer_states(result)["active_probe"], ("not_applicable", "active_probe_not_run"))
        self.assertIs(result["limits"]["prompt_sent"], False)
        self.assertNotIn("active_probe", result["limits"])
        self.assertEqual(result["limits"]["allowed_probes"], ["GET /v1/models"])
        self.assertTrue(result["ready"])

    def test_environment_cannot_enable_the_probe(self):
        with Stub() as stub:
            env = {"OMES_INFERENCE_ENDPOINT": stub.url, "OMES_INFERENCE_MODEL": "demo-model", "OMES_ACTIVE_PROBE": "1", "OMES_INFERENCE_ACTIVE_PROBE": "1"}
            result = ie.run([], env=env)
        self.assertEqual([r["method"] for r in stub.requests], ["GET"])
        self.assertEqual(layer_states(result)["active_probe"], ("not_applicable", "active_probe_not_run"))

    def test_flag_enables_it_via_run(self):
        with Stub() as stub:
            result = ie.run(["--active-probe"], env={"OMES_INFERENCE_ENDPOINT": stub.url, "OMES_INFERENCE_MODEL": "demo-model"})
        self.assertEqual([r["method"] for r in stub.requests], ["GET", "POST"])
        self.assertEqual(result["layers"]["active_probe"]["status"], "pass")


class TestActiveProbeRequest(unittest.TestCase):
    def test_fixed_non_sensitive_request_without_credentials(self):
        with Stub() as stub:
            result = active(stub.url)
        self.assertEqual(result["status"], "pass", layer_states(result))
        self.assertTrue(result["ready"])
        self.assertEqual([(r["method"], r["path"]) for r in stub.requests], [("GET", "/v1/models"), ("POST", "/v1/chat/completions")])
        post = stub.requests[1]
        self.assertEqual(
            json.loads(post["body"]),
            {"model": "demo-model", "messages": [{"role": "user", "content": ie.ACTIVE_PROBE_PROMPT}], "max_tokens": ie.ACTIVE_PROBE_MAX_TOKENS, "temperature": 0, "stream": False},
        )
        self.assertLessEqual(ie.ACTIVE_PROBE_MAX_TOKENS, 16)
        for forbidden in ("authorization", "cookie", "proxy-authorization", "x-api-key"):
            self.assertNotIn(forbidden, post["headers"])
        self.assertEqual(post["headers"]["content-type"], "application/json")
        self.assertTrue(result["limits"]["prompt_sent"])
        self.assertFalse(result["limits"]["credentials_sent"])
        self.assertIn("POST /v1/chat/completions", result["limits"]["allowed_probes"])

    def test_path_prefix_is_preserved(self):
        with Stub() as stub:
            active(stub.url + "/team/a")
        self.assertEqual(stub.requests[1]["path"], "/team/a/v1/chat/completions")

    def test_pass_is_model_dependent_and_bounded(self):
        with Stub() as stub:
            result = active(stub.url)
        layer = result["layers"]["active_probe"]
        self.assertEqual(layer["authority"], "omes-host")
        self.assertEqual(layer["checked_at"], result["checked_at"])
        self.assertIn("Model-dependent", layer["proves"])
        self.assertIn("HTTP 200 alone proves nothing", layer["proves"])
        self.assertEqual(layer["signals"], {"completion_chars": 2, "finish_reason": "stop"})

    def test_completion_and_prompt_never_appear_in_output(self):
        secret = "SECRET-COMPLETION-TEXT-xyz"
        body = json.dumps({"choices": [{"message": {"content": secret}, "finish_reason": "evil\nvalue"}]}).encode()
        with Stub(chat_body=body) as stub:
            result = active(stub.url)
        dumped = json.dumps(result)
        self.assertNotIn(secret, dumped)
        self.assertNotIn(ie.ACTIVE_PROBE_PROMPT, dumped)
        self.assertEqual(result["layers"]["active_probe"]["signals"]["finish_reason"], "other")
        self.assertEqual(result["layers"]["active_probe"]["status"], "pass")

    def test_cli_output_does_not_contain_prompt_or_completion(self):
        secret = "SECRET-COMPLETION-TEXT-xyz"
        body = json.dumps({"choices": [{"message": {"content": secret}, "finish_reason": "stop"}]}).encode()
        with Stub(chat_body=body) as stub:
            proc = subprocess.run(
                [sys.executable, SCRIPT, "--active-probe", "--endpoint", stub.url, "--model", "demo-model"],
                capture_output=True, text=True, env={"PATH": os.environ.get("PATH", "")}, timeout=30,
            )
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertNotIn(secret, proc.stdout + proc.stderr)
        self.assertNotIn(ie.ACTIVE_PROBE_PROMPT, proc.stdout + proc.stderr)


class TestActiveProbeFailsClosed(unittest.TestCase):
    def assertNotReady(self, result, status, reason):
        self.assertFalse(result["ready"], layer_states(result))
        self.assertEqual(result["status"], status)
        self.assertEqual(layer_states(result)["active_probe"], (status, reason))

    def test_timeout_is_unknown(self):
        with Stub(chat_delay=2.0) as stub:
            result = active(stub.url, timeout=0.3)
        self.assertNotReady(result, "unknown", "timeout")

    def test_auth_required(self):
        for code in (401, 403):
            with Stub(chat_status=code, chat_body=b"{}") as stub:
                result = active(stub.url)
            self.assertNotReady(result, "unknown", "auth_required")

    def test_unsupported_api(self):
        for code in (404, 405, 501):
            with Stub(chat_status=code, chat_body=b"{}") as stub:
                result = active(stub.url)
            self.assertNotReady(result, "fail", "unsupported_api")

    def test_server_error_and_unexpected_status(self):
        with Stub(chat_status=500, chat_body=b"{}") as stub:
            self.assertNotReady(active(stub.url), "fail", "server_error")
        with Stub(chat_status=204, chat_body=b"") as stub:
            self.assertNotReady(active(stub.url), "fail", "unexpected_status")

    def test_http_200_alone_proves_nothing(self):
        cases = {
            b"not json": "malformed_json",
            b"[]": "active_probe_invalid_response",
            b"{}": "active_probe_invalid_response",
            b'{"choices": []}': "active_probe_invalid_response",
            b'{"choices": [{"message": {"content": 5}}]}': "active_probe_invalid_response",
            b'{"choices": ["x"]}': "active_probe_invalid_response",
            b'{"choices": [{"message": {"content": "   "}}]}': "empty_completion",
            b'{"choices": [{"message": {"content": ""}}]}': "empty_completion",
            b"[" * 30000: "malformed_json",
        }
        for body, reason in cases.items():
            with Stub(chat_body=body) as stub:
                result = active(stub.url)
            self.assertNotReady(result, "fail", reason)

    def test_redirect_is_not_followed(self):
        with Stub(chat_status=302, chat_headers={"Location": "http://169.254.169.254/latest"}, chat_body=b"") as stub:
            result = active(stub.url)
        self.assertNotReady(result, "fail", "redirect_not_followed")
        self.assertEqual([r["path"] for r in stub.requests], ["/v1/models", "/v1/chat/completions"])

    def test_oversized_response(self):
        with Stub(chat_body=b"x" * (ie.ACTIVE_PROBE_MAX_RESPONSE_BYTES + 10)) as stub:
            result = active(stub.url)
        self.assertNotReady(result, "fail", "response_too_large")

    def test_content_encoding_rejected(self):
        with Stub(chat_headers={"Content-Encoding": "gzip"}) as stub:
            result = active(stub.url)
        self.assertNotReady(result, "fail", "active_probe_invalid_response")

    def test_connection_dropped_mid_probe(self):
        with Stub() as stub:
            real = pinned_http.request

            def flaky(**kw):
                if kw.get("method") == "POST":
                    raise pinned_http.ProbeError("api", "fail", "connection_reset")
                return real(**kw)

            with mock.patch.object(pinned_http, "request", side_effect=flaky):
                result = active(stub.url)
        self.assertNotReady(result, "fail", "connection_reset")

    def test_missing_model_never_sends_a_prompt(self):
        with Stub() as stub:
            result = active(stub.url, model="not-served")
        self.assertEqual([r["method"] for r in stub.requests], ["GET"])
        self.assertFalse(result["ready"])
        self.assertEqual(layer_states(result)["active_probe"], ("not_applicable", "skipped_prior_failure"))
        self.assertIs(result["limits"]["prompt_sent"], False)

    def test_no_model_configured_never_sends_a_prompt(self):
        with Stub() as stub:
            result = active(stub.url, model="")
        self.assertEqual([r["method"] for r in stub.requests], ["GET"])
        self.assertFalse(result["ready"])
        self.assertIs(result["limits"]["prompt_sent"], False)

    def test_models_endpoint_auth_failure_never_sends_a_prompt(self):
        with Stub(status=401, body=b"{}") as stub:
            result = active(stub.url)
        self.assertEqual([r["method"] for r in stub.requests], ["GET"])
        self.assertFalse(result["ready"])

    def test_clock_skew_unknown_never_sends_a_prompt(self):
        with Stub() as stub:
            future = lambda: datetime.datetime.now(datetime.timezone.utc) + datetime.timedelta(hours=2)  # noqa: E731
            result = active(stub.url, now=future)
        self.assertEqual([r["method"] for r in stub.requests], ["GET"])
        self.assertFalse(result["ready"])

    def test_pass_requires_the_probe_when_requested(self):
        with Stub(chat_status=500, chat_body=b"{}") as stub:
            plain = probe(stub.url)
            requested = active(stub.url)
        self.assertTrue(plain["ready"])
        self.assertFalse(requested["ready"])


class TestActiveProbePolicyIsSharedWithTheGet(unittest.TestCase):
    def test_blocked_destinations_send_nothing_even_with_the_flag(self):
        for addr in ("169.254.169.254", "8.8.8.8", "fe80::1", "0.0.0.0", "224.0.0.1"):
            with NoNetwork():
                result = active("http://probe.example:8000", resolver=FakeResolver([addr]))
            self.assertFalse(result["ready"], addr)
            self.assertEqual(result["layers"]["policy"]["status"], "fail", addr)
            self.assertIs(result["limits"]["prompt_sent"], False)

    def test_scope_loopback_blocks_private_with_the_flag(self):
        with NoNetwork():
            result = active("http://probe.example:8000", scope="loopback", resolver=FakeResolver(["10.0.0.5"]))
        self.assertEqual(result["layers"]["policy"]["reason"], "private_address_outside_scope")
        self.assertIs(result["limits"]["prompt_sent"], False)

    def test_probe_connects_only_to_vetted_address(self):
        with Stub() as stub:
            seen = []
            real = pinned_http.request

            def spy(**kw):
                seen.append((kw["method"], tuple(kw["addresses"]), kw["host_header"]))
                return real(**kw)

            with mock.patch.object(pinned_http, "request", side_effect=spy), mock.patch.object(pinned_http, "get", side_effect=lambda **kw: spy(method="GET", **kw)):
                result = active(f"http://probe.example:{stub.port}", resolver=FakeResolver(["127.0.0.1"]))
        self.assertTrue(result["ready"], layer_states(result))
        self.assertEqual([m for m, _a, _h in seen], ["GET", "POST"])
        for _m, addrs, host in seen:
            self.assertEqual(addrs, ("127.0.0.1",))
            self.assertEqual(host, f"probe.example:{stub.port}")

    def test_only_get_and_post_are_possible(self):
        with self.assertRaises(ValueError):
            pinned_http.request(method="DELETE", scheme="http", host="x", host_header="x", port=1, path="/", addresses=[], timeout=1, max_bytes=1)


class TestActiveProbeCli(unittest.TestCase):
    def run_cli(self, *args, env=None):
        full_env = {"PATH": os.environ.get("PATH", "")}
        full_env.update(env or {})
        return subprocess.run([sys.executable, SCRIPT, *args], capture_output=True, text=True, env=full_env, timeout=30)

    def test_exit_codes(self):
        with Stub() as stub:
            ok = self.run_cli("--active-probe", "--endpoint", stub.url, "--model", "demo-model")
        self.assertEqual(ok.returncode, 0, ok.stdout)
        self.assertEqual(json.loads(ok.stdout)["layers"]["active_probe"]["status"], "pass")
        with Stub(chat_body=b"{}") as stub:
            bad = self.run_cli("--active-probe", "--endpoint", stub.url, "--model", "demo-model")
        self.assertEqual(bad.returncode, 7)
        self.assertFalse(json.loads(bad.stdout)["ready"])


# ---------------------------------------------------------------------------
# Opt-in tool-call and streaming capability probes (issue #354)
# ---------------------------------------------------------------------------


def caps(url, tool=True, stream=True, model="demo-model", **kw):
    kw.setdefault("timeout", 3.0)
    return ie.probe(url, model, active_probe=True, probe_tool_call=tool, probe_stream=stream, **kw)

    def test_cli_exit_code_and_output_hygiene(self):
        marker = "SECRET-CLI-xyz"
        body = _sse(_delta(marker), _delta("!", "stop"))
        with Stub(stream_body=body) as stub:
            proc = self.run_cli("--active-probe", "--probe-tool-call", "--probe-stream", "--endpoint", stub.url, "--model", "demo-model")
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertNotIn(marker, proc.stdout + proc.stderr)
        self.assertNotIn(ie.TOOL_PROBE_PROMPT, proc.stdout + proc.stderr)
        out = json.loads(proc.stdout)
        self.assertEqual(out["layers"]["active_probe_tool_call"]["status"], "pass")
        self.assertEqual(out["layers"]["active_probe_stream"]["status"], "pass")
        bad = self.run_cli("--probe-stream", "--endpoint", "http://127.0.0.1:1")
        self.assertEqual(bad.returncode, 2)
        self.assertEqual(bad.stdout, "")


class TestCapabilityProbesOffByDefault(unittest.TestCase):
    def test_default_and_plain_active_probe_have_no_extra_layers_or_requests(self):
        with Stub() as stub:
            plain = probe(stub.url)
            act = active(stub.url)
        self.assertEqual(list(plain["layers"]), list(ie.LAYER_ORDER))
        self.assertEqual(list(act["layers"]), list(ie.LAYER_ORDER))
        self.assertNotIn("tool_call", act["limits"]["active_probe"])
        self.assertEqual([r["method"] for r in stub.requests], ["GET", "GET", "POST"])
        for r in stub.requests:
            self.assertNotIn('"tools"', r["body"])
            self.assertNotIn('"stream":true', r["body"])

    def test_flags_without_active_probe_do_nothing_via_probe(self):
        with Stub() as stub:
            result = ie.probe(stub.url, "demo-model", timeout=3.0, probe_tool_call=True, probe_stream=True)
        self.assertEqual([r["method"] for r in stub.requests], ["GET"])
        self.assertEqual(list(result["layers"]), list(ie.LAYER_ORDER))

    def test_cli_rejects_capability_flags_without_active_probe(self):
        for flag in ("--probe-tool-call", "--probe-stream"):
            with self.assertRaises(SystemExit) as cm, mock.patch("sys.stderr"):
                ie.run([flag], env={})
            self.assertEqual(cm.exception.code, 2)

    def test_environment_cannot_enable_them(self):
        with Stub() as stub:
            env = {"OMES_INFERENCE_ENDPOINT": stub.url, "OMES_INFERENCE_MODEL": "demo-model", "OMES_PROBE_TOOL_CALL": "1", "OMES_PROBE_STREAM": "1", "OMES_INFERENCE_PROBE_STREAM": "1"}
            result = ie.run([], env=env)
        self.assertEqual([r["method"] for r in stub.requests], ["GET"])
        self.assertNotIn("active_probe_stream", result["layers"])

    def test_flags_via_run(self):
        with Stub() as stub:
            result = ie.run(["--active-probe", "--probe-tool-call", "--probe-stream"], env={"OMES_INFERENCE_ENDPOINT": stub.url, "OMES_INFERENCE_MODEL": "demo-model"})
        self.assertEqual([r["method"] for r in stub.requests], ["GET", "POST", "POST", "POST"])
        self.assertTrue(result["ready"], layer_states(result))


class TestToolCallProbe(unittest.TestCase):
    def test_pass_and_fixed_request(self):
        with Stub() as stub:
            result = caps(stub.url, stream=False)
        self.assertEqual(result["status"], "pass", layer_states(result))
        self.assertTrue(result["ready"])
        self.assertEqual(list(result["layers"])[-1], "active_probe_tool_call")
        self.assertNotIn("active_probe_stream", result["layers"])
        post = stub.requests[2]
        self.assertEqual((post["method"], post["path"]), ("POST", "/v1/chat/completions"))
        body = json.loads(post["body"])
        self.assertEqual(body["model"], "demo-model")
        self.assertEqual(body["messages"], [{"role": "user", "content": ie.TOOL_PROBE_PROMPT}])
        self.assertEqual(len(body["tools"]), 1)
        self.assertEqual(body["tools"][0]["function"]["name"], "omes_probe_echo")
        self.assertEqual(body["max_tokens"], ie.TOOL_PROBE_MAX_TOKENS)
        self.assertLessEqual(ie.TOOL_PROBE_MAX_TOKENS, 128)
        self.assertIs(body["stream"], False)
        for forbidden in ("authorization", "cookie", "proxy-authorization", "x-api-key"):
            self.assertNotIn(forbidden, post["headers"])
        # the fixture is constant: a second run sends byte-identical bodies
        with Stub() as stub2:
            caps(stub2.url, stream=False)
        self.assertEqual(stub2.requests[2]["body"], post["body"])
        layer = result["layers"]["active_probe_tool_call"]
        self.assertEqual(layer["authority"], "omes-host")
        self.assertEqual(layer["signals"], {"tool_calls": 1, "finish_reason": "tool_calls"})
        self.assertIn("Model-dependent", layer["proves"])
        self.assertIn("HTTP 200 alone proves nothing", layer["proves"])
        self.assertEqual(result["limits"]["active_probe"]["tool_call"]["tool"], "omes_probe_echo")

    def test_arguments_and_prompt_never_in_output(self):
        marker = "SECRET-ARG-xyz"
        body = _tool_resp([_call(args=json.dumps({"value": "ok", "x": marker}))], content=marker)
        with Stub(tool_body=body) as stub:
            result = caps(stub.url, stream=False)
        dumped = json.dumps(result)
        self.assertNotIn(marker, dumped)
        self.assertNotIn(ie.TOOL_PROBE_PROMPT, dumped)
        self.assertEqual(result["layers"]["active_probe_tool_call"]["reason"], "tool_call_invalid")
        ok = _tool_resp([_call()], content=marker)
        with Stub(tool_body=ok) as stub:
            passed = caps(stub.url, stream=False)
        self.assertNotIn(marker, json.dumps(passed))
        self.assertEqual(passed["layers"]["active_probe_tool_call"]["status"], "pass")

    def assertTool(self, body, reason, status="fail", **cfg):
        with Stub(tool_body=body, **cfg) as stub:
            result = caps(stub.url, stream=False)
        self.assertFalse(result["ready"], layer_states(result))
        self.assertEqual(result["status"], status)
        self.assertEqual(layer_states(result)["active_probe_tool_call"], (status, reason))

    def test_missing_wrong_name_and_malformed_never_pass(self):
        self.assertTool(CHAT_OK, "tool_call_missing")
        self.assertTool(_tool_resp([]), "tool_call_missing")
        self.assertTool(_tool_resp(None), "tool_call_missing")
        self.assertTool(_tool_resp([_call(name="get_weather")]), "tool_call_wrong_name")
        self.assertTool(_tool_resp([_call(), _call(name="rm_rf")]), "tool_call_wrong_name")
        self.assertTool(_tool_resp([_call(args="not json")]), "tool_call_invalid")
        self.assertTool(_tool_resp([_call(args="[]")]), "tool_call_invalid")
        self.assertTool(_tool_resp([_call(args='{"value": "no"}')]), "tool_call_invalid")
        self.assertTool(_tool_resp([_call(args='{"value": "ok", "extra": 1}')]), "tool_call_invalid")
        self.assertTool(_tool_resp([_call(args={"value": "ok"})]), "tool_call_invalid")
        self.assertTool(_tool_resp([_call(args="x" * 5000)]), "tool_call_invalid")
        self.assertTool(_tool_resp([_call(call_id="")]), "tool_call_invalid")
        self.assertTool(_tool_resp([_call(typ="other")]), "tool_call_invalid")
        self.assertTool(_tool_resp(["x"]), "tool_call_invalid")
        self.assertTool(_tool_resp({"a": 1}), "tool_call_invalid")
        self.assertTool(_tool_resp([{"id": "c", "type": "function", "function": "bad"}]), "tool_call_invalid")
        self.assertTool(_tool_resp([_call()] * 20), "tool_call_invalid")
        self.assertTool(b"not json", "malformed_json")
        self.assertTool(b"[]", "active_probe_invalid_response")
        self.assertTool(b'{"choices": []}', "active_probe_invalid_response")
        self.assertTool(b"", "malformed_json")

    def test_empty_body_oversized_encoding_and_statuses(self):
        self.assertTool(b"x" * (ie.ACTIVE_PROBE_MAX_RESPONSE_BYTES + 10), "response_too_large")
        self.assertTool(TOOL_OK, "active_probe_invalid_response", tool_headers={"Content-Encoding": "gzip"})
        self.assertTool(b"{}", "auth_required", status="unknown", tool_status=401)
        self.assertTool(b"{}", "unsupported_api", tool_status=404)
        self.assertTool(b"{}", "server_error", tool_status=500)
        self.assertTool(b"", "redirect_not_followed", tool_status=302, tool_headers={"Location": "http://169.254.169.254/"})

    def test_slow_drip_hits_the_deadline(self):
        started = time.monotonic()
        self.assertTool(TOOL_OK, "timeout", status="unknown", tool_drip=0.05)
        # default timeout in caps() is 3 s; the drip alone would need much longer
        self.assertLess(time.monotonic() - started, 10)
        with Stub(tool_drip=0.05) as stub:
            started = time.monotonic()
            result = caps(stub.url, stream=False, timeout=0.5)
        self.assertEqual(layer_states(result)["active_probe_tool_call"], ("unknown", "timeout"))
        self.assertLess(time.monotonic() - started, 5)

    def test_runs_only_after_plain_probe_passed(self):
        with Stub(chat_body=b"{}") as stub:
            result = caps(stub.url)
        self.assertEqual([r["method"] for r in stub.requests], ["GET", "POST"])
        self.assertEqual(layer_states(result)["active_probe"], ("fail", "active_probe_invalid_response"))
        self.assertEqual(layer_states(result)["active_probe_tool_call"], ("not_applicable", "skipped_prior_failure"))
        self.assertEqual(layer_states(result)["active_probe_stream"], ("not_applicable", "skipped_prior_failure"))
        self.assertFalse(result["ready"])

    def test_failure_blocks_ready_even_if_other_layers_pass(self):
        with Stub(tool_body=CHAT_OK) as stub:
            result = caps(stub.url, stream=False)
        self.assertEqual(result["layers"]["active_probe"]["status"], "pass")
        self.assertFalse(result["ready"])
        self.assertEqual(result["status"], "fail")

    def test_missing_model_and_blocked_destination_send_nothing(self):
        with Stub() as stub:
            result = caps(stub.url, model="not-served")
        self.assertEqual([r["method"] for r in stub.requests], ["GET"])
        self.assertEqual(layer_states(result)["active_probe_tool_call"], ("not_applicable", "skipped_prior_failure"))
        self.assertIs(result["limits"]["prompt_sent"], False)
        for addr in ("169.254.169.254", "8.8.8.8"):
            with NoNetwork():
                blocked = caps("http://probe.example:8000", resolver=FakeResolver([addr]))
            self.assertFalse(blocked["ready"])
            self.assertEqual(layer_states(blocked)["active_probe_stream"], ("not_applicable", "skipped_prior_failure"))
            self.assertIs(blocked["limits"]["prompt_sent"], False)


class TestStreamProbe(unittest.TestCase):
    def test_pass_and_fixed_request(self):
        with Stub() as stub:
            result = caps(stub.url, tool=False)
        self.assertEqual(result["status"], "pass", layer_states(result))
        self.assertTrue(result["ready"])
        self.assertEqual(list(result["layers"])[-1], "active_probe_stream")
        self.assertNotIn("active_probe_tool_call", result["layers"])
        post = stub.requests[2]
        body = json.loads(post["body"])
        self.assertEqual(body, {"model": "demo-model", "messages": [{"role": "user", "content": ie.STREAM_PROBE_PROMPT}], "max_tokens": ie.STREAM_PROBE_MAX_TOKENS, "temperature": 0, "stream": True})
        self.assertEqual(post["headers"]["accept"], "text/event-stream")
        for forbidden in ("authorization", "cookie", "proxy-authorization", "x-api-key"):
            self.assertNotIn(forbidden, post["headers"])
        layer = result["layers"]["active_probe_stream"]
        self.assertEqual(layer["signals"], {"stream_chunks": 3, "completion_chars": 2, "finish_reason": "stop"})
        self.assertIn("Model-dependent", layer["proves"])
        self.assertEqual(result["limits"]["active_probe"]["stream"]["max_events"], ie.STREAM_PROBE_MAX_EVENTS)

    def test_streamed_text_never_in_output_and_variants_pass(self):
        marker = "SECRET-STREAM-xyz"
        body = _sse(_delta(marker), _delta("!", "stop"), eol="\r\n\r\n")
        with Stub(stream_body=body) as stub:
            result = caps(stub.url, tool=False)
        self.assertEqual(result["layers"]["active_probe_stream"]["status"], "pass")
        self.assertNotIn(marker, json.dumps(result))
        self.assertNotIn(ie.STREAM_PROBE_PROMPT, json.dumps(result))
        keepalive = b": keep-alive\n\n" + SSE_OK
        with Stub(stream_body=keepalive, stream_content_type="text/event-stream; charset=utf-8") as stub:
            self.assertEqual(caps(stub.url, tool=False)["layers"]["active_probe_stream"]["status"], "pass")

    def assertStream(self, body, reason, status="fail", **cfg):
        with Stub(stream_body=body, **cfg) as stub:
            result = caps(stub.url, tool=False)
        self.assertFalse(result["ready"], layer_states(result))
        self.assertEqual(result["status"], status)
        self.assertEqual(layer_states(result)["active_probe_stream"], (status, reason))

    def test_non_sse_and_malformed_never_pass(self):
        self.assertStream(CHAT_OK, "stream_not_sse", stream_content_type="application/json")
        self.assertStream(SSE_OK, "stream_not_sse", stream_content_type="text/plain")
        self.assertStream(b"just text\n\n", "stream_malformed")
        self.assertStream(b"event: message\ndata: {}\n\n", "stream_malformed")
        self.assertStream(b"data: not json\n\ndata: [DONE]\n\n", "stream_malformed")
        self.assertStream(b"data: []\n\ndata: [DONE]\n\n", "stream_malformed")
        self.assertStream(b'data: {"choices": []}\n\ndata: [DONE]\n\n', "stream_malformed")
        self.assertStream(b'data: {"choices": [{"delta": {"content": 5}}]}\n\ndata: [DONE]\n\n', "stream_malformed")
        self.assertStream(b"data: {}\ndata: {}\n\n", "stream_malformed")
        self.assertStream(SSE_OK + b'data: {"choices": [{"delta": {"content": "x"}}]}\n\n', "stream_malformed")
        self.assertStream(b"\xff\xfe\n\n", "stream_malformed")
        self.assertStream(SSE_OK, "stream_malformed", stream_headers={"Content-Encoding": "gzip"})

    def test_empty_truncated_and_too_long_never_pass(self):
        self.assertStream(b"", "stream_empty")
        self.assertStream(b"data: [DONE]\n\n", "stream_empty")
        self.assertStream(b": only a comment\n\n", "stream_empty")
        self.assertStream(_sse(_delta("o"), _delta("k"), done=False), "stream_truncated")
        self.assertStream(SSE_OK[:-2], "stream_truncated")
        self.assertStream(_sse(_delta(""), {"choices": [{"delta": {}, "finish_reason": "stop"}]}), "empty_completion")
        many = _sse(*[_delta("a") for _ in range(ie.STREAM_PROBE_MAX_EVENTS + 5)])
        self.assertStream(many, "stream_too_long")

    def test_oversized_and_statuses(self):
        self.assertStream(b"data: " + b"x" * (ie.ACTIVE_PROBE_MAX_RESPONSE_BYTES + 10), "response_too_large")
        self.assertStream(b"{}", "auth_required", status="unknown", stream_status=403)
        self.assertStream(b"{}", "unsupported_api", stream_status=404)
        self.assertStream(b"{}", "server_error", stream_status=503)
        self.assertStream(b"", "redirect_not_followed", stream_status=301, stream_headers={"Location": "http://169.254.169.254/"})

    def test_endless_stream_is_bounded(self):
        started = time.monotonic()
        self.assertStream(b"", "response_too_large", stream_endless=True)
        self.assertLess(time.monotonic() - started, 10)

    def test_slow_drip_hits_the_deadline(self):
        with Stub(stream_drip=0.05) as stub:
            started = time.monotonic()
            result = caps(stub.url, tool=False, timeout=0.5)
        self.assertEqual(layer_states(result)["active_probe_stream"], ("unknown", "timeout"))
        self.assertFalse(result["ready"])
        self.assertLess(time.monotonic() - started, 5)

    def test_tool_failure_does_not_stop_stream_probe_but_blocks_ready(self):
        with Stub(tool_body=CHAT_OK) as stub:
            result = caps(stub.url)
        self.assertEqual(layer_states(result)["active_probe_tool_call"], ("fail", "tool_call_missing"))
        self.assertEqual(layer_states(result)["active_probe_stream"], ("pass", None))
        self.assertFalse(result["ready"])


class TestCapabilityProbesShareTheTransport(unittest.TestCase):
    def test_vetted_address_only_and_no_extra_methods(self):
        with Stub() as stub:
            seen = []
            real = pinned_http.request

            def spy(**kw):
                seen.append((kw["method"], tuple(kw["addresses"]), kw["host_header"], kw["max_bytes"]))
                return real(**kw)

            with mock.patch.object(pinned_http, "request", side_effect=spy), mock.patch.object(pinned_http, "get", side_effect=lambda **kw: spy(method="GET", **kw)):
                result = caps(f"http://probe.example:{stub.port}", resolver=FakeResolver(["127.0.0.1"]))
        self.assertTrue(result["ready"], layer_states(result))
        self.assertEqual([m for m, *_ in seen], ["GET", "POST", "POST", "POST"])
        for _m, addrs, host, _max in seen:
            self.assertEqual(addrs, ("127.0.0.1",))
            self.assertEqual(host, f"probe.example:{stub.port}")
        for _m, _a, _h, limit in seen[1:]:
            self.assertEqual(limit, ie.ACTIVE_PROBE_MAX_RESPONSE_BYTES)

    def test_accept_header_is_restricted(self):
        with self.assertRaises(ValueError):
            pinned_http.request(method="POST", accept="text/html", scheme="http", host="x", host_header="x", port=1, path="/", addresses=[], timeout=1, max_bytes=1)
